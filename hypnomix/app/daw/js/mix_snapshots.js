/* HypnoDAW · Mix Snapshots A/B/C/D (v1.8.0)
 * Store & instantly recall up to 4 complete mixer states (faders, pans, mutes, solos)
 * as a single undoable HX.commit() batch with live diff readout and scope filters.
 * Shortcut: Option+Shift+X
 */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX) return;
  const h = HX.h;

  const STORAGE_PREFIX = 'hx.mixSnapshots.v1:';
  const SLOTS = ['A', 'B', 'C', 'D'];
  const DEFAULT_NAMES = {
    A: 'Mix A · Baseline',
    B: 'Mix B · Vocal Up',
    C: 'Mix C · Wide / Lush',
    D: 'Mix D · Alternate',
  };

  const state = {
    open: false,
    activeSlot: null,
    scope: { fader: true, pan: true, muteSolo: true },
    slots: { A: null, B: null, C: null, D: null },
    sessionKey: '',
  };

  let drawerEl = null;

  const keyLabel = (k) => (typeof HX.prettyKey === 'function' ? HX.prettyKey(k) : k);

  /* A snapshot read back from storage may be damaged (hand-edited, cut short, written by an older build).
     Keep only tracks whose values are real numbers: a fader recalled as null or text would reach the engine as
     NaN. A bank with nothing usable in it is treated as empty. */
  function cleanSnapshot(raw, slotId) {
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
    const src = raw.tracks;
    if (!src || typeof src !== 'object' || Array.isArray(src)) return null;
    const tracks = {};
    Object.keys(src).forEach((id) => {
      const t = src[id];
      if (!t || typeof t !== 'object') return;
      const fader = Number(t.fader);
      const pan = Number(t.pan);
      if (t.fader == null || t.fader === '' || !Number.isFinite(fader)) return;
      tracks[id] = {
        name: String(t.name == null ? id : t.name),
        fader,
        pan: (t.pan == null || t.pan === '' || !Number.isFinite(pan)) ? 0 : Math.max(-1, Math.min(1, pan)),
        mute: !!t.mute,
        solo: !!t.solo,
        isMaster: !!t.isMaster,
      };
    });
    const ids = Object.keys(tracks);
    if (!ids.length) return null;
    const savedAt = Number(raw.savedAt);
    return {
      label: (typeof raw.label === 'string' && raw.label.trim()) ? raw.label.trim().slice(0, 40) : DEFAULT_NAMES[slotId],
      savedAt: Number.isFinite(savedAt) && savedAt > 0 ? savedAt : 0,
      trackCount: ids.length,
      tracks,
    };
  }

  function sessionKey() {
    const s = HX.S && HX.S.session;
    return String((s && (s.path || s.id || s.name)) || 'default');
  }

  function loadSlots() {
    const key = sessionKey();
    if (state.sessionKey === key) return;
    state.sessionKey = key;
    state.activeSlot = null;
    try {
      const raw = window.localStorage && window.localStorage.getItem(STORAGE_PREFIX + key);
      const parsed = raw ? JSON.parse(raw) : null;
      SLOTS.forEach((id) => {
        state.slots[id] = (parsed && typeof parsed === 'object') ? cleanSnapshot(parsed[id], id) : null;
      });
    } catch (_) {
      SLOTS.forEach((id) => { state.slots[id] = null; });
    }
  }

  function saveSlots() {
    const key = sessionKey();
    state.sessionKey = key;
    try {
      if (window.localStorage) {
        window.localStorage.setItem(STORAGE_PREFIX + key, JSON.stringify(state.slots));
      }
    } catch (_) {}
  }

  function fmt12h(ts) {
    try {
      if (!Number.isFinite(ts) || ts <= 0) return 'saved earlier';
      const d = new Date(ts);
      let hr = d.getHours();
      if (!Number.isFinite(hr)) return 'saved earlier';
      const mn = String(d.getMinutes()).padStart(2, '0');
      const ampm = hr >= 12 ? 'PM' : 'AM';
      hr = hr % 12 || 12;
      return hr + ':' + mn + ' ' + ampm;
    } catch (_) {
      return '';
    }
  }

  function allTracks() {
    return (typeof HX.allTracks === 'function' ? HX.allTracks() : []) || [];
  }

  function captureCurrentMix(slotId) {
    const tracks = {};
    allTracks().forEach((tr) => {
      if (!tr || !tr.id) return;
      tracks[String(tr.id)] = {
        name: String(tr.name || tr.id),
        fader: Number.isFinite(tr.faderDb) ? tr.faderDb : (Number.isFinite(tr.fader) ? tr.fader : 0),
        pan: Number.isFinite(tr.pan) ? tr.pan : 0,
        mute: !!tr.mute,
        solo: !!tr.solo,
        isMaster: !!tr.isMaster,
      };
    });
    const prev = state.slots[slotId];
    return {
      label: (prev && prev.label) ? prev.label : DEFAULT_NAMES[slotId],
      savedAt: Date.now(),
      trackCount: Object.keys(tracks).length,
      tracks,
    };
  }

  function computeDiff(snap) {
    if (!snap || !snap.tracks) return { changedTracks: 0, maxDbDelta: 0 };
    let changed = 0;
    let maxDb = 0;
    allTracks().forEach((tr) => {
      if (!tr || !tr.id) return;
      const saved = snap.tracks[String(tr.id)];
      if (!saved) return;
      let trChanged = false;
      if (state.scope.fader) {
        const curF = Number.isFinite(tr.faderDb) ? tr.faderDb : (Number.isFinite(tr.fader) ? tr.fader : 0);
        const delta = Math.abs(curF - saved.fader);
        if (delta > 0.05) {
          trChanged = true;
          if (delta > maxDb) maxDb = delta;
        }
      }
      if (state.scope.pan && !tr.isMaster) {
        const curP = Number.isFinite(tr.pan) ? tr.pan : 0;
        if (Math.abs(curP - saved.pan) > 0.01) trChanged = true;
      }
      if (state.scope.muteSolo && !tr.isMaster) {
        if (!!tr.mute !== !!saved.mute || !!tr.solo !== !!saved.solo) trChanged = true;
      }
      if (trChanged) changed += 1;
    });
    return { changedTracks: changed, maxDbDelta: maxDb };
  }

  function storeSlot(slotId) {
    loadSlots();
    state.slots[slotId] = captureCurrentMix(slotId);
    state.activeSlot = slotId;
    saveSlots();
    if (HX.toast) HX.toast('Stored Mix Snapshot ' + slotId + ' (' + state.slots[slotId].trackCount + ' tracks)', 2200);
    render();
  }

  function recallSlot(slotId) {
    loadSlots();
    const snap = state.slots[slotId];
    if (!snap || !snap.tracks) {
      if (HX.toast) HX.toast('Snapshot ' + slotId + ' is empty — click Store first', 2200);
      return;
    }
    /* an export is running or the engine stopped: HX.commit would refuse the edit, so do not announce a recall */
    if (typeof HX.editBlocked === 'function' && HX.editBlocked()) {
      if (typeof HX.refuseEdit === 'function') HX.refuseEdit([]);
      return;
    }
    const ops = [];
    allTracks().forEach((tr) => {
      if (!tr || !tr.id) return;
      const saved = snap.tracks[String(tr.id)];
      if (!saved) return;
      if (state.scope.fader) {
        const curF = Number.isFinite(tr.faderDb) ? tr.faderDb : (Number.isFinite(tr.fader) ? tr.fader : 0);
        if (Math.abs(curF - saved.fader) > 0.05) {
          ops.push({ trackId: tr.id, param: 'fader', before: curF, after: saved.fader });
        }
      }
      if (state.scope.pan && !tr.isMaster) {
        const curP = Number.isFinite(tr.pan) ? tr.pan : 0;
        if (Math.abs(curP - saved.pan) > 0.01) {
          ops.push({ trackId: tr.id, param: 'pan', before: curP, after: saved.pan });
        }
      }
      if (state.scope.muteSolo && !tr.isMaster) {
        if (!!tr.mute !== !!saved.mute) ops.push({ trackId: tr.id, param: 'mute', before: !!tr.mute, after: !!saved.mute });
        if (!!tr.solo !== !!saved.solo) ops.push({ trackId: tr.id, param: 'solo', before: !!tr.solo, after: !!saved.solo });
      }
    });
    const presentIds = new Set(allTracks().map((t) => String(t && t.id)));
    const missingCount = Object.keys(snap.tracks).filter((id) => !presentIds.has(id)).length;
    const missingNote = missingCount ? (' · ' + missingCount + ' removed track' + (missingCount === 1 ? '' : 's') + ' skipped') : '';
    state.activeSlot = slotId;
    if (ops.length && typeof HX.commit === 'function') {
      const done = HX.commit('Recall Mix Snapshot ' + slotId + ' (' + snap.label + ')', ops);
      if (done && typeof done.catch === 'function') {
        done.catch((err) => { if (HX.toast) HX.toast('Could not recall Snapshot ' + slotId + ': ' + ((err && err.message) || 'the engine refused the change'), 3200); });
      }
      if (HX.toast) HX.toast('Recalled Snapshot ' + slotId + ' (' + ops.length + ' param' + (ops.length === 1 ? '' : 's') + ' updated · ' + keyLabel('⌘Z') + ' to undo' + missingNote + ')', 2600);
    } else {
      if (HX.toast) HX.toast('Mix already matches Snapshot ' + slotId + missingNote, 2000);
    }
    render();
  }

  function clearSlot(slotId) {
    loadSlots();
    state.slots[slotId] = null;
    if (state.activeSlot === slotId) state.activeSlot = null;
    saveSlots();
    if (HX.toast) HX.toast('Cleared Mix Snapshot ' + slotId, 1800);
    render();
  }

  function renameSlot(slotId, nextLabel) {
    loadSlots();
    if (!state.slots[slotId]) return;
    state.slots[slotId].label = String(nextLabel || '').trim() || DEFAULT_NAMES[slotId];
    saveSlots();
  }

  function ensureDrawer() {
    if (drawerEl && drawerEl.isConnected) return drawerEl;
    drawerEl = h('aside.hx-ms-drawer#hxMixSnaps', {
      role: 'dialog',
      'aria-label': 'Mix Snapshots A/B/C/D',
      hidden: true,
    });
    document.body.appendChild(drawerEl);
    return drawerEl;
  }

  function render() {
    const el = ensureDrawer();
    el.hidden = !state.open;
    if (!state.open) return;
    loadSlots();
    /* the drawer is drawn again after every click: put the keyboard focus back on the same control */
    const ae = typeof document !== 'undefined' ? document.activeElement : null;
    const focusKey = (ae && el.contains(ae) && ae.getAttribute) ? (ae.getAttribute('data-action') || '') : '';

    const scopeBar = h('div.hx-ms-scope', { role: 'group', 'aria-label': 'Recall scope' },
      h('span.hx-ms-scope-lbl', null, 'Recall:'),
      [['fader', 'Faders'], ['pan', 'Pan'], ['muteSolo', 'Mute / Solo']].map(([k, lbl]) =>
        h('button.hx-ms-chip' + (state.scope[k] ? '.on' : ''), {
          type: 'button',
          'aria-pressed': String(!!state.scope[k]),
          'data-action': 'scope-' + k,
          onclick: () => { state.scope[k] = !state.scope[k]; render(); },
        }, (state.scope[k] ? '✓ ' : '') + lbl)));

    const cards = h('div.hx-ms-grid', null,
      SLOTS.map((id) => {
        const snap = state.slots[id];
        const diff = snap ? computeDiff(snap) : null;
        const isActive = state.activeSlot === id && !!snap;
        const metaText = !snap
          ? 'Empty bank — click Store to capture current mix'
          : (diff.changedTracks === 0
            ? 'Matches current mix · ' + fmt12h(snap.savedAt)
            : diff.changedTracks + ' track' + (diff.changedTracks === 1 ? '' : 's') + ' differ'
              + (diff.maxDbDelta > 0.05 ? (' · max Δ ' + diff.maxDbDelta.toFixed(1) + ' dB') : '')
              + ' · ' + fmt12h(snap.savedAt));
        return h('div.hx-ms-card' + (isActive ? '.active' : '') + (snap ? '.filled' : ''), { 'data-slot': id },
          h('div.hx-ms-card-top', null,
            h('span.hx-ms-badge', null, id),
            snap
              ? h('input.hx-ms-name', {
                  type: 'text',
                  value: snap.label,
                  maxlength: '40',
                  'aria-label': 'Snapshot ' + id + ' label',
                  'data-action': 'name-' + id,
                  onchange: (e) => renameSlot(id, e.target.value),
                })
              : h('span.hx-ms-name-empty', null, DEFAULT_NAMES[id])),
          h('div.hx-ms-meta', null, metaText),
          h('div.hx-ms-btns', null,
            h('button.btn.sm.primary', {
              type: 'button',
              disabled: !snap,
              'data-action': 'recall-' + id,
              onclick: () => recallSlot(id),
            }, 'Recall ' + id),
            h('button.btn.sm', {
              type: 'button',
              'data-action': 'store-' + id,
              onclick: () => storeSlot(id),
            }, snap ? 'Update' : 'Store'),
            snap ? h('button.btn.ghost.sm', {
              type: 'button',
              'data-action': 'clear-' + id,
              'aria-label': 'Clear Snapshot ' + id,
              onclick: () => clearSlot(id),
            }, '×') : null));
      }));

    el.replaceChildren(
      h('div.hx-ms-head', null,
        h('div.hx-ms-title', null,
          h('span.hx-ms-icon', { 'aria-hidden': 'true' }, '◫'),
          h('strong', null, 'Mix Snapshots A/B/C/D'),
          h('span.hx-ms-kbd', null, keyLabel('⌥⇧X'))),
        h('button.btn.ghost.sm', { type: 'button', 'aria-label': 'Close Mix Snapshots', 'data-action': 'close', onclick: close }, '×')),
      scopeBar,
      cards,
      h('div.hx-ms-foot', null,
        h('span', null, 'Every recall is a single ' + keyLabel('⌘Z') + ' undo step and syncs live to the engine.')));

    if (focusKey) {
      let next = Array.from(el.querySelectorAll('[data-action]')).find((n) => n.getAttribute('data-action') === focusKey && !n.disabled);
      /* Clear removes its own button: land on that bank's Store button */
      if (!next && /^clear-/.test(focusKey)) next = el.querySelector('[data-action="store-' + focusKey.slice(6) + '"]');
      if (next && typeof next.focus === 'function') { try { next.focus(); } catch (_) {} }
    }
  }

  /* 'edit' fires for every step of a fader drag: draw once per frame, not once per event */
  let renderQueued = false;
  function renderSoon() {
    if (renderQueued) return;
    if (typeof requestAnimationFrame !== 'function') { render(); return; }
    renderQueued = true;
    requestAnimationFrame(() => { renderQueued = false; if (state.open) render(); });
  }

  function open() {
    state.open = true;
    render();
  }
  function close() {
    state.open = false;
    render();
  }
  function toggle() {
    if (state.open) close();
    else open();
  }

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
      if (e.altKey && e.shiftKey && !e.metaKey && !e.ctrlKey && e.code === 'KeyX') {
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

  if (HX.on) {
    HX.on('session', () => { loadSlots(); if (state.open) render(); });
    HX.on('edit', () => {
      if (!state.open) return;
      const ae = typeof document !== 'undefined' && document.activeElement;
      if (ae && drawerEl && drawerEl.contains(ae) && ae.tagName === 'INPUT') return;
      renderSoon();
    });
  }

  function wireMenuBtn() {
    const btn = typeof document !== 'undefined' && document.getElementById('btnOptMixSnapshots');
    if (btn && !btn._hxMixSnapWired) {
      btn._hxMixSnapWired = true;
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

  HX.mixSnapshots = { open, close, toggle, storeSlot, recallSlot, clearSlot, state };
})();
