/* MIDI Humanizer, Strum & Scale-Snap Studio (Option+Shift+Z)
 * Transforms any selected MIDI clip with Scale Quantize, Micro-Timing/Velocity Humanization,
 * Guitar/Piano Chord Strum, Legato/Staccato Gate, and Octave Shift — all in ONE undoable HX.commit step.
 */
(() => {
  'use strict';
  const HX = (window.HX = window.HX || {});

  function h(tag, attrs, ...children) {
    if (typeof HX.h === 'function') return HX.h(tag, attrs, ...children);
    const parts = tag.split(/(?=[.#])/);
    const el = document.createElement(parts[0] || 'div');
    for (let i = 1; i < parts.length; i++) {
      if (parts[i][0] === '#') el.id = parts[i].slice(1);
      else if (parts[i][0] === '.') el.classList.add(parts[i].slice(1));
    }
    if (attrs) {
      Object.keys(attrs).forEach((k) => {
        const v = attrs[k];
        if (v == null || v === false) return;
        if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
        else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
        else el.setAttribute(k, v === true ? '' : String(v));
      });
    }
    children.flat(Infinity).forEach((c) => {
      if (c == null || c === false) return;
      el.append(typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c);
    });
    return el;
  }

  const NOTE_PC = { C: 0, 'C#': 1, Db: 1, D: 2, 'D#': 3, Eb: 3, E: 4, F: 5, 'F#': 6, Gb: 6, G: 7, 'G#': 8, Ab: 8, A: 9, 'A#': 10, Bb: 10, B: 11 };
  const SCALES = {
    major: [0, 2, 4, 5, 7, 9, 11],
    minor: [0, 2, 3, 5, 7, 8, 10],
    dorian: [0, 2, 3, 5, 7, 9, 10],
    phrygian: [0, 1, 3, 5, 7, 8, 10],
    lydian: [0, 2, 4, 6, 7, 9, 11],
    mixolydian: [0, 2, 4, 5, 7, 9, 10],
    pentatonic_major: [0, 2, 4, 7, 9],
    pentatonic_minor: [0, 3, 5, 7, 10],
  };

  const state = {
    open: false,
    el: null,
    timingMs: 8,
    velSpread: 12,
    strumMs: 18,
    strumDir: 'up',
    seed: 1,
  };

  function getTargetMidiClip() {
    const S = HX.S || {};
    if (S.ui && S.ui.clipId && typeof HX.findClip === 'function') {
      const f = HX.findClip(S.ui.clipId);
      if (f && f.clip && f.clip.kind === 'midi') return f;
    }
    const tracks = (S.session && Array.isArray(S.session.tracks)) ? S.session.tracks : [];
    for (let i = 0; i < tracks.length; i++) {
      const t = tracks[i];
      if (!t || !Array.isArray(t.clips)) continue;
      for (let j = 0; j < t.clips.length; j++) {
        if (t.clips[j] && t.clips[j].kind === 'midi') return { track: t, clip: t.clips[j] };
      }
    }
    return null;
  }

  function parseSessionScale() {
    const sess = (HX.S && HX.S.session) || {};
    const rawKey = String(sess.key || 'C').trim();
    const rawScale = String(sess.scale || '').trim().toLowerCase();
    const m = rawKey.match(/^([A-Ga-g])([#b]?)\s*(minor|min|m|major|maj)?/i);
    const rootName = m ? (m[1].toUpperCase() + (m[2] || '')) : 'C';
    const rootPc = NOTE_PC[rootName] != null ? NOTE_PC[rootName] : 0;
    let mode = 'major';
    if (rawScale.includes('dorian')) mode = 'dorian';
    else if (rawScale.includes('phrygian')) mode = 'phrygian';
    else if (rawScale.includes('lydian')) mode = 'lydian';
    else if (rawScale.includes('mixolydian')) mode = 'mixolydian';
    else if (rawScale.includes('pent') && rawScale.includes('min')) mode = 'pentatonic_minor';
    else if (rawScale.includes('pent')) mode = 'pentatonic_major';
    else if (rawScale.includes('min') || rawScale.includes('aeolian')) mode = 'minor';
    else if (!rawScale && m && m[3] && /^m(in|inor)?$/i.test(m[3])) mode = 'minor';
    return { rootName, rootPc, mode, intervals: SCALES[mode] || SCALES.major };
  }

  function cloneNotes(notes) {
    return (Array.isArray(notes) ? notes : []).map((n) => ({
      t: Number(n.t) || 0,
      len: Math.max(0.0625, Number(n.len) || 0.25),
      pitch: Math.max(0, Math.min(127, Math.round(Number(n.pitch) || 60))),
      vel: Math.max(1, Math.min(127, Math.round(Number(n.vel) || 96))),
    }));
  }

  async function commitMidiTransform(label, transformFn) {
    if (typeof HX.editBlocked === 'function' && HX.editBlocked()) {
      if (typeof HX.refuseEdit === 'function') HX.refuseEdit([]);
      return;
    }
    const target = getTargetMidiClip();
    if (!target || !target.clip) {
      if (HX.toast) HX.toast('Select a MIDI clip first.', 2200);
      return;
    }
    const beforeNotes = cloneNotes(target.clip.notes);
    if (!beforeNotes.length) {
      if (HX.toast) HX.toast('Selected MIDI clip has no notes yet.', 2200);
      return;
    }
    const afterNotes = transformFn(cloneNotes(beforeNotes), target.clip);
    try {
      const ok = await HX.commit(label, [{
        trackId: target.track.id,
        param: 'midiNotes',
        key: target.clip.id,
        before: { notes: beforeNotes, edits: [] },
        after: { notes: afterNotes, edits: [] },
      }]);
      if (ok !== false && HX.toast) HX.toast(label + ' · ⌘Z to undo', 2400);
    } catch (_) {}
    render();
  }

  function prng(seed) {
    let s = (seed >>> 0) || 1;
    return () => {
      s = (s * 1664525 + 1013904223) >>> 0;
      return s / 4294967296;
    };
  }

  function applyScaleSnap() {
    const sc = parseSessionScale();
    const allowed = new Set(sc.intervals.map((iv) => (sc.rootPc + iv) % 12));
    commitMidiTransform('Snap MIDI to ' + sc.rootName + ' ' + sc.mode, (notes) =>
      notes.map((n) => {
        const pc = ((n.pitch % 12) + 12) % 12;
        if (allowed.has(pc)) return n;
        for (let d = 1; d <= 6; d++) {
          if (allowed.has((pc + d) % 12) && n.pitch + d <= 127) return Object.assign(n, { pitch: n.pitch + d });
          if (allowed.has((pc - d + 12) % 12) && n.pitch - d >= 0) return Object.assign(n, { pitch: n.pitch - d });
        }
        return n;
      })
    );
  }

  function applyHumanize() {
    const bpm = Math.max(40, Number(HX.S && HX.S.session && HX.S.session.tempo) || 120);
    const msToBeats = (ms) => (ms / 1000) * (bpm / 60);
    const maxBeatJitter = msToBeats(state.timingMs);
    const rand = prng(state.seed++ * 7919);
    commitMidiTransform('Humanize MIDI (±' + state.timingMs + 'ms · ±' + state.velSpread + ' vel)', (notes, clip) => {
      const maxLen = Math.max(0.25, Number(clip.len) || 16);
      return notes.map((n) => {
        const dt = (rand() * 2 - 1) * maxBeatJitter;
        const dv = Math.round((rand() * 2 - 1) * state.velSpread);
        return Object.assign(n, {
          t: Math.max(0, Math.min(maxLen - 0.0625, Math.round((n.t + dt) * 1000) / 1000)),
          vel: Math.max(1, Math.min(127, n.vel + dv)),
        });
      });
    });
  }

  function applyStrum() {
    const bpm = Math.max(40, Number(HX.S && HX.S.session && HX.S.session.tempo) || 120);
    const stepBeat = (state.strumMs / 1000) * (bpm / 60);
    commitMidiTransform('Strum Chords (' + state.strumDir + ' · ' + state.strumMs + 'ms)', (notes, clip) => {
      const maxLen = Math.max(0.25, Number(clip.len) || 16);
      // Group notes starting within 0.03 beats into simultaneous chords
      const sorted = notes.slice().sort((a, b) => a.t - b.t);
      const groups = [];
      sorted.forEach((n) => {
        const last = groups[groups.length - 1];
        if (last && Math.abs(n.t - last[0].t) <= 0.03) last.push(n);
        else groups.push([n]);
      });
      groups.forEach((g) => {
        if (g.length < 2) return;
        g.sort((a, b) => (state.strumDir === 'up' ? a.pitch - b.pitch : b.pitch - a.pitch));
        g.forEach((n, idx) => {
          n.t = Math.max(0, Math.min(maxLen - 0.0625, Math.round((n.t + idx * stepBeat) * 1000) / 1000));
        });
      });
      return sorted;
    });
  }

  function applyGate(ratio, name) {
    commitMidiTransform('MIDI Gate: ' + name, (notes, clip) => {
      const maxLen = Math.max(0.25, Number(clip.len) || 16);
      return notes.map((n) => Object.assign(n, {
        len: Math.max(0.0625, Math.min(maxLen - n.t, Math.round(n.len * ratio * 1000) / 1000)),
      }));
    });
  }

  function applyOctave(semi) {
    commitMidiTransform('Transpose MIDI ' + (semi > 0 ? '+' : '') + semi + ' st', (notes) =>
      notes.map((n) => Object.assign(n, { pitch: Math.max(0, Math.min(127, n.pitch + semi)) }))
    );
  }

  function ensureDrawer() {
    if (state.el) return state.el;
    state.el = h('aside.hx-mh-drawer#hxMidiHumanize', {
      hidden: true,
      role: 'dialog',
      'aria-label': 'MIDI Humanizer, Strum & Scale-Snap Studio',
    });
    document.body.append(state.el);
    return state.el;
  }

  function render() {
    if (!state.open || !state.el) return;
    const target = getTargetMidiClip();
    const sc = parseSessionScale();
    const clipDesc = target
      ? ((target.clip.name || 'MIDI Clip') + ' · ' + target.track.name + ' (' + ((target.clip.notes && target.clip.notes.length) || 0) + ' notes)')
      : 'No MIDI clip selected';

    const content = h('div.hx-mh-inner', null,
      h('div.hx-mh-head', null,
        h('div.hx-mh-title-wrap', null,
          h('h3.hx-mh-title', null, 'MIDI Humanize, Strum & Scale'),
          h('span.hx-mh-kbd', null, '⌥⇧Z')),
        h('button.hx-mh-close', { type: 'button', 'aria-label': 'Close MIDI Humanizer', onclick: () => close() }, '×')),
      h('div.hx-mh-ctx', null,
        h('span.hx-mh-pill' + (target ? '.ok' : ''), null, clipDesc),
        h('span.hx-mh-pill', null, 'Key: ' + sc.rootName + ' ' + sc.mode)),
      h('div.hx-mh-sec', null,
        h('div.hx-mh-row', null,
          h('span.hx-mh-lbl', null, 'Timing Jitter: ±' + state.timingMs + ' ms'),
          h('input.hx-mh-range', {
            type: 'range', min: '0', max: '25', step: '1', value: String(state.timingMs),
            oninput: (e) => { state.timingMs = Number(e.target.value) || 0; const lbl = e.target.previousSibling; if (lbl) lbl.textContent = 'Timing Jitter: ±' + state.timingMs + ' ms'; },
          })),
        h('div.hx-mh-row', null,
          h('span.hx-mh-lbl', null, 'Velocity Spread: ±' + state.velSpread),
          h('input.hx-mh-range', {
            type: 'range', min: '0', max: '24', step: '1', value: String(state.velSpread),
            oninput: (e) => { state.velSpread = Number(e.target.value) || 0; const lbl = e.target.previousSibling; if (lbl) lbl.textContent = 'Velocity Spread: ±' + state.velSpread; },
          })),
        h('div.hx-mh-btns', null,
          h('button.btn.sm.prim#hxMhHumanizeBtn', { type: 'button', disabled: !target, onclick: () => applyHumanize() }, 'Humanize Feel'),
          h('button.btn.sm#hxMhScaleBtn', { type: 'button', disabled: !target, onclick: () => applyScaleSnap() }, 'Snap to ' + sc.rootName + ' ' + sc.mode))),
      h('div.hx-mh-sec', null,
        h('div.hx-mh-row', null,
          h('span.hx-mh-lbl', null, 'Chord Strum: ' + state.strumMs + ' ms'),
          h('input.hx-mh-range', {
            type: 'range', min: '4', max: '50', step: '2', value: String(state.strumMs),
            oninput: (e) => { state.strumMs = Number(e.target.value) || 4; const lbl = e.target.previousSibling; if (lbl) lbl.textContent = 'Chord Strum: ' + state.strumMs + ' ms'; },
          })),
        h('div.hx-mh-btns', null,
          h('button.btn.sm' + (state.strumDir === 'up' ? '.on' : ''), { type: 'button', onclick: () => { state.strumDir = 'up'; render(); } }, 'Up-Strum'),
          h('button.btn.sm' + (state.strumDir === 'down' ? '.on' : ''), { type: 'button', onclick: () => { state.strumDir = 'down'; render(); } }, 'Down-Strum'),
          h('button.btn.sm.prim#hxMhStrumBtn', { type: 'button', disabled: !target, onclick: () => applyStrum() }, 'Apply Strum'))),
      h('div.hx-mh-sec', null,
        h('div.hx-mh-btns', null,
          h('button.btn.sm', { type: 'button', disabled: !target, onclick: () => applyGate(0.65, 'Staccato (65%)') }, 'Staccato'),
          h('button.btn.sm', { type: 'button', disabled: !target, onclick: () => applyGate(1.25, 'Legato (+25%)') }, 'Legato'),
          h('button.btn.sm#hxMhOctDownBtn', { type: 'button', disabled: !target, onclick: () => applyOctave(-12) }, '-1 Oct'),
          h('button.btn.sm#hxMhOctUpBtn', { type: 'button', disabled: !target, onclick: () => applyOctave(12) }, '+1 Oct'))),
      h('div.hx-mh-foot', null, 'Every transform is 1-step undoable (⌘Z)'));

    state.el.replaceChildren(content);
  }

  function open() {
    ensureDrawer();
    state.open = true;
    state.el.hidden = false;
    render();
  }

  function close() {
    state.open = false;
    if (state.el) state.el.hidden = true;
  }

  function toggle() {
    if (state.open) close();
    else open();
  }

  ['session', 'select', 'history'].forEach((ev) => {
    if (typeof HX.on === 'function') HX.on(ev, () => { if (state.open) render(); });
  });

  document.addEventListener('keydown', (e) => {
    if ((HX.modalOpen && HX.modalOpen()) || (HX.noEngineScreen && HX.noEngineScreen())) return;
    const tag = e.target && e.target.tagName;
    const typing = tag === 'INPUT' && !['range', 'checkbox', 'button'].includes(e.target.type) || tag === 'TEXTAREA' || (e.target && e.target.isContentEditable);
    if (typing) return;
    if (e.key === 'Escape' && state.open) {
      e.preventDefault();
      e.stopImmediatePropagation();
      close();
      return;
    }
    if (e.altKey && e.shiftKey && !e.metaKey && !e.ctrlKey && e.code === 'KeyZ') {
      e.preventDefault();
      toggle();
    }
  });

  HX.midiHumanize = { open, close, toggle, render, state };

  const bindMenuBtn = () => {
    const btn = document.getElementById('btnOptMidiHumanize');
    if (btn && !btn._hxMhBound) {
      btn._hxMhBound = true;
      btn.addEventListener('click', () => {
        if (typeof HX.closeTopMenus === 'function') HX.closeTopMenus();
        toggle();
      });
    }
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bindMenuBtn);
  else bindMenuBtn();
})();
