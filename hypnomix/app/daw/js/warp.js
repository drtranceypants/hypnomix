/* HypnoMix · warp marker handles on the Clip view waveform and thin marker lines on Arrangement clips.
   Engine tools (tests/data/engine_tools_shape.json):
     - region_get_warp { region_id }
     - region_set_warp { region_id, anchors: [{ source_time, timeline_time }] }
     - region_clear_warp { region_id }
   Human feel rule: never quantise-all; snapping is off by default and only snaps to the grid when holding Shift.
   Dragging shows the delta in ms and refuses crossing neighbours or leaving the clip. Every gesture commits once
   on release (one engine undo step). */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;
  const EPS = 0.005; /* 5 ms minimum separation between anchors and from clip edges */

  const cache = new Map(); /* regionId -> { warped, anchors: [{ source_time, timeline_time }] } */
  const cacheGen = new Map(); /* regionId -> monotonic mutation counter to reject stale async reads */
  const pendingCommitClips = new Set(); /* regionId with an in-flight engine warp commit */
  const followSyncClips = new Set(); /* regionId awaiting region_get_warp refresh after regionFollow */
  const loading = new Set();
  const srcOff = new Map(); /* regionId -> seconds where the region starts inside its audio file (take_list startSamples) */
  let selAnchor = -1; /* index of selected anchor in current clip */
  let selClipId = null;
  let restoreFocusClipId = null; /* clip id whose handle/overlay should re-receive keyboard focus after redraw */
  let activeMount = null; /* { c, overlay, renderHandles } for the currently mounted Clip view */

  function clipBounds(c) {
    const startSec = HX.beatsToSec(c.start || 0);
    const endSec = HX.beatsToSec((c.start || 0) + (c.len || 0));
    return { startSec, endSec, durSec: Math.max(0.001, endSec - startSec) };
  }

  function normAnchors(list) {
    return (list || []).map((a) => ({
      source_time: Number(a.source_time),
      timeline_time: Number(a.timeline_time),
    })).filter((a) => Number.isFinite(a.source_time) && Number.isFinite(a.timeline_time))
      .sort((a, b) => a.timeline_time - b.timeline_time);
  }

  function getCached(rid) {
    return cache.get(rid) || { warped: false, anchors: [] };
  }

  function hasFocusInside(el) {
    return typeof document !== 'undefined' && !!document.activeElement && !!el
      && typeof el.contains === 'function' && el.contains(document.activeElement);
  }

  function migrateClipRefs(oldId, newId) {
    if (!newId || newId === oldId) return;
    cache.delete(oldId);
    cacheGen.set(newId, (cacheGen.get(newId) || 0) + 1);
    pendingCommitClips.delete(oldId);
    followSyncClips.delete(oldId);
    if (selClipId === oldId) selClipId = newId;
    if (restoreFocusClipId === oldId) restoreFocusClipId = newId;
    if (srcOff.has(oldId)) {
      srcOff.set(newId, srcOff.get(oldId));
      srcOff.delete(oldId);
    }
  }

  function setCached(rid, anchors, opts) {
    const norm = normAnchors(anchors);
    cache.set(rid, { warped: norm.length > 0, anchors: norm });
    cacheGen.set(rid, (cacheGen.get(rid) || 0) + 1);
    if (HX.arrange) HX.arrange.dirty = true;
    if (!(opts && opts.skipOverlay) && activeMount && activeMount.c && activeMount.c.id === rid
        && activeMount.overlay && activeMount.overlay.isConnected !== false) {
      activeMount.renderHandles();
    }
    if (!(opts && opts.skipClipSync) && HX.warp && typeof HX.warp._syncClipFromAnchors === 'function') {
      HX.warp._syncClipFromAnchors(rid, norm, opts);
    }
    return norm;
  }

  /* validate a candidate anchor list against clip bounds and non-crossing rules */
  function validateAnchors(c, anchors) {
    const { startSec, endSec } = clipBounds(c);
    for (let i = 0; i < anchors.length; i++) {
      const a = anchors[i];
      if (a.timeline_time < startSec - 1e-6 || a.timeline_time > endSec + 1e-6) {
        return { ok: false, reason: 'outside clip' };
      }
      if (i > 0) {
        const prev = anchors[i - 1];
        if (a.timeline_time <= prev.timeline_time + EPS) {
          return { ok: false, reason: 'anchors cannot cross' };
        }
        if (a.source_time <= prev.source_time + EPS) {
          return { ok: false, reason: 'anchors cannot cross' };
        }
      }
    }
    return { ok: true };
  }

  /* snap a timeline_time (seconds) to the nearest quarter-beat grid line */
  function snapTimelineSec(c, sec) {
    const beat = HX.secToBeats(sec);
    const step = 0.25; /* sixteenth note */
    const snapped = Math.round(beat / step) * step;
    const { startSec, endSec } = clipBounds(c);
    return HX.clamp(HX.beatsToSec(snapped), startSec, endSec);
  }

  /* propose moving anchor at index `idx` to `targetSec`, with optional modifier snap */
  function proposeMove(c, anchors, idx, targetSec, opts) {
    const list = normAnchors(anchors);
    if (idx < 0 || idx >= list.length) return { ok: false, reason: 'invalid anchor' };
    const { startSec, endSec } = clipBounds(c);
    const snap = !!(opts && opts.snap);
    let t = snap ? snapTimelineSec(c, targetSec) : targetSec;
    if (t < startSec || t > endSec) {
      return { ok: false, reason: 'outside clip' };
    }
    if (idx > 0 && t <= list[idx - 1].timeline_time + EPS) {
      return { ok: false, reason: 'anchors cannot cross' };
    }
    if (idx < list.length - 1 && t >= list[idx + 1].timeline_time - EPS) {
      return { ok: false, reason: 'anchors cannot cross' };
    }
    const orig = list[idx].timeline_time;
    const deltaMs = Math.round((t - orig) * 1000);
    const next = list.map((a, i) => (i === idx ? { source_time: a.source_time, timeline_time: t } : a));
    const v = validateAnchors(c, next);
    if (!v.ok) return v;
    return { ok: true, anchors: next, timeline_time: t, deltaMs };
  }

  /* where an unwarped region starts inside its audio file, in seconds: on the engine take_list's startSamples for the
     region (read fresh before the first anchor is added: a trim moves it), null while it is not known; the mock's
     clips start at their file's beginning */
  function sourceOffset(c) {
    if (!c || !c.real || !HX.mcp || !HX.mcp.connected) return 0;
    return srcOff.has(c.id) ? srcOff.get(c.id) : null;
  }

  async function readSourceOffset(c) {
    const f = HX.findClip(c.id);
    if (!f || !HX.mcp.has || !HX.mcp.has('take_list')) return;
    try {
      const r = await HX.mcp.call('take_list', { track_id: f.track.id, include_regions: true }, { quiet: true });
      const pools = [(r && r.comp && r.comp.regions) || []].concat(((r && r.takes) || []).map((p) => p.regions || []));
      const sr = (r && r.sampleRate) || (S.session && S.session.sampleRate) || 48000;
      for (const regs of pools) {
        const g = regs.find((x) => (x.id || x.regionId) === c.id);
        if (g && typeof g.startSamples === 'number') { srcOff.set(c.id, g.startSamples / sr); return; }
      }
    } catch (e) {
      HX.log && HX.log('err', 'take_list ' + f.track.id + ' · ' + e.message);
    }
  }

  /* interpolate source_time (seconds in the ORIGINAL audio) for a new anchor at session timeline_time `sec`.
     Before the first and after the last anchor the engine plays at normal speed with that anchor's offset, so the
     new anchor keeps that offset and adding it changes nothing heard. With no anchor yet it is the region's own
     offset in its file (a trimmed or split region does not start at the file's beginning); NaN while that is not
     known, and the add is refused. */
  function interpolateSourceTime(c, anchors, sec) {
    const list = normAnchors(anchors);
    const { startSec } = clipBounds(c);
    if (!list.length) { const off = sourceOffset(c); return off == null ? NaN : sec - startSec + off; }
    if (sec <= list[0].timeline_time) return list[0].source_time - (list[0].timeline_time - sec);
    const last = list[list.length - 1];
    if (sec >= last.timeline_time) return last.source_time + (sec - last.timeline_time);
    for (let i = 0; i < list.length - 1; i++) {
      const a = list[i], b = list[i + 1];
      if (sec >= a.timeline_time && sec <= b.timeline_time) {
        const span = b.timeline_time - a.timeline_time;
        const f = span > 1e-9 ? (sec - a.timeline_time) / span : 0;
        return a.source_time + f * (b.source_time - a.source_time);
      }
    }
    return sec;
  }

  /* propose adding an anchor at `sec` */
  function proposeAdd(c, anchors, sec) {
    const { startSec, endSec } = clipBounds(c);
    if (sec < startSec + EPS || sec > endSec - EPS) {
      return { ok: false, reason: 'outside clip' };
    }
    const list = normAnchors(anchors);
    for (let i = 0; i < list.length; i++) {
      if (Math.abs(list[i].timeline_time - sec) <= EPS) {
        return { ok: false, reason: 'anchors cannot cross' };
      }
    }
    const src = interpolateSourceTime(c, list, sec);
    if (!Number.isFinite(src)) return { ok: false, reason: 'where this clip starts in its audio file is not known' };
    const next = normAnchors(list.concat([{ source_time: src, timeline_time: sec }]));
    const v = validateAnchors(c, next);
    if (!v.ok) return v;
    const idx = next.findIndex((a) => Math.abs(a.timeline_time - sec) < 1e-6);
    return { ok: true, anchors: next, index: idx };
  }

  /* propose deleting anchor at `idx` */
  function proposeDelete(c, anchors, idx) {
    const list = normAnchors(anchors);
    if (idx < 0 || idx >= list.length) return { ok: false, reason: 'no anchor selected' };
    const next = list.filter((_, i) => i !== idx);
    return { ok: true, anchors: next };
  }

  function fmtDeltaMs(ms) {
    if (!ms) return '0 ms';
    return (ms > 0 ? '+' : '\u2212') + Math.abs(ms) + ' ms';
  }

  /* register op handlers for one-undo-step commits */
  const H = (HX.opHandlers = HX.opHandlers || {});
  H.regionWarp = {
    undo: 'warp region',
    get: (op) => normAnchors(getCached(op.key).anchors),
    apply(op, v) {
      if (HX.mcp && HX.mcp.connected) pendingCommitClips.add(op.key);
      setCached(op.key, v);
      if (HX.mockWarp && (!HX.mcp || !HX.mcp.connected)) {
        HX.mockWarp.region_set_warp({ region_id: op.key, anchors: normAnchors(v) });
      }
    },
    call: (op, v) => ({
      tool: 'region_set_warp',
      args: { region_id: op.key, anchors: normAnchors(v) },
    }),
    done(op, v, r) {
      const nextId = (r && (r.regionId || r.region_id)) || op.key;
      pendingCommitClips.delete(op.key);
      pendingCommitClips.delete(nextId);
      migrateClipRefs(op.key, nextId);
      setCached(nextId, (r && r.anchors) || v);
    },
  };
  H.regionClearWarp = {
    undo: 'clear region warp',
    get: (op) => normAnchors(getCached(op.key).anchors),
    apply(op, v) {
      if (HX.mcp && HX.mcp.connected) pendingCommitClips.add(op.key);
      const clearing = !(v && v.length);
      setCached(op.key, v || [], clearing ? { clearFollow: true } : undefined);
      if (HX.mockWarp && (!HX.mcp || !HX.mcp.connected)) {
        if (v && v.length) HX.mockWarp.region_set_warp({ region_id: op.key, anchors: normAnchors(v) });
        else HX.mockWarp.region_clear_warp({ region_id: op.key });
      }
    },
    call: (op) => ({
      tool: 'region_clear_warp',
      args: { region_id: op.key },
    }),
    done(op, v, r) {
      const anchors = (r && Array.isArray(r.anchors)) ? r.anchors : (Array.isArray(v) ? v : []);
      const clearing = !anchors.length;
      if (r && (r.regionId || r.region_id) && (r.regionId || r.region_id) !== op.key) {
        op._clearNewId = r.regionId || r.region_id;
      }
      const nextId = (r && (r.regionId || r.region_id)) || (clearing && op._clearNewId) || op.key;
      const prevId = clearing ? op.key : (op._clearNewId || op.key);
      pendingCommitClips.delete(op.key);
      pendingCommitClips.delete(nextId);
      if (prevId !== nextId) migrateClipRefs(prevId, nextId);
      const opts = clearing ? { clearFollow: true } : undefined;
      setCached(nextId, anchors, opts);
      if (nextId !== op.key && HX.warp && typeof HX.warp._syncClipFromAnchors === 'function') {
        HX.warp._syncClipFromAnchors(op.key, anchors, opts);
      }
    },
  };

  async function load(c, opts) {
    if (!c || c.kind !== 'audio') return getCached(c && c.id);
    const force = !!(opts && opts.force);
    if (HX.mcp && HX.mcp.connected && c.real) {
      if (force) pendingCommitClips.delete(c.id);
      if (loading.has(c.id)) return getCached(c.id);
      const startGen = cacheGen.get(c.id) || 0;
      loading.add(c.id);
      try {
        await Promise.resolve();
        if (!force && pendingCommitClips.has(c.id) && HX.editBusy && HX.editBusy()) return getCached(c.id);
        if ((cacheGen.get(c.id) || 0) !== startGen) return getCached(c.id);
        const r = await HX.mcp.call('region_get_warp', { region_id: c.id }, { quiet: true });
        if ((cacheGen.get(c.id) || 0) !== startGen) return getCached(c.id);
        if (!force && pendingCommitClips.has(c.id) && HX.editBusy && HX.editBusy()) return getCached(c.id);
        const anchors = (r && r.anchors) || [];
        if (anchors.length && sourceOffset(c) === null) {
          await readSourceOffset(c);
          if ((cacheGen.get(c.id) || 0) !== startGen) return getCached(c.id);
        }
        setCached(c.id, anchors);
      } catch (e) {
        HX.log && HX.log('err', 'region_get_warp ' + c.id + ' · ' + e.message);
      } finally {
        loading.delete(c.id);
      }
      return getCached(c.id);
    }
    if (HX.mockWarp) {
      const r = HX.mockWarp.region_get_warp({ region_id: c.id });
      const anchors = (r && r.anchors) || [];
      if (anchors.length || cache.has(c.id)) setCached(c.id, anchors);
    }
    return getCached(c.id);
  }

  function commitSet(t, c, nextAnchors, label) {
    const before = normAnchors(getCached(c.id).anchors);
    const after = normAnchors(nextAnchors);
    return Promise.resolve(HX.commit(label, [{ trackId: t.id, param: 'regionWarp', key: c.id, before, after }]))
      .finally(() => { pendingCommitClips.delete(c.id); });
  }

  function commitClear(t, c) {
    const before = normAnchors(getCached(c.id).anchors);
    return Promise.resolve(HX.commit('Clear warp on ' + c.name, [{ trackId: t.id, param: 'regionClearWarp', key: c.id, before, after: [] }]))
      .finally(() => { pendingCommitClips.delete(c.id); });
  }

  /* mount warp overlay and Clear warp button in the Clip detail panel */
  function mountClip(wrap, cv, t, c) {
    if (!c || c.kind !== 'audio') return null;
    if (selClipId !== c.id) {
      selClipId = c.id;
      selAnchor = -1;
      if (restoreFocusClipId && restoreFocusClipId !== c.id) restoreFocusClipId = null;
    }

    const stage = h('div.warp-stage');
    const overlay = h('div.warp-overlay', {
      tabindex: '0',
      role: 'group',
      'aria-label': 'Warp markers on ' + c.name + ' (double-click or press A to add one at the playhead)',
      'data-info': 'Double-click to add a warp marker · A adds one at the playhead',
    });
    const badge = h('span.warp-delta', { hidden: true });
    const clearBtn = h('button.btn.warp-clear', {
      type: 'button',
      disabled: true,
      'data-info': 'Clear all warp markers on ' + c.name + ' (returns to original timing)',
    }, 'Clear warp');

    /* The stage takes the canvas's place wherever it sits: straight in the Clip panel, or inside the
       gain envelope's column when that editor is mounted too. The overlay is a strip along the top of
       the waveform (css), so the envelope keeps the pointer on the waveform below it. */
    const holder = cv.parentNode;
    if (holder && holder.replaceChild) holder.replaceChild(stage, cv);
    stage.append(cv, overlay, badge);

    const props = wrap.querySelector('.props');
    if (props) {
      const fromBeatOf = () => {
        const list = getCached(c.id).anchors;
        if (selAnchor >= 0 && list[selAnchor] && typeof HX.secToBeats === 'function') {
          return Math.max(0, HX.secToBeats(list[selAnchor].timeline_time) - (c.start || 0));
        }
        if (typeof HX.pos === 'function') {
          const rel = HX.pos() - (c.start || 0);
          if (rel > 0 && rel < (c.len || 4)) return rel;
        }
        return 0;
      };
      const wfhBtn = h('button.btn.sm.ghost.warp-from-here-btn', {
        type: 'button',
        'data-info': 'Warp From Here · snap transients from selected marker or playhead onward',
      }, 'Warp From Here');
      wfhBtn.addEventListener('click', () => {
        if (HX.warp && typeof HX.warp.warpFromHere === 'function') {
          HX.warp.warpFromHere(t, c, fromBeatOf(), { straight: false }).then(() => { if (overlay.isConnected) renderHandles(); });
        }
      });
      const wfhStraightBtn = h('button.btn.sm.ghost.warp-from-here-straight-btn', {
        type: 'button',
        'data-info': 'Warp From Here (Straight) · lay straight tempo grid from selected marker or playhead onward',
      }, 'Straight');
      wfhStraightBtn.addEventListener('click', () => {
        if (HX.warp && typeof HX.warp.warpFromHere === 'function') {
          HX.warp.warpFromHere(t, c, fromBeatOf(), { straight: true }).then(() => { if (overlay.isConnected) renderHandles(); });
        }
      });
      props.append(h('span', null, 'Warp'), h('span', null, clearBtn, ' ', wfhBtn, ' ', wfhStraightBtn));
    }

    let dragState = null;

    function xForSec(sec) {
      const { startSec, durSec } = clipBounds(c);
      const w = cv.clientWidth || 1;
      return HX.clamp((sec - startSec) / durSec, 0, 1) * w;
    }

    function secForClientX(clientX) {
      const rect = overlay.getBoundingClientRect();
      const w = Math.max(1, rect.width);
      const frac = (clientX - rect.left) / w;
      const { startSec, durSec } = clipBounds(c);
      return startSec + frac * durSec;
    }

    function clearRestoreFocus() {
      if (restoreFocusClipId === c.id || restoreFocusClipId === selClipId) restoreFocusClipId = null;
    }

    function renderHandles(keepFocus) {
      const data = getCached(c.id);
      const list = dragState ? dragState.preview : data.anchors;
      clearBtn.disabled = !data.anchors.length;
      if (selAnchor >= list.length) selAnchor = list.length - 1;
      const activeEl = typeof document !== 'undefined' ? document.activeElement : null;
      const hadOverlayFocus = hasFocusInside(overlay);
      const canRestore = !activeEl || (typeof document !== 'undefined' && activeEl === document.body)
        || hadOverlayFocus
        || !!(activeEl.classList && activeEl.classList.contains('warp-handle'));
      const wantFocus = !!keepFocus || hadOverlayFocus || (restoreFocusClipId === c.id && canRestore);
      overlay.innerHTML = '';
      let targetHandle = null;
      list.forEach((a, idx) => {
        const left = xForSec(a.timeline_time);
        const line = h('div.warp-line', { style: { left: left + 'px' } });
        const handle = h('button.warp-handle' + (idx === selAnchor ? '.sel' : ''), {
          type: 'button',
          style: { left: left + 'px' },
          'data-idx': String(idx),
          'aria-label': 'Warp marker ' + (idx + 1) + ' at ' + a.timeline_time.toFixed(3) + ' s (drag or arrow keys to move, Shift snaps a drag to the grid, Delete removes)',
          'data-info': 'Drag sideways to move (hold Shift to snap to grid) · ← → move 10 ms (Alt 1 ms) · Delete removes',
        });
        if (idx === selAnchor) targetHandle = handle;
        handle.addEventListener('pointerdown', (e) => {
          if (e.button !== 0) return;
          e.preventDefault();
          e.stopPropagation();
          selAnchor = idx;
          handle.focus();
          const base = normAnchors(getCached(c.id).anchors);
          dragState = { idx, base, preview: base, moved: false, lastValid: null, deltaMs: 0 };
          badge.hidden = false;
          badge.textContent = '0 ms';
          const onMove = (ev) => {
            const targetSec = secForClientX(ev.clientX);
            const prop = proposeMove(c, dragState.base, idx, targetSec, { snap: ev.shiftKey });
            if (prop.ok) {
              dragState.preview = prop.anchors;
              dragState.moved = true;
              dragState.lastValid = prop.anchors;
              dragState.deltaMs = prop.deltaMs;
              badge.textContent = fmtDeltaMs(prop.deltaMs) + (ev.shiftKey ? ' (snap)' : '');
              badge.classList.remove('err');
              renderHandles();
            } else {
              badge.textContent = prop.reason;
              badge.classList.add('err');
            }
          };
          const onUp = () => {
            window.removeEventListener('pointermove', onMove);
            window.removeEventListener('pointerup', onUp);
            window.removeEventListener('pointercancel', onUp);
            const st = dragState;
            dragState = null;
            badge.hidden = true;
            badge.classList.remove('err');
            if (st && st.moved && st.lastValid) {
              const hadFocus = hasFocusInside(overlay);
              if (hadFocus) restoreFocusClipId = c.id;
              commitSet(t, c, st.lastValid, 'Warp ' + c.name + ' (' + fmtDeltaMs(st.deltaMs) + ')')
                .then(() => { if (overlay.isConnected) renderHandles(hadFocus); })
                .then(clearRestoreFocus, clearRestoreFocus);
            } else {
              renderHandles();
            }
          };
          window.addEventListener('pointermove', onMove);
          window.addEventListener('pointerup', onUp);
          window.addEventListener('pointercancel', onUp);
          renderHandles(true);
        });
        handle.addEventListener('keydown', (e) => {
          if (HX.modalOpen && HX.modalOpen()) return;
          if (e.key === 'Delete' || e.key === 'Backspace') {
            e.preventDefault();
            e.stopPropagation();
            const prop = proposeDelete(c, getCached(c.id).anchors, idx);
            if (prop.ok) {
              selAnchor = Math.min(idx, prop.anchors.length - 1);
              restoreFocusClipId = c.id;
              commitSet(t, c, prop.anchors, 'Remove warp marker on ' + c.name)
                .then(() => { if (overlay.isConnected) renderHandles(true); })
                .then(clearRestoreFocus, clearRestoreFocus);
            }
          } else if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
            /* keyboard move: 10 ms a press (Alt: 1 ms), one undo step per press; never snaps */
            e.preventDefault();
            e.stopPropagation();
            const list = getCached(c.id).anchors;
            if (!list[idx]) return;
            const step = (e.altKey ? 0.001 : 0.01) * (e.key === 'ArrowLeft' ? -1 : 1);
            const prop = proposeMove(c, list, idx, list[idx].timeline_time + step, { snap: false });
            if (!prop.ok) { if (HX.toast) HX.toast('Cannot move warp marker: ' + prop.reason); return; }
            selAnchor = idx;
            restoreFocusClipId = c.id;
            commitSet(t, c, prop.anchors, 'Warp ' + c.name + ' (' + fmtDeltaMs(prop.deltaMs) + ')')
              .then(() => { if (overlay.isConnected) renderHandles(true); })
              .then(clearRestoreFocus, clearRestoreFocus);
          }
        });
        overlay.append(line, handle);
      });
      if (wantFocus) {
        const qHandle = (selAnchor >= 0 && typeof overlay.querySelector === 'function')
          ? overlay.querySelector('.warp-handle[data-idx="' + selAnchor + '"]')
          : null;
        const focusTarget = qHandle || targetHandle || (list.length ? null : overlay);
        if (focusTarget && typeof focusTarget.focus === 'function') {
          focusTarget.focus({ preventScroll: true });
        }
      }
    }

    async function addAt(sec) {
      if (c.real && HX.mcp && HX.mcp.connected && !getCached(c.id).anchors.length) {
        srcOff.delete(c.id);
        await readSourceOffset(c);
      }
      const prop = proposeAdd(c, getCached(c.id).anchors, sec);
      if (!prop.ok) {
        if (HX.toast) HX.toast('Cannot add warp marker: ' + prop.reason);
        return;
      }
      const hadFocus = hasFocusInside(overlay);
      if (hadFocus) restoreFocusClipId = c.id;
      selAnchor = prop.index;
      try {
        await commitSet(t, c, prop.anchors, 'Add warp marker on ' + c.name);
      } finally {
        clearRestoreFocus();
      }
      if (overlay.isConnected) renderHandles(hadFocus);
    }

    overlay.addEventListener('dblclick', (e) => {
      if (e.target && e.target.classList && e.target.classList.contains('warp-handle')) return;
      return addAt(secForClientX(e.clientX));
    });

    /* keyboard: A (or Insert) adds a marker at the playhead, as on the automation lanes */
    overlay.addEventListener('keydown', (e) => {
      if (HX.modalOpen && HX.modalOpen()) return;
      if (e.metaKey || e.ctrlKey) return;
      if (e.key !== 'a' && e.key !== 'A' && e.key !== 'Insert') return;
      if (!HX.pos) return;
      e.preventDefault();
      e.stopPropagation();
      return addAt(HX.beatsToSec(HX.pos()));
    });

    clearBtn.addEventListener('click', () => {
      if (!getCached(c.id).anchors.length) return;
      selAnchor = -1;
      commitClear(t, c).then(() => { if (overlay.isConnected) renderHandles(); });
    });

    activeMount = { c, overlay, renderHandles };
    renderHandles();
    load(c).then(() => { if (overlay.isConnected) renderHandles(); });
    return { renderHandles, overlay, clearBtn, badge };
  }

  /* draw thin warp marker lines on an Arrangement clip */
  function drawArrange(ctx, c, x, y, w, hgt, colors) {
    if (!c || c.kind !== 'audio') return;
    const data = cache.get(c.id);
    if (!data || !data.anchors.length) return;
    const { startSec, durSec } = clipBounds(c);
    ctx.save();
    ctx.strokeStyle = (colors && colors['--acc']) || '#e0a96d';
    ctx.globalAlpha = 0.85;
    ctx.lineWidth = 1;
    data.anchors.forEach((a) => {
      const frac = (a.timeline_time - startSec) / durSec;
      if (frac < 0 || frac > 1) return;
      const mx = Math.round(x + frac * w) + 0.5;
      ctx.beginPath();
      ctx.moveTo(mx, y);
      ctx.lineTo(mx, y + hgt);
      ctx.stroke();
    });
    ctx.restore();
  }

  HX.on('session', () => {
    cache.clear(); loading.clear(); srcOff.clear(); cacheGen.clear();
    pendingCommitClips.clear(); followSyncClips.clear();
    selAnchor = -1; selClipId = null; restoreFocusClipId = null; activeMount = null;
  });
  HX.on('param', (op) => {
    if (!op) return;
    if (op.param === 'regionFollow' || op.param === 'warpToggle' || op.param === 'warpMarkers') {
      if (HX.mcp && HX.mcp.connected) {
        if (op.param === 'regionFollow') followSyncClips.add(op.key);
        else pendingCommitClips.add(op.key);
      }
    }
  });
  HX.on('regions', () => {
    pendingCommitClips.clear();
    if (followSyncClips.size && HX.mcp && HX.mcp.connected && HX.findClip) {
      const ids = Array.from(followSyncClips);
      followSyncClips.clear();
      ids.forEach((id) => {
        const f = HX.findClip(id);
        if (f && f.clip && f.clip.kind === 'audio') load(f.clip, { force: true });
      });
    }
  });

  HX.warp = {
    EPS,
    cache,
    load,
    getCached,
    setCached,
    validateAnchors,
    snapTimelineSec,
    proposeMove,
    proposeAdd,
    proposeDelete,
    interpolateSourceTime,
    sourceOffset,
    readSourceOffset,
    fmtDeltaMs,
    commitSet,
    commitClear,
    mountClip,
    drawArrange,
  };
})();
