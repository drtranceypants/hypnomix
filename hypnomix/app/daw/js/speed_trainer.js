/* HypnoDAW — BPM Speed Trainer & Practice Loop Drawer (v1.8.0)
   Shortcut: ⌥⇧B · Menu: Options ▾ → BPM Speed Trainer…
   Instant 50%/75%/85%/100% practice speed buttons plus progressive BPM ramp
   that steps tempo up cleanly on loop wraps using HX.tempo.setBpm. */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});
  const h = HX.h;

  const state = {
    open: false,
    running: false,
    songBpm: 120,
    startBpm: 90,
    targetBpm: 120,
    stepBpm: 4,
    everyBars: 4,
    barsCounted: 0,
    lastBeat: -1,
    activePct: 100,
    capturedSession: null,
    lastApplied: null,   // the tempo the trainer last set; null when it has not touched this session's tempo
  };

  let drawer = null;
  let startInp = null, targetInp = null, stepInp = null, barsInp = null;
  let statusTxt = null, curTxt = null, barFill = null, runBtn = null;
  let pctBtns = [];
  let pollId = 0;
  let applyInFlight = 0;

  function currentSessionBpm() {
    const S = HX.S || {};
    const b = Number((S.session && S.session.tempo) || S.tempo);
    return (Number.isFinite(b) && b >= 20 && b <= 300) ? b : 120;
  }

  const keyLabel = (k) => (typeof HX.prettyKey === 'function' ? HX.prettyKey(k) : k);

  /* A song with a tempo map has no single tempo to slow down: setting one would change only the bar at the playhead. */
  function manyTempos() {
    if (!(HX.grid && HX.grid.many && HX.grid.many())) return false;
    if (HX.toast) HX.toast('This song has more than one tempo. The speed trainer works in songs that keep one tempo.', 4200);
    return true;
  }

  /* Returns false when the value is not a real tempo (never send NaN to the engine). */
  function applyBpm(bpm) {
    const n = Number(bpm);
    if (!Number.isFinite(n)) return false;
    const clamped = Math.max(20, Math.min(300, Math.round(n * 10) / 10));
    state.lastApplied = clamped;
    try {
      if (HX.tempo && typeof HX.tempo.setBpm === 'function') {
        const done = HX.tempo.setBpm(clamped);
        if (done && typeof done.then === 'function') {
          /* the engine answers a moment later: until then the old tempo on screen is not a change made by hand */
          applyInFlight++;
          const settle = () => { applyInFlight = Math.max(0, applyInFlight - 1); };
          done.then(settle, settle);
        }
      } else if (HX.S && HX.S.session) {
        HX.S.session.tempo = clamped;
        if (HX.emit) HX.emit('session');
      }
    } catch (_) {}
    syncDisplay();
    return true;
  }

  /* The trainer changes the session tempo itself, so it has to remember the song's own tempo to come back to.
     Take a new reading when the session is another one, and when the tempo is no longer the one the trainer
     last set (the tempo was changed by hand since): Restore and 100% must never bring back an old tempo. */
  function captureSongBpm() {
    if (state.running) return;
    const tag = sessionTag();
    const cur = currentSessionBpm();
    const movedByHand = applyInFlight > 0 ? false : (state.lastApplied == null
      ? Math.abs(cur - state.songBpm) > 0.05
      : Math.abs(cur - state.lastApplied) > 0.05);
    if (state.capturedSession === tag && !movedByHand) return;
    state.capturedSession = tag;
    state.lastApplied = null;
    state.songBpm = cur;
    state.targetBpm = cur;
    state.startBpm = Math.max(20, Math.min(cur, Math.max(40, Math.round(cur * 0.75))));
    state.activePct = 100;
    if (startInp) startInp.value = String(state.startBpm);
    if (targetInp) targetInp.value = String(state.targetBpm);
  }

  function setPracticePct(pct) {
    const p = Number(pct);
    if (!Number.isFinite(p) || p <= 0) return;
    if (manyTempos()) return;
    stopRamp();
    captureSongBpm();
    state.activePct = p;
    const next = Math.max(20, Math.min(300, Math.round(state.songBpm * (p / 100) * 10) / 10));
    applyBpm(next);
    if (HX.toast) HX.toast('Practice speed: ' + p + '% (' + next + ' BPM)', 1600);
  }

  function syncDisplay() {
    const cur = currentSessionBpm();
    if (curTxt) curTxt.textContent = cur.toFixed(1) + ' / ' + state.targetBpm.toFixed(1) + ' BPM';
    if (barFill) {
      const span = Math.max(1, state.targetBpm - state.startBpm);
      const pct = state.running
        ? Math.max(0, Math.min(100, ((cur - state.startBpm) / span) * 100))
        : (cur >= state.songBpm - 0.1 ? 100 : Math.max(0, Math.min(100, (cur / state.songBpm) * 100)));
      barFill.style.width = pct.toFixed(1) + '%';
    }
    if (statusTxt) {
      statusTxt.textContent = state.running
        ? 'Ramping +' + state.stepBpm + ' BPM every ' + state.everyBars + ' bars'
        : 'Song BPM: ' + state.songBpm.toFixed(1);
    }
    if (runBtn) {
      runBtn.classList.toggle('active', state.running);
      runBtn.textContent = state.running ? 'Stop Ramp' : 'Start BPM Ramp';
    }
    pctBtns.forEach(({ pct, btn }) => btn.classList.toggle('active', !state.running && state.activePct === pct));
  }

  function stepPoll() {
    if (!state.running) return;
    const T = HX.T || {};
    if (!T.playing) { state.lastBeat = -1; return; }
    const bpb = (() => {
      const m = HX.S && HX.S.session && HX.S.session.meter;
      return m ? ((Number(m[0]) || 4) * 4 / (Number(m[1]) || 4)) : 4;
    })();
    const beat = (typeof HX.pos === 'function')
      ? HX.pos()
      : (Number.isFinite(T.beat) ? T.beat : (Number.isFinite(T.anchorBeat) ? T.anchorBeat : 0));
    if (state.lastBeat >= 0) {
      const wrapped = beat < state.lastBeat - 0.5;
      const barAt = (b) => Math.floor(HX.barOf ? HX.barOf(b) : b / bpb + 1);
      const prevBar = barAt(state.lastBeat);
      const curBar = barAt(beat);
      if (wrapped || curBar > prevBar) {
        state.barsCounted++;
        if (state.barsCounted >= state.everyBars) {
          state.barsCounted = 0;
          const cur = currentSessionBpm();
          const next = Math.min(state.targetBpm, cur + state.stepBpm);
          applyBpm(next);
          if (next >= state.targetBpm - 0.05) {
            stopRamp();
            if (HX.toast) HX.toast('Target tempo reached: ' + state.targetBpm + ' BPM!', 2400);
          }
        }
      }
    }
    state.lastBeat = beat;
  }

  function startRamp() {
    if (manyTempos()) return;
    state.running = false;
    captureSongBpm();
    state.startBpm = Math.max(20, Math.min(280, Number(startInp && startInp.value) || Math.round(state.songBpm * 0.75)));
    state.targetBpm = Math.max(state.startBpm, Math.min(300, Number(targetInp && targetInp.value) || state.songBpm));
    state.stepBpm = Math.max(1, Math.min(20, Number(stepInp && stepInp.value) || 4));
    state.everyBars = Math.max(1, Math.min(16, Number(barsInp && barsInp.value) || 4));
    state.barsCounted = 0;
    state.lastBeat = -1;
    state.running = true;
    applyBpm(state.startBpm);
    if (pollId) clearInterval(pollId);
    pollId = setInterval(stepPoll, 150);
    syncDisplay();
  }

  function stopRamp() {
    state.running = false;
    if (pollId) { clearInterval(pollId); pollId = 0; }
    syncDisplay();
  }

  function restoreSongBpm() {
    stopRamp();
    if (manyTempos()) return;
    captureSongBpm();
    state.activePct = 100;
    applyBpm(state.songBpm);
    if (HX.toast) HX.toast('Restored song tempo: ' + state.songBpm.toFixed(1) + ' BPM', 1800);
  }

  function buildDrawer() {
    if (drawer) return drawer;
    pctBtns = [50, 75, 85, 100].map((pct) => {
      const btn = h('button.hx-st-btn', { type: 'button', onclick: () => setPracticePct(pct) }, pct + '%');
      return { pct, btn };
    });

    startInp = h('input.hx-st-num#hxStStart', { type: 'number', min: 20, max: 280, value: String(state.startBpm), 'aria-label': 'Start BPM' });
    targetInp = h('input.hx-st-num#hxStTarget', { type: 'number', min: 20, max: 300, value: String(state.targetBpm), 'aria-label': 'Target BPM' });
    stepInp = h('input.hx-st-num#hxStStep', { type: 'number', min: 1, max: 20, value: String(state.stepBpm), 'aria-label': 'Step BPM' });
    barsInp = h('input.hx-st-num#hxStBars', { type: 'number', min: 1, max: 16, value: String(state.everyBars), 'aria-label': 'Bars per Step' });

    statusTxt = h('span#hxStStatus', null, 'Song BPM: 120.0');
    curTxt = h('span#hxStCur', null, '120.0 / 120.0 BPM');
    barFill = h('div.hx-st-bar-fill#hxStFill');
    runBtn = h('button.hx-st-btn#hxStRunBtn', { type: 'button', onclick: () => (state.running ? stopRamp() : startRamp()) }, 'Start BPM Ramp');
    const restoreBtn = h('button.hx-st-btn#hxStRestoreBtn', { type: 'button', onclick: restoreSongBpm }, 'Restore Song BPM');

    drawer = h('aside.hx-st-drawer#hxSpeedTrainerDrawer', { role: 'region', 'aria-label': 'BPM Speed Trainer', hidden: true },
      h('div.hx-st-head', null,
        h('div.hx-st-title', null, 'BPM Speed Trainer & Practice Loop', h('span.hx-st-badge', null, keyLabel('⌥⇧B'))),
        h('button.hx-st-close#hxStClose', { type: 'button', 'aria-label': 'Close Speed Trainer', onclick: close }, '×'),
      ),
      h('div.hx-st-body', null,
        h('div.hx-st-pills', null, ...pctBtns.map((x) => x.btn)),
        h('div.hx-st-grid', null,
          h('label.hx-st-field', null, h('span', null, 'Start BPM'), startInp),
          h('label.hx-st-field', null, h('span', null, 'Target BPM'), targetInp),
          h('label.hx-st-field', null, h('span', null, '+BPM Step'), stepInp),
          h('label.hx-st-field', null, h('span', null, 'Every Bars'), barsInp),
        ),
        h('div.hx-st-prog-wrap', null,
          h('div.hx-st-prog-top', null, statusTxt, curTxt),
          h('div.hx-st-bar', null, barFill),
        ),
        h('div.hx-st-foot-row', null, runBtn, restoreBtn),
      ),
    );
    document.body.appendChild(drawer);
    syncDisplay();
    return drawer;
  }

  function sessionTag() {
    const s = HX.S && HX.S.session;
    return String((s && (s.path || s.id || s.name)) || 'default');
  }

  function open() {
    captureSongBpm();
    buildDrawer();
    if (!state.running && startInp && targetInp) {
      startInp.value = String(state.startBpm);
      targetInp.value = String(state.targetBpm);
    }
    state.open = true;
    drawer.hidden = false;
    syncDisplay();
  }

  function close() {
    state.open = false;
    if (drawer) drawer.hidden = true;
  }

  function toggle() {
    if (state.open) close(); else open();
  }

  document.addEventListener('keydown', (e) => {
    const t = e.target;
    const isTextEditable = t && (
      t.tagName === 'TEXTAREA' ||
      t.isContentEditable ||
      (t.tagName === 'INPUT' && !/^(range|checkbox|radio|button)$/i.test(t.type || ''))
    );
    if (e.key === 'Escape' && state.open && !isTextEditable) {
      if (HX.modalOpen && HX.modalOpen()) return;
      e.preventDefault();
      close();
      return;
    }
    if ((HX.modalOpen && HX.modalOpen()) || (HX.noEngineScreen && HX.noEngineScreen())) return;
    if (!e.metaKey && !e.ctrlKey && e.altKey && e.shiftKey && e.code === 'KeyB' && !isTextEditable) {
      e.preventDefault();
      toggle();
    }
  });

  function wireMenu() {
    const btn = document.getElementById('btnOptSpeedTrainer');
    if (btn && !btn.dataset.hxWired) {
      btn.dataset.hxWired = '1';
      btn.addEventListener('click', () => {
        if (HX.closeTopMenus) HX.closeTopMenus();
        toggle();
      });
    }
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wireMenu);
  else wireMenu();

  if (HX.on) {
    HX.on('session', () => {
      const tag = sessionTag();
      if (state.capturedSession && state.capturedSession !== tag) {
        stopRamp();
        state.capturedSession = null;
        state.activePct = 100;
      }
    });
  }

  HX.speedTrainer = { open, close, toggle, setPracticePct, startRamp, stopRamp, restoreSongBpm, isOpen: () => state.open };
})();
