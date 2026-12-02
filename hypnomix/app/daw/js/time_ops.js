/* Hypnomix · Arrangement Time Editing (Live 12):
   ⌘I Insert Silence · ⇧⌘D Duplicate Time · ⇧⌘⌫/Delete Delete Time · ⇧⌘X Cut Time · ⇧⌘V Paste Time.
   Operates on the active loop range (or selected clip's span) and ripple-edits all non-master tracks
   as a single reversible undo step via HX.commit. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;
  const EPS = 1e-6;
  let seq = 0;

  const nonMasterTracks = () => (S.session && S.session.tracks ? S.session.tracks : [])
    .filter((t) => t && !t.isMaster && !t.isReturn);

  function spb() {
    const sr = (S.session && (S.session.sampleRate || S.session.sr)) || 48000;
    const bpm = (S.session && (S.session.tempo || S.session.bpm)) || 120;
    return (60 / bpm) * sr;
  }

  function cloneClip(c) {
    const out = Object.assign({}, c);
    if (Array.isArray(c.notes)) out.notes = c.notes.map((n) => Object.assign({}, n));
    if (Array.isArray(c.env)) out.env = c.env.map((p) => Object.assign({}, p));
    if (Array.isArray(c.warps)) out.warps = c.warps.map((w) => Object.assign({}, w));
    return out;
  }

  function freshId(base) {
    const clean = String(base || 'clip').replace(/\.t\d+$/, '');
    return clean + '.t' + (++seq);
  }

  function sliceClip(c, a, b, needFreshId) {
    const cStart = c.start, cEnd = c.start + c.len;
    const s = Math.max(cStart, a);
    const e = Math.min(cEnd, b);
    const newLen = e - s;
    if (newLen <= EPS) return null;
    const delta = s - cStart;
    const out = cloneClip(c);
    const isTrimmed = delta > EPS || e < cEnd - EPS;
    if (needFreshId || isTrimmed) out.id = freshId(c.id);
    out.start = s;
    out.len = newLen;
    if (delta > EPS) {
      out.offs = (c.offs || 0) + delta;
      if (c.offS != null) out.offS = (c.offS || 0) + delta * spb();
      if (c.pos != null) out.pos = c.pos + Math.round(delta * spb());
    }
    if (c.lenS != null) out.lenS = Math.round(newLen * spb());
    if (out.fadeIn != null) out.fadeIn = Math.min(out.fadeIn, newLen / 2);
    if (out.fadeOut != null) out.fadeOut = Math.min(out.fadeOut, newLen / 2);
    if (Array.isArray(c.notes)) {
      const nKey = c.notes.length && c.notes[0].s !== undefined ? 's' : 'start';
      const dKey = c.notes.length && c.notes[0].d !== undefined ? 'd' : 'len';
      out.notes = c.notes.reduce((acc, n) => {
        const ns = n[nKey], nd = n[dKey], ne = ns + nd;
        if (ne <= delta + EPS || ns >= delta + newLen - EPS) return acc;
        const cs = Math.max(ns, delta) - delta;
        const ce = Math.min(ne, delta + newLen) - delta;
        if (ce - cs <= EPS) return acc;
        const copy = Object.assign({}, n);
        copy[nKey] = cs;
        copy[dKey] = ce - cs;
        acc.push(copy);
        return acc;
      }, []);
    }
    return out;
  }

  function shiftClip(c, deltaBeats, needFreshId) {
    const out = cloneClip(c);
    if (needFreshId) out.id = freshId(c.id);
    out.start = Math.max(0, out.start + deltaBeats);
    if (out.pos != null) out.pos = Math.max(0, out.pos + Math.round(deltaBeats * spb()));
    return out;
  }

  function snapshotTracks() {
    const tracks = {};
    let maxEnd = (S.session && S.session.lengthBeats) || 64;
    for (const t of nonMasterTracks()) {
      tracks[t.id] = (t.clips || []).map(cloneClip);
      for (const c of t.clips || []) {
        if (c.start + c.len > maxEnd) maxEnd = c.start + c.len;
      }
    }
    return {
      tracks,
      lengthBeats: (S.session && S.session.lengthBeats) || maxEnd,
      clipId: S.ui ? S.ui.clipId : null,
    };
  }

  function computeMaxEnd(tracksMap, fallback) {
    let maxEnd = fallback || 64;
    for (const id of Object.keys(tracksMap)) {
      for (const c of tracksMap[id]) {
        if (c.start + c.len > maxEnd) maxEnd = c.start + c.len;
      }
    }
    return maxEnd;
  }

  function applySnapshot(snap) {
    if (!snap || !snap.tracks) return;
    for (const t of nonMasterTracks()) {
      if (Object.prototype.hasOwnProperty.call(snap.tracks, t.id)) {
        t.clips = snap.tracks[t.id].map(cloneClip);
        t.clips.sort((a, b) => a.start - b.start);
      }
    }
    if (snap.lengthBeats != null && S.session) S.session.lengthBeats = snap.lengthBeats;
    if (S.ui && snap.clipId !== undefined) S.ui.clipId = snap.clipId;
    if (HX.arrange) HX.arrange.dirty = true;
    HX.emit('clips');
  }

  HX.opHandlers = HX.opHandlers || {};
  HX.opHandlers.timeTracks = {
    get: () => snapshotTracks(),
    apply: (_op, v) => applySnapshot(v),
    send: (op) => {
      HX.log('mock', 'time_op ' + (op.key || 'edit'));
      return Promise.resolve();
    },
  };

  function getRange() {
    const lp = S.session && S.session.loop;
    if (lp && lp.on && lp.end > lp.start + EPS) {
      return { start: lp.start, end: lp.end, source: 'loop' };
    }
    const f = S.ui && S.ui.clipId && HX.findClip && HX.findClip(S.ui.clipId);
    if (f && f.clip && f.clip.len > EPS) {
      return { start: f.clip.start, end: f.clip.start + f.clip.len, source: 'clip' };
    }
    return null;
  }

  function requireRange(custom) {
    const r = custom || getRange();
    if (!r || !(r.end > r.start + EPS)) {
      if (HX.toast) HX.toast('Turn on Loop or select a clip to define a time range');
      return null;
    }
    return r;
  }

  function rippleInsertGap(tracksMap, at, dur) {
    const next = {};
    for (const id of Object.keys(tracksMap)) {
      const out = [];
      for (const c of tracksMap[id]) {
        const cEnd = c.start + c.len;
        if (cEnd <= at + EPS) {
          out.push(cloneClip(c));
        } else if (c.start >= at - EPS) {
          out.push(shiftClip(c, dur, false));
        } else {
          const left = sliceClip(c, c.start, at, true);
          const right = sliceClip(c, at, cEnd, true);
          if (left) out.push(left);
          if (right) out.push(shiftClip(right, dur, false));
        }
      }
      out.sort((a, b) => a.start - b.start);
      next[id] = out;
    }
    return next;
  }

  function rippleDeleteRange(tracksMap, start, end) {
    const dur = end - start;
    const next = {};
    for (const id of Object.keys(tracksMap)) {
      const out = [];
      for (const c of tracksMap[id]) {
        const cEnd = c.start + c.len;
        if (cEnd <= start + EPS) {
          out.push(cloneClip(c));
        } else if (c.start >= end - EPS) {
          out.push(shiftClip(c, -dur, false));
        } else if (c.start >= start - EPS && cEnd <= end + EPS) {
          /* completely inside deleted range: drop */
        } else {
          if (c.start < start - EPS) {
            const left = sliceClip(c, c.start, start, true);
            if (left) out.push(left);
          }
          if (cEnd > end + EPS) {
            const right = sliceClip(c, end, cEnd, true);
            if (right) out.push(shiftClip(right, -dur, false));
          }
        }
      }
      out.sort((a, b) => a.start - b.start);
      next[id] = out;
    }
    return next;
  }

  function extractRange(tracksMap, start, end) {
    const extracted = {};
    for (const id of Object.keys(tracksMap)) {
      const out = [];
      for (const c of tracksMap[id]) {
        const cEnd = c.start + c.len;
        if (cEnd <= start + EPS || c.start >= end - EPS) continue;
        const piece = sliceClip(c, start, end, true);
        if (piece) {
          piece.start = Math.max(0, piece.start - start);
          out.push(piece);
        }
      }
      extracted[id] = out;
    }
    return extracted;
  }

  function fmtRange(r) {
    if (HX.bbtStr) return HX.bbtStr(r.start) + '–' + HX.bbtStr(r.end);
    return r.start + '–' + r.end;
  }

  function commitTime(label, key, before, nextTracks) {
    const after = {
      tracks: nextTracks,
      lengthBeats: computeMaxEnd(nextTracks, before.lengthBeats),
      clipId: before.clipId,
    };
    return HX.commit(label, [{ trackId: '', param: 'timeTracks', key, before, after }]);
  }

  const T = (HX.timeOps = {
    clipboard: null,
    getRange,

    insertSilence(customRange) {
      const r = requireRange(customRange);
      if (!r) return false;
      const before = snapshotTracks();
      const dur = r.end - r.start;
      const next = rippleInsertGap(before.tracks, r.start, dur);
      commitTime('Insert silence (' + fmtRange(r) + ')', 'insertSilence', before, next);
      return true;
    },

    duplicateTime(customRange) {
      const r = requireRange(customRange);
      if (!r) return false;
      const before = snapshotTracks();
      const dur = r.end - r.start;
      const slice = extractRange(before.tracks, r.start, r.end);
      const next = rippleInsertGap(before.tracks, r.end, dur);
      for (const id of Object.keys(slice)) {
        for (const c of slice[id]) {
          next[id].push(shiftClip(c, r.end, true));
        }
        next[id].sort((a, b) => a.start - b.start);
      }
      commitTime('Duplicate time (' + fmtRange(r) + ')', 'duplicateTime', before, next);
      return true;
    },

    deleteTime(customRange) {
      const r = requireRange(customRange);
      if (!r) return false;
      const before = snapshotTracks();
      const next = rippleDeleteRange(before.tracks, r.start, r.end);
      commitTime('Delete time (' + fmtRange(r) + ')', 'deleteTime', before, next);
      return true;
    },

    cutTime(customRange) {
      const r = requireRange(customRange);
      if (!r) return false;
      const before = snapshotTracks();
      const dur = r.end - r.start;
      T.clipboard = { dur, tracks: extractRange(before.tracks, r.start, r.end) };
      const next = rippleDeleteRange(before.tracks, r.start, r.end);
      commitTime('Cut time (' + fmtRange(r) + ')', 'cutTime', before, next);
      return true;
    },

    pasteTime(atBeat) {
      if (!T.clipboard || !(T.clipboard.dur > EPS)) {
        if (HX.toast) HX.toast('Time clipboard is empty (use ⇧⌘X Cut Time first)');
        return false;
      }
      const r = getRange();
      const at = typeof atBeat === 'number'
        ? Math.max(0, atBeat)
        : (r ? r.start : Math.max(0, HX.pos ? HX.pos() : 0));
      const before = snapshotTracks();
      const dur = T.clipboard.dur;
      const next = rippleInsertGap(before.tracks, at, dur);
      for (const id of Object.keys(next)) {
        const clips = T.clipboard.tracks[id] || [];
        for (const c of clips) {
          next[id].push(shiftClip(c, at, true));
        }
        next[id].sort((a, b) => a.start - b.start);
      }
      const label = 'Paste time at ' + (HX.bbtStr ? HX.bbtStr(at) : at);
      commitTime(label, 'pasteTime', before, next);
      return true;
    },
  });

  /* ── Arrangement toolbar "Time…" menu ── */
  let pop = null;
  function closeMenu() {
    if (!pop) return;
    pop.remove();
    pop = null;
    const btn = HX.$('#timeBtn');
    if (btn) btn.setAttribute('aria-expanded', 'false');
  }
  const MENU_ITEMS = [
    { id: 'insertSilence', label: 'Insert Silence', keys: '⌘I', fn: () => T.insertSilence() },
    { id: 'duplicateTime', label: 'Duplicate Time', keys: '⇧⌘D', fn: () => T.duplicateTime() },
    { id: 'deleteTime', label: 'Delete Time', keys: '⇧⌘⌫', fn: () => T.deleteTime() },
    { id: 'cutTime', label: 'Cut Time', keys: '⇧⌘X', fn: () => T.cutTime() },
    { id: 'pasteTime', label: 'Paste Time', keys: '⇧⌘V', fn: () => T.pasteTime() },
  ];
  T.closeMenu = closeMenu;
  T.openMenu = function (anchor) {
    if (pop) { closeMenu(); return; }
    const btn = anchor || HX.$('#timeBtn');
    const r = btn && btn.getBoundingClientRect ? btn.getBoundingClientRect() : { bottom: 60, left: 200 };
    const left = Math.max(8, Math.min(r.left || 8, Math.max(8, (window.innerWidth || 1024) - 210)));
    const top = (r.bottom || 60) + 6;
    const opt = (item) => h('button.grid-opt', {
      type: 'button',
      role: 'menuitem',
      'data-time-op': item.id,
      onclick: () => { closeMenu(); item.fn(); },
    }, h('span', null, item.label), h('kbd', { style: { marginLeft: 'auto', opacity: '0.7' } }, item.keys));
    pop = h('div.grid-pop.time-ops-pop', {
      role: 'menu',
      'aria-label': 'Arrangement time editing',
      style: { top: top + 'px', left: left + 'px' },
    }, ...MENU_ITEMS.map(opt));
    document.body.append(pop);
    if (btn) btn.setAttribute('aria-expanded', 'true');
    const first = pop.querySelector('button');
    if (first && first.focus) first.focus();
    pop.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeMenu(); if (btn && btn.focus) btn.focus(); }
    });
  };
  document.addEventListener('pointerdown', (e) => {
    if (pop && !pop.contains(e.target) && e.target !== HX.$('#timeBtn')) closeMenu();
  });

  /* ── Keyboard shortcuts (Arrangement view) ── */
  const typingNow = () => {
    const a = document.activeElement;
    return !!(a && (/INPUT|TEXTAREA|SELECT/.test(a.tagName) || a.isContentEditable));
  };
  document.addEventListener('keydown', (e) => {
    if (S.ui.view !== 'arrange' || typingNow() || (HX.modalOpen && HX.modalOpen()) || e.defaultPrevented || (HX.noEngineScreen && HX.noEngineScreen())) return;
    const mod = e.metaKey || e.ctrlKey;
    if (!mod || e.altKey) return;
    const k = e.key ? e.key.toLowerCase() : '';
    if (!e.shiftKey && k === 'i') {
      e.preventDefault();
      T.insertSilence();
    } else if (e.shiftKey && k === 'd') {
      e.preventDefault();
      T.duplicateTime();
    } else if (e.shiftKey && (e.key === 'Backspace' || e.key === 'Delete')) {
      e.preventDefault();
      T.deleteTime();
    } else if (e.shiftKey && k === 'x') {
      e.preventDefault();
      T.cutTime();
    } else if (e.shiftKey && k === 'v') {
      e.preventDefault();
      T.pasteTime();
    }
  });
})();
