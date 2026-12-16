/* HypnoDAW · Session Mix Notes, Per-Track Notepad & Timestamped Playhead Markers (v1.8.0) */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX || !HX.h) return;
  const h = HX.h;

  let drawer = null;

  function storageKey() {
    const s = HX.S && HX.S.session;
    const name = (s && (s.id || s.name)) || 'default';
    return 'hx_mix_notes_' + String(name).toLowerCase().replace(/[^a-z0-9]+/g, '_');
  }

  /* A note list read back from storage may be damaged (hand-edited, cut short, written by an older build):
     keep only well-formed notes so one bad entry can never stop the drawer from opening. */
  function cleanItems(list) {
    const out = [];
    const seen = new Set();
    (Array.isArray(list) ? list : []).forEach((it, i) => {
      if (!it || typeof it !== 'object') return;
      const text = String(it.text == null ? '' : it.text).trim().slice(0, 240);
      if (!text) return;
      let id = (typeof it.id === 'string' || typeof it.id === 'number') && String(it.id) ? String(it.id) : 'mn_restored_' + i;
      while (seen.has(id)) id += '_';
      seen.add(id);
      const beat = Number(it.beat);
      out.push({ id, text, beat: Number.isFinite(beat) && beat > 0 ? beat : 0, done: !!it.done });
    });
    return out;
  }

  function cleanTrackNotes(obj) {
    const out = {};
    if (!obj || typeof obj !== 'object' || Array.isArray(obj)) return out;
    Object.keys(obj).forEach((k) => {
      if (typeof obj[k] === 'string') out[k] = obj[k];
      else if (typeof obj[k] === 'number') out[k] = String(obj[k]);
    });
    return out;
  }

  function loadStore() {
    try {
      const raw = localStorage.getItem(storageKey());
      const parsed = raw ? JSON.parse(raw) : null;
      if (parsed && typeof parsed === 'object') {
        return { items: cleanItems(parsed.items), trackNotes: cleanTrackNotes(parsed.trackNotes) };
      }
    } catch (_) {}
    return { items: [], trackNotes: {} };
  }

  /* Every change reads the stored notes again, changes them and writes them back. A drawer that is open holds
     an older copy: writing that copy back would undo notepad text typed since, or put one session's notes into
     another after the session changed. */
  function updateStore(fn) {
    const store = loadStore();
    fn(store);
    saveStore(store);
    return store;
  }

  function saveStore(data) {
    try { localStorage.setItem(storageKey(), JSON.stringify(data)); } catch (_) {}
  }

  function currentBeat() {
    let b = NaN;
    if (typeof HX.pos === 'function') {
      try { b = Number(HX.pos()); } catch (_) { b = NaN; }
    }
    if (!Number.isFinite(b)) {
      const T = HX.T;
      if (T && Number.isFinite(T.stopBeat)) b = T.stopBeat;
      else if (HX.S && HX.S.transport && Number.isFinite(HX.S.transport.beat)) b = HX.S.transport.beat;
    }
    return Number.isFinite(b) ? Math.max(0, b) : 0;
  }

  function fmtBeatTime(beat) {
    const rawBpm = Number(HX.S && HX.S.session && (HX.S.session.tempo || HX.S.session.bpm));
    const bpm = Number.isFinite(rawBpm) && rawBpm > 0 ? rawBpm : 120;
    const b = Number(beat);
    /* whole tenths first: 59.96 s reads 1:00.0, not 0:60.0 */
    const tenths = Math.round(((Number.isFinite(b) && b > 0 ? b : 0) * 60 / bpm) * 10);
    const m = Math.floor(tenths / 600);
    const s = ((tenths % 600) / 10).toFixed(1).padStart(4, '0');
    return `${m}:${s}`;
  }

  function selectedTrack() {
    const S = HX.S || {};
    const tracks = HX.allTracks ? HX.allTracks() : (S.tracks || []);
    return tracks.find((t) => t && t.id === (S.ui && S.ui.trackId)) || tracks[0] || null;
  }

  function addNote(text, beatOverride) {
    const clean = String(text || '').trim().slice(0, 240);
    if (!clean) return null;
    const beat = Number.isFinite(beatOverride) ? Math.max(0, beatOverride) : currentBeat();
    const item = { id: 'mn_' + Date.now() + '_' + Math.floor(Math.random() * 999), text: clean, beat: +beat.toFixed(3), done: false };
    updateStore((store) => { store.items.push(item); });
    if (drawer && !drawer.hidden) render({ clearDraft: true, focusInput: true });
    return item;
  }

  function jumpToBeat(beat) {
    if (typeof HX.locate === 'function') {
      try { HX.locate(beat); } catch (_) {}
    }
    if (HX.emit) HX.emit('session');
  }

  function ensureDrawer() {
    if (drawer) return drawer;
    drawer = h('section.hx-notes-drawer', {
      id: 'mixNotesDrawer',
      role: 'region',
      'aria-label': 'Session Mix Notes',
      hidden: true,
    });
    document.body.appendChild(drawer);
    return drawer;
  }

  function render(opts) {
    const d = ensureDrawer();
    const o = opts || {};
    /* drawing again must not throw away a half-typed note or move the keyboard focus out of the drawer */
    const oldInp = d.querySelector('#hxNotesInput');
    const draft = (!o.clearDraft && oldInp) ? oldInp.value : '';
    const ae = document.activeElement;
    const focusKey = (ae && d.contains(ae)) ? (ae.getAttribute('data-fk') || ae.id || '') : '';
    const caret = (ae && focusKey && typeof ae.selectionStart === 'number') ? [ae.selectionStart, ae.selectionEnd] : null;
    const store = loadStore();
    const tr = selectedTrack();
    const trKey = tr ? String(tr.id || tr.name) : '_session';

    const head = h('div.hx-notes-head', null,
      h('span.hx-notes-title', null, 'Mix Notes & Revision Markers'),
      h('span.hx-notes-spacer'),
      h('button.hx-notes-btn', { type: 'button', id: 'hxNotesCloseBtn', 'aria-label': 'Close Mix Notes', onclick: close }, '✕'),
    );

    const inp = h('input', {
      id: 'hxNotesInput',
      type: 'text',
      placeholder: `Add note at ${fmtBeatTime(currentBeat())} (e.g. De-ess chorus vocal)…`,
      'aria-label': 'New timestamped mix note',
      onkeydown: (e) => {
        /* Enter that confirms an input-method composition (Japanese, Chinese, Korean…) is not "add the note" */
        if (e.key === 'Enter' && !e.isComposing && e.keyCode !== 229) {
          e.preventDefault();
          addNote(inp.value);
        }
      },
    });
    if (draft) inp.value = draft;
    const addBtn = h('button.hx-notes-btn.is-primary', {
      id: 'hxNotesAddBtn',
      type: 'button',
      onclick: () => addNote(inp.value),
    }, '+ Mark');

    const listEl = h('div.hx-notes-list', { id: 'hxNotesList' },
      ...(store.items.length
        ? store.items.map((it) => {
            const chk = h('input', {
              type: 'checkbox',
              checked: !!it.done,
              'aria-label': 'Mark note done',
              'data-fk': 'chk:' + it.id,
              onchange: (e) => {
                const done = !!e.target.checked;
                updateStore((cur) => { cur.items.forEach((x) => { if (x.id === it.id) x.done = done; }); });
                render();
              },
            });
            const delBtn = h('button.hx-notes-btn', {
              type: 'button',
              'aria-label': 'Delete note',
              'data-fk': 'del:' + it.id,
              onclick: () => {
                updateStore((cur) => { cur.items = cur.items.filter((x) => x.id !== it.id); });
                render();
              },
            }, '×');
            return h('div.hx-notes-item' + (it.done ? '.is-done' : ''), null,
              chk,
              h('button.hx-notes-time', {
                type: 'button',
                title: 'Jump playhead to ' + fmtBeatTime(it.beat),
                'data-fk': 'time:' + it.id,
                onclick: () => jumpToBeat(it.beat),
              }, fmtBeatTime(it.beat)),
              h('span.hx-notes-txt', null, it.text),
              delBtn,
            );
          })
        : [h('div', { style: { fontSize: '11.5px', color: 'var(--tx3)' } }, 'No revision notes yet. Stamp one at the playhead above.')]),
    );

    const pad = h('textarea.hx-notes-textarea', {
      id: 'hxTrackNotepad',
      placeholder: 'Mic, preamp, tuning, synth patch or mix recall notes for this track…',
      'aria-label': 'Per-track recall notes',
      value: store.trackNotes[trKey] || '',
      oninput: (e) => {
        const cur = loadStore();
        cur.trackNotes[trKey] = e.target.value;
        saveStore(cur);
      },
    });
    pad.value = store.trackNotes[trKey] || '';

    d.replaceChildren(
      head,
      h('div.hx-notes-body', null,
        h('div.hx-notes-add-row', null, inp, addBtn),
        listEl,
        h('span.hx-notes-pad-lbl', null, 'Track Recall Notepad: ' + (tr ? (tr.name || tr.id) : 'Session')),
        pad,
      ),
    );

    let focusEl = null;
    if (o.focusInput) focusEl = inp;
    else if (focusKey) {
      focusEl = Array.from(d.querySelectorAll('[data-fk], [id]')).find((n) => (n.getAttribute('data-fk') || n.id) === focusKey) || null;
      /* the note that had the focus was deleted: stay in the drawer */
      if (!focusEl && /^(chk|del|time):/.test(focusKey)) focusEl = inp;
    }
    if (focusEl && typeof focusEl.focus === 'function') {
      try {
        focusEl.focus();
        if (caret && !o.focusInput && typeof focusEl.setSelectionRange === 'function' && /^(INPUT|TEXTAREA)$/.test(focusEl.tagName) && focusEl.type !== 'checkbox') {
          focusEl.setSelectionRange(caret[0], caret[1]);
        }
      } catch (_) {}
    }
  }

  function open() {
    const d = ensureDrawer();
    d.hidden = false;
    shownKey = storageKey();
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

  let shownKey = '';
  if (HX.on) {
    HX.on('select', () => { if (drawer && !drawer.hidden) render(); });
    /* another session was opened while the drawer is showing: show that session's notes, not the last one's */
    HX.on('session', () => {
      if (!drawer || drawer.hidden) return;
      const key = storageKey();
      if (key !== shownKey) { shownKey = key; render({ clearDraft: true }); }
    });
  }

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
    if (e.altKey && e.shiftKey && !e.metaKey && !e.ctrlKey && e.code === 'KeyN') {
      const t = e.target;
      if (t && /^(INPUT|TEXTAREA|SELECT)$/i.test(t.tagName || '')) return;
      e.preventDefault();
      toggle();
    }
  });

  HX.mixNotes = {
    open,
    close,
    toggle,
    isOpen: () => !!(drawer && !drawer.hidden),
    addNote,
    loadStore,
  };
})();
