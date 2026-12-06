/* Hypnomix · Arrangement Time Editing (Live 12):
   ⌘I Insert Silence · ⇧⌘D Duplicate Time · ⇧⌘⌫/Delete Delete Time · ⇧⌘X Cut Time · ⇧⌘V Paste Time.
   Operates on the active loop range (or selected clip's span) and ripple-edits all non-master tracks
   as a single reversible undo step via HX.commit. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;
  const MIN_CLIP_BEATS = 1 / 128;
  let seq = 0;
  const holdingIds = new Set();

  const nonMasterTracks = () => (S.session && S.session.tracks ? S.session.tracks : [])
    .filter((t) => t && !t.isMaster && !t.isReturn);

  function spb() {
    const sr = (S.session && (S.session.sampleRate || S.session.sr)) || 48000;
    const bpm = (S.session && (S.session.tempo || S.session.bpm)) || 120;
    return (60 / bpm) * sr;
  }
  function sampleEps() {
    return Math.max(1e-4, 2 / spb());
  }
  const b2s = (b) => Math.max(0, Math.round((Number(b) || 0) * spb()));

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
    const bEps = sampleEps();
    const minLen = Math.max(bEps, MIN_CLIP_BEATS);
    const cStart = c.start, cEnd = c.start + c.len;
    const s = Math.max(cStart, a);
    const e = Math.min(cEnd, b);
    const newLen = e - s;
    if (newLen <= minLen) return null;
    const delta = s - cStart;
    const out = cloneClip(c);
    const isTrimmed = delta > bEps || e < cEnd - bEps;
    if (needFreshId || isTrimmed) out.id = freshId(c.id);
    out.start = s;
    out.len = newLen;
    if (delta > bEps) {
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
        if (ne <= delta + bEps || ns >= delta + newLen - bEps) return acc;
        const cs = Math.max(ns, delta) - delta;
        const ce = Math.min(ne, delta + newLen) - delta;
        if (ce - cs <= bEps) return acc;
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

  function computeHoldBaseBeat(tracksMap) {
    let maxEnd = (S.session && S.session.lengthBeats) || 64;
    const scan = (list) => {
      for (const c of (list || [])) {
        if (!c) continue;
        const end = (c.start || 0) + (c.len || 0);
        if (end > maxEnd) maxEnd = end;
      }
    };
    if (tracksMap) {
      for (const tid of Object.keys(tracksMap)) scan(tracksMap[tid]);
    }
    for (const t of nonMasterTracks()) scan(t.clips);
    return Math.max(4096, Math.ceil(maxEnd / 64) * 64 + 1024);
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

  const STEP_NAMES = {
    region_split: 'split region',
    region_move_to_sample: 'move region',
    region_copy_to_sample: 'copy region',
    region_resize_samples: 'resize region',
    region_remove: 'remove region',
  };
  function hasTool(name) {
    if (!HX.mcp) return false;
    if (typeof HX.mcp.has === 'function') return !!HX.mcp.has(name);
    return Array.isArray(HX.mcp.tools) && HX.mcp.tools.includes(name);
  }
  async function trackRegionIds(trackId) {
    const out = new Set();
    try {
      const rg = (HX.mcp && typeof HX.mcp.trackRegions === 'function')
        ? await HX.mcp.trackRegions(trackId)
        : await HX.mcp.call('track_get_regions', { track_id: trackId }, { quiet: true });
      for (const g of ((rg && (rg.regions || rg)) || [])) {
        const id = g && (g.regionId || g.region_id || g.id);
        if (id) out.add(id);
      }
    } catch (_) {}
    return out;
  }
  async function findNewRegionId(trackId, excludeIds, targetSample, fallbackStartIds) {
    try {
      const rg = (HX.mcp && typeof HX.mcp.trackRegions === 'function')
        ? await HX.mcp.trackRegions(trackId)
        : await HX.mcp.call('track_get_regions', { track_id: trackId }, { quiet: true });
      let best = null, bestDist = Infinity;
      for (const g of ((rg && (rg.regions || rg)) || [])) {
        const id = g && (g.regionId || g.region_id || g.id);
        if (!id || (excludeIds && excludeIds.has(id)) || (fallbackStartIds && fallbackStartIds.has(id))) continue;
        const pos = Number(g.startSample != null ? g.startSample : (g.positionSamples != null ? g.positionSamples : g.position || 0));
        const d = Math.abs(pos - targetSample);
        if (d < bestDist) { bestDist = d; best = id; }
      }
      return best;
    } catch (_) { return null; }
  }
  async function sendTimeOpLive(op, value) {
    if (!HX.mcp || !HX.mcp.connected) {
      HX.log && HX.log('mock', 'time_op ' + (op.key || 'edit'));
      return Promise.resolve();
    }
    if (value === op.before) {
      const count = Array.isArray(op.engineSteps) ? op.engineSteps.length : 0;
      for (let i = 0; i < count; i++) {
        await HX.mcp.call('session_undo', { count: 1 }).catch(() => {});
      }
      return null;
    }
    const plan = op.plan;
    if (!plan) return null;
    const bEps = sampleEps();
    const minLen = Math.max(bEps, MIN_CLIP_BEATS);
    op.engineSteps = [];
    const rollbackFns = [];
    const step = async (tool, args) => {
      const r = await HX.mcp.call(tool, args);
      const defaultName = tool === 'region_mute'
        ? ((args && args.muted) ? 'mute region' : 'unmute region')
        : (STEP_NAMES[tool] || null);
      const uName = (r && typeof r.undoStep === 'string' && r.undoStep.toLowerCase()) || defaultName;
      op.engineSteps.push(uName);
      return r;
    };
    const isRealTrack = (tid) => {
      const t = HX.track && HX.track(tid);
      return !!(t && t.real);
    };
    const runInsertLive = async (at, dur) => {
      if (hasTool('session_insert_time')) {
        await step('session_insert_time', { start_samples: b2s(at), length_samples: b2s(dur) });
        return;
      }
      const beforeTracks = (op.before && op.before.tracks) || {};
      for (const tid of Object.keys(beforeTracks)) {
        if (!isRealTrack(tid)) continue;
        const clips = (beforeTracks[tid] || []).filter((c) => c && c.real);
        if (!clips.length) continue;
        const knownIds = await trackRegionIds(tid);
        const toMove = [];
        for (const c of clips) {
          const cEnd = c.start + c.len;
          if (cEnd <= at + bEps) continue;
          if (c.start >= at - bEps) {
            toMove.push({ id: c.id, sample: b2s(c.start + dur), orig: c.start });
          } else {
            const leftLen = at - c.start, rightLen = cEnd - at;
            if (rightLen <= minLen) continue;
            if (leftLen <= minLen) {
              toMove.push({ id: c.id, sample: b2s(at + dur), orig: c.start });
            } else {
              knownIds.add(c.id);
              const rs = await step('region_split', { regionId: c.id, sample: b2s(at) });
              let rightId = (rs && (rs.rightRegionId || rs.right_region_id || (Array.isArray(rs.regions) && rs.regions[1] && (rs.regions[1].regionId || rs.regions[1].id)))) || null;
              if (!rightId) rightId = await findNewRegionId(tid, knownIds, b2s(at));
              if (rightId) {
                knownIds.add(rightId);
                toMove.push({ id: rightId, sample: b2s(at + dur), orig: at });
              }
            }
          }
        }
        toMove.sort((a, b) => b.orig - a.orig);
        for (const m of toMove) {
          await step('region_move_to_sample', { regionId: m.id, sample: m.sample });
        }
      }
    };
    const runDeleteLive = async (start, end) => {
      if (hasTool('session_delete_time')) {
        await step('session_delete_time', { start_samples: b2s(start), end_samples: b2s(end) });
        return;
      }
      const dur = end - start;
      const beforeTracks = (op.before && op.before.tracks) || {};
      for (const tid of Object.keys(beforeTracks)) {
        if (!isRealTrack(tid)) continue;
        const clips = (beforeTracks[tid] || []).filter((c) => c && c.real);
        if (!clips.length) continue;
        const knownIds = await trackRegionIds(tid);
        const toMove = [];
        for (const c of clips) {
          const cEnd = c.start + c.len;
          if (cEnd <= start + bEps) continue;
          if (c.start >= end - bEps) {
            toMove.push({ id: c.id, sample: b2s(Math.max(0, c.start - dur)), orig: c.start });
            continue;
          }
          if (c.start >= start - bEps && cEnd <= end + bEps) {
            await step('region_remove', { region_id: c.id });
            continue;
          }
          const hasLeft = (start - c.start) > minLen;
          const hasRight = (cEnd - end) > minLen;
          if (!hasLeft && !hasRight) {
            await step('region_remove', { region_id: c.id });
          } else if (hasLeft && !hasRight) {
            await step('region_resize_samples', { regionId: c.id, startSample: b2s(c.start), endSample: b2s(start) });
          } else if (!hasLeft && hasRight) {
            await step('region_resize_samples', { regionId: c.id, startSample: b2s(end), endSample: b2s(cEnd) });
            toMove.push({ id: c.id, sample: b2s(start), orig: end });
          } else {
            knownIds.add(c.id);
            const rs = await step('region_split', { regionId: c.id, sample: b2s(start) });
            let rightId = (rs && (rs.rightRegionId || rs.right_region_id || (Array.isArray(rs.regions) && rs.regions[1] && (rs.regions[1].regionId || rs.regions[1].id)))) || null;
            if (!rightId) rightId = await findNewRegionId(tid, knownIds, b2s(start));
            if (rightId) {
              knownIds.add(rightId);
              await step('region_resize_samples', { regionId: rightId, startSample: b2s(end), endSample: b2s(cEnd) });
              toMove.push({ id: rightId, sample: b2s(start), orig: end });
            }
          }
        }
        toMove.sort((a, b) => a.orig - b.orig);
        for (const m of toMove) {
          await step('region_move_to_sample', { regionId: m.id, sample: m.sample });
        }
      }
    };
    const copyPieceLive = async (tid, srcId, targetStart, trimLeft, keepLen, isSlice) => {
      const knownIds = isSlice ? await trackRegionIds(tid) : null;
      const targetSample = b2s(targetStart);
      const rc = await step('region_copy_to_sample', { regionId: srcId, sample: targetSample, trackId: tid });
      if (!isSlice) return;
      let newId = (rc && (rc.regionId || rc.region_id || rc.id)) || null;
      if (!newId) newId = await findNewRegionId(tid, knownIds, targetSample);
      if (newId) {
        await step('region_resize_samples', { regionId: newId, startSample: b2s(targetStart + trimLeft), endSample: b2s(targetStart + trimLeft + keepLen) });
        if (trimLeft > bEps) {
          await step('region_move_to_sample', { regionId: newId, sample: targetSample });
        }
      }
    };
    try {
      if (plan.kind === 'insert') {
        await runInsertLive(plan.at, plan.dur);
      } else if (plan.kind === 'delete') {
        await runDeleteLive(plan.start, plan.end);
      } else if (plan.kind === 'cut') {
        op._clearedHolds = [];
        for (const hid of Array.from(holdingIds)) {
          await step('region_remove', { region_id: hid });
          holdingIds.delete(hid);
          op._clearedHolds.push(hid);
          rollbackFns.push(() => holdingIds.add(hid));
        }
        const cbTracks = plan.clipSources || {};
        let holdCursor = computeHoldBaseBeat(op.before && op.before.tracks);
        op._heldEntries = [];
        for (const tid of Object.keys(cbTracks)) {
          if (!isRealTrack(tid)) continue;
          const entries = cbTracks[tid] || [];
          if (!entries.some((p) => p && p.real && p.srcId)) continue;
          const knownIds = await trackRegionIds(tid);
          for (const hid of holdingIds) knownIds.add(hid);
          for (const p of entries) {
            if (!p || !p.real || !p.srcId) continue;
            const holdBeat = holdCursor;
            holdCursor += Math.ceil(Math.max(1, p.srcLen || ((p.trimLeft || 0) + (p.len || 0)))) + 4;
            const holdSample = b2s(holdBeat);
            const rc = await step('region_copy_to_sample', { regionId: p.srcId, sample: holdSample, trackId: tid });
            let holdId = (rc && (rc.regionId || rc.region_id || rc.id)) || null;
            if (!holdId) holdId = await findNewRegionId(tid, knownIds, holdSample);
            if (!holdId) throw new Error('could not stage cut clip for paste: ' + p.srcId);
            knownIds.add(holdId);
            if (p.isSlice) {
              await step('region_resize_samples', {
                regionId: holdId,
                startSample: b2s(holdBeat + (p.trimLeft || 0)),
                endSample: b2s(holdBeat + (p.trimLeft || 0) + p.len),
              });
            }
            let mutedIt = false;
            if (!p.origMuted && hasTool('region_mute')) {
              await step('region_mute', { region_id: holdId, muted: true });
              mutedIt = true;
            }
            const prevHoldId = p.holdId;
            const prevConsumed = p.holdConsumed;
            const prevMuted = p.holdMuted;
            p.holdId = holdId;
            p.holdConsumed = false;
            p.holdMuted = mutedIt;
            holdingIds.add(holdId);
            op._heldEntries.push({ p, holdId });
            rollbackFns.push(() => {
              holdingIds.delete(holdId);
              p.holdId = prevHoldId;
              p.holdConsumed = prevConsumed;
              p.holdMuted = prevMuted;
            });
          }
        }
        await runDeleteLive(plan.start, plan.end);
      } else if (plan.kind === 'duplicate') {
        await runInsertLive(plan.end, plan.dur);
        const beforeTracks = (op.before && op.before.tracks) || {};
        for (const tid of Object.keys(beforeTracks)) {
          if (!isRealTrack(tid)) continue;
          for (const c of (beforeTracks[tid] || [])) {
            if (!c || !c.real) continue;
            const cEnd = c.start + c.len;
            const s = Math.max(c.start, plan.start);
            const e = Math.min(cEnd, plan.end);
            if (e - s <= minLen) continue;
            const trimLeft = s - c.start;
            const isSlice = trimLeft > bEps || e < cEnd - bEps;
            await copyPieceLive(tid, c.id, plan.end + (s - plan.start), trimLeft, e - s, isSlice);
          }
        }
      } else if (plan.kind === 'paste') {
        const cbTracks = plan.clipSources || {};
        const beforeTracks = (op.before && op.before.tracks) || {};
        let holdCursor = computeHoldBaseBeat(beforeTracks);
        const tempHoldByEntry = new Map();
        op._movedHolds = [];
        op._tempHolds = [];
        for (const tid of Object.keys(cbTracks)) {
          if (!isRealTrack(tid)) continue;
          const bClips = beforeTracks[tid] || [];
          let knownIds = null;
          for (const p of (cbTracks[tid] || [])) {
            if (!p || !p.real || !p.holdConsumed || !p.pastedId) continue;
            const straddles = bClips.some((c) => c && c.id === p.pastedId && c.start < plan.at - bEps && (c.start + c.len) > plan.at + bEps);
            if (!straddles) continue;
            if (!knownIds) {
              knownIds = await trackRegionIds(tid);
              for (const hid of holdingIds) knownIds.add(hid);
            }
            const holdBeat = holdCursor;
            holdCursor += Math.ceil(Math.max(1, p.len || 1)) + 4;
            const holdSample = b2s(holdBeat);
            const rc = await step('region_copy_to_sample', { regionId: p.pastedId, sample: holdSample, trackId: tid });
            let tempId = (rc && (rc.regionId || rc.region_id || rc.id)) || null;
            if (!tempId) tempId = await findNewRegionId(tid, knownIds, holdSample);
            if (tempId) {
              knownIds.add(tempId);
              tempHoldByEntry.set(p, tempId);
              holdingIds.add(tempId);
              op._tempHolds.push({ holdId: tempId });
              rollbackFns.push(() => holdingIds.delete(tempId));
            }
          }
        }
        await runInsertLive(plan.at, plan.dur);
        for (const tid of Object.keys(cbTracks)) {
          if (!isRealTrack(tid)) continue;
          for (const p of (cbTracks[tid] || [])) {
            if (!p || !p.real) continue;
            const targetBeat = plan.at + (p.offset || 0);
            const targetSample = b2s(targetBeat);
            if (p.holdId && !p.holdConsumed) {
              await step('region_move_to_sample', { regionId: p.holdId, sample: targetSample });
              if (p.holdMuted && hasTool('region_mute')) {
                await step('region_mute', { region_id: p.holdId, muted: false });
              }
              const prevConsumed = p.holdConsumed;
              const prevPasted = p.pastedId;
              holdingIds.delete(p.holdId);
              p.holdConsumed = true;
              p.pastedId = p.holdId;
              op._movedHolds.push({ p, holdId: p.holdId });
              rollbackFns.push(() => {
                p.holdConsumed = prevConsumed;
                p.pastedId = prevPasted;
                holdingIds.add(p.holdId);
              });
            } else if (tempHoldByEntry.has(p)) {
              const tempId = tempHoldByEntry.get(p);
              await step('region_move_to_sample', { regionId: tempId, sample: targetSample });
              holdingIds.delete(tempId);
            } else if (p.holdConsumed && p.pastedId) {
              await copyPieceLive(tid, p.pastedId, targetBeat, 0, p.len, false);
            } else if (p.srcId) {
              await copyPieceLive(tid, p.srcId, targetBeat, p.trimLeft || 0, p.len, !!p.isSlice);
            }
          }
        }
      }
    } catch (err) {
      for (let i = rollbackFns.length - 1; i >= 0; i--) {
        try { rollbackFns[i](); } catch (_) {}
      }
      for (let i = op.engineSteps.length - 1; i >= 0; i--) {
        await HX.mcp.call('session_undo', { count: 1 }).catch(() => {});
      }
      op.engineSteps = [];
      throw err;
    }
    return null;
  }

  HX.opHandlers = HX.opHandlers || {};
  HX.opHandlers.timeTracks = {
    undo: null,
    tracks: () => nonMasterTracks().map((t) => t.id),
    get: () => snapshotTracks(),
    apply: (_op, v) => applySnapshot(v),
    send: (op, value) => sendTimeOpLive(op, value),
    done(op, value) {
      const isUndo = (value === op.before);
      if (Array.isArray(op._heldEntries)) {
        for (const { p, holdId } of op._heldEntries) {
          if (isUndo) {
            holdingIds.delete(holdId);
            p.holdConsumed = false;
          } else {
            holdingIds.add(holdId);
            p.holdConsumed = false;
          }
        }
      }
      if (Array.isArray(op._clearedHolds)) {
        for (const hid of op._clearedHolds) {
          if (isUndo) holdingIds.add(hid);
          else holdingIds.delete(hid);
        }
      }
      if (Array.isArray(op._movedHolds)) {
        for (const { p, holdId } of op._movedHolds) {
          if (isUndo) {
            p.holdConsumed = false;
            holdingIds.add(holdId);
          } else {
            p.holdConsumed = true;
            holdingIds.delete(holdId);
          }
        }
      }
      if (Array.isArray(op._tempHolds)) {
        for (const { holdId } of op._tempHolds) holdingIds.delete(holdId);
      }
    },
  };

  function getRange() {
    const bEps = sampleEps();
    const lp = S.session && S.session.loop;
    if (lp && lp.on && lp.end > lp.start + bEps) {
      return { start: lp.start, end: lp.end, source: 'loop' };
    }
    const f = S.ui && S.ui.clipId && HX.findClip && HX.findClip(S.ui.clipId);
    if (f && f.clip && f.clip.len > bEps) {
      return { start: f.clip.start, end: f.clip.start + f.clip.len, source: 'clip' };
    }
    return null;
  }

  function requireRange(custom) {
    const bEps = sampleEps();
    const r = custom || getRange();
    if (!r || !(r.end > r.start + bEps)) {
      if (HX.toast) HX.toast('Turn on Loop or select a clip to define a time range');
      return null;
    }
    return r;
  }

  function rippleInsertGap(tracksMap, at, dur) {
    const bEps = sampleEps();
    const next = {};
    for (const id of Object.keys(tracksMap)) {
      const out = [];
      for (const c of tracksMap[id]) {
        const cEnd = c.start + c.len;
        if (cEnd <= at + bEps) {
          out.push(cloneClip(c));
        } else if (c.start >= at - bEps) {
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
    const bEps = sampleEps();
    const dur = end - start;
    const next = {};
    for (const id of Object.keys(tracksMap)) {
      const out = [];
      for (const c of tracksMap[id]) {
        const cEnd = c.start + c.len;
        if (cEnd <= start + bEps) {
          out.push(cloneClip(c));
        } else if (c.start >= end - bEps) {
          out.push(shiftClip(c, -dur, false));
        } else if (c.start >= start - bEps && cEnd <= end + bEps) {
          /* completely inside deleted range: drop */
        } else {
          if (c.start < start - bEps) {
            const left = sliceClip(c, c.start, start, true);
            if (left) out.push(left);
          }
          if (cEnd > end + bEps) {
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
    const bEps = sampleEps();
    const extracted = {};
    for (const id of Object.keys(tracksMap)) {
      const out = [];
      for (const c of tracksMap[id]) {
        const cEnd = c.start + c.len;
        if (cEnd <= start + bEps || c.start >= end - bEps) continue;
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

  function commitTime(label, key, before, nextTracks, plan) {
    const after = {
      tracks: nextTracks,
      lengthBeats: computeMaxEnd(nextTracks, before.lengthBeats),
      clipId: before.clipId,
    };
    return HX.commit(label, [{ trackId: '', param: 'timeTracks', key, before, after, plan }]);
  }

  const T = (HX.timeOps = {
    clipboard: null,
    getRange,
    isHoldingRegion: (id) => holdingIds.has(id),

    insertSilence(customRange) {
      const r = requireRange(customRange);
      if (!r) return false;
      const before = snapshotTracks();
      const dur = r.end - r.start;
      const next = rippleInsertGap(before.tracks, r.start, dur);
      commitTime('Insert silence (' + fmtRange(r) + ')', 'insertSilence', before, next, { kind: 'insert', at: r.start, dur });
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
      commitTime('Duplicate time (' + fmtRange(r) + ')', 'duplicateTime', before, next, { kind: 'duplicate', start: r.start, end: r.end, dur });
      return true;
    },

    deleteTime(customRange) {
      const r = requireRange(customRange);
      if (!r) return false;
      const before = snapshotTracks();
      const next = rippleDeleteRange(before.tracks, r.start, r.end);
      commitTime('Delete time (' + fmtRange(r) + ')', 'deleteTime', before, next, { kind: 'delete', start: r.start, end: r.end, dur: r.end - r.start });
      return true;
    },

    cutTime(customRange) {
      const bEps = sampleEps();
      const minLen = Math.max(bEps, MIN_CLIP_BEATS);
      const r = requireRange(customRange);
      if (!r) return false;
      const before = snapshotTracks();
      const dur = r.end - r.start;
      const clipSources = {};
      for (const id of Object.keys(before.tracks)) {
        const list = [];
        for (const c of before.tracks[id]) {
          const cEnd = c.start + c.len;
          const s = Math.max(c.start, r.start), e = Math.min(cEnd, r.end);
          if (e - s <= minLen) continue;
          const trimLeft = s - c.start;
          const isSlice = trimLeft > bEps || e < cEnd - bEps;
          list.push({
            srcId: c.id,
            real: !!c.real,
            offset: s - r.start,
            trimLeft,
            len: e - s,
            srcLen: c.len,
            origMuted: !!c.muted,
            isSlice,
          });
        }
        clipSources[id] = list;
      }
      T.clipboard = { dur, tracks: extractRange(before.tracks, r.start, r.end), clipSources };
      const next = rippleDeleteRange(before.tracks, r.start, r.end);
      commitTime('Cut time (' + fmtRange(r) + ')', 'cutTime', before, next, { kind: 'cut', start: r.start, end: r.end, dur, clipSources });
      return true;
    },

    pasteTime(atBeat) {
      const bEps = sampleEps();
      if (!T.clipboard || !(T.clipboard.dur > bEps)) {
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
      commitTime(label, 'pasteTime', before, next, { kind: 'paste', at, dur, clipSources: T.clipboard.clipSources || null });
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
