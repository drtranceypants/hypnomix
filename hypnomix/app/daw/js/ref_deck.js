/* HypnoDAW · Reference Track A/B Deck (v1.8.0)
   Load up to 4 local reference tracks (WAV/MP3/FLAC) or built-in pink-noise
   tonal reference, auto-match loudness to target LUFS, jump between 4 section
   cue points, and instant-toggle Mix <-> Reference with live FFT spectrum. */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX || !HX.h) return;
  const h = HX.h;

  const CUE_NAMES = ['Intro', 'Verse', 'Chorus', 'Drop'];

  const state = {
    mode: 'mix', // 'mix' | 'ref'
    activeSlot: 0,
    matchLoudness: true,
    targetLufs: -14.0,
    trimDb: 0.0,
    playing: false,
    slots: Array.from({ length: 4 }, (_, i) => ({
      id: i,
      name: '',
      buffer: null,
      duration: 0,
      estLufs: null,
      cues: [0, 0.25, 0.5, 0.75], // normalized fractions of duration
    })),
  };

  let drawer = null;
  let audioCtx = null;
  let srcNode = null;
  let gainNode = null;
  let analyser = null;
  let rafId = 0;
  let startOffset = 0;
  let startedAt = 0;
  let scopeBins = null;
  let prevFocus = null;

  /* 'suspended' after idle, and Safari's 'interrupted' after a call or another app took the audio output */
  function wakeAudio(ctx) {
    if (!ctx || ctx.state === 'running' || ctx.state === 'closed') return;
    try { const p = ctx.resume(); if (p && typeof p.catch === 'function') p.catch(() => {}); } catch (_) {}
  }

  function ensureAudio() {
    if (audioCtx && audioCtx.state === 'closed') {
      /* the shared context was closed elsewhere: its nodes are dead, so start again on a new one */
      stopSource();
      if (window.__hxSharedAudioCtx === audioCtx) window.__hxSharedAudioCtx = null;
      audioCtx = null;
      gainNode = null;
      analyser = null;
      scopeBins = null;
    }
    if (audioCtx) {
      wakeAudio(audioCtx);
      return audioCtx;
    }
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return null;
    const shared = window.__hxSharedAudioCtx;
    try {
      audioCtx = (shared && shared.state !== 'closed') ? shared : new Ctx();
    } catch (_) {
      audioCtx = null;
      return null;
    }
    window.__hxSharedAudioCtx = audioCtx;
    wakeAudio(audioCtx);
    gainNode = audioCtx.createGain();
    /* start silent: the level fades up to the matched gain, never a full-level burst of the unmatched file */
    gainNode.gain.value = 0;
    analyser = audioCtx.createAnalyser();
    analyser.fftSize = 1024;
    analyser.smoothingTimeConstant = 0.78;
    gainNode.connect(analyser);
    analyser.connect(audioCtx.destination);
    return audioCtx;
  }

  function estimateBufferLufs(buf) {
    if (!buf || !buf.length) return -24.0;
    const ch = buf.numberOfChannels;
    let totalMeanSq = 0;
    const step = Math.max(1, Math.floor(buf.length / 48000));
    for (let c = 0; c < ch; c++) {
      const data = buf.getChannelData(c);
      let sumSq = 0;
      let count = 0;
      for (let i = 0; i < data.length; i += step) {
        const s = data[i];
        sumSq += s * s;
        count++;
      }
      totalMeanSq += sumSq / Math.max(1, count);
    }
    if (totalMeanSq <= 1e-12) return -60.0;
    // BS.1770 stereo sum (-0.691 + 10*log10(sum_ch mean_sq))
    return Math.round((-0.691 + 10 * Math.log10(totalMeanSq)) * 10) / 10;
  }

  function computedGainDb(slot) {
    let g = state.trimDb;
    if (state.matchLoudness && slot && Number.isFinite(slot.estLufs)) {
      g += Math.max(-18, Math.min(18, state.targetLufs - slot.estLufs));
    }
    return Math.round(g * 10) / 10;
  }

  function applyGain() {
    if (!gainNode || !audioCtx) return;
    const slot = state.slots[state.activeSlot];
    const db = state.mode === 'ref' ? computedGainDb(slot) : -96;
    const lin = (db <= -90 || !Number.isFinite(db)) ? 0.0 : Math.pow(10, db / 20);
    try { gainNode.gain.setTargetAtTime(lin, audioCtx.currentTime, 0.015); } catch (_) {}
  }

  /* where the reference is right now, in seconds from its start (it loops) */
  function playheadSec() {
    const slot = state.slots[state.activeSlot];
    if (!state.playing || !audioCtx || !slot || !(slot.duration > 0)) return startOffset;
    const t = (startOffset + (audioCtx.currentTime - startedAt)) % slot.duration;
    return Number.isFinite(t) && t >= 0 ? t : 0;
  }

  /* Stop keeps the place, so Play carries on from there instead of jumping back */
  function pausePlayback() {
    startOffset = playheadSec();
    stopSource();
  }

  function stopSource() {
    if (srcNode) {
      try { srcNode.stop(); } catch (_) {}
      try { srcNode.disconnect(); } catch (_) {}
      srcNode = null;
    }
    state.playing = false;
    if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
  }

  function playSlot(offsetSec) {
    const slot = state.slots[state.activeSlot];
    if (!slot || !slot.buffer) {
      if (HX.toast) HX.toast('Load a reference audio file or Pink Noise calibration first', 2200);
      return;
    }
    const ctx = ensureAudio();
    if (!ctx) return;
    stopSource();
    srcNode = ctx.createBufferSource();
    srcNode.buffer = slot.buffer;
    srcNode.loop = true;
    srcNode.connect(gainNode);
    const dur = Number.isFinite(slot.duration) ? slot.duration : 0;
    startOffset = Math.max(0, Math.min(dur - 0.05, Number(offsetSec) || 0));
    startedAt = ctx.currentTime;
    srcNode.start(0, startOffset);
    state.playing = true;
    applyGain();
    drawScope();
    if (drawer && !drawer.hidden) render();
  }

  function loadPinkNoiseCalibration() {
    const ctx = ensureAudio();
    if (!ctx) return;
    const sr = ctx.sampleRate || 48000;
    const len = sr * 6;
    const buf = ctx.createBuffer(2, len, sr);
    for (let c = 0; c < 2; c++) {
      const out = buf.getChannelData(c);
      let b0 = 0, b1 = 0, b2 = 0, b3 = 0, b4 = 0, b5 = 0, b6 = 0;
      for (let i = 0; i < len; i++) {
        const w = Math.random() * 2 - 1;
        b0 = 0.99886 * b0 + w * 0.0555179;
        b1 = 0.99332 * b1 + w * 0.0750759;
        b2 = 0.96900 * b2 + w * 0.1538520;
        b3 = 0.86650 * b3 + w * 0.3104856;
        b4 = 0.55000 * b4 + w * 0.5329522;
        b5 = -0.7616 * b5 - w * 0.0168980;
        out[i] = (b0 + b1 + b2 + b3 + b4 + b5 + b6 + w * 0.5362) * 0.05;
        b6 = w * 0.115926;
      }
    }
    const slot = state.slots[state.activeSlot];
    const wasPlaying = state.playing;
    slot.name = 'Pink Noise (-3 dB/oct Ref)';
    slot.url = '';
    slot.buffer = buf;
    slot.duration = buf.duration;
    slot.estLufs = estimateBufferLufs(buf);
    slot.cues = [0, 0.25, 0.5, 0.75];
    if (HX.toast) HX.toast('Loaded Pink Noise tonal calibration (' + slot.estLufs + ' LUFS)', 2000);
    /* the old audio in this slot was still the one playing: switch to what was just loaded */
    if (wasPlaying) playSlot(0);
    else { startOffset = 0; if (drawer && !drawer.hidden) render(); }
  }

  async function loadFileIntoSlot(file, slotIdx) {
    if (!file) return;
    const ctx = ensureAudio();
    if (!ctx) return;
    const idx = slotIdx != null ? slotIdx : state.activeSlot;
    const ab = await file.arrayBuffer();
    const buf = await ctx.decodeAudioData(ab);
    if (!buf || !(buf.duration > 0)) throw new Error('the file holds no audio');
    const slot = state.slots[idx];
    if (!slot) return;
    slot.name = String(file.name || 'Reference').replace(/\.[^.]+$/, '');
    slot.buffer = buf;
    slot.duration = buf.duration;
    slot.estLufs = estimateBufferLufs(buf);
    slot.cues = [0, 0.25, 0.5, 0.75];
    slot.url = '';
    if (HX.toast) HX.toast('Loaded reference: ' + slot.name + ' (' + slot.estLufs + ' LUFS)', 2200);
    /* the old audio in this slot was still the one playing: switch to what was just loaded */
    if (idx === state.activeSlot && state.playing) playSlot(0);
    else {
      if (idx === state.activeSlot) startOffset = 0;
      if (drawer && !drawer.hidden) render();
    }
  }

  /* Files the chat holds ("Use as reference"): each into an empty slot, else over the last ones, and the deck opens */
  async function loadUrls(files, opts) {
    const list = (files || []).filter((f) => f && f.url).slice(0, state.slots.length);
    if (!list.length) return 0;
    let first = -1;
    for (const f of list) {
      const same = state.slots.findIndex((s) => s.url === f.url);
      const free = state.slots.findIndex((s) => !s.buffer);
      const idx = same >= 0 ? same : (free >= 0 ? free : state.slots.length - 1);
      const r = await fetch(f.url, { credentials: 'same-origin' });
      if (!r.ok) throw new Error('the copy of ' + f.name + ' is no longer there');
      const ab = await r.arrayBuffer();
      await loadFileIntoSlot({ name: f.name, arrayBuffer: () => Promise.resolve(ab) }, idx);
      state.slots[idx].url = f.url;
      if (first < 0) first = idx;
    }
    if (!state.playing && first >= 0) { state.activeSlot = first; startOffset = 0; }
    if (!(opts && opts.quiet)) open();
    else if (drawer && !drawer.hidden) render();
    return list.length;
  }

  /* The song's reference is remembered: an empty deck begins with it */
  let askedFor = '';
  async function loadRemembered() {
    const song = String((HX.S && HX.S.session && HX.S.session.name) || '');
    if (!HX.api || !HX.api.inApp || askedFor === song || state.slots.some((s) => s.buffer)) return;
    askedFor = song;
    try {
      const r = await HX.api.get('/api/chat/attachments?song=' + encodeURIComponent(song));
      const ref = r && r.reference;
      if (ref && ref.attachment_id && !state.slots.some((s) => s.buffer)) {
        await loadUrls([{ name: ref.name, url: '/api/chat/attachments/audio?id=' + encodeURIComponent(ref.attachment_id) }], { quiet: true });
      }
    } catch (_) { /* the copy is gone: the deck stays empty, as it says */ }
  }

  let prevMasterMuted = null;
  let prevMasterSessionKey = null;

  function currentSessionKey() {
    const S = HX.S || {};
    return (S.session && (S.session.path || S.session.name)) || 'default';
  }

  function syncMixMuteForAB(muteMix) {
    const S = HX.S || {};
    const master = (HX.allTracks ? HX.allTracks() : (S.tracks || [])).find((t) => t && t.isMaster);
    const sKey = currentSessionKey();
    if (muteMix) {
      if (prevMasterMuted === null && master) {
        prevMasterMuted = !!master.mute;
        prevMasterSessionKey = sKey;
        if (!master.mute) {
          master.mute = true;
          if (HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function') {
            HX.mcp.call('track_set_mute', { id: String(master.id), value: true }).catch(() => {
              master.mute = false;
              prevMasterMuted = null;
              prevMasterSessionKey = null;
              if (HX.toast) HX.toast('Could not mute DAW master for Reference A/B', 2400);
              if (HX.emit) HX.emit('session');
            });
          }
          if (HX.emit) HX.emit('session');
        }
      }
    } else if (prevMasterMuted !== null && master) {
      const restore = prevMasterMuted;
      const sameSession = prevMasterSessionKey === sKey;
      prevMasterMuted = null;
      prevMasterSessionKey = null;
      if (sameSession && master.mute !== restore) {
        master.mute = restore;
        if (HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function') {
          HX.mcp.call('track_set_mute', { id: String(master.id), value: restore }).catch(() => {
            if (HX.toast) HX.toast('Could not restore DAW master mute state', 2400);
          });
        }
        if (HX.emit) HX.emit('session');
      }
    }
  }

  window.addEventListener('beforeunload', () => {
    if (prevMasterMuted !== null) syncMixMuteForAB(false);
  });
  if (typeof HX.on === 'function') {
    HX.on('session', () => {
      if (prevMasterMuted !== null && prevMasterSessionKey && prevMasterSessionKey !== currentSessionKey()) {
        prevMasterMuted = null;
        prevMasterSessionKey = null;
        state.mode = 'mix';
        /* back to the mix for real: silence the reference and show A as the active side */
        applyGain();
        if (drawer && !drawer.hidden) render();
      }
    });
  }

  function setMode(nextMode) {
    state.mode = nextMode === 'ref' ? 'ref' : 'mix';
    syncMixMuteForAB(state.mode === 'ref');
    applyGain();
    if (state.mode === 'ref' && !state.playing && state.slots[state.activeSlot].buffer) {
      playSlot(startOffset);
    }
    if (drawer && !drawer.hidden) render();
  }

  function toggleMode() {
    setMode(state.mode === 'mix' ? 'ref' : 'mix');
  }

  function scheduleScope() {
    if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
    if (!drawer || drawer.hidden) return;
    drawScope();
  }

  function drawScope() {
    rafId = 0;
    if (!drawer || drawer.hidden) return;
    const canvas = drawer.querySelector('#hxRefCanvas');
    if (!canvas) return;
    const ctx2d = canvas.getContext('2d');
    if (!ctx2d) return;
    const targetW = canvas.clientWidth || 520;
    const targetH = canvas.clientHeight || 92;
    if (canvas.width !== targetW) canvas.width = targetW;
    if (canvas.height !== targetH) canvas.height = targetH;
    const w = canvas.width;
    const ht = canvas.height;
    ctx2d.clearRect(0, 0, w, ht);

    // Subtle dB grid
    ctx2d.strokeStyle = 'rgba(148,163,184,0.14)';
    ctx2d.lineWidth = 1;
    for (let i = 1; i < 4; i++) {
      const y = (ht * i) / 4;
      ctx2d.beginPath(); ctx2d.moveTo(0, y); ctx2d.lineTo(w, y); ctx2d.stroke();
    }

    if (analyser && state.playing) {
      if (!scopeBins || scopeBins.length !== analyser.frequencyBinCount) scopeBins = new Uint8Array(analyser.frequencyBinCount);
      const bins = scopeBins;
      analyser.getByteFrequencyData(bins);
      ctx2d.beginPath();
      ctx2d.moveTo(0, ht);
      const maxBin = Math.min(bins.length, 320);
      for (let i = 0; i < maxBin; i++) {
        const x = (Math.log10(1 + i) / Math.log10(maxBin)) * w;
        const y = ht - (bins[i] / 255) * (ht - 8);
        ctx2d.lineTo(x, y);
      }
      ctx2d.lineTo(w, ht);
      ctx2d.closePath();
      ctx2d.fillStyle = state.mode === 'ref' ? 'rgba(14,165,233,0.32)' : 'rgba(245,158,11,0.28)';
      ctx2d.fill();
      ctx2d.strokeStyle = state.mode === 'ref' ? '#38bdf8' : '#fbbf24';
      ctx2d.lineWidth = 1.6;
      ctx2d.stroke();
      rafId = requestAnimationFrame(drawScope);
    } else {
      ctx2d.fillStyle = '#64748b';
      ctx2d.font = '11px monospace';
      ctx2d.fillText('Load a reference track or Pink Noise to compare tonal balance & loudness', 12, ht / 2 + 4);
    }
  }

  function ensureDrawer() {
    if (drawer) return drawer;
    drawer = h('section.hx-ref-drawer', {
      id: 'refDeckDrawer',
      role: 'region',
      'aria-label': 'Reference Track A/B Deck',
      hidden: true,
    });
    document.body.appendChild(drawer);
    return drawer;
  }

  function render() {
    const d = ensureDrawer();
    const slot = state.slots[state.activeSlot];
    const gainDb = computedGainDb(slot);

    const fileInput = h('input', {
      id: 'hxRefFileInput',
      type: 'file',
      accept: 'audio/*',
      hidden: true,
      onchange: (e) => {
        const f = e.target.files && e.target.files[0];
        if (f) {
          loadFileIntoSlot(f, state.activeSlot).catch((err) => {
            if (HX.toast) HX.toast('Could not decode reference audio: ' + ((err && err.message) || 'unsupported format'), 3000);
          });
        }
        e.target.value = '';
      },
    });

    const head = h('div.hx-ref-head', null,
      h('span.hx-ref-title', null, 'Reference Track A/B', h('span.hx-ref-badge', null, state.mode === 'ref' ? 'REF' : 'MIX')),
      h('span.hx-ref-spacer'),
      h('button.hx-ref-btn', { type: 'button', id: 'hxRefLoadBtn', onclick: () => fileInput.click() }, '+ Load Audio…'),
      h('button.hx-ref-btn', { type: 'button', id: 'hxRefPinkBtn', onclick: loadPinkNoiseCalibration }, 'Pink Noise'),
      h('button.hx-ref-btn', { type: 'button', id: 'hxRefCloseBtn', 'aria-label': 'Close Reference Deck', onclick: close }, '✕'),
      fileInput,
    );

    const abBar = h('div.hx-ref-ab-bar', null,
      h('button.hx-ref-ab-btn' + (state.mode === 'mix' ? '.is-active' : ''), {
        id: 'hxRefModeMix', type: 'button', onclick: () => setMode('mix'),
      }, 'A · Your Mix'),
      h('button.hx-ref-ab-btn.is-ref' + (state.mode === 'ref' ? '.is-active' : ''), {
        id: 'hxRefModeRef', type: 'button', onclick: () => setMode('ref'),
      }, 'B · Reference' + (slot.name ? ' (' + slot.name.slice(0, 14) + ')' : '')),
      h('button.hx-ref-btn' + (state.playing ? '.on' : ''), {
        id: 'hxRefPlayBtn', type: 'button', onclick: () => (state.playing ? (pausePlayback(), render()) : playSlot(startOffset)),
      }, state.playing ? '■ Stop' : '▶ Play Ref'),
    );

    const slotsEl = h('div.hx-ref-slots', null,
      ...state.slots.map((s, idx) => h('button.hx-ref-slot' + (idx === state.activeSlot ? '.is-sel' : ''), {
        type: 'button',
        'data-ref-slot': String(idx),
        onclick: () => {
          state.activeSlot = idx;
          if (state.playing && s.buffer) playSlot(0);
          else applyGain();
          render();
        },
      },
        h('span.hx-ref-slot-num', null, 'Ref ' + (idx + 1)),
        h('span.hx-ref-slot-name', null, s.name || 'Empty slot'),
        h('span.hx-ref-slot-lufs', null, s.estLufs != null ? s.estLufs + ' LUFS' : '—'),
      )),
    );

    const scopeWrap = h('div.hx-ref-scope-wrap', null,
      h('canvas.hx-ref-canvas', { id: 'hxRefCanvas' }),
      h('span.hx-ref-scope-meta', null,
        slot.estLufs != null
          ? `Ref ${slot.estLufs} LUFS · Gain ${gainDb >= 0 ? '+' : ''}${gainDb} dB`
          : 'Reference FFT Spectrum'),
    );

    const matchChk = h('input', {
      id: 'hxRefMatchChk',
      type: 'checkbox',
      checked: state.matchLoudness,
      onchange: (e) => { state.matchLoudness = !!e.target.checked; applyGain(); render(); },
    });
    const trimRange = h('input', {
      id: 'hxRefTrim',
      type: 'range', min: '-18', max: '12', step: '0.5', value: String(state.trimDb),
      'aria-label': 'Reference trim dB',
      oninput: (e) => { state.trimDb = Number(e.target.value) || 0; applyGain(); const v = d.querySelector('#hxRefTrimVal'); if (v) v.textContent = (state.trimDb >= 0 ? '+' : '') + state.trimDb.toFixed(1) + ' dB'; },
    });

    const cuesEl = h('div.hx-ref-cues', null,
      h('span', null, 'Cues:'),
      ...CUE_NAMES.map((lbl, ci) => h('button.hx-ref-btn', {
        type: 'button',
        'data-ref-cue': String(ci),
        title: 'Jump to ' + lbl + ' (Shift+click to store current position)',
        onclick: (e) => {
          if (!slot.buffer) return;
          if (!(slot.duration > 0)) return;
          if (e.shiftKey && state.playing && audioCtx) {
            const elapsed = playheadSec();
            slot.cues[ci] = Math.max(0, Math.min(1, elapsed / slot.duration));
            if (HX.toast) HX.toast('Saved ' + lbl + ' cue at ' + elapsed.toFixed(1) + 's', 1500);
          } else {
            const frac = Number(slot.cues[ci]);
            playSlot((Number.isFinite(frac) ? frac : 0) * slot.duration);
          }
        },
      }, lbl)),
    );

    const controlsRow = h('div.hx-ref-row', null,
      h('label', { style: { display: 'inline-flex', alignItems: 'center', gap: '5px', cursor: 'pointer' } },
        matchChk, 'Match Loudness (' + state.targetLufs + ' LUFS)'),
      h('label', { style: { display: 'inline-flex', alignItems: 'center', gap: '5px' } },
        'Trim', trimRange, h('span', { id: 'hxRefTrimVal' }, (state.trimDb >= 0 ? '+' : '') + state.trimDb.toFixed(1) + ' dB')),
    );

    /* the drawer is rebuilt on every change: put the keyboard focus back on the same control */
    const act = document.activeElement;
    let focusSel = '';
    if (act && d.contains(act)) {
      if (act.id) focusSel = '#' + act.id;
      else if (act.dataset && act.dataset.refSlot != null) focusSel = '[data-ref-slot="' + act.dataset.refSlot + '"]';
      else if (act.dataset && act.dataset.refCue != null) focusSel = '[data-ref-cue="' + act.dataset.refCue + '"]';
    }
    d.replaceChildren(head, h('div.hx-ref-body', null, abBar, slotsEl, scopeWrap, controlsRow, cuesEl));
    if (focusSel) {
      const again = d.querySelector(focusSel);
      if (again && typeof again.focus === 'function') { try { again.focus({ preventScroll: true }); } catch (_) {} }
    }
    scheduleScope();
  }

  function open() {
    const d = ensureDrawer();
    if (d.hidden) {
      const a = document.activeElement;
      prevFocus = (a && a !== document.body && !d.contains(a)) ? a : null;
    }
    d.hidden = false;
    render();
    loadRemembered();
  }

  function close() {
    pausePlayback();
    state.mode = 'mix';
    syncMixMuteForAB(false);
    applyGain();
    if (drawer) {
      /* a hidden drawer must not keep the keyboard focus: app shortcuts would act as if a field were in use */
      const a = document.activeElement;
      const hadFocus = !!(a && drawer.contains(a));
      drawer.hidden = true;
      if (hadFocus) {
        try { a.blur(); } catch (_) {}
        if (prevFocus && prevFocus.isConnected && typeof prevFocus.focus === 'function') {
          try { prevFocus.focus({ preventScroll: true }); } catch (_) {}
        }
      }
    }
    prevFocus = null;
  }

  function toggle() {
    if (drawer && !drawer.hidden) close();
    else open();
  }

  function hasHigherModalOpen() {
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
    if (e.altKey && e.shiftKey && !e.metaKey && !e.ctrlKey && e.code === 'KeyR') {
      const t = e.target;
      if (t && (/^(INPUT|TEXTAREA|SELECT)$/i.test(t.tagName || '') || t.isContentEditable)) return;
      e.preventDefault();
      toggle();
    }
  });

  function wireMenu() {
    const optBtn = document.getElementById('btnOptRefDeck');
    if (optBtn && !optBtn.dataset.hxRefWired) {
      optBtn.dataset.hxRefWired = '1';
      optBtn.addEventListener('click', toggle);
    }
  }
  /* when this file loads after the page is ready, DOMContentLoaded has already gone by */
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wireMenu);
  else wireMenu();

  HX.refDeck = {
    open,
    close,
    toggle,
    isOpen: () => !!(drawer && !drawer.hidden),
    setMode,
    toggleMode,
    loadPinkNoiseCalibration,
    loadUrls,
    getState: () => state,
  };
})();
