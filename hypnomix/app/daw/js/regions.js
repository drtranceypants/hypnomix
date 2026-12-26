/* Hypnomix · the Arrangement's regions on the real engine: real waveforms (region_get_peaks), region edits as
   ops on the shared op path ({ trackId, param, key, before, after }), each one engine undo step, undo/redo
   through session_undo / session_redo, and importing audio (session_import_audio).

   Positions on a clip stay in beats (the view's unit); the engine gets samples (constant tempo, as the rest of
   the view assumes). With the mock session the same ops apply locally and undo puts the "before" values back. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S;

  const spb = () => (S.session.sampleRate * 60) / S.session.tempo;            // samples per beat
  const b2s = (b) => Math.max(0, Math.round(b * spb()));
  const s2b = (s) => s / spb();
  HX.beatsToSamples = b2s; HX.samplesToBeats = s2b;

  /* ── fades: read back from the engine (region_get_info: fadeInSamples, fadeOutSamples, fadeInActive,
     fadeOutActive). Only for an older engine whose region_get_info has no fade fields are the lengths this view
     set remembered in this browser, per session and region, as a fallback. Ardour's default is 64 samples. */
  const FADE_KEY = 'hx.fades';
  const fadeMemo = (() => { try { return JSON.parse(localStorage.getItem(FADE_KEY) || '{}'); } catch (e) { return {}; } })();
  const fadeSessId = (sessionName) => (sessionName != null ? sessionName : (S.session && (S.session.path || S.session.dir || S.session.name)) || '');
  const fadeKey = (rid, sessionName) => fadeSessId(sessionName) + '|' + rid;
  const legacyFadeKey = (rid, sessionName) => (sessionName != null ? sessionName : (S.session && S.session.name) || '') + '|' + rid;
  function readFadeMemo(rid, sessionName) {
    const k1 = fadeKey(rid, sessionName);
    const k2 = legacyFadeKey(rid, sessionName);
    const raw = fadeMemo[k1] || (k2 !== k1 ? fadeMemo[k2] : null);
    if (!raw) return null;
    if (Array.isArray(raw)) {
      return { finS: Number(raw[0]) || 0, foutS: Number(raw[1]) || 0, shapeIn: raw[2] || null, shapeOut: raw[3] || null };
    }
    if (typeof raw === 'object') {
      return {
        finS: raw.finS != null ? Number(raw.finS) : null,
        foutS: raw.foutS != null ? Number(raw.foutS) : null,
        shapeIn: raw.shapeIn || null,
        shapeOut: raw.shapeOut || null,
      };
    }
    return null;
  }
  let engineFades = false;                  // engine fade lengths take priority when present, while fade shapes remain cached per session
  function rememberFades(c) {
    if (!c || !c.real) return;
    const hasShape = !!(c.fadeInShape || c.fadeOutShape);
    if (engineFades && !hasShape && !fadeMemo[fadeKey(c.id)]) return;
    const prev = readFadeMemo(c.id) || {};
    const entry = {
      finS: engineFades && prev.finS != null ? prev.finS : Math.round(b2s(c.fadeIn || 0)),
      foutS: engineFades && prev.foutS != null ? prev.foutS : Math.round(b2s(c.fadeOut || 0)),
      shapeIn: c.fadeInShape !== undefined ? (c.fadeInShape || null) : (prev.shapeIn || null),
      shapeOut: c.fadeOutShape !== undefined ? (c.fadeOutShape || null) : (prev.shapeOut || null),
    };
    fadeMemo[fadeKey(c.id)] = entry;
    const lk = legacyFadeKey(c.id);
    if (lk !== fadeKey(c.id)) fadeMemo[lk] = entry;
    try { localStorage.setItem(FADE_KEY, JSON.stringify(fadeMemo)); } catch (e) {}
  }

  /* persistent loop & reverse lineage across refreshRegions / reloadKeepingHistory */
  const loopMemo = new Map();               // primary regionId -> { trackId, baseLen, baseLenS, repeats, source, copyIds }
  const revIdMap = new Map();               // regionId -> boolean (true if reversed, false if unreversed)
  const revPendingByTrack = new Map();      // trackId -> { prevId, newId, targetReversed, pos, lenS, fadeIn, fadeOut, fadeInShape, fadeOutShape, pitch, detune, gainDb, ts }
  HX._recordReverseLineage = function (op, targetReversed, newRegionId) {
    const rev = !!targetReversed;
    const oldId = op && op.key;
    const explicitNewId = newRegionId ? String(newRegionId) : null;
    const knownNewId = op && op._reversedNewId ? String(op._reversedNewId) : null;
    const isRedoKnown = !!(op && !explicitNewId && knownNewId && knownNewId !== oldId && rev === !!op.after);
    const targetId = explicitNewId || (isRedoKnown ? knownNewId : oldId);
    const prevId = (targetId && oldId && targetId !== oldId)
      ? oldId
      : (knownNewId && oldId && knownNewId !== oldId ? knownNewId : oldId);
    if (prevId && targetId && targetId !== prevId) {
      revIdMap.delete(prevId);
      revIdMap.set(targetId, rev);
      if (explicitNewId && explicitNewId !== oldId) op._reversedNewId = explicitNewId;
      const f = HX.findClip && (HX.findClip(prevId) || HX.findClip(targetId));
      if (f && f.clip) {
        f.clip.id = targetId;
        f.clip.reversed = rev;
        if (S.ui.clipId === prevId) S.ui.clipId = targetId;
      }
      if (op.trackId) {
        revPendingByTrack.set(op.trackId, {
          prevId, newId: targetId, targetReversed: rev, ts: Date.now(),
        });
      }
    } else if (oldId) {
      revIdMap.set(oldId, rev);
      if (op._reversedNewId && op._reversedNewId !== oldId) revIdMap.delete(op._reversedNewId);
    }
    const cur = findC(targetId || oldId);
    if (cur) { cur.reversed = rev; if (HX.arrange) HX.arrange.dirty = true; }
  };

  const COARSE_MAX = 24000;                 // points in one region's coarse array (96 KB)
  HX.COARSE_MAX = COARSE_MAX;

  /* a region from track_get_regions → a clip of the view's model */
  const baseName = (s) => (typeof s === 'string' ? s.split(/[\\/]/).pop() : '');   // the file's name, not where it lives
  const hasPathSep = (s) => typeof s === 'string' && /[\\/]/.test(s);
  function mergeSourcePath(clip, candidate) {
    if (!clip || typeof candidate !== 'string') return;
    const raw = candidate.trim();
    if (!raw) return;
    const prev = clip.sourcePath || clip.path || '';
    if (!prev || hasPathSep(raw) || !hasPathSep(prev)) {
      clip.sourcePath = raw;
      clip.path = raw;
    }
  }
  HX.regionToClip = function (g, sr, bpm, sessionName) {
    const sb = (sr * 60) / bpm, start = g.startSample / sb, len = Math.max(1 / 64, g.lengthSamples / sb);
    const memo = readFadeMemo(g.regionId, sessionName);
    const hasLengths = !!(memo && memo.finS != null && memo.foutS != null);
    const rawSource = String(g.sourcePath || g.filePath || g.path || g.sourceName || '').trim();
    const c = {
      id: g.regionId, name: g.name, start, len, gainDb: 0, kind: g.type === 'midi' ? 'midi' : 'audio', seed: HX.hash(g.regionId),
      source: baseName(g.sourceName), real: true, muted: !!g.muted, pos: g.startSample, lenS: g.lengthSamples, offS: 0,
      fadeIn: (hasLengths ? memo.finS : 64) / sb, fadeOut: (hasLengths ? memo.foutS : 64) / sb, fadesKnown: hasLengths,
      warped: !!g.warped, warpEngine: g.warpEngine || null, followTempo: !!g.followTempo,   /* live warp (js/warpctl.js) */
    };
    if (!c.source && rawSource) c.source = baseName(rawSource);
    mergeSourcePath(c, rawSource);
    if (memo && memo.shapeIn) c.fadeInShape = memo.shapeIn;
    if (memo && memo.shapeOut) c.fadeOutShape = memo.shapeOut;
    if (revIdMap.has(g.regionId)) c.reversed = !!revIdMap.get(g.regionId);
    if (c.kind === 'midi') { c.notes = []; c.notesLoaded = false; }
    else {
      /* the coarse pass is a fallback while finer tiles load, and what the clip detail reads: a long region gets fewer points a
         beat so the arrays stay small (a two-hour region would take 2 MB at the full rate; at most COARSE_MAX points here) */
      c.pres = Math.min(HX.PEAK_RES, COARSE_MAX / Math.max(1, len));
      c.peaks = new Float32Array(Math.ceil(len * c.pres)); c.loading = true;
    }
    return c;
  };

  /* ── peaks ──
     Drawing asks for tiles at a power-of-two samples-per-pixel matched to the zoom (2048 pixels a tile, so one
     request is at most 4096 min/max pairs for a stereo region, far under the engine's 40000). Tiles are cached by
     region id + resolution + tile number; zooming or scrolling asks again after a short pause; two requests go out
     at a time (the engine's replies are chunked with Content-Length, so big or overlapping replies arrive whole). Each region also gets
     one coarse pass (HX.PEAK_RES points a beat) that fills clip.peaks, which the clip detail and meters read and the
     arrangement draws while finer tiles load. Peaks come with the region gain applied: they are stored at 0 dB. */
  const TILE = 2048, PARALLEL = 2;
  /* bounded by points, not by tiles: a short clip's tile holds few points, and with more clips in view than the cache held every
     draw threw some away and asked the engine for them again, for as long as the song was open */
  const CACHE_POINTS = 900 * TILE;
  /* region_get_peaks: at most PEAK_INFLIGHT requests out at a time (the arrangement and the meters' own poll
     share the connection), each at most the engine's own cap of 40000 [min,max] pairs over all channels.
     A reply is still checked (|value| <= PEAK_MAX, +36 dBFS: a hot or clipped region with gain on it is still drawn;
     only a garbled reply, NaN or absurd values, is refused) and asked once more when it is not. -32002 means the engine is still
     building that file's peaks (just after an import or on a session that had none): asked again shortly. */
  const PEAK_INFLIGHT = 2, PEAK_PAIRS = 40000, PEAK_MAX = 64;
  const peakQ = [];
  let peakBusy = 0;
  function getPeaks(args, pri) {
    return new Promise((resolve, reject) => { peakQ.push({ args, pri, resolve, reject }); peakQ.sort((a, b) => a.pri - b.pri); runPeaks(); });
  }
  async function runPeaks() {
    while (peakBusy < PEAK_INFLIGHT && peakQ.length) {
      const job = peakQ.shift();
      peakBusy++;
      (async () => {
        let res, err;
        for (let tries = 0; tries < 2; tries++) {
          try {
            res = await HX.mcp.call('region_get_peaks', job.args, { quiet: true });
            if ((res.channels || []).every((ch) => (ch.peaks || []).every((p) => Math.abs(p[0]) <= PEAK_MAX && Math.abs(p[1]) <= PEAK_MAX))) { err = null; break; }
            err = new Error('peaks out of range'); res = null;
          } catch (e) { err = e; break; }
        }
        err ? job.reject(err) : job.resolve(res);
      })().finally(() => { peakBusy--; runPeaks(); });
    }
  }
  const cache = new Map();                 // rid|spp|tile → { lo: Float32Array, hi: Float32Array, n }
  let cachePoints = 0;
  const forget = (k) => { const t = cache.get(k); if (t) { cachePoints -= t.n; cache.delete(k); } };
  const origin = new Map();                // rid → clip.offS when its tiles were fetched (a front trim being dragged shifts them)
  const queue = [], inflight = new Set(), queued = new Set();
  const failed = new Map();                // key → time: a tile the engine could not give is asked again after 5 s, not every frame
  let pumpT = null;
  const kickDeferred = () => { if (infoQ.length) pumpInfo(); if (coarse.length) pumpCoarse(); };
  const scheduleTilePump = () => { pumpT = setTimeout(() => { pumpT = null; pump(); kickDeferred(); }, 140); };
  const P = (HX.peaks = {
    TILE,
    level(sppActual) { let s = 16; while (s * 2 <= sppActual) s *= 2; return s; },
    tile(rid, spp, i) { return cache.get(rid + '|' + spp + '|' + i); },
    origin(rid) { return origin.get(rid) || 0; },
    /* the arrangement says what it draws; missing tiles are fetched after a pause (no request storm while zooming) */
    want(c, spp, s0, s1) {
      if (!c.real || c.temp || c.kind !== 'audio' || !HX.mcp.connected) return;
      if (!origin.has(c.id)) origin.set(c.id, c.offS || 0);
      const t0 = Math.max(0, Math.floor(s0 / spp / TILE)), t1 = Math.floor(Math.max(s0, s1 - 1) / spp / TILE);
      for (let i = t0; i <= t1; i++) {
        const k = c.id + '|' + spp + '|' + i;
        if (cache.has(k) || inflight.has(k) || queued.has(k) || performance.now() - (failed.get(k) || -1e9) < 5000) continue;
        queued.add(k); queue.unshift({ k, rid: c.id, spp, i, tries: 0 });
      }
      if (!pumpT) scheduleTilePump();
    },
    /* the view is moving (zoom, scroll): wait until it rests before asking */
    hold() { if (pumpT) { clearTimeout(pumpT); scheduleTilePump(); } },
    /* forget a region's peaks (its content changed: trim, split, undo); the next draw asks again */
    drop(rid) {
      for (const k of [...cache.keys()]) if (k.startsWith(rid + '|')) forget(k);
      for (let i = queue.length - 1; i >= 0; i--) if (queue[i].rid === rid) { queued.delete(queue[i].k); queue.splice(i, 1); }
      for (const k of [...failed.keys()]) if (k.startsWith(rid + '|')) failed.delete(k);
      origin.delete(rid);
    },
    stats() { return { tiles: cache.size, queued: queue.length, inflight: inflight.size }; },
    clear() { cache.clear(); cachePoints = 0; origin.clear(); failed.clear(); queue.length = 0; queued.clear(); },
  });

  function mergeChannels(res, n) {
    const lo = new Float32Array(n), hi = new Float32Array(n);
    (res.channels || []).forEach((ch, ci) => {
      const pk = ch.peaks || [];
      for (let j = 0; j < n && j < pk.length; j++) {
        const a = pk[j][0], b = pk[j][1];
        if (ci === 0 || a < lo[j]) lo[j] = a;
        if (ci === 0 || b > hi[j]) hi[j] = b;
      }
    });
    return { lo, hi };
  }
  function pump() {
    while (inflight.size < PARALLEL && queue.length) {
      const job = queue.shift(); queued.delete(job.k);
      const f = HX.findClip(job.rid); const c = f && f.clip;
      if (!c || c.temp || !HX.mcp.connected) continue;
      const total = c.lenS, start = job.i * TILE * job.spp;
      if (start >= total) continue;
      const length = Math.min(TILE * job.spp, total - start);
      inflight.add(job.k);
      const g = HX.dbToGain(c.gainDb || 0) || 1;
      getPeaks({ region_id: c.id, samples_per_pixel: job.spp, start_samples: start, length_samples: length }, 0)
        .then((res) => {
          const n = res.npeaks || Math.ceil(length / job.spp);
          const m = mergeChannels(res, n);
          for (let j = 0; j < n; j++) { m.lo[j] /= g; m.hi[j] /= g; }
          forget(job.k); cache.set(job.k, { lo: m.lo, hi: m.hi, n }); cachePoints += n;
          while (cachePoints > CACHE_POINTS && cache.size > 1) forget(cache.keys().next().value);
          markArrangeDirty();
        })
        .catch(() => { failed.set(job.k, performance.now()); setTimeout(markArrangeDirty, 5100); })  // asked again after 5 s (a file still being built, -32002, too)
        .finally(() => { inflight.delete(job.k); pump(); });
    }
  }

  /* region info (its gain: track_get_regions does not carry it), then one coarse pass into clip.peaks */
  const coarse = [];
  let coarseBusy = 0;
  let sessionGen = 0;
  const isPlayingNow = () => !!(HX.T && HX.T.playing);
  const inArrangeView = () => !S.ui || !S.ui.view || S.ui.view === 'arrange';
  const findClipSafe = (id) => (typeof HX.findClip === 'function' ? HX.findClip(id) : null);
  const markArrangeDirty = () => { if (HX.arrange) HX.arrange.dirty = true; };

  function viewportBeats() {
    const sx = (S.ui && typeof S.ui.scrollX === 'number' && Number.isFinite(S.ui.scrollX)) ? S.ui.scrollX : 0;
    const z = (S.ui && typeof S.ui.zoom === 'number' && S.ui.zoom > 0) ? S.ui.zoom : 18;
    let w = 960;
    if (typeof document !== 'undefined') {
      const candidates = [
        document.getElementById && document.getElementById('lanesWrap'),
        document.querySelector && document.querySelector('.arr-lanes'),
        document.getElementById && document.getElementById('viewArrange'),
      ];
      for (let i = 0; i < candidates.length; i++) {
        if (candidates[i] && candidates[i].clientWidth > 0) { w = candidates[i].clientWidth; break; }
      }
    }
    return [sx, sx + w / z];
  }

  function buildTrackMap() {
    if (typeof HX.allTracks !== 'function') return null;
    const map = new Map();
    for (const t of HX.allTracks()) {
      if (!t || !Array.isArray(t.clips)) continue;
      for (const c of t.clips) if (c && c.id != null && !map.has(c.id)) map.set(c.id, t);
    }
    return map;
  }

  function clipExists(c, ctx) {
    if (typeof HX.findClip !== 'function') return true;
    if (ctx && ctx.trackMap && ctx.trackMap.has(c.id)) return true;
    return !!findClipSafe(c.id);
  }

  function clipPriority(c, ctx) {
    if (!c) return 2;
    if (S.ui && S.ui.clipId === c.id) return 0;
    if (c.kind && c.kind !== 'audio') return 2;
    let track = null;
    if (ctx && ctx.trackMap) {
      track = ctx.trackMap.get(c.id) || null;
      if (!track) { const f = findClipSafe(c.id); track = f && f.track; }
    } else {
      const f = findClipSafe(c.id);
      track = f && f.track;
    }
    const hidden = !!(track && (track.hidden || (HX.groups && typeof HX.groups.hidden === 'function' && HX.groups.hidden(track))));
    if (hidden) return 2;
    const [sx, vx1] = ctx && ctx.vp ? ctx.vp : viewportBeats();
    const start = typeof c.start === 'number' && Number.isFinite(c.start) ? c.start : 0;
    const len = typeof c.len === 'number' && Number.isFinite(c.len) ? c.len : 0;
    if ((start + len) >= sx && start <= vx1) return 1;
    return 2;
  }
  HX.clipPriority = (c) => clipPriority(c);

  function dequeueBest(q, isDead, isEligible) {
    while (q.length) {
      const ctx = { vp: viewportBeats(), trackMap: q.length > 20 ? buildTrackMap() : null };
      let bestIdx = -1, bestPri = Infinity, bestStart = Infinity;
      for (let i = q.length - 1; i >= 0; i--) {
        if (isDead(q[i], ctx)) q.splice(i, 1);
      }
      for (let i = 0; i < q.length; i++) {
        const c = q[i];
        if (!isEligible(c, ctx)) continue;
        const pri = clipPriority(c, ctx);
        const st = typeof c.start === 'number' && Number.isFinite(c.start) ? c.start : 0;
        if (pri < bestPri || (pri === bestPri && st < bestStart)) {
          bestPri = pri; bestStart = st; bestIdx = i;
        }
      }
      if (bestIdx < 0) return null;
      const chosen = q.splice(bestIdx, 1)[0];
      if (!isDead(chosen, null)) return chosen;
    }
    return null;
  }

  function enqueueClip(c, opts) {
    if (!c || !c.real || c.temp) return;
    if (c.kind === 'audio') {
      if (opts && opts.explicit) c._explicitPeaks = true;
      c._coarseGen = (c._coarseGen || 0) + 1;
      if (!c.gainKnown && !c._infoP && !infoQ.includes(c)) infoQ.push(c);
      if (!coarse.includes(c)) coarse.push(c);
    } else loadNotes(c); }
  HX.loadClipPeaks = (c) => loadClip(c, { explicit: true });   // take lanes (js/takes.js)
  function loadClip(c, opts) {
    enqueueClip(c, opts);
    if (c && c.real && !c.temp && c.kind === 'audio') { pumpInfo(); pumpCoarse(); }
  }
  /* a region's gain and fades are read on their own queue (region_get_info is small), ahead of its waveform: on a big
     session the peaks take a minute or more, and until a clip's info is read it shows 0 dB and 64-sample fades.
     A clip that is selected meanwhile is read at once. */
  const infoQ = [];
  let infoBusy = 0;
  function readInfoOnce(c) {
    if (!c._infoP) c._infoP = readGain(c).finally(() => { c._infoP = null; });
    return c._infoP;
  }
  function infoDead(c, ctx) {
    return !c || !!c.gainKnown || !!c._infoP || !clipExists(c, ctx);
  }
  function infoEligible(c, ctx) {
    if (!(isPlayingNow() || !inArrangeView())) return true;
    return clipPriority(c, ctx) <= 1;
  }
  function pumpInfo() {
    const limit = (isPlayingNow() || !inArrangeView()) ? 1 : 4;
    while (infoBusy < limit && infoQ.length) {
      const c = dequeueBest(infoQ, infoDead, infoEligible);
      if (!c) break;
      infoBusy++;
      readInfoOnce(c).catch(() => {}).finally(() => { infoBusy--; pumpInfo(); });
    }
  }
  if (typeof HX.on === 'function') {
    HX.on('select', () => {
      const f = S.ui && S.ui.clipId ? findClipSafe(S.ui.clipId) : null;
      const c = f && f.clip;
      if (c && c.real && !c.temp && c.kind === 'audio') {
        if (!c.gainKnown && HX.mcp && HX.mcp.connected) readInfoOnce(c).catch(() => {});
        pumpInfo();
        pumpCoarse();
      }
    });
    HX.on('transport', () => {
      if (!isPlayingNow()) { pumpInfo(); pumpCoarse(); }
    });
    HX.on('view', (v) => {
      if (v === 'arrange' || (v === undefined && inArrangeView())) { pumpInfo(); pumpCoarse(); }
    });
  }

  /* ── MIDI notes ──
     track_get_regions says where a MIDI region is, not what is in it: its notes are read afterwards (midi_note_list),
     two regions at a time, and drawn in the clip. Until this was done an imported MIDI clip was an empty box, which
     reads as "the notes did not come across". Times are quarter-note beats from the region's start, as the page's own. */
  HX.notesFromEngine = function (r, lenBeats) {
    const out = [];
    for (const n of (r && Array.isArray(r.notes) ? r.notes : Array.isArray(r) ? r : [])) {
      const t0 = +n.startRegionBeats, d = +n.lengthBeats, pitch = +n.note;
      if (!isFinite(t0) || !isFinite(pitch) || t0 >= lenBeats) continue;             // starts after the region ends: not heard
      const len = Math.max(0, isFinite(d) ? d : 0), t = Math.max(0, t0);
      if (t0 + len < 0) continue;                                                    // wholly before a trimmed start
      const whole = t0 >= 0 && t0 + len <= lenBeats;                                   // not cut by the region's edges: its own length, exactly
      const o = { t, len: Math.max(1 / 64, whole ? len : Math.min(t0 + len, lenBeats) - t), pitch, vel: isFinite(+n.velocity) ? +n.velocity : 100 };
      if (n.noteId != null) o.noteId = String(n.noteId);                             // the piano roll edits a note by its id
      if (typeof n.channel === 'number') o.channel = n.channel;                      // and keeps its channel (MPE member channels)
      if (typeof n.probability === 'number' && isFinite(n.probability)) {
        /* the engine reports a note's chance as 0.0-1.0; the page keeps 0-100 % (a plain note came out as "1%") */
        const pr = n.probability <= 1 ? n.probability * 100 : n.probability;
        o.probability = Math.max(0, Math.min(100, Math.round(pr)));
      }
      const vr = n.vel_range != null ? n.vel_range : n.velRange;
      if (typeof vr === 'number' && isFinite(vr) && vr > 0) {
        o.velRange = Math.max(0, Math.min(127, Math.round(vr)));
      }
      const rv = n.release_velocity != null ? n.release_velocity : n.releaseVelocity;
      if (typeof rv === 'number' && isFinite(rv)) {
        o.releaseVelocity = Math.max(0, Math.min(127, Math.round(rv)));
      }
      out.push(o);
    }
    return out.sort((a, b) => a.t - b.t || a.pitch - b.pitch);
  };
  const noteQ = [];
  let noteBusy = 0;
  /* Answers a promise of the clip's notes once this read is done: the piano roll (js/pianoroll.js) waits for it after an
     edit, to show what the engine now holds. A clip whose notes were read before keeps showing them while it is read again. */
  function loadNotes(c) {
    if (!c || !c.real || c.temp || c.kind !== 'midi' || !HX.mcp.connected || !HX.mcp.tools.includes('midi_note_list')) return Promise.resolve(c && c.notes);
    if (!c.notesLoaded) c.loading = true;
    c.noteErr = null;
    return new Promise((done) => {
      let q = noteQ.find((x) => x.c === c);
      if (!q) { q = { c, waiters: [] }; noteQ.push(q); }
      q.waiters.push(done);
      pumpNotes();
    });
  }
  HX.loadClipNotes = loadNotes;
  /* notes changed in the engine with the region's length the same (the Assistant, a command, an engine undo): read them again,
     quietly (the old notes stay drawn), and at most once per NOTES_AGAIN_MS per clip so a busy session is not asked all the time */
  const NOTES_AGAIN_MS = 4000;
  function rereadNotes(c) {
    if (!c.real || c.temp || c.kind !== 'midi' || c.loading || !HX.mcp.connected || !HX.mcp.tools.includes('midi_note_list')) return;
    if (Date.now() - (c.notesAt || 0) < NOTES_AGAIN_MS || noteQ.some((x) => x.c === c)) return;
    noteQ.push({ c, waiters: [] }); pumpNotes();
  }
  HX.rereadNotes = rereadNotes;
  /* the notes' expression lanes (Pitch Bend, Slide = CC 74, Pressure) are the region's MIDI controllers on their channels */
  async function readExpression(c) {
    const M = HX.prMpeMulti;
    if (!M || !M.applyEngineLists || !HX.mcp.tools.includes('midi_cc_list') || !c.notes || !c.notes.length) return;
    try {
      const r = await HX.mcp.call('midi_cc_list', { region_id: c.id, controllers: [74], include_bend: true, include_pressure: true }, { quiet: true });
      const f = HX.findClip && HX.findClip(c.id);
      const range = HX.pianoRoll && HX.pianoRoll.bendRangeFor && f ? HX.pianoRoll.bendRangeFor(f.track.id) : 48;
      M.applyEngineLists(c.notes, r, range);
    } catch (e) { HX.log('err', 'expression of ' + c.name + ' · ' + e.message); }
  }
  function pumpNotes() {
    while (noteBusy < 2 && noteQ.length) {
      const q = noteQ.shift(), c = q.c;
      noteBusy++;
      HX.mcp.call('midi_note_list', { regionId: c.id }, { quiet: true })
        .then((r) => { c.notes = HX.notesFromEngine(r, c.len); c.notesLoaded = true; c.noteErr = null; c.notesAt = Date.now(); return readExpression(c); })
        .catch((e) => { c.noteErr = e.message; HX.log('err', 'notes of ' + c.name + ' · ' + e.message); })
        .finally(() => { c.loading = false; noteBusy--; markArrangeDirty(); HX.emit('peaks', c.id); HX.emit('midiNotes', c.id); q.waiters.forEach((w) => w(c.notes)); pumpNotes(); });
    }
  }
  function coarseDead(c, ctx) {
    return !c || !!c.temp || c.kind !== 'audio' || !clipExists(c, ctx);
  }
  function shouldYieldCoarse(c, ctx) {
    if (!c) return true;
    const explicitSelected = !!(c._explicitPeaks && S.ui && S.ui.clipId === c.id);
    if (!inArrangeView() && !explicitSelected) return true;
    if (isPlayingNow() && clipPriority(c, ctx) > 1) return true;
    return false;
  }
  function coarseEligible(c, ctx) {
    return !c._coarseActive && !shouldYieldCoarse(c, ctx);
  }
  function requeueCoarse(c, out, at) {
    c.building = false;
    c._explicitPeaks = false;
    if (out && at > 0) { c.peaks = out; markArrangeDirty(); }
    if (clipExists(c, null) && !coarse.includes(c)) coarse.push(c);
  }
  function pumpCoarse() {
    const limit = (isPlayingNow() || !inArrangeView()) ? 1 : 2;
    while (coarseBusy < limit && coarse.length) {
      const c = dequeueBest(coarse, coarseDead, coarseEligible);
      if (!c) break;
      coarseBusy++;
      c._coarseActive = true;
      fillCoarse(c)
        .catch((e) => {
          c._explicitPeaks = false;
          c.loading = false;
          c.peakErr = /-32002/.test(e.message) ? 'the engine is still building this file’s waveform (reload to ask again)' : e.message;
          markArrangeDirty();
          HX.log('err', 'peaks of ' + c.name + ' · ' + e.message);
        })
        .finally(() => {
          c._coarseActive = false;
          coarseBusy--;
          pumpCoarse();
        });
    }
  }
  /* the region's gain and fades (track_get_regions carries neither): region_get_info is the truth */
  async function readGain(c) {
    const info = await HX.mcp.call('region_get_info', { regionId: c.id }, { quiet: true });
    if (!info) return;
    const f = findClipSafe(c.id);
    const rawInfoSource = String(
      info.sourcePath || info.filePath || info.path
      || (info.audio && (info.audio.sourcePath || info.audio.filePath || info.audio.path))
      || info.sourceName
      || (info.audio && (info.audio.sourceName || info.audio.fileName))
      || ''
    ).trim();
    const src = baseName(info.sourceName || (info.audio && (info.audio.sourceName || info.audio.fileName)));   // the audio file the region plays, when the engine says
    if (src) c.source = src;
    else if (!c.source && rawInfoSource) c.source = baseName(rawInfoSource);
    mergeSourcePath(c, rawInfoSource);
    if (info.audio && typeof info.audio.gainDb === 'number') {
      const db = Math.round(info.audio.gainDb * 100) / 100;
      c.gainKnown = true;
      if (db !== c.gainDb) { c.gainDb = db; if (f) HX.emit('param', { trackId: f.track.id, param: 'clipGain', key: c.id }); }
    }
    if (typeof info.fadeInSamples === 'number' && typeof info.fadeOutSamples === 'number') {
      engineFades = true;
      /* a switched-off fade plays as none */
      const fin = info.fadeInActive === false ? 0 : s2b(info.fadeInSamples), fout = info.fadeOutActive === false ? 0 : s2b(info.fadeOutSamples);
      c.fadesKnown = true; c.fadesFromEngine = true; c.envelopeActive = !!info.envelopeActive;
      const memo = readFadeMemo(c.id);
      if (memo) {
        if (!c.fadeInShape && memo.shapeIn) c.fadeInShape = memo.shapeIn;
        if (!c.fadeOutShape && memo.shapeOut) c.fadeOutShape = memo.shapeOut;
      }
      if (info.fadeInShape && !c.fadeInShape) c.fadeInShape = info.fadeInShape;
      if (info.fadeOutShape && !c.fadeOutShape) c.fadeOutShape = info.fadeOutShape;
      if (Math.abs(fin - c.fadeIn) > 1e-9 || Math.abs(fout - c.fadeOut) > 1e-9) {
        c.fadeIn = fin; c.fadeOut = fout; markArrangeDirty();
        if (f) HX.emit('param', { trackId: f.track.id, param: 'regionFades', key: c.id });
      }
    }
    if (typeof info.fx_count === 'number' && info.fx_count !== c.fxCount) {
      c.fxCount = info.fx_count;
      markArrangeDirty();
    }
  }
  HX.readRegionInfo = readGain;
  async function fillCoarse(c) {
    const gen = c._coarseGen || 0;
    const sGen = sessionGen;
    const stale = () => sGen !== sessionGen || (c._coarseGen || 0) !== gen || !clipExists(c, null);
    if (stale()) return;
    if (shouldYieldCoarse(c)) { requeueCoarse(c); return; }
    if (!c.gainKnown) await readInfoOnce(c);
    if (stale()) return;
    if (shouldYieldCoarse(c)) { requeueCoarse(c); return; }
    const sppB = spb() / (c.pres || HX.PEAK_RES), n = c.peaks.length, g = HX.dbToGain(c.gainDb || 0) || 1;
    const CH = Math.floor(PEAK_PAIRS / Math.max(1, c.nch || 2));   // points per request: the engine's cap over all channels
    const out = new Float32Array(n);
    for (let at = 0; at < n; at += CH) {
      if (stale()) return;
      if (shouldYieldCoarse(c)) { requeueCoarse(c, out, at); return; }
      const cnt = Math.min(CH, n - at), s = Math.round(at * sppB);
      if (s >= c.lenS) break;
      let res;
      for (let tries = 0; ; tries++) {
        if (stale()) return;
        if (shouldYieldCoarse(c)) { requeueCoarse(c, out, at); return; }
        try { res = await getPeaks({ region_id: c.id, samples_per_pixel: sppB, start_samples: s, length_samples: Math.min(c.lenS - s, Math.floor(cnt * sppB)) }, 1); break; }
        catch (e) {                         // -32002: the file's peaks are still being built; wait for them (up to ~2 minutes)
          if (!/-32002/.test(e.message) || tries >= 60) throw e;
          if (!c.building) { c.building = true; markArrangeDirty(); }
          await new Promise((r) => setTimeout(r, Math.min(4000, 500 + tries * 250)));
        }
      }
      c.building = false;
      if (stale()) return;
      if (res.channelsInRegion) c.nch = res.channelsInRegion;
      const m = mergeChannels(res, Math.min(cnt, res.npeaks || cnt));
      for (let j = 0; j < m.lo.length; j++) out[at + j] = Math.max(-m.lo[j], m.hi[j]) / g;
      if ((at / CH) % 4 === 3) { c.peaks = out; markArrangeDirty(); }   // show it filling in
    }
    if (stale()) return;
    c.peaks = out; c.loading = false; c.peakErr = null; c._explicitPeaks = false;
    markArrangeDirty(); HX.emit('peaks', c.id);
  }

  /* after loadFromEngine: fetch every region's gain and coarse peaks in the background */
  let keep = null;                          // id → clip of the session before, when it is read again for new tracks
  let inGuardedLoad = 0;
  let preserveLoadActive = false;
  let savedHoldingRecord = null;
  let lastDiscoveredHoldings = [];
  const HOLD_PREFIX = '\u29d7hx-hold:';
  const isHoldingRegion = (item) => {
    if (!item) return false;
    if (HX.timeOps && typeof HX.timeOps.isHoldingRegion === 'function' && HX.timeOps.isHoldingRegion(item)) return true;
    if (typeof item === 'string') return item.startsWith(HOLD_PREFIX);
    if (typeof item === 'object' && typeof item.name === 'string' && item.name.startsWith(HOLD_PREFIX)) return true;
    return false;
  };
  HX.on('session', () => {
    if (!keep) { sessionGen++; P.clear(); coarse.length = 0; infoQ.length = 0; noteQ.length = 0; }
    if (!HX.mcp.connected) { keep = null; return; }
    if (!preserveLoadActive && HX.timeOps && typeof HX.timeOps.resetSessionHoldings === 'function') {
      HX.timeOps.resetSessionHoldings();
    } else if (preserveLoadActive && savedHoldingRecord && S.session) {
      S.session.holdingRegions = Object.assign({}, savedHoldingRecord);
    }
    const discovered = [];
    HX.allTracks().forEach((t) => {
      if (t && Array.isArray(t.clips)) {
        t.clips = t.clips.filter((c) => {
          if (!c) return false;
          if (isHoldingRegion(c)) {
            discovered.push({ id: c.id, trackId: t.id, name: c.name || '' });
            return false;
          }
          return true;
        });
      }
    });
    if (discovered.length && S.session) {
      let maxBeat = 64;
      HX.allTracks().forEach((t) => {
        if (!t || t.isMaster || !Array.isArray(t.clips)) return;
        t.clips.forEach((c) => {
          if (c) maxBeat = Math.max(maxBeat, (c.start || 0) + (c.len || 0));
        });
      });
      S.session.lengthBeats = Math.ceil(maxBeat / 4) * 4 + 16;
      if (Array.isArray(S.session.sections) && S.session.sections.length) {
        const lastSec = S.session.sections[S.session.sections.length - 1];
        if (lastSec && typeof lastSec.start === 'number') {
          lastSec.len = Math.max(0, S.session.lengthBeats - lastSec.start);
        }
      }
      if (typeof HX.buildScenes === 'function') S.scenes = HX.buildScenes(S.session);
    }
    lastDiscoveredHoldings = discovered;
    if (!inGuardedLoad && !preserveLoadActive && discovered.length && HX.timeOps && typeof HX.timeOps.cleanupOnSessionOpen === 'function') {
      HX.timeOps.cleanupOnSessionOpen(discovered).catch(() => {});
    }
    HX.allTracks().forEach((t) => (t && t.clips || []).forEach((c) => {
      const o = keep && keep.get(c.id);
      if (o && (o.sourcePath || o.path)) mergeSourcePath(c, o.sourcePath || o.path);
      if (o && o.reversed) c.reversed = true;
      if (o && o.fadeInShape && !c.fadeInShape) c.fadeInShape = o.fadeInShape;
      if (o && o.fadeOutShape && !c.fadeOutShape) c.fadeOutShape = o.fadeOutShape;
      if (o && o.lenS === c.lenS && o.kind === 'midi' && c.kind === 'midi' && !o.loading && !o.noteErr) { c.notes = o.notes; c.notesAt = o.notesAt; rereadNotes(c); }
      else if (o && o.lenS === c.lenS && o.kind === c.kind && !o.loading && o.peaks) Object.assign(c, { peaks: o.peaks, pres: o.pres, loading: false, gainDb: o.gainDb, gainKnown: o.gainKnown, peakErr: o.peakErr, fx: o.fx, fxCount: o.fxCount, _fxAsked: o._fxAsked });
      else enqueueClip(c);
    }));
    /* re-absorb paired engine loop copies after reloadKeepingHistory() */
    for (const t of HX.allTracks()) {
      if (!t || !t.clips || !t.clips.length) continue;
      const regs = t.clips;
      const absorbed = new Set();
      for (const c of regs) {
        const lm = loopMemo.get(c.id);
        const oldC = keep && keep.get(c.id);
        const wantsLoop = (oldC && oldC.loop && (oldC.loopRepeats || 1) > 1) ? { baseLen: oldC.loopBaseLen || c.len, repeats: oldC.loopRepeats, copyIds: oldC._loopCopyIds || [] } : lm;
        if (!wantsLoop || absorbed.has(c.id)) continue;
        const baseLen = wantsLoop.baseLen || c.len;
        const tolBeats = Math.max(0.05, s2b(64));
        const matched = [];
        for (let i = 1; i < (wantsLoop.repeats || 2); i++) {
          const wantStart = c.start + baseLen * i;
          const knownId = wantsLoop.copyIds && wantsLoop.copyIds[i - 1];
          const hit = regs.find((x) => x.id !== c.id && !absorbed.has(x.id)
            && ((knownId && x.id === knownId)
              || (Math.abs(x.start - wantStart) <= tolBeats && Math.abs(x.len - baseLen) <= tolBeats && (!c.source || !x.source || x.source === c.source))));
          if (!hit) break;
          matched.push(hit.id);
        }
        if (matched.length) {
          matched.forEach((cid) => absorbed.add(cid));
          c.loop = true;
          c.loopBaseLen = baseLen;
          c.loopRepeats = 1 + matched.length;
          c.len = baseLen * c.loopRepeats;
          c._loopCopyIds = matched;
        } else {
          c.loop = false;
          c.loopRepeats = 1;
          loopMemo.delete(c.id);
        }
      }
      if (absorbed.size) t.clips = regs.filter((x) => !absorbed.has(x.id));
    }
    keep = null;
    pumpInfo();
    pumpCoarse();
  });

  function warnMasterFade(startBeat, lenBeats, opts) {
    if (HX.auto && typeof HX.auto.warnIfAfterMasterFadeout === 'function') {
      return HX.auto.warnIfAfterMasterFadeout(startBeat, lenBeats, opts);
    }
    return null;
  }

  /* ── re-read tracks' regions from the engine (after an edit, undo or redo): the engine is the truth ── */
  HX.refreshRegions = async function (trackIds, opts) {
    if (!HX.mcp.connected) return;
    const sr = S.session.sampleRate, bpm = S.session.tempo, sel = S.ui.clipId;
    let selTrack = null, selStart = null;
    const fs = sel && HX.findClip(sel); if (fs) { selTrack = fs.track.id; selStart = fs.clip.start; }
    const skipFadeCheck = !!(opts && (opts.fromEngineOp || opts.fromUndo));
    const prevSongEnd = skipFadeCheck ? 0 : HX.allTracks().reduce((m, trk) => (trk && !trk.isMaster && !trk.isReturn
      ? (trk.clips || []).reduce((m2, c) => Math.max(m2, (c.start || 0) + (c.len || 0)), m)
      : m), 0);
    let newMinStart = Infinity, newMaxEnd = -Infinity;
    const gone = [];                       // regions no longer there (a split's source): new ones at the same edge keep its fades
    for (const id of new Set(trackIds || [])) {
      const t = HX.track(id); if (!t || !t.real) continue;
      let rg; try { rg = await HX.mcp.trackRegions(id); } catch (e) { continue; }
      const rgList = ((rg && rg.regions) || []).filter((g) => g && !isHoldingRegion(g));
      const old = new Map(t.clips.map((c) => [c.id, c]));
      const ids = new Set(rgList.map((g) => g.regionId));
      const trackGone = t.clips.filter((c) => !ids.has(c.id));
      gone.push(...t.clips.filter((c) => c.real && c.pos != null && !ids.has(c.id)));

      /* Reconcile paired loop copies against primary looped clips / loopMemo so Loop Clip retains N× visual span */
      const absorbedLoopCopies = new Set();
      const loopMetaByPrimary = new Map();
      const tolBeats = Math.max(0.05, s2b(64));
      for (const g of rgList) {
        const o = old.get(g.regionId);
        const lm = loopMemo.get(g.regionId);
        const hasLoop = (o && o.loop && (o.loopRepeats || 1) > 1) || (lm && (lm.repeats || 1) > 1);
        if (!hasLoop) continue;
        const primStart = g.startSample / spb();
        const primLen = Math.max(1 / 64, g.lengthSamples / spb());
        const baseLen = (o && o.loopBaseLen) || (lm && lm.baseLen) || primLen;
        const targetRepeats = (o && o.loop && o.loopRepeats) || (lm && lm.repeats) || 2;
        const knownIds = (o && o._loopCopyIds) || (lm && lm.copyIds) || [];
        const src = baseName(g.sourceName) || (o && o.source) || (lm && lm.source) || '';
        const matchedIds = [];
        for (let i = 1; i < targetRepeats; i++) {
          const wantStart = primStart + baseLen * i;
          const knownId = knownIds[i - 1];
          const copyG = rgList.find((x) => x.regionId !== g.regionId && !absorbedLoopCopies.has(x.regionId)
            && ((knownId && x.regionId === knownId)
              || (Math.abs(x.startSample / spb() - wantStart) <= tolBeats
                && Math.abs(Math.max(1 / 64, x.lengthSamples / spb()) - baseLen) <= tolBeats
                && (!src || !x.sourceName || baseName(x.sourceName) === src))));
          if (!copyG) break;
          matchedIds.push(copyG.regionId);
        }
        if (matchedIds.length) {
          matchedIds.forEach((cid) => absorbedLoopCopies.add(cid));
          loopMetaByPrimary.set(g.regionId, {
            baseLen,
            repeats: 1 + matchedIds.length,
            len: baseLen * (1 + matchedIds.length),
            copyIds: matchedIds,
          });
          loopMemo.set(g.regionId, {
            trackId: id,
            baseLen,
            baseLenS: b2s(baseLen),
            repeats: 1 + matchedIds.length,
            source: src,
            copyIds: matchedIds,
          });
        } else {
          loopMemo.delete(g.regionId);
          if (o) { o.loop = false; o.loopRepeats = 1; delete o._loopCopyIds; }
        }
      }

      const pendingRev = revPendingByTrack.get(id);
      t.clips = rgList.filter((g) => !absorbedLoopCopies.has(g.regionId)).map((g) => {
        const o = old.get(g.regionId), n = HX.regionToClip(g, sr, bpm);
        const lmInfo = loopMetaByPrimary.get(g.regionId);
        if (o && o.kind === n.kind) {
          const prevEnd = (o.start || 0) + (o.len || 0);
          /* a move keeps the content; a trim changes the length (and a front trim the start in the source) */
          const content = o.lenS !== g.lengthSamples || !!o.offS;
          if (o.warped !== n.warped || o.warpEngine !== n.warpEngine || o.followTempo !== n.followTempo) o.warpRead = false;
          if (n.fadeInShape && !o.fadeInShape) o.fadeInShape = n.fadeInShape;
          if (n.fadeOutShape && !o.fadeOutShape) o.fadeOutShape = n.fadeOutShape;
          if (revIdMap.has(g.regionId)) o.reversed = !!revIdMap.get(g.regionId);
          Object.assign(o, {
            name: n.name, start: n.start, len: lmInfo ? lmInfo.len : n.len, muted: n.muted, pos: n.pos, lenS: n.lenS,
            warped: n.warped, warpEngine: n.warpEngine, followTempo: n.followTempo,
          }, n.source ? { source: n.source } : {});
          mergeSourcePath(o, n.sourcePath || n.path);
          if (lmInfo) {
            o.loop = true; o.loopBaseLen = lmInfo.baseLen; o.loopRepeats = lmInfo.repeats; o._loopCopyIds = lmInfo.copyIds;
          } else if (o.loop) {
            o.loop = false; o.loopRepeats = 1; delete o._loopCopyIds;
          }
          if (content) { o.offS = 0; P.drop(o.id); if (o.kind === 'audio') { o.peaks = n.peaks; o.pres = n.pres; o.loading = true; enqueueClip(o); } else loadNotes(o); }
          else rereadNotes(o);                                                            // another client's note edits show up too (at most every few seconds; audio is skipped)
          if (!skipFadeCheck && (o.start + o.len) > Math.max(prevEnd, prevSongEnd) + 1e-4) {
            newMinStart = Math.min(newMinStart, o.start);
            newMaxEnd = Math.max(newMaxEnd, o.start + o.len);
          }
          return o;
        }
        /* reversed replacement region lineage: carry reversed flag, fade shapes, pitch/detune when engine swaps regionId */
        if (n.kind === 'audio') {
          let revHit = gone.find((gc) => gc._revPending && gc._revPending.until >= Date.now()
            && Math.abs((gc.pos || 0) - n.pos) <= 4 && Math.abs((gc.lenS || 0) - n.lenS) <= 4);
          if (!revHit && pendingRev && pendingRev.ts + 15000 >= Date.now() && (!pendingRev.newId || pendingRev.newId === n.id)) {
            revHit = gone.find((gc) => gc.id === pendingRev.prevId || (Math.abs((gc.pos || 0) - n.pos) <= 4 && Math.abs((gc.lenS || 0) - n.lenS) <= 4));
          }
          if (revIdMap.has(n.id)) {
            n.reversed = !!revIdMap.get(n.id);
          } else if (revHit) {
            const revVal = revHit._revPending ? !!revHit._revPending.target : !!pendingRev.targetReversed;
            n.reversed = revVal;
            revIdMap.set(n.id, revVal);
            if (!n.fadeInShape && revHit.fadeInShape) n.fadeInShape = revHit.fadeInShape;
            if (!n.fadeOutShape && revHit.fadeOutShape) n.fadeOutShape = revHit.fadeOutShape;
            if (typeof revHit.pitch === 'number') n.pitch = revHit.pitch;
            if (typeof revHit.detune === 'number') n.detune = revHit.detune;
            if (revHit.fadesKnown && !n.fadesKnown) { n.fadeIn = revHit.fadeIn; n.fadeOut = revHit.fadeOut; n.fadesKnown = true; }
            if (n.fadeInShape || n.fadeOutShape) rememberFades(n);
          }
        }
        if (lmInfo) {
          n.loop = true; n.loopBaseLen = lmInfo.baseLen; n.loopRepeats = lmInfo.repeats; n.len = lmInfo.len; n._loopCopyIds = lmInfo.copyIds;
        }
        if (!n.fadesKnown && n.kind === 'audio') {      // a split: the left part keeps the fade-in, the right the fade-out
          const a = gone.find((c) => c.pos === n.pos), b = gone.find((c) => c.pos + c.lenS === n.pos + n.lenS);
          if (a || b) {
            /* a region that came without fade lengths gives 0, never NaN (the same guard as a trim's) */
            if (a) { n.fadeIn = Math.min(Number(a.fadeIn) || 0, Number(n.len) || 0); if (a.fadeInShape && !n.fadeInShape) n.fadeInShape = a.fadeInShape; }
            if (b) { n.fadeOut = Math.min(Number(b.fadeOut) || 0, Number(n.len) || 0); if (b.fadeOutShape && !n.fadeOutShape) n.fadeOutShape = b.fadeOutShape; }
            n.fadesKnown = true; rememberFades(n);
          }
        } else if (n.fadeInShape || n.fadeOutShape) {
          rememberFades(n);
        }
        if (!skipFadeCheck) {
          const fromSplit = trackGone.some((gc) => n.start >= (gc.start || 0) - 1e-4 && (n.start + n.len) <= (gc.start || 0) + (gc.len || 0) + 1e-4);
          if (!fromSplit || (n.start + n.len) > prevSongEnd + 1e-4) {
            newMinStart = Math.min(newMinStart, n.start);
            newMaxEnd = Math.max(newMaxEnd, n.start + n.len);
          }
        }
        P.drop(n.id); enqueueClip(n);
        return n;
      });
      if (HX.liveEngine && HX.liveEngine.colourClips) HX.liveEngine.colourClips(t.clips, gone);
      if (pendingRev && pendingRev.ts + 15000 >= Date.now()) revPendingByTrack.delete(id);
    }
    /* gains: an undo or redo may have changed them (and a split's halves carry the gain of the region they came from) */
    for (const id of new Set(trackIds || [])) { const t = HX.track(id); if (t) for (const c of t.clips) if (c.real && c.kind === 'audio') await readGain(c).catch(() => {}); }
    /* the selected region may have a new id (split, a move to another track, undo): keep the one at its place */
    if (sel && !HX.findClip(sel) && selTrack) {
      const t = HX.track(selTrack);
      const c = t && (t.clips.find((c) => selStart >= c.start - 1e-6 && selStart < c.start + c.len) || t.clips[0]);
      S.ui.clipId = c ? c.id : null;
      HX.emit('select');
    }
    pumpInfo();
    pumpCoarse();
    const last = HX.allTracks().reduce((m, t) => ((t && t.clips) || []).reduce((m2, c) => (isHoldingRegion(c) ? m2 : Math.max(m2, c.start + c.len)), m), 0);
    if (last + 8 > S.session.lengthBeats) S.session.lengthBeats = Math.ceil(last / 4) * 4 + 16;
    if (HX.arrange) HX.arrange.dirty = true;
    HX.emit('regions', trackIds);
    if (!skipFadeCheck && Number.isFinite(newMinStart) && newMaxEnd > newMinStart) {
      warnMasterFade(newMinStart, newMaxEnd - newMinStart);
    }
  };

  /* ── the region ops ──
     get(op) → the value now; apply(op, v) → set it locally (both directions); call(op, v) → { tool, args } for the
     engine; undo → the engine's name for the step (checked when undoing, so a step someone else made is never
     undone in its place). */
  const findC = (id) => { const f = HX.findClip(id); return f ? f.clip : null; };
  const snap = (c) => Object.assign({}, c);
  const H = (HX.opHandlers = HX.opHandlers || {});
  H.regionMove = {
    undo: 'move region',
    get: (op) => { const f = HX.findClip(op.key); return f && { trackId: f.track.id, start: f.clip.start }; },
    apply(op, v) {
      const f = HX.findClip(op.key); if (!f || !v) return;
      /* A start that is not a number would leave the clip with no position (it vanishes from the timeline and the
         engine is sent a bad sample), and a track that is gone used to stop the move half done: the start already
         changed, the clip still on the old track, and the timeline not redrawn. Check both before changing anything. */
      const nextStart = Number(v.start);
      if (!Number.isFinite(nextStart)) return;
      const toTrack = v.trackId && v.trackId !== f.track.id ? HX.track(v.trackId) : null;
      if (v.trackId && v.trackId !== f.track.id && !toTrack) return;
      const prevTrackId = f.track.id;
      const prevStart = f.clip.start;
      f.clip.start = Math.max(0, nextStart);
      f.clip.pos = Math.round(f.clip.start * spb());
      if (toTrack) { f.track.clips.splice(f.track.clips.indexOf(f.clip), 1); toTrack.clips.push(f.clip); }
      if (HX.arrange) HX.arrange.dirty = true;
      if (!HX.dragging && HX.emit && (v.trackId !== prevTrackId || Math.abs(f.clip.start - prevStart) > 1e-6)) {
        const refStart = (op.before && typeof op.before.start === 'number') ? op.before.start : prevStart;
        const refTrack = (op.before && op.before.trackId) || prevTrackId;
        HX.emit('clip-moved', {
          clipId: op.key,
          trackId: v.trackId || prevTrackId,
          fromTrackId: refTrack,
          start: f.clip.start,
          beforeStart: refStart,
          deltaBeats: f.clip.start - refStart,
          len: f.clip.len || 0,
          isCopy: false,
        });
      }
    },
    call: (op, v) => ({ tool: 'region_move_to_sample', args: Object.assign({ regionId: op.key, sample: b2s(v.start) }, op.before && v.trackId !== op.before.trackId ? { trackId: v.trackId } : {}) }),
    tracks: (op) => [op.trackId, op.before && op.before.trackId, op.after && op.after.trackId],
  };
  H.regionTrim = {
    undo: 'resize region',
    get: (op) => { const c = findC(op.key); return c && { start: c.start, len: c.len }; },
    apply(op, v) {
      const c = findC(op.key); if (!c || !v) return;
      /* a clip always keeps a real start and some length: a trim to nothing (or to values that are not numbers) is
         ignored, so no clip is left on the timeline that cannot be seen, clicked or deleted */
      if (!Number.isFinite(Number(v.start)) || !Number.isFinite(Number(v.len)) || !(v.len > 0)) return;
      const d = v.start - c.start;
      c.offS = (c.offS || 0) + d * spb();
      if (!c.real) c.offs = (c.offs || 0) + d;
      c.start = v.start; c.len = v.len;
      c.pos = Math.round(v.start * spb());
      c.lenS = Math.round(v.len * spb());
      /* a clip made without fade lengths (a placeholder, a recording in progress) has none: 0, never NaN */
      c.fadeIn = Math.min(c.fadeIn || 0, c.len / 2); c.fadeOut = Math.min(c.fadeOut || 0, c.len / 2);
      if (HX.arrange) HX.arrange.dirty = true;
    },
    call: (op, v) => ({ tool: 'region_resize_samples', args: { regionId: op.key, startSample: b2s(v.start), endSample: b2s(v.start + v.len) } }),
  };
  /* Shift+Drag Audio Clip Edge Time-Stretch via Engine region_set_warp (non-destructive warp anchors) */
  H.regionStretch = {
    undo: 'stretch region',
    get: (op) => {
      const c = findC(op.key);
      return c && { start: c.start, len: c.len, stretchFactor: c.stretchFactor || 1, warped: !!c.warped };
    },
    apply(op, v) {
      const c = findC(op.key); if (!c || !v) return;
      c.start = Math.max(0, Number(v.start) || 0);
      c.len = Math.max(1 / 16, Number(v.len) || c.len);
      c.pos = Math.round(c.start * spb());
      c.lenS = Math.round(c.len * spb());
      c.stretchFactor = Number(v.stretchFactor) || 1;
      c.warped = v.warped !== undefined ? !!v.warped : Math.abs(c.stretchFactor - 1) > 1e-4;
      c.fadeIn = Math.min(c.fadeIn || 0, c.len / 2);
      c.fadeOut = Math.min(c.fadeOut || 0, c.len / 2);
      if (HX.arrange) HX.arrange.dirty = true;
    },
    call: (op, v) => {
      const c = findC(op.key);
      const bpm = (S.session && S.session.tempo) || 120;
      const b2sec = (b) => (HX.beatsToSec ? HX.beatsToSec(b) : (Number(b) || 0) * (60 / bpm));
      const baseLen = (v && v.origLen) || (op.before && op.before.len) || (c && c.len) || 4;
      const srcOff = (c && typeof c.offS === 'number' && c.offS > 0)
        ? (c.offS / ((S.session && S.session.sampleRate) || 48000))
        : (c && typeof c.offs === 'number' && c.offs > 0 ? b2sec(c.offs) : 0);
      const startSec = b2sec(v.start);
      const newDurSec = Math.max(0.01, b2sec(v.len));
      const srcDurSec = Math.max(0.01, b2sec(baseLen));
      const mode = (c && c.warpMode)
        || (HX.warpctl && c && c.abletonWarpMode && HX.warpctl.engineMode && HX.warpctl.engineMode(c.abletonWarpMode))
        || 'smooth';
      return {
        tool: 'region_set_warp',
        args: {
          region_id: op.key,
          anchors: [
            { source_time: srcOff, timeline_time: startSec },
            { source_time: srcOff + srcDurSec, timeline_time: startSec + newDurSec },
          ],
          semitones: (c && c.pitch) || 0,
          cents: (c && c.detune) || 0,
          mode,
        },
      };
    },
    /* The engine: a warp keeps the clip's length, so the clip is moved, warped and then given its new length. The audio
       between the clip's edges is what is stretched, on top of the warp it has already. */
    async send(op, v) {
      if (!v) return null;
      if (!HX.mcp.connected) { const d = H.regionStretch.call(op, v); HX.log('mock', d.tool + ' ' + JSON.stringify(d.args)); return null; }
      const id = op.key, g = await HX.mcp.call('region_get_info', { regionId: id }, { quiet: true });
      const w = await HX.mcp.call('region_get_warp', { region_id: id }, { quiet: true });
      if (w.followTempo) throw new Error('this clip follows the tempo of the song: switch that off first');
      const from = g.startSample, len = g.lengthSamples, off = g.sourceStartSamples || 0, start = b2s(v.start), want = b2s(v.start + v.len) - start;
      if (want > len && g.sourceFileLengthSamples && off + want > g.sourceFileLengthSamples) {
        const most = Math.floor(Math.max(len, g.sourceFileLengthSamples - off) / spb() * 100) / 100;
        throw new Error('a clip cannot be longer than its audio file: here at most ' + most + ' beats');
      }
      const marks = (w.warped && w.anchors ? w.anchors : []).map((a) => [a.source_sample, a.timeline_sample]).sort((a, b) => a[1] - b[1]);
      const heard = (t) => {
        if (!marks.length) return off + t - from;
        const last = marks[marks.length - 1];
        if (t <= marks[0][1]) return marks[0][0] - (marks[0][1] - t);
        if (t >= last[1]) return last[0] + t - last[1];
        const i = marks.findIndex((m) => m[1] >= t), a = marks[i - 1], b = marks[i];
        return a[0] + (b[0] - a[0]) * (t - a[1]) / (b[1] - a[1]);
      };
      const all = [[heard(from), from]].concat(marks.filter((m) => m[1] > from && m[1] < from + len), [[heard(from + len), from + len]]);
      const c = findC(id), warp = w.warped ? { semitones: w.semitones || 0, cents: w.cents || 0, mode: w.mode } : { semitones: (c && c.pitch) || 0, cents: (c && c.detune) || 0, mode: (c && c.warpMode) || 'smooth' };
      if (w.warped && w.formants != null && w.formants !== 100) warp.formants = w.formants;
      return wholeOrNothing(op, async () => {
        if (start !== from) await stepCall(op, 'region_move_to_sample', { regionId: id, sample: start });
        const r = await stepCall(op, 'region_set_warp', Object.assign({
          region_id: id,
          anchors: all.map((m) => ({ source_sample: Math.max(0, Math.round(m[0])), timeline_sample: Math.round(start + (m[1] - from) * want / len) })),
        }, warp));
        if (want !== len) await stepCall(op, 'region_resize_samples', { regionId: (r && r.regionId) || id, startSample: start, endSample: start + want });
        return r;
      });
    },
  };
  if (!H.regionSlip) {
    H.regionSlip = {
      undo: 'slip region',
      get: (op) => { const c = findC(op.key); return (c && c.slipSamples) || 0; },
      apply(op, v) {
        const c = findC(op.key); if (!c) return;
        const prev = c.slipSamples || 0;
        const next = Math.round(Number(v) || 0);
        const deltaS = next - prev;
        c.slipSamples = next;
        c.offS = Math.max(0, (c.offS || 0) + deltaS);
        c.offs = Math.max(0, (c.offs || 0) + deltaS / spb());
        if (HX.arrange) HX.arrange.dirty = true;
      },
      call: (op, v) => ({
        tool: 'region_slip',
        args: {
          region_id: op.key,
          delta_samples: Math.round((v || 0) - (v === op.after ? (op.before || 0) : (op.after || 0))),
        },
      }),
    };
  }
  H.regionSplit = {
    undo: 'split region',
    /* before = the whole clip (a copy), after = the beat to split at */
    get: (op) => snap(findC(op.key)),
    apply(op, v) {
      const t = HX.track(op.trackId); if (!t) return;
      if (typeof v === 'number') {
        const i = t.clips.findIndex((c) => c.id === op.key); if (i < 0) return;
        const c = t.clips[i], at = v - c.start;
        /* a split at or outside the clip's edges makes no second piece: leave the clip whole (it used to leave a
           piece with no length, or a negative one, beside the clip) */
        if (!Number.isFinite(at) || at <= 1e-9 || at >= c.len - 1e-9) return;
        const a = Object.assign(snap(c), { id: c.id + '.1', name: c.name + '.1', len: at, fadeOut: Math.min(c.fadeOut || 0, at / 2), lenS: Math.round(at * spb()) });
        const b = Object.assign(snap(c), { id: c.id + '.2', name: c.name + '.2', start: v, len: c.len - at, offs: (c.offs || 0) + at, offS: (c.offS || 0) + at * spb(), fadeIn: Math.min(c.fadeIn || 0, (c.len - at) / 2), pos: c.pos + Math.round(at * spb()), lenS: c.lenS - Math.round(at * spb()) });
        if (c.real) { a.fadeOut = b.fadeIn = Math.min(64 / spb(), a.len, b.len); }   // the engine gives the cut its default fades
        if (c.peaks && c.real) { const k = Math.round(at * (c.pres || HX.PEAK_RES)); a.peaks = c.peaks.subarray(0, k); b.peaks = c.peaks.subarray(k); b.offS = 0; a.temp = b.temp = true; } // until the engine's two regions are read
        t.clips.splice(i, 1, a, b);
        if (S.ui.clipId === c.id) S.ui.clipId = a.id;
      } else if (v && v.id) {
        t.clips = t.clips.filter((c) => c.id !== v.id + '.1' && c.id !== v.id + '.2');
        t.clips.push(snap(v)); t.clips.sort((a, b) => a.start - b.start);
      }
    },
    call: (op, v) => (typeof v === 'number' ? { tool: 'region_split', args: { regionId: op.key, sample: b2s(v) } } : null),
  };
  H.regionFades = {
    undo: 'set region fades',
    get: (op) => { const c = findC(op.key); return c && { fin: c.fadeIn, fout: c.fadeOut, shapeIn: c.fadeInShape, shapeOut: c.fadeOutShape }; },
    apply(op, v) {
      const c = findC(op.key); if (!c || !v) return;
      c.fadeIn = v.fin; c.fadeOut = v.fout;
      if (v.shapeIn !== undefined) c.fadeInShape = v.shapeIn;
      if (v.shapeOut !== undefined) c.fadeOutShape = v.shapeOut;
      c.fadesKnown = true; rememberFades(c);
      if (HX.arrange) HX.arrange.dirty = true;
    },
    call: (op, v) => {
      const args = { region_id: op.key, fade_in_samples: b2s(v.fin), fade_out_samples: b2s(v.fout) };
      if (v.shapeIn) args.shape_in = v.shapeIn;
      if (v.shapeOut) args.shape_out = v.shapeOut;
      return { tool: 'region_set_fades', args };
    },
  };
  H.regionEnvelope = {
    undo: 'set region envelope',                     /* the engine's own step name (region_set_envelope) */
    get: (op) => { const c = findC(op.key); return c && HX.envelope ? { points: HX.envelope.getPoints(c), shape: c.envelopeShape || 's_curve' } : null; },
    apply(op, v) { const c = findC(op.key); if (!c || !v || !v.points) return; c.envelope = v.points.map((p) => ({ t: p.t, db: p.db })); c.envelopeShape = v.shape || 's_curve'; c.envelopeActive = c.envelope.some((p) => Math.abs(p.db) > 1e-6); if (HX.envelope) HX.envelope.remember(c); },
    call: (op, v) => ({ tool: 'region_set_envelope', args: { region_id: op.key, points: (v && v.enginePoints) || (HX.envelope && v && v.points ? HX.envelope.toEnginePoints(v.points, v.shape) : []) } }),
  };
  H.regionMute = {
    undo: (op, v) => (v ? 'mute region' : 'unmute region'),
    get: (op) => { const c = findC(op.key); return c && !!c.muted; },
    apply(op, v) { const c = findC(op.key); if (c) c.muted = !!v; },
    call: (op, v) => ({ tool: 'region_mute', args: { region_id: op.key, muted: !!v } }),
  };
  H.regionRemove = {
    undo: 'remove region',
    /* before = { clip, index }, after = null */
    get: (op) => { const f = HX.findClip(op.key); return f && { clip: snap(f.clip), index: f.track.clips.indexOf(f.clip) }; },
    apply(op, v) {
      const t = HX.track(op.trackId); if (!t) return;
      if (v && v.clip) { if (!t.clips.some((c) => c.id === v.clip.id)) t.clips.splice(Math.min(v.index, t.clips.length), 0, snap(v.clip)); }
      else { t.clips = t.clips.filter((c) => c.id !== op.key); if (S.ui.clipId === op.key) S.ui.clipId = null; }
    },
    call: (op, v) => (v ? null : { tool: 'region_remove', args: { region_id: op.key } }),
  };
  H.regionDuplicate = {
    undo: 'copy region',
    /* before = null, after = { id, start, len, clip } */
    get: () => null,
    apply(op, v) {
      const t = HX.track(op.trackId); if (!t) return;
      if (v && v.id) {
        if (!t.clips.some((c) => c.id === v.id)) {
          const src = t.clips.find((c) => c.id === op.key) || v.clip;
          if (!src) return;
          const copy = Object.assign(snap(src), {
            id: v.id,
            start: v.start,
            len: v.len != null ? v.len : src.len,
          });
          if (src.pos != null) copy.pos = b2s(v.start);
          if (Array.isArray(src.notes)) copy.notes = src.notes.map((n) => Object.assign({}, n));
          if (src.peaks && typeof src.peaks.slice === 'function') copy.peaks = src.peaks.slice();
          t.clips.push(copy);
          t.clips.sort((a, b) => a.start - b.start);
          const end = copy.start + copy.len;
          if (S.session && end + 8 > S.session.lengthBeats) S.session.lengthBeats = Math.ceil(end / 4) * 4 + 16;
        }
        S.ui.clipId = v.id;
        HX.emit('select');
        if (HX.emit) {
          const srcClip = t.clips.find((c) => c.id === op.key) || v.clip;
          const refStart = srcClip ? srcClip.start : 0;
          HX.emit('clip-moved', {
            clipId: v.id,
            sourceClipId: op.key,
            trackId: t.id,
            fromTrackId: op.trackId || t.id,
            start: v.start,
            beforeStart: refStart,
            deltaBeats: v.start - refStart,
            len: v.len != null ? v.len : (srcClip ? srcClip.len : 0),
            isCopy: true,
          });
        }
      } else if (op.after && op.after.id) {
        t.clips = t.clips.filter((c) => c.id !== op.after.id);
        if (S.ui.clipId === op.after.id) S.ui.clipId = t.clips.some((c) => c.id === op.key) ? op.key : null;
        HX.emit('select');
      }
      if (HX.arrange) HX.arrange.dirty = true;
    },
    call: (op, v) => (v && v.id ? { tool: 'region_copy_to_sample', args: { regionId: op.key, trackId: op.trackId, sample: b2s(v.start) } } : null),
  };
  H.regionConsolidate = {
    undo: 'consolidate',
    /* before = { clips: [...], clipId }, after = { id, start, end, name, kind, mode } */
    get: (op) => op.before,
    apply(op, v) {
      const t = HX.track(op.trackId); if (!t || !v) return;
      if (typeof v.start === 'number' && typeof v.end === 'number') {
        const dropIds = new Set(((op.before && op.before.clips) || []).map((c) => c.id));
        const srcClips = t.clips.filter((c) => dropIds.has(c.id));
        t.clips = t.clips.filter((c) => !dropIds.has(c.id) && c.id !== v.id);
        const len = Math.max(1 / 64, v.end - v.start);
        const merged = {
          id: v.id,
          name: v.name,
          start: v.start,
          len,
          gainDb: 0,
          kind: v.kind || (t.kind === 'midi' ? 'midi' : 'audio'),
          seed: HX.hash ? HX.hash(v.id) : 1,
          fadeIn: 0,
          fadeOut: 0,
          muted: false,
          consolidated: true,
        };
        if (merged.kind === 'midi') {
          const notes = [];
          srcClips.forEach((sc) => {
            const off = sc.start - v.start;
            (sc.notes || []).forEach((n) => {
              const ns = (n.start != null ? n.start : (n.b || 0)) + off;
              if (ns >= -1e-6 && ns < len) notes.push(Object.assign({}, n, { start: Math.max(0, ns) }));
            });
          });
          merged.notes = notes;
          merged.notesLoaded = true;
        } else if (srcClips[0] && srcClips[0].peaks) {
          merged.peaks = srcClips[0].peaks.slice ? srcClips[0].peaks.slice() : srcClips[0].peaks;
        }
        t.clips.push(merged);
        t.clips.sort((a, b) => a.start - b.start);
        S.ui.clipId = merged.id;
        HX.emit('select');
      } else if (Array.isArray(v.clips)) {
        const remId = op.after && op.after.id;
        if (remId) t.clips = t.clips.filter((c) => c.id !== remId);
        v.clips.forEach((c) => {
          if (!t.clips.some((x) => x.id === c.id)) t.clips.push(snap(c));
        });
        t.clips.sort((a, b) => a.start - b.start);
        S.ui.clipId = v.clipId || (v.clips[0] && v.clips[0].id) || null;
        HX.emit('select');
      }
      if (HX.arrange) HX.arrange.dirty = true;
    },
    call: (op, v) => (v && typeof v.start === 'number' && typeof v.end === 'number'
      ? { tool: 'region_consolidate', args: { track_id: op.trackId, start: b2s(v.start), end: b2s(v.end), mode: v.mode || 'render', name: v.name } }
      : null),
  };
  const EPS = 1e-6;
  let pasteSeq = 0, carveSeq = 0;
  function cloneClip(c) {
    const copy = Object.assign({}, c);
    if (Array.isArray(c.notes)) copy.notes = c.notes.map((n) => Object.assign({}, n));
    if (Array.isArray(c.fx)) copy.fx = c.fx.map((fx) => Object.assign({}, fx, { params: (fx.params || []).map((p) => Object.assign({}, p)) }));
    if (Array.isArray(c.envelope)) copy.envelope = c.envelope.map((p) => Object.assign({}, p));
    if (c.peaks && typeof c.peaks.slice === 'function') copy.peaks = c.peaks.slice();
    return copy;
  }
  function sliceClipToRange(c, a, b, idSuffix) {
    const cStart = c.start, cEnd = c.start + c.len;
    const s = Math.max(cStart, a), e = Math.min(cEnd, b);
    const newLen = e - s;
    if (newLen <= EPS) return null;
    const delta = s - cStart;
    const trimmedL = delta > EPS;
    const trimmedR = e < cEnd - EPS;
    const out = cloneClip(c);
    if (idSuffix && (trimmedL || trimmedR)) out.id = String(c.id).replace(/\.s\d+$/, '') + idSuffix;
    out.start = s;
    out.len = newLen;
    if (trimmedL) {
      out.offs = (c.offs || 0) + delta;
      out.offS = (c.offS || 0) + delta * spb();
      if (c.pos != null) out.pos = c.pos + Math.round(delta * spb());
    }
    if (c.lenS != null) out.lenS = Math.round(newLen * spb());
    out.fadeIn = trimmedL ? 0 : Math.min(c.fadeIn || 0, newLen / 2);
    out.fadeOut = trimmedR ? 0 : Math.min(c.fadeOut || 0, newLen / 2);
    if (c.peaks && (trimmedL || trimmedR)) {
      const res = c.pres || HX.PEAK_RES || 48;
      const k0 = HX.clamp(Math.round(delta * res), 0, c.peaks.length);
      const k1 = HX.clamp(Math.round((delta + newLen) * res), k0, c.peaks.length);
      if (k1 > k0) {
        out.peaks = c.peaks.subarray ? c.peaks.subarray(k0, k1) : c.peaks.slice(k0, k1);
        out.offS = 0;
      }
    }
    if (Array.isArray(c.notes) && (trimmedL || trimmedR)) {
      const nKey = c.notes.length && c.notes[0].s !== undefined ? 's' : (c.notes.length && c.notes[0].t !== undefined ? 't' : 'start');
      const dKey = c.notes.length && c.notes[0].d !== undefined ? 'd' : 'len';
      out.notes = c.notes.reduce((acc, n) => {
        const ns = Number(n[nKey] || 0), nd = Number(n[dKey] || 0), ne = ns + nd;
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
  function buildCarvedTrackClips(track, a, b) {
    const next = [];
    const actions = [];
    let changed = false;
    for (const c of (track.clips || [])) {
      const cStart = c.start, cEnd = c.start + c.len;
      if (cEnd <= a + EPS || cStart >= b - EPS) {
        next.push(cloneClip(c));
        continue;
      }
      changed = true;
      const hasLeft = cStart < a - EPS;
      const hasRight = cEnd > b + EPS;
      if (!hasLeft && !hasRight) {
        actions.push({ kind: 'remove', clipId: c.id, real: !!c.real, start: cStart, end: cEnd });
      } else if (hasLeft && !hasRight) {
        const left = sliceClipToRange(c, cStart, a, '');
        if (left) { left.id = c.id; next.push(left); }
        actions.push({ kind: 'trimR', clipId: c.id, real: !!c.real, start: cStart, end: cEnd });
      } else if (!hasLeft && hasRight) {
        const right = sliceClipToRange(c, b, cEnd, '');
        if (right) { right.id = c.id; next.push(right); }
        actions.push({ kind: 'trimL', clipId: c.id, real: !!c.real, start: cStart, end: cEnd });
      } else {
        const left = sliceClipToRange(c, cStart, a, '');
        const right = sliceClipToRange(c, b, cEnd, '.s' + (++carveSeq));
        if (left) { left.id = c.id; next.push(left); }
        if (right) next.push(right);
        actions.push({ kind: 'split', clipId: c.id, real: !!c.real, start: cStart, end: cEnd });
      }
    }
    next.sort((x, y) => x.start - y.start);
    return { changed, clips: next, actions };
  }
  async function findRegionAtSample(trackId, targetSample, excludeIds) {
    try {
      const r = await HX.mcp.call('track_get_regions', { id: trackId });
      const list = (r && (r.regions || r)) || [];
      let best = null, bestDist = Infinity;
      for (const g of list) {
        const id = g && (g.regionId || g.id);
        if (!id || (excludeIds && excludeIds.has(id))) continue;
        const pos = Number(g.startSample != null ? g.startSample : g.positionSamples != null ? g.positionSamples : g.position || 0);
        const d = Math.abs(pos - targetSample);
        if (d < bestDist) { bestDist = d; best = id; }
      }
      return best;
    } catch (_) { return null; }
  }
  /* an op that makes more than one engine step (a paste that carves the clips under it, a range carve, a loop unrolled)
     records each step's name on the op as it goes (op.engineSteps); HX.engineUndo then takes back (or redoes) every
     one of them, each checked against its own name, so the whole edit is one undo */
  const STEP_NAME = { region_copy_to_sample: 'copy region', region_resize_samples: 'resize region', region_move_to_sample: 'move region', region_split: 'split region', region_set_fades: 'set region fades', region_remove: 'remove region', region_set_warp: 'warp region', cue_capture_to_arrangement: 'capture cue to arrangement' };
  async function stepCall(op, tool, args) {
    const r = await HX.mcp.call(tool, args);
    if (op) (op.engineSteps = op.engineSteps || []).push(STEP_NAME[tool] || null);
    return r;
  }
  /* an edit of several steps that is refused half way leaves nothing behind */
  async function wholeOrNothing(op, run) {
    op.engineSteps = [];
    try { return await run(); } catch (e) {
      const n = op.engineSteps.length;
      if (n) await HX.mcp.call('session_undo', { count: n }).catch(() => {});
      op.engineSteps = [];
      throw e;
    }
  }
  /* A clip that is no longer in the arrangement (it was cut, or split after it was copied) cannot be copied by the
     engine's clip tools, but it is still there: it goes over an empty Session slot, which is emptied again. The slot is
     no undo step; the clip that lands in the arrangement is one. */
  async function copyRemoved(op, args) {
    const track_id = String(args.trackId || op.trackId), r = await HX.mcp.call('cue_list', { track_id, all_slots: true }, { quiet: true });
    const row = ((r && r.tracks) || []).find((t) => String(t.trackId || t.id) === track_id);
    const free = ((row && row.slots) || []).filter((x) => x && x.empty).pop();
    if (!free) throw new Error('a clip that was cut is pasted over an empty slot of the Session view, and this track has none');
    await HX.mcp.call('cue_set_clip', { track_id, slot: free.slot, region_id: args.regionId });
    try { return await stepCall(op, 'cue_capture_to_arrangement', { track_id, slot: free.slot, target_track_id: track_id, at_sample: args.sample }); }
    finally { await HX.mcp.call('cue_set_clip', { track_id, slot: free.slot, clear: true }); }
  }
  async function copyRegion(op, args) {
    try { return await stepCall(op, 'region_copy_to_sample', args); } catch (e) {
      if (!/playlist/i.test(String(e && e.message)) || !HX.mcp.has || !['cue_list', 'cue_set_clip', 'cue_capture_to_arrangement'].every((t) => HX.mcp.has(t))) throw e;
      return copyRemoved(op, args);
    }
  }
  /* an edge that was cut inside a clip is a plain one, without the clip's own fade */
  async function plainEdges(op, id, begin, end) {
    if ((!begin && !end) || !HX.mcp.has || !HX.mcp.has('region_set_fades')) return;
    const g = await HX.mcp.call('region_get_info', { regionId: id }, { quiet: true }).catch(() => null), args = { region_id: id };
    if (g && begin && g.fadeInSamples > 64) args.fade_in_samples = 64;
    if (g && end && g.fadeOutSamples > 64) args.fade_out_samples = 64;
    if (Object.keys(args).length > 1) await stepCall(op, 'region_set_fades', args);
  }
  async function sendCarveActions(trackId, actions, a, b, skipIds, op) {
    if (!HX.mcp.connected || !actions || !actions.length) return null;
    let last = null;
    for (const act of actions) {
      if (!act.real || (skipIds && skipIds.has(act.clipId))) continue;
      if (act.kind === 'remove') {
        last = await stepCall(op, 'region_remove', { region_id: act.clipId });
      } else if (act.kind === 'trimR') {
        last = await stepCall(op, 'region_resize_samples', { regionId: act.clipId, startSample: b2s(act.start), endSample: b2s(a) });
        await plainEdges(op, act.clipId, false, true);
      } else if (act.kind === 'trimL') {
        last = await stepCall(op, 'region_resize_samples', { regionId: act.clipId, startSample: b2s(b), endSample: b2s(act.end) });
        await plainEdges(op, act.clipId, true, false);
      } else if (act.kind === 'split') {
        const beforeSet = new Set(skipIds ? [...skipIds] : []);
        beforeSet.add(act.clipId);
        const rSplit = await stepCall(op, 'region_split', { regionId: act.clipId, sample: b2s(a) });
        let rightId = (rSplit && (rSplit.rightRegionId || rSplit.right_region_id || (Array.isArray(rSplit.regions) && rSplit.regions[1] && (rSplit.regions[1].regionId || rSplit.regions[1].id)))) || null;
        if (!rightId) { const made = ((rSplit && rSplit.createdRegions) || []).find((g) => g && g.startSample === b2s(a)); rightId = (made && made.regionId) || null; }
        if (!rightId) rightId = await findRegionAtSample(trackId, b2s(a), beforeSet);
        if (rightId) {
          last = await stepCall(op, 'region_resize_samples', { regionId: rightId, startSample: b2s(b), endSample: b2s(act.end) });
        }
      }
    }
    return last;
  }
  H.regionRangeCarve = {
    undo: 'split region',
    get: (op) => {
      const t = HX.track(op.trackId);
      return t ? { clips: t.clips.map(cloneClip), clipId: S.ui.clipId } : null;
    },
    apply(op, v) {
      const t = HX.track(op.trackId); if (!t || !v || !Array.isArray(v.clips)) return;
      t.clips = v.clips.map(cloneClip);
      t.clips.sort((x, y) => x.start - y.start);
      if (v.clipId !== undefined) S.ui.clipId = v.clipId;
      else if (S.ui.clipId && !HX.findClip(S.ui.clipId)) S.ui.clipId = null;
      if (HX.arrange) HX.arrange.dirty = true;
      HX.emit('select');
    },
    call: (op, v) => (v && v.actions && v.actions.length ? { tool: 'region_split', args: { trackId: op.trackId, start: b2s(v.start), end: b2s(v.end) } } : null),
    async send(op, v) {
      if (!v || !v.actions || !v.actions.length) return null;
      if (!HX.mcp.connected) {
        HX.log('mock', 'region_range_carve ' + JSON.stringify({ trackId: op.trackId, start: b2s(v.start), end: b2s(v.end), actions: v.actions.length }));
        return null;
      }
      return wholeOrNothing(op, () => sendCarveActions(op.trackId, v.actions, v.start, v.end, null, op));
    },
    tracks: (op) => [op.trackId],
  };
  H.regionPaste = {
    undo: 'copy region',
    /* before = null or { restoreClips }, after = { clip, sourceRegionId, targetTrackId, start, trimLeft, srcLen, carvedClips, carveActions } */
    get: (op) => {
      const f = HX.findClip(op.key);
      return f ? { clip: cloneClip(f.clip), sourceRegionId: op.after && op.after.sourceRegionId, targetTrackId: f.track.id, start: f.clip.start } : null;
    },
    apply(op, v) {
      const t = HX.track(op.trackId); if (!t) return;
      if (v && v.clip) {
        if (Array.isArray(v.carvedClips)) {
          t.clips = v.carvedClips.map(cloneClip);
        }
        if (!t.clips.some((c) => c.id === v.clip.id)) {
          t.clips.push(cloneClip(v.clip));
          t.clips.sort((a, b) => a.start - b.start);
        }
        S.ui.clipId = v.clip.id;
        S.ui.trackId = t.id;
      } else if (v && Array.isArray(v.restoreClips)) {
        t.clips = v.restoreClips.map(cloneClip);
        t.clips.sort((a, b) => a.start - b.start);
        if (S.ui.clipId === op.key) S.ui.clipId = null;
      } else {
        t.clips = t.clips.filter((c) => c.id !== op.key);
        if (S.ui.clipId === op.key) S.ui.clipId = null;
      }
      if (HX.arrange) HX.arrange.dirty = true;
    },
    call: (op, v) => {
      if (!v || !v.clip || !v.sourceRegionId || !v.clip.real) return null;
      const args = { regionId: v.sourceRegionId, sample: b2s(v.start) };
      if (v.targetTrackId) args.trackId = v.targetTrackId;
      return { tool: 'region_copy_to_sample', args };
    },
    async send(op, v) {
      if (!v || !v.clip) return null;
      const targetId = v.targetTrackId || op.trackId;
      if (!HX.mcp.connected) {
        if (v.sessionSlot) {
          HX.log('mock', 'cue_capture_to_arrangement ' + JSON.stringify({ track_id: v.sessionSlot.trackId, slot: v.sessionSlot.slot, target_track_id: targetId, at_sample: b2s(v.start) }));
        } else if (v.sourceRegionId && v.clip.real) {
          HX.log('mock', 'region_copy_to_sample ' + JSON.stringify({ regionId: v.sourceRegionId, sample: b2s(v.start), trackId: v.targetTrackId }));
        }
        return null;
      }
      if (v.sessionSlot) {
        const hasCarve = !!(v.carveActions && v.carveActions.length);
        const liveSlot = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(v.sessionSlot.trackId, v.sessionSlot.slot) : null;
        const canCapture = !v.sessionSlot.wasCut && liveSlot && !liveSlot.empty && HX.mcp.has && HX.mcp.has('cue_capture_to_arrangement');
        op.engineSteps = [];
        let res = null;
        let newId = null;
        if (canCapture) {
          res = await stepCall(op, 'cue_capture_to_arrangement', {
            track_id: v.sessionSlot.trackId,
            slot: v.sessionSlot.slot,
            target_track_id: targetId,
            at_sample: b2s(v.start),
          });
          newId = (res && (res.regionId || res.region_id || res.id)) || null;
        } else if (v.sourceRegionId) {
          const args = { regionId: v.sourceRegionId, sample: b2s(v.start) };
          if (targetId) args.trackId = targetId;
          res = await stepCall(op, 'region_copy_to_sample', args);
          newId = (res && (res.regionId || res.region_id || res.id)) || null;
        } else {
          return null;
        }
        if (newId) {
          const placed = HX.findClip && HX.findClip(op.key);
          if (placed && placed.clip) {
            placed.clip.id = String(newId);
            placed.clip.real = true;
          }
        }
        if (hasCarve) {
          const skip = newId ? new Set([String(newId)]) : new Set();
          await sendCarveActions(targetId, v.carveActions, v.start, v.start + v.clip.len, skip, op);
        }
        return res;
      }
      if (!v.sourceRegionId || !v.clip.real) return null;
      const beforeIds = new Set();
      const isSlice = (v.trimLeft || 0) > EPS || (v.srcLen && v.clip.len < v.srcLen - EPS);
      const hasCarve = !!(v.carveActions && v.carveActions.length);
      if (isSlice || hasCarve) {
        try {
          const pre = await HX.mcp.call('track_get_regions', { id: targetId });
          ((pre && (pre.regions || pre)) || []).forEach((g) => { const id = g && (g.regionId || g.id); if (id) beforeIds.add(id); });
        } catch (_) {}
      }
      /* Copy source region FIRST while sourceRegionId is guaranteed intact (even if pasting on top of source clip!) */
      const args = { regionId: v.sourceRegionId, sample: b2s(v.start) };
      if (targetId) args.trackId = targetId;
      op.engineSteps = [];
      let res = await copyRegion(op, args);
      let newId = (res && (res.regionId || res.region_id || res.id)) || null;
      if (!newId && (isSlice || hasCarve)) {
        newId = await findRegionAtSample(targetId, b2s(v.start), beforeIds);
      }
      if (isSlice && newId) {
        const tl = v.trimLeft || 0;
        await stepCall(op, 'region_resize_samples', {
          regionId: newId,
          startSample: b2s(v.start + tl),
          endSample: b2s(v.start + tl + v.clip.len),
        });
        if (tl > EPS) {
          res = await stepCall(op, 'region_move_to_sample', { regionId: newId, sample: b2s(v.start) });
        }
        await plainEdges(op, newId, tl > EPS, !!v.srcLen && tl + v.clip.len < v.srcLen - EPS);
      }
      if (hasCarve) {
        const skip = newId ? new Set([newId]) : new Set();
        await sendCarveActions(targetId, v.carveActions, v.start, v.start + v.clip.len, skip, op);
      }
      return res;
    },
    tracks: (op) => [op.trackId],
  };
  { const send = H.regionPaste.send; H.regionPaste.send = (op, v) => (v && v.clip && HX.mcp.connected ? wholeOrNothing(op, () => send(op, v)) : send(op, v)); }
  /* the copies a Loop made (region_copy_to_sample at start + baseLen × i): Unloop removes them again */
  async function loopCopyIds(op, prev) {
    const rg = await HX.mcp.trackRegions(op.trackId);
    const regions = (rg && rg.regions) || [];
    const known = (prev && Array.isArray(prev._copyIds) && prev._copyIds.length)
      ? prev._copyIds
      : ((loopMemo.get(op.key) && loopMemo.get(op.key).copyIds) || []);
    if (known.length) {
      const present = regions.filter((g) => g.regionId !== op.key && known.includes(g.regionId)).map((g) => g.regionId);
      if (present.length) return present;
    }
    const tol = Math.max(2, Math.round(spb() / 64));
    const want = [];
    for (let i = 1; i < (prev.repeats || 1); i++) want.push(b2s((prev.start || 0) + (prev.baseLen || 0) * i));
    return regions.filter((g) => g.regionId !== op.key && want.some((w) => Math.abs(Number(g.startSample) - w) <= tol)).map((g) => g.regionId);
  }
  /* a clip's name: the engine's region/rename (one undo step, "rename region"), so it is saved with the session */
  H.regionRename = {
    undo: 'rename region',
    get: (op) => { const c = findC(op.key); return c ? c.name : undefined; },
    apply(op, v) { const c = findC(op.key); if (c && typeof v === 'string' && v) { c.name = v; if (HX.arrange) HX.arrange.dirty = true; } },
    call: (op, v) => (typeof v === 'string' && v ? { tool: 'region/rename', args: { region_id: op.key, name: v } } : null),
    tracks: (op) => [op.trackId],
  };
  H.regionLoop = {
    /* one engine step per copy made (Loop) or removed (Unloop) */
    undo: (op, v) => (v && v.loop
      ? Array(Math.max(1, Math.round(v.repeats || 2) - 1)).fill('copy region')
      : Array(Math.max(1, Math.round((op.before && op.before.repeats) || 2) - 1)).fill('remove region')),
    /* before/after = { loop, baseLen, repeats, len, start } */
    get: (op) => {
      const c = findC(op.key);
      if (!c) return null;
      const baseLen = c.loopBaseLen || c.len;
      return { loop: !!c.loop, baseLen, repeats: c.loop ? (c.loopRepeats || 2) : 1, len: c.len, start: c.start, _copyIds: c._loopCopyIds ? c._loopCopyIds.slice() : undefined };
    },
    apply(op, v) {
      const c = findC(op.key); if (!c || !v) return;
      c.loop = !!v.loop;
      c.loopBaseLen = v.baseLen || c.loopBaseLen || c.len;
      c.loopRepeats = v.loop ? Math.max(2, Math.round(v.repeats || 2)) : 1;
      c.len = v.len != null ? v.len : (c.loop ? c.loopBaseLen * c.loopRepeats : c.loopBaseLen);
      if (!c.loop) {
        delete c._loopCopyIds;
        loopMemo.delete(c.id);
      } else {
        if (Array.isArray(v._copyIds)) c._loopCopyIds = v._copyIds.slice();
        loopMemo.set(c.id, {
          trackId: op.trackId,
          baseLen: c.loopBaseLen,
          baseLenS: b2s(c.loopBaseLen),
          repeats: c.loopRepeats,
          source: c.source || '',
          copyIds: (c._loopCopyIds || []).slice(),
        });
      }
      if (HX.arrange) HX.arrange.dirty = true;
    },
    call: (op, v) => {
      if (v && !v.loop && op.before && op.before.loop) return { tool: 'region_remove', args: { regionId: op.key, trackId: op.trackId } };
      if (!v || !v.loop || !(v.repeats > 1)) return null;
      return { tool: 'region_copy_to_sample', args: { regionId: op.key, sample: b2s((v.start || 0) + (v.baseLen || 0)), trackId: op.trackId } };
    },
    async send(op, v) {
      const prev = op.before;
      if (v && !v.loop && prev && prev.loop && prev.repeats > 1) {   // Unloop: the copies go again
        if (!HX.mcp.connected) { HX.log('mock', 'region_remove ×' + (prev.repeats - 1) + ' ' + JSON.stringify({ regionId: op.key, trackId: op.trackId })); return null; }
        const c0 = findC(op.key);
        if (c0 && !c0.real) { HX.log('err', 'region_remove skipped: mock clip'); return null; }
        let last = null;
        op.engineSteps = [];
        const copyList = await loopCopyIds(op, prev);
        prev._copyIds = copyList.slice();
        for (const id of copyList) last = await stepCall(op, 'region_remove', { region_id: id });
        loopMemo.delete(op.key);
        if (c0) delete c0._loopCopyIds;
        return last;
      }
      if (!v || !v.loop || !(v.repeats > 1)) return null;
      const c = findC(op.key);
      const prevReps = (prev && prev.loop && prev.repeats > 1) ? prev.repeats : 1;
      if (!HX.mcp.connected) {
        const deltaCount = Math.max(1, Math.abs(v.repeats - prevReps));
        HX.log('mock', (v.repeats < prevReps ? 'region_remove ×' : 'region_copy_to_sample ×') + deltaCount + ' ' + JSON.stringify({ regionId: op.key, trackId: op.trackId }));
        return null;
      }
      if (c && !c.real) { HX.log('err', 'region_copy_to_sample skipped: mock clip'); return null; }
      let last = null;
      op.engineSteps = [];
      if (v.repeats < prevReps) {
        const ids = await loopCopyIds(op, prev);
        const dropCount = prevReps - v.repeats;
        for (const id of ids.slice(-dropCount)) last = await stepCall(op, 'region_remove', { region_id: id });
        const keptIds = ids.slice(0, Math.max(0, ids.length - dropCount));
        v._copyIds = keptIds;
        if (c) c._loopCopyIds = keptIds.slice();
        const lm = loopMemo.get(op.key) || { trackId: op.trackId, baseLen: v.baseLen, baseLenS: b2s(v.baseLen), source: (c && c.source) || '' };
        lm.repeats = v.repeats;
        lm.copyIds = keptIds.slice();
        loopMemo.set(op.key, lm);
        return last;
      }
      const existingIds = (c && Array.isArray(c._loopCopyIds) ? c._loopCopyIds.slice() : []);
      const seenIds = new Set();
      let preRg = null;
      try {
        if (typeof HX.mcp.trackRegions === 'function') {
          preRg = await HX.mcp.trackRegions(op.trackId);
          ((preRg && preRg.regions) || []).forEach((g) => { if (g && g.regionId) seenIds.add(g.regionId); });
        }
      } catch (_) {}
      const madeIds = existingIds.slice();
      for (let i = prevReps; i < v.repeats; i++) {
        const at = (v.start || 0) + (v.baseLen || 0) * i;
        const targetSample = b2s(at);
        last = await stepCall(op, 'region_copy_to_sample', { regionId: op.key, sample: targetSample, trackId: op.trackId });
        let newId = (last && (last.regionId || last.region_id || last.id)) || null;
        if (!newId && preRg && typeof HX.mcp.trackRegions === 'function') {
          try {
            const curRg = await HX.mcp.trackRegions(op.trackId);
            const tol = Math.max(4, Math.round(spb() / 64));
            const found = ((curRg && curRg.regions) || []).find((g) => g && g.regionId && g.regionId !== op.key && !seenIds.has(g.regionId) && Math.abs(Number(g.startSample) - targetSample) <= tol);
            if (found) newId = found.regionId;
          } catch (_) {}
        }
        if (newId) {
          seenIds.add(newId);
          madeIds.push(newId);
        }
      }
      v._copyIds = madeIds.slice();
      if (c) c._loopCopyIds = madeIds.slice();
      loopMemo.set(op.key, {
        trackId: op.trackId,
        baseLen: v.baseLen,
        baseLenS: b2s(v.baseLen),
        repeats: v.repeats,
        source: (c && c.source) || '',
        copyIds: madeIds.slice(),
      });
      return last;
    },
    done(op, v) {
      const c = findC(op.key);
      if (v && v.loop && (v.repeats || 1) > 1) {
        const baseLen = v.baseLen || (c && (c.loopBaseLen || c.len)) || 4;
        const repeats = Math.max(2, Math.round(v.repeats || 2));
        const copyIds = Array.isArray(v._copyIds) ? v._copyIds.slice() : [];
        loopMemo.set(op.key, {
          trackId: op.trackId,
          baseLen,
          baseLenS: b2s(baseLen),
          repeats,
          source: (c && c.source) || '',
          copyIds,
        });
        if (c) {
          c.loop = true;
          c.loopBaseLen = baseLen;
          c.loopRepeats = repeats;
          c.len = v.len != null ? v.len : baseLen * repeats;
          if (copyIds.length) c._loopCopyIds = copyIds.slice();
        }
      } else {
        loopMemo.delete(op.key);
        if (c) {
          c.loop = false;
          c.loopRepeats = 1;
          delete c._loopCopyIds;
          if (v && v.len != null) c.len = v.len;
        }
      }
      if (HX.arrange) HX.arrange.dirty = true;
    },
    tracks: (op) => [op.trackId],
  };
  function activeTimeSel() {
    const ts = S.ui && S.ui.timeSel;
    if (!ts || !(ts.end > ts.start + EPS)) return null;
    return ts;
  }
  function timeSelTracks(ts) {
    const all = (S.session && S.session.tracks ? S.session.tracks : []).filter((t) => t && !t.isMaster && !t.isReturn);
    if (ts && Array.isArray(ts.trackIds) && ts.trackIds.length) {
      const wanted = new Set(ts.trackIds);
      return all.filter((t) => wanted.has(t.id));
    }
    return all;
  }
  function entriesFromTimeSel(ts) {
    const tracks = timeSelTracks(ts);
    const entries = [];
    for (const t of tracks) {
      for (const c of (t.clips || [])) {
        if (c.start + c.len <= ts.start + EPS || c.start >= ts.end - EPS) continue;
        const sliced = sliceClipToRange(c, ts.start, ts.end, '');
        if (!sliced) continue;
        entries.push({
          clip: sliced,
          sourceTrackId: t.id,
          sourceClipId: c.id,
          offset: sliced.start - ts.start,
          trimLeft: Math.max(0, sliced.start - c.start),
          srcLen: c.len,
        });
      }
    }
    return entries;
  }
  HX.copyClip = function (clipId) {
    const ts = !clipId ? activeTimeSel() : null;
    if (ts) {
      const entries = entriesFromTimeSel(ts);
      if (!entries.length) { HX.toast('No clips inside the selected time range'); return false; }
      S.clipboard = {
        source: 'arrange',
        fromTimeSel: true,
        wasCut: false,
        rangeStart: ts.start,
        rangeEnd: ts.end,
        rangeLen: ts.end - ts.start,
        rangeTrackIds: timeSelTracks(ts).map((t) => t.id),
        clip: entries[0].clip,
        sourceTrackId: entries[0].sourceTrackId,
        sourceClipId: entries[0].sourceClipId,
        clips: entries,
      };
      const beatsStr = (ts.end - ts.start).toFixed(2).replace(/\.00$/, '');
      HX.toast('Copied ' + beatsStr + ' beats (' + entries.length + (entries.length === 1 ? ' slice)' : ' slices)'));
      return true;
    }
    const ids = clipId ? [clipId] : (HX.selectedClipIds ? HX.selectedClipIds() : (S.ui.clipId ? [S.ui.clipId] : []));
    const found = ids.map((id) => HX.findClip(id)).filter(Boolean);
    if (!found.length) { HX.toast('Select a clip or drag across a clip to copy'); return false; }
    const minStart = Math.min(...found.map((f) => f.clip.start));
    const entries = found.map((f) => ({
      clip: cloneClip(f.clip),
      sourceTrackId: f.track.id,
      sourceClipId: f.clip.id,
      offset: f.clip.start - minStart,
      trimLeft: 0,
      srcLen: f.clip.len,
    }));
    S.clipboard = {
      source: 'arrange',
      fromTimeSel: false,
      wasCut: false,
      clip: entries[0].clip,
      sourceTrackId: entries[0].sourceTrackId,
      sourceClipId: entries[0].sourceClipId,
      clips: entries,
    };
    HX.toast(entries.length > 1 ? ('Copied ' + entries.length + ' clips') : ('Copied ' + entries[0].clip.name));
    return true;
  };
  HX.cutClip = function (clipId) {
    const ts = !clipId ? activeTimeSel() : null;
    if (ts) {
      if (HX.editBlocked && HX.editBlocked()) { HX.toast(HX.editBlocked(), 3600); return false; }
      const entries = entriesFromTimeSel(ts);
      if (!entries.length) { HX.toast('No clips inside the selected time range'); return false; }
      S.clipboard = {
        source: 'arrange',
        fromTimeSel: true,
        wasCut: true,
        rangeStart: ts.start,
        rangeEnd: ts.end,
        rangeLen: ts.end - ts.start,
        rangeTrackIds: timeSelTracks(ts).map((t) => t.id),
        clip: entries[0].clip,
        sourceTrackId: entries[0].sourceTrackId,
        sourceClipId: entries[0].sourceClipId,
        clips: entries,
      };
      const ops = [];
      for (const t of timeSelTracks(ts)) {
        const res = buildCarvedTrackClips(t, ts.start, ts.end);
        if (!res.changed) continue;
        ops.push({
          trackId: t.id,
          param: 'regionRangeCarve',
          key: t.id + '.carve.' + (++carveSeq),
          before: { clips: t.clips.map(cloneClip), clipId: S.ui.clipId },
          after: { start: ts.start, end: ts.end, clips: res.clips, actions: res.actions },
        });
      }
      if (ops.length) HX.commit('Cut selection', ops);
      S.ui.timeSel = null;
      if (HX.arrange) HX.arrange.dirty = true;
      HX.toast('Cut ' + entries.length + (entries.length === 1 ? ' clip slice' : ' clip slices'));
      return true;
    }
    const ids = clipId ? [clipId] : (HX.selectedClipIds ? HX.selectedClipIds() : (S.ui.clipId ? [S.ui.clipId] : []));
    const found = ids.map((id) => HX.findClip(id)).filter(Boolean);
    if (!found.length) { HX.toast('Select a clip to cut'); return false; }
    if (HX.editBlocked && HX.editBlocked()) { HX.toast(HX.editBlocked(), 3600); return false; }
    const minStart = Math.min(...found.map((f) => f.clip.start));
    const entries = found.map((f) => ({
      clip: cloneClip(f.clip),
      sourceTrackId: f.track.id,
      sourceClipId: f.clip.id,
      offset: f.clip.start - minStart,
      trimLeft: 0,
      srcLen: f.clip.len,
    }));
    S.clipboard = {
      source: 'arrange',
      fromTimeSel: false,
      wasCut: true,
      clip: entries[0].clip,
      sourceTrackId: entries[0].sourceTrackId,
      sourceClipId: entries[0].sourceClipId,
      clips: entries,
    };
    const ops = found.map((f) => ({
      trackId: f.track.id,
      param: 'regionRemove',
      key: f.clip.id,
      before: { clip: cloneClip(f.clip), index: f.track.clips.indexOf(f.clip) },
      after: null,
    }));
    HX.commit(found.length > 1 ? ('Cut ' + found.length + ' clips') : ('Cut ' + found[0].clip.name), ops);
    if (HX.setSelectedClips) HX.setSelectedClips([]);
    HX.toast(found.length > 1 ? ('Cut ' + found.length + ' clips') : ('Cut ' + found[0].clip.name));
    return true;
  };
  HX.deleteTimeSelection = function () {
    const ts = activeTimeSel();
    if (!ts) return false;
    if (HX.editBlocked && HX.editBlocked()) { HX.toast(HX.editBlocked(), 3600); return false; }
    const ops = [];
    for (const t of timeSelTracks(ts)) {
      const res = buildCarvedTrackClips(t, ts.start, ts.end);
      if (!res.changed) continue;
      ops.push({
        trackId: t.id,
        param: 'regionRangeCarve',
        key: t.id + '.carve.' + (++carveSeq),
        before: { clips: t.clips.map(cloneClip), clipId: S.ui.clipId },
        after: { start: ts.start, end: ts.end, clips: res.clips, actions: res.actions },
      });
    }
    if (!ops.length) return false;
    HX.commit('Delete selection', ops);
    S.ui.timeSel = null;
    if (HX.arrange) HX.arrange.dirty = true;
    return true;
  };
  function resolvePasteBeat(atBeat, ts) {
    const raw = (atBeat != null && Number.isFinite(Number(atBeat))) ? Number(atBeat)
      : (ts && Number.isFinite(Number(ts.start)) ? Number(ts.start)
        : (S.ui && typeof S.ui.insertBeat === 'number' && Number.isFinite(S.ui.insertBeat) ? S.ui.insertBeat
          : (S.transport && typeof S.transport.pos === 'number' && Number.isFinite(S.transport.pos) ? S.transport.pos
            : (HX.pos && Number.isFinite(Number(HX.pos())) ? Number(HX.pos()) : 0))));
    return Math.max(0, Number.isFinite(raw) ? raw : 0);
  }
  function pasteSessionClipboardToArrangement(cb, trackId, atBeat) {
    const slots = (cb && Array.isArray(cb.slots)) ? cb.slots : [];
    if (!slots.length) return false;
    const ts = activeTimeSel();
    const at = resolvePasteBeat(atBeat, ts);
    /* Group copied Session slots by source track, ordered by row */
    const byTrack = new Map();
    for (const sl of slots) {
      if (!byTrack.has(sl.trackId)) byTrack.set(sl.trackId, []);
      byTrack.get(sl.trackId).push(sl);
    }
    const multiTrack = byTrack.size > 1;
    const ops = [];
    const newIds = [];
    const workingClips = new Map();
    for (const [srcTid, group] of byTrack.entries()) {
      group.sort((a, b) => (a.row - b.row));
      const firstKind = group[0].kind || ((HX.track(srcTid) || {}).kind) || 'audio';
      const explicitTid = trackId || S.ui.trackId;
      const t = multiTrack
        ? (HX.track(srcTid) || HX.track(explicitTid))
        : (explicitTid ? HX.track(explicitTid) : HX.track(srcTid));
      if (!t || t.isReturn || t.isMaster || t.isGroup || (firstKind === 'midi' ? t.kind !== 'midi' : t.kind === 'midi')) {
        if (!multiTrack) {
          const wantLabel = firstKind === 'midi' ? 'MIDI' : 'audio';
          HX.toast('Cannot paste ' + wantLabel + ' clip onto ' + (t ? t.name : 'selected track') + ' — select a ' + wantLabel + ' track');
          return false;
        }
        continue;
      }
      let cursor = at;
      for (const sl of group) {
        const len = Math.max(0.25, Number(sl.len) || Number(sl.beats) || 4);
        const start = Math.max(0, cursor);
        const end = start + len;
        cursor = end;
        const newId = 'sespaste.' + t.id + '.' + (++pasteSeq);
        const baseClip = sl.clip ? cloneClip(sl.clip) : {
          id: newId,
          name: sl.name || (t.name + ' Clip'),
          kind: t.kind === 'midi' ? 'midi' : 'audio',
          start,
          len,
          offs: 0,
          gain: 0,
          muted: false,
          color: t.color,
          real: !!HX.mcp.connected,
        };
        const pasted = Object.assign(baseClip, {
          id: newId,
          name: sl.name || baseClip.name || (t.name + ' Clip'),
          kind: t.kind === 'midi' ? 'midi' : 'audio',
          start,
          len,
          real: !!HX.mcp.connected,
        });
        if (pasted.pos != null) pasted.pos = b2s(start);
        const curList = workingClips.has(t.id) ? workingClips.get(t.id) : (t.clips || []);
        const carve = buildCarvedTrackClips({ clips: curList }, start, end);
        const before = carve.changed ? { restoreClips: curList.map(cloneClip) } : null;
        const after = {
          clip: pasted,
          sourceRegionId: sl.sourceRegionId || sl.regionId || null,
          targetTrackId: t.id,
          start,
          trimLeft: 0,
          srcLen: len,
          sessionSlot: { trackId: sl.trackId, slot: sl.row, wasCut: !!cb.wasCut },
        };
        if (carve.changed) {
          after.carvedClips = carve.clips;
          after.carveActions = carve.actions;
          const nextList = carve.clips.map(cloneClip);
          nextList.push(cloneClip(pasted));
          nextList.sort((a, b) => a.start - b.start);
          workingClips.set(t.id, nextList);
        } else {
          const nextList = curList.map(cloneClip);
          nextList.push(cloneClip(pasted));
          nextList.sort((a, b) => a.start - b.start);
          workingClips.set(t.id, nextList);
        }
        newIds.push(newId);
        ops.push({
          trackId: t.id,
          param: 'regionPaste',
          key: newId,
          before,
          after,
        });
      }
    }
    if (!ops.length) { HX.toast('No compatible track to paste Session clip(s) into'); return false; }
    HX.commit(
      ops.length > 1
        ? ('Paste ' + ops.length + ' Session clips at ' + (HX.bbtStr ? HX.bbtStr(at) : at.toFixed(2)))
        : ('Paste ' + (slots[0].name || 'Session clip') + ' at ' + (HX.bbtStr ? HX.bbtStr(at) : at.toFixed(2))),
      ops
    );
    if (HX.setSelectedClips && newIds.length) HX.setSelectedClips(newIds);
    const minStart = Math.min(...ops.map((o) => o.after.start));
    const maxEnd = Math.max(...ops.map((o) => o.after.start + o.after.clip.len));
    warnMasterFade(minStart, Math.max(0, maxEnd - minStart));
    return true;
  }
  HX.pasteClip = function (trackId, atBeat) {
    const cb = S.clipboard;
    if (!cb || (!cb.clip && !(cb.clips && cb.clips.length) && !(cb.slots && cb.slots.length))) { HX.toast('Nothing to paste — copy a clip or selection first (⌘C)'); return false; }
    if (HX.editBlocked && HX.editBlocked()) { HX.toast(HX.editBlocked(), 3600); return false; }
    if (cb.source === 'session' && Array.isArray(cb.slots) && cb.slots.length) {
      return pasteSessionClipboardToArrangement(cb, trackId, atBeat);
    }
    const entries = (cb.clips && cb.clips.length)
      ? cb.clips
      : [{ clip: cb.clip, sourceTrackId: cb.sourceTrackId, sourceClipId: cb.sourceClipId, offset: 0, trimLeft: 0, srcLen: cb.clip.len }];
    const ts = activeTimeSel();
    const at = resolvePasteBeat(atBeat, ts);
    const multiTrack = new Set(entries.map((e) => e.sourceTrackId)).size > 1;
    /* Ableton Live-style vertical track paste anchor: always start pasting from the track
       the user last clicked on (trackId || S.ui.insertTrackId || S.ui.trackId), preserving
       relative vertical track offsets across editable tracks (skipping group/bus/return/master rows). */
    const srcToDest = new Map();
    const clickedTrackId = trackId || S.ui.insertTrackId || S.ui.trackId;
    if (multiTrack) {
      const allEditable = (HX.allTracks ? HX.allTracks() : ((S.session && S.session.tracks) || []))
        .filter((tr) => tr && !tr.isMaster && !tr.isReturn && !tr.isGroup && tr.kind !== 'bus');
      const idxOf = (id) => allEditable.findIndex((tr) => tr.id === id);
      const srcIds = [...new Set(entries.map((e) => e.sourceTrackId).filter(Boolean))]
        .sort((a, b) => idxOf(a) - idxOf(b));
      const selIdsRaw = (!trackId && HX.selectedTrackIds) ? HX.selectedTrackIds() : [];
      const selEditable = allEditable.filter((tr) => selIdsRaw.includes(tr.id));
      const anchorId = clickedTrackId || (selEditable.length ? selEditable[0].id : srcIds[0]);
      const anchorIdx = idxOf(anchorId);
      const srcBaseIdx = idxOf(srcIds[0]);
      if (!trackId && selEditable.length >= 2 && selEditable.some((tr) => tr.id === anchorId) && anchorId !== srcIds[0]) {
        srcIds.forEach((sid, i) => {
          const dest = selEditable[i] || allEditable[idxOf(selEditable[selEditable.length - 1].id) + (i - selEditable.length + 1)];
          if (dest) srcToDest.set(sid, dest);
        });
      } else if (anchorIdx >= 0 && srcBaseIdx >= 0) {
        srcIds.forEach((sid, i) => {
          const relOffset = Math.max(i, idxOf(sid) - srcBaseIdx);
          const dest = allEditable[anchorIdx + relOffset] || allEditable[anchorIdx + i];
          if (dest) srcToDest.set(sid, dest);
        });
      } else {
        srcIds.forEach((sid) => {
          const dest = HX.track(sid);
          if (dest) srcToDest.set(sid, dest);
        });
      }
    }
    const ops = [];
    const newIds = [];
    /* Track working clip lists per target track so multiple pasted slices on one track carve cleanly */
    const workingClips = new Map();
    for (const entry of entries) {
      const src = entry.clip;
      const t = multiTrack
        ? (srcToDest.get(entry.sourceTrackId) || HX.track(clickedTrackId) || HX.track(entry.sourceTrackId))
        : (HX.track(clickedTrackId) || HX.track(entry.sourceTrackId));
      if (!t || t.isReturn || t.isMaster || (src.kind === 'midi' ? t.kind !== 'midi' : t.kind !== 'audio')) {
        if (entries.length === 1) {
          HX.toast('Select an ' + (src.kind === 'midi' ? 'MIDI' : 'audio') + ' track to paste ' + src.name);
          return false;
        }
        continue;
      }
      const start = Math.max(0, at + (entry.offset || 0));
      const end = start + src.len;
      const newId = src.id + '.paste.' + (++pasteSeq);
      const pasted = Object.assign(cloneClip(src), { id: newId, start });
      if (pasted.pos != null) pasted.pos = b2s(start);
      const curList = workingClips.has(t.id) ? workingClips.get(t.id) : (t.clips || []);
      const carve = buildCarvedTrackClips({ clips: curList }, start, end);
      const before = carve.changed ? { restoreClips: curList.map(cloneClip) } : null;
      const after = {
        clip: pasted,
        sourceRegionId: entry.sourceClipId,
        targetTrackId: t.id,
        start,
        trimLeft: entry.trimLeft || 0,
        srcLen: entry.srcLen || src.len,
      };
      if (carve.changed) {
        after.carvedClips = carve.clips;
        after.carveActions = carve.actions;
        const nextList = carve.clips.map(cloneClip);
        nextList.push(cloneClip(pasted));
        nextList.sort((a, b) => a.start - b.start);
        workingClips.set(t.id, nextList);
      } else {
        const nextList = curList.map(cloneClip);
        nextList.push(cloneClip(pasted));
        nextList.sort((a, b) => a.start - b.start);
        workingClips.set(t.id, nextList);
      }
      newIds.push(newId);
      ops.push({
        trackId: t.id,
        param: 'regionPaste',
        key: newId,
        before,
        after,
      });
    }
    if (!ops.length) { HX.toast('No compatible track to paste into'); return false; }
    HX.commit(
      ops.length > 1
        ? ('Paste ' + ops.length + ' clips at ' + (HX.bbtStr ? HX.bbtStr(at) : at.toFixed(2)))
        : ('Paste ' + entries[0].clip.name + ' at ' + (HX.bbtStr ? HX.bbtStr(at) : at.toFixed(2))),
      ops
    );
    if (HX.setSelectedClips && newIds.length) HX.setSelectedClips(newIds);
    const minStart = Math.min(...ops.map((o) => o.after.start));
    const maxEnd = Math.max(...ops.map((o) => o.after.start + o.after.clip.len));
    warnMasterFade(minStart, Math.max(0, maxEnd - minStart));
    return true;
  };
  HX.duplicateTimeSelection = function () {
    const ts = activeTimeSel();
    if (!ts) return false;
    const entries = entriesFromTimeSel(ts);
    if (!entries.length) { HX.toast('No clips inside the selected time range'); return false; }
    const dur = ts.end - ts.start;
    const prevCb = S.clipboard;
    S.clipboard = {
      clip: entries[0].clip,
      sourceTrackId: entries[0].sourceTrackId,
      sourceClipId: entries[0].sourceClipId,
      clips: entries,
      rangeLen: dur,
    };
    const ok = HX.pasteClip(entries.length === 1 ? entries[0].sourceTrackId : null, ts.end);
    S.clipboard = prevCb;
    if (ok) {
      S.ui.timeSel = { start: ts.end, end: ts.end + dur, trackIds: ts.trackIds ? ts.trackIds.slice() : null };
      if (HX.arrange) HX.arrange.dirty = true;
    }
    return ok;
  };
  HX.setClipLoop = function (clipId, on, repeats) {
    const f = HX.findClip(clipId || S.ui.clipId);
    if (!f) { HX.toast('Select a clip to loop'); return false; }
    if (HX.editBlocked && HX.editBlocked()) { HX.toast(HX.editBlocked(), 3600); return false; }
    const c = f.clip, t = f.track;
    const baseLen = c.loopBaseLen || c.len;
    const nextOn = !!on;
    const nextRepeats = nextOn ? HX.clamp(Math.round(Number(repeats) || c.loopRepeats || 2), 2, 32) : 1;
    if (nextOn) {
      const spanStart = c.start + baseLen;
      const spanEnd = c.start + baseLen * nextRepeats;
      const ownCopies = new Set(c._loopCopyIds || []);
      const blocker = (t.clips || []).find((x) => x && x.id !== c.id && !ownCopies.has(x.id)
        && (x.start + x.len) > spanStart + 1e-4 && x.start < spanEnd - 1e-4);
      if (blocker) {
        HX.toast && HX.toast('Cannot loop ' + c.name + ': overlaps "' + (blocker.name || 'next clip') + '"', 3200);
        return false;
      }
    }
    const before = { loop: !!c.loop, baseLen, repeats: c.loop ? (c.loopRepeats || 2) : 1, len: c.len, start: c.start, _copyIds: c._loopCopyIds ? c._loopCopyIds.slice() : undefined };
    const after = { loop: nextOn, baseLen, repeats: nextRepeats, len: nextOn ? baseLen * nextRepeats : baseLen, start: c.start };
    if (before.loop === after.loop && before.repeats === after.repeats && Math.abs(before.len - after.len) < 1e-6) return false;
    HX.commit(nextOn ? ('Loop ' + c.name + ' ×' + nextRepeats) : ('Unloop ' + c.name), [{
      trackId: t.id,
      param: 'regionLoop',
      key: c.id,
      before,
      after,
    }]);
    if (nextOn && after.len > before.len) warnMasterFade(c.start, after.len);
    return true;
  };
  HX.toggleClipLoop = function (clipId) {
    const f = HX.findClip(clipId || S.ui.clipId);
    if (!f) { HX.toast('Select a clip to loop'); return false; }
    return HX.setClipLoop(f.clip.id, !f.clip.loop, f.clip.loopRepeats || 2);
  };
  /* clip gain keeps store.js's own get/set and region_set_gain_db; here it only gains engine undo */
  H.clipGain = { undo: 'set region gain', storeOwned: true };
  function fallbackWarpAnchors(c) {
    const rid = c && c.id;
    if (rid && HX.warp && HX.warp.getCached) {
      const cached = HX.warp.getCached(rid);
      if (cached && Array.isArray(cached.anchors) && cached.anchors.length) {
        return cached.anchors.map((a) => ({
          source_time: Number(a.source_time),
          timeline_time: Number(a.timeline_time),
        }));
      }
    }
    const bpm = (S.session && S.session.tempo) || 120;
    const b2sec = (b) => (HX.beatsToSec ? HX.beatsToSec(b) : (Number(b) || 0) * (60 / bpm));
    if (!c) return [{ source_time: 0, timeline_time: 0 }, { source_time: 1, timeline_time: 1 }];
    let srcOff = null;
    if (HX.warp && HX.warp.sourceOffset) srcOff = HX.warp.sourceOffset(c);
    if (srcOff == null || !Number.isFinite(srcOff)) {
      const sr = (S.session && S.session.sampleRate) || 48000;
      srcOff = (typeof c.offS === 'number' && c.offS > 0) ? (c.offS / sr)
        : (typeof c.offs === 'number' && c.offs > 0 ? b2sec(c.offs) : 0);
    }
    const startSec = b2sec(c.start || 0);
    const durSec = Math.max(0.01, b2sec(c.len || 0));
    return [
      { source_time: srcOff, timeline_time: startSec },
      { source_time: srcOff + durSec, timeline_time: startSec + durSec },
    ];
  }
  function pitchCall(regionId, pitch, detune) {
    const baseArgs = { region_id: regionId, semitones: pitch, cents: detune };
    if (!HX.mcp.connected) return { tool: 'region_set_pitch', args: baseArgs };
    const tools = HX.mcp.tools || [];
    if (tools.includes('region_set_pitch')) return { tool: 'region_set_pitch', args: baseArgs };
    if (tools.includes('region_set_warp')) {
      const c = findC(regionId);
      const mode = (c && c.warpMode)
        || (HX.warpctl && c && c.abletonWarpMode && HX.warpctl.engineMode && HX.warpctl.engineMode(c.abletonWarpMode))
        || 'smooth';
      return {
        tool: 'region_set_warp',
        args: {
          region_id: regionId,
          semitones: pitch,
          cents: detune,
          anchors: fallbackWarpAnchors(c),
          mode,
        },
      };
    }
    return null;
  }
  async function sendPitchOrDetune(op, v, isDetune) {
    const c = findC(op.key);
    /* Session Cue Clips (proxy.isCue === true) support semitones/cents via Engine 0.6.0 cue_set_props */
    if (c && c.isCue && typeof HX.cueSetProps === 'function') {
      const semi = isDetune ? (c.pitch || 0) : HX.clamp(Math.round(Number(v) || 0), -48, 48);
      const cnts = isDetune ? HX.clamp(Math.round(Number(v) || 0), -50, 50) : (c.detune || 0);
      return HX.cueSetProps(c.trackId, c.slotIdx, { semitones: semi, cents: cnts });
    }
    const d0 = isDetune ? H.clipDetune.call(op, v) : H.clipPitch.call(op, v);
    if (!d0) return null;
    if (!HX.mcp.connected) { HX.log('mock', d0.tool + ' ' + JSON.stringify(d0.args)); return null; }
    if (c && !c.real) { HX.log('err', d0.tool + ' skipped: mock clip'); return null; }
    if (d0.tool === 'region_set_warp' && c && HX.warp) {
      const cached = HX.warp.getCached && HX.warp.getCached(c.id);
      if (HX.warp.load && !(cached && cached.anchors && cached.anchors.length)) {
        await HX.warp.load(c).catch(() => {});
      } else if (HX.warp.readSourceOffset && HX.warp.sourceOffset && HX.warp.sourceOffset(c) == null) {
        await HX.warp.readSourceOffset(c).catch(() => {});
      }
    }
    const d = isDetune ? H.clipDetune.call(op, v) : H.clipPitch.call(op, v);
    const r = await HX.mcp.call(d.tool, d.args);
    if (d.tool === 'region_set_warp' && r && Array.isArray(r.anchors) && c && HX.warp && HX.warp.setCached) {
      HX.warp.setCached(r.regionId || c.id, r.anchors);
    }
    return r;
  }
  H.clipPitch = {
    get: (op) => { const c = findC(op.key); return (c && typeof c.pitch === 'number') ? c.pitch : 0; },
    apply(op, v) {
      const c = findC(op.key); if (!c) return;
      c.pitch = HX.clamp(Math.round(Number(v) || 0), -48, 48);
      if (HX.arrange) HX.arrange.dirty = true;
    },
    call: (op, v) => {
      const c = findC(op.key);
      return pitchCall(op.key, HX.clamp(Math.round(Number(v) || 0), -48, 48), (c && c.detune) || 0);
    },
    send: (op, v) => sendPitchOrDetune(op, v, false),
  };
  H.clipDetune = {
    get: (op) => { const c = findC(op.key); return (c && typeof c.detune === 'number') ? c.detune : 0; },
    apply(op, v) {
      const c = findC(op.key); if (!c) return;
      c.detune = HX.clamp(Math.round(Number(v) || 0), -50, 50);
      if (HX.arrange) HX.arrange.dirty = true;
    },
    call: (op, v) => {
      const c = findC(op.key);
      return pitchCall(op.key, (c && c.pitch) || 0, HX.clamp(Math.round(Number(v) || 0), -50, 50));
    },
    send: (op, v) => sendPitchOrDetune(op, v, true),
  };
  HX.reverseClip = function (clipId) {
    const f = HX.findClip && HX.findClip(clipId);
    if (!f || !f.clip || f.clip.kind !== 'audio') return null;
    if (HX.batchd && HX.batchd.reverseRegion) return HX.batchd.reverseRegion(f.track, f.clip);
    const c = f.clip;
    return HX.commit('Reverse ' + c.name, [{ trackId: f.track.id, param: 'regionReverse', key: c.id, before: !!c.reversed, after: !c.reversed }]);
  };
  H.regionNormalize = {
    undo: 'normalize region',
    get: (op) => { const c = findC(op.key); return c ? (c.gainDb || 0) : 0; },
    apply(op, v) {
      const c = findC(op.key); if (!c) return;
      if (typeof v === 'number') {
        c.gainDb = v;
      } else if (v && typeof v === 'object' && typeof v.targetDb === 'number') {
        if (!c.real && c.peaks && c.peaks.length) {
          let pk = 0;
          for (let i = 0; i < c.peaks.length; i++) if (c.peaks[i] > pk) pk = c.peaks[i];
          if (pk > 1e-6) c.gainDb = Math.round(HX.clamp(v.targetDb - 20 * Math.log10(pk), -24, 24) * 10) / 10;
        }
      }
      if (HX.arrange) HX.arrange.dirty = true;
      HX.emit('param', { trackId: op.trackId, param: 'clipGain', key: op.key });
    },
    call: (op, v) => (v && typeof v === 'object' ? { tool: 'region_normalize', args: { regionId: op.key, targetDb: v.targetDb } } : null),
  };
  HX.normalizeRangeOk = (v) => typeof v === 'number' && Number.isFinite(v) && v >= -20 && v <= 0;
  HX.isVocalTrack = (t) => !!(t && t.role === 'vocal');
  HX.normalizeClip = async function (clipId) {
    const f = HX.findClip(clipId || S.ui.clipId);
    if (!f) { HX.toast('Select an audio clip to normalize'); return false; }
    const c = f.clip, t = f.track;
    if (c.kind !== 'audio') { HX.toast('Only audio clips can be normalized'); return false; }
    if (HX.editBlocked && HX.editBlocked()) { HX.toast(HX.editBlocked(), 3600); return false; }
    const h = HX.h;
    const id = 'hxNormDb';
    const inp = h('input#' + id + '.norm-input', { type: 'number', min: '-20', max: '0', step: '0.1', value: '-1.0', 'aria-describedby': id + 'Note' });
    const err = h('p.norm-err', { role: 'alert', hidden: true }, 'Enter a target peak between -20 and 0 dBFS.');
    const body = [
      h('div.norm-field', null, h('label', { for: id }, 'Target peak (dBFS)'), inp),
      err,
      h('p#' + id + 'Note.norm-note', null, 'Changes clip gain only, not the audio file.'),
    ];
    if (HX.isVocalTrack(t)) {
      body.push(h('p.norm-vocal', null, 'Note: vocallevel evens vocal lines better than normalizing. You can still normalize this clip if you want.'));
    }
    const p = HX.dialog({
      title: 'Normalize ' + c.name,
      body,
      cancel: false,
      buttons: [
        { label: 'Cancel', value: false, focus: true },
        { label: 'Normalize', value: true, kind: 'primary' },
      ],
    });
    const ov = typeof document !== 'undefined' && document.querySelector ? document.querySelector('.hx-confirm') : null;
    const okBtn = ov && ov.querySelector ? ov.querySelector('button.btn.primary') : null;
    const syncValid = () => {
      const v = inp.value === '' ? NaN : Number(inp.value);
      const ok = HX.normalizeRangeOk(v);
      err.hidden = ok;
      if (okBtn) okBtn.disabled = !ok;
    };
    if (inp.addEventListener) inp.addEventListener('input', syncValid);
    syncValid();
    const yes = await p;
    if (!yes) return false;
    const targetDb = inp.value === '' ? NaN : Number(inp.value);
    if (!HX.normalizeRangeOk(targetDb)) {
      HX.toast('Target peak must be between -20 and 0 dBFS');
      return false;
    }
    const rounded = Math.round(targetDb * 10) / 10;
    await HX.commit('Normalize ' + c.name + ' to ' + rounded.toFixed(1) + ' dBFS', [
      { trackId: t.id, param: 'regionNormalize', key: c.id, before: c.gainDb || 0, after: { targetDb: rounded } },
    ]);
    return true;
  };
  /* an import: the engine already did it (the files were copied); the op only carries its undo step */
  H.regionImport = {
    undo: 'insert file', imported: true,
    get: () => null, apply() {}, call: () => null,
    tracks: (op) => [op.trackId].concat((op.after && op.after.trackIds) || []),
  };
  /* a tempo map put on the session (the tempo map lane, its chat card, the empty-project drop's own buttons). The engine
     already did it and keeps the steps named in op.engineSteps; before / after are the page's picture of the map
     (captureTempoSnapshot), so an undo or a redo here only redraws: it never sends a new tempo */
  H.tempoMapApply = {
    undo: 'set tempo map', imported: true,
    tracks: () => HX.allTracks().filter((t) => t && !t.isMaster).map((t) => t.id),   // MIDI and follow-tempo audio move with the bars
    get: () => null, call: () => null,
    apply(op, v) { showTempoSnapshot(v); },
    done: async (op, v) => { showTempoSnapshot(v); await readTempoBack(); },
  };
  /* per-region effects (region_fx_*): add, remove and bypass are engine undo steps; parameter edits undo by re-sending before */
  async function relistClipFx(op) {
    const c = findC(op.key);
    if (c && c.real && HX.regionFx && HX.regionFx.isLive()) {
      await HX.regionFx.list(c).catch(() => {});
      if (HX.arrange) HX.arrange.dirty = true;
      HX.emit('select');
    }
  }
  H.regionFxAdd = {
    undo: 'add region effect',
    get: () => null,
    apply(op, v) {
      const c = findC(op.key); if (!c || (c.real && HX.regionFx && HX.regionFx.isLive())) return;
      if (v) {
        const added = HX.mockRegionFx && HX.mockRegionFx.add(op.key, v.plugin || v);
        if (added) op._addedId = added.id;
      } else if (HX.mockRegionFx) {
        const id = op._addedId || (c.fx && c.fx.length ? c.fx[c.fx.length - 1].id : null);
        if (id) HX.mockRegionFx.remove(op.key, id);
      }
      c.fxCount = (c.fx && c.fx.length) || 0;
      if (HX.arrange) HX.arrange.dirty = true;
      HX.emit('select');
    },
    call: (op, v) => (v ? { tool: 'region_fx_add', args: { region_id: op.key, plugin_id: v.pluginId } } : null),
    done: relistClipFx,
  };
  H.regionFxRemove = {
    undo: 'remove region effect',
    get: (op) => op.before,
    apply(op, v) {
      const c = findC(op.key); if (!c || (c.real && HX.regionFx && HX.regionFx.isLive())) return;
      c.fx = c.fx || [];
      if (v && v.fx) {
        const copy = Object.assign({}, v.fx, { params: (v.fx.params || []).map((p) => Object.assign({}, p)) });
        if (!c.fx.some((e) => e.id === copy.id)) c.fx.splice(Math.min(v.index || 0, c.fx.length), 0, copy);
      } else if (HX.mockRegionFx && op.before && op.before.fx) {
        HX.mockRegionFx.remove(op.key, op.before.fx.id);
      }
      c.fxCount = (c.fx && c.fx.length) || 0;
      if (HX.arrange) HX.arrange.dirty = true;
      HX.emit('select');
    },
    call: (op, v) => (!v ? { tool: 'region_fx_remove', args: { region_id: op.key, index: op.before.index } } : null),
    done: relistClipFx,
  };
  H.regionFxEnabled = {
    undo: 'toggle region effect',
    get: (op) => {
      const c = findC(op.key);
      const fx = c && c.fx && (c.fx.find((e) => e.id === op.fxId) || c.fx[op.fxIndex]);
      return fx ? !!fx.on : undefined;
    },
    apply(op, v) {
      const c = findC(op.key); if (!c || (c.real && HX.regionFx && HX.regionFx.isLive())) return;
      const fx = c.fx && (c.fx.find((e) => e.id === op.fxId) || c.fx[op.fxIndex]);
      if (fx) fx.on = !!v;
      HX.emit('select');
    },
    call: (op, v) => ({ tool: 'region_fx_set_enabled', args: { region_id: op.key, index: op.fxIndex, enabled: !!v } }),
    done: relistClipFx,
  };
  H.regionFxParam = {
    get: (op) => {
      const c = findC(op.key);
      const fx = c && c.fx && (c.fx.find((e) => e.id === op.fxId) || c.fx[op.fxIndex]);
      const p = fx && fx.params && fx.params[op.pIdx];
      return p ? p.v : undefined;
    },
    apply(op, v) {
      const c = findC(op.key); if (!c) return;
      const fx = c.fx && (c.fx.find((e) => e.id === op.fxId) || c.fx[op.fxIndex]);
      const p = fx && fx.params && fx.params[op.pIdx];
      if (p) p.v = Math.max(p.min, Math.min(p.max, Number(v)));
      HX.emit('select');
    },
    call: (op, v) => ({ tool: 'region_fx_set_parameter', args: { region_id: op.key, index: op.fxIndex, control: op.control, value: v } }),
  };

  HX.isRegionOp = (op) => !!H[op.param] && !H[op.param].storeOwned;
  /* an op whose undo is the engine's own (session_undo), not re-sending the "before" value */
  HX.engineUndoOp = (op) => HX.mcp.connected && !!H[op.param] && (H[op.param].undo !== undefined)
    && (op.param !== 'clipGain' || op.gone || !!(findC(op.key) || {}).real)
    && (op.param !== 'timeTracks' || (Array.isArray(op.engineSteps) && op.engineSteps.length > 0));
  HX.describeRegionOp = function (op) {
    const h = H[op.param]; if (!h || h.storeOwned) return null;
    const d = h.call && h.call(op, op.after);
    return d || { tool: op.param === 'regionImport' ? 'session_import_audio' : '(local)', args: {} };
  };
  /* Lock Envelopes off: the automation under clips that are moved or duplicated goes with them, in the same Undo step.
     The clips of one edit are taken together: the lines are read before its first op and written after its last. */
  const follows = new WeakMap();
  HX.on('edit', (entry) => {
    const A = HX.auto, ops = ((entry && entry.ops) || []).filter((o) => o && (o.param === 'regionMove' || o.param === 'regionDuplicate') && o.after && (findC(o.key) || {}).real !== false);
    if (!ops.length || !HX.mcp.connected || !A || !A.isLocked || A.isLocked() || !HX.timeOps || !HX.timeOps.readClipLines) return;
    const all = { moves: new Map(), failed: new Set(), last: ops[ops.length - 1] };
    ops.forEach((o) => {
      const dup = o.param === 'regionDuplicate', c = findC(o.key) || (o.after && o.after.clip);
      const from = dup ? o.trackId : (o.before && o.before.trackId) || o.trackId, old = dup ? c && c.start : o.before && o.before.start;
      const m = { from, to: dup ? o.trackId : o.after.trackId || from, old, now: o.after.start, len: c && c.len, copy: dup };
      if ([m.old, m.now, m.len].every(Number.isFinite) && m.len > 0 && (m.from !== m.to || Math.abs(m.old - m.now) > 1e-6)) all.moves.set(o, m);
    });
    if (all.moves.size) ops.forEach((o) => follows.set(o, all));
  });
  HX.sendRegionOp = async function (op, value) {
    const all = value === op.after ? follows.get(op) : null;
    if (!all) return sendRegionOp(op, value);
    follows.delete(op);
    if (!all.read) all.read = await HX.timeOps.readClipLines([...all.moves.values()]).catch(() => null) || {};
    let r = null, bad = null;
    try { r = await sendRegionOp(op, value); } catch (e) { bad = e; if (all.moves.has(op)) all.failed.add(all.moves.get(op)); else all.failed.add(op); }
    if (!bad) all.done = op;
    if (op === all.last && all.done && all.read.lines && all.read.lines.length) {
      const at = all.done, steps = Array.isArray(at.engineSteps) ? at.engineSteps : [H[at.param].undo];
      const left = await HX.timeOps.writeClipLines(all.read, all.failed, async (tool, args) => { const x = await HX.mcp.call(tool, args); steps.push('write automation'); at.engineSteps = steps; return x; });
      if (left.length) HX.toast('The clip moved, but its automation stayed: ' + left.join(', '), 6000);
    }
    if (bad) throw bad;
    return r;
  };
  const wroteLines = (ops) => ops.some((o) => Array.isArray(o.engineSteps) && o.engineSteps.includes('write automation'));
  const showLines = async () => { if (HX.auto && HX.auto.reloadShown) await HX.auto.reloadShown().catch(() => {}); };
  const sendRegionOp = async function (op, value) {
    const h = H[op.param];
    if (h && typeof h.send === 'function') return h.send(op, value);
    const d = h.call(op, value);
    if (!d) return null;
    if (!HX.mcp.connected) { HX.log('mock', d.tool + ' ' + JSON.stringify(d.args)); return null; }
    const c = findC(op.key);
    if (c && !c.real) { HX.log('err', d.tool + ' skipped: mock clip'); return null; }
    if (op.param === 'regionReverse' && c) {
      c._revPending = { target: !!value, until: Date.now() + 15000 };
    }
    const r = await HX.mcp.call(d.tool, d.args);
    if (h.done) await h.done(op, value, r);                  // read back what the engine did (an automation lane: js/automation.js)
    if (op.param === 'regionFades' && r && r.fadeIn) {       // the engine's own fade lengths (it keeps at least 64 samples)
      const c2 = findC(op.key); if (c2) { c2.fadeIn = s2b(r.fadeIn.lengthSamples); c2.fadeOut = s2b(r.fadeOut.lengthSamples); rememberFades(c2); }
    }
    return r;
  };
  const opTracks = (ops) => ops.flatMap((o) => (H[o.param] && H[o.param].tracks ? H[o.param].tracks(o) : [o.trackId])).filter(Boolean);
  HX.engineOpTracks = (op) => opTracks([op]);
  HX.afterEngineOps = async function (ops) {
    /* a clip-gain edit: its gain read back from the engine (region_get_info) */
    for (const o of ops) if (o.param === 'clipGain') { const c = findC(o.key); if (c && c.real) await readGain(c).catch(() => {}); }
    const rops = ops.filter((o) => HX.engineUndoOp(o) && o.param !== 'clipGain');
    if (!rops.length) return;
    if (rops.some((o) => o.param === 'regionImport')) return reloadKeepingHistory();
    if (wroteLines(rops)) await showLines();
    return HX.refreshRegions(opTracks(rops), { fromEngineOp: true });
  };

  /* the engine does not undo track creation: the tracks an import made are removed again when the undo left them empty */
  async function dropImportTracks(ops) {
    let gone = 0;
    for (const o of ops) {
      if (o.param !== 'regionImport' || !o.after) continue;
      for (const id of o.after.trackIds || []) {
        const t = HX.track(id);
        if (!t || (t.clips && t.clips.length)) continue;
        if (HX.mcp && HX.mcp.connected && t.real !== false) {
          try { await HX.mcp.call('track_remove', { track_id: id, confirm: true }); gone++; } catch (e) { HX.log('err', 'track_remove · ' + e.message); }
        } else if (S.session && Array.isArray(S.session.tracks)) {
          const idx = S.session.tracks.findIndex((x) => x && x.id === id);
          if (idx >= 0) { S.session.tracks.splice(idx, 1); gone++; }
        }
      }
    }
    if (gone) {
      if (HX.mcp && HX.mcp.connected) await reloadKeepingHistory();
      else {
        if (HX.arrange) { if (HX.arrange.invalidateRows) HX.arrange.invalidateRows(); HX.arrange.dirty = true; }
        if (HX.renderArrangeHeaders) HX.renderArrangeHeaders();
        HX.emit('session');
      }
    }
  }
  /* the tempo an empty-project import set: its engine steps are in the import's own op.engineSteps, so the engine has
     already taken them back (or done them again). Only the page's picture follows here: sending the old tempo would be a
     new engine step, which breaks the next undo and empties the engine's redo. */
  async function restoreImportTempo(ops, dir) {
    for (const o of ops) {
      const ta = o.param === 'regionImport' && o.after && o.after.tempoApplied;
      if (!ta) continue;
      showTempoSnapshot(dir === 'undo' ? ta.before : ta.after);
      const lane = HX.tempoMapLane;
      if (dir === 'undo') { if (lane && typeof lane.clearMap === 'function') lane.clearMap(); }
      else if (lane && ta.map && typeof lane.loadFromResult === 'function') lane.loadFromResult(ta.map, { silent: true });
      await readTempoBack();
    }
  }
  /* The undo of an import removes the tracks it had made, and the engine's own redo would put the clips on those: tracks
     that are gone. So its redo brings the files in once more. The engine forgets its other undone steps with that, and
     the edits that followed name the old tracks, so those can't be redone. */
  const importTracksGone = (o) => {
    const ids = (o.param === 'regionImport' && o.after && o.after.trackIds) || [];
    return ids.length > 0 && !ids.some((id) => HX.track(id));
  };
  async function importAgain(o) {
    const a = o.after;
    const before = new Set(HX.allTracks().map((t) => t.id));
    HX.mcp._importing = (HX.mcp._importing || 0) + 1;
    let r;
    try {
      r = await HX.mcp.call('session_import_audio', { paths: a.paths, position_samples: a.position || 0, mode: 'new_tracks' }, { timeoutMs: 600000 });
    } finally { HX.mcp._importing--; }
    if (!r || !r.imported || !r.imported.length) {
      const f = r && r.failed && r.failed[0];
      throw new Error(HX.cleanEngineError((f && (f.error || f.reason)) || 'the files could not be read again'));
    }
    if (HX.engineJob) HX.engineJob.pruneRedo(); else S.future.length = 0;
    o.engineSteps = ['insert file'];
    await reloadKeepingHistory();
    a.trackIds = HX.allTracks().filter((t) => !before.has(t.id)).map((t) => t.id);
    o.trackId = a.trackIds[0] || o.trackId;
    if (a.insertBelowTrackId && a.trackIds.length) await reorderTracksBelow(a.trackIds, a.insertBelowTrackId);
    const put = a.tempoApplied && a.tempoApplied.put;
    if (put) {
      const t = await applyEngineTempoPoints(put.points, put.meters, put.bpm, { fromEmptyDrop: true });
      o.engineSteps = o.engineSteps.concat(t.steps);
      await restoreImportTempo([o], 'redo');
    }
  }
  /* undo / redo of the engine ops of one history entry, one engine step at a time; each step's name is checked
     against the op, and when it does not match (someone else changed the session since) it is put back */
  HX.engineUndo = async function (entry, dir) {
    const all = entry.ops.filter(HX.engineUndoOp), eops = all.filter((o) => !o.gone);   // o.gone: of a track that was deleted (js/live.js)
    if (!all.length) return true;
    if (dir === 'redo' && all.length === 1 && eops.length === 1 && importTracksGone(eops[0])) {
      try { await importAgain(eops[0]); return true; } catch (e) {
        HX.toast('Not redone: ' + e.message, 4200); HX.log('err', 'redo of an import · ' + e.message);
        return false;
      }
    }
    const steps0 = dir === 'undo' ? [...all].reverse() : all, seq = steps0.filter((o) => !o.gone);
    const tool = dir === 'undo' ? 'session_undo' : 'session_redo', back = dir === 'undo' ? 'session_redo' : 'session_undo';
    let done = 0, bad = null;
    /* one engine step per op, or the steps it recorded when it was sent (op.engineSteps: a paste that carved, ...) */
    const steps = [];
    for (const o of steps0) {
      const h = H[o.param];
      /* an op the engine keeps as several steps names them all, last step first (h.undo as an array: a new region and its
         notes); an op that recorded its steps as it sent them (op.engineSteps, in send order) uses those instead */
      const w = typeof h.undo === 'function' ? h.undo(o, o.after) : h.undo;
      const lastFirst = Array.isArray(o.engineSteps) ? [...o.engineSteps].reverse() : (Array.isArray(w) ? w : [w]);
      (dir === 'undo' ? lastFirst : [...lastFirst].reverse()).forEach((n) => steps.push(n));
    }
    const STEP_ALIASES = {
      'copy region': ['copy region', 'copy region to sample', 'copy region to bbt', 'paste', 'paste region', 'duplicate region'],
      'remove region': ['remove region', 'delete region', 'remove'],
      'resize region': ['resize region', 'trim region', 'resize'],
      'move region': ['move region', 'move region to sample', 'move'],
      'split region': ['split region', 'split'],
      'capture cue to arrangement': ['capture cue to arrangement', 'capture cue', 'copy region'],
      'set tempo map': ['set tempo map', 'tempo map'],
      'set meter': ['set meter', 'meter'],
    };
    const stepMatches = (want, got) => {
      if (!want) return true;
      const w = String(want).toLowerCase();
      const g = String(got || '').toLowerCase();
      if (g === w) return true;
      const al = STEP_ALIASES[w];
      return !!(al && al.some((a) => g === a || g.includes(a)));
    };
    let passed = 0;
    for (let i = 0; i < steps.length; i++) {
      const want = steps[i];
      let r;
      try { r = await HX.mcp.call(tool, { count: 1 }); } catch (e) { bad = e.message; break; }
      const moved = dir === 'undo' ? r.undoDepthAfter < r.undoDepthBefore : r.redoDepthAfter < r.redoDepthBefore;
      const name = dir === 'undo' ? r.nextRedo : r.nextUndo;
      if (moved && HX.passesStep && HX.passesStep(name, want)) { done++; passed++; i--; continue; }   // the loop was moved after this edit
      if (!moved) { bad = 'the engine has nothing to ' + (dir === 'undo' ? 'undo' : 'redo'); break; }
      if (want && !stepMatches(want, name)) {
        await HX.mcp.call(back, { count: 1 }).catch(() => {});
        bad = 'the engine’s last step is “' + name + '”, not this edit';
        break;
      }
      done++;
    }
    if (bad && done) await HX.mcp.call(back, { count: done }).catch(() => {});
    if (!eops.length) { if (bad) entry.ops = entry.ops.filter((o) => !o.gone); return true; }   // nothing of this entry itself is the engine's
    if (!bad && passed && HX.liveEngine && HX.liveEngine.readLoop) await HX.liveEngine.readLoop();
    /* an older engine does not report fades: the view puts the undone (or redone) lengths back itself;
       custom fade shapes are always restored from op history because region_get_info does not carry shapes */
    if (!bad) for (const o of seq) if (o.param === 'regionFades') {
      const val = dir === 'undo' ? o.before : o.after;
      if (!engineFades) H.regionFades.apply(o, val);
      else if (val) {
        const c = findC(o.key);
        if (c) {
          if (val.shapeIn !== undefined) c.fadeInShape = val.shapeIn;
          if (val.shapeOut !== undefined) c.fadeOutShape = val.shapeOut;
          rememberFades(c);
        }
      }
    }
    /* no engine tool reads envelope points back: the view puts the undone (or redone) line back itself */
    if (!bad) for (const o of seq) if (o.param === 'regionEnvelope') HX.setLocal(o, dir === 'undo' ? o.before : o.after);
    if (!bad) for (const o of seq) if (H[o.param].done) await H[o.param].done(o, dir === 'undo' ? o.before : o.after);   // a refused step changed nothing: the caches keep what they had
    if (eops.some((o) => o.param === 'regionImport')) {
      await reloadKeepingHistory();
      if (!bad) {
        if (dir === 'undo') await dropImportTracks(eops);
        await restoreImportTempo(eops, dir);
      }
    }
    else {
      if (wroteLines(eops) && eops.every((o) => o.param !== 'timeTracks')) await showLines();
      await HX.refreshRegions(opTracks(eops), { fromUndo: true });
    }
    if (bad) { HX.toast('Not ' + (dir === 'undo' ? 'undone' : 'redone') + ': ' + bad, 4200); HX.log('err', tool + ' · ' + bad); return false; }
    return true;
  };

  /* Serialize loadFromEngine and preserve S.history / S.future during reloadKeepingHistory and post-trackAdd poll window */
  let rawLoadFromEngine = HX.loadFromEngine;
  let loadQueue = Promise.resolve();
  let loadInflight = null;
  let reloadKeepDepth = 0;
  let preserveHistoryUntil = 0;
  HX.preserveHistoryWindow = function (ms) {
    preserveHistoryUntil = Math.max(preserveHistoryUntil, Date.now() + (Number(ms) || 3500));
  };
  async function runGuardedLoad() {
    if (typeof rawLoadFromEngine !== 'function') return S.session;
    const preserveNow = () => reloadKeepDepth > 0 || Date.now() < preserveHistoryUntil || (HX.editBusy && HX.editBusy());
    const wasPreserving = preserveNow();
    const prevHoldingRec = wasPreserving && S.session && S.session.holdingRegions
      ? Object.assign({}, S.session.holdingRegions)
      : null;
    const histRef = S.history, futRef = S.future;
    const z = S.ui && S.ui.zoom, sx = S.ui && S.ui.scrollX, tid = S.ui && S.ui.trackId;
    if (wasPreserving && !keep) {
      keep = new Map(HX.allTracks().flatMap((t) => (t.clips || []).map((c) => [c.id, c])));
    }
    inGuardedLoad++;
    preserveLoadActive = wasPreserving;
    savedHoldingRecord = prevHoldingRec;
    lastDiscoveredHoldings = [];
    let res;
    try {
      res = await rawLoadFromEngine.apply(HX, arguments);
    } finally {
      inGuardedLoad--;
      preserveLoadActive = false;
      savedHoldingRecord = null;
      keep = null;
      if (wasPreserving || preserveNow()) {
        if (Array.isArray(histRef)) S.history = histRef;
        if (Array.isArray(futRef)) S.future = futRef;
        if (prevHoldingRec && S.session) S.session.holdingRegions = Object.assign({}, prevHoldingRec);
        if (S.ui) {
          if (z != null) S.ui.zoom = z;
          if (sx != null) S.ui.scrollX = sx;
          if (tid && HX.track && HX.track(tid)) S.ui.trackId = tid;
        }
        HX.emit && HX.emit('history');
        HX.emit && HX.emit('select');
      }
    }
    if (!wasPreserving && !preserveNow() && HX.timeOps && typeof HX.timeOps.cleanupOnSessionOpen === 'function') {
      await HX.timeOps.cleanupOnSessionOpen(lastDiscoveredHoldings).catch(() => {});
    }
    return res;
  }
  function guardedLoadFromEngine() {
    const args = arguments;
    const p = loadQueue.then(() => runGuardedLoad.apply(null, args), () => runGuardedLoad.apply(null, args));
    loadQueue = p.catch(() => {});
    loadInflight = p;
    return p.finally(() => { if (loadInflight === p) loadInflight = null; });
  }
  if (HX.loadFromEngine) {
    Object.defineProperty(HX, 'loadFromEngine', {
      configurable: true,
      enumerable: true,
      get() { return guardedLoadFromEngine; },
      set(fn) { rawLoadFromEngine = fn; },
    });
  }
  const wrapHistoryAction = (orig) => function () {
    if (typeof orig !== 'function') return Promise.resolve();
    if (!loadInflight) return orig.apply(this, arguments);
    const args = arguments;
    return loadInflight.catch(() => {}).then(() => orig.apply(HX, args));
  };
  if (typeof HX.undo === 'function') HX.undo = wrapHistoryAction(HX.undo);
  if (typeof HX.redo === 'function') HX.redo = wrapHistoryAction(HX.redo);

  /* new tracks (an import) need the session read again; keep the history and the view where they are */
  HX.reloadKeepingHistory = () => reloadKeepingHistory();   // js/arrange.js reads the tracks again after its own Add track
  async function reloadKeepingHistory() {
    const hist = S.history, fut = S.future, z = S.ui.zoom, sx = S.ui.scrollX, tid = S.ui.trackId;
    const loopOn = !!(S.session && S.session.loop && S.session.loop.on);
    HX.preserveHistoryWindow(3500);
    keep = new Map(HX.allTracks().flatMap((t) => ((t && t.clips) || []).map((c) => [c.id, c])));   // the regions already read keep their peaks
    reloadKeepDepth++;
    try { await HX.loadFromEngine(); } finally { reloadKeepDepth--; keep = null; }
    S.history = hist; S.future = fut;
    /* Loop switched on while stopped is only known here (js/transport.js toggleLoop): new tracks don't switch it off */
    if (loopOn && S.session && S.session.loop && !S.session.loop.on && !(HX.T && HX.T.playing)) { S.session.loop.on = true; HX.emit('transport'); }
    S.ui.zoom = z; S.ui.scrollX = sx; if (HX.track(tid)) S.ui.trackId = tid;
    if (HX.arrange) HX.arrange.dirty = true;
    HX.emit('history'); HX.emit('select');
  }

  /* ── import ──
     paths: absolute paths the engine can read. A drop from the Finder sends each file to the app first
     (POST /api/daw/upload: a browser page never sees a dropped file's path), then imports the saved copy. */
  HX.uploadForImport = async function (file, onProgress) {
    const tok = window.HX_TOKEN && !/^__/.test(window.HX_TOKEN) ? window.HX_TOKEN : '';
    if (!tok) throw new Error('open this page from HypnoDAW to import');
    return new Promise((resolve, reject) => {
      const x = new XMLHttpRequest();
      x.open('POST', '/api/daw/upload?name=' + encodeURIComponent(file.name));
      x.setRequestHeader('X-Hypnomix', tok);
      x.setRequestHeader('Content-Type', 'application/octet-stream');
      x.upload.onprogress = (e) => { if (e.lengthComputable && onProgress) onProgress(e.loaded / e.total); };
      x.onload = () => { let j = {}; try { j = JSON.parse(x.responseText); } catch (e) {} x.status === 200 ? resolve(j) : reject(new Error(j.error || 'HTTP ' + x.status)); };
      x.onerror = () => reject(new Error('the app did not answer'));
      x.send(file);
    });
  };
  /* MIDI is not audio: the engine refuses it on purpose (a real MIDI import is not here yet), so the page says so first */
  HX.isMidiFile = (p) => /\.(mid|midi|smf)$/i.test(String(p));
  HX.midiRefusal = (p) => 'MIDI files can’t be imported here yet (audio only): ' + String(p).split(/[\\/]/).pop();
  HX.cleanEngineError = (m) => String(m).replace(/\s*\(-?\d+\)\s*$/, '');

  /* Nobody has chosen a tempo here: no tempo or time signature set by hand (transport, tempo lane, a detected tempo, a
     MIDI knob, the Groove Drummer), nothing but the plain 120 BPM in 4/4 a new session starts with, and not a session
     that was made earlier and opened again (its 120 may be a choice, and nothing in the file says otherwise). */
  function tempoIsUntouched() {
    const sess = S && S.session;
    if (!sess || sess._userSetTempo || sess._userSetMeter) return false;
    if (HX.engineState && HX.engineState.created === false) return false;
    const plainBpm = (v) => v == null || Math.abs(Number(v) - 120) < 0.005;
    const plainMeter = (n, d) => (n == null || Number(n) === 4) && (d == null || Number(d) === 4);
    if (!plainBpm(sess.tempo)) return false;
    if (Array.isArray(sess.meter) && !plainMeter(sess.meter[0], sess.meter[1])) return false;
    const map = HX.grid && HX.grid.map;
    const tempos = (map && Array.isArray(map.tempos)) ? map.tempos : [], meters = (map && Array.isArray(map.meters)) ? map.meters : [];
    if (tempos.length > 1 || meters.length > 1) return false;
    if (tempos.length && !plainBpm(tempos[0].bpm)) return false;
    if (meters.length && !plainMeter(meters[0].divisionsPerBar, meters[0].noteValue)) return false;
    return true;
  }
  /* every clip on the tracks is one of these (none given: there are no clips) */
  function onlyTheseClips(ids) {
    const tracks = S && S.session && Array.isArray(S.session.tracks) ? S.session.tracks : [];
    return tracks.every((tr) => !tr || tr.isMaster || tr.isReturn || !Array.isArray(tr.clips) || tr.clips.every((c) => !!(ids && ids.has(c.id))));
  }
  /* Empty-project tempo mapping check (strict Update 6 rule):
     ONLY true when there are zero audio/MIDI clips AND no tempo or meter anyone chose (empty tracks still count as empty). */
  HX.isProjectEmptyForTempoDrop = () => tempoIsUntouched() && onlyTheseClips(null);

  function captureTempoSnapshot() {
    const sess = S && S.session ? S.session : {};
    return {
      tempo: typeof sess.tempo === 'number' && isFinite(sess.tempo) && sess.tempo > 0 ? sess.tempo : 120,
      meter: Array.isArray(sess.meter) && sess.meter.length >= 2 ? [Number(sess.meter[0]) || 4, Number(sess.meter[1]) || 4] : [4, 4],
      map: HX.grid && HX.grid.map ? JSON.parse(JSON.stringify(HX.grid.map)) : null,
      userSetTempo: !!sess._userSetTempo,
      userSetMeter: !!sess._userSetMeter,
    };
  }

  function hasEngineTool(name) {
    if (!HX.mcp) return false;
    if (typeof HX.mcp.has === 'function') return !!HX.mcp.has(name);
    return Array.isArray(HX.mcp.tools) && HX.mcp.tools.includes(name);
  }

  /* points as tempo_set_points takes them. It refuses a point with both a bar and a time, so the times the analysis
     adds for the grid stay here. */
  const engineTempoPoint = (p, i, all) => {
    const o = { bar: p.bar || 1, beat: p.beat || 1, bpm: Math.max(20, Math.min(400, Number(p.bpm) || 120)) };
    if (i < all.length - 1 && typeof p.bpm_end === 'number' && Math.abs(p.bpm_end - p.bpm) > 1e-4) o.bpm_end = Math.max(20, Math.min(400, p.bpm_end));
    return o;
  };
  const engineMeter = (m) => ({
    bar: m.bar || 1,
    divisions_per_bar: m.divisions_per_bar || m.divisionsPerBar || 4,
    note_value: m.note_value || m.noteValue || 4,
  });
  const meterBar = (m) => (m.bbt && m.bbt.bar) || m.bar || 1;

  /* the page's picture of a tempo map: readout, grid, tempo lane. Nothing is sent. */
  function showTempoMap(pts, meters, fallbackBpm, opts) {
    const bpm = Math.round((Number(pts[0].bpm) || Number(fallbackBpm) || 120) * 100) / 100;
    /* the readout first: it works out where the playhead is from the tempo that was there */
    if (HX.tempo && typeof HX.tempo.applyLocalBpm === 'function') HX.tempo.applyLocalBpm(bpm);
    if (S && S.session) {
      /* a song that starts on a pickup: its short first bar is not what the song is in (js/tempogrid.js) */
      const asMap = { meters: meters.map((m) => { const e = engineMeter(m); return { bar: e.bar, divisionsPerBar: e.divisions_per_bar, noteValue: e.note_value }; }) };
      const m0 = engineMeter(meters[0]);
      S.session.tempo = bpm;
      S.session.meter = (HX.grid && HX.grid.songMeter && HX.grid.songMeter(asMap)) || [Number(m0.divisions_per_bar), Number(m0.note_value)];
      const sig = HX.$ && HX.$('#timeSig');
      if (sig) sig.textContent = S.session.meter[0] + ' / ' + S.session.meter[1];
    }
    const gridMap = {
      tempos: pts.map((p) => ({
        time: typeof p.time === 'number' ? p.time : 0,
        bbt: { bar: p.bar || 1, beat: p.beat || 1 },
        bpm: p.bpm,
        bpmEnd: typeof p.bpm_end === 'number' ? p.bpm_end : p.bpm,
        ramped: !!(p.ramped || (typeof p.bpm_end === 'number' && Math.abs(p.bpm_end - p.bpm) > 1e-4)),
      })),
      meters: meters.map((m) => ({
        bar: m.bar || 1,
        divisionsPerBar: m.divisions_per_bar || m.divisionsPerBar || 4,
        noteValue: m.note_value || m.noteValue || 4,
      })),
    };
    if (HX.grid && typeof HX.grid.set === 'function') HX.grid.set(gridMap);
    if (HX.auto && HX.auto.tempo) {
      HX.auto.tempo.points = gridMap.tempos.map((p) => ({
        time: p.time,
        bar: p.bbt.bar,
        beat: p.bbt.beat,
        bpm: p.bpm,
        bpmEnd: p.bpmEnd,
        ramped: p.ramped,
      }));
      HX.auto.tempo.loaded = true;
      if (HX.auto.refreshHeaders) HX.auto.refreshHeaders();
    }
    if (HX.arrange) HX.arrange.dirty = true;
    HX.emit('tempo', { fromEmptyDrop: !!(opts && opts.fromEmptyDrop) });
  }
  /* the grid as the engine keeps it (its own times for every bar) */
  async function readTempoBack() {
    if (HX.mcp && HX.mcp.connected && hasEngineTool('tempo_get_map') && HX.grid && typeof HX.grid.load === 'function') {
      try { await HX.grid.load(); } catch (_) {}
    }
    HX.emit('tempo-change', { tempo: S.session && S.session.tempo, meter: S.session && S.session.meter });
  }
  function snapshotMap(snap) {
    const m = snap.map || {};
    const pts = Array.isArray(m.tempos) && m.tempos.length
      ? m.tempos.map((p) => ({
          bar: (p.bbt && p.bbt.bar) || p.bar || 1,
          beat: ((p.bbt && p.bbt.beat) || p.beat || 1) + ((p.bbt && p.bbt.ticks) || 0) / 1920,
          bpm: p.bpm,
          ...(typeof p.time === 'number' ? { time: p.time } : {}),
          ...(p.ramped && typeof p.bpmEnd === 'number' ? { bpm_end: p.bpmEnd, ramped: true } : {}),
        }))
      : [{ bar: 1, beat: 1, bpm: snap.tempo || 120 }];
    const meters = Array.isArray(m.meters) && m.meters.length
      ? m.meters.map((x) => engineMeter(Object.assign({}, x, { bar: (x.bbt && x.bbt.bar) || x.bar || 1 })))
      : [{ bar: 1, divisions_per_bar: (snap.meter && snap.meter[0]) || 4, note_value: (snap.meter && snap.meter[1]) || 4 }];
    return { pts, meters };
  }
  function showTempoSnapshot(snap) {
    if (!snap) return;
    const { pts, meters } = snapshotMap(snap);
    showTempoMap(pts, meters, snap.tempo);
    if (S && S.session) {
      S.session._userSetTempo = !!snap.userSetTempo;
      S.session._userSetMeter = !!snap.userSetMeter;
    }
  }

  /* the time signatures the engine has now */
  async function metersInEngine() {
    if (hasEngineTool('tempo_get_map')) {
      try { const m = await HX.mcp.call('tempo_get_map', {}, { quiet: true }); if (m && Array.isArray(m.meters)) return m.meters; } catch (_) {}
    }
    return (HX.grid && HX.grid.map && HX.grid.map.meters) || [];
  }

  /* where every clip sits, in seconds: what a tempo change moved is the difference */
  function clipTimes() {
    const at = new Map();
    for (const t of HX.allTracks()) {
      if (!t || t.isMaster) continue;
      for (const c of t.clips || []) at.set(c.id, { kind: c.kind, list: t.clips, s: HX.beatsToSec(c.start || 0), l: HX.beatsToSec(c.len || 0) });
    }
    return at;
  }
  /* Send a tempo map to the engine and show it. Answers what the engine really did: { steps (its undo steps, in the order
     they were made), audio, midi (clips that moved or were re-stretched) }. A map that is refused half way is taken back. */
  async function applyEngineTempoPoints(enginePoints, engineMeters, fallbackBpm, opts) {
    const pts = Array.isArray(enginePoints) && enginePoints.length
      ? enginePoints
      : [{ bar: 1, beat: 1, bpm: Math.round((Number(fallbackBpm) || 120) * 100) / 100 }];
    const meters = Array.isArray(engineMeters) && engineMeters.length
      ? engineMeters
      : [{ bar: 1, divisions_per_bar: 4, note_value: 4 }];
    const out = { steps: [], audio: 0, midi: 0 };
    const live = !!(HX.mcp && HX.mcp.connected);
    const was = live ? clipTimes() : null;
    const follow = new Set();
    if (live) {
      const did = (r, name) => {
        out.steps.push(name);
        ((r && r.followRegions) || []).forEach((g) => follow.add(String((g && (g.regionId || g.id)) || g)));
      };
      try {
        /* The bars first: a tempo point is given by its bar and beat, and those are counted in the time signatures. New
           tempo points leave the old time signature changes where they are, so the ones this map does not have go. */
        if (hasEngineTool('tempo_set_meter')) {
          const want = new Map(meters.map((m) => [m.bar || 1, engineMeter(m)]));
          const now = await metersInEngine();
          for (const m of now) {
            const bar = meterBar(m);
            if (bar > 1 && !want.has(bar)) did(await HX.mcp.call('tempo_set_meter', { bar, remove: true }), 'set meter');
          }
          for (const m of want.values()) {
            const is = now.find((x) => meterBar(x) === m.bar);
            if (is && is.divisionsPerBar === m.divisions_per_bar && is.noteValue === m.note_value) continue;   // it is there: no empty undo step
            did(await HX.mcp.call('tempo_set_meter', m), 'set meter');
          }
        }
        if (hasEngineTool('tempo_set_points')) {
          did(await HX.mcp.call('tempo_set_points', { mode: 'replace-all', points: pts.map(engineTempoPoint) }), 'set tempo map');
        }
      } catch (e) {
        if (out.steps.length) await HX.mcp.call('session_undo', { count: out.steps.length }).catch((x) => HX.log('err', 'session_undo · ' + x.message));
        throw e;
      }
    }
    /* a tempo typed while an automatic one was on its way stays on show */
    const typed = !!(opts && opts.fromEmptyDrop && S.session && (S.session._userSetTempo || S.session._userSetMeter));
    if (!typed) showTempoMap(pts, meters, fallbackBpm, opts);
    await readTempoBack();
    if (live && was.size && typeof HX.refreshRegions === 'function') {
      await HX.refreshRegions(HX.allTracks().filter((t) => t && !t.isMaster).map((t) => t.id), { fromEngineOp: true });
      for (const [id, n] of clipTimes()) {
        const o = was.get(id);
        if (!o) continue;
        const moved = o.list !== n.list && (Math.abs(o.s - n.s) > 0.002 || Math.abs(o.l - n.l) > 0.002);   // only a track that was read again
        if (n.kind === 'midi') { if (moved) out.midi++; } else if (moved) follow.add(String(id));
      }
      out.audio = follow.size;
    }
    if (live && HX.liveEngine && typeof HX.liveEngine.readMarkers === 'function') await HX.liveEngine.readMarkers();
    return out;
  }

  /* what a new tempo did to the clips, in words */
  HX.tempoMovedText = function (r) {
    const n = (k, one, many) => k + ' ' + (k === 1 ? one : many);
    const parts = [];
    if (r && r.audio) parts.push(n(r.audio, 'follow-tempo audio clip was re-fitted', 'follow-tempo audio clips were re-fitted'));
    if (r && r.midi) parts.push(n(r.midi, 'MIDI clip moved with the bars', 'MIDI clips moved with the bars'));
    return parts.length ? parts.join(', ') : 'no clip was moved or stretched';
  };

  const inEditQueue = (fn) => (typeof HX.serial === 'function' ? HX.serial(fn) : fn());
  /* A tempo map put on the session by hand: one entry in Undo History, taken back by the engine's own steps. */
  function commitTempoMap(label, pts, meters, bpm, opts) {
    const why = HX.editBlocked && HX.editBlocked();
    if (why) return Promise.reject(new Error(why));
    return inEditQueue(async () => {
      const before = captureTempoSnapshot();
      const r = await applyEngineTempoPoints(pts, meters, bpm);
      const chosen = (opts && opts.chosen) || { userSetTempo: true, userSetMeter: true };
      S.session._userSetTempo = !!chosen.userSetTempo; S.session._userSetMeter = !!chosen.userSetMeter;
      const entry = {
        label, source: 'you', t: Date.now(),
        ops: [{ trackId: '__tempo', param: 'tempoMapApply', key: 'tempo', before, after: captureTempoSnapshot(), engineSteps: r.steps }],
      };
      S.history.push(entry); S.future = [];
      HX.emit('history'); HX.emit('edit', entry);
      return r;
    });
  }
  /* A tempo or a time signature typed, tapped or turned by hand (js/transport.js). HX.tempoEdit() keeps how it was;
     .sent(label, answer, step) puts the edit on the Undo list as soon as the engine has it, so that the list and the
     engine's own steps stay in one order; .shown() keeps how it looks once the page has read it back. A knob or a tap
     that sends many tempos in a row is one entry. */
  HX.tempoEdit = function (was) {
    const at = S.session, before = Object.assign(captureTempoSnapshot(), was);
    let op = null;
    return {
      sent(label, r, step) {
        if (S.session !== at || (r && r.undoable === false)) return;
        const last = S.history[S.history.length - 1], now = Date.now();
        if (last && last.tempoRun && last.label.split(':')[0] === label.split(':')[0] && now - last.t < 1200 && !S.future.length) {
          op = last.ops[0]; op.engineSteps.push(step); last.t = now; last.label = label;
        } else {
          op = { trackId: '__tempo', param: 'tempoMapApply', key: 'tempo', before, engineSteps: [step] };
          S.history.push({ label, source: 'you', t: now, tempoRun: true, ops: [op] }); S.future = [];
        }
        op.after = captureTempoSnapshot();
        HX.emit('history'); HX.emit('edit', S.history[S.history.length - 1]);
      },
      shown() { if (op && S.session === at) op.after = captureTempoSnapshot(); },
    };
  };
  HX.applyTempoMapToSession = (pts, meters, bpm, opts) => commitTempoMap((opts && opts.label) || 'Apply tempo map', pts, meters, bpm, opts);

  async function reorderTracksBelow(freshIds, belowTrackId) {
    if (!belowTrackId || !Array.isArray(freshIds) || !freshIds.length) return false;
    const tracks = S && S.session && Array.isArray(S.session.tracks) ? S.session.tracks : [];
    const freshSet = new Set(freshIds);
    const others = tracks.filter((tr) => tr && !freshSet.has(tr.id));
    const added = freshIds.map((id) => tracks.find((tr) => tr && tr.id === id)).filter(Boolean);
    const targetIdx = others.findIndex((tr) => tr.id === belowTrackId);
    if (targetIdx < 0 || !added.length) return false;
    const nextTracks = others.slice(0, targetIdx + 1).concat(added, others.slice(targetIdx + 1));
    const nextIds = nextTracks.map((tr) => tr.id);
    if (HX.mcp && HX.mcp.connected && hasEngineTool('track_reorder')) {
      try { await HX.mcp.call('track_reorder', { order: nextIds }); } catch (e) { HX.log('err', 'track_reorder · ' + e.message); }
    }
    S.session.tracks = nextTracks;
    if (HX.arrange) {
      if (HX.arrange.invalidateRows) HX.arrange.invalidateRows();
      HX.arrange.dirty = true;
    }
    if (HX.renderArrangeHeaders) HX.renderArrangeHeaders();
    HX.emit('session');
    return true;
  }

  function sortPathsByName(paths) {
    return (paths || []).slice().sort((a, b) => baseName(a).localeCompare(baseName(b), undefined, { numeric: true, sensitivity: 'base' }));
  }

  function formatSrNote(fileSr, sessSr) {
    if (!fileSr || !sessSr || Math.abs(fileSr - sessSr) < 10) return '';
    const fmt = (hz) => (hz / 1000).toFixed(hz % 1000 === 0 ? 0 : 1) + ' kHz';
    return 'converted ' + fmt(fileSr) + ' → ' + fmt(sessSr);
  }

  /* Explicit opt-in "Match song tempo" on a single audio clip (never automatic on drop). */
  HX.matchClipToSongTempo = async function (t, c, knownBpm) {
    if (!c || c.kind !== 'audio') return false;
    let clipBpm = Number(knownBpm || c.detectedBpm || c.clipBpm || 0);
    if (!(clipBpm > 0) && HX.api && typeof HX.api.post === 'function') {
      const p = c.sourcePath || c.path || c.source;
      if (p) {
        try {
          const pr = await HX.api.post('/api/daw/tempo-map/probe', { path: p, session_dir: (HX.songParts && HX.songParts.folder()) || null });
          if (pr && pr.bpm > 0) {
            clipBpm = Number(pr.bpm);
            c.detectedBpm = clipBpm;
          }
        } catch (_) {}
      }
    }
    if (!(clipBpm > 0)) {
      HX.toast('Could not detect a steady tempo in ' + (c.name || 'this clip'), 3600);
      return false;
    }
    if (HX.warpctl && typeof HX.warpctl.setSegBpm === 'function') {
      await HX.warpctl.setSegBpm(t, c, clipBpm);
      const songBpm = (S && S.session && S.session.tempo) || 120;
      HX.toast('Matched ' + (c.name || 'clip') + ' (~' + Math.round(clipBpm) + ' BPM) to song tempo (' + Math.round(songBpm) + ' BPM)', 4200);
      return true;
    }
    HX.toast('Live tempo matching needs a live-warp engine', 3400);
    return false;
  };

  /* Is the project still as the first file found it? The same session, that import still the last edit, no other import on
     its way, no clip but its own, and the tempo and time signature nobody chose. */
  const sessionId = () => (S.session ? (S.session.path || S.session.dir || '') + '|' + (S.session.name || '') : '');
  function tempoStillFree(ctx) {
    const now = captureTempoSnapshot(), was = ctx.beforeTempoState;
    return ctx.sessionId === sessionId()
      && S.history[S.history.length - 1] === ctx.entry && !S.future.length
      && !(HX.mcp && HX.mcp._importing > 0) && !HX.dragging
      && tempoIsUntouched() && onlyTheseClips(new Set((ctx.newAudioClips || []).map((c) => c.id)))
      && Math.abs(now.tempo - was.tempo) < 0.005 && now.meter[0] === was.meter[0] && now.meter[1] === was.meter[1];
  }

  /* where each imported file was put, in seconds: the song's bars are counted from there, not from 0:00. Several files on
     one track stand end to end in the order of the paths; on tracks of their own they start together. */
  function startsOf(paths, clips) {
    const at = (clips || []).map((c) => HX.beatsToSec(c.start || 0)).filter((s) => isFinite(s)).sort((a, b) => a - b);
    return paths.map((p, i) => Math.max(0, at.length === paths.length ? at[i] : (at[0] || 0)));
  }

  async function postImportTempoCheck(paths, opts, ctx) {
    if (!HX.api || typeof HX.api.post !== 'function' || !paths || !paths.length) return null;
    const sessDir = (HX.songParts && HX.songParts.folder()) || null;
    const sessSr = (S && S.session && S.session.sampleRate) || 48000;
    const metaByPath = new Map();
    if (Array.isArray(opts.fileMeta)) {
      opts.fileMeta.forEach((m) => { if (m && m.path) metaByPath.set(m.path, m); });
    }
    if (ctx.wasEmptyForTempo) {
      try {
        const ff = await HX.api.post('/api/daw/tempo-map/first-file', { paths, session_dir: sessDir, starts: startsOf(paths, ctx.newAudioClips) });
        if (!S.history.includes(ctx.entry)) return null;               // the import was undone, or another session is open
        if (!ff || !(ff.bpm > 0)) return null;
        /* The analysis takes a moment. A tempo typed, an edit made or a second file dropped meanwhile wins: this is asked
           again in the edit queue, where nothing can slip in between the question and the change. */
        const applied = await inEditQueue(async () => {
          if (!tempoStillFree(ctx)) return null;
          /* Ensure imported clips are NEVER warped or stretched — grid follows the audio! */
          (ctx.newAudioClips || []).forEach((c) => { c.warped = false; c.followTempo = false; });
          const r = await applyEngineTempoPoints(ff.engine_points, ff.engine_meters, ff.bpm, { fromEmptyDrop: true });
          /* the same entry as the import: one undo takes back the tempo, the time signature and the file */
          ctx.op.engineSteps = (ctx.op.engineSteps || ['insert file']).concat(r.steps);
          ctx.op.after.tempoApplied = {
            before: ctx.beforeTempoState, after: captureTempoSnapshot(), map: ff.map || null,
            put: { points: ff.engine_points, meters: ff.engine_meters, bpm: ff.bpm },
          };
          HX.emit('history');
          return r;
        });
        if (applied) {
          if (HX.tempoMapLane && typeof HX.tempoMapLane.loadFromResult === 'function' && ff.map) {
            HX.tempoMapLane.loadFromResult(ff.map, { silent: true });
          }
          const chosenName = ff.chosen_name || baseName(ff.chosen_path || paths[0]);
          const namePart = paths.length > 1 ? (chosenName + ' (of ' + paths.length + ' files)') : chosenName;
          const srNote = formatSrNote(ff.sample_rate || (metaByPath.get(paths[0]) && metaByPath.get(paths[0]).sample_rate), sessSr);
          const set = ctx.op.after.tempoApplied.after;
          /* the buttons stay up for a while: they do nothing once the tempo they talk about is gone */
          const change = async (label, said, pts, meters, bpm, opts) => {
            const now = captureTempoSnapshot();
            if (!S.history.includes(ctx.entry) || Math.abs(now.tempo - set.tempo) > 0.005 || now.userSetTempo || now.userSetMeter) {
              return HX.toast('The tempo has been changed since: left as it is', 3200);
            }
            try { await commitTempoMap(label, pts, meters, bpm, opts); HX.toast(said, 3200); } catch (e) { HX.toast('Could not set the tempo: ' + HX.cleanEngineError(e.message), 4200); }
          };
          const old = snapshotMap(ctx.beforeTempoState);
          const undoAction = {
            label: 'Undo',
            onClick: () => change('Put the previous tempo back', 'Restored previous tempo', old.pts, old.meters, ctx.beforeTempoState.tempo, { chosen: ctx.beforeTempoState }),
          };
          if (ff.steady) {
            const msg = 'Tempo set from ' + namePart + ': ' + Number(ff.bpm).toFixed(2).replace(/\.00$/, '') + ' BPM (fixed grid)' + (srNote ? ' · ' + srNote : '') + ctx.failNote;
            HX.toast(msg, 9000, { actions: [undoAction] });
          } else {
            const fixedBpm = Math.round(Number(ff.bpm) * 100) / 100;
            const keepFixedAction = {
              label: 'Keep a fixed tempo',
              onClick: () => change('Keep a fixed tempo', 'Tempo kept fixed at ' + fixedBpm + ' BPM', [{ bar: 1, beat: 1, bpm: fixedBpm }], ff.engine_meters, fixedBpm),
            };
            const msg = 'Tempo set from ' + namePart + ': ~' + Math.round(ff.bpm) + ' BPM (follows the playing)' + (srNote ? ' · ' + srNote : '') + ctx.failNote;
            HX.toast(msg, 10000, { actions: [undoAction, keepFixedAction] });
          }
          return { kind: 'empty_set_mapped', result: ff, toastShown: true };
        }
      } catch (e) {
        HX.log && HX.log('err', 'the tempo of the first file was not set: ' + e.message);
        return null;
      }
      /* not free any more: the rule for a project with its own grid, below */
    }

    /* Existing-grid rule (strict): NEVER change session tempo and NEVER auto-warp. Offer "Match song tempo" opt-in only. */
    try {
      const firstPath = paths[0];
      const pr = await HX.api.post('/api/daw/tempo-map/probe', { path: firstPath, session_dir: sessDir, detect_bpm: true });
      const songBpm = (S && S.session && Number(S.session.tempo)) || 120;
      const fileSr = (pr && pr.sample_rate) || (metaByPath.get(firstPath) && metaByPath.get(firstPath).sample_rate) || 0;
      const srNote = formatSrNote(fileSr, sessSr);
      const firstClipEntry = ctx.newAudioClips && ctx.newAudioClips[0] ? HX.findClip(ctx.newAudioClips[0].id) : null;
      if (pr && pr.bpm > 0) {
        (ctx.newAudioClips || []).forEach((c) => { c.detectedBpm = pr.bpm; });
        const diff = Math.abs(pr.bpm - songBpm);
        if (diff >= 3 && diff / Math.max(songBpm, 1) > 0.04) {
          const msg = 'This file is ~' + Math.round(pr.bpm) + ' BPM; the song is ' + Math.round(songBpm) + (srNote ? ' · ' + srNote : '') + ctx.failNote;
          const actions = [];
          if (firstClipEntry) {
            actions.push({
              label: 'Match song tempo',
              onClick: () => HX.matchClipToSongTempo(firstClipEntry.track, firstClipEntry.clip, pr.bpm),
            });
          }
          HX.toast(msg, 8000, { actions });
          return { kind: 'existing_grid_mismatch', probe: pr, toastShown: true };
        }
      }
      if (srNote) {
        HX.toast('Imported ' + baseName(firstPath) + ' · ' + srNote + ctx.failNote, 4500);
        return { kind: 'existing_grid_sr', probe: pr, toastShown: true };
      }
    } catch (_) {}
    return null;
  }

  HX.importAudio = async function (paths, opts) {
    opts = opts || {};
    if (HX.editBlocked()) throw new Error(HX.editBlocked());
    if (!HX.mcp.connected) throw new Error('importing needs the engine (connect first)');
    const t = (!opts.forceNewTracks && opts.trackId) ? HX.track(opts.trackId) : null;
    const toTrack = !!(t && t.real && t.kind === 'audio' && !opts.forceNewTracks);
    const mode = toTrack ? 'to_track' : 'new_tracks';
    const orderedPaths = (toTrack && paths.length > 1 && opts.endToEnd !== false)
      ? sortPathsByName(paths)
      : (paths || []).slice();

    const wasEmptyForTempo = !opts.skipAutoTempo && HX.isProjectEmptyForTempoDrop();
    const beforeTempoState = captureTempoSnapshot();
    const before = new Set(HX.allTracks().map((tr) => tr.id));
    const beforeClipIds = new Set(HX.allTracks().flatMap((trk) => (trk.clips || []).map((c) => c.id)));
    const sr = (S && S.session && S.session.sampleRate) || 48000;
    const atSamples = b2s(opts.beat || 0);
    const metaByPath = new Map();
    if (Array.isArray(opts.fileMeta)) {
      opts.fileMeta.forEach((m) => { if (m && m.path) metaByPath.set(m.path, m); });
    }

    const M = HX.mcp;
    M._importing = (M._importing || 0) + 1;
    let r;
    const engineSteps = [];
    try {
      if (toTrack && orderedPaths.length > 1 && opts.endToEnd !== false) {
        /* Place several files end to end from the drop point, in name order (never stacked at the same beat). */
        let curSamples = b2s(opts.beat || 0);
        const importedAll = [];
        const failedAll = [];
        for (let i = 0; i < orderedPaths.length; i++) {
          const p = orderedPaths[i];
          const prevIds = new Set((HX.track(t.id) && HX.track(t.id).clips || []).map((c) => c.id));
          const stepRes = await M.call('session_import_audio', {
            paths: [p],
            position_samples: Math.max(0, Math.round(curSamples)),
            mode: 'to_track',
            track_id: t.id,
          }, { timeoutMs: 600000 });
          const imp = (stepRes && stepRes.imported) || [];
          const fld = (stepRes && stepRes.failed) || [];
          importedAll.push(...imp);
          failedAll.push(...fld);
          if (imp.length) {
            engineSteps.push('insert file');
            let lenSamples = Number(imp[0].lengthSamples || imp[0].durationSamples || imp[0].length_samples || 0);
            if (!(lenSamples > 0)) {
              const fm = metaByPath.get(p);
              if (fm && fm.duration_s > 0) lenSamples = Math.round(fm.duration_s * sr);
            }
            if (!(lenSamples > 0)) {
              await reloadKeepingHistory();
              const trkNow = HX.track(t.id);
              const addedClip = trkNow && (trkNow.clips || []).find((c) => !prevIds.has(c.id));
              if (addedClip) lenSamples = addedClip.lenS || b2s(addedClip.len || 0);
            }
            if (!(lenSamples > 0)) lenSamples = b2s(4);
            curSamples += Math.max(1, Math.round(lenSamples));
          }
        }
        r = { imported: importedAll, failed: failedAll };
      } else {
        const args = { paths: orderedPaths, position_samples: atSamples, mode };
        if (toTrack) args.track_id = t.id;
        r = await M.call('session_import_audio', args, { timeoutMs: 600000 });
        if (r && r.imported && r.imported.length) engineSteps.push('insert file');
      }
    } finally { M._importing--; }

    const ok = (r && r.imported) || [];
    if (ok.length) {
      await reloadKeepingHistory();
      /* Preserve imported real disk paths on newly created audio clips when the engine returns only basenames. */
      const newAudioClips = [];
      for (const trk of HX.allTracks()) {
        if (!trk || trk.isMaster || trk.isReturn) continue;
        for (const c of (trk.clips || [])) {
          if (!beforeClipIds.has(c.id) && c.kind === 'audio') newAudioClips.push(c);
        }
      }
      for (const c of newAudioClips) {
        if (hasPathSep(c.sourcePath || c.path)) continue;
        const match = orderedPaths.find((p) => baseName(p) === c.source || baseName(p).replace(/\.[^.]+$/, '') === c.name)
          || ((orderedPaths.length === 1 && newAudioClips.length === 1) ? orderedPaths[0] : '');
        if (match) mergeSourcePath(c, match);
      }
      const fresh = HX.allTracks().filter((tr) => !before.has(tr.id)).map((tr) => tr.id);
      if (fresh.length && opts.insertBelowTrackId) {
        await reorderTracksBelow(fresh, opts.insertBelowTrackId);
      }
      const op = {
        trackId: toTrack ? t.id : (fresh[0] || ''),
        param: 'regionImport',
        key: orderedPaths.join('\n'),
        before: null,
        after: {
          paths: orderedPaths,
          position: atSamples,
          trackIds: fresh,
          mode,
          insertBelowTrackId: opts.insertBelowTrackId || null,
          coveredClipName: opts.coveringClipName || null,
        },
        engineSteps: engineSteps.length > 1 ? engineSteps : undefined,
      };
      const entry = { label: 'Import ' + orderedPaths.map((p) => p.split(/[\\/]/).pop()).join(', '), ops: [op], source: 'you', t: Date.now() };
      S.history.push(entry);
      S.future = [];
      HX.emit('history');

      /* there is one toast on the page: files that failed are named in whichever message the import ends with */
      const bad = r.failed || [];
      const failNote = !bad.length ? '' : ' · ' + bad.length + (bad.length === 1 ? ' file' : ' files') + ' failed: '
        + HX.cleanEngineError(bad[0].error || bad[0].reason || baseName(bad[0].path || '') || 'not imported');
      const tempoInfo = await postImportTempoCheck(orderedPaths, opts, {
        wasEmptyForTempo,
        beforeTempoState,
        newAudioClips,
        op,
        entry,
        sessionId: sessionId(),
        failNote,
      });
      if (tempoInfo && tempoInfo.toastShown) r._tempoToastShown = true;
      if (opts.coveringClipName && !r._tempoToastShown) {
        HX.toast('Layered on ' + (t ? t.name : 'track') + ' (kept ' + opts.coveringClipName + ' underneath)' + failNote, 5000, {
          action: { label: 'Undo', onClick: () => HX.undo && HX.undo() },
        });
        r._tempoToastShown = true;
      }
      if (r._tempoToastShown) r._failuresShown = true;

      if (!(opts && opts.deferFadeoutWarn)) {
        let minS = Infinity, maxE = -Infinity;
        for (const trk of HX.allTracks()) {
          if (!trk || trk.isMaster || trk.isReturn) continue;
          for (const c of (trk.clips || [])) {
            if (!beforeClipIds.has(c.id)) {
              minS = Math.min(minS, c.start || 0);
              maxE = Math.max(maxE, (c.start || 0) + (c.len || 0));
            }
          }
        }
        if (Number.isFinite(minS) && maxE > minS) {
          const w = warnMasterFade(minS, maxE - minS);
          if (w && typeof setTimeout === 'function' && typeof document !== 'undefined' && HX.$) {
            setTimeout(() => {
              const el = HX.$('#toast');
              if (el && (el.hidden || !/Master fade-out/i.test(el.textContent || ''))) {
                warnMasterFade(minS, maxE - minS, { silentEmit: true });
              }
            }, 0);
          }
        }
      }
    }
    return r;
  };

  /* Audio clip context-menu extensions (Match song tempo + Audio → MIDI + Stem Separation).
     Deduplicates by label when HX.sliceMidi.menuItems also includes HX.stemSeparate.menuItems. */
  HX.audioClipMenuItems = function (t, c) {
    if (!c || c.kind !== 'audio') return [];
    const out = [];
    const seen = new Set();
    const appendItems = (list) => {
      if (!Array.isArray(list)) return;
      for (let i = 0; i < list.length; i++) {
        const item = list[i];
        if (!item) continue;
        if (item.sep) {
          if (out.length && !out[out.length - 1].sep) out.push(item);
          continue;
        }
        const key = item.label ? ('L:' + item.label) : '';
        if (key && seen.has(key)) continue;
        if (key) seen.add(key);
        out.push(item);
      }
    };
    appendItems([
      {
        label: 'Match song tempo' + (c.detectedBpm ? ' (~' + Math.round(c.detectedBpm) + ' BPM)' : ''),
        run: () => HX.matchClipToSongTempo && HX.matchClipToSongTempo(t, c),
      },
    ]);
    if (HX.sliceMidi && typeof HX.sliceMidi.menuItems === 'function') {
      appendItems(HX.sliceMidi.menuItems(t, c));
    }
    if (HX.stemSeparate && typeof HX.stemSeparate.menuItems === 'function') {
      const stemItems = HX.stemSeparate.menuItems(t, c, { includeDeep: true });
      if (Array.isArray(stemItems) && stemItems.length && typeof HX.stemSeparate.openModeSelector === 'function') {
        stemItems.push({ sep: true }, { label: 'Stem Separation Options…', run: () => HX.stemSeparate.openModeSelector(t, c) });
      }
      if (Array.isArray(stemItems) && stemItems.length) {
        const hasNew = stemItems.some((si) => si && !si.sep && (!si.label || !seen.has('L:' + si.label)));
        if (hasNew && out.length && !out[out.length - 1].sep && !(stemItems[0] && stemItems[0].sep)) {
          out.push({ sep: true });
        }
        appendItems(stemItems);
      }
    }
    return out;
  };
})();
