/* HypnoMix · 16-Pad Drum Rack & MPE Sampler UI (GM drum map C1–D#2, MIDI 36–51 + dynamic bank) in the Device panel.
   Renders a 4×4 MPC-style pad grid when a MIDI track has a drum kit / MPE sampler (a-fluidsynth / sfizz / hx-sampler)
   or is a drum track. Pads light up in real time as MIDI notes play on the track and trigger immediate sound on
   pointerdown / click (via midi_note_preview + WebAudio drum synthesis fallback when offline or track-muted). */
(function () {
  'use strict';
  const HX = window.HX;
  const h = HX.h;

  const FLASH_MS = 140;
  const DEFAULT_VELOCITY = 112;
  const DRUM_CHANNEL = 10;
  const PREVIEW_DURATION_MS = 240;
  const NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];

  /* 16-pad GM drum map (C1–D#2, MIDI 36–51) */
  const GM_PADS = [
    { note: 36, label: 'C1',  name: 'Kick' },
    { note: 37, label: 'C#1', name: 'Side Stick' },
    { note: 38, label: 'D1',  name: 'Snare' },
    { note: 39, label: 'D#1', name: 'Clap' },
    { note: 40, label: 'E1',  name: 'Elec Snare' },
    { note: 41, label: 'F1',  name: 'Low Tom' },
    { note: 42, label: 'F#1', name: 'Closed Hat' },
    { note: 43, label: 'G1',  name: 'Floor Tom' },
    { note: 44, label: 'G#1', name: 'Pedal Hat' },
    { note: 45, label: 'A1',  name: 'Mid Tom' },
    { note: 46, label: 'A#1', name: 'Open Hat' },
    { note: 47, label: 'B1',  name: 'Mid-Hi Tom' },
    { note: 48, label: 'C2',  name: 'High Tom' },
    { note: 49, label: 'C#2', name: 'Crash' },
    { note: 50, label: 'D2',  name: 'Hi-Tom 2' },
    { note: 51, label: 'D#2', name: 'Ride' },
  ];

  /* 4×4 MPC-style display order: top row C2–D#2 (48–51), bottom row C1–D#1 (36–39) */
  const GRID_ORDER = [
    48, 49, 50, 51,
    44, 45, 46, 47,
    40, 41, 42, 43,
    36, 37, 38, 39,
  ];
  const PAD_BY_NOTE = new Map(GM_PADS.map((p) => [p.note, p]));

  /* per-track mute/solo state (UI audition state, never dirties session) */
  const trackStates = new Map();
  const mountedRacks = new Set();
  let hadPlayingHits = false;
  let audioCtx = null;
  let noiseBuf = null;

  function midiNoteLabel(pitch) {
    const p = Math.max(0, Math.min(127, Math.round(pitch)));
    const oct = Math.floor(p / 12) - 2;
    return NOTE_NAMES[p % 12] + oct;
  }

  function getState(trackId) {
    const key = String(trackId);
    let st = trackStates.get(key);
    if (!st) {
      st = { muted: new Set(), soloed: new Set() };
      trackStates.set(key, st);
    }
    return st;
  }

  function isAudible(trackId, note) {
    const st = getState(trackId);
    if (st.muted.has(note)) return false;
    if (st.soloed.size > 0 && !st.soloed.has(note)) return false;
    return true;
  }

  function toggleMute(trackId, note) {
    const st = getState(trackId);
    if (st.muted.has(note)) st.muted.delete(note);
    else st.muted.add(note);
    return st.muted.has(note);
  }

  function toggleSolo(trackId, note) {
    const st = getState(trackId);
    if (st.soloed.has(note)) st.soloed.delete(note);
    else st.soloed.add(note);
    return st.soloed.has(note);
  }

  const DRUM_DEVICE_RE = /\b(a-fluidsynth|fluidsynth|sfizz|hx-sampler|mpe\s*sampler|kit\s*samples|\d+\/\d+\s*pads|drum\s*rack|drum\s*kit|drumkit)\b/i;
  const DRUM_TRACK_RE = /(^|[^a-z])(drums?|kit|kick|snare|hats?|hi-?hat|claps?|perc(ussion)?|toms?|cymbals?|beat|808)([^a-z]|$)/i;

  function isDrumDevice(d) {
    if (!d) return false;
    if (d.kind === 'drum_rack') return true;
    const text = [d.name || '', d.uid || '', d.uri || '', d.id || ''].join(' ');
    return DRUM_DEVICE_RE.test(text);
  }

  function isDrumTrack(t) {
    if (!t || t.kind !== 'midi') return false;
    if ((t.devices || []).some(isDrumDevice)) return true;
    if (t.role === 'drums' || t.drumRack) return true;
    if (HX.drumKit && typeof HX.drumKit.isDrums === 'function' && HX.drumKit.isDrums(t)) return true;
    return DRUM_TRACK_RE.test(t.name || '');
  }

  function velocityFromClick(e, el) {
    if (!e || !el || typeof e.clientY !== 'number' || typeof el.getBoundingClientRect !== 'function') {
      return DEFAULT_VELOCITY;
    }
    const r = el.getBoundingClientRect();
    if (!r || !(r.height > 0)) return DEFAULT_VELOCITY;
    const frac = 1 - Math.max(0, Math.min(1, (e.clientY - r.top) / r.height));
    return Math.max(1, Math.min(127, Math.round(24 + frac * 103)));
  }

  function getAudioContext() {
    if (typeof window === 'undefined') return null;
    const Ctor = window.AudioContext || window.webkitAudioContext;
    if (!Ctor) return null;
    if (!audioCtx) {
      try { audioCtx = new Ctor(); } catch (err) { return null; }
    }
    if (audioCtx && audioCtx.state === 'suspended' && typeof audioCtx.resume === 'function') {
      audioCtx.resume().catch(() => {});
    }
    return audioCtx;
  }

  function getNoiseBuffer(ctx) {
    if (noiseBuf && noiseBuf.sampleRate === ctx.sampleRate) return noiseBuf;
    const len = Math.floor(ctx.sampleRate * 0.5);
    const buf = ctx.createBuffer(1, len, ctx.sampleRate);
    const ch = buf.getChannelData(0);
    for (let i = 0; i < len; i++) ch[i] = Math.random() * 2 - 1;
    noiseBuf = buf;
    return buf;
  }

  /* Crisp zero-latency WebAudio drum/sample preview used when disconnected OR when the MIDI track is muted
     in favor of a rendered drum stem so clicking pads always produces immediate audible feedback. */
  function playWebAudioPad(pitch, velocity, padName) {
    const ctx = getAudioContext();
    if (!ctx) return false;
    const now = ctx.currentTime;
    const gainScale = Math.max(0.08, Math.min(1, (velocity || DEFAULT_VELOCITY) / 127)) * 0.42;
    const name = String(padName || '').toLowerCase();
    const gmSlot = 36 + (((Math.round(pitch) - 36) % 16 + 16) % 16);

    const out = ctx.createGain();
    out.gain.setValueAtTime(gainScale, now);
    out.connect(ctx.destination);

    if (/kick|bd|808/.test(name) || gmSlot === 36) {
      const osc = ctx.createOscillator();
      const env = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.setValueAtTime(155, now);
      osc.frequency.exponentialRampToValueAtTime(44, now + 0.11);
      env.gain.setValueAtTime(1, now);
      env.gain.exponentialRampToValueAtTime(0.001, now + 0.26);
      osc.connect(env); env.connect(out);
      osc.start(now); osc.stop(now + 0.27);
    } else if (/snare|sd/.test(name) || gmSlot === 38 || gmSlot === 40) {
      const osc = ctx.createOscillator();
      const oEnv = ctx.createGain();
      osc.type = 'triangle';
      osc.frequency.setValueAtTime(gmSlot === 40 ? 225 : 190, now);
      osc.frequency.exponentialRampToValueAtTime(110, now + 0.08);
      oEnv.gain.setValueAtTime(0.65, now);
      oEnv.gain.exponentialRampToValueAtTime(0.001, now + 0.14);
      osc.connect(oEnv); oEnv.connect(out);
      osc.start(now); osc.stop(now + 0.15);

      const nSrc = ctx.createBufferSource();
      nSrc.buffer = getNoiseBuffer(ctx);
      const hp = ctx.createBiquadFilter();
      hp.type = 'highpass';
      hp.frequency.setValueAtTime(1400, now);
      const nEnv = ctx.createGain();
      nEnv.gain.setValueAtTime(0.75, now);
      nEnv.gain.exponentialRampToValueAtTime(0.001, now + 0.19);
      nSrc.connect(hp); hp.connect(nEnv); nEnv.connect(out);
      nSrc.start(now); nSrc.stop(now + 0.2);
    } else if (/clap|cp/.test(name) || gmSlot === 39) {
      const nSrc = ctx.createBufferSource();
      nSrc.buffer = getNoiseBuffer(ctx);
      const bp = ctx.createBiquadFilter();
      bp.type = 'bandpass';
      bp.frequency.setValueAtTime(1350, now);
      bp.Q.setValueAtTime(2.0, now);
      const nEnv = ctx.createGain();
      nEnv.gain.setValueAtTime(0.85, now);
      nEnv.gain.setValueAtTime(0.25, now + 0.01);
      nEnv.gain.setValueAtTime(0.8, now + 0.014);
      nEnv.gain.setValueAtTime(0.25, now + 0.024);
      nEnv.gain.setValueAtTime(0.75, now + 0.028);
      nEnv.gain.exponentialRampToValueAtTime(0.001, now + 0.19);
      nSrc.connect(bp); bp.connect(nEnv); nEnv.connect(out);
      nSrc.start(now); nSrc.stop(now + 0.2);
    } else if (/hat|hh|cymbal|crash|ride/.test(name) || gmSlot === 42 || gmSlot === 44 || gmSlot === 46 || gmSlot === 49 || gmSlot === 51) {
      const isLong = /open|crash|ride/.test(name) || gmSlot === 46 || gmSlot === 49 || gmSlot === 51;
      const dur = (gmSlot === 49 || gmSlot === 51 || /crash|ride/.test(name)) ? 0.38 : (isLong ? 0.26 : 0.065);
      const nSrc = ctx.createBufferSource();
      nSrc.buffer = getNoiseBuffer(ctx);
      const hp = ctx.createBiquadFilter();
      hp.type = 'highpass';
      hp.frequency.setValueAtTime(isLong ? 5600 : 7400, now);
      const nEnv = ctx.createGain();
      nEnv.gain.setValueAtTime(0.7, now);
      nEnv.gain.exponentialRampToValueAtTime(0.001, now + dur);
      nSrc.connect(hp); hp.connect(nEnv); nEnv.connect(out);
      nSrc.start(now); nSrc.stop(now + dur + 0.01);
    } else if (/stick|rim|clave/.test(name) || gmSlot === 37) {
      const osc = ctx.createOscillator();
      const env = ctx.createGain();
      osc.type = 'triangle';
      osc.frequency.setValueAtTime(880, now);
      osc.frequency.exponentialRampToValueAtTime(390, now + 0.03);
      env.gain.setValueAtTime(0.85, now);
      env.gain.exponentialRampToValueAtTime(0.001, now + 0.065);
      osc.connect(env); env.connect(out);
      osc.start(now); osc.stop(now + 0.07);
    } else if (/tom/.test(name) || gmSlot === 41 || gmSlot === 43 || gmSlot === 45 || gmSlot === 47 || gmSlot === 48 || gmSlot === 50) {
      const baseFreq = 85 + Math.max(0, gmSlot - 41) * 16;
      const osc = ctx.createOscillator();
      const env = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.setValueAtTime(baseFreq * 1.45, now);
      osc.frequency.exponentialRampToValueAtTime(baseFreq, now + 0.11);
      env.gain.setValueAtTime(0.9, now);
      env.gain.exponentialRampToValueAtTime(0.001, now + 0.22);
      osc.connect(env); env.connect(out);
      osc.start(now); osc.stop(now + 0.23);
    } else {
      const freq = 440 * Math.pow(2, (Math.max(24, Math.min(96, pitch)) - 69) / 12);
      const osc = ctx.createOscillator();
      const env = ctx.createGain();
      osc.type = 'triangle';
      osc.frequency.setValueAtTime(freq, now);
      env.gain.setValueAtTime(0.75, now);
      env.gain.exponentialRampToValueAtTime(0.001, now + 0.22);
      osc.connect(env); env.connect(out);
      osc.start(now); osc.stop(now + 0.23);
    }
    return true;
  }

  function isTrackSilencedInEngine(t) {
    if (!t) return false;
    if (t.mute) return true;
    const list = (HX.allTracks && HX.allTracks()) || (HX.S && HX.S.session && HX.S.session.tracks) || [];
    if (!t.solo && Array.isArray(list) && list.some((x) => x && x.id !== t.id && !x.isMaster && x.solo)) {
      return true;
    }
    return false;
  }

  function previewPad(trackId, note, velocity, trackObj, padName) {
    const clampedNote = Math.max(0, Math.min(127, Math.round(note)));
    const vel = Math.max(1, Math.min(127, Math.round(velocity == null ? DEFAULT_VELOCITY : velocity)));
    const args = {
      track_id: String(trackId),
      note: clampedNote,
      velocity: vel,
      duration_ms: PREVIEW_DURATION_MS,
      channel: DRUM_CHANNEL,
    };
    const t = trackObj || (HX.track && HX.track(trackId)) || null;
    if (HX.mcp && HX.mcp.connected) {
      const hasPreview = typeof HX.mcp.has === 'function'
        ? HX.mcp.has('midi_note_preview')
        : Array.isArray(HX.mcp.tools) && HX.mcp.tools.includes('midi_note_preview');
      if (hasPreview) {
        if ((t && t.real === false) || isTrackSilencedInEngine(t)) {
          playWebAudioPad(clampedNote, vel, padName);
        }
        return HX.mcp.call('midi_note_preview', args, { quiet: true }).catch(() => {
          playWebAudioPad(clampedNote, vel, padName);
          return null;
        });
      }
      playWebAudioPad(clampedNote, vel, padName);
      return Promise.resolve(null);
    }
    playWebAudioPad(clampedNote, vel, padName);
    if (HX.log) HX.log('mock', 'midi_note_preview ' + JSON.stringify(args));
    return Promise.resolve(args);
  }

  function triggerPad(t, note, velocity, padEl, padName) {
    if (!t) return Promise.resolve(null);
    const vel = Math.max(1, Math.min(127, Math.round(velocity == null ? DEFAULT_VELOCITY : velocity)));
    if (padEl) {
      padEl.classList.add('hit');
      if (padEl.style && typeof padEl.style.setProperty === 'function') {
        padEl.style.setProperty('--vel', (vel / 127).toFixed(2));
      }
      clearTimeout(padEl._flashTimer);
      padEl._flashTimer = setTimeout(() => {
        padEl.classList.remove('hit');
      }, FLASH_MS);
    }
    if (!isAudible(t.id, note)) return Promise.resolve(null);
    const info = PAD_BY_NOTE.get(note);
    return previewPad(t.id, note, vel, t, padName || (info && info.name) || '');
  }

  function collectTrackClipPitches(t) {
    const pitches = new Set();
    if (!t || !Array.isArray(t.clips)) return [];
    t.clips.forEach((c) => {
      if (!c || c.mute || !Array.isArray(c.notes)) return;
      c.notes.forEach((n) => {
        if (!n) return;
        const p = Math.round(n.pitch != null ? n.pitch : (n.note != null ? n.note : -1));
        if (p >= 0 && p <= 127) pitches.add(p);
      });
    });
    return Array.from(pitches).sort((a, b) => a - b);
  }

  /* Maps GRID_ORDER slots (0..15) to { note, label, name }. Defaults to GM 36..51; if the track defines
     t.drumRack.pads or its MIDI clips exclusively use another octave/range (e.g. 60..75), maps the pads
     to those active pitches so both playback triggers and pad clicks match the sampler's actual notes. */
  function computePadDescriptors(t) {
    if (t && t.drumRack && Array.isArray(t.drumRack.pads) && t.drumRack.pads.length) {
      const customBySlot = new Map();
      t.drumRack.pads.slice(0, 16).forEach((cp, idx) => {
        const gmBase = 36 + idx;
        const pitch = Math.max(0, Math.min(127, Math.round(cp.pitch != null ? cp.pitch : (cp.note != null ? cp.note : gmBase))));
        customBySlot.set(gmBase, {
          note: pitch,
          label: cp.label || midiNoteLabel(pitch),
          name: cp.name || (PAD_BY_NOTE.get(gmBase) || {}).name || ('Pad ' + (idx + 1)),
        });
      });
      return GRID_ORDER.map((gmNote) => customBySlot.get(gmNote) || Object.assign({}, PAD_BY_NOTE.get(gmNote)));
    }
    const distinct = collectTrackClipPitches(t);
    const anyInGm = distinct.some((p) => p >= 36 && p <= 51);
    if (!distinct.length || anyInGm) {
      return GRID_ORDER.map((gmNote) => Object.assign({}, PAD_BY_NOTE.get(gmNote)));
    }
    const minP = distinct[0];
    const bankBase = Math.max(0, Math.min(112, Math.floor(minP / 12) * 12));
    const slotMap = new Map();
    for (let i = 0; i < 16; i++) {
      const gmNote = 36 + i;
      const pitch = bankBase + i;
      const gmInfo = PAD_BY_NOTE.get(gmNote);
      slotMap.set(gmNote, {
        note: pitch,
        label: midiNoteLabel(pitch),
        name: gmInfo ? gmInfo.name : ('Sample ' + (i + 1)),
      });
    }
    /* Ensure any out-of-window distinct pitches on the track also get a dedicated pad */
    const mappedPitches = new Set(Array.from(slotMap.values()).map((v) => v.note));
    const extras = distinct.filter((p) => !mappedPitches.has(p));
    if (extras.length) {
      let ei = 0;
      for (let i = 0; i < 16 && ei < extras.length; i++) {
        const gmNote = 36 + i;
        const cur = slotMap.get(gmNote);
        if (!distinct.includes(cur.note)) {
          const p = extras[ei++];
          slotMap.set(gmNote, { note: p, label: midiNoteLabel(p), name: cur.name });
        }
      }
    }
    return GRID_ORDER.map((gmNote) => slotMap.get(gmNote));
  }

  function ensureTrackMidiNotesLoaded(t, onLoaded) {
    if (!t || !Array.isArray(t.clips) || typeof HX.loadClipNotes !== 'function') return;
    const pending = [];
    t.clips.forEach((c) => {
      if (c && c.real && c.kind === 'midi' && !c.notesLoaded && !c.loading) {
        const pr = HX.loadClipNotes(c);
        if (pr && typeof pr.then === 'function') pending.push(pr);
      }
    });
    if (pending.length && typeof onLoaded === 'function') {
      Promise.all(pending).then(() => onLoaded()).catch(() => {});
    }
  }

  function buildGrid(t) {
    const wrap = h('div.drum-rack', { 'data-track-id': String(t.id), 'aria-label': 'Drum Rack 16-pad grid' });
    const grid = h('div.dr-grid');
    const slots = [];
    const byPitch = new Map();

    function syncPadClasses() {
      const st = getState(t.id);
      const anySolo = st.soloed.size > 0;
      slots.forEach((refs) => {
        const note = refs.info.note;
        const muted = st.muted.has(note);
        const soloed = st.soloed.has(note);
        const dim = muted || (anySolo && !soloed);
        refs.pad.classList.toggle('muted', muted);
        refs.pad.classList.toggle('soloed', soloed);
        refs.pad.classList.toggle('dim', dim);
        refs.mBtn.classList.toggle('on', muted);
        refs.mBtn.setAttribute('aria-pressed', String(muted));
        refs.sBtn.classList.toggle('on', soloed);
        refs.sBtn.setAttribute('aria-pressed', String(soloed));
      });
    }

    function rebuildPitchIndex() {
      byPitch.clear();
      slots.forEach((refs) => {
        byPitch.set(refs.info.note, refs);
      });
    }

    function resolvePadForPitch(pitch) {
      const exact = byPitch.get(pitch);
      if (exact) return exact;
      if (!slots.length) return null;
      /* Octave-fold fallback into the mounted 16-pad bank so any MIDI note lights up a pad */
      let minNote = 127;
      slots.forEach((s) => { if (s.info.note < minNote) minNote = s.info.note; });
      const folded = minNote + (((pitch - minNote) % 16 + 16) % 16);
      if (byPitch.has(folded)) return byPitch.get(folded);
      const octFolded = minNote + (((pitch - minNote) % 12 + 12) % 12);
      return byPitch.get(octFolded) || slots[pitch % slots.length] || null;
    }

    const descriptors = computePadDescriptors(t);
    descriptors.forEach((info, idx) => {
      const slotRef = { info: Object.assign({}, info), pad: null, mBtn: null, sBtn: null, noteSpan: null, nameEl: null };
      const noteSpan = h('span.dr-note', null, slotRef.info.label);
      const nameEl = h('div.dr-name', null, slotRef.info.name);
      const mBtn = h('button.dr-btn.dr-m', {
        type: 'button',
        'aria-label': 'Mute ' + slotRef.info.name,
        'aria-pressed': 'false',
        'data-info': 'Mute ' + slotRef.info.name + ' (' + slotRef.info.label + ')',
        onclick: (e) => {
          if (e && e.stopPropagation) e.stopPropagation();
          toggleMute(t.id, slotRef.info.note);
          syncPadClasses();
        },
      }, 'M');
      mBtn.addEventListener('pointerdown', (e) => { if (e && e.stopPropagation) e.stopPropagation(); });

      const sBtn = h('button.dr-btn.dr-s', {
        type: 'button',
        'aria-label': 'Solo ' + slotRef.info.name,
        'aria-pressed': 'false',
        'data-info': 'Solo ' + slotRef.info.name + ' (' + slotRef.info.label + ')',
        onclick: (e) => {
          if (e && e.stopPropagation) e.stopPropagation();
          toggleSolo(t.id, slotRef.info.note);
          syncPadClasses();
        },
      }, 'S');
      sBtn.addEventListener('pointerdown', (e) => { if (e && e.stopPropagation) e.stopPropagation(); });

      const pad = h('div.dr-pad', {
        role: 'button',
        tabindex: '0',
        'data-note': String(slotRef.info.note),
        'data-pitch': String(slotRef.info.note),
        'aria-label': slotRef.info.name + ' (' + slotRef.info.label + ')',
        'data-info': slotRef.info.name + ' · ' + slotRef.info.label + ' (MIDI ' + slotRef.info.note + ') · click higher for louder, lower for softer',
      },
        h('div.dr-pad-top', null, noteSpan, h('div.dr-ctl', null, mBtn, sBtn)),
        nameEl);

      pad.addEventListener('pointerdown', (e) => {
        if (e && typeof e.button === 'number' && e.button !== 0) return;
        if (e && e.target && typeof e.target.closest === 'function' && e.target.closest('.dr-btn')) return;
        pad._lastPointerTriggerAt = Date.now();
        const vel = velocityFromClick(e, pad);
        triggerPad(t, slotRef.info.note, vel, pad, slotRef.info.name);
      });
      pad.addEventListener('click', (e) => {
        if (e && e.target && typeof e.target.closest === 'function' && e.target.closest('.dr-btn')) return;
        if (pad._lastPointerTriggerAt && (Date.now() - pad._lastPointerTriggerAt) < 450) {
          pad._lastPointerTriggerAt = 0;
          return;
        }
        const vel = velocityFromClick(e, pad);
        triggerPad(t, slotRef.info.note, vel, pad, slotRef.info.name);
      });
      pad.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          triggerPad(t, slotRef.info.note, DEFAULT_VELOCITY, pad, slotRef.info.name);
        }
      });

      slotRef.pad = pad;
      slotRef.mBtn = mBtn;
      slotRef.sBtn = sBtn;
      slotRef.noteSpan = noteSpan;
      slotRef.nameEl = nameEl;
      slots.push(slotRef);
      grid.append(pad);
    });

    function refreshDescriptorsInPlace() {
      const updated = computePadDescriptors(t);
      let changed = false;
      updated.forEach((nextInfo, i) => {
        const ref = slots[i];
        if (!ref || !nextInfo) return;
        if (ref.info.note === nextInfo.note && ref.info.label === nextInfo.label && ref.info.name === nextInfo.name) return;
        ref.info = Object.assign({}, nextInfo);
        ref.pad.setAttribute('data-note', String(nextInfo.note));
        ref.pad.setAttribute('data-pitch', String(nextInfo.note));
        ref.pad.setAttribute('aria-label', nextInfo.name + ' (' + nextInfo.label + ')');
        ref.pad.setAttribute('data-info', nextInfo.name + ' · ' + nextInfo.label + ' (MIDI ' + nextInfo.note + ') · click higher for louder, lower for softer');
        if (ref.noteSpan) ref.noteSpan.textContent = nextInfo.label;
        if (ref.nameEl) ref.nameEl.textContent = nextInfo.name;
        changed = true;
      });
      if (changed) {
        rebuildPitchIndex();
        syncPadClasses();
      }
    }

    rebuildPitchIndex();
    syncPadClasses();
    wrap.append(grid);

    const rackEntry = {
      wrap,
      track: t,
      slots,
      resolvePadForPitch,
      refreshDescriptorsInPlace,
    };
    mountedRacks.forEach((old) => {
      if (old.wrap && old.wrap.isConnected === false) mountedRacks.delete(old);
    });
    mountedRacks.add(rackEntry);
    ensureTrackMidiNotesLoaded(t, refreshDescriptorsInPlace);

    return wrap;
  }

  function clearAllPlayingHits() {
    if (!hadPlayingHits) return;
    mountedRacks.forEach((entry) => {
      if (entry.wrap && entry.wrap.isConnected === false) {
        mountedRacks.delete(entry);
        return;
      }
      entry.slots.forEach((ref) => {
        if (ref.pad.classList.contains('playing-hit')) {
          ref.pad.classList.remove('playing-hit');
          if (ref.pad.style && typeof ref.pad.style.removeProperty === 'function') {
            ref.pad.style.removeProperty('--hit-vel');
          }
        }
      });
    });
    hadPlayingHits = false;
  }

  function syncPlaybackFrame() {
    if (!mountedRacks.size) return;
    const playing = !!(HX.T && HX.T.playing);
    if (!playing) {
      clearAllPlayingHits();
      return;
    }
    if (HX.S && HX.S.ui) {
      if (HX.S.ui.bottom && HX.S.ui.bottom !== 'devices') {
        clearAllPlayingHits();
        return;
      }
      if (HX.S.ui.view && HX.S.ui.view !== 'arrange' && HX.S.ui.view !== 'daw') {
        clearAllPlayingHits();
        return;
      }
    }
    const pos = typeof HX.pos === 'function' ? HX.pos() : (HX.T && typeof HX.T.beat === 'number' ? HX.T.beat : 0);
    let anyActive = false;

    mountedRacks.forEach((entry) => {
      if (entry.wrap && entry.wrap.isConnected === false) {
        mountedRacks.delete(entry);
        return;
      }
      const t = entry.track;
      if (!t || !Array.isArray(t.clips)) return;
      const activePads = new Map();

      for (let ci = 0; ci < t.clips.length; ci++) {
        const c = t.clips[ci];
        if (!c || c.mute || c.disabled) continue;
        if (c.real && c.kind === 'midi' && !c.notesLoaded && !c.loading && typeof HX.loadClipNotes === 'function') {
          HX.loadClipNotes(c).then(() => entry.refreshDescriptorsInPlace()).catch(() => {});
          continue;
        }
        const notes = c.notes;
        if (!Array.isArray(notes) || !notes.length) continue;
        const start = Number(c.start) || 0;
        const len = Number(c.len) || 0;
        if (pos < start) continue;
        if (len > 0 && pos >= start + len) continue;
        let rel = pos - start;
        const loopSpan = Number(c.loopLen) || (c.loop && Number(c.srcLen) > 0 ? Number(c.srcLen) : 0);
        if (c.loop && loopSpan > 0) {
          rel = ((rel % loopSpan) + loopSpan) % loopSpan;
        }
        for (let ni = 0; ni < notes.length; ni++) {
          const n = notes[ni];
          if (!n || n.muted) continue;
          const nb = n.t != null ? Number(n.t) : (n.b != null ? Number(n.b) : Number(n.startRegionBeats));
          if (!Number.isFinite(nb)) continue;
          const rawDur = n.len != null ? Number(n.len) : (n.d != null ? Number(n.d) : Number(n.lengthBeats));
          const nd = Math.max(0.08, Number.isFinite(rawDur) && rawDur > 0 ? rawDur : 0.12);
          if (rel >= nb && rel < nb + nd) {
            const pitch = Math.round(n.pitch != null ? n.pitch : (n.note != null ? n.note : -1));
            if (pitch < 0 || pitch > 127) continue;
            const slotRef = entry.resolvePadForPitch(pitch);
            if (!slotRef || !isAudible(t.id, slotRef.info.note)) continue;
            const vel = Math.max(1, Math.min(127, Math.round(n.vel != null ? n.vel : (n.velocity != null ? n.velocity : 100))));
            const prev = activePads.get(slotRef.pad) || 0;
            if (vel > prev) activePads.set(slotRef.pad, vel);
          }
        }
      }

      for (let si = 0; si < entry.slots.length; si++) {
        const padEl = entry.slots[si].pad;
        const hitVel = activePads.get(padEl);
        if (hitVel) {
          anyActive = true;
          if (!padEl.classList.contains('playing-hit')) padEl.classList.add('playing-hit');
          if (padEl.style && typeof padEl.style.setProperty === 'function') {
            padEl.style.setProperty('--hit-vel', (hitVel / 127).toFixed(2));
          }
        } else if (padEl.classList.contains('playing-hit')) {
          padEl.classList.remove('playing-hit');
          if (padEl.style && typeof padEl.style.removeProperty === 'function') {
            padEl.style.removeProperty('--hit-vel');
          }
        }
      }
    });

    hadPlayingHits = anyActive;
  }

  if (typeof HX.onFrame === 'function') {
    HX.onFrame(syncPlaybackFrame);
  }
  if (typeof HX.on === 'function') {
    HX.on('transport', () => {
      if (!(HX.T && HX.T.playing)) clearAllPlayingHits();
    });
    HX.on('midiNotes', () => {
      mountedRacks.forEach((entry) => {
        if (entry.wrap && entry.wrap.isConnected === false) mountedRacks.delete(entry);
        else entry.refreshDescriptorsInPlace();
      });
    });
  }

  function decorate(t, d, body) {
    if (!t || !body || t.kind !== 'midi' || !isDrumDevice(d)) return null;
    const grid = buildGrid(t);
    if (typeof body.prepend === 'function') body.prepend(grid);
    else body.append(grid);
    return grid;
  }

  function buildCard(t) {
    const el = h('div.dev.drum-rack-dev', { 'data-drum-rack': String(t.id) });
    const title = h('div.dev-t', null,
      h('b', null, 'Drum Rack'),
      h('small', null, 'GM C1–D#2'));
    const body = h('div.dev-b');
    body.append(buildGrid(t));
    el.append(title, body);
    return el;
  }

  HX.drumRack = {
    GM_PADS,
    GRID_ORDER,
    FLASH_MS,
    DRUM_CHANNEL,
    isDrumDevice,
    isDrumTrack,
    getState,
    isAudible,
    toggleMute,
    toggleSolo,
    velocityFromClick,
    previewPad,
    triggerPad,
    syncPlaybackFrame,
    buildGrid,
    buildCard,
    decorate,
  };
})();
