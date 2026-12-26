/* HypnoDAW · Interactive Chord Pads & Progression Builder (v1.8.0)
 * 8 key-locked tactile chord pads with live warm WebAudio Rhodes/Pad audition,
 * voicing/inversion controls, hit progression presets, and 1-click Insert to MIDI Track.
 * Shortcut: Option+Shift+C
 */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX) return;
  const h = (...args) => HX.h(...args);

  const SHARP_NOTES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  const FLAT_NOTES  = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B'];
  const FLAT_MAJOR_ROOTS = new Set([5, 10, 3, 8, 1, 6]); // F, Bb, Eb, Ab, Db, Gb
  const FLAT_MINOR_ROOTS = new Set([2, 7, 0, 5, 10, 3]); // Dm, Gm, Cm, Fm, Bbm, Ebm

  const SCALES = {
    major: {
      label: 'Major',
      intervals: [0, 2, 4, 5, 7, 9, 11],
      qualities: ['', 'm', 'm', '', '', 'm', 'dim'],
      romans: ['I', 'ii', 'iii', 'IV', 'V', 'vi', 'vii°'],
      extra: { deg: 4, interval: 7, quality: '7', roman: 'V7' },
    },
    minor: {
      label: 'Minor',
      intervals: [0, 2, 3, 5, 7, 8, 10],
      qualities: ['m', 'dim', '', 'm', 'm', '', ''],
      romans: ['i', 'ii°', 'III', 'iv', 'v', 'VI', 'VII'],
      extra: { deg: 4, interval: 7, quality: '7', roman: 'V7' },
    },
  };

  const PROGRESSIONS = {
    pop:     { label: 'Pop Anthem (I–V–vi–IV)',       major: [0, 4, 5, 3], minor: [0, 5, 2, 6] },
    indie:   { label: 'Indie Folk (I–IV–vi–V)',       major: [0, 3, 5, 4], minor: [0, 3, 5, 4] },
    soul:    { label: 'Neo-Soul (ii–V–I–vi)',         major: [1, 4, 0, 5], minor: [3, 6, 2, 5] },
    emo:     { label: 'Emotional (vi–IV–I–V)',        major: [5, 3, 0, 4], minor: [5, 2, 6, 0] },
    tension: { label: 'Cinematic (i–VI–III–V7)',      major: [5, 3, 0, 7], minor: [0, 5, 2, 7] },
  };

  const state = {
    open: false,
    root: 0, // 0=C .. 11=B
    scale: 'major',
    userPickedKey: false,
    voicing: 'triad', // 'triad' | '7th' | '9th' | 'open'
    octave: 4,
    barsPerChord: 1,
    progression: [0, 4, 5, 3],
    activePad: -1,
    playingSeq: false,
  };

  let drawerEl = null;
  let audioCtx = null;
  let activeVoices = [];
  let suspendTimer = null;
  let seqTimer = null;
  let audioSleeping = false;   // a suspend() is on its way: the context still reads "running" until it lands
  let returnFocusEl = null;

  function noteNamesFor(root, scale) {
    const useFlats = scale === 'minor' ? FLAT_MINOR_ROOTS.has(root) : FLAT_MAJOR_ROOTS.has(root);
    return useFlats ? FLAT_NOTES : SHARP_NOTES;
  }

  function syncFromSessionKey(force) {
    if (!force && state.userPickedKey) return;
    const sess = HX.S && HX.S.session;
    if (!sess) return;
    const rawKey = String(sess.key || '').trim().replace(/\u266F/g, '#').replace(/\u266D/g, 'b');
    const rawScale = String(sess.scale || '').toLowerCase();
    if (rawKey) {
      const m = rawKey.match(/^([A-Ga-g])([#b]?)\s*(major|maj|minor|min|m\b)?/i);
      if (m) {
        const base = m[1].toUpperCase() + (m[2] || '').toLowerCase();
        let idx = SHARP_NOTES.indexOf(base);
        if (idx < 0) idx = FLAT_NOTES.indexOf(base);
        if (idx < 0) idx = ({ Cb: 11, 'B#': 0, Fb: 4, 'E#': 5 })[base];   // spelled the rare way, the same pitch
        if (idx >= 0) state.root = idx;
        const qual = String(m[3] || '').toLowerCase();
        if (qual === 'minor' || qual === 'min' || qual === 'm') state.scale = 'minor';
        else if (qual === 'major' || qual === 'maj') state.scale = 'major';
        else if (/(min|aeolian|dorian|phrygian|locrian)/i.test(rawScale)) state.scale = 'minor';
        else state.scale = 'major';
      }
    }
  }

  function buildPadChords() {
    const sc = SCALES[state.scale] || SCALES.major;
    const names = noteNamesFor(state.root, state.scale);
    const baseMidi = (state.octave + 1) * 12;

    function makeChord(interval, quality, roman) {
      const pc = (state.root + interval) % 12;
      const rootMidi = baseMidi + pc;
      let semis;
      if (quality === 'm') semis = [0, 3, 7];
      else if (quality === 'dim') semis = [0, 3, 6];
      else if (quality === '7') semis = [0, 4, 7, 10];
      else semis = [0, 4, 7];

      let suffix = quality;
      if (state.voicing === '7th' && quality !== '7') {
        if (quality === 'm') { semis = [0, 3, 7, 10]; suffix = 'm7'; }
        else if (quality === 'dim') { semis = [0, 3, 6, 10]; suffix = 'm7b5'; }
        else { semis = [0, 4, 7, 11]; suffix = 'maj7'; }
      } else if (state.voicing === '9th') {
        if (quality === 'm') { semis = [0, 3, 7, 10, 14]; suffix = 'm9'; }
        else if (quality === '7') { semis = [0, 4, 7, 10, 14]; suffix = '9'; }
        else if (quality === 'dim') { semis = [0, 3, 6, 10]; suffix = 'm7b5'; }
        else { semis = [0, 4, 7, 11, 14]; suffix = 'maj9'; }
      } else if (state.voicing === 'open') {
        // Drop-2 / open spread voicing: root + 5th + 10th (+ 7th when present on V7)
        semis = semis.length >= 4
          ? [semis[0], semis[2], semis[3], semis[1] + 12]
          : [semis[0], semis[2], semis[1] + 12];
      }

      const midi = semis.map((s) => rootMidi + s);
      const label = names[pc] + suffix;
      const noteNames = midi.slice(0, 4).map((n) => names[n % 12]).join(' ');
      return { roman, label, midi, noteNames };
    }

    const pads = sc.intervals.map((iv, i) => makeChord(iv, sc.qualities[i], sc.romans[i]));
    pads.push(makeChord(sc.extra.interval, sc.extra.quality, sc.extra.roman));
    return pads;
  }

  function ensureAudio() {
    if (!audioCtx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      audioCtx = new AC();
    }
    /* Safari reports "interrupted" (not "suspended") after a phone call, another app or a sleep took the sound
       device; a suspend() of ours that has not landed yet still reads "running". Wake the context in every case. */
    if ((audioCtx.state !== 'running' || audioSleeping) && audioCtx.state !== 'closed' && audioCtx.resume) {
      audioSleeping = false;
      try { const p = audioCtx.resume(); if (p && p.catch) p.catch(() => {}); } catch (_) {}
    }
    return audioCtx;
  }

  function restAudio() {
    if (!(audioCtx && audioCtx.state === 'running' && audioCtx.suspend)) return;
    try {
      audioSleeping = true;
      const p = audioCtx.suspend(), landed = () => { audioSleeping = false; };
      if (p && p.then) p.then(landed, landed); else landed();
    } catch (_) { audioSleeping = false; }
  }

  function stopActiveVoices() {
    activeVoices.forEach((v) => {
      try { v.osc.stop(); } catch (_) {}
      try { v.osc.disconnect(); } catch (_) {}
      try { v.gain.disconnect(); } catch (_) {}
    });
    activeVoices = [];
  }

  function auditionMidi(midiNotes, durSec) {
    const ctx = ensureAudio();
    if (!ctx) return;
    if (suspendTimer) { clearTimeout(suspendTimer); suspendTimer = null; }
    stopActiveVoices();
    const now = ctx.currentTime;
    const dur = Math.max(0.25, Number(durSec) || 0.75);
    const master = ctx.createGain();
    master.gain.setValueAtTime(0.0001, now);
    master.gain.linearRampToValueAtTime(0.18 / Math.max(1, midiNotes.length * 0.55), now + 0.018);
    master.gain.exponentialRampToValueAtTime(0.0001, now + dur);

    const lp = ctx.createBiquadFilter();
    lp.type = 'lowpass';
    lp.frequency.setValueAtTime(2200, now);
    lp.connect(master);
    master.connect(ctx.destination);

    midiNotes.forEach((m) => {
      const osc = ctx.createOscillator();
      osc.type = 'triangle';
      osc.frequency.setValueAtTime(440 * Math.pow(2, (m - 69) / 12), now);
      osc.connect(lp);
      osc.start(now);
      osc.stop(now + dur + 0.03);
      activeVoices.push({ osc, gain: master });
    });

    suspendTimer = setTimeout(() => {
      stopActiveVoices();
      suspendTimer = null;
      if (!state.playingSeq) restAudio();
    }, Math.round((dur + 0.35) * 1000));
  }

  function stopProgressionPlay() {
    if (seqTimer) { clearTimeout(seqTimer); seqTimer = null; }
    state.playingSeq = false;
    state.activePad = -1;
    stopActiveVoices();
    if (suspendTimer) { clearTimeout(suspendTimer); suspendTimer = null; }
    restAudio();
  }

  function playProgression() {
    if (state.playingSeq) { stopProgressionPlay(); render(); return; }
    if (!state.progression.length) return;
    const pads = buildPadChords();
    const rawBpm = Number(HX.S && HX.S.session && (HX.grid && HX.grid.playedTempo ? HX.grid.playedTempo() : HX.S.session.tempo));
    const bpm = Number.isFinite(rawBpm) && rawBpm > 0 ? rawBpm : 120;          // never NaN: a NaN delay fires at once
    const bars = Number.isFinite(Number(state.barsPerChord)) && Number(state.barsPerChord) > 0 ? Number(state.barsPerChord) : 1;
    /* a quick audition at half the bar's length (two beats a chord in 4/4, a beat and a half in 3/4) */
    const stepMs = Math.max(350, Math.round((60000 / Math.max(40, bpm)) * (beatsPerBar() / 2) * bars));
    state.playingSeq = true;
    let idx = 0;

    const step = () => {
      if (!state.playingSeq || !state.open) { stopProgressionPlay(); render(); return; }
      const pIdx = state.progression[idx];
      const ch = pads[pIdx];
      state.activePad = pIdx;
      render();
      if (ch) auditionMidi(ch.midi, stepMs / 1000 * 0.92);
      idx += 1;
      if (idx >= state.progression.length) {
        seqTimer = setTimeout(() => { stopProgressionPlay(); render(); }, stepMs);
      } else {
        seqTimer = setTimeout(step, stepMs);
      }
    };
    step();
  }

  function beatsPerBar() {
    const m = (HX.S && HX.S.session && HX.S.session.meter) || [4, 4];
    const num = Number(Array.isArray(m) ? m[0] : 4) || 4;
    const den = Number(Array.isArray(m) ? m[1] : 4) || 4;
    return Math.max(1, (num * 4) / den);
  }

  function insertProgressionToTrack() {
    if (typeof HX.editBlocked === 'function' && HX.editBlocked()) {
      if (HX.refuseEdit) HX.refuseEdit([]);
      return;
    }
    if (!state.progression.length) {
      if (HX.toast) HX.toast('Add at least one chord to the progression first', 2000);
      return;
    }
    const pads = buildPadChords();
    const sess = (HX.S && HX.S.session) || {};
    const tracks = Array.isArray(sess.tracks) ? sess.tracks : [];
    const selTr = HX.track && HX.track(HX.S && HX.S.ui && HX.S.ui.trackId);
    const targetTr = (selTr && selTr.kind === 'midi')
      ? selTr
      : tracks.find((t) => t && t.kind === 'midi');

    if (!targetTr) {
      if (HX.toast) HX.toast('Select or create a MIDI track first (⌘⇧T) to insert chord MIDI', 2600);
      return;
    }

    const beatsPerChord = beatsPerBar() * state.barsPerChord;
    const notes = [];
    const labels = [];
    state.progression.forEach((pIdx, i) => {
      const ch = pads[pIdx];
      if (!ch) return;
      labels.push(ch.label);
      const startBeat = i * beatsPerChord;
      ch.midi.forEach((pitch, ni) => {
        notes.push({
          t: startBeat + ni * 0.015, // subtle musical human strum (beats)
          len: Math.max(0.5, beatsPerChord - 0.08),
          pitch,
          vel: Math.max(64, 92 - ni * 5),
        });
      });
    });

    const totalLen = state.progression.length * beatsPerChord;
    const startPos = typeof HX.pos === 'function' ? HX.pos() : 0;
    const clipName = 'Chords · ' + labels.slice(0, 4).join('–');

    if (typeof HX.insertEmptyMidiClip === 'function') {
      const ok = HX.insertEmptyMidiClip({
        trackId: targetTr.id,
        start: startPos,
        beats: totalLen,
        name: clipName,
        color: targetTr.color || '#38bdf8',
        notes,
      });
      if (ok !== false && HX.toast) HX.toast('Inserted "' + clipName + '" onto ' + targetTr.name + ' (' + notes.length + ' notes)', 2600);
    } else {
      if (HX.toast) HX.toast('MIDI clip insertion unavailable in this view', 2200);
    }
  }

  function ensureDrawer() {
    if (drawerEl && drawerEl.isConnected) return drawerEl;
    drawerEl = h('aside.hx-cp-drawer#hxChordPads', {
      role: 'dialog',
      'aria-label': 'Chord Pads and Progression Builder',
      hidden: true,
    });
    document.body.appendChild(drawerEl);
    return drawerEl;
  }

  function render() {
    const el = ensureDrawer();
    el.hidden = !state.open;
    if (!state.open) return;

    const pads = buildPadChords();
    const names = noteNamesFor(state.root, state.scale);

    const head = h('div.hx-cp-head', null,
      h('div.hx-cp-title', null,
        h('span.hx-cp-ico', null, '🎹'),
        h('strong', null, 'Chord Pads & Progression Builder'),
        h('span.hx-cp-kbd', null, '⌥⇧C')),
      h('button.btn.sm.hx-cp-close', { type: 'button', 'aria-label': 'Close Chord Pads', onclick: close }, '×'));

    const controls = h('div.hx-cp-bar', null,
      h('span.hx-cp-lbl', null, 'Key:'),
      h('select.hx-cp-sel#hxCpRootSel', {
        'aria-label': 'Key root',
        onchange: (e) => { state.root = Number(e.target.value); state.userPickedKey = true; render(); },
      }, ...SHARP_NOTES.map((_, i) => h('option', { value: String(i), selected: state.root === i }, names[i]))),
      h('select.hx-cp-sel#hxCpScaleSel', {
        'aria-label': 'Scale mode',
        onchange: (e) => { state.scale = e.target.value; state.userPickedKey = true; render(); },
      },
        h('option', { value: 'major', selected: state.scale === 'major' }, 'Major'),
        h('option', { value: 'minor', selected: state.scale === 'minor' }, 'Minor')),
      h('span.hx-cp-lbl', null, 'Voicing:'),
      h('select.hx-cp-sel#hxCpVoicingSel', {
        'aria-label': 'Chord voicing',
        onchange: (e) => { state.voicing = e.target.value; render(); },
      },
        h('option', { value: 'triad', selected: state.voicing === 'triad' }, 'Triad'),
        h('option', { value: '7th', selected: state.voicing === '7th' }, '7th'),
        h('option', { value: '9th', selected: state.voicing === '9th' }, '9th'),
        h('option', { value: 'open', selected: state.voicing === 'open' }, 'Open Spread')),
      h('select.hx-cp-sel#hxCpPresetSel', {
        'aria-label': 'Load progression preset',
        onchange: (e) => {
          const pk = e.target.value;
          if (!pk || !PROGRESSIONS[pk]) return;
          const arr = PROGRESSIONS[pk][state.scale] || PROGRESSIONS[pk].major;
          state.progression = arr.slice();
          e.target.value = '';
          render();
        },
      },
        h('option', { value: '' }, 'Load Progression…'),
        ...Object.keys(PROGRESSIONS).map((k) => h('option', { value: k }, PROGRESSIONS[k].label))));

    const grid = h('div.hx-cp-grid', null, ...pads.map((p, idx) => h('button.hx-cp-pad' + (state.activePad === idx ? '.active' : ''), {
      type: 'button',
      onclick: () => {
        state.activePad = idx;
        auditionMidi(p.midi, 0.8);
        if (state.progression.length < 16) state.progression.push(idx);
        render();
      },
    },
      h('div.hx-cp-pad-top', null, h('span', null, p.roman), h('span', null, String(idx + 1))),
      h('div.hx-cp-pad-name', null, p.label),
      h('div.hx-cp-pad-notes', null, p.noteNames))));

    const progBox = h('div.hx-cp-prog-box', null,
      h('div.hx-cp-prog-head', null,
        h('span.hx-cp-lbl', null, 'Progression (' + state.progression.length + ' chords · click a chip to remove)'),
        h('select.hx-cp-sel', {
          'aria-label': 'Bars per chord',
          onchange: (e) => { state.barsPerChord = Number(e.target.value) || 1; render(); },
        },
          h('option', { value: '0.5', selected: state.barsPerChord === 0.5 }, '½ Bar / Chord'),
          h('option', { value: '1', selected: state.barsPerChord === 1 }, '1 Bar / Chord'),
          h('option', { value: '2', selected: state.barsPerChord === 2 }, '2 Bars / Chord'))),
      h('div.hx-cp-prog-chips', null,
        state.progression.length
          ? state.progression.map((pIdx, ci) => h('button.hx-cp-chip', {
              type: 'button',
              title: 'Click to remove from progression',
              onclick: () => { state.progression.splice(ci, 1); render(); },
            }, (pads[pIdx] && pads[pIdx].label) || '?', h('span', null, '×')))
          : h('span.hx-cp-lbl', null, 'Click any chord pad above to build a progression')));

    const actions = h('div.hx-cp-actions', null,
      h('div', { style: 'display:flex;gap:6px;flex-wrap:wrap;' },
        h('button.hx-cp-btn#hxCpPlayBtn', { type: 'button', onclick: playProgression }, state.playingSeq ? '■ Stop' : '▶ Audition Progression'),
        h('button.hx-cp-btn', { type: 'button', onclick: () => { stopProgressionPlay(); state.progression = []; render(); } }, 'Clear')),
      h('button.hx-cp-btn.prim#hxCpInsertBtn', { type: 'button', onclick: insertProgressionToTrack }, 'Insert to MIDI Track'));

    /* the drawer is rebuilt on every change: keep keyboard focus on the control it was on (by id, else by its
       place among the drawer's controls), or Tab would start again from the top of the page after each press */
    const FOCUSABLE = 'button, select';
    const ae = document.activeElement;
    let keepId = '', keepAt = -1, keepTag = '';
    if (ae && ae !== el && el.contains(ae)) {
      keepId = ae.id || '';
      keepTag = ae.tagName;
      keepAt = Array.prototype.indexOf.call(el.querySelectorAll(FOCUSABLE), ae);
    }
    el.replaceChildren(head, controls, grid, progBox, actions);
    if (keepId || keepAt >= 0) {
      const list = el.querySelectorAll(FOCUSABLE);
      let target = keepId ? el.querySelector('#' + keepId) : null;
      if (!target && keepAt >= 0 && list.length) {
        target = list[Math.min(keepAt, list.length - 1)];
        if (target && target.tagName !== keepTag) target = el.querySelector('.hx-cp-close');
      }
      if (target && typeof target.focus === 'function') { try { target.focus({ preventScroll: true }); } catch (_) { target.focus(); } }
    }
  }

  function open() {
    syncFromSessionKey();
    const was = state.open;
    state.open = true;
    render();
    /* a dialog takes keyboard focus when it opens and hands it back when it closes */
    if (!was && drawerEl) {
      const ae = document.activeElement;
      returnFocusEl = ae && ae !== document.body && !drawerEl.contains(ae) ? ae : null;
      const first = drawerEl.querySelector('.hx-cp-close');
      if (first) { try { first.focus({ preventScroll: true }); } catch (_) { first.focus(); } }
    }
    return true;
  }

  function close() {
    stopProgressionPlay();
    if (!state.open) return;
    state.open = false;
    const hadFocus = !!(drawerEl && document.activeElement && drawerEl.contains(document.activeElement));
    if (drawerEl) drawerEl.hidden = true;
    const back = returnFocusEl;
    returnFocusEl = null;
    if (hadFocus && back && back.isConnected && typeof back.focus === 'function') { try { back.focus({ preventScroll: true }); } catch (_) {} }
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
    if (e.altKey && e.shiftKey && !e.metaKey && !e.ctrlKey && e.code === 'KeyC' && !typing) {
      e.preventDefault();
      toggle();
      return;
    }
    /* Escape closes the drawer from any of its own controls too (a focused Key or Voicing menu counts as "typing") */
    if (e.key === 'Escape' && state.open && (!typing || (drawerEl && drawerEl.contains(e.target)))) {
      e.preventDefault();
      e.stopImmediatePropagation();
      close();
    }
  });

  if (typeof HX.on === 'function') {
    HX.on('session', () => { syncFromSessionKey(); if (state.open) render(); });
    HX.on('song-key', () => { syncFromSessionKey(); if (state.open) render(); });
  }

  function wireMenu() {
    const btn = typeof document !== 'undefined' && document.getElementById('btnOptChordPads');
    if (btn && !btn.dataset.cpWired) {
      btn.dataset.cpWired = '1';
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

  HX.chordPads = { open, close, toggle, isOpen: () => state.open };
})();
