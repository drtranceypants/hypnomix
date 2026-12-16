/* HypnoDAW · Interactive Frequency & EQ Guide (v1.8.0)
 * Visual 7-band mixing frequency chart + instrument EQ cheat sheet + click-free
 * band-limited pink-noise audition so producers can hear exact frequency zones.
 * Shortcut: Option+Shift+E
 */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX) return;
  const h = HX.h;

  const BANDS = [
    { id: 'sub',      range: '20–60 Hz',    fc: 42,    q: 1.4, name: 'Sub Bass',       boost: 'Club weight, 808 chest feel',      cut: 'Rumble, mic bumps, headroom waste (HPF non-bass)' },
    { id: 'punch',    range: '60–150 Hz',   fc: 100,   q: 1.4, name: 'Punch & Thump',  boost: 'Kick fundamental, bass body',      cut: 'Boominess & kick/bass masking (carve 1–2 dB)' },
    { id: 'mud',      range: '150–400 Hz',  fc: 260,   q: 1.5, name: 'Warmth / Mud',   boost: 'Acoustic warmth, snare body',      cut: 'Cloudy/muddy buildup across vocals, guitars & keys' },
    { id: 'boxy',     range: '400–1 kHz',   fc: 680,   q: 1.6, name: 'Body / Boxy',    boost: 'Bass fret growl, snare crack',     cut: 'Cardboard/honky tone on drums & rooms' },
    { id: 'presence', range: '1–4 kHz',     fc: 2400,  q: 1.5, name: 'Presence / Bite',boost: 'Vocal intelligibility, pick snap', cut: 'Ear fatigue & harsh nasal glare (2.5–3.5 kHz)' },
    { id: 'sibilance',range: '4–8 kHz',     fc: 6000,  q: 1.6, name: 'Clarity / Ess',  boost: 'Acoustic string detail, hi-hat',   cut: 'Harsh "S/T" vocal sibilance & cymbal wash' },
    { id: 'air',      range: '8–18 kHz',    fc: 12000, q: 1.1, name: 'Air & Sparkle',  boost: 'Silky vocal sheen, open master',   cut: 'Tape hiss or brittle digital fizz' },
  ];

  const INSTRUMENTS = {
    all:     { label: 'All Mix',      tips: ['High-pass everything except Kick & Bass at 80–120 Hz.', 'Cut narrow (high Q) for resonances; boost wide (low Q) for musical tone.', 'If two instruments fight, cut 2 dB from the supporting track instead of boosting the lead.'] },
    vocals:  { label: 'Vocals',       tips: ['HPF: 85–110 Hz to clear rumble & plosives.', 'De-mud: gentle −2 dB dip around 220–350 Hz.', 'Presence: +1.5 to +2.5 dB wide bell at 3–4.5 kHz · Air: +1.5 dB shelf at 10–12 kHz.'] },
    lowend:  { label: 'Kick & Bass',  tips: ['Decide who owns Sub (40–60 Hz) vs Punch (70–100 Hz) — avoid stacking both.', 'Keyed sidechain or 2 dB dynamic dip on Bass at Kick fundamental clears low-end mud.', 'Add 800 Hz–1.5 kHz growl on Bass so it translates on laptop & phone speakers.'] },
    drums:   { label: 'Drums',        tips: ['Snare body lives at 180–220 Hz; crisp crack lives at 3–5 kHz.', 'Trim 400–600 Hz on toms & overheads to remove cardboard boxiness.', 'HPF hi-hats at 300–450 Hz to keep kick/snare punch clean.'] },
    melodic: { label: 'Guitars/Keys', tips: ['HPF at 100–140 Hz so chords never crowd the Bass.', 'Carve a gentle −2 dB pocket at 2–3.5 kHz during choruses to make room for Lead Vocal.', 'Pan doubled guitars/keys wide (L/R) to leave the center open for Lead, Kick & Bass.'] },
    master:  { label: 'Master Bus',   tips: ['Keep master EQ moves subtle (±0.5 to ±1.5 dB wide shelves/bells).', 'HPF side channel (Mid/Side) at 100–120 Hz to keep sub-bass mono and club-ready.', 'Check mono compatibility and leave −1.0 dBTP ceiling for streaming AAC/MP3 encoders.'] },
  };

  const state = {
    open: false,
    inst: 'all',
    playingBandId: null,
  };

  let drawerEl = null;
  let pinkCache = null;
  let audioCtx = null;
  let noiseNode = null;
  let filterNode = null;
  let gainNode = null;

  function stopAudition() {
    state.playingBandId = null;
    if (gainNode && audioCtx) {
      try {
        const now = audioCtx.currentTime;
        gainNode.gain.cancelScheduledValues(now);
        gainNode.gain.setValueAtTime(gainNode.gain.value, now);
        gainNode.gain.linearRampToValueAtTime(0.0001, now + 0.018);
      } catch (_) {}
    }
    const oldNoise = noiseNode;
    const ctxRef = audioCtx;
    noiseNode = null;
    filterNode = null;
    gainNode = null;
    if (oldNoise) {
      setTimeout(() => {
        try { oldNoise.stop(); oldNoise.disconnect(); } catch (_) {}
        if (!noiseNode && ctxRef && ctxRef.state === 'running' && typeof ctxRef.suspend === 'function') {
          ctxRef.suspend().catch(() => {});
        }
      }, 28);
    }
  }

  function startAudition(band) {
    if (state.playingBandId === band.id) {
      stopAudition();
      render();
      return;
    }
    stopAudition();
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return;
      if (!audioCtx || audioCtx.state === 'closed') audioCtx = new Ctx();
      /* resume() rejects when the browser blocks audio: that used to be an unhandled rejection */
      if (audioCtx.state === 'suspended') Promise.resolve(audioCtx.resume()).catch(() => {});
      const sr = audioCtx.sampleRate || 48000;
      const len = sr * 2;
      /* the 2 s noise loop is the same every time: build it once per audio context, not on every click */
      let buf = pinkCache && pinkCache.ctx === audioCtx ? pinkCache.buf : null;
      if (!buf) {
      buf = audioCtx.createBuffer(1, len, sr);
      const ch = buf.getChannelData(0);
      let b0 = 0, b1 = 0, b2 = 0, b3 = 0, b4 = 0, b5 = 0, b6 = 0;
      for (let i = 0; i < len; i++) {
        const white = Math.random() * 2 - 1;
        b0 = 0.99886 * b0 + white * 0.0555179;
        b1 = 0.99332 * b1 + white * 0.0750759;
        b2 = 0.96900 * b2 + white * 0.1538520;
        b3 = 0.86650 * b3 + white * 0.3104856;
        b4 = 0.55000 * b4 + white * 0.5329522;
        b5 = -0.7616 * b5 - white * 0.0168980;
        ch[i] = (b0 + b1 + b2 + b3 + b4 + b5 + b6 + white * 0.5362) * 0.05;
        b6 = white * 0.115926;
      }
      // Crossfade loop seam (2048 samples) for seamless click-free looping
      const xf = Math.min(2048, Math.floor(len / 8));
      for (let i = 0; i < xf; i++) {
        const t = i / xf;
        ch[i] = ch[i] * t + ch[len - xf + i] * (1 - t);
      }
      pinkCache = { ctx: audioCtx, buf };
      }
      const src = audioCtx.createBufferSource();
      src.buffer = buf;
      src.loop = true;
      const bp = audioCtx.createBiquadFilter();
      bp.type = 'bandpass';
      bp.frequency.value = band.fc;
      bp.Q.value = band.q;
      const g = audioCtx.createGain();
      const now = audioCtx.currentTime;
      g.gain.setValueAtTime(0.0001, now);
      g.gain.linearRampToValueAtTime(0.16, now + 0.02); // ~ -16 dBFS safe preview
      src.connect(bp);
      bp.connect(g);
      g.connect(audioCtx.destination);
      src.start();
      noiseNode = src;
      filterNode = bp;
      gainNode = g;
      state.playingBandId = band.id;
    } catch (_) {
      state.playingBandId = null;
    }
    render();
  }

  function ensureDrawer() {
    if (drawerEl && drawerEl.isConnected) return drawerEl;
    drawerEl = h('aside.hx-eqg-drawer#hxEqGuide', {
      role: 'dialog',
      'aria-label': 'Interactive Frequency & EQ Guide',
      hidden: true,
    });
    document.body.appendChild(drawerEl);
    return drawerEl;
  }

  function render() {
    const el = ensureDrawer();
    el.hidden = !state.open;
    if (!state.open) return;

    const instKeys = Object.keys(INSTRUMENTS);
    const instBar = h('div.hx-eqg-tabs', { role: 'tablist', 'aria-label': 'Instrument EQ tips' },
      instKeys.map((k) => h('button.hx-eqg-tab' + (state.inst === k ? '.on' : ''), {
        type: 'button',
        role: 'tab',
        'aria-selected': String(state.inst === k),
        onclick: () => { state.inst = k; render(); },
      }, INSTRUMENTS[k].label)));

    const tipsBox = h('ul.hx-eqg-tips', null,
      INSTRUMENTS[state.inst].tips.map((t) => h('li', null, t)));

    const bandRows = h('div.hx-eqg-bands', null,
      BANDS.map((b) => {
        const playing = state.playingBandId === b.id;
        return h('div.hx-eqg-band' + (playing ? '.playing' : ''), { 'data-band': b.id },
          h('div.hx-eqg-band-head', null,
            h('span.hx-eqg-range', null, b.range),
            h('strong.hx-eqg-name', null, b.name),
            h('button.btn.sm' + (playing ? '.primary' : ''), {
              type: 'button',
              'data-action': 'audition-' + b.id,
              onclick: () => startAudition(b),
            }, playing ? '■ Stop' : '▶ Hear ' + (b.fc >= 1000 ? (b.fc / 1000).toFixed(1) + 'k' : b.fc + 'Hz'))),
          h('div.hx-eqg-band-notes', null,
            h('span.hx-eqg-boost', null, '+ ', b.boost),
            h('span.hx-eqg-cut', null, '− ', b.cut)));
      }));

    el.replaceChildren(
      h('div.hx-eqg-head', null,
        h('div.hx-eqg-title', null,
          h('span.hx-eqg-ico', { 'aria-hidden': 'true' }, '≈'),
          h('strong', null, 'Frequency & EQ Reference'),
          h('span.hx-eqg-kbd', null, '⌥⇧E')),
        h('button.btn.ghost.sm', { type: 'button', 'aria-label': 'Close Frequency Guide', onclick: close }, '×')),
      instBar,
      tipsBox,
      bandRows);
  }

  function open() { state.open = true; render(); }
  function close() { stopAudition(); state.open = false; render(); }
  function toggle() { if (state.open) close(); else open(); }

  function isTextEditable(el) {
    if (!el) return false;
    const tag = String(el.tagName || '').toUpperCase();
    if (tag === 'TEXTAREA') return true;
    if (tag === 'INPUT') {
      const t = String(el.type || 'text').toLowerCase();
      return !['button', 'submit', 'reset', 'checkbox', 'radio', 'range'].includes(t);
    }
    return !!el.isContentEditable;
  }

  if (typeof document !== 'undefined' && document.addEventListener) {
    document.addEventListener('keydown', (e) => {
      if (HX.modalOpen && HX.modalOpen()) return;
      if (HX.noEngineScreen && HX.noEngineScreen()) return;
      if (e.altKey && e.shiftKey && !e.metaKey && !e.ctrlKey && e.code === 'KeyE') {
        if (isTextEditable(document.activeElement)) return;
        e.preventDefault();
        toggle();
        return;
      }
      if (e.key === 'Escape' && state.open && !isTextEditable(document.activeElement)) {
        e.preventDefault();
        close();
      }
    });
  }

  function wireMenuBtn() {
    const btn = typeof document !== 'undefined' && document.getElementById('btnOptEqGuide');
    if (btn && !btn._hxEqGuideWired) {
      btn._hxEqGuideWired = true;
      btn.addEventListener('click', () => {
        if (HX.closeTopPopovers) HX.closeTopPopovers();
        toggle();
      });
    }
  }
  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wireMenuBtn);
    else wireMenuBtn();
  }

  HX.eqGuide = { open, close, toggle, stopAudition, state };
})();
