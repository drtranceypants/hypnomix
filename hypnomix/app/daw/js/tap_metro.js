/* HypnoDAW · Tap Tempo & Metronome Pattern Studio (v1.8.0)
 * Tactile tap-tempo pad with live jitter readout, ½× / 2× time buttons,
 * lookahead-scheduled WebAudio click audition (Woodblock / Beep / Rim),
 * time signatures (4/4, 3/4, 6/8, 5/4, 7/8), and explicit Apply to Session Tempo.
 * Shortcut: Option+Shift+J
 */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX) return;
  const h = (...args) => HX.h(...args);

  const METERS = {
    '4/4': { beats: 4, label: '4/4' },
    '3/4': { beats: 3, label: '3/4' },
    '6/8': { beats: 6, label: '6/8' },
    '5/4': { beats: 5, label: '5/4' },
    '7/8': { beats: 7, label: '7/8' },
  };

  const state = {
    open: false,
    bpm: 120,
    userEditedBpm: false,
    taps: [],
    jitterMs: null,
    playing: false,
    meter: '4/4',
    subdiv: 1, // 1=quarter, 2=8th, 3=triplet
    sound: 'wood', // 'wood' | 'beep' | 'rim'
    step: 0,
  };

  let drawerEl = null;
  let audioCtx = null;
  let activeClicks = [];
  let schedTimer = null;
  let nextNoteTime = 0;

  function sessionBpm() {
    const s = HX.S && HX.S.session;
    const b = Number(s && s.tempo);
    return Number.isFinite(b) && b >= 30 && b <= 300 ? b : 120;
  }

  const keyLabel = (k) => (typeof HX.prettyKey === 'function' ? HX.prettyKey(k) : k);

  /* Wake a context that is not running. Safari reports 'interrupted' (not 'suspended') after a call, a headphone
     unplug or sleep, and resume() returns a promise whose rejection must be caught. */
  function wakeAudio() {
    if (!audioCtx || audioCtx.state === 'running' || audioCtx.state === 'closed') return;
    try {
      const pr = audioCtx.resume();
      if (pr && typeof pr.catch === 'function') pr.catch(() => {});
    } catch (_) {}
  }

  function ensureAudio() {
    if (audioCtx && audioCtx.state === 'closed') audioCtx = null;
    if (!audioCtx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      try { audioCtx = new AC(); } catch (_) { audioCtx = null; return null; }
    }
    wakeAudio();
    return audioCtx;
  }

  /* The drawer is closed: give the audio output back to the system (a suspended context still counts against
     the browser's small limit of open contexts). */
  function releaseAudio() {
    const ctx = audioCtx;
    audioCtx = null;
    if (!ctx || ctx.state === 'closed' || typeof ctx.close !== 'function') return;
    try {
      const pr = ctx.close();
      if (pr && typeof pr.catch === 'function') pr.catch(() => {});
    } catch (_) {}
  }

  function playClick(time, isAccent, isSub) {
    if (!audioCtx || audioCtx.state === 'closed' || !Number.isFinite(time)) return;
    const osc = audioCtx.createOscillator();
    const gain = audioCtx.createGain();
    let freq = isAccent ? 1200 : (isSub ? 640 : 880);
    let dur = 0.045;
    if (state.sound === 'wood') {
      osc.type = 'triangle';
      freq = isAccent ? 980 : (isSub ? 520 : 740);
      dur = 0.038;
    } else if (state.sound === 'rim') {
      osc.type = 'square';
      freq = isAccent ? 1500 : (isSub ? 820 : 1120);
      dur = 0.022;
    } else {
      osc.type = 'sine';
    }
    osc.frequency.setValueAtTime(freq, time);
    gain.gain.setValueAtTime(0.0001, time);
    gain.gain.linearRampToValueAtTime(isAccent ? 0.24 : (isSub ? 0.09 : 0.16), time + 0.003);
    gain.gain.exponentialRampToValueAtTime(0.0001, time + dur);
    osc.connect(gain);
    gain.connect(audioCtx.destination);
    osc.start(time);
    osc.stop(time + dur + 0.01);
    activeClicks.push({ osc, gain });
    osc.onended = () => {
      activeClicks = activeClicks.filter((c) => c.osc !== osc);
    };
  }

  function stopQueuedClicks() {
    activeClicks.forEach((c) => {
      try { c.osc.stop(); } catch (_) {}
      try { c.osc.disconnect(); } catch (_) {}
      try { c.gain.disconnect(); } catch (_) {}
    });
    activeClicks = [];
  }

  function updateBeatDots(beatIdx) {
    if (!drawerEl) return;
    const dots = drawerEl.querySelectorAll('.hx-tm-dot');
    dots.forEach((d, i) => d.classList.toggle('lit', i === beatIdx));
  }

  let lastWakeMs = 0;
  function scheduler() {
    if (!state.playing || !audioCtx) return;
    if (audioCtx.state === 'closed') { stopMetro(); render(); return; }
    if (audioCtx.state && audioCtx.state !== 'running') {
      /* the output was interrupted or is still starting: its clock stands still, so nothing can be scheduled.
         Ask it to wake (at most twice a second) and come back on the next tick. */
      const nowMs = Date.now();
      if (nowMs - lastWakeMs > 500) { lastWakeMs = nowMs; wakeAudio(); }
      return;
    }
    const beats = (METERS[state.meter] || METERS['4/4']).beats;
    const subdiv = Math.max(1, Math.min(4, Math.round(Number(state.subdiv)) || 1));
    const bpm = Number.isFinite(state.bpm) ? Math.max(30, Math.min(300, state.bpm)) : 120;
    const totalSteps = beats * subdiv;
    const secPerStep = (60 / bpm) / subdiv;
    if (!Number.isFinite(nextNoteTime)) nextNoteTime = audioCtx.currentTime + 0.02;
    // Clamp nextNoteTime if main thread / tab was throttled so we never fire a burst of missed clicks
    if (nextNoteTime < audioCtx.currentTime - 0.05) {
      nextNoteTime = audioCtx.currentTime + 0.02;
    }
    while (nextNoteTime < audioCtx.currentTime + 0.1) {
      const curStep = state.step % totalSteps;
      const isDownbeat = curStep === 0;
      const isMainBeat = (curStep % subdiv) === 0;
      playClick(nextNoteTime, isDownbeat, !isMainBeat);
      if (isMainBeat) {
        const bIdx = Math.floor(curStep / subdiv);
        const delayMs = Math.max(0, Math.round((nextNoteTime - audioCtx.currentTime) * 1000));
        setTimeout(() => { if (state.playing && state.open) updateBeatDots(bIdx); }, delayMs);
      }
      nextNoteTime += secPerStep;
      state.step = (state.step + 1) % totalSteps;
    }
  }

  function startMetro() {
    const ctx = ensureAudio();
    if (!ctx) return;
    state.playing = true;
    state.step = 0;
    nextNoteTime = ctx.currentTime + 0.03;
    if (schedTimer) clearInterval(schedTimer);
    schedTimer = setInterval(scheduler, 25);
    render();
  }

  function stopMetro() {
    if (schedTimer) { clearInterval(schedTimer); schedTimer = null; }
    state.playing = false;
    state.step = 0;
    stopQueuedClicks();
    if (audioCtx && audioCtx.state === 'running') {
      try {
        const pr = audioCtx.suspend();
        if (pr && typeof pr.catch === 'function') pr.catch(() => {});
      } catch (_) {}
    }
    updateBeatDots(-1);
  }

  function recordTap() {
    const now = performance.now();
    if (state.taps.length && (now - state.taps[state.taps.length - 1]) > 2200) {
      state.taps = [];
      state.jitterMs = null;
    }
    state.taps.push(now);
    if (state.taps.length > 7) state.taps.shift();
    if (state.taps.length >= 2) {
      const diffs = [];
      for (let i = 1; i < state.taps.length; i++) diffs.push(state.taps[i] - state.taps[i - 1]);
      const avg = diffs.reduce((a, b) => a + b, 0) / diffs.length;
      if (avg >= 200 && avg <= 2000) {
        state.bpm = Math.round((60000 / avg) * 10) / 10;
        state.userEditedBpm = true;
        const maxDev = diffs.reduce((m, d) => Math.max(m, Math.abs(d - avg)), 0);
        state.jitterMs = Math.round(maxDev);
      } else {
        state.jitterMs = null;
      }
    }
    const ctx = ensureAudio();
    if (ctx && !state.playing) playClick(ctx.currentTime + 0.005, true, false);
    render();
  }

  async function applyBpmToSession() {
    if (typeof HX.editBlocked === 'function' && HX.editBlocked()) {
      if (HX.refuseEdit) HX.refuseEdit([]);
      return;
    }
    if (!Number.isFinite(state.bpm)) return;
    const target = Math.max(30, Math.min(300, Math.round(state.bpm * 10) / 10));
    let ok = true;
    try {
      if (HX.tempo && typeof HX.tempo.setBpm === 'function') {
        ok = await HX.tempo.setBpm(target);
      } else if (HX.S && HX.S.session) {
        HX.S.session.tempo = target;
        if (HX.emit) HX.emit('session');
      }
    } catch (err) {
      if (HX.toast) HX.toast('Could not set the session tempo: ' + ((err && err.message) || 'the engine refused the change'), 3200);
      return;
    }
    if (ok !== false && HX.toast) HX.toast('Session tempo set to ' + target.toFixed(1) + ' BPM', 2200);
  }

  function ensureDrawer() {
    if (drawerEl && drawerEl.isConnected) return drawerEl;
    drawerEl = h('aside.hx-tm-drawer#hxTapMetro', {
      role: 'dialog',
      'aria-label': 'Tap Tempo and Metronome Pattern Studio',
      hidden: true,
    });
    document.body.appendChild(drawerEl);
    return drawerEl;
  }

  function render() {
    const el = ensureDrawer();
    el.hidden = !state.open;
    if (!state.open) return;
    /* the drawer is drawn again after every tap and every menu change: put the keyboard focus back on the same
       control, or tapping with Enter / Space stops after the first tap */
    const ae = document.activeElement;
    const focusKey = (ae && el.contains(ae) && ae.getAttribute) ? (ae.getAttribute('data-fk') || ae.id || '') : '';

    const beats = (METERS[state.meter] || METERS['4/4']).beats;

    const head = h('div.hx-tm-head', null,
      h('div.hx-tm-title', null,
        h('span.hx-tm-ico', null, '⏱'),
        h('strong', null, 'Tap Tempo & Metronome Studio'),
        h('span.hx-tm-kbd', null, keyLabel('⌥⇧J'))),
      h('button.btn.sm.hx-tm-close', { type: 'button', 'aria-label': 'Close Tap Tempo Studio', 'data-fk': 'close', onclick: close }, '×'));

    const tapBtn = h('button.hx-tm-tap-zone#hxTmTapBtn', {
      type: 'button',
      onclick: recordTap,
    },
      h('span.hx-tm-bpm', null, state.bpm.toFixed(1) + ' BPM'),
      h('span.hx-tm-sub', null,
        state.taps.length >= 2 && state.jitterMs !== null
          ? ('Tapped (' + state.taps.length + ' hits · ±' + state.jitterMs + ' ms) · Click to refine')
          : ('Click repeatedly in time to tap tempo · Session: ' + sessionBpm().toFixed(1) + ' BPM')));

    const dots = h('div.hx-tm-dots', null, ...Array.from({ length: beats }, (_, i) =>
      h('span.hx-tm-dot' + (i === 0 ? '.accent' : ''), { 'aria-hidden': 'true' })));

    const cfgRow = h('div.hx-tm-row', null,
      h('div', { style: 'display:flex;align-items:center;gap:5px;' },
        h('span.hx-tm-lbl', null, 'Meter:'),
        h('select.hx-tm-sel', {
          'aria-label': 'Metronome time signature',
          'data-fk': 'meter',
          onchange: (e) => { state.meter = e.target.value; state.step = 0; render(); },
        }, ...Object.keys(METERS).map((k) => h('option', { value: k, selected: state.meter === k }, METERS[k].label)))),
      h('div', { style: 'display:flex;align-items:center;gap:5px;' },
        h('span.hx-tm-lbl', null, 'Sub:'),
        h('select.hx-tm-sel', {
          'aria-label': 'Metronome subdivision',
          'data-fk': 'subdiv',
          onchange: (e) => { state.subdiv = Number(e.target.value) || 1; state.step = 0; render(); },
        },
          h('option', { value: '1', selected: state.subdiv === 1 }, '1/4'),
          h('option', { value: '2', selected: state.subdiv === 2 }, '1/8'),
          h('option', { value: '3', selected: state.subdiv === 3 }, '1/8T'))),
      h('div', { style: 'display:flex;align-items:center;gap:5px;' },
        h('span.hx-tm-lbl', null, 'Click:'),
        h('select.hx-tm-sel', {
          'aria-label': 'Click sound',
          'data-fk': 'sound',
          onchange: (e) => { state.sound = e.target.value; },
        },
          h('option', { value: 'wood', selected: state.sound === 'wood' }, 'Woodblock'),
          h('option', { value: 'beep', selected: state.sound === 'beep' }, 'Studio Beep'),
          h('option', { value: 'rim', selected: state.sound === 'rim' }, 'Soft Rim'))));

    const actRow = h('div.hx-tm-row', null,
      h('div', { style: 'display:flex;gap:5px;flex-wrap:wrap;' },
        h('button.hx-tm-btn#hxTmPlayBtn', {
          type: 'button',
          onclick: () => { if (state.playing) { stopMetro(); render(); } else startMetro(); },
        }, state.playing ? '■ Stop Click' : '▶ Audition Click'),
        h('button.hx-tm-btn', {
          type: 'button',
          title: 'Half-time BPM',
          'data-fk': 'half',
          onclick: () => { state.bpm = Math.max(30, Math.round((state.bpm / 2) * 10) / 10); state.userEditedBpm = true; render(); },
        }, '½×'),
        h('button.hx-tm-btn', {
          type: 'button',
          title: 'Double-time BPM',
          'data-fk': 'double',
          onclick: () => { state.bpm = Math.min(300, Math.round((state.bpm * 2) * 10) / 10); state.userEditedBpm = true; render(); },
        }, '2×')),
      h('button.hx-tm-btn.prim#hxTmApplyBtn', { type: 'button', onclick: applyBpmToSession }, 'Apply BPM'));

    el.replaceChildren(head, tapBtn, dots, cfgRow, actRow);
    if (focusKey) {
      const next = Array.from(el.querySelectorAll('[data-fk], [id]')).find((n) => (n.getAttribute('data-fk') || n.id) === focusKey);
      if (next && typeof next.focus === 'function') { try { next.focus(); } catch (_) {} }
    }
  }

  function open() {
    state.bpm = sessionBpm();
    state.userEditedBpm = false;
    state.taps = [];
    state.jitterMs = null;
    state.open = true;
    render();
    return true;
  }

  function close() {
    stopMetro();
    releaseAudio();
    if (!state.open) return;
    state.open = false;
    if (drawerEl) drawerEl.hidden = true;
  }

  function toggle() {
    return state.open ? close() : open();
  }

  function isTextTyping(el) {
    if (!el) return false;
    const tag = String(el.tagName || '').toUpperCase();
    if (tag === 'TEXTAREA' || tag === 'SELECT') return true;
    if (tag === 'INPUT') {
      const t = String(el.type || 'text').toLowerCase();
      return !['button', 'submit', 'reset', 'checkbox', 'radio', 'range'].includes(t);
    }
    return !!el.isContentEditable;
  }

  document.addEventListener('keydown', (e) => {
    if ((HX.modalOpen && HX.modalOpen()) || (HX.noEngineScreen && HX.noEngineScreen())) return;
    const typing = isTextTyping(e.target);
    if (e.altKey && e.shiftKey && !e.metaKey && !e.ctrlKey && e.code === 'KeyJ' && !typing) {
      e.preventDefault();
      toggle();
      return;
    }
    if (e.key === 'Escape' && state.open && !typing) {
      e.preventDefault();
      e.stopImmediatePropagation();
      close();
    }
  });

  if (typeof HX.on === 'function') {
    HX.on('session', () => {
      /* 'session' fires for every kind of session change: only draw again when the tempo really moved */
      if (!state.open || state.userEditedBpm) return;
      const next = sessionBpm();
      if (next !== state.bpm) { state.bpm = next; render(); }
    });
  }

  function wireMenu() {
    const btn = typeof document !== 'undefined' && document.getElementById('btnOptTapMetro');
    if (btn && !btn.dataset.tmWired) {
      btn.dataset.tmWired = '1';
      btn.addEventListener('click', () => {
        if (HX.closeTopMenus) HX.closeTopMenus();
        toggle();
      });
    }
  }
  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wireMenu);
    else wireMenu();
  }

  HX.tapMetro = { open, close, toggle, isOpen: () => state.open };
})();
