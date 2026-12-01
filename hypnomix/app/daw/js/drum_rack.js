/* HypnoMix · 16-Pad Drum Rack UI (GM drum map C1–D#2, MIDI 36–51) in the Device panel.
   Renders a 4×4 MPC-style pad grid when a MIDI track has a drum kit (a-fluidsynth / hx-sampler)
   or is a drum track. Each pad shows its drum name, note, Mute (M), Solo (S), and velocity-sensitive
   click trigger with visual flash feedback. Preview notes fire midi_note_preview (read-only) over
   MCP or mock without marking the session dirty. */
(function () {
  'use strict';
  const HX = window.HX;
  const h = HX.h;

  const FLASH_MS = 140;
  const DEFAULT_VELOCITY = 100;
  const DRUM_CHANNEL = 10;
  const PREVIEW_DURATION_MS = 200;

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

  /* MPC / Ableton 4×4 display order: top row C2–D#2 (48–51), bottom row C1–D#1 (36–39) */
  const GRID_ORDER = [
    48, 49, 50, 51,
    44, 45, 46, 47,
    40, 41, 42, 43,
    36, 37, 38, 39,
  ];
  const PAD_BY_NOTE = new Map(GM_PADS.map((p) => [p.note, p]));

  /* per-track mute/solo state (UI audition state, never dirties session) */
  const trackStates = new Map();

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

  const DRUM_DEVICE_RE = /\b(a-fluidsynth|fluidsynth|hx-sampler|drum\s*rack|drum\s*kit|drumkit)\b/i;
  const DRUM_TRACK_RE = /(^|[^a-z])(drums?|kit|kick|snare|hats?|hi-?hat|claps?|perc(ussion)?|toms?|cymbals?|beat|808)([^a-z]|$)/i;

  function isDrumDevice(d) {
    if (!d) return false;
    if (d.kind === 'drum_rack') return true;
    const text = [d.name || '', d.uid || '', d.id || ''].join(' ');
    return DRUM_DEVICE_RE.test(text);
  }

  function isDrumTrack(t) {
    if (!t || t.kind !== 'midi') return false;
    if ((t.devices || []).some(isDrumDevice)) return true;
    if (t.role === 'drums') return true;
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

  function previewPad(trackId, note, velocity) {
    const vel = Math.max(1, Math.min(127, Math.round(velocity == null ? DEFAULT_VELOCITY : velocity)));
    const args = {
      track_id: String(trackId),
      note: Math.max(0, Math.min(127, Math.round(note))),
      velocity: vel,
      duration_ms: PREVIEW_DURATION_MS,
      channel: DRUM_CHANNEL,
    };
    if (HX.mcp && HX.mcp.connected) {
      const hasPreview = typeof HX.mcp.has === 'function'
        ? HX.mcp.has('midi_note_preview')
        : Array.isArray(HX.mcp.tools) && HX.mcp.tools.includes('midi_note_preview');
      if (hasPreview) {
        return HX.mcp.call('midi_note_preview', args, { quiet: true });
      }
      return Promise.resolve(null);
    }
    if (HX.log) HX.log('mock', 'midi_note_preview ' + JSON.stringify(args));
    return Promise.resolve(args);
  }

  function triggerPad(t, note, velocity, padEl) {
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
    return previewPad(t.id, note, vel);
  }

  function buildGrid(t) {
    const wrap = h('div.drum-rack', { 'data-track-id': String(t.id), 'aria-label': 'Drum Rack 16-pad grid' });
    const grid = h('div.dr-grid');
    const padEls = new Map();

    function syncPadClasses() {
      const st = getState(t.id);
      const anySolo = st.soloed.size > 0;
      padEls.forEach((refs, note) => {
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

    GRID_ORDER.forEach((note) => {
      const info = PAD_BY_NOTE.get(note);
      const mBtn = h('button.dr-btn.dr-m', {
        type: 'button',
        'aria-label': 'Mute ' + info.name,
        'aria-pressed': 'false',
        'data-info': 'Mute ' + info.name + ' (' + info.label + ')',
        onclick: (e) => {
          if (e && e.stopPropagation) e.stopPropagation();
          toggleMute(t.id, note);
          syncPadClasses();
        },
      }, 'M');
      const sBtn = h('button.dr-btn.dr-s', {
        type: 'button',
        'aria-label': 'Solo ' + info.name,
        'aria-pressed': 'false',
        'data-info': 'Solo ' + info.name + ' (' + info.label + ')',
        onclick: (e) => {
          if (e && e.stopPropagation) e.stopPropagation();
          toggleSolo(t.id, note);
          syncPadClasses();
        },
      }, 'S');
      const pad = h('div.dr-pad', {
        role: 'button',
        tabindex: '0',
        'data-note': String(note),
        'aria-label': info.name + ' (' + info.label + ')',
        'data-info': info.name + ' · ' + info.label + ' (MIDI ' + note + ') · click higher for louder, lower for softer',
      },
        h('div.dr-pad-top', null, h('span.dr-note', null, info.label), h('div.dr-ctl', null, mBtn, sBtn)),
        h('div.dr-name', null, info.name));
      pad.addEventListener('click', (e) => {
        const vel = velocityFromClick(e, pad);
        triggerPad(t, note, vel, pad);
      });
      pad.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          triggerPad(t, note, DEFAULT_VELOCITY, pad);
        }
      });
      padEls.set(note, { pad, mBtn, sBtn });
      grid.append(pad);
    });

    syncPadClasses();
    wrap.append(grid);
    return wrap;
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
    buildGrid,
    buildCard,
    decorate,
  };
})();
