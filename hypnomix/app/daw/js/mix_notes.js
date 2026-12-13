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

  function loadStore() {
    try {
      const raw = localStorage.getItem(storageKey());
      const parsed = raw ? JSON.parse(raw) : null;
      if (parsed && typeof parsed === 'object') {
        return {
          items: Array.isArray(parsed.items) ? parsed.items : [],
          trackNotes: parsed.trackNotes && typeof parsed.trackNotes === 'object' ? parsed.trackNotes : {},
        };
      }
    } catch (_) {}
    return { items: [], trackNotes: {} };
  }

  function saveStore(data) {
    try { localStorage.setItem(storageKey(), JSON.stringify(data)); } catch (_) {}
  }

  function currentBeat() {
    const t = HX.S && HX.S.transport;
    return (t && Number.isFinite(t.beat)) ? Math.max(0, t.beat) : 0;
  }

  function fmtBeatTime(beat) {
    const bpm = (HX.S && HX.S.session && (HX.S.session.tempo || HX.S.session.bpm)) || 120;
    const sec = (beat * 60) / bpm;
    const m = Math.floor(sec / 60);
    const s = (sec % 60).toFixed(1).padStart(4, '0');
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
    const store = loadStore();
    const beat = Number.isFinite(beatOverride) ? beatOverride : currentBeat();
    const item = { id: 'mn_' + Date.now() + '_' + Math.floor(Math.random() * 999), text: clean, beat: +beat.toFixed(3), done: false };
    store.items.push(item);
    saveStore(store);
    if (drawer && !drawer.hidden) render();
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

  function render() {
    const d = ensureDrawer();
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
        if (e.key === 'Enter') {
          e.preventDefault();
          addNote(inp.value);
        }
      },
    });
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
              onchange: (e) => {
                it.done = !!e.target.checked;
                saveStore(store);
                render();
              },
            });
            const delBtn = h('button.hx-notes-btn', {
              type: 'button',
              'aria-label': 'Delete note',
              onclick: () => {
                store.items = store.items.filter((x) => x.id !== it.id);
                saveStore(store);
                render();
              },
            }, '×');
            return h('div.hx-notes-item' + (it.done ? '.is-done' : ''), null,
              chk,
              h('button.hx-notes-time', {
                type: 'button',
                title: 'Jump playhead to ' + fmtBeatTime(it.beat),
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
  }

  function open() {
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

  if (HX.on) {
    HX.on('select', () => { if (drawer && !drawer.hidden) render(); });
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
