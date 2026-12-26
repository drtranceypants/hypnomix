/* Hypnomix · Arrangement Time Editing (Live 12):
   ⌘I Insert Silence · ⇧⌘D Duplicate Time · ⇧⌘⌫/Delete Delete Time · ⇧⌘X Cut Time · ⇧⌘V Paste Time.
   Operates on the active loop range (or selected clip's span) and ripple-edits all non-master tracks
   as a single reversible undo step via HX.commit. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;
  const MIN_CLIP_BEATS = 1 / 128;
  const HOLD_PREFIX = '\u29d7hx-hold:';
  let seq = 0;
  const holdingIds = new Set();
  let clipboardVal = null;
  let cleanupChain = Promise.resolve();
  let rippleModeVal = false;
  let rippleGuard = false;

  function ensureSessionHoldMap() {
    if (!S.session) return {};
    if (!S.session.holdingRegions || typeof S.session.holdingRegions !== 'object') {
      S.session.holdingRegions = {};
    }
    return S.session.holdingRegions;
  }

  function registerHolding(meta) {
    const id = typeof meta === 'string' ? meta : (meta && meta.id);
    if (!id) return;
    holdingIds.add(id);
    if (!S.session) return;
    const rec = ensureSessionHoldMap();
    const base = typeof meta === 'object' ? Object.assign({}, meta) : { id };
    rec[id] = Object.assign({ id, name: HOLD_PREFIX + (base.srcId || id), muted: true }, rec[id] || {}, base);
  }

  function unregisterHolding(id) {
    if (!id) return;
    holdingIds.delete(id);
    if (S.session && S.session.holdingRegions) delete S.session.holdingRegions[id];
  }

  function isHoldingRegion(item) {
    if (!item) return false;
    if (typeof item === 'string') {
      return item.startsWith(HOLD_PREFIX) || holdingIds.has(item) || !!(S.session && S.session.holdingRegions && S.session.holdingRegions[item]);
    }
    if (typeof item === 'object') {
      const nm = typeof item.name === 'string' ? item.name : '';
      if (nm.startsWith(HOLD_PREFIX)) return true;
      const id = item.regionId || item.region_id || item.id;
      return !!(id && (holdingIds.has(id) || (S.session && S.session.holdingRegions && S.session.holdingRegions[id])));
    }
    return false;
  }

  function hasActiveHoldings() {
    if (holdingIds.size > 0) return true;
    const rec = S.session && S.session.holdingRegions;
    return !!(rec && typeof rec === 'object' && Object.keys(rec).length > 0);
  }

  const nonMasterTracks = () => (S.session && S.session.tracks ? S.session.tracks : [])
    .filter((t) => t && !t.isMaster && !t.isReturn);

  function spb() {
    /* a tempo or sample rate that is zero, negative or not a number would send every region to sample 0 (or make
       every length "too short to keep"): the session's usual values stand in */
    const ok = (v) => typeof v === 'number' && v > 0 && Number.isFinite(v);
    const rawSr = S.session && (S.session.sampleRate || S.session.sr);
    const rawBpm = S.session && (S.session.tempo || S.session.bpm);
    const sr = ok(rawSr) ? rawSr : 48000;
    const bpm = ok(rawBpm) ? rawBpm : 120;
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

  function cloneMarker(m) {
    return Object.assign({}, m);
  }

  function snapshotTracks() {
    const tracks = {};
    let maxEnd = (S.session && S.session.lengthBeats) || 64;
    for (const t of nonMasterTracks()) {
      const visible = (t.clips || []).filter((c) => c && !isHoldingRegion(c));
      tracks[t.id] = visible.map(cloneClip);
      for (const c of visible) {
        if (c.start + c.len > maxEnd) maxEnd = c.start + c.len;
      }
    }
    return {
      tracks,
      locators: (S.session && Array.isArray(S.session.locators)) ? S.session.locators.map(cloneMarker) : null,
      sections: (S.session && Array.isArray(S.session.sections)) ? S.session.sections.map(cloneMarker) : null,
      lengthBeats: (S.session && S.session.lengthBeats) || maxEnd,
      clipId: S.ui ? S.ui.clipId : null,
    };
  }

  function songEndBeats(tracksMap) {
    let maxEnd = 0;
    if (tracksMap) {
      for (const id of Object.keys(tracksMap)) {
        for (const c of (tracksMap[id] || [])) {
          if (!c || isHoldingRegion(c)) continue;
          const end = (c.start || 0) + (c.len || 0);
          if (end > maxEnd) maxEnd = end;
        }
      }
      return maxEnd;
    }
    for (const t of nonMasterTracks()) {
      for (const c of (t.clips || [])) {
        if (!c || isHoldingRegion(c)) continue;
        const end = (c.start || 0) + (c.len || 0);
        if (end > maxEnd) maxEnd = end;
      }
    }
    return maxEnd;
  }

  function sessionLengthBeats() {
    if (!S.session) return 64;
    let hasHoldClip = false;
    for (const t of nonMasterTracks()) {
      for (const c of (t.clips || [])) {
        if (isHoldingRegion(c)) { hasHoldClip = true; break; }
      }
      if (hasHoldClip) break;
    }
    const raw = S.session.lengthBeats;
    if (hasHoldClip || !(Number.isFinite(raw) && raw > 0)) {
      return Math.ceil(Math.max(64, songEndBeats()) / 4) * 4 + 16;
    }
    return raw;
  }

  function exportEndSamples() {
    const endB = songEndBeats();
    return b2s(endB > 0 ? endB : sessionLengthBeats());
  }

  function computeMaxEnd(tracksMap, fallback) {
    return Math.max(fallback || 64, songEndBeats(tracksMap));
  }

  function computeHoldBaseBeat(tracksMap) {
    let maxEnd = Math.max(sessionLengthBeats(), songEndBeats(tracksMap));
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
    if (S.session) {
      if (Array.isArray(snap.locators)) S.session.locators = snap.locators.map(cloneMarker);
      if (Array.isArray(snap.sections)) S.session.sections = snap.sections.map(cloneMarker);
      if (snap.lengthBeats != null) S.session.lengthBeats = snap.lengthBeats;
    }
    if (S.ui && snap.clipId !== undefined) S.ui.clipId = snap.clipId;
    if (HX.arrange) HX.arrange.dirty = true;
    HX.emit('clips');
    if (Array.isArray(snap.locators) || Array.isArray(snap.sections)) HX.emit('locators');
  }

  const STEP_NAMES = {
    session_insert_time: 'insert time',
    'session/insert_time': 'insert time',
    session_delete_time: 'delete time',
    'session/delete_time': 'delete time',
    region_split: 'split region',
    region_move_to_sample: 'move region',
    region_copy_to_sample: 'copy region',
    region_resize_samples: 'resize region',
    region_remove: 'remove region',
    'region/rename': 'rename region',
    region_rename: 'rename region',
    region_set_fades: 'set region fades',
    automation_write: 'write automation',
    tempo_set_points: 'set tempo map',
  };
  function hasTool(name) {
    if (!HX.mcp) return false;
    if (typeof HX.mcp.has === 'function') return !!HX.mcp.has(name);
    return Array.isArray(HX.mcp.tools) && HX.mcp.tools.includes(name);
  }
  function renameTool() {
    if (hasTool('region/rename')) return 'region/rename';
    if (hasTool('region_rename')) return 'region_rename';
    return null;
  }

  function referencedHoldingIds(opts) {
    const o = opts || {};
    const keep = new Set();
    const collectSources = (cbMap) => {
      if (!cbMap || typeof cbMap !== 'object') return;
      for (const tid of Object.keys(cbMap)) {
        for (const p of (cbMap[tid] || [])) {
          if (p && p.holdId && !p.holdConsumed) keep.add(p.holdId);
        }
      }
    };
    if (!o.excludeClipboard && clipboardVal && clipboardVal.clipSources) {
      collectSources(clipboardVal.clipSources);
    }
    const scanEntries = (list) => {
      for (const entry of (list || [])) {
        if (!entry || !Array.isArray(entry.ops)) continue;
        for (const op of entry.ops) {
          if (!op || op === o.excludeOp || op.param !== 'timeTracks') continue;
          if (Array.isArray(op._heldEntries)) {
            for (const he of op._heldEntries) {
              const hid = he && (he.holdId || (he.p && he.p.holdId));
              if (hid && !(he.p && he.p.holdConsumed)) keep.add(hid);
            }
          }
          if (Array.isArray(op._movedHolds)) {
            for (const mh of op._movedHolds) {
              const hid = mh && (mh.holdId || (mh.p && mh.p.holdId));
              if (hid && !(mh.p && mh.p.holdConsumed)) keep.add(hid);
            }
          }
          if (Array.isArray(op._clearedHolds)) {
            for (const ch of op._clearedHolds) {
              const hid = typeof ch === 'string' ? ch : (ch && ch.id);
              if (hid) keep.add(hid);
            }
          }
          if (op.plan && op.plan.clipSources) collectSources(op.plan.clipSources);
        }
      }
    };
    scanEntries(S.history);
    scanEntries(S.future);
    return keep;
  }

  async function cleanupUnreferencedHoldsOnce(opts) {
    const o = opts || {};
    const keep = referencedHoldingIds();
    const candidates = new Map();
    const noteCand = (id, meta) => {
      if (!id || keep.has(id)) return;
      if (!candidates.has(id)) candidates.set(id, meta || { id });
    };
    for (const hid of holdingIds) noteCand(hid);
    const sessRec = (S.session && S.session.holdingRegions) || {};
    for (const hid of Object.keys(sessRec)) noteCand(hid, sessRec[hid]);
    if (Array.isArray(o.extraIds)) {
      for (const x of o.extraIds) noteCand(x);
    }
    const onEngine = new Set();
    let scannedTracks = false;
    if (o.scanTracks && HX.mcp && HX.mcp.connected) {
      scannedTracks = true;
      for (const t of nonMasterTracks()) {
        if (!t.real) continue;
        try {
          const rg = (typeof HX.mcp.trackRegions === 'function')
            ? await HX.mcp.trackRegions(t.id)
            : await HX.mcp.call('track_get_regions', { id: t.id }, { quiet: true });
          for (const g of ((rg && (rg.regions || rg)) || [])) {
            const gid = g && (g.regionId || g.region_id || g.id);
            if (!gid) continue;
            onEngine.add(gid);
            if (typeof g.name === 'string' && g.name.startsWith(HOLD_PREFIX)) {
              noteCand(gid, { id: gid, trackId: t.id, name: g.name });
            }
          }
        } catch (_) {}
      }
    }
    const removed = [];
    for (const hid of candidates.keys()) {
      if (keep.has(hid)) continue;
      if (HX.mcp && HX.mcp.connected && hasTool('region_remove') && (!scannedTracks || onEngine.has(hid))) {
        try {
          await HX.mcp.call('region_remove', { region_id: hid }, { quiet: true });
        } catch (_) {}
      }
      unregisterHolding(hid);
      removed.push(hid);
    }
    if (removed.length && typeof HX.refreshRegions === 'function' && HX.mcp && HX.mcp.connected) {
      for (const t of nonMasterTracks()) {
        if (t && Array.isArray(t.clips)) {
          t.clips = t.clips.filter((c) => c && !removed.includes(c.id));
        }
      }
    }
    return { removed, kept: Array.from(keep) };
  }

  function cleanupUnreferencedHolds(opts) {
    const run = cleanupChain.then(
      () => cleanupUnreferencedHoldsOnce(opts),
      () => cleanupUnreferencedHoldsOnce(opts)
    );
    cleanupChain = run.catch(() => ({ removed: [], kept: [] }));
    return run;
  }
  async function trackRegionIds(trackId) {
    const out = new Set();
    try {
      const rg = (HX.mcp && typeof HX.mcp.trackRegions === 'function')
        ? await HX.mcp.trackRegions(trackId)
        : await HX.mcp.call('track_get_regions', { id: trackId }, { quiet: true });
      for (const g of ((rg && (rg.regions || rg)) || [])) {
        const id = g && (g.regionId || g.region_id || g.id);
        if (id) out.add(id);
      }
    } catch (_) {}
    return out;
  }
  /* the clips of a track as the engine has them now, in samples */
  async function trackRegionList(trackId) {
    const rg = (HX.mcp && typeof HX.mcp.trackRegions === 'function')
      ? await HX.mcp.trackRegions(trackId)
      : await HX.mcp.call('track_get_regions', { id: trackId }, { quiet: true });
    return regionRows(rg);
  }
  function regionRows(rg) {
    return ((rg && (rg.regions || rg)) || []).map((g) => {
      const from = Number(g.startSample != null ? g.startSample : (g.positionSamples != null ? g.positionSamples : g.position || 0));
      return { id: g.regionId || g.region_id || g.id, from, to: from + Number(g.lengthSamples || 0), locked: !!(g.locked || g.positionLocked) };
    }).filter((g) => g.id && g.to > g.from);
  }
  async function findNewRegionId(trackId, excludeIds, targetSample, fallbackStartIds) {
    try {
      const rg = (HX.mcp && typeof HX.mcp.trackRegions === 'function')
        ? await HX.mcp.trackRegions(trackId)
        : await HX.mcp.call('track_get_regions', { id: trackId }, { quiet: true });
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
  /* ---- the automation of copied bars ----
     The engine moves the lines when bars go in or out, but a copy of bars has none: the lines of the bars are read
     before, and written into the place of the copy. */
  const quiet = { quiet: true };
  const isLevelLine = (c) => c === 'gain' || c === 'trim' || /^send:/.test(c);
  const lineAt = (pts, t) => {
    const i = pts.findIndex((p) => p.time >= t);
    if (i < 0) return pts[pts.length - 1].value;
    if (!i) return pts[0].value;
    const a = pts[i - 1], b = pts[i];
    return a.value + (b.value - a.value) * (t - a.time) / Math.max(1e-9, b.time - a.time);
  };
  const sessionRate = () => Number(S.session && (S.session.sampleRate || S.session.sr)) || 48000;
  async function readLines(startBeat, durBeats) {
    const out = [];
    if (!hasTool('automation_list') || !hasTool('automation_get') || !hasTool('automation_write')) return out;
    const from = b2s(startBeat) / sessionRate(), dur = b2s(durBeats) / sessionRate();
    for (const t of HX.allTracks().filter((x) => x.real && !x.isMaster)) {
      const r = await HX.mcp.call('automation_list', { track_id: String(t.id), only_automated: true }, quiet).catch(() => null);
      for (const c of (r && r.controls) || []) {
        if (!c || !/^(play|touch|latch)$/.test(String(c.state))) continue;
        const g = await HX.mcp.call('automation_get', { track_id: String(t.id), control: c.control }, quiet).catch(() => null);
        const pts = ((g && g.pointList) || []).filter((p) => p && Number.isFinite(p.time));
        if (!pts.length) continue;
        out.push({
          trackId: String(t.id), track: t.name, control: c.control, name: c.name || c.control, dur,
          silent: pts.some((p) => p.value == null),
          points: [{ time: 0, value: lineAt(pts, from) }]
            .concat(pts.filter((p) => p.time > from + 1e-4 && p.time < from + dur - 1e-4).map((p) => ({ time: p.time - from, value: p.value })))
            .concat([{ time: dur, value: lineAt(pts, from + dur) }]),
        });
      }
    }
    return out;
  }
  /* A level line as the rules for smooth automation want it. eased(): copied bars leave and meet the line around them
     (rest, a time -> its value) in an S-curve. knots(): a line is written by the points it turns at; where it is no whole
     S-curve, by a point every tenth of a second. */
  const s01 = (x) => 0.5 - 0.5 * Math.cos(Math.PI * Math.max(0, Math.min(1, x)));
  function eased(line, rest) {
    const dur = line.dur, d0 = rest(0) - line.points[0].value, d1 = rest(dur) - line.points[line.points.length - 1].value;
    const over = (d) => Math.min(dur / 2, Math.max(1.2, Math.abs(d) * Math.PI / 2 / 3));
    const near = (d) => Math.abs(d) < 0.02;
    return (t) => rest(t) + (lineAt(line.points, t) - rest(t)) * (near(d0) ? 1 : s01(t / over(d0))) * (near(d1) ? 1 : s01((dur - t) / over(d1)));
  }
  function knots(at, dur) {
    const n = Math.max(2, Math.round(dur / 0.05)), all = [];
    for (let i = 0; i <= n; i++) all.push({ time: dur * i / n, value: at(dur * i / n) });
    const way = (i) => Math.sign(Math.round((all[i + 1].value - all[i].value) * 500));
    const turn = all.map((p, i) => i).filter((i) => i === 0 || i === n || way(i - 1) !== way(i));
    const out = [all[0]];
    for (let k = 1; k < turn.length; k++) {
      const i0 = turn[k - 1], i1 = turn[k], a = all[i0], b = all[i1];
      const whole = all.slice(i0, i1 + 1).every((p) => Math.abs(a.value + (b.value - a.value) * s01((p.time - a.time) / (b.time - a.time)) - p.value) < 0.06);
      if (!whole) for (let i = i0 + 2; i < i1 - 1; i += 2) out.push(all[i]);
      out.push(b);
    }
    return out;
  }
  async function writeLines(lines, atBeat, step) {
    const at = b2s(atBeat) / sessionRate(), left = [];
    for (const l of lines || []) {
      try {
        const g = await HX.mcp.call('automation_get', { track_id: l.trackId, control: l.control }, quiet);
        const now = ((g && g.pointList) || []).filter((p) => p && Number.isFinite(p.time));
        const rest = now.length ? lineAt(now, at + l.dur / 2) : null;
        if (rest != null && l.points.every((p) => p.value != null && Math.abs(p.value - rest) < 1e-4)) continue;   // the line is the same there
        const level = isLevelLine(l.control);
        if (level && (l.silent || rest == null)) throw new Error('the line goes to silence');
        const pts = level ? knots(eased(l, () => rest), l.dur) : l.points;
        await step('automation_write', {
          track_id: l.trackId, control: l.control, mode: 'replace-range', curve: level ? 's_curve' : 'linear', state: 'play',
          points: pts.map((p) => ({ time: at + p.time, value: p.value })),
        });
      } catch (e) {
        left.push(l.name + ' on ' + l.track);
        if (HX.log) HX.log('warn', 'automation of copied bars · ' + l.track + ' · ' + l.name + ' · ' + ((e && e.message) || e));
      }
    }
    return left;
  }
  /* ---- the automation under clips that move or are copied (Lock Envelopes off) ----
     moves: [{ from, to (track ids), old, now, len (beats), copy }], all of one edit together: the lines are read before
     the clips go, and written once after, one step for each line. */
  async function readClipLines(moves) {
    const out = [], secs = (b) => b2s(b) / sessionRate();
    if (!hasTool('automation_list') || !hasTool('automation_get') || !hasTool('automation_write')) return out;
    const list = async (id) => (await HX.mcp.call('automation_list', { track_id: id }, quiet).catch(() => null) || {}).controls || [];
    const points = async (id, control) => (((await HX.mcp.call('automation_get', { track_id: id, control }, quiet)) || {}).pointList || []).filter((p) => p && Number.isFinite(p.time));
    const m = moves.map((x) => ({ id: x, from: String(x.from), to: String(x.to), old: secs(x.old), now: secs(x.now), dur: secs(x.len), copy: !!x.copy }));
    const ids = Array.from(new Set(m.map((x) => x.from))), here = {};
    for (const id of ids) {
      for (const c of await list(id)) {
        if (!/^(play|touch|latch)$/.test(String(c.state)) || !c.points) continue;
        const pts = await points(id, c.control);
        if (!pts.length) continue;
        here[id + ' ' + c.control] = pts;
        const over = m.filter((x) => x.from === id);
        const dest = Array.from(new Set(over.map((x) => x.to))).filter((t) => t !== id);
        for (const track of [id].concat(/^(send|plugin):/.test(c.control) ? [] : dest)) {
          if (out.some((l) => l.track === track && l.control === c.control)) continue;
          const own = track === id ? c : (await list(track)).find((x) => x.control === c.control);
          if (own) out.push({ track, control: c.control, name: c.name || c.control, was: track === id ? pts : await points(track, c.control), current: own.current });
        }
      }
    }
    return { lines: out, moves: m, here };
  }
  async function writeClipLines(read, failed, step) {
    const left = [];
    for (const l of (read && read.lines) || []) {
      const level = isLevelLine(l.control), moves = read.moves.filter((x) => !failed.has(x.id));
      const gone = moves.filter((x) => x.from === l.track && !x.copy), come = moves.filter((x) => x.to === l.track && read.here[x.from + ' ' + l.control]);
      if (!gone.length && !come.length) continue;
      try {
        const was = l.was.length ? l.was : [{ time: 0, value: l.current }];
        if (level && (was.some((p) => p.value == null) || come.some((x) => read.here[x.from + ' ' + l.control].some((p) => p.value == null)))) throw new Error('the line goes to silence');
        const part = (pts, a, b) => pts.filter((p) => p.time > a + 1e-4 && p.time < b - 1e-4);
        /* what stays when the clips are gone: the line goes straight from the one edge to the other */
        let base = was.slice();
        for (const g of gone) {
          const a = { time: g.old, value: lineAt(was, g.old) }, b = { time: g.old + g.dur, value: lineAt(was, g.old + g.dur) };
          base = base.filter((p) => p.time < a.time - 1e-4 || p.time > b.time + 1e-4).concat([a, b]).sort((x, y) => x.time - y.time);
        }
        const bits = come.map((x) => {
          const src = read.here[x.from + ' ' + l.control];
          return { at: x.now, dur: x.dur, points: [{ time: 0, value: lineAt(src, x.old) }]
            .concat(part(src, x.old, x.old + x.dur).map((p) => ({ time: p.time - x.old, value: p.value })), [{ time: x.dur, value: lineAt(src, x.old + x.dur) }]) };
        });
        const edges = gone.map((x) => x.old).concat(gone.map((x) => x.old + x.dur), bits.map((x) => x.at), bits.map((x) => x.at + x.dur));
        const lo = Math.min(...edges), hi = Math.max(...edges);
        let pts;
        if (level) {
          const rest = (t) => {
            const g = gone.find((x) => t > x.old && t < x.old + x.dur);
            return g ? lineAt(was, g.old) + (lineAt(was, g.old + g.dur) - lineAt(was, g.old)) * s01((t - g.old) / g.dur) : lineAt(base, t);
          };
          const ease = bits.map((x) => ({ a: x.at, b: x.at + x.dur, f: eased(x, (t) => rest(x.at + t)) }));
          const now = (t) => { const e = ease.filter((x) => t >= x.a && t <= x.b).pop(); return e ? e.f(t - e.a) : rest(t); };
          if (part(was, lo, hi).concat([{ time: lo }, { time: hi }]).every((p) => Math.abs(now(p.time) - lineAt(was, p.time)) < 1e-4)
            && ease.every((e) => [0.25, 0.5, 0.75].every((k) => { const t = e.a + (e.b - e.a) * k; return Math.abs(now(t) - lineAt(was, t)) < 1e-4; }))) continue;
          pts = knots((t) => now(lo + t), hi - lo).map((p) => ({ time: lo + p.time, value: p.value }));
        } else {
          pts = base.slice();
          for (const x of bits) {
            const a = x.at, b = x.at + x.dur, v0 = lineAt(pts, a - 1e-3), v1 = lineAt(pts, b + 1e-3);
            const edge = (t, v, w) => (t < 0 || Math.abs(v - w) < 1e-6 ? [] : [{ time: t, value: v }]);
            pts = pts.filter((p) => p.time < a - 1e-4 || p.time > b + 1e-4)
              .concat(edge(a - 1e-3, v0, x.points[0].value), x.points.map((p) => ({ time: a + p.time, value: p.value })), edge(b + 1e-3, v1, x.points[x.points.length - 1].value))
              .sort((p, q) => p.time - q.time);
          }
          /* a point added on a straight line says nothing */
          const old = new Set(was.map((p) => p.time.toFixed(4)));
          pts = pts.filter((p, i) => i === 0 || i === pts.length - 1 || old.has(p.time.toFixed(4)) || Math.abs(lineAt([pts[i - 1], pts[i + 1]], p.time) - p.value) > 1e-6);
          if (pts.length === was.length && pts.every((p, i) => Math.abs(p.time - was[i].time) < 1e-6 && p.value === was[i].value)) continue;
        }
        await step('automation_write', {
          track_id: l.track, control: l.control, mode: level ? 'replace-range' : 'replace-all', curve: level ? 's_curve' : 'linear', state: 'play', points: pts,
        });
      } catch (e) {
        const t = HX.track(l.track);
        left.push(l.name + (t ? ' on ' + t.name : ''));
        if (HX.log) HX.log('warn', 'automation of moved clips · ' + l.name + ' · ' + ((e && e.message) || e));
      }
    }
    return left;
  }
  /* ---- the tempo map when bars go in or out ----
     The engine's own "move the tempo" puts tempo changes on the wrong bar, forgets the tempo a deleted bar began, and its
     Undo leaves MIDI clips in the wrong place (measured). So in a song with tempo or time signature changes the engine
     moves only the clips, lines and markers, and the page writes the map that belongs to the new order of the bars. */
  const EPS_T = 1e-5;
  function tempoMap(m) {
    const T = ((m && m.tempos) || []).map((p) => ({
      t: p.sample != null ? p.sample / sessionRate() : p.time, q: p.quarters, bpm: p.bpm, end: p.ramped && p.bpmEnd ? p.bpmEnd : p.bpm, note: p.noteType || 4,
      bar: p.bbt && p.bbt.bar, beat: p.bbt && p.bbt.beat,
    })).sort((a, b) => a.t - b.t);
    const M = ((m && m.meters) || []).map((k) => ({ t: k.time, bar: k.bbt && k.bbt.bar, num: k.divisionsPerBar, den: k.noteValue })).sort((a, b) => a.t - b.t);
    if (!T.length || !M.length || !T.every((p) => Number.isFinite(p.t) && Number.isFinite(p.q) && p.bpm > 0) || !M.every((k) => Number.isFinite(k.t) && k.num > 0 && k.den > 0)) return null;
    const last = (list, t) => { let i = 0; while (i + 1 < list.length && list[i + 1].t <= t + EPS_T) i++; return i; };
    const bpmIn = (i, t) => { const p = T[i], n = T[i + 1]; return !n || p.end === p.bpm ? p.bpm : p.bpm + (p.end - p.bpm) * Math.max(0, Math.min(1, (t - p.t) / (n.t - p.t))); };
    const q = (t) => {
      const i = last(T, t), p = T[i], n = T[i + 1], b = bpmIn(i, t);
      if (!n || p.end === p.bpm) return p.q + (t - p.t) * p.bpm * 4 / p.note / 60;
      return p.q + (n.q - p.q) * (p.bpm + b) * (t - p.t) / ((p.bpm + p.end) * (n.t - p.t));
    };
    const time = (x) => {
      let i = 0; while (i + 1 < T.length && T[i + 1].q <= x + 1e-9) i++;
      if (!T[i + 1] || T[i].end === T[i].bpm) return T[i].t + (x - T[i].q) * 60 / (T[i].bpm * 4 / T[i].note);
      let a = T[i].t, b = T[i + 1].t;
      for (let k = 0; k < 40; k++) { const c = (a + b) / 2; if (q(c) < x) a = c; else b = c; }
      return (a + b) / 2;
    };
    const piece = (from, to) => {
      const i = last(T, from), end = (k) => (T[k + 1] && T[k + 1].t > to ? bpmIn(k, to) : T[k].end);
      return {
        dq: to === Infinity ? 0 : q(to) - q(from),
        tempos: [{ q: 0, bpm: bpmIn(i, from), end: end(i), note: T[i].note }]
          .concat(T.map((p, k) => ({ q: p.q - q(from), bpm: p.bpm, end: end(k), note: p.note, t: p.t })).filter((p) => p.t > from + EPS_T && p.t < to - EPS_T)),
        meters: [Object.assign({ q: 0 }, { num: M[last(M, from)].num, den: M[last(M, from)].den })]
          .concat(M.filter((k) => k.t > from + EPS_T && k.t < to - EPS_T).map((k) => ({ q: q(k.t) - q(from), num: k.num, den: k.den }))),
      };
    };
    /* the bars put in are in the tempo and time signature just before them */
    const gap = (at, dur) => {
      const i = last(T, Math.max(0, at - 3 * EPS_T)), k = M[last(M, Math.max(0, at - 3 * EPS_T))], bpm = bpmIn(i, at);
      return { dq: dur * bpm * 4 / T[i].note / 60, tempos: [{ q: 0, bpm, end: bpm, note: T[i].note }], meters: [{ q: 0, num: k.num, den: k.den }] };
    };
    /* The engine keeps MIDI clips and markers by their beat. While time goes in or out the song has one steady tempo from
       there on, in which that time holds as many beats as the bars that come or go: so all of them move by those beats. */
    const steady = (at, dur, beats) => {
      const bpm = beats * 60 / dur;
      return joinTempo([at > EPS_T ? piece(0, at) : null, Object.assign(gap(at, dur), { tempos: [{ q: 0, bpm, end: bpm, note: 4 }] })]).points;
    };
    const like = (p) => p.tempos.length < 2 && p.meters.length < 2 && Math.abs(p.tempos[0].bpm - T[0].bpm) < 1e-6 && p.tempos[0].note === T[0].note && p.meters[0].num === M[0].num && p.meters[0].den === M[0].den;
    return { T, M, q, time, piece, gap, steady, like, plain: T.length < 2 && M.length < 2 };
  }
  /* pieces one after another -> { points, meters } as tempo_set_points and tempo_set_meter take them */
  function joinTempo(pieces) {
    const tempos = [], meters = [];
    let q0 = 0;
    for (const p of pieces.filter(Boolean)) {
      p.tempos.forEach((x, i) => {
        const l = tempos[tempos.length - 1];
        if (l && i === 0 && l.end === l.bpm && x.end === x.bpm && Math.abs(l.bpm - x.bpm) < 1e-6 && l.note === x.note) return;
        tempos.push(Object.assign({}, x, { q: q0 + x.q }));
      });
      for (const x of p.meters) meters.push({ q: q0 + x.q, num: x.num, den: x.den });
      q0 += p.dq;
    }
    const bars = [];
    for (const m of meters) {
      const l = bars[bars.length - 1];
      if (!l) { bars.push({ q: 0, bar: 1, num: m.num, den: m.den }); continue; }
      if (l.num === m.num && l.den === m.den) continue;
      const len = l.num * 4 / l.den, n = Math.round((m.q - l.q) / len);
      if (n <= 0) { l.num = m.num; l.den = m.den; } else bars.push({ q: l.q + n * len, bar: l.bar + n, num: m.num, den: m.den });
    }
    const at = new Map();
    for (const x of tempos) {
      let i = 0; while (i + 1 < bars.length && bars[i + 1].q <= x.q + 0.01) i++;
      const m = bars[i], n = Math.max(0, Math.round((x.q - m.q) * m.den / 4)), p = { bar: m.bar + Math.floor(n / m.num), beat: n % m.num + 1, bpm: x.bpm };
      if (x.end !== x.bpm) p.bpm_end = x.end;
      if (x.note !== 4) p.note_type = x.note;
      at.set(p.bar + '|' + p.beat, p);
    }
    const points = [...at.values()];
    if (points.length) delete points[points.length - 1].bpm_end;
    return { points, meters: bars.map((m) => ({ bar: m.bar, num: m.num, den: m.den })) };
  }
  async function readTempoMap() {
    if (!hasTool('tempo_get_map') || !hasTool('tempo_set_points') || !hasTool('tempo_set_meter')) return null;
    const m = await HX.mcp.call('tempo_get_map', {}, quiet).catch(() => null);
    return !m || (m.bbtMarkers && m.bbtMarkers.length) ? null : tempoMap(m);
  }
  async function writeTempoMap(want, step) {
    const now = await readTempoMap();
    if (!now) return;
    const is = (m) => want.meters.some((w) => w.bar === m.bar);
    let moved = false;
    for (const m of now.M.slice(1).reverse()) if (!is(m)) { await step('tempo_set_meter', { bar: m.bar, remove: true }); moved = true; }
    for (const w of want.meters) {
      if (now.M.some((m) => m.bar === w.bar && m.num === w.num && m.den === w.den)) continue;
      await step('tempo_set_meter', { bar: w.bar, divisions_per_bar: w.num, note_value: w.den }); moved = true;
    }
    const same = !moved && now.T.length === want.points.length && now.T.every((p, i) => {
      const w = want.points[i];
      return p.bar === w.bar && p.beat === w.beat && Math.abs(p.bpm - w.bpm) < 1e-6 && Math.abs(p.end - (w.bpm_end || w.bpm)) < 1e-6 && p.note === (w.note_type || 4);
    });
    if (!same) await step('tempo_set_points', { mode: 'replace-all', points: want.points });
  }

  /* the lines and the tempo the page shows are the engine's again after bars went in or out */
  async function rereadLines() {
    const A = HX.auto;
    if (!A || !HX.mcp || !HX.mcp.connected) return;
    if (hasTool('tempo_get_map') && A.loadTempo) await A.loadTempo().catch(() => {});
    if (A.reloadShown) await A.reloadShown().catch(() => {});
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
        : tool === 'tempo_set_meter' ? (args.remove ? 'remove meter' : 'set meter') : (STEP_NAMES[tool] || null);
      const uName = (r && typeof r.undoStep === 'string' && r.undoStep.toLowerCase()) || defaultName;
      op.engineSteps.push(uName);
      return r;
    };
    const isRealTrack = (tid) => {
      const t = HX.track && HX.track(tid);
      return !!(t && t.real);
    };
    const map = hasTool('tempo_get_map') ? await readTempoMap() : null, secs = (beat) => b2s(beat) / sessionRate();
    /* among tempo changes (see tempoMap); fill: the tempo of the bars that come into the gap (copied or pasted ones bring their own) */
    const insertAmongTempos = async (at, dur, fill) => {
      const t = secs(at), gap = map.gap(t, secs(dur)), want = joinTempo([map.piece(0, t), fill || gap, map.piece(t, Infinity)]);
      await step('tempo_set_points', { mode: 'replace-all', points: map.steady(t, secs(dur), (fill || gap).dq) });
      await step('session_insert_time', { at_sample: b2s(at), length_samples: b2s(dur), move_tempo: false });
      await writeTempoMap(want, step);
    };
    const deleteAmongTempos = async (start, end) => {
      const from = secs(start), to = secs(end);
      await emptyRangeLive(b2s(start), b2s(end));
      await step('tempo_set_points', { mode: 'replace-all', points: map.steady(from, to - from, map.q(to) - map.q(from)) });
      await step('session_delete_time', { start_sample: b2s(start), end_sample: b2s(end), move_tempo: false });
      await writeTempoMap(joinTempo([from > EPS_T ? map.piece(0, from) : null, map.piece(to, Infinity)]), step);
    };
    const runInsertLive = async (at, dur, fill) => {
      if (map && hasTool('session_insert_time') && (!map.plain || (fill && !map.like(fill)))) { await insertAmongTempos(at, dur, fill); return; }
      if (hasTool('session_insert_time') || hasTool('session/insert_time')) {
        const toolName = hasTool('session_insert_time') ? 'session_insert_time' : 'session/insert_time';
        await step(toolName, { at_sample: b2s(at), length_samples: b2s(dur) });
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
    /* The engine's delete-time takes out and cuts clips in a way that the Undo and Redo of any other edit of the same
       clip no longer reaches (measured: a clip came back twice). So the range is cut free and emptied by the ordinary
       clip edits first; delete-time then only closes the gap, and moves the automation, markers and tempo. */
    const emptyRangeLive = async (from, to) => {
      if (!hasTool('region_split') || !hasTool('region_remove')) return;
      for (const t of nonMasterTracks().filter((x) => x.real && !x.isReturn)) {
        const crosses = async (at) => (await trackRegionList(t.id)).filter((g) => g.from < at && g.to > at);
        for (const at of [from, to]) {
          for (const g of await crosses(at)) {
            if (!g.locked && g.to > from && g.from < to) await step('region_split', { regionId: g.id, sample: at });
          }
        }
        for (const g of await trackRegionList(t.id)) {
          if (!g.locked && g.from >= from && g.to <= to) await step('region_remove', { region_id: g.id });
        }
      }
    };
    const runDeleteLive = async (start, end) => {
      if (map && !map.plain && hasTool('session_delete_time')) { await deleteAmongTempos(start, end); return; }
      if (hasTool('session_delete_time') || hasTool('session/delete_time')) {
        const toolName = hasTool('session_delete_time') ? 'session_delete_time' : 'session/delete_time';
        await emptyRangeLive(b2s(start), b2s(end));
        await step(toolName, { start_sample: b2s(start), end_sample: b2s(end) });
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
    /* a piece from the middle of a clip begins and ends where it was cut, not with the fades of the whole clip */
    const plainEdges = async (id, begin, end) => {
      if ((!begin && !end) || !hasTool('region_set_fades') || !hasTool('region_get_info')) return;
      const a = await HX.mcp.call('region_get_info', { regionId: id }, quiet).catch(() => null);
      const args = { region_id: id };
      if (a && begin && a.fadeInSamples > 64) args.fade_in_samples = 64;
      if (a && end && a.fadeOutSamples > 64) args.fade_out_samples = 64;
      if (Object.keys(args).length > 1) await step('region_set_fades', args);
    };
    /* where a piece begins and ends in a copy that starts at atBeat: notes are counted in beats, and another tempo at the
       copy makes them longer or shorter; audio is not touched by the tempo */
    const pieceEdges = async (tid, atBeat, srcBeat, trim, len) => {
      const now = map && (HX.track(tid) || {}).kind === 'midi' ? await readTempoMap() : null;
      if (!now || (now.plain && map.plain)) return { startSample: b2s(atBeat + trim), endSample: b2s(atBeat + trim + len) };
      const to = (beat) => Math.round(now.time(now.q(secs(atBeat)) + map.q(secs(beat)) - map.q(secs(srcBeat))) * sessionRate());
      return { startSample: to(srcBeat + trim), endSample: to(srcBeat + trim + len) };
    };
    const copyPieceLive = async (tid, srcId, targetStart, trimLeft, keepLen, isSlice, cutEnd, srcStart) => {
      const knownIds = isSlice ? await trackRegionIds(tid) : null;
      const targetSample = b2s(targetStart);
      const now = isSlice && trimLeft > bEps && map && (HX.track(tid) || {}).kind === 'midi' ? await readTempoMap() : null;
      if (now && !(now.plain && map.plain)) {
        /* notes among tempo changes: the copy is laid so that the piece is in its place at once (after a trim and a
           move the engine left out its first note until the song was opened again) */
        const from = Math.round(now.time(now.q(secs(targetStart)) - map.q(secs(srcStart + trimLeft)) + map.q(secs(srcStart))) * sessionRate());
        if (from >= 0) {
          const r = await step('region_copy_to_sample', { regionId: srcId, sample: from, trackId: tid }), made = r && (r.regionId || r.region_id || r.id);
          if (!made) throw new Error('the copied clip could not be read');
          const end = now.time(now.q(secs(targetStart)) + map.q(secs(srcStart + trimLeft + keepLen)) - map.q(secs(srcStart + trimLeft)));
          await step('region_resize_samples', { regionId: made, startSample: targetSample, endSample: Math.round(end * sessionRate()) });
          return;
        }
      }
      const rc = await step('region_copy_to_sample', { regionId: srcId, sample: targetSample, trackId: tid });
      if (!isSlice) return;
      let newId = (rc && (rc.regionId || rc.region_id || rc.id)) || null;
      if (!newId) newId = await findNewRegionId(tid, knownIds, targetSample);
      if (newId) {
        await step('region_resize_samples', Object.assign({ regionId: newId }, await pieceEdges(tid, targetStart, srcStart, trimLeft, keepLen)));
        if (trimLeft > bEps) {
          await step('region_move_to_sample', { regionId: newId, sample: targetSample });
        }
        await plainEdges(newId, trimLeft > bEps, cutEnd);
      }
    };
    let left = [];
    try {
      if (plan.kind === 'insert') {
        await runInsertLive(plan.at, plan.dur);
      } else if (plan.kind === 'delete') {
        await runDeleteLive(plan.start, plan.end);
      } else if (plan.kind === 'cut') {
        const cbTracks = plan.clipSources || {};
        const hasRealCut = Object.keys(cbTracks).some((tid) => isRealTrack(tid) && (cbTracks[tid] || []).some((p) => p && p.real && p.srcId));
        if (hasRealCut && !hasTool('region_mute')) {
          throw new Error('Cut Time requires region_mute on the DAW engine');
        }
        op._clearedHolds = [];
        const refByOtherUndo = referencedHoldingIds({ excludeOp: op, excludeClipboard: true });
        const existingHids = Array.from(new Set([
          ...holdingIds,
          ...Object.keys((S.session && S.session.holdingRegions) || {}),
        ]));
        for (const hid of existingHids) {
          const prevMeta = (S.session && S.session.holdingRegions && S.session.holdingRegions[hid]) || { id: hid };
          if (refByOtherUndo.has(hid)) {
            await step('region_remove', { region_id: hid });
            unregisterHolding(hid);
            op._clearedHolds.push({ id: hid, meta: prevMeta });
            rollbackFns.push(() => registerHolding(prevMeta));
          } else {
            await HX.mcp.call('region_remove', { region_id: hid }, { quiet: true }).catch(() => {});
            unregisterHolding(hid);
          }
        }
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
              await step('region_resize_samples', Object.assign({ regionId: holdId },
                await pieceEdges(tid, holdBeat, plan.start + (p.offset || 0) - (p.trimLeft || 0), p.trimLeft || 0, p.len)));
              await plainEdges(holdId, (p.trimLeft || 0) > bEps, (p.trimLeft || 0) + p.len < (p.srcLen || 0) - bEps);
            }
            let mutedIt = false;
            if (!p.origMuted) {
              await step('region_mute', { region_id: holdId, muted: true });
              mutedIt = true;
            }
            let renamedIt = false;
            const holdName = HOLD_PREFIX + p.srcId;
            const rTool = renameTool();
            if (rTool) {
              await step(rTool, { region_id: holdId, name: holdName });
              renamedIt = true;
            }
            const meta = {
              id: holdId,
              trackId: tid,
              srcId: p.srcId,
              origName: p.origName || '',
              name: renamedIt ? holdName : (p.origName || ''),
              muted: true,
            };
            const prevHoldId = p.holdId;
            const prevConsumed = p.holdConsumed;
            const prevMuted = p.holdMuted;
            const prevRenamed = p.holdRenamed;
            const prevHoldName = p.holdName;
            p.holdId = holdId;
            p.holdConsumed = false;
            p.holdMuted = mutedIt;
            p.holdRenamed = renamedIt;
            p.holdName = meta.name;
            registerHolding(meta);
            op._heldEntries.push({ p, holdId, meta });
            rollbackFns.push(() => {
              unregisterHolding(holdId);
              p.holdId = prevHoldId;
              p.holdConsumed = prevConsumed;
              p.holdMuted = prevMuted;
              p.holdRenamed = prevRenamed;
              p.holdName = prevHoldName;
            });
          }
        }
        if (plan.lines) plan.lines.splice(0, plan.lines.length, ...await readLines(plan.start, plan.dur));
        if (plan.lines) plan.lines.tempo = map ? map.piece(secs(plan.start), secs(plan.end)) : null;
        await runDeleteLive(plan.start, plan.end);
      } else if (plan.kind === 'duplicate') {
        const lines = await readLines(plan.start, plan.dur);
        await runInsertLive(plan.end, plan.dur, map && map.piece(secs(plan.start), secs(plan.end)));
        const beforeTracks = (op.before && op.before.tracks) || {};
        for (const tid of Object.keys(beforeTracks)) {
          if (!isRealTrack(tid)) continue;
          const used = new Set();
          for (const c of (beforeTracks[tid] || [])) {
            if (!c || !c.real) continue;
            const cEnd = c.start + c.len;
            const s = Math.max(c.start, plan.start);
            const e = Math.min(cEnd, plan.end);
            if (e - s <= minLen) continue;
            const trimLeft = s - c.start;
            let isSlice = trimLeft > bEps || e < cEnd - bEps;
            let src = c.id;
            if (cEnd > plan.end + bEps) {      // the gap cut this clip in two: its first part has another id now
              const now = await trackRegionList(tid);
              const part = now.find((g) => g.id === c.id) || now.find((g) => !used.has(g.id) && Math.abs(g.from - b2s(c.start)) <= 2 && Math.abs(g.to - b2s(plan.end)) <= 2);
              if (!part) throw new Error('the clip ' + (c.name || '') + ' could not be read');
              src = part.id;
              used.add(src);
              isSlice = trimLeft > bEps;       // it ends where the bars end already
            }
            await copyPieceLive(tid, src, plan.end + (s - plan.start), trimLeft, e - s, isSlice, isSlice && e < cEnd - bEps, c.start);
          }
        }
        left = await writeLines(lines, plan.end, step);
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
        await runInsertLive(plan.at, plan.dur, plan.lines && plan.lines.tempo);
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
              const rTool = p.holdRenamed ? renameTool() : null;
              if (rTool) {
                await step(rTool, { region_id: p.holdId, name: p.origName || 'Region' });
              }
              const prevConsumed = p.holdConsumed;
              const prevPasted = p.pastedId;
              const prevMeta = (S.session && S.session.holdingRegions && S.session.holdingRegions[p.holdId])
                || { id: p.holdId, trackId: tid, srcId: p.srcId, origName: p.origName || '', name: p.holdName || (HOLD_PREFIX + p.srcId), muted: true };
              unregisterHolding(p.holdId);
              p.holdConsumed = true;
              p.pastedId = p.holdId;
              op._movedHolds.push({ p, holdId: p.holdId, meta: prevMeta });
              rollbackFns.push(() => {
                p.holdConsumed = prevConsumed;
                p.pastedId = prevPasted;
                registerHolding(prevMeta);
              });
            } else if (tempHoldByEntry.has(p)) {
              const tempId = tempHoldByEntry.get(p);
              await step('region_move_to_sample', { regionId: tempId, sample: targetSample });
              holdingIds.delete(tempId);
            } else if (p.holdConsumed && p.pastedId) {
              await copyPieceLive(tid, p.pastedId, targetBeat, 0, p.len, false);
            } else if (p.srcId) {
              await copyPieceLive(tid, p.srcId, targetBeat, p.trimLeft || 0, p.len, !!p.isSlice, (p.trimLeft || 0) + p.len < (p.srcLen || 0) - bEps);
            }
          }
        }
        left = await writeLines(plan.lines, plan.at, step);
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
    await rereadLines();
    if (left.length && HX.toast) HX.toast('Not copied with the bars: the automation of ' + left.join(', '), 6000);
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
        for (const { p, holdId, meta } of op._heldEntries) {
          if (isUndo) {
            unregisterHolding(holdId);
            p.holdConsumed = false;
          } else {
            registerHolding(meta || { id: holdId });
            p.holdConsumed = false;
          }
        }
      }
      if (Array.isArray(op._clearedHolds)) {
        for (const ch of op._clearedHolds) {
          const hid = typeof ch === 'string' ? ch : (ch && ch.id);
          const meta = typeof ch === 'object' && ch && ch.meta ? ch.meta : { id: hid };
          if (isUndo) registerHolding(meta);
          else unregisterHolding(hid);
        }
      }
      if (Array.isArray(op._movedHolds)) {
        for (const { p, holdId, meta } of op._movedHolds) {
          if (isUndo) {
            p.holdConsumed = false;
            registerHolding(meta || { id: holdId });
          } else {
            p.holdConsumed = true;
            unregisterHolding(holdId);
          }
        }
      }
      if (Array.isArray(op._tempHolds)) {
        for (const { holdId } of op._tempHolds) unregisterHolding(holdId);
      }
      return rereadLines();
    },
  };

  /* a range as the edits need it: finite, forwards (a range given end-first is the same span), never before the
     session's start, and longer than a sample or two. Anything else is no range (null) */
  function normRange(r) {
    if (!r || !Number.isFinite(r.start) || !Number.isFinite(r.end)) return null;
    const start = Math.max(0, Math.min(r.start, r.end)), end = Math.max(r.start, r.end);
    if (!(end > start + sampleEps())) return null;
    return (start === r.start && end === r.end) ? r : Object.assign({}, r, { start, end });
  }

  function getRange() {
    const ts = S.ui && S.ui.timeSel;
    const sel = normRange(ts);
    if (sel) {
      return {
        start: sel.start,
        end: sel.end,
        source: 'marquee',
        trackIds: Array.isArray(ts.trackIds) ? ts.trackIds.slice() : null,
      };
    }
    const lp = S.session && S.session.loop;
    const loop = lp && lp.on ? normRange(lp) : null;
    if (loop) {
      return { start: loop.start, end: loop.end, source: 'loop' };
    }
    const f = S.ui && S.ui.clipId && HX.findClip && HX.findClip(S.ui.clipId);
    const clip = f && f.clip ? normRange({ start: f.clip.start, end: f.clip.start + f.clip.len }) : null;
    if (clip) {
      return { start: clip.start, end: clip.end, source: 'clip' };
    }
    return null;
  }

  function requireRange(custom) {
    const r = normRange(custom || getRange());
    if (!r) {
      if (HX.toast) HX.toast('Select a time range, turn on Loop, or select a clip to define a time range');
      return null;
    }
    return r;
  }

  function rippleShiftMarkers(beforeSnap, at, deltaBeats) {
    const bEps = sampleEps();
    let locators = null;
    if (Array.isArray(beforeSnap.locators)) {
      locators = beforeSnap.locators.map((m) => {
        const copy = cloneMarker(m);
        if (typeof copy.beat === 'number' && copy.beat >= at - bEps) {
          copy.beat = Math.max(0, copy.beat + deltaBeats);
        }
        return copy;
      });
    }
    let sections = null;
    if (Array.isArray(beforeSnap.sections)) {
      sections = beforeSnap.sections.map((s) => {
        const copy = cloneMarker(s);
        if (typeof copy.start === 'number' && copy.start >= at - bEps) {
          copy.start = Math.max(0, copy.start + deltaBeats);
        } else if (typeof copy.start === 'number' && typeof copy.len === 'number' && copy.start + copy.len > at + bEps) {
          copy.len = Math.max(0, copy.len + deltaBeats);
        }
        return copy;
      });
    }
    return { locators, sections };
  }

  function rippleDeleteMarkers(beforeSnap, start, end) {
    const bEps = sampleEps();
    const dur = end - start;
    let locators = null;
    if (Array.isArray(beforeSnap.locators)) {
      locators = [];
      for (const m of beforeSnap.locators) {
        const b = typeof m.beat === 'number' ? m.beat : 0;
        if (b >= start - bEps && b < end - bEps) continue;
        const copy = cloneMarker(m);
        if (b >= end - bEps) copy.beat = Math.max(0, b - dur);
        locators.push(copy);
      }
    }
    let sections = null;
    if (Array.isArray(beforeSnap.sections)) {
      sections = [];
      for (const s of beforeSnap.sections) {
        const st = typeof s.start === 'number' ? s.start : 0;
        const len = typeof s.len === 'number' ? s.len : 0;
        const en = st + len;
        if (st >= start - bEps && en <= end + bEps) continue;
        const copy = cloneMarker(s);
        if (st >= end - bEps) {
          copy.start = Math.max(0, st - dur);
        } else if (en > start + bEps) {
          const overlap = Math.min(en, end) - Math.max(st, start);
          copy.len = Math.max(0, len - overlap);
          if (st > start) copy.start = start;
        }
        sections.push(copy);
      }
    }
    return { locators, sections };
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

  function commitTime(label, key, before, nextTracks, plan, markerState) {
    const after = {
      tracks: nextTracks,
      locators: markerState ? markerState.locators : before.locators,
      sections: markerState ? markerState.sections : before.sections,
      lengthBeats: computeMaxEnd(nextTracks, before.lengthBeats),
      clipId: before.clipId,
    };
    return HX.commit(label, [{ trackId: '', param: 'timeTracks', key, before, after, plan }]);
  }

  function setRippleMode(on) {
    rippleModeVal = !!on;
    if (S.ui) S.ui.rippleMode = rippleModeVal;
    if (HX.emit) HX.emit('rippleMode', rippleModeVal);
    if (HX.toast) HX.toast('Ripple Edit Mode ' + (rippleModeVal ? 'ON (clips & markers shift automatically)' : 'OFF'), 2000);
    return rippleModeVal;
  }

  function toggleRippleMode() {
    return setRippleMode(!rippleModeVal);
  }

  function rippleShiftAfter(atBeat, deltaBeats, opts) {
    const bEps = sampleEps();
    if (!Number.isFinite(deltaBeats) || !(Math.abs(deltaBeats) > bEps)) return false;
    const at = Math.max(0, Number.isFinite(Number(atBeat)) ? Number(atBeat) : 0);
    const before = snapshotTracks();
    const next = deltaBeats > 0
      ? rippleInsertGap(before.tracks, at, deltaBeats)
      : rippleDeleteRange(before.tracks, at, at - deltaBeats);
    const markers = deltaBeats > 0
      ? rippleShiftMarkers(before, at, deltaBeats)
      : rippleDeleteMarkers(before, at, at - deltaBeats);
    const plan = deltaBeats > 0
      ? { kind: 'insert', at, dur: deltaBeats }
      : { kind: 'delete', start: at, end: at - deltaBeats, dur: -deltaBeats };
    const label = (opts && opts.label) || (deltaBeats > 0 ? 'Ripple insert' : 'Ripple delete');
    rippleGuard = true;
    try {
      commitTime(label, deltaBeats > 0 ? 'rippleInsert' : 'rippleDelete', before, next, plan, markers);
    } finally {
      rippleGuard = false;
    }
    return true;
  }

  const T = (HX.timeOps = {
    HOLD_PREFIX,
    readClipLines, writeClipLines,
    getRange,
    isHoldingRegion,
    hasActiveHoldings,
    songEndBeats,
    sessionLengthBeats,
    exportEndSamples,
    referencedHoldingIds,
    cleanupBeforeSave: () => cleanupUnreferencedHolds({ scanTracks: true }),
    cleanupOnSessionOpen: (discovered) => cleanupUnreferencedHolds({
      scanTracks: true,
      extraIds: (discovered || []).map((d) => (typeof d === 'string' ? d : (d && d.id))).filter(Boolean),
    }),
    resetSessionHoldings() {
      clipboardVal = null;
      holdingIds.clear();
      if (S.session) S.session.holdingRegions = {};
    },
    clearClipboard() {
      clipboardVal = null;
      return cleanupUnreferencedHolds({ scanTracks: false });
    },
    setClipboard(next) {
      clipboardVal = next || null;
      return cleanupUnreferencedHolds({ scanTracks: false });
    },

    setRippleMode,
    toggleRippleMode,
    rippleShiftAfter,

    insertSilence(customRange) {
      const r = requireRange(customRange);
      if (!r) return false;
      const before = snapshotTracks();
      const dur = r.end - r.start;
      const next = rippleInsertGap(before.tracks, r.start, dur);
      const markers = rippleShiftMarkers(before, r.start, dur);
      commitTime('Insert silence (' + fmtRange(r) + ')', 'insertSilence', before, next, { kind: 'insert', at: r.start, dur }, markers);
      return true;
    },

    duplicateTime(customRange) {
      const r = requireRange(customRange);
      if (!r) return false;
      const before = snapshotTracks();
      const dur = r.end - r.start;
      const slice = extractRange(before.tracks, r.start, r.end);
      const next = rippleInsertGap(before.tracks, r.end, dur);
      const markers = rippleShiftMarkers(before, r.end, dur);
      for (const id of Object.keys(slice)) {
        for (const c of slice[id]) {
          next[id].push(shiftClip(c, r.end, true));
        }
        next[id].sort((a, b) => a.start - b.start);
      }
      commitTime('Duplicate time (' + fmtRange(r) + ')', 'duplicateTime', before, next, { kind: 'duplicate', start: r.start, end: r.end, dur }, markers);
      return true;
    },

    deleteTime(customRange) {
      const r = requireRange(customRange);
      if (!r) return false;
      const before = snapshotTracks();
      const next = rippleDeleteRange(before.tracks, r.start, r.end);
      const markers = rippleDeleteMarkers(before, r.start, r.end);
      commitTime('Delete time (' + fmtRange(r) + ')', 'deleteTime', before, next, { kind: 'delete', start: r.start, end: r.end, dur: r.end - r.start }, markers);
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
            trackId: id,
            origName: c.name || '',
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
      const hasRealCut = Object.keys(clipSources).some((tid) => (clipSources[tid] || []).some((p) => p && p.real && p.srcId));
      if (HX.mcp && HX.mcp.connected && hasRealCut && !hasTool('region_mute')) {
        if (HX.toast) HX.toast('Cut Time requires region_mute on the DAW engine (use Delete Time or update the engine)', 4200);
        return false;
      }
      const lines = [];                 // filled by the engine's part of the edit, before the bars go
      clipboardVal = { dur, tracks: extractRange(before.tracks, r.start, r.end), clipSources, lines };
      const next = rippleDeleteRange(before.tracks, r.start, r.end);
      const markers = rippleDeleteMarkers(before, r.start, r.end);
      commitTime('Cut time (' + fmtRange(r) + ')', 'cutTime', before, next, { kind: 'cut', start: r.start, end: r.end, dur, clipSources, lines }, markers);
      return true;
    },

    pasteTime(atBeat) {
      const bEps = sampleEps();
      if (!clipboardVal || !(clipboardVal.dur > bEps)) {
        if (HX.toast) HX.toast('Time clipboard is empty (use ⇧⌘X Cut Time first)');
        return false;
      }
      const r = getRange();
      const here = HX.pos ? Number(HX.pos()) : 0;
      /* a position that is not a number (NaN from a caller, a playhead not yet known) would put every pasted clip at NaN */
      const at = Number.isFinite(atBeat)
        ? Math.max(0, atBeat)
        : (r ? r.start : Math.max(0, Number.isFinite(here) ? here : 0));
      const before = snapshotTracks();
      const dur = clipboardVal.dur;
      const next = rippleInsertGap(before.tracks, at, dur);
      const markers = rippleShiftMarkers(before, at, dur);
      for (const id of Object.keys(next)) {
        const clips = (clipboardVal.tracks && clipboardVal.tracks[id]) || [];
        for (const c of clips) {
          next[id].push(shiftClip(c, at, true));
        }
        next[id].sort((a, b) => a.start - b.start);
      }
      const label = 'Paste time at ' + (HX.bbtStr ? HX.bbtStr(at) : at);
      commitTime(label, 'pasteTime', before, next, { kind: 'paste', at, dur, clipSources: clipboardVal.clipSources || null, lines: clipboardVal.lines || null }, markers);
      return true;
    },
  });

  Object.defineProperty(T, 'rippleMode', {
    configurable: true,
    enumerable: true,
    get() { return rippleModeVal; },
    set(v) { setRippleMode(v); },
  });

  if (HX.on) {
    HX.on('edit', (entry) => {
      if (!rippleModeVal || rippleGuard || !entry || !Array.isArray(entry.ops)) return;
      for (const op of entry.ops) {
        if (!op || op.param === 'timeTracks') return;
        if ((op.param === 'regionRemove' || op.param === 'clipRemove' || op.param === 'clipDelete') && op.before && !op.after) {
          const c = op.before.clip || op.before;
          if (c && Number.isFinite(c.start) && Number.isFinite(c.len) && c.len > sampleEps()) {
            rippleShiftAfter(c.start, -c.len, { label: 'Ripple close gap' });
            return;
          }
        } else if ((op.param === 'clipAdd' || op.param === 'regionAdd' || op.param === 'midiClipCapture') && !op.before && op.after) {
          const c = op.after.clip || op.after;
          if (c && Number.isFinite(c.start) && Number.isFinite(c.len) && c.len > sampleEps()) {
            /* Only ripple downstream clips strictly after clip start (don't shift the newly added clip itself) */
            const at = c.start + c.len;
            const before = snapshotTracks();
            const markers = rippleShiftMarkers(before, c.start + sampleEps(), c.len);
            if (S.session) {
              if (Array.isArray(markers.locators)) S.session.locators = markers.locators;
              if (Array.isArray(markers.sections)) S.session.sections = markers.sections;
              HX.emit('locators');
            }
            if (at > c.start) return;
          }
        }
      }
    });
  }

  Object.defineProperty(T, 'clipboard', {
    configurable: true,
    enumerable: true,
    get() { return clipboardVal; },
    set(v) {
      const hadPrev = !!clipboardVal;
      clipboardVal = v || null;
      if (hadPrev && HX.mcp && HX.mcp.connected) {
        cleanupUnreferencedHolds({ scanTracks: false }).catch(() => {});
      }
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
    { id: 'consolidateToScene', label: 'Consolidate Time to New Scene', keys: '⇧⌘I', fn: () => HX.consolidateTimeToNewScene && HX.consolidateTimeToNewScene() },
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
    const rippleCb = h('input', {
      type: 'checkbox',
      'data-ripple-toggle': '1',
      'aria-label': 'Ripple Edit Mode',
      onchange: () => { T.setRippleMode(!!rippleCb.checked); closeMenu(); },
    });
    rippleCb.checked = !!rippleModeVal;
    const rippleItem = h('label.grid-opt.ripple-opt' + (rippleModeVal ? '.on' : ''), {
      role: 'menuitemcheckbox',
      'aria-checked': String(!!rippleModeVal),
      style: { cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '6px' },
    }, rippleCb, h('span', null, 'Ripple Edit Mode'), h('kbd', { style: { marginLeft: 'auto', opacity: '0.7' } }, rippleModeVal ? 'ON' : 'OFF'));
    pop = h('div.grid-pop.time-ops-pop', {
      role: 'menu',
      'aria-label': 'Arrangement time editing',
      style: { top: top + 'px', left: left + 'px' },
    }, ...MENU_ITEMS.map(opt), rippleItem);
    document.body.append(pop);
    if (btn) btn.setAttribute('aria-expanded', 'true');
    const first = pop.querySelector('button');
    if (first && first.focus) first.focus();
    pop.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeMenu(); if (btn && btn.focus) btn.focus(); }
    });
  };
  document.addEventListener('pointerdown', (e) => {
    if (!pop || pop.contains(e.target)) return;
    const btn = HX.$('#timeBtn');
    if (btn && (e.target === btn || (btn.contains && btn.contains(e.target)))) return;   /* the button (or its icon) closes it itself: closing here too would reopen it */
    closeMenu();
  });
  /* Escape closes the menu wherever the keyboard is (a click on its Ripple label can leave the focus outside it), and a
     resized or left window closes it: it is placed once, under the button, and would float away from it */
  document.addEventListener('keydown', (e) => {
    if (!pop || e.key !== 'Escape') return;
    e.preventDefault(); e.stopPropagation();
    const btn = HX.$('#timeBtn');
    closeMenu();
    if (btn && btn.focus) { try { btn.focus({ preventScroll: true }); } catch (_) { /* gone */ } }
  }, true);
  if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
    window.addEventListener('resize', () => { if (pop) closeMenu(); });
    window.addEventListener('blur', () => { if (pop) closeMenu(); });
  }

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
    } else if (e.shiftKey && k === 'i') {
      e.preventDefault();
      if (typeof HX.consolidateTimeToNewScene === 'function') HX.consolidateTimeToNewScene();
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
