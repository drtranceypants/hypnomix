/* HypnoMix · the Session view on the engine: its cue slots (16 per track) over MCP.
   cue_list is polled only while the Session view is open (fast while a clip is queued or playing), never two requests
   out, and read once when the session or the engine changes;
   a click on a slot is cue_launch (it starts on the slot's quantization, the next bar by default, and rolls the
   transport), an empty slot or a stop button cue_stop, a scene scene_launch, a region dragged from the strip under
   the grid (or an audio file from the Finder) cue_set_clip. With the mock session the old local launcher runs. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S;
  const C = (HX.cues = { tracks: {}, rows: 8, sample: 0, rolling: false, at: 0, sig: '', error: '', overridden: new Set(), _engineDiffers: null });
  const mock = { launch: HX.launch, launchScene: HX.launchScene, stopTrackClip: HX.stopTrackClip };

  C.available = () => !!(HX.mcp.connected && HX.mcp.has('cue_list'));
  C.slot = (trackId, n) => { const t = C.tracks[trackId]; return t && t.slots[n]; };
  C.columns = () => S.session.tracks.filter((t) => t.real && (t.kind === 'audio' || t.kind === 'midi' || t.isGroup) && !t.isMaster && !t.isReturn && !(HX.groups && HX.groups.hidden && HX.groups.hidden(t)));
  C.hasActive = function () {
    if (C.available()) {
      return Object.values(C.tracks || {}).some((t) => t && (t.playingSlot >= 0 || Object.values(t.slots || {}).some((s) => s && (s.state !== 'stopped' || s.queued))));
    }
    return !!(S.launched && Object.keys(S.launched).length > 0);
  };
  C.sessionDiffers = function () {
    if (C.available()) {
      if (C._engineDiffers === true) return true;
      return C.hasActive() || C.overridden.size > 0;
    }
    return C.hasActive() || C.overridden.size > 0;
  };
  C.syncBackToArr = function () {
    const differs = C.sessionDiffers();
    if (S.ui) S.ui.backToArr = differs;
    const el = HX.$ && HX.$('#btnBackToArr');
    if (el) {
      el.classList.toggle('on', differs);
      el.setAttribute('aria-pressed', String(differs));
    }
    return differs;
  };

  let cmdSeq = 0, btaSeq = 0, hydratedBta = false;
  C._seq = () => cmdSeq;
  function btaStorageKey() {
    const sess = S.session;
    const id = sess && (sess.path || sess.name);
    return id ? 'hx_sv_bta:' + id : '';
  }
  function saveOverridden() {
    if (!C.available()) return;
    try {
      if (typeof sessionStorage === 'undefined') return;
      const k = btaStorageKey();
      if (!k) return;
      if (C.overridden.size) sessionStorage.setItem(k, JSON.stringify(Array.from(C.overridden)));
      else sessionStorage.removeItem(k);
    } catch (_) {}
  }
  function loadOverridden(tracks) {
    try {
      if (typeof sessionStorage === 'undefined') return [];
      const k = btaStorageKey();
      if (!k) return [];
      const raw = sessionStorage.getItem(k);
      if (!raw) return [];
      const arr = JSON.parse(raw);
      if (!Array.isArray(arr)) return [];
      return arr.filter((id) => tracks && Object.prototype.hasOwnProperty.call(tracks, String(id)));
    } catch (_) { return []; }
  }
  function clearLocalActiveSlots() {
    for (const tid of Object.keys(C.tracks || {})) {
      const tr = C.tracks[tid];
      if (!tr) continue;
      tr.playingSlot = -1;
      for (const s of Object.values(tr.slots || {})) {
        if (s) { s.state = 'stopped'; s.queued = false; }
      }
    }
  }

  let inflight = false, timer = 0, failures = 0;
  async function poll() {
    timer = 0;
    if (!C.available()) { C.sig = ''; return; }
    if (inflight) return schedule();
    inflight = true;
    const pollSeq = cmdSeq;
    try {
      const r = await HX.mcp.call('cue_list', {}, { quiet: true });
      failures = 0;
      const was = C.error; C.error = '';
      if (pollSeq >= btaSeq) apply(r, pollSeq);
      if (was) HX.emit('cues-error', '');
    } catch (e) {
      if (++failures === 3) HX.log('err', 'cue_list · ' + e.message);
      /* said under the grid at once; the playing slots' bars stop moving (C.fraction), since what plays is not known */
      if (C.error !== e.message) { C.error = e.message; HX.emit('cues-error', e.message); }
    } finally { inflight = false; schedule(); }
  }
  function busy() { return Object.values(C.tracks).some((t) => Object.values(t.slots).some((s) => s.state !== 'stopped' || s.queued)); }
  /* a read that is due sooner is never put off: the transport event comes with every meter frame (about 20 a second),
     and putting the read off each time would starve the poll */
  let due = 0;
  function schedule(ms) {
    const view = S.ui.view === 'session';
    const keepPolling = view || C.hasActive() || !!(HX.T && HX.T.rec && HX.T.playing);
    if (ms == null && !keepPolling) { if (timer) clearTimeout(timer); timer = 0; return; }   /* another view with no active clips: no polling */
    const wait = ms != null ? ms : !C.available() ? 2000 : busy() ? 150 : 600, at = performance.now() + wait;
    if (timer && due <= at) return;
    if (timer) clearTimeout(timer);
    due = at; timer = setTimeout(poll, wait);
  }
  C.kick = () => schedule(40);

  /* ── Session-to-Arrangement recording (captures launched clips/scenes into track playlists at exact bar/sample positions) ── */
  const rec = (C.arrRec = {
    open: {},           // trackId -> { trackId, slot, startSample, clipLenSamples, looping, name }
    pending: [],        // [{ trackId, slot, startSample, endSample, clipLenSamples, looping, name }]
    launchIntent: {},   // trackId -> { slot, atSample, fromStopped, atMs }
    lastScene: null,    // { scene, atSample, fromStopped, atMs }
    flushing: null,
    lastWritten: 0,
  });
  const recSr = () => C.sr || (S.session && S.session.sampleRate) || 48000;
  const recBarBeats = () => {
    const m = (S.session && (S.session.meter || S.session.sig)) || [4, 4];
    return Math.max(1, (m[0] || 4) * (4 / (m[1] || 4)));
  };
  const curBeat = () => (typeof HX.pos === 'function' ? HX.pos() : 0);
  const b2sSec = (beat) => (typeof HX.beatsToSec === 'function' ? HX.beatsToSec(beat) : (beat * 60) / ((S.session && S.session.tempo) || 120));
  const s2b = (sec) => (typeof HX.secToBeats === 'function' ? HX.secToBeats(sec) : (sec * ((S.session && S.session.tempo) || 120)) / 60);
  const beatToSample = (beat) => Math.max(0, Math.round(b2sSec(Math.max(0, beat)) * recSr()));
  const sampleToBeat = (sample) => s2b(Math.max(0, sample) / recSr());
  const quantGridBeats = (q) => {
    const bar = recBarBeats();
    switch (String(q || 'bar').toLowerCase()) {
      case 'none': return 0;
      case '8bars': return bar * 8;
      case '4bars': return bar * 4;
      case '2bars': return bar * 2;
      case 'bar': return bar;
      case 'half': return 2;
      case 'quarter': case 'beat': return 1;
      case 'eighth': return 0.5;
      case 'sixteenth': return 0.25;
      case 'thirtysecond': return 0.125;
      default: return bar;
    }
  };
  const snapBeatToGrid = (beat, gridBeats, maxDist) => {
    if (!gridBeats || gridBeats <= 0) return Math.max(0, beat);
    const nearest = Math.round(beat / gridBeats) * gridBeats;
    return Math.abs(nearest - beat) <= maxDist ? Math.max(0, nearest) : Math.max(0, beat);
  };
  const slotLenSec = (s) => {
    if (!s) return 0;
    if (s.lengthSeconds > 0) return s.lengthSeconds;
    if (s.beats > 0 && S.session && S.session.tempo > 0) return (s.beats * 60) / S.session.tempo;
    return 0;
  };
  const isLoopingSlot = (s) => !!(s && (s.followAction === 'again' || s.loop === true));

  function openArrSegment(trackId, slot, startSample, slotObj) {
    const tid = String(trackId);
    const start = Math.max(0, Math.round(startSample));
    if (rec.open[tid]) {
      if (rec.open[tid].slot === slot) return;
      closeArrSegment(tid, Math.max(rec.open[tid].startSample, start));
    }
    const lenSec = slotLenSec(slotObj);
    rec.open[tid] = {
      trackId: tid,
      slot,
      startSample: start,
      clipLenSamples: lenSec > 0 ? Math.round(lenSec * recSr()) : 0,
      looping: isLoopingSlot(slotObj),
      name: (slotObj && slotObj.name) || '',
    };
  }
  function closeArrSegment(trackId, endSample) {
    const tid = String(trackId);
    const seg = rec.open[tid];
    if (!seg) return;
    delete rec.open[tid];
    let s0 = seg.startSample;
    let s1 = Math.max(s0, Math.round(endSample));
    const lp = S.session && S.session.loop;
    if (lp && Number.isFinite(lp.start) && Number.isFinite(lp.end) && lp.end > lp.start) {
      if (HX.T && HX.T.punchIn) s0 = Math.max(s0, beatToSample(lp.start));
      if (HX.T && HX.T.punchOut) s1 = Math.min(s1, beatToSample(lp.end));
    }
    const minSamples = Math.round(recSr() * 0.02);
    if (s1 - s0 < minSamples) return;
    rec.pending.push({
      trackId: tid,
      slot: seg.slot,
      startSample: s0,
      endSample: s1,
      clipLenSamples: seg.clipLenSamples,
      looping: seg.looping,
      name: seg.name,
    });
  }
  function closeAllArrSegments(endSample) {
    const end = Math.max(0, Math.round(endSample));
    const minSamples = Math.round(recSr() * 0.02);
    Object.keys(rec.open).forEach((tid) => closeArrSegment(tid, end));
    /* If a launch happened right before stop (before cue_list polled), capture it using launchIntent */
    Object.keys(rec.launchIntent).forEach((tid) => {
      const intent = rec.launchIntent[tid];
      if (!intent) return;
      const slotObj = C.slot(tid, intent.slot);
      if (!slotObj && C.available()) return;
      let start = intent.atSample;
      if (!intent.fromStopped && slotObj) {
        const q = quantGridBeats(slotObj.quantize);
        if (q > 0) start = beatToSample(Math.ceil(sampleToBeat(intent.atSample) / q - 1e-4) * q);
      }
      if (end - start >= minSamples) {
        openArrSegment(tid, intent.slot, start, slotObj);
        closeArrSegment(tid, end);
      }
    });
    rec.launchIntent = {};
    rec.lastScene = null;
  }
  function trackArrRecordingFromCues(r, tracks) {
    const recording = !!(HX.T && HX.T.rec);
    const rolling = !!(r && r.rolling);
    const nowSample = (r && typeof r.sample === 'number') ? r.sample : beatToSample(curBeat());
    const rSr = (r && r.sampleRate) || recSr();
    if (!recording || !rolling) {
      if (Object.keys(rec.open).length) {
        closeAllArrSegments(nowSample);
        C.flushArrangementRec();
      }
      return;
    }
    for (const tid of Object.keys(tracks)) {
      const tr = tracks[tid];
      const pSlot = tr.playingSlot;
      const s = pSlot >= 0 ? tr.slots[pSlot] : null;
      const isPlayingNow = !!(s && (s.state === 'running' || s.state === 'waiting_to_stop' || s.state === 'waiting_to_switch'));
      if (isPlayingNow) {
        if (!rec.open[tid] || rec.open[tid].slot !== pSlot) {
          const lenSec = slotLenSec(s);
          const intent = rec.launchIntent[tid];
          const qBeats = quantGridBeats(s.quantize);
          const snapTol = Math.min(0.35, qBeats > 0 ? qBeats * 0.45 : 0);
          let startSample;
          if (intent && intent.slot === pSlot && intent.fromStopped) {
            startSample = intent.atSample;
          } else if (rec.lastScene && rec.lastScene.scene === pSlot && rec.lastScene.fromStopped && performance.now() - rec.lastScene.atMs < 4000) {
            startSample = rec.lastScene.atSample;
          } else if (s.positionFraction != null && lenSec > 0 && s.positionFraction >= 0) {
            const raw = Math.max(0, Math.round(nowSample - s.positionFraction * lenSec * rSr));
            startSample = qBeats > 0 ? beatToSample(snapBeatToGrid(sampleToBeat(raw), qBeats, snapTol)) : raw;
          } else if (intent && intent.slot === pSlot) {
            startSample = qBeats > 0 ? beatToSample(Math.ceil(sampleToBeat(intent.atSample) / qBeats - 1e-4) * qBeats) : intent.atSample;
          } else {
            startSample = qBeats > 0 ? beatToSample(snapBeatToGrid(sampleToBeat(nowSample), qBeats, snapTol)) : nowSample;
          }
          if (intent && intent.slot === pSlot) delete rec.launchIntent[tid];
          openArrSegment(tid, pSlot, startSample, s);
        }
      } else if (rec.open[tid]) {
        const prevSlot = C.slot(tid, rec.open[tid].slot);
        const qBeats = quantGridBeats(prevSlot && prevSlot.quantize);
        const snapTol = Math.min(0.35, qBeats > 0 ? qBeats * 0.45 : 0);
        const endSample = qBeats > 0 ? beatToSample(snapBeatToGrid(sampleToBeat(nowSample), qBeats, snapTol)) : nowSample;
        closeArrSegment(tid, endSample);
      }
    }
  }
  C.onRecChange = function (isRec) {
    if (isRec) {
      if ((HX.T && HX.T.playing) || C.rolling) {
        const at = beatToSample(curBeat());
        if (C.available()) {
          for (const tid of Object.keys(C.tracks || {})) {
            const tr = C.tracks[tid];
            if (!tr || tr.playingSlot < 0) continue;
            const s = tr.slots && tr.slots[tr.playingSlot];
            if (s && (s.state === 'running' || s.state === 'waiting_to_stop' || s.state === 'waiting_to_switch')) {
              openArrSegment(tid, tr.playingSlot, at, s);
            }
          }
          C.kick();
        } else {
          for (const tid of Object.keys(S.launched || {})) {
            const L = S.launched[tid];
            if (L && !L.queued) openArrSegment(tid, L.scene, at, { lengthSeconds: b2sSec(L.len || 4), loop: true });
          }
        }
      }
      return Promise.resolve({ written: 0, trackIds: [] });
    }
    closeAllArrSegments(beatToSample(curBeat()));
    return C.flushArrangementRec();
  };
  C.captureStopForArrRec = function (stopBeat) {
    if (!Object.keys(rec.open).length && !Object.keys(rec.launchIntent).length && !rec.pending.length) return false;
    closeAllArrSegments(beatToSample(stopBeat != null ? stopBeat : curBeat()));
    return rec.pending.length > 0;
  };
  C.flushArrangementRec = function () {
    const run = async () => {
      const batch = rec.pending.splice(0, rec.pending.length);
      if (!batch.length) return { written: 0, trackIds: [] };
      const writtenTracks = new Set();
      let written = 0;
      let maxEndBeat = 0;
      if (!C.available()) {
        for (const seg of batch) {
          const t = HX.track(seg.trackId);
          if (!t) continue;
          const sc = S.scenes && S.scenes[seg.slot];
          const tIdx = S.session.tracks.indexOf(t);
          const slot = sc && sc.slots && sc.slots[tIdx];
          const src = slot && slot.clipId && HX.findClip ? HX.findClip(slot.clipId) : null;
          const startBeat = sampleToBeat(seg.startSample);
          const endBeat = sampleToBeat(seg.endSample);
          const totalLen = Math.max(0.25, endBeat - startBeat);
          const baseLen = (slot && slot.len) || (src && src.clip && src.clip.len) || totalLen;
          let posBeat = startBeat;
          let iter = 0;
          const maxIter = seg.looping ? 64 : 1;
          while (posBeat < endBeat - 1e-4 && iter < maxIter) {
            const pieceLen = Math.min(baseLen, endBeat - posBeat);
            if (pieceLen < 0.05) break;
            const c = src && src.clip ? Object.assign({}, src.clip, {
              id: 'arrrec-' + seg.trackId + '-' + Date.now() + '-' + written,
              start: posBeat,
              len: pieceLen,
            }) : {
              id: 'arrrec-' + seg.trackId + '-' + Date.now() + '-' + written,
              name: seg.name || (slot && slot.name) || (t.name + ' Clip'),
              kind: t.kind || 'audio',
              start: posBeat,
              len: pieceLen,
              peaks: [],
              notes: [],
            };
            t.clips.push(c);
            written++;
            writtenTracks.add(seg.trackId);
            posBeat += pieceLen;
            maxEndBeat = Math.max(maxEndBeat, posBeat);
            iter++;
          }
        }
        if (maxEndBeat > (S.session.lengthBeats || 0)) {
          const bar = recBarBeats();
          S.session.lengthBeats = Math.ceil((maxEndBeat + bar * 4) / bar) * bar;
        }
        rec.lastWritten = written;
        if (written) {
          if (HX.arrange) HX.arrange.dirty = true;
          HX.emit('arrange');
          HX.emit('session-light');
          HX.toast && HX.toast('Recorded ' + written + ' Session clip' + (written === 1 ? '' : 's') + ' to Arrangement', 2600);
        }
        return { written, trackIds: Array.from(writtenTracks) };
      }
      if (!HX.mcp || !HX.mcp.has || !HX.mcp.has('cue_capture_to_arrangement')) {
        return { written: 0, trackIds: [] };
      }
      const canResize = !!HX.mcp.has('region_resize_samples');
      const tol = Math.round(recSr() * 0.02);
      for (const seg of batch) {
        const targetEnd = seg.endSample;
        let pos = seg.startSample;
        const maxIter = seg.looping ? 64 : 1;
        for (let iter = 0; iter < maxIter && pos < targetEnd; iter++) {
          let res = null;
          try {
            res = await HX.mcp.call('cue_capture_to_arrangement', {
              track_id: seg.trackId,
              slot: seg.slot,
              at_sample: Math.round(pos),
            });
          } catch (e) {
            HX.log && HX.log('err', 'cue_capture_to_arrangement · ' + e.message);
            break;
          }
          if (!res || !res.regionId) break;
          written++;
          writtenTracks.add(seg.trackId);
          const reqStart = Math.round(pos);
          const gotLen = typeof res.lengthSamples === 'number' && res.lengthSamples > 0 ? res.lengthSamples : seg.clipLenSamples;
          const gotEnd = reqStart + gotLen;
          if (canResize && gotLen > 0 && gotEnd > targetEnd + tol && targetEnd > reqStart) {
            try {
              await HX.mcp.call('region_resize_samples', {
                regionId: res.regionId,
                startSample: reqStart,
                endSample: Math.round(targetEnd),
              });
            } catch (_) {}
            maxEndBeat = Math.max(maxEndBeat, sampleToBeat(targetEnd));
            break;
          }
          maxEndBeat = Math.max(maxEndBeat, sampleToBeat(gotEnd));
          if (!gotLen || gotLen <= 0 || !seg.looping) break;
          const nextPos = reqStart + gotLen;
          if (nextPos <= pos) break;
          pos = nextPos;
        }
      }
      const tids = Array.from(writtenTracks);
      if (maxEndBeat > (S.session.lengthBeats || 0)) {
        const bar = recBarBeats();
        S.session.lengthBeats = Math.ceil((maxEndBeat + bar * 4) / bar) * bar;
      }
      rec.lastWritten = written;
      if (tids.length) {
        if (HX.refreshRegions) {
          try { await HX.refreshRegions(tids); } catch (_) {}
        }
        if (HX.arrange) HX.arrange.dirty = true;
        HX.emit('arrange');
        HX.toast && HX.toast('Recorded ' + written + ' Session clip' + (written === 1 ? '' : 's') + ' to Arrangement', 2600);
      }
      return { written, trackIds: tids };
    };
    const next = (rec.flushing ? rec.flushing.then(run, run) : run());
    rec.flushing = next;
    next.then(() => { if (rec.flushing === next) rec.flushing = null; }, () => { if (rec.flushing === next) rec.flushing = null; });
    return next;
  };
  C.apply = apply;

  function apply(r, pollSeq) {
    if (pollSeq != null && pollSeq < btaSeq) return;
    const tracks = {};
    let maxRow = -1;
    const hasTopBool = !!(r && (typeof r.backToArrangement === 'boolean' || typeof r.sessionDiffers === 'boolean'));
    if (r && typeof r.backToArrangement === 'boolean') {
      C._engineDiffers = r.backToArrangement;
      if (!r.backToArrangement) C.overridden.clear();
    } else if (r && typeof r.sessionDiffers === 'boolean') {
      C._engineDiffers = r.sessionDiffers;
      if (!r.sessionDiffers) C.overridden.clear();
    } else {
      C._engineDiffers = null;
    }
    let hasPerTrackBool = false;
    let anyActiveNow = false;
    for (const t of (r && r.tracks) || []) {
      const slots = {};
      const explicitTrackOverride = typeof t.sessionOverride === 'boolean' ? t.sessionOverride
        : typeof t.leftArrangement === 'boolean' ? t.leftArrangement
        : typeof t.backToArrangement === 'boolean' ? t.backToArrangement : null;
      if (explicitTrackOverride !== null) hasPerTrackBool = true;
      let active = t.playingSlot >= 0;
      for (const s of t.slots || []) {
        slots[s.slot] = s;
        maxRow = Math.max(maxRow, s.slot);
        if (s.state !== 'stopped' || s.queued) active = true;
      }
      if (active) anyActiveNow = true;
      if (explicitTrackOverride === true || active) C.overridden.add(String(t.trackId));
      else if (explicitTrackOverride === false && !active) C.overridden.delete(String(t.trackId));
      tracks[t.trackId] = { playingSlot: t.playingSlot, slots, name: t.name, dataType: t.dataType };
    }
    if (!hydratedBta) {
      hydratedBta = true;
      if (!hasTopBool && !hasPerTrackBool) {
        if (r && (r.rolling || (r.sample || 0) > 0)) {
          for (const id of loadOverridden(tracks)) C.overridden.add(String(id));
        } else if (!anyActiveNow) {
          C.overridden.clear();
        }
      }
    }
    saveOverridden();
    C.tracks = tracks; C.sample = r.sample || 0; C.rolling = !!r.rolling; C.sr = r.sampleRate || S.session.sampleRate; C.at = performance.now();
    C.rows = Math.max(8, Math.min(r.scenes || 16, maxRow + 2));
    trackArrRecordingFromCues(r, tracks);
    C.syncBackToArr();
    /* what the grid shows (names, filled slots, rows, launch settings) vs what only its lights show (states) */
    const sig = C.rows + '|' + Object.keys(tracks).map((id) => id + ':' + Object.values(tracks[id].slots).map((s) => [s.slot, s.name, s.regionId, s.launchStyle, s.quantize, s.followAction, s.followAction2, s.followProbability, s.followCount, s.useFollowLength && s.followLength ? s.followLength.bars : 0, s.gainDb, s.stretchable, s.tempo, s.beats, s.cueIsolated, (s.jumpTargets || []).join('.'), (s.jumpTargets2 || []).join('.')].join('/')).join(',')).join(';');
    if (sig !== C.sig) { C.sig = sig; HX.emit('cues-structure'); } else HX.emit('cues');
  }

  async function call(name, args, label) {
    if (HX.exportBusy && HX.exportBusy() && name !== 'cue_list') { HX.transportBusy && HX.transportBusy(); return null; }
    try { const r = await HX.mcp.call(name, args); C.kick(); return r; }
    catch (e) { if (!(HX.exportRefused && HX.exportRefused(e))) HX.toast((label || name) + ': ' + e.message, 3600); C.kick(); return null; }
  }

  async function ensureRolling() {
    if (!C.rolling && !(HX.T && HX.T.playing)) {
      if (typeof HX.play === 'function') await HX.play(undefined, { fromSession: true });
      else if (HX.mcp && HX.mcp.has && HX.mcp.has('transport_play')) {
        try { await HX.mcp.call('transport_play', {}); } catch (_) {}
      }
    }
  }
  HX.launch = async function (trackId, n) {
    if (!C.available()) {
      const r = mock.launch(trackId, n);
      const L = S.launched && S.launched[trackId];
      if (L) {
        C.overridden.add(String(trackId));
        if (HX.T && HX.T.rec) openArrSegment(trackId, n, beatToSample(L.startBeat), { lengthSeconds: b2sSec(L.len || 4), loop: true });
      } else {
        if (HX.T && HX.T.playing) C.overridden.add(String(trackId));
        if (HX.T && HX.T.rec) closeArrSegment(trackId, beatToSample(curBeat()));
      }
      C.syncBackToArr();
      return r;
    }
    if (!C.slot(trackId, n)) return HX.stopTrackClip(trackId);
    const fromStopped = !(HX.T && HX.T.playing) && !C.rolling;
    const atSample = beatToSample(curBeat());
    if (HX.T && HX.T.rec) {
      rec.launchIntent[String(trackId)] = { slot: n, atSample, fromStopped, atMs: performance.now() };
    }
    cmdSeq++;
    C.overridden.add(String(trackId));
    saveOverridden();
    C.syncBackToArr();
    const r = await call('cue_launch', { track_id: trackId, slot: n }, 'Launch');
    await ensureRolling();
    return r;
  };
  HX.launchScene = async function (n) {
    if (!C.available()) {
      const r = mock.launchScene(n);
      const nowSample = beatToSample(curBeat());
      Object.keys(S.launched || {}).forEach((tid) => {
        const L = S.launched[tid];
        C.overridden.add(String(tid));
        if (HX.T && HX.T.rec && L) openArrSegment(tid, n, beatToSample(L.startBeat), { lengthSeconds: b2sSec(L.len || 4), loop: true });
      });
      if (HX.T && HX.T.rec) {
        Object.keys(rec.open).forEach((tid) => { if (!S.launched[tid]) closeArrSegment(tid, nowSample); });
      }
      C.syncBackToArr();
      return r;
    }
    cmdSeq++;
    const fromStopped = !(HX.T && HX.T.playing) && !C.rolling;
    const atSample = beatToSample(curBeat());
    if (HX.T && HX.T.rec) {
      rec.lastScene = { scene: n, atSample, fromStopped, atMs: performance.now() };
    }
    for (const tid of Object.keys(C.tracks || {})) {
      const tr = C.tracks[tid];
      if (!tr) continue;
      if (tr.slots && tr.slots[n]) {
        C.overridden.add(String(tid));
        if (HX.T && HX.T.rec) rec.launchIntent[String(tid)] = { slot: n, atSample, fromStopped, atMs: performance.now() };
      } else if (tr.playingSlot >= 0) {
        C.overridden.add(String(tid));
      }
    }
    saveOverridden();
    C.syncBackToArr();
    const r = await call('scene_launch', { scene: n }, 'Scene');
    await ensureRolling();
    return r;
  };
  HX.stopTrackClip = function (trackId) {
    if (!C.available()) {
      const wasLaunched = !!(S.launched && S.launched[trackId]);
      const r = mock.stopTrackClip(trackId);
      if (wasLaunched || (HX.T && HX.T.playing)) C.overridden.add(String(trackId));
      if (HX.T && HX.T.rec) closeArrSegment(trackId, beatToSample(curBeat()));
      C.syncBackToArr();
      return r;
    }
    cmdSeq++;
    const tr = C.tracks && C.tracks[trackId];
    const wasActive = !!(tr && (tr.playingSlot >= 0 || Object.values(tr.slots || {}).some((s) => s && (s.state !== 'stopped' || s.queued))));
    if (wasActive || (HX.T && HX.T.playing) || C.rolling) {
      C.overridden.add(String(trackId));
      saveOverridden();
      C.syncBackToArr();
    }
    return call('cue_stop', { track_id: trackId }, 'Stop');
  };
  HX.stopAllClips = async function (opts) {
    const now = !!(opts && opts.now);
    if (!C.available()) {
      const activeIds = Object.keys(S.launched || {});
      const nowSample = beatToSample(curBeat());
      activeIds.forEach((tid) => {
        if (HX.T && HX.T.playing) C.overridden.add(String(tid));
        if (HX.T && HX.T.rec) closeArrSegment(tid, nowSample);
        mock.stopTrackClip(tid);
      });
      C.syncBackToArr();
      return;
    }
    cmdSeq++;
    if (now) clearLocalActiveSlots();
    const res = await call('cue_stop', { now }, 'Stop all');
    saveOverridden();
    C.syncBackToArr();
    C.kick();
    return res;
  };
  HX.backToArrangement = async function () {
    const hadRec = Object.keys(rec.open).length > 0 || Object.keys(rec.launchIntent).length > 0 || rec.pending.length > 0;
    if (hadRec) closeAllArrSegments(beatToSample(curBeat()));
    btaSeq = ++cmdSeq;
    C.overridden.clear();
    C._engineDiffers = false;
    clearLocalActiveSlots();
    saveOverridden();
    if (!C.available()) {
      Object.keys(S.launched || {}).forEach((tid) => { delete S.launched[tid]; });
      C.syncBackToArr();
      HX.emit('launch');
      HX.emit('cues');
      if (hadRec) await C.flushArrangementRec();
      return { ok: true, rolling: !!(HX.T && HX.T.playing) };
    }
    C.syncBackToArr();
    const btaTool = ['session_back_to_arrangement', 'cue_back_to_arrangement', 'back_to_arrangement'].find((n) => HX.mcp && HX.mcp.has && HX.mcp.has(n));
    let res = null;
    if (btaTool) {
      res = await call(btaTool, {}, 'Back to Arrangement');
    } else {
      res = await call('cue_stop', { now: true }, 'Back to Arrangement');
    }
    btaSeq = ++cmdSeq;
    C.overridden.clear();
    C._engineDiffers = false;
    clearLocalActiveSlots();
    saveOverridden();
    C.syncBackToArr();
    HX.emit('cues');
    if (hadRec) await C.flushArrangementRec();
    C.kick();
    return res;
  };

  /* src: {regionId} | {file} | {clear:true}. The engine answers when the clip is in the slot (it loads it first).
     src.props (optional, with a clip, never with clear): launch settings sent in the same call, in cue_set_clip's own
     field names (beats, name, launch_style, quantize, follow_action…), so one call loads a sample-accurate scene clip. */
  const SET_CLIP_PROPS = ['name', 'beats', 'launch_style', 'quantize', 'follow_action', 'follow_action2', 'follow_probability', 'follow_count', 'follow_length_bars', 'gain_db', 'stretchable', 'tempo', 'cue_isolated'];
  HX.cueSetClip = async function (trackId, n, src) {
    if (!C.available()) throw new Error('clips go into slots on the engine (connect first)');
    if (HX.editBlocked && HX.editBlocked()) throw new Error(HX.editBlocked());
    const args = Object.assign({ track_id: trackId, slot: n }, src.regionId ? { region_id: src.regionId } : src.file ? { file: src.file } : { clear: true });
    if (!args.clear && src.props) for (const k of SET_CLIP_PROPS) if (src.props[k] != null) args[k] = src.props[k];
    const M = HX.mcp;
    if (!M._longCalls) M._baseTimeout = M.timeoutMs;
    M._longCalls = (M._longCalls || 0) + 1; M.timeoutMs = 90000;
    try { return await M.call('cue_set_clip', args); }
    finally { if (--M._longCalls === 0) M.timeoutMs = M._baseTimeout; C.kick(); }
  };

  /* slot edits are undoable (⌘Z): one history entry, op cueSlot, before / after = the region in the slot (null = empty).
     The entry is pushed after the engine took the change, so the store does not send it again; undo and redo send the
     other value through liveEngine.send (hooked below) as cue_set_clip. A file drop has no region id: not recorded. */
  const slotRegion = (trackId, n) => { const s = C.slot(trackId, n); return s && !s.empty && s.regionId ? s.regionId : null; };
  function recordSlot(trackId, n, before, after, label) {
    if (before === after) return;
    S.history.push({ label, ops: [{ trackId, param: 'cueSlot', key: n, before, after }], source: 'you', t: Date.now() });
    S.future = [];
    HX.emit('history');
  }
  HX.opHandlers = HX.opHandlers || {};
  HX.opHandlers.cueSlot = { storeOwned: true, get: (op) => op.before, apply() {} };
  function hookSend() {
    const L = HX.liveEngine; if (!L || L._cueHooked) return;
    const prev = L.send;
    L.send = function (op, value) {
      if (op.param !== 'cueSlot') return prev.apply(this, arguments);
      return HX.cueSetClip(op.trackId, op.key, value ? { regionId: value } : { clear: true });
    };
    L._cueHooked = true;
  }
  hookSend();
  HX.on('live', hookSend);

  /* a drop on a slot: a region from the strip (application/x-hx-region) or audio files from the Finder */
  HX.cueDrop = async function (trackId, n, e) {
    const rid = e.dataTransfer.getData('application/x-hx-region');
    const t = HX.track(trackId), was = slotRegion(trackId, n);
    try {
      if (rid) {
        HX.toast('Putting the clip into ' + t.name + ' · slot ' + (n + 1) + '…', 3000);
        await HX.cueSetClip(trackId, n, { regionId: rid });
        recordSlot(trackId, n, was, rid, 'Put a clip into ' + t.name + ' slot ' + (n + 1));
      } else if (e.dataTransfer.files && e.dataTransfer.files.length) {
        const f = e.dataTransfer.files[0];
        const up = await HX.uploadForImport(f, (p) => HX.toast('Sending ' + f.name + ' to the app · ' + Math.round(p * 100) + '%', 3000));
        HX.toast('Loading ' + f.name + ' into slot ' + (n + 1) + '…', 3000);
        await HX.cueSetClip(trackId, n, { file: up.path });
      } else return;
      HX.toast('In ' + t.name + ' · slot ' + (n + 1) + ': click it to launch (on the next bar)', 2600);
    } catch (err) { HX.toast('Not put into the slot: ' + err.message, 4200); }
  };
  /* a region put into a slot by keyboard (a picked chip, then Enter on the slot): the same call and words as a drop */
  HX.cuePut = async function (trackId, n, regionId) {
    const t = HX.track(trackId), was = slotRegion(trackId, n);
    try {
      HX.toast('Putting the clip into ' + t.name + ' · slot ' + (n + 1) + '…', 3000);
      await HX.cueSetClip(trackId, n, { regionId });
      recordSlot(trackId, n, was, regionId, 'Put a clip into ' + t.name + ' slot ' + (n + 1));
      HX.toast('In ' + t.name + ' · slot ' + (n + 1) + ': Enter launches it (on the next bar)', 2600);
    } catch (err) { HX.toast('Not put into the slot: ' + err.message, 4200); }
  };
  HX.cueClear = async function (trackId, n) {
    const was = slotRegion(trackId, n);
    try { await HX.cueSetClip(trackId, n, { clear: true }); recordSlot(trackId, n, was, null, 'Clear ' + ((HX.track(trackId) || {}).name || 'track') + ' slot ' + (n + 1)); } catch (err) { HX.toast('Not cleared: ' + err.message, 3600); }
  };

  /* change one or more launch/clip properties on a cue slot (cue_set_props): one call per change */
  const PROP_CAMEL = {
    name: 'name', launch_style: 'launchStyle', quantize: 'quantize',
    follow_action: 'followAction', jump_targets: 'jumpTargets',
    follow_action2: 'followAction2', jump_targets2: 'jumpTargets2',
    follow_probability: 'followProbability', follow_count: 'followCount',
    follow_length_bars: 'followLengthBars', gain_db: 'gainDb',
    stretchable: 'stretchable', tempo: 'tempo', beats: 'beats',
    cue_isolated: 'cueIsolated',
  };
  HX.cueSetProps = async function (trackId, n, props) {
    /* the panel's controls call this without a catch: a refusal is said and the panel is drawn again from what
       the engine holds, so a select or a tick box that was changed goes back */
    const why = !C.available() ? 'Cue settings need the engine (connect first)' : HX.editBlocked ? HX.editBlocked() : '';
    if (why) { HX.toast(why, 3600); HX.emit('cues-structure'); return null; }
    const args = Object.assign({ track_id: trackId, slot: n }, props);
    try {
      const r = await HX.mcp.call('cue_set_props', args);
      const s = C.slot(trackId, n);
      if (s) {
        for (const k in props) {
          if (Object.prototype.hasOwnProperty.call(PROP_CAMEL, k)) s[PROP_CAMEL[k]] = props[k];
        }
        HX.emit('cues-structure');
      }
      C.kick();
      return r;
    } catch (err) {
      if (!(HX.exportRefused && HX.exportRefused(err))) HX.toast('Cue settings: ' + err.message, 3600);
      HX.emit('cues-structure');
      C.kick();
      return null;
    }
  };

  /* where a playing clip is, between polls: the engine's fraction, moved on by the wall clock */
  C.fraction = function (s) {
    const lenSec = s.lengthSeconds || (s.beats && S.session && S.session.tempo ? (s.beats * 60) / S.session.tempo : 0);
    if (s.positionFraction == null || !lenSec) return null;
    const run = !C.error && C.rolling && (s.state === 'running' || s.state === 'waiting_to_stop' || s.state === 'waiting_to_switch');
    const f = s.positionFraction + (run ? (performance.now() - C.at) / 1000 / lenSec : 0);
    return f - Math.floor(f);
  };

  HX.on('view', () => schedule(S.ui.view === 'session' ? 0 : null));
  HX.on('session', () => { C.sig = ''; hydratedBta = false; C.overridden.clear(); C._engineDiffers = null; rec.open = {}; rec.pending = []; rec.launchIntent = {}; rec.lastScene = null; C.syncBackToArr(); schedule(0); });
  HX.on('live', () => { C.syncBackToArr(); schedule(0); });
  HX.on('launch', () => C.syncBackToArr());
  /* play / stop: read soon (the slots follow the transport); only when it changes, and only where the grid shows */
  let wasPlaying = null, kickedAt = -1e9;
  HX.on('transport', () => {
    const p = !!(HX.T && HX.T.playing); if (p === wasPlaying) return;
    wasPlaying = p;
    if (!C.available() || S.ui.view !== 'session' || performance.now() - kickedAt < 500) return;   /* at most twice a second */
    kickedAt = performance.now(); schedule(80);
  });
  schedule(500);
})();
