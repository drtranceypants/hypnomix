/* HypnoDAW — Interactive Camelot Wheel & Harmonic Mixing Compass (v1.8.0)
   Shortcut: ⌥⇧K · Menu: Options ▾ → Camelot Wheel & Harmonic Compass…
   24-key interactive SVG Camelot wheel with harmonic transition highlights,
   1-click diatonic chord audition (WebAudio), and Sync to Song Key. */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});
  const h = HX.h;

  /* 1..12 clockwise on the Camelot Wheel */
  const CAMELOT = [
    { num: 1,  maj: 'B',  majMidi: 11, min: 'Abm', minMidi: 8,  color: '#06b6d4' },
    { num: 2,  maj: 'F#', majMidi: 6,  min: 'Ebm', minMidi: 3,  color: '#0ea5e9' },
    { num: 3,  maj: 'Db', majMidi: 1,  min: 'Bbm', minMidi: 10, color: '#3b82f6' },
    { num: 4,  maj: 'Ab', majMidi: 8,  min: 'Fm',  minMidi: 5,  color: '#6366f1' },
    { num: 5,  maj: 'Eb', majMidi: 3,  min: 'Cm',  minMidi: 0,  color: '#8b5cf6' },
    { num: 6,  maj: 'Bb', majMidi: 10, min: 'Gm',  minMidi: 7,  color: '#a855f7' },
    { num: 7,  maj: 'F',  majMidi: 5,  min: 'Dm',  minMidi: 2,  color: '#ec4899' },
    { num: 8,  maj: 'C',  majMidi: 0,  min: 'Am',  minMidi: 9,  color: '#f43f5e' },
    { num: 9,  maj: 'G',  majMidi: 7,  min: 'Em',  minMidi: 4,  color: '#f97316' },
    { num: 10, maj: 'D',  majMidi: 2,  min: 'Bm',  minMidi: 11, color: '#f59e0b' },
    { num: 11, maj: 'A',  majMidi: 9,  min: 'F#m', minMidi: 6,  color: '#84cc16' },
    { num: 12, maj: 'E',  majMidi: 4,  min: 'C#m', minMidi: 1,  color: '#10b981' },
  ];
  const FLAT_NAMES  = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B'];
  const SHARP_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  const SHARP_CAMELOT_NUMS = new Set([1, 2, 9, 10, 11, 12]);
  const MAJ_SCALE = [
    { deg: 'I',    semi: 0,  qual: '',    triad: [0, 4, 7] },
    { deg: 'ii',   semi: 2,  qual: 'm',   triad: [0, 3, 7] },
    { deg: 'iii',  semi: 4,  qual: 'm',   triad: [0, 3, 7] },
    { deg: 'IV',   semi: 5,  qual: '',    triad: [0, 4, 7] },
    { deg: 'V',    semi: 7,  qual: '',    triad: [0, 4, 7] },
    { deg: 'vi',   semi: 9,  qual: 'm',   triad: [0, 3, 7] },
    { deg: 'vii°', semi: 11, qual: 'dim', triad: [0, 3, 6] },
  ];
  const MIN_SCALE = [
    { deg: 'i',    semi: 0,  qual: 'm',   triad: [0, 3, 7] },
    { deg: 'ii°',  semi: 2,  qual: 'dim', triad: [0, 3, 6] },
    { deg: 'III',  semi: 3,  qual: '',    triad: [0, 4, 7] },
    { deg: 'iv',   semi: 5,  qual: 'm',   triad: [0, 3, 7] },
    { deg: 'v',    semi: 7,  qual: 'm',   triad: [0, 3, 7] },
    { deg: 'VI',   semi: 8,  qual: '',    triad: [0, 4, 7] },
    { deg: 'VII',  semi: 10, qual: '',    triad: [0, 4, 7] },
  ];

  const state = {
    open: false,
    num: 8,       // 1..12 (8A = Am, 8B = C)
    letter: 'A',  // 'A' (minor) | 'B' (major)
  };

  let drawer = null;
  let svgWrap = null;
  let selKeyEl = null;
  let matchesEl = null;
  let chordsEl = null;

  function wrapNum(n) { return ((n - 1 + 12) % 12) + 1; }
  function entryFor(num) { return CAMELOT[wrapNum(num) - 1]; }
  function keyLabel(num, letter) {
    const e = entryFor(num);
    return letter === 'B' ? e.maj + ' Major' : e.min.replace(/m$/, '') + ' Minor';
  }
  function keyShort(num, letter) {
    const e = entryFor(num);
    return letter === 'B' ? e.maj : e.min;
  }

  function getCompatible(num, letter) {
    const up = wrapNum(num + 1);
    const dn = wrapNum(num - 1);
    const relL = letter === 'A' ? 'B' : 'A';
    const boost = wrapNum(num + 2);
    return {
      same:   { num, letter, code: num + letter, name: keyLabel(num, letter) },
      energyUp: { num: up, letter, code: up + letter, name: keyLabel(up, letter) },
      energyDn: { num: dn, letter, code: dn + letter, name: keyLabel(dn, letter) },
      relative: { num, letter: relL, code: num + relL, name: keyLabel(num, relL) },
      boost:    { num: boost, letter, code: boost + letter, name: keyLabel(boost, letter) },
    };
  }

  function getDiatonicChords(num, letter) {
    const e = entryFor(num);
    const rootPc = letter === 'B' ? e.majMidi : e.minMidi;
    const pat = letter === 'B' ? MAJ_SCALE : MIN_SCALE;
    const names = SHARP_CAMELOT_NUMS.has(wrapNum(num)) ? SHARP_NAMES : FLAT_NAMES;
    return pat.map((d) => {
      const pc = (rootPc + d.semi) % 12;
      const baseMidi = 60 + pc;
      return {
        deg: d.deg,
        name: names[pc] + d.qual,
        notes: d.triad.map((iv) => baseMidi + iv),
      };
    });
  }

  function playChord(midiNotes) {
    if (!Array.isArray(midiNotes) || !midiNotes.length) return;
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return;
    if (!HX._sharedAudioCtx || HX._sharedAudioCtx.state === 'closed') {
      /* share the page's one context when there is one: older Safari allows only a few at a time */
      const shared = window.__hxSharedAudioCtx;
      if (shared && shared.state !== 'closed') HX._sharedAudioCtx = shared;
      else {
        try { HX._sharedAudioCtx = new Ctx(); } catch (_) { HX._sharedAudioCtx = null; return; }
      }
    }
    const ctx = HX._sharedAudioCtx;
    /* Safari says "interrupted" (not "suspended") after a call or sleep took the sound device: resume both */
    if (ctx.state !== 'running' && typeof ctx.resume === 'function') {
      try { const p = ctx.resume(); if (p && p.catch) p.catch(() => {}); } catch (_) {}
    }
    const now = ctx.currentTime;
    const master = ctx.createGain();
    master.gain.setValueAtTime(0.0001, now);
    master.gain.linearRampToValueAtTime(0.14, now + 0.02);
    master.gain.exponentialRampToValueAtTime(0.0001, now + 0.72);
    master.connect(ctx.destination);
    midiNotes.forEach((m) => {
      if (!Number.isFinite(Number(m))) return;
      const osc = ctx.createOscillator();
      osc.type = 'triangle';
      osc.frequency.setValueAtTime(440 * Math.pow(2, (m - 69) / 12), now);
      osc.connect(master);
      osc.start(now);
      osc.stop(now + 0.75);
    });
  }

  function wedgePath(cx, cy, rIn, rOut, a0Deg, a1Deg) {
    const rad = (d) => (d - 90) * Math.PI / 180;
    const x0 = cx + rOut * Math.cos(rad(a0Deg)), y0 = cy + rOut * Math.sin(rad(a0Deg));
    const x1 = cx + rOut * Math.cos(rad(a1Deg)), y1 = cy + rOut * Math.sin(rad(a1Deg));
    const x2 = cx + rIn * Math.cos(rad(a1Deg)),  y2 = cy + rIn * Math.sin(rad(a1Deg));
    const x3 = cx + rIn * Math.cos(rad(a0Deg)),  y3 = cy + rIn * Math.sin(rad(a0Deg));
    return `M ${x0.toFixed(1)} ${y0.toFixed(1)} A ${rOut} ${rOut} 0 0 1 ${x1.toFixed(1)} ${y1.toFixed(1)} L ${x2.toFixed(1)} ${y2.toFixed(1)} A ${rIn} ${rIn} 0 0 0 ${x3.toFixed(1)} ${y3.toFixed(1)} Z`;
  }

  function renderWheel() {
    if (!svgWrap || !selKeyEl || !matchesEl || !chordsEl) return;
    const NS = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('class', 'hx-cw-svg');
    svg.setAttribute('viewBox', '0 0 220 220');
    svg.setAttribute('width', '220');
    svg.setAttribute('height', '220');

    const comp = getCompatible(state.num, state.letter);
    const compatCodes = new Set([comp.same.code, comp.energyUp.code, comp.energyDn.code, comp.relative.code]);

    CAMELOT.forEach((e, idx) => {
      const a0 = idx * 30 - 15;
      const a1 = a0 + 30;
      const midRad = ((a0 + 15) - 90) * Math.PI / 180;
      [
        { letter: 'B', rIn: 68, rOut: 104, rTxt: 86, lbl: e.num + 'B' },
        { letter: 'A', rIn: 34, rOut: 66,  rTxt: 50, lbl: e.num + 'A' },
      ].forEach((ring) => {
        const code = e.num + ring.letter;
        const isSel = (e.num === state.num && ring.letter === state.letter);
        const isComp = compatCodes.has(code);

        const path = document.createElementNS(NS, 'path');
        path.setAttribute('d', wedgePath(110, 110, ring.rIn, ring.rOut, a0 + 1, a1 - 1));
        path.setAttribute('class', 'hx-cw-wedge');
        path.setAttribute('tabindex', '0');
        path.setAttribute('role', 'button');
        path.setAttribute('aria-label', code + ' ' + keyLabel(e.num, ring.letter));
        path.setAttribute('fill', e.color);
        path.setAttribute('fill-opacity', isSel ? '0.96' : (isComp ? '0.62' : '0.22'));
        path.setAttribute('stroke', isSel ? '#ffffff' : (isComp ? '#fbbf24' : 'rgba(15,18,23,0.6)'));
        path.setAttribute('stroke-width', isSel ? '2.2' : (isComp ? '1.4' : '0.8'));
        const pick = () => {
          state.num = e.num;
          state.letter = ring.letter;
          renderWheel();
        };
        path.addEventListener('click', pick);
        path.addEventListener('keydown', (ev) => {
          if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); pick(); }
        });
        svg.appendChild(path);

        const tx = 110 + ring.rTxt * Math.cos(midRad);
        const ty = 110 + ring.rTxt * Math.sin(midRad) + 3.5;
        const txt = document.createElementNS(NS, 'text');
        txt.setAttribute('x', tx.toFixed(1));
        txt.setAttribute('y', ty.toFixed(1));
        txt.setAttribute('text-anchor', 'middle');
        txt.setAttribute('font-size', '9.5');
        txt.setAttribute('font-weight', isSel ? '800' : '700');
        txt.setAttribute('fill', isSel ? '#ffffff' : 'var(--tx0, #f2f5fa)');
        txt.setAttribute('pointer-events', 'none');
        txt.textContent = ring.lbl;
        svg.appendChild(txt);
      });
    });

    const centerTxt = document.createElementNS(NS, 'text');
    centerTxt.setAttribute('x', '110');
    centerTxt.setAttribute('y', '114');
    centerTxt.setAttribute('text-anchor', 'middle');
    centerTxt.setAttribute('font-size', '12');
    centerTxt.setAttribute('font-weight', '800');
    centerTxt.setAttribute('fill', 'currentColor');
    centerTxt.textContent = keyShort(state.num, state.letter);
    svg.appendChild(centerTxt);

    svgWrap.replaceChildren(svg);

    selKeyEl.replaceChildren(
      h('span', null, keyLabel(state.num, state.letter)),
      h('span.hx-cw-sel-code', null, state.num + state.letter),
    );

    matchesEl.replaceChildren(
      h('div.hx-cw-match-row', null, h('span.hx-cw-match-lbl', null, 'Energy Up (+1)'), h('span.hx-cw-match-val', null, comp.energyUp.code + ' · ' + comp.energyUp.name)),
      h('div.hx-cw-match-row', null, h('span.hx-cw-match-lbl', null, 'Energy Down (-1)'), h('span.hx-cw-match-val', null, comp.energyDn.code + ' · ' + comp.energyDn.name)),
      h('div.hx-cw-match-row', null, h('span.hx-cw-match-lbl', null, 'Relative Maj/Min'), h('span.hx-cw-match-val', null, comp.relative.code + ' · ' + comp.relative.name)),
      h('div.hx-cw-match-row', null, h('span.hx-cw-match-lbl', null, 'Energy Boost (+2)'), h('span.hx-cw-match-val', null, comp.boost.code + ' · ' + comp.boost.name)),
    );

    chordsEl.replaceChildren();
    getDiatonicChords(state.num, state.letter).forEach((ch) => {
      chordsEl.appendChild(h('button.hx-cw-chord-btn', {
        type: 'button',
        title: 'Audition ' + ch.name,
        onclick: () => playChord(ch.notes),
      }, h('span.hx-cw-chord-deg', null, ch.deg), h('span.hx-cw-chord-name', null, ch.name)));
    });
  }

  function applySongKey() {
    const e = entryFor(state.num);
    const rootPc = state.letter === 'B' ? e.majMidi : e.minMidi;
    const scale = state.letter === 'B' ? 'major' : 'minor';
    const label = keyLabel(state.num, state.letter);
    if (typeof HX.setSongKey === 'function') {
      HX.setSongKey(rootPc, scale);
      if (HX.toast) HX.toast('Song key set to ' + label + ' (' + state.num + state.letter + ')', 2000);
    } else if (HX.S && HX.S.session) {
      HX.S.session.key = label;
      HX.S.session.scale = scale;
      if (HX.emit) HX.emit('session');
      if (HX.toast) HX.toast('Song key set to ' + label + ' (' + state.num + state.letter + ')', 2000);
    } else if (HX.toast) {
      HX.toast('No active session to apply key', 2000);
    }
  }

  function buildDrawer() {
    if (drawer) return drawer;
    svgWrap = h('div.hx-cw-svg-wrap#hxCwSvgWrap');
    selKeyEl = h('div.hx-cw-sel-key#hxCwSelKey');
    matchesEl = h('div.hx-cw-matches#hxCwMatches');
    chordsEl = h('div.hx-cw-chords#hxCwChords');

    drawer = h('aside.hx-cw-drawer#hxCamelotDrawer', { role: 'region', 'aria-label': 'Camelot Wheel and Harmonic Compass', hidden: true },
      h('div.hx-cw-head', null,
        h('div.hx-cw-title', null, 'Camelot Wheel & Harmonic Compass', h('span.hx-cw-badge', null, '⌥⇧K')),
        h('button.hx-cw-close#hxCwClose', { type: 'button', 'aria-label': 'Close Camelot Wheel', onclick: close }, '×'),
      ),
      h('div.hx-cw-body', null,
        h('div.hx-cw-top', null,
          svgWrap,
          h('div.hx-cw-info', null,
            selKeyEl,
            matchesEl,
            h('button.hx-cw-btn#hxCwSetKeyBtn', { type: 'button', onclick: applySongKey }, 'Set Song Key'),
          ),
        ),
        h('div.hx-cw-sec-h', null, 'Diatonic Chords (click any chord to audition)'),
        chordsEl,
      ),
    );
    document.body.appendChild(drawer);
    renderWheel();
    return drawer;
  }

  let returnFocus = null;
  function open() {
    if (!h) return;   /* HX.h not loaded: there is nothing to build the panel with */
    buildDrawer();
    renderWheel();
    if (!state.open) returnFocus = document.activeElement;
    state.open = true;
    drawer.hidden = false;
  }

  function close() {
    state.open = false;
    if (!drawer) return;
    const hadFocus = drawer.contains(document.activeElement);
    drawer.hidden = true;
    /* the focus was in the hidden panel: give it back to where it came from, not to the page body */
    const back = returnFocus;
    returnFocus = null;
    if (hadFocus && back && back.isConnected && typeof back.focus === 'function') { try { back.focus(); } catch (_) {} }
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
      e.stopImmediatePropagation();
      close();
      return;
    }
    if ((HX.modalOpen && HX.modalOpen()) || (HX.noEngineScreen && HX.noEngineScreen())) return;
    if (!e.metaKey && !e.ctrlKey && e.altKey && e.shiftKey && e.code === 'KeyK' && !isTextEditable) {
      e.preventDefault();
      toggle();
    }
  });

  function wireMenu() {
    const btn = document.getElementById('btnOptCamelot');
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

  HX.camelotWheel = { open, close, toggle, getCompatible, getDiatonicChords, isOpen: () => state.open };
})();
