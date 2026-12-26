/* HypnoDAW · Arrangement Sections Track ("Arranger Track") (v1.8.0)
   Interactive song-structure blocks above the timeline: click to jump & loop,
   reorder left/right (moving clips in sync), duplicate section, resize bars,
   and load song-structure templates. */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX || !HX.h) return;
  const h = HX.h;

  const COLORS = ['#0284c7', '#7c3aed', '#d97706', '#059669', '#dc2626', '#db2777', '#4f46e5', '#0d9488'];

  const TEMPLATES = {
    pop: {
      label: 'Pop / Radio Structure',
      sections: [
        { name: 'Intro', bars: 4, color: '#0284c7' },
        { name: 'Verse 1', bars: 8, color: '#7c3aed' },
        { name: 'Pre-Chorus', bars: 4, color: '#0d9488' },
        { name: 'Chorus 1', bars: 8, color: '#d97706' },
        { name: 'Post-Chorus', bars: 4, color: '#ea580c' },
        { name: 'Verse 2', bars: 8, color: '#7c3aed' },
        { name: 'Pre-Chorus 2', bars: 4, color: '#0d9488' },
        { name: 'Chorus 2', bars: 8, color: '#d97706' },
        { name: 'Bridge', bars: 8, color: '#db2777' },
        { name: 'Final Chorus', bars: 8, color: '#dc2626' },
        { name: 'Outro', bars: 4, color: '#4f46e5' },
      ],
    },
    edm: {
      label: 'EDM / Club Drop',
      sections: [
        { name: 'DJ Intro', bars: 8, color: '#0284c7' },
        { name: 'Breakdown', bars: 8, color: '#7c3aed' },
        { name: 'Build-Up', bars: 8, color: '#0d9488' },
        { name: 'Drop 1', bars: 16, color: '#dc2626' },
        { name: 'Break 2', bars: 8, color: '#7c3aed' },
        { name: 'Build 2', bars: 8, color: '#0d9488' },
        { name: 'Drop 2', bars: 16, color: '#d97706' },
        { name: 'DJ Outro', bars: 8, color: '#4f46e5' },
      ],
    },
    hiphop: {
      label: 'Hip-Hop / Beat',
      sections: [
        { name: 'Intro', bars: 4, color: '#0284c7' },
        { name: 'Hook 1', bars: 8, color: '#d97706' },
        { name: 'Verse 1', bars: 16, color: '#7c3aed' },
        { name: 'Hook 2', bars: 8, color: '#d97706' },
        { name: 'Verse 2', bars: 16, color: '#7c3aed' },
        { name: 'Hook 3', bars: 8, color: '#dc2626' },
        { name: 'Outro', bars: 4, color: '#4f46e5' },
      ],
    },
  };

  let nextId = 1;
  const state = {
    selectedId: null,
    loopOnClick: true,
    sections: [],
  };

  let drawer = null;

  function beatsPerBar() {
    const s = HX.S && HX.S.session;
    const ts = s && (s.meter || s.sig || s.timeSig);
    if (Array.isArray(ts) && ts[0] > 0 && ts[1] > 0) return (ts[0] * 4) / ts[1];
    return 4;
  }

  /* bars as the ruler counts them (js/tempogrid.js): with a tempo map they are not all equally long */
  const barPos = (beat) => (typeof HX.barOf === 'function' ? HX.barOf(beat) : beat / beatsPerBar() + 1);
  const barBeat = (bar) => (typeof HX.barStart === 'function' ? HX.barStart(bar) : (bar - 1) * beatsPerBar());

  function storageKey() {
    const s = HX.S && HX.S.session;
    const id = (s && (s.id || s.path || s.name)) || 'default';
    return 'hx_arr_sections_' + String(id).toLowerCase().replace(/[^a-z0-9]+/g, '_');
  }

  function saveSections() {
    try { localStorage.setItem(storageKey(), JSON.stringify(state.sections)); } catch (_) {}
  }

  /* a stored list edited by hand, cut short or from an older build: only sections with an id and a usable length
     (a bars of NaN made every later section start at NaN), and ids that new sections can never repeat */
  function cleanSections(arr) {
    if (!Array.isArray(arr)) return [];
    const seen = new Set();
    const out = [];
    arr.forEach((s) => {
      if (!s || typeof s !== 'object') return;
      const id = (typeof s.id === 'string' || typeof s.id === 'number') ? String(s.id) : '';
      if (!id || seen.has(id)) return;
      const bars = Number(s.bars);
      if (!Number.isFinite(bars) || bars < 1) return;
      seen.add(id);
      const sec = {
        id,
        name: (typeof s.name === 'string' && s.name.trim()) ? s.name.slice(0, 64) : 'Section',
        bars: Math.round(bars),
        color: (typeof s.color === 'string' && /^#[0-9a-f]{3,8}$/i.test(s.color)) ? s.color : COLORS[out.length % COLORS.length],
      };
      if (Number.isFinite(s.startBeat) && s.startBeat >= 0) sec.startBeat = s.startBeat;
      out.push(sec);
      const m = /^sec_(\d+)$/.exec(id);
      if (m) nextId = Math.max(nextId, Number(m[1]) + 1);
    });
    return out;
  }

  function restoreSections() {
    try {
      const raw = localStorage.getItem(storageKey());
      const arr = cleanSections(raw ? JSON.parse(raw) : null);
      if (arr.length) {
        state.sections = arr;
        /* the selection survives a reload of the same list (jumping to a section emits "session", which reads it again) */
        if (!arr.some((s) => s.id === state.selectedId)) state.selectedId = arr[0].id;
      }
    } catch (_) {}
  }

  function loadTemplate(key) {
    const t = TEMPLATES[key] || TEMPLATES.pop;
    state.sections = t.sections.map((s) => ({
      id: 'sec_' + (nextId++),
      name: s.name,
      bars: s.bars,
      color: s.color,
    }));
    state.selectedId = state.sections[0] ? state.sections[0].id : null;
    if (drawer && !drawer.hidden) render();
  }

  function computeSpans() {
    let barCursor = 1;
    return state.sections.map((s) => {
      const hasExplicit = Number.isFinite(s.startBeat) && s.startBeat >= 0;
      const startBeat = hasExplicit ? s.startBeat : barBeat(barCursor);
      const at = barPos(startBeat);
      const startBar = Math.floor(at + 1e-6);
      const lenBeats = barBeat(at + s.bars) - startBeat;
      const endBar = Math.max(startBar, startBar + s.bars - 1);
      barCursor = Math.max(barCursor, endBar + 1);
      return { ...s, startBar, endBar, startBeat, endBeat: startBeat + lenBeats, lenBeats };
    });
  }

  function jumpToSection(secId) {
    const spans = computeSpans();
    const sp = spans.find((x) => x.id === secId);
    if (!sp) return;
    state.selectedId = secId;
    if (typeof HX.locate === 'function') {
      try { HX.locate(sp.startBeat); } catch (_) {}
    }
    const S = HX.S || {};
    if (state.loopOnClick && S.session) {
      S.session.loop = Object.assign({}, S.session.loop || {}, { on: true, start: sp.startBeat, end: sp.endBeat });
    }
    if (HX.emit) HX.emit('session');
    if (HX.toast) HX.toast(`Section: ${sp.name} (Bars ${sp.startBar}–${sp.endBar})`, 1500);
    if (drawer && !drawer.hidden) render();
  }

  function swapAdjacentSections(idxA, idxB) {
    if (idxA < 0 || idxB < 0 || idxA >= state.sections.length || idxB >= state.sections.length) return false;
    const lo = Math.min(idxA, idxB);
    const hi = Math.max(idxA, idxB);
    if (hi !== lo + 1) return false;

    const spans = computeSpans();
    const spanA = spans[lo];
    const spanB = spans[hi];

    // Shift clips inside spanA forward by spanB.lenBeats and clips inside spanB backward by spanA.lenBeats
    const S = HX.S || {};
    const tracks = HX.allTracks ? HX.allTracks() : (S.tracks || []);
    tracks.forEach((tr) => {
      if (!tr || !Array.isArray(tr.clips)) return;
      tr.clips.forEach((c) => {
        if (!c || !Number.isFinite(c.start)) return;
        if (c.start >= spanA.startBeat - 1e-4 && c.start < spanA.endBeat - 1e-4) {
          c.start = +(c.start + spanB.lenBeats).toFixed(4);
        } else if (c.start >= spanB.startBeat - 1e-4 && c.start < spanB.endBeat - 1e-4) {
          c.start = +(c.start - spanA.lenBeats).toFixed(4);
        }
      });
    });

    const tmp = state.sections[lo];
    state.sections[lo] = state.sections[hi];
    state.sections[hi] = tmp;
    saveSections();
    if (HX.emit) HX.emit('session');
    if (drawer && !drawer.hidden) render();
    return true;
  }

  let cloneSeq = 0;
  function deepCloneClip(c, newStart) {
    let copy;
    try { copy = typeof structuredClone === 'function' ? structuredClone(c) : JSON.parse(JSON.stringify(c)); }
    catch (_) { copy = JSON.parse(JSON.stringify(c)); }   /* a clip holding something structuredClone refuses (a function, a DOM node) */
    /* a counter as well as the time: many clips cloned in the same millisecond must not share an id */
    copy.id = 'clip_' + Date.now() + '_' + (++cloneSeq) + '_' + Math.floor(Math.random() * 100000);
    copy.start = newStart;
    return copy;
  }

  function duplicateSection(secId) {
    const idx = state.sections.findIndex((s) => s.id === secId);
    if (idx < 0) return null;
    const spans = computeSpans();
    const sp = spans[idx];
    const S = HX.S || {};
    const tracks = HX.allTracks ? HX.allTracks() : (S.tracks || []);

    // Shift clips after sp.endBeat right by sp.lenBeats, and deep-clone clips inside [sp.startBeat, sp.endBeat)
    tracks.forEach((tr) => {
      if (!tr || !Array.isArray(tr.clips)) return;
      const cloned = [];
      tr.clips.forEach((c) => {
        if (!c || !Number.isFinite(c.start)) return;
        if (c.start >= sp.endBeat - 1e-4) {
          c.start = +(c.start + sp.lenBeats).toFixed(4);
        } else if (c.start >= sp.startBeat - 1e-4 && c.start < sp.endBeat - 1e-4) {
          cloned.push(deepCloneClip(c, +(c.start + sp.lenBeats).toFixed(4)));
        }
      });
      if (cloned.length) tr.clips.push(...cloned);
    });

    const copy = {
      id: 'sec_' + (nextId++),
      name: sp.name + ' (Copy)',
      bars: sp.bars,
      color: sp.color,
    };
    state.sections.splice(idx + 1, 0, copy);
    state.selectedId = copy.id;
    saveSections();
    if (HX.emit) HX.emit('session');
    if (drawer && !drawer.hidden) render();
    return copy;
  }

  function addSection(name, bars) {
    const sec = {
      id: 'sec_' + (nextId++),
      name: name || 'Section ' + (state.sections.length + 1),
      bars: Math.max(1, Math.min(64, Number(bars) || 8)),
      color: COLORS[state.sections.length % COLORS.length],
    };
    state.sections.push(sec);
    state.selectedId = sec.id;
    saveSections();                                   /* unsaved, the next "session" event read the old list back over it */
    if (drawer && !drawer.hidden) render();
    return sec;
  }

  function deleteSection(secId) {
    if (state.sections.length <= 1) return false;
    const idx = state.sections.findIndex((s) => s.id === secId);
    if (idx < 0) return false;
    state.sections.splice(idx, 1);
    state.selectedId = state.sections[Math.min(idx, state.sections.length - 1)].id;
    saveSections();
    if (drawer && !drawer.hidden) render();
    return true;
  }

  function ensureDrawer() {
    if (drawer) return drawer;
    drawer = h('section.hx-sec-drawer', {
      id: 'arrangeSectionsDrawer',
      role: 'region',
      'aria-label': 'Arrangement Sections Track',
      hidden: true,
    });
    document.body.appendChild(drawer);
    return drawer;
  }

  function render() {
    const d = ensureDrawer();
    const spans = computeSpans();
    const totalBars = spans.reduce((a, s) => a + s.bars, 0);
    const selIdx = Math.max(0, state.sections.findIndex((s) => s.id === state.selectedId));
    const sel = state.sections[selIdx] || state.sections[0];
    if (sel) state.selectedId = sel.id;

    const tmplSel = h('select.hx-sec-sel', {
      id: 'hxSecTemplate',
      'aria-label': 'Song Structure Template',
      onchange: (e) => { if (e.target.value) { loadTemplate(e.target.value); saveSections(); } },
    },
      h('option', { value: '' }, 'Load Template…'),
      ...Object.entries(TEMPLATES).map(([k, v]) => h('option', { value: k }, v.label)),
    );

    const loopChk = h('input', {
      id: 'hxSecLoopChk',
      type: 'checkbox',
      checked: state.loopOnClick,
      onchange: (e) => { state.loopOnClick = !!e.target.checked; },
    });

    const quickAddSel = h('select.hx-sec-sel', {
      id: 'hxSecQuickAdd',
      'aria-label': 'Add Named Song Section',
      onchange: (e) => {
        const v = e.target.value;
        if (!v) return;
        const [nm, barsStr, col] = v.split('|');
        const sec = addSection(nm, Number(barsStr) || 8);
        if (sec && col) { sec.color = col; saveSections(); render(); }
        e.target.value = '';
      },
    },
      h('option', { value: '' }, '+ Add Part…'),
      h('option', { value: 'Intro|4|#0284c7' }, 'Intro (4b)'),
      h('option', { value: 'Verse|8|#7c3aed' }, 'Verse (8b)'),
      h('option', { value: 'Pre-Chorus|4|#0d9488' }, 'Pre-Chorus (4b)'),
      h('option', { value: 'Chorus|8|#d97706' }, 'Chorus (8b)'),
      h('option', { value: 'Post-Chorus|4|#ea580c' }, 'Post-Chorus (4b)'),
      h('option', { value: 'Bridge|8|#db2777' }, 'Bridge (8b)'),
      h('option', { value: 'Drop|8|#dc2626' }, 'Drop (8b)'),
      h('option', { value: 'Breakdown|8|#059669' }, 'Breakdown (8b)'),
      h('option', { value: 'Outro|4|#4f46e5' }, 'Outro (4b)'),
    );

    const head = h('div.hx-sec-head', null,
      h('span.hx-sec-title', null, `Arrangement Sections · ${totalBars} Bars`),
      tmplSel,
      quickAddSel,
      h('button.hx-sec-btn', { type: 'button', id: 'hxSecAddBtn', onclick: () => addSection('New Section', 8) }, '+ Section'),
      h('label', { style: { display: 'inline-flex', alignItems: 'center', gap: '4px', fontSize: '11.5px', color: 'var(--tx2)' } }, loopChk, 'Loop on click'),
      h('span.hx-sec-spacer'),
      h('button.hx-sec-btn', { type: 'button', id: 'hxSecCloseBtn', 'aria-label': 'Close Arrangement Sections', onclick: close }, '✕'),
    );

    const lane = h('div.hx-sec-lane', { id: 'hxSecLane' },
      ...spans.map((sp) => h('button.hx-sec-block' + (sp.id === state.selectedId ? '.is-sel' : ''), {
        type: 'button',
        'data-sec-id': sp.id,
        style: { '--sec-bg': sp.color, flex: `${sp.bars} 1 ${Math.max(88, sp.bars * 12)}px` },
        onclick: () => jumpToSection(sp.id),
      },
        h('span.hx-sec-block-name', null, sp.name),
        h('span.hx-sec-block-meta', null, `Bar ${sp.startBar} · ${sp.bars}b`),
      )),
    );

    const nameInp = h('input', {
      id: 'hxSecNameInp',
      type: 'text',
      value: sel ? sel.name : '',
      'aria-label': 'Section name',
      onchange: (e) => {
        if (!sel) return;
        sel.name = (e.target.value || '').trim().slice(0, 32) || sel.name;
        saveSections();
        render();
      },
    });
    const barsInp = h('input', {
      id: 'hxSecBarsInp',
      type: 'number', min: '1', max: '64', value: String(sel ? sel.bars : 8),
      'aria-label': 'Section length in bars',
      onchange: (e) => {
        if (!sel) return;
        sel.bars = Math.max(1, Math.min(64, Math.round(Number(e.target.value)) || sel.bars));
        saveSections();
        render();
      },
    });

    const foot = h('div.hx-sec-foot', null,
      h('span', null, 'Selected:'),
      nameInp,
      h('span', null, 'Bars'),
      barsInp,
      h('button.hx-sec-btn', { type: 'button', id: 'hxSecMoveLeft', disabled: selIdx <= 0, title: 'Swap with previous section (moves clips)', onclick: () => swapAdjacentSections(selIdx - 1, selIdx) }, '◀ Move Left'),
      h('button.hx-sec-btn', { type: 'button', id: 'hxSecMoveRight', disabled: selIdx >= state.sections.length - 1, title: 'Swap with next section (moves clips)', onclick: () => swapAdjacentSections(selIdx, selIdx + 1) }, 'Move Right ▶'),
      h('button.hx-sec-btn.is-primary', { type: 'button', id: 'hxSecDupBtn', title: 'Duplicate section and its clips', onclick: () => sel && duplicateSection(sel.id) }, 'Duplicate'),
      h('button.hx-sec-btn', { type: 'button', id: 'hxSecDelBtn', disabled: state.sections.length <= 1, onclick: () => sel && deleteSection(sel.id) }, 'Delete'),
    );

    d.replaceChildren(head, lane, foot);
  }

  function open() {
    restoreSections();
    const d = ensureDrawer();
    d.hidden = false;
    render();
  }

  function close() {
    if (drawer) drawer.hidden = true;
  }

  function toggle() {
    if (drawer && !drawer.hidden) close();
    else open();
  }

  function hasHigherModalOpen() {
    return !!document.querySelector('.overlay:not([hidden]), .hx-ss-overlay:not([hidden]), #cmdPaletteOverlay:not([hidden])');
  }

  loadTemplate('pop');

  document.addEventListener('keydown', (e) => {
    if ((HX.modalOpen && HX.modalOpen()) || (HX.noEngineScreen && HX.noEngineScreen())) return;
    if (e.key === 'Escape' && drawer && !drawer.hidden) {
      if (hasHigherModalOpen()) return;
      const t = e.target;
      if (t && /^(INPUT|TEXTAREA|SELECT)$/i.test(t.tagName || '') && !drawer.contains(t)) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      close();
      return;
    }
    if (e.altKey && e.shiftKey && !e.metaKey && !e.ctrlKey && e.code === 'KeyA') {
      const t = e.target;
      if (t && /^(INPUT|TEXTAREA|SELECT)$/i.test(t.tagName || '')) return;
      e.preventDefault();
      toggle();
    }
  });

  function createSectionFromRange(startBeat, endBeat, name) {
    restoreSections();
    const bpb = beatsPerBar();
    const a = Number(startBeat), b = Number(endBeat);
    const s0 = Number.isFinite(a) ? Math.max(0, a) : 0;
    /* an end that is not a finite number (Infinity from an open loop) is the default 4 bars, never Infinity bars */
    const s1 = Math.max(s0 + bpb, Number.isFinite(b) && b > 0 ? b : (s0 + bpb * 4));
    const bars = Math.max(1, Math.round(barPos(s1) - barPos(s0)));
    const label = String(name || '').trim() || ('Section Bar ' + Math.floor(barPos(s0) + 1e-6));
    const id = 'sec-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 6);
    const col = COLORS[state.sections.length % COLORS.length];
    state.sections.push({ id, name: label, bars, startBeat: s0, color: col });
    state.selectedId = id;
    saveSections();
    if (HX.locators && typeof HX.locators.add === 'function') {
      try { HX.locators.add(s0, label); } catch (_) {}
    }
    open();
    render();
    if (HX.toast) HX.toast('Created song section "' + label + '" (' + bars + ' bar' + (bars === 1 ? '' : 's') + ')', 2200);
    return { id, name: label, bars, startBeat: s0, endBeat: s1, color: col };
  }

  if (HX.on) {
    HX.on('session', () => {
      restoreSections();
      if (drawer && !drawer.hidden) render();
    });
  }

  HX.arrangeSections = {
    open,
    close,
    toggle,
    isOpen: () => !!(drawer && !drawer.hidden),
    loadTemplate,
    computeSpans,
    jumpToSection,
    swapAdjacentSections,
    duplicateSection,
    addSection,
    createSectionFromRange,
    deleteSection,
    getState: () => state,
  };
})();
