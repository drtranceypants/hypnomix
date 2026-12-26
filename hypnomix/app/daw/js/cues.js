/* HypnoMix · the Session view on the engine: its cue slots (16 per track) over MCP.
   cue_list is polled only while the Session view is open (fast while a clip is queued or playing), never two requests
   out, and read once when the session or the engine changes;
   a click on a slot is cue_launch (it starts on the slot's quantization, the next bar by default, and rolls the
   transport), an empty slot or a stop button cue_stop, a scene scene_launch, a region dragged from the strip under
   the grid (or an audio file from the Finder) cue_set_clip. With the mock session the old local launcher runs. */
(function () {
  'use strict';
  /* the text of a failure: an engine error is not always an Error object, and must never show as "undefined" */
  const cueErr = (e) => String((e && e.message) || e || 'unknown error');
  const HX = window.HX, S = HX.S;
  const C = (HX.cues = { tracks: {}, sceneNames: {}, sceneNamesLoaded: false, rows: 8, sample: 0, rolling: false, at: 0, sig: '', error: '', overridden: new Set(), _engineDiffers: null });
  const mock = { launch: HX.launch, launchScene: HX.launchScene, stopTrackClip: HX.stopTrackClip };

  C.available = () => !!(HX.mcp.connected && HX.mcp.has('cue_list'));
  C.slot = (trackId, n) => { const t = C.tracks && C.tracks[trackId]; return (t && t.slots && t.slots[n]) || undefined; };
  C.columns = () => S.session.tracks.filter((t) => t.real && (t.kind === 'audio' || t.kind === 'midi' || t.isGroup) && !t.isMaster && !t.isReturn && !(HX.groups && HX.groups.hidden && HX.groups.hidden(t)));
  C.hasActive = function () {
    if (C.available()) {
      return Object.values(C.tracks || {}).some((t) => t && (t.playingSlot >= 0 || Object.values(t.slots || {}).some((s) => s && (s.state !== 'stopped' || s.queued))));
    }
    return !!(S.launched && Object.keys(S.launched).length > 0);
  };
  C.isTrackOverridden = function (trackId) {
    if (trackId == null) return false;
    const tid = String(trackId);
    if (C.overridden.has(tid)) return true;
    if (C.available()) {
      const t = C.tracks && C.tracks[tid];
      if (!t) return false;
      if (t.playingSlot >= 0) return true;
      return Object.values(t.slots || {}).some((s) => s && (s.state !== 'stopped' || s.queued));
    }
    return !!(S.launched && (S.launched[tid] || S.launched[trackId]));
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
    HX.emit('bta-state', { differs });
    return differs;
  };

  let cmdSeq = 0, btaSeq = 0, stopSeq = 0, nextLaunchId = 1, hydratedBta = false, hydratedArrRec = false;
  let trackBtaSeq = {};
  let trackBtaAt = {};
  let trackLaunchSeq = {};
  let trackLaunchAt = {};
  let trackLaunchInFlight = {};
  let trackQueuedLaunchSlot = {};
  let trackCmdSeq = {};
  let trackAppliedSeq = {};
  let allStopSeq = 0;
  let sceneConfirmUntil = 0;
  let rawEngineActive = false;
  const trackBtaPendingStop = new Map();
  const trackStopPending = new Map(); /* tid -> { seq, until } for immediate cue_stop(now:true) RT drain */
  const STOP_PENDING_MS = 120;
  const BTA_PENDING_SAFETY_MS = 1500;
  const optimisticQueued = new Map(); /* tid -> { slot, seq, doneSeq, at } */
  const OPTIMISTIC_QUEUED_TTL_MS = 2000;
  C.isOptimisticQueued = function (trackId, slotIdx) {
    const entry = optimisticQueued.get(String(trackId));
    if (!entry) return false;
    if ((Date.now() - entry.at) > OPTIMISTIC_QUEUED_TTL_MS) {
      optimisticQueued.delete(String(trackId));
      return false;
    }
    return entry.slot === Number(slotIdx);
  };
  let sceneNamesGen = 0;
  let sceneNamesFetching = false;
  let sceneNamesRetryAfter = 0;
  const SCENE_NAMES_RETRY_BACKOFF_MS = 5000;
  const isAutoSceneNameStr = (nm) => !nm || /^Scene\s+\d+$/i.test(String(nm).trim());
  function parseSceneListNames(res) {
    const out = {};
    if (!res || typeof res !== 'object') return out;
    if (Array.isArray(res.scenes)) {
      for (let i = 0; i < res.scenes.length; i++) {
        const sc = res.scenes[i];
        if (typeof sc === 'string') {
          const trimmed = sc.trim();
          if (trimmed && !isAutoSceneNameStr(trimmed)) out[i] = trimmed;
        } else if (sc && typeof sc === 'object') {
          const idx = typeof sc.index === 'number' && Number.isInteger(sc.index) ? sc.index : i;
          if (sc.customName !== undefined) {
            const cn = sc.customName != null ? String(sc.customName).trim() : '';
            if (cn && !isAutoSceneNameStr(cn)) out[idx] = cn;
          } else {
            const nm = sc.name != null ? String(sc.name).trim() : '';
            if (nm && !isAutoSceneNameStr(nm)) out[idx] = nm;
          }
        }
      }
      return out;
    }
    if (res.sceneNames && typeof res.sceneNames === 'object') {
      for (const k of Object.keys(res.sceneNames)) {
        const nm = res.sceneNames[k] != null ? String(res.sceneNames[k]).trim() : '';
        if (nm && !isAutoSceneNameStr(nm)) out[k] = nm;
      }
    }
    return out;
  }
  C.refreshSceneNames = async function (opts) {
    if (!C.available() || !(HX.mcp && HX.mcp.has && HX.mcp.has('scene/list'))) return null;
    if (sceneNamesFetching) return null;
    if (!(opts && opts.force) && sceneNamesRetryAfter > Date.now()) return null;
    const gen = sceneNamesGen;
    sceneNamesFetching = true;
    try {
      const res = await HX.mcp.call('scene/list', {}, { quiet: true });
      if (gen !== sceneNamesGen) return null;
      sceneNamesRetryAfter = 0;
      const parsed = parseSceneListNames(res);
      const prevJson = JSON.stringify(C.sceneNames || {});
      const nextJson = JSON.stringify(parsed);
      C.sceneNames = parsed;
      const firstLoad = !C.sceneNamesLoaded;
      C.sceneNamesLoaded = true;
      if (firstLoad || prevJson !== nextJson) HX.emit('cues-structure');
      return parsed;
    } catch (_) {
      if (gen === sceneNamesGen) {
        const retryMs = (typeof C._sceneNamesRetryMs === 'number' && C._sceneNamesRetryMs >= 0)
          ? C._sceneNamesRetryMs : SCENE_NAMES_RETRY_BACKOFF_MS;
        sceneNamesRetryAfter = Date.now() + retryMs;
      }
      return null;
    } finally {
      sceneNamesFetching = false;
    }
  };
  function collectTrackActiveSlots(tr, tid) {
    const out = new Set();
    if (tr) {
      if (typeof tr.playingSlot === 'number' && tr.playingSlot >= 0) out.add(tr.playingSlot);
      if (tr.slots) {
        for (const k of Object.keys(tr.slots)) {
          const s = tr.slots[k];
          if (s && (s.state !== 'stopped' || s.queued)) {
            const idx = typeof s.slot === 'number' ? s.slot : Number(k);
            if (Number.isInteger(idx) && idx >= 0) out.add(idx);
          }
        }
      }
    }
    if (tid != null) {
      const stid = String(tid);
      const ql = trackQueuedLaunchSlot[stid];
      if (ql && typeof ql.slot === 'number' && ql.slot >= 0) out.add(ql.slot);
      if (typeof rec !== 'undefined' && rec) {
        if (rec.queued && rec.queued[stid] && typeof rec.queued[stid].slot === 'number' && rec.queued[stid].slot >= 0) out.add(rec.queued[stid].slot);
        if (rec.active && rec.active[stid] && typeof rec.active[stid].slot === 'number' && rec.active[stid].slot >= 0) out.add(rec.active[stid].slot);
      }
    }
    return out;
  }
  function hasPendingBtaStop() {
    if (trackBtaPendingStop.size === 0) return false;
    const now = Date.now();
    for (const [tid, entry] of trackBtaPendingStop.entries()) {
      const since = typeof entry === 'number' ? entry : (entry && entry.at);
      if (since == null || (now - since) > BTA_PENDING_SAFETY_MS) {
        trackBtaPendingStop.delete(tid);
      }
    }
    return trackBtaPendingStop.size > 0;
  }
  const launchUidPrefix = (HX.tabLeader && HX.tabLeader.id) ? (HX.tabLeader.id + ':') : ('tab-' + Math.random().toString(36).slice(2, 8) + ':');
  const allocLaunchId = () => launchUidPrefix + (nextLaunchId++);
  let pendingLaunchSeq = 0, lastAppliedPollSeq = 0;
  let launchGen = 0, launchInFlight = 0, launchCompletedGen = 0, launchDoneSeq = 0;
  C._seq = () => cmdSeq;
  C._launchGen = () => ({ gen: launchGen, inFlight: launchInFlight, doneGen: launchCompletedGen, doneSeq: launchDoneSeq });
  C.hasPending = () => launchInFlight > 0 || pendingLaunchSeq > lastAppliedPollSeq || Object.keys(rec.queued).length > 0;
  C.clearPending = () => { pendingLaunchSeq = 0; };
  C.isHydrated = () => hydratedBta;
  const isLeaderTab = () => !HX.tabLeader || typeof HX.tabLeader.isLeader !== 'function' || HX.tabLeader.isLeader();
  const ARRREC_MAX_AGE_MS = 12 * 3600 * 1000;
  let prunedStorageKey = '';
  function engineSessionPathStr() {
    const sess = S.session;
    return HX.engineSessionPath || (sess && (sess.path || sess.name)) || '';
  }
  function enginePidStr() {
    return HX.enginePid != null ? String(HX.enginePid) : '0';
  }
  function engineInstanceKey() {
    const sp = engineSessionPathStr();
    if (!sp) return '';
    return sp + ':' + enginePidStr();
  }
  function btaCacheKey() {
    const ek = engineInstanceKey();
    return ek ? 'hx_sv_bta_v1:' + ek : '';
  }
  function pruneStaleStorageKeys() {
    /* Only prune once connected with real engine identity (never during unconnected/demo boot before enginePid is known) */
    if (!C.available() || HX.enginePid == null || String(HX.enginePid) === '0') return;
    const sp = HX.engineSessionPath || (S.session && S.session.path) || '';
    if (!sp) return;
    const ek = sp + ':' + String(HX.enginePid);
    if (prunedStorageKey === ek) return;
    prunedStorageKey = ek;
    try {
      if (typeof localStorage === 'undefined' || !localStorage || typeof localStorage.length !== 'number' || typeof localStorage.key !== 'function') return;
      const keepBta = 'hx_sv_bta_v1:' + ek;
      const keepArr = 'hx_sv_arrrec_v1:' + ek;
      const stale = [];
      for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i);
        if (!k) continue;
        if ((k.startsWith('hx_sv_arrrec_v1:') && k !== keepArr) || (k.startsWith('hx_sv_bta_v1:') && k !== keepBta)) {
          stale.push(k);
        }
      }
      for (const k of stale) {
        try { localStorage.removeItem(k); } catch (_) {}
      }
    } catch (_) {}
  }
  function saveOverridden(broadcastOp, trackId, extra) {
    if (!C.available()) return;
    const k = btaCacheKey();
    const list = Array.from(C.overridden);
    try {
      if (k && typeof localStorage !== 'undefined' && localStorage) {
        if (list.length) localStorage.setItem(k, JSON.stringify(list));
        else localStorage.removeItem(k);
      }
    } catch (_) {}
    if (broadcastOp && HX.tabLeader && HX.tabLeader.broadcast) {
      const msg = { type: 'bta-sync', key: k, op: broadcastOp, ids: list, seq: cmdSeq, at: Date.now() };
      if (Array.isArray(trackId)) msg.trackIds = trackId.map(String);
      else if (trackId != null) msg.trackId = String(trackId);
      if (extra && typeof extra === 'object') Object.assign(msg, extra);
      HX.tabLeader.broadcast(msg);
    }
  }
  function loadOverridden(tracks) {
    try {
      if (typeof localStorage === 'undefined' || !localStorage) return [];
      const k = btaCacheKey();
      if (!k) return [];
      const raw = localStorage.getItem(k);
      if (!raw) return [];
      const arr = JSON.parse(raw);
      if (!Array.isArray(arr)) return [];
      return arr.filter((id) => tracks && Object.prototype.hasOwnProperty.call(tracks, String(id)));
    } catch (_) { return []; }
  }
  HX.on('bta-sync', (msg) => {
    if (!msg) return;
    const k = btaCacheKey();
    if (msg.key && k && msg.key !== k) return;
    if (msg.op === 'clear') {
      btaSeq = ++cmdSeq;
      trackBtaSeq = {};
      trackBtaAt = {};
      trackQueuedLaunchSlot = {};
      optimisticQueued.clear();
      trackBtaPendingStop.clear();
      C.overridden.clear();
      C._engineDiffers = false;
      clearLocalActiveSlots();
      C.syncBackToArr();
      HX.emit('cues');
      HX.emit('back-to-arrangement', { rolling: !!(HX.T && HX.T.playing), demo: !C.available(), fromSync: true });
      return;
    } else if (msg.op === 'clear-track' && msg.trackId != null) {
      const tid = String(msg.trackId);
      const broadcastAt = (typeof msg.at === 'number' && isFinite(msg.at)) ? msg.at : Date.now();
      const btaStartedAt = (typeof msg.startedAt === 'number' && isFinite(msg.startedAt)) ? msg.startedAt : broadcastAt;
      if ((trackLaunchInFlight[tid] || 0) > 0 || (trackLaunchAt[tid] && trackLaunchAt[tid] > btaStartedAt)) {
        C.kick();
        return;
      }
      const localTr = C.tracks && C.tracks[tid];
      const btaSlots = new Set();
      if (Array.isArray(msg.slots)) {
        for (const sl of msg.slots) {
          if (typeof sl === 'number' && Number.isInteger(sl) && sl >= 0) btaSlots.add(sl);
        }
      } else if (typeof msg.slot === 'number' && Number.isInteger(msg.slot) && msg.slot >= 0) {
        btaSlots.add(msg.slot);
      } else {
        for (const sl of collectTrackActiveSlots(localTr, tid)) btaSlots.add(sl);
      }
      delete trackQueuedLaunchSlot[tid];
      optimisticQueued.delete(tid);
      trackBtaSeq[tid] = ++cmdSeq;
      trackBtaAt[tid] = Math.max(trackBtaAt[tid] || 0, broadcastAt, Date.now());
      trackBtaPendingStop.set(tid, { at: broadcastAt, slots: btaSlots.size ? btaSlots : null });
      C.overridden.delete(tid);
      clearLocalTrackSlots(tid);
      if (C.overridden.size === 0 && !C.hasActive()) C._engineDiffers = false;
      C.syncBackToArr();
      HX.emit('cues');
      HX.emit('back-to-arrangement', { rolling: !!(HX.T && HX.T.playing), demo: !C.available(), trackId: tid, fromSync: true });
      C.kick();
      return;
    } else if (Array.isArray(msg.trackIds)) {
      let clearedPending = false;
      const syncAt = (typeof msg.at === 'number' && isFinite(msg.at)) ? msg.at : Date.now();
      for (const id of msg.trackIds) {
        const sid = String(id);
        if (trackBtaPendingStop.delete(sid)) clearedPending = true;
        delete trackBtaSeq[sid];
        delete trackBtaAt[sid];
        trackLaunchSeq[sid] = ++cmdSeq;
        trackLaunchAt[sid] = Math.max(trackLaunchAt[sid] || 0, syncAt);
        C.overridden.add(sid);
      }
      if (clearedPending) C.kick();
    } else if (Array.isArray(msg.ids)) {
      for (const id of msg.ids) {
        const sid = String(id);
        if (trackBtaPendingStop.has(sid)) continue;
        C.overridden.add(sid);
      }
    }
    C.syncBackToArr();
  });
  function arrRecCacheKey() {
    const ek = engineInstanceKey();
    return ek ? 'hx_sv_arrrec_v1:' + ek : '';
  }
  function readArrRecState() {
    try {
      if (typeof localStorage === 'undefined' || !localStorage) return null;
      const k = arrRecCacheKey();
      if (!k) return null;
      const raw = localStorage.getItem(k);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (!parsed || typeof parsed !== 'object') {
        try { localStorage.removeItem(k); } catch (_) {}
        HX.log && HX.log('info', 'arr-rec · discarded malformed persisted capture record');
        return null;
      }
      const curPath = engineSessionPathStr();
      const curPid = enginePidStr();
      let rejectReason = '';
      if (parsed.sessionPath != null && parsed.sessionPath !== curPath) rejectReason = 'session mismatch';
      else if (parsed.enginePid != null && String(parsed.enginePid) !== curPid) rejectReason = 'engine pid mismatch';
      else if (typeof parsed.savedAt !== 'number' || !isFinite(parsed.savedAt)) rejectReason = 'missing savedAt';
      else {
        const age = Date.now() - parsed.savedAt;
        if (age < -60000 || age >= ARRREC_MAX_AGE_MS) rejectReason = 'expired (>12h)';
      }
      if (rejectReason) {
        try { localStorage.removeItem(k); } catch (_) {}
        HX.log && HX.log('info', 'arr-rec · discarded persisted capture (' + rejectReason + ')');
        return null;
      }
      const hasOpen = parsed.active && Object.keys(parsed.active).length > 0;
      const hasQueued = parsed.queued && Object.keys(parsed.queued).length > 0;
      const hasDone = Array.isArray(parsed.completed) && parsed.completed.length > 0;
      return (hasOpen || hasQueued || hasDone) ? parsed : null;
    } catch (_) { return null; }
  }
  function saveArrRecState(forceWrite) {
    if (!C.available()) return;
    if (!forceWrite && !isLeaderTab()) return;
    const k = arrRecCacheKey();
    if (!k) return;
    try {
      if (typeof localStorage === 'undefined' || !localStorage) return;
      const hasOpen = Object.keys(rec.active).length > 0;
      const hasQueued = Object.keys(rec.queued).length > 0;
      const hasDone = rec.completed.length > 0;
      if (!hasOpen && !hasQueued && !hasDone) {
        localStorage.removeItem(k);
        return;
      }
      localStorage.setItem(k, JSON.stringify({
        version: 1,
        savedAt: Date.now(),
        sessionPath: engineSessionPathStr(),
        enginePid: enginePidStr(),
        recEnabled: !!(HX.T && HX.T.rec),
        active: rec.active,
        queued: rec.queued,
        completed: rec.completed,
        stoppingAt: rec.stoppingAt,
        lastPollSample: rec.lastPollSample,
      }));
    } catch (_) {}
  }
  C.hasPersistedArrRec = () => !!readArrRecState();
  function hydratePersistedArrRec(r, tracks, deferFlush) {
    if (hydratedArrRec || !isLeaderTab() || C.hasEngineArrRec()) return;
    hydratedArrRec = true;
    const saved = readArrRecState();
    if (!saved) return;
    const hasEngineSample = !!(r && typeof r.sample === 'number' && isFinite(r.sample));
    const nowSample = hasEngineSample ? r.sample : viewBeatToSample(curBeat());
    let maxId = nextLaunchId;
    if (Array.isArray(saved.completed)) {
      for (const seg of saved.completed) {
        if (!seg || rec.closedIds.has(seg.id)) continue;
        if (!hasEngineSample || typeof seg.launchSample !== 'number' || seg.launchSample >= nowSample) {
          HX.log && HX.log('info', 'arr-rec · discarded stale completed capture on track ' + seg.trackId + ' (engine sample ' + nowSample + ' <= launch ' + seg.launchSample + ')');
          continue;
        }
        rec.closedIds.add(seg.id);
        rec.completed.push(seg);
        if (typeof seg.id === 'number' && seg.id >= maxId) maxId = seg.id + 1;
      }
    }
    if (saved.lastPollSample != null && rec.lastPollSample == null) rec.lastPollSample = saved.lastPollSample;
    let resumedAny = false;
    let closedAny = false;
    const savedActive = saved.active || {};
    for (const tid of Object.keys(savedActive)) {
      const seg = savedActive[tid];
      if (!seg || seg.closed || rec.closedIds.has(seg.id)) continue;
      if (rec.active[tid] && rec.active[tid].id === seg.id) continue; /* already live in this tab */
      if (typeof seg.id === 'number' && seg.id >= maxId) maxId = seg.id + 1;
      if (!hasEngineSample || typeof seg.launchSample !== 'number' || seg.launchSample >= nowSample) {
        HX.log && HX.log('info', 'arr-rec · discarded stale persisted capture on track ' + tid + ' (engine sample ' + nowSample + ' <= launch ' + seg.launchSample + ')');
        continue;
      }
      const tr = tracks && tracks[tid];
      const s = tr && tr.slots && tr.slots[seg.slot];
      const slotStillPlaying = !!(r && r.rolling && tr && tr.playingSlot === seg.slot && s &&
        (s.state === 'running' || s.state === 'waiting_to_stop' || s.state === 'waiting_to_switch' || s.state === 'waiting_for_retrigger'));
      if (slotStillPlaying) {
        rec.active[tid] = Object.assign({}, seg, { closed: false });
        if (saved.stoppingAt && saved.stoppingAt[tid] != null) rec.stoppingAt[tid] = saved.stoppingAt[tid];
        resumedAny = true;
      } else {
        /* Engine stopped after launchSample (or slot stopped): close at current engine sample */
        rec.active[tid] = Object.assign({}, seg, { closed: false });
        const done = closeActiveRecord(tid, nowSample);
        if (done) closedAny = true;
      }
    }
    if (r && r.rolling && hasEngineSample && saved.queued && typeof saved.queued === 'object') {
      for (const tid of Object.keys(saved.queued)) {
        const q = saved.queued[tid];
        if (!q || rec.closedIds.has(q.id) || rec.queued[tid]) continue;
        if (typeof q.queuedAtSample === 'number' && q.queuedAtSample > nowSample) continue;
        rec.queued[tid] = Object.assign({}, q, { queuedAtSeq: 0 });
        resumedAny = true;
      }
    }
    nextLaunchId = Math.max(nextLaunchId, maxId);
    if (resumedAny && HX.T) {
      let changed = false;
      if (saved.recEnabled && !HX.T.rec) { HX.T.rec = true; changed = true; }
      if (r && r.rolling && !HX.T.playing) {
        HX.T.playing = true;
        HX.T.anchorBeat = sampleToViewBeat(nowSample);
        HX.T.anchorT = performance.now();
        changed = true;
      }
      if (changed) HX.emit('transport');
    }
    if (!deferFlush && rec.completed.length > 0 && (closedAny || !resumedAny)) {
      C.flushArrangementRec();
    } else {
      saveArrRecState();
    }
  }
  function persistArrRecOnUnload() {
    if (Object.keys(rec.active).length > 0 || Object.keys(rec.queued).length > 0 || rec.completed.length > 0) saveArrRecState(true);
  }
  HX.on('tab-before-resign', persistArrRecOnUnload);
  if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
    window.addEventListener('beforeunload', persistArrRecOnUnload);
    window.addEventListener('pagehide', persistArrRecOnUnload);
  }
  HX.on('tab-leader', (isL) => {
    if (!isL) {
      /* Always persist in-flight capture state before stepping down and clearing local buffers */
      if (Object.keys(rec.active).length > 0 || Object.keys(rec.queued).length > 0 || rec.completed.length > 0) {
        saveArrRecState(true);
      }
      rec.active = {};
      rec.queued = {};
      rec.stoppingAt = {};
      rec.completed = [];
      rec.lastStopIds = [];
      rec.lastPollSample = null;
    } else {
      /* On promotion / failover, allow hydration from persisted capture records and kick polling immediately */
      hydratedArrRec = false;
      if (C.hasPersistedArrRec()) C.kick();
    }
  });
  function clearLocalTrackSlots(trackId) {
    const tid = String(trackId);
    const tr = C.tracks && C.tracks[tid];
    if (!tr) return;
    tr.playingSlot = -1;
    for (const s of Object.values(tr.slots || {})) {
      if (s) { s.state = 'stopped'; s.queued = false; }
    }
  }
  function clearLocalActiveSlots() {
    for (const tid of Object.keys(C.tracks || {})) clearLocalTrackSlots(tid);
  }

  function readGridEditState() {
    if (typeof HX.gridEditActive !== 'function') return null;
    try {
      const st = HX.gridEditActive();
      if (!st || typeof st !== 'object') return null;
      return { gen: st.gen || 0, inFlight: !!st.inFlight };
    } catch (_) {
      return null;
    }
  }
  const LIVE_SLOT_PLAYBACK_KEYS = ['position', 'positionFraction', 'positionSeconds', 'remainingSeconds'];
  function mergeGridEditSlots(prevSlots, engSlots, staleTrackBta) {
    const merged = {};
    for (const key of Object.keys(prevSlots || {})) {
      const prev = prevSlots[key];
      if (!prev) continue;
      const next = Object.assign({}, prev);
      const slotIdx = prev.slot != null ? prev.slot : key;
      const es = engSlots[slotIdx];
      if (staleTrackBta || !es) {
        next.state = 'stopped';
        next.queued = false;
        for (const pk of LIVE_SLOT_PLAYBACK_KEYS) delete next[pk];
      } else {
        next.state = es.state != null ? es.state : 'stopped';
        next.queued = !!es.queued;
        for (const pk of LIVE_SLOT_PLAYBACK_KEYS) {
          if (es[pk] !== undefined) next[pk] = es[pk];
          else delete next[pk];
        }
      }
      merged[key] = next;
    }
    return merged;
  }

  let inflight = false, timer = 0, failures = 0, pendingKickMs = null;
  async function poll() {
    timer = 0;
    if (!C.available()) { C.sig = ''; rawEngineActive = false; pendingKickMs = null; return; }
    if (inflight) {
      if (pendingKickMs == null) pendingKickMs = 0;
      return;
    }
    inflight = true;
    const pollSeq = cmdSeq;
    const pollDoneGen = launchCompletedGen;
    const pollStartMs = Date.now();
    const gridAtStart = readGridEditState();
    const pollGridGen = gridAtStart ? gridAtStart.gen : null;
    try {
      if (!C.sceneNamesLoaded && !sceneNamesFetching && Date.now() >= sceneNamesRetryAfter && HX.mcp && HX.mcp.has && HX.mcp.has('scene/list')) {
        C.refreshSceneNames().catch(() => {});
      }
      const r = await HX.mcp.call('cue_list', {}, { quiet: true });
      failures = 0;
      const was = C.error; C.error = '';
      const gridNow = readGridEditState();
      const preserveStructure = !!(
        (gridAtStart && gridAtStart.inFlight) ||
        (gridNow && gridNow.inFlight) ||
        (gridNow && pollGridGen != null && gridNow.gen !== pollGridGen)
      );
      if (pollSeq >= btaSeq) apply(r, pollSeq, pollDoneGen, { preserveStructure, pollGridGen, pollStartMs });
      if (was) HX.emit('cues-error', '');
    } catch (e) {
      if (++failures === 3) HX.log('err', 'cue_list · ' + cueErr(e));
      /* said under the grid at once; the playing slots' bars stop moving (C.fraction), since what plays is not known */
      if (C.error !== cueErr(e)) { C.error = cueErr(e); HX.emit('cues-error', cueErr(e)); }
    } finally {
      inflight = false;
      if (pendingKickMs != null) {
        const nextMs = pendingKickMs;
        pendingKickMs = null;
        schedule(nextMs);
      } else {
        schedule();
      }
    }
  }
  /* guarded like transitioning(): a track or slot that is not there yet must not throw out of the poll scheduler */
  function busy() { return rawEngineActive || hasPendingBtaStop() || Object.values(C.tracks || {}).some((t) => t && t.slots && Object.values(t.slots).some((s) => s && (s.state !== 'stopped' || s.queued))); }
  function transitioning() {
    if (optimisticQueued.size > 0 || launchInFlight > 0) return true;
    for (const t of Object.values(C.tracks || {})) {
      if (!t || !t.slots) continue;
      for (const s of Object.values(t.slots)) {
        if (s && (s.queued || s.state === 'waiting_to_start' || s.state === 'waiting_to_switch' || s.state === 'waiting_to_stop' || s.state === 'waiting_for_retrigger')) {
          return true;
        }
      }
    }
    return false;
  }
  /* a read that is due sooner is never put off: the transport event comes with every meter frame (about 20 a second),
     and putting the read off each time would starve the poll */
  let due = 0;
  function schedule(ms) {
    const view = !!(S.ui && S.ui.view === 'session');
    const keepPolling = view || C.hasActive() || C.hasPending() || rawEngineActive || hasPendingBtaStop() || C.hasPersistedArrRec() || Object.keys(rec.active).length > 0 || Object.keys(rec.queued).length > 0;
    if (ms == null && !keepPolling) { if (timer) clearTimeout(timer); timer = 0; return; }   /* another view with no active clips: no polling */
    if (ms != null && inflight) {
      pendingKickMs = pendingKickMs == null ? ms : Math.min(pendingKickMs, ms);
      return;
    }
    const fastScene = sceneConfirmUntil > performance.now() && optimisticQueued.size > 0;
    const wait = ms != null ? ms : !C.available() ? 2000 : fastScene ? 15 : transitioning() ? 35 : busy() ? 150 : 600, at = performance.now() + wait;
    if (timer && due <= at) return;
    if (timer) clearTimeout(timer);
    due = at; timer = setTimeout(poll, wait);
  }
  C.kick = (ms) => schedule(typeof ms === 'number' && isFinite(ms) ? Math.max(0, ms) : 40);

  /* ── Session-to-Arrangement recording (event-driven, idempotent, tempo-map aware, atomic undo) ── */
  const MAX_LOOP_COPIES = 4096;
  const rec = (C.arrRec = {
    active: {},         // trackId -> { id, trackId, slot, launchSample, clipLenSamples, looping, name, closed, lastFrac }
    queued: {},         // trackId -> { id, trackId, slot, queuedAtSeq, queuedAtSample, expectedStartSample, quantize, isRetrigger, clipLenSamples, looping, name }
    stoppingAt: {},     // trackId -> exact expected stop sample for quantized stops
    completed: [],      // finalized segments waiting to flush (deduped by id)
    closedIds: new Set(),
    lastStopIds: [],    // ids closed by captureStopForArrRec so engine stop sample can refine endSample
    lastPollSample: null, // previous poll sample while recording, for loop-wrap detection
    flushing: null,
    lastWritten: 0,
  });
  const slotLenCache = new Map(); // "tid:slot" -> seconds (fallback when engine omits lengthSeconds/beats on MIDI slots)
  const recSr = () => C.sr || (S.session && S.session.sampleRate) || 48000;
  const getTm = () => (HX.grid && typeof HX.grid.get === 'function' ? HX.grid.get() : null);
  const recBarBeats = () => {
    const tm = getTm();
    if (tm && typeof tm.meterAtBar === 'function') return Math.max(1, tm.meterAtBar(1).barQ || 4);
    const m = (S.session && (S.session.meter || S.session.sig)) || [4, 4];
    return Math.max(1, (m[0] || 4) * (4 / (m[1] || 4)));
  };
  const curBeat = () => (typeof HX.pos === 'function' ? HX.pos() : 0);
  const b2sSec = (beat) => (typeof HX.beatsToSec === 'function' ? HX.beatsToSec(beat) : (beat * 60) / ((S.session && S.session.tempo) || 120));
  const s2b = (sec) => (typeof HX.secToBeats === 'function' ? HX.secToBeats(sec) : (sec * ((S.session && S.session.tempo) || 120)) / 60);
  const viewBeatToSample = (vb) => Math.max(0, Math.round(b2sSec(Math.max(0, vb)) * recSr()));
  const sampleToViewBeat = (sample) => s2b(Math.max(0, sample) / recSr());
  const sampleToSec = (sample) => Math.max(0, sample) / recSr();
  const secToSample = (sec) => Math.max(0, Math.round(Math.max(0, sec) * recSr()));
  const sampleToMusicBeat = (sample) => {
    const tm = getTm();
    return tm ? tm.secToBeat(sampleToSec(sample)) : s2b(sampleToSec(sample));
  };
  const musicBeatToSample = (mb) => {
    const tm = getTm();
    return tm ? secToSample(tm.beatToSec(Math.max(0, mb))) : secToSample(b2sSec(Math.max(0, mb)));
  };
  const sampleToBbt = (sample) => {
    const tm = getTm();
    const mb = Math.max(0, sampleToMusicBeat(sample));
    if (tm && typeof tm.beatToBar === 'function' && typeof tm.barToBeat === 'function' && typeof tm.meterAtBar === 'function') {
      const bar = Math.max(1, Math.floor(tm.beatToBar(mb) + 1e-7));
      const m = tm.meterAtBar(bar);
      const beat = 1 + Math.max(0, mb - tm.barToBeat(bar)) / (m.divQ || 1);
      return { bar, beat: Math.round(beat * 10000) / 10000 };
    }
    const barLen = recBarBeats();
    const bar = Math.floor(mb / barLen) + 1;
    const beat = 1 + (mb % barLen);
    return { bar, beat: Math.round(beat * 10000) / 10000 };
  };

  function normalizeQuantCode(raw) {
    const s = String(raw || '').trim().toLowerCase().replace(/\s+/g, '');
    if (!s || s === 'global') return 'global';
    if (s === 'none' || s === 'off') return 'none';
    if (s === '8bars' || s === '8bar') return '8bars';
    if (s === '4bars' || s === '4bar') return '4bars';
    if (s === '2bars' || s === '2bar') return '2bars';
    if (s === '1bar' || s === 'bar') return 'bar';
    if (s === '1/2' || s === 'half') return 'half';
    if (s === '1/4' || s === 'quarter' || s === 'beat') return 'quarter';
    if (s === '1/8' || s === 'eighth') return 'eighth';
    if (s === '1/16' || s === 'sixteenth') return 'sixteenth';
    if (s === '1/32' || s === 'thirtysecond') return 'thirtysecond';
    return 'bar';
  }
  function resolveQuant(slotQuant) {
    let q = normalizeQuantCode(slotQuant);
    if (q === 'global') {
      const g = (S.session && S.session.launchQuantize) || (S.ui && S.ui.globalQuant) || 'bar';
      q = normalizeQuantCode(g);
      if (q === 'global') q = 'bar';
    }
    return q;
  }
  /* Snap a sample position to a quantization grid using the active tempo map (HX.grid / HX.timemap).
     mode: 'ceil' (next grid boundary >= sample) or 'nearest' (closest boundary). */
  function snapSampleToQuant(sample, slotQuant, mode) {
    const q = resolveQuant(slotQuant);
    if (q === 'none') return Math.max(0, Math.round(sample));
    const tm = getTm();
    const mb = sampleToMusicBeat(sample);
    const ceil = mode === 'ceil';
    const barMap = { bar: 1, '2bars': 2, '4bars': 4, '8bars': 8 };
    if (barMap[q]) {
      const stepBars = barMap[q];
      if (tm && typeof tm.beatToBar === 'function' && typeof tm.barToBeat === 'function') {
        const barFloat = tm.beatToBar(mb);
        const rel = (barFloat - 1) / stepBars;
        const idx = ceil ? Math.ceil(rel - 1e-4) : Math.round(rel);
        const targetBar = Math.max(1, 1 + idx * stepBars);
        return musicBeatToSample(tm.barToBeat(targetBar));
      }
      const stepBeats = recBarBeats() * stepBars;
      const snapped = ceil ? Math.ceil(mb / stepBeats - 1e-4) * stepBeats : Math.round(mb / stepBeats) * stepBeats;
      return musicBeatToSample(Math.max(0, snapped));
    }
    const barInt = tm && typeof tm.beatToBar === 'function' ? Math.max(1, Math.floor(tm.beatToBar(mb) + 1e-7)) : 1;
    const meter = tm && typeof tm.meterAtBar === 'function' ? tm.meterAtBar(barInt) : { divQ: 1, barQ: recBarBeats() };
    const divQ = meter.divQ || 1;
    const stepMap = {
      half: Math.max(0.5, (meter.barQ || 4) / 2),
      quarter: divQ,
      eighth: divQ / 2,
      sixteenth: divQ / 4,
      thirtysecond: divQ / 8,
    };
    const step = stepMap[q] || (meter.barQ || 4);
    const barStartMb = tm && typeof tm.barToBeat === 'function' ? tm.barToBeat(barInt) : Math.floor(mb / (meter.barQ || 4)) * (meter.barQ || 4);
    const relBeat = (mb - barStartMb) / step;
    const targetMb = barStartMb + (ceil ? Math.ceil(relBeat - 1e-4) : Math.round(relBeat)) * step;
    return musicBeatToSample(Math.max(0, targetMb));
  }
  function slotLenSecAt(s, atSample, trackId, slotIdx) {
    if (!s) return 0;
    if (s.lengthSeconds > 0) return s.lengthSeconds;
    if (s.lengthSamples > 0) return s.lengthSamples / recSr();
    const slotBeats = s.beats > 0 ? s.beats : (s.lengthBeats > 0 ? s.lengthBeats : 0);
    if (slotBeats > 0) {
      const tm = getTm();
      if (tm && typeof tm.beatToSec === 'function') {
        const mb0 = sampleToMusicBeat(atSample != null ? atSample : viewBeatToSample(curBeat()));
        const dt = tm.beatToSec(mb0 + slotBeats) - tm.beatToSec(mb0);
        if (dt > 0) return dt;
      }
      if (S.session && S.session.tempo > 0) return (slotBeats * 60) / S.session.tempo;
    }
    if (s.regionId && typeof HX.findClip === 'function') {
      const f = HX.findClip(s.regionId);
      if (f && f.clip) {
        if (f.clip.lenS > 0) return f.clip.lenS / recSr();
        if (f.clip.len > 0) return b2sSec(f.clip.len);
      }
    }
    /* Engine 0.5.0 clones MIDI trigger regions with a fresh regionId not in Arrangement playlists:
       resolve the source region length by name on the track in S.session.tracks. */
    if (trackId != null && s.name && typeof HX.track === 'function') {
      const tr = HX.track(String(trackId));
      const clips = tr && Array.isArray(tr.clips) ? tr.clips : null;
      if (clips && clips.length) {
        const exact = clips.find((c) => c && c.name === s.name && (c.lenS > 0 || c.len > 0));
        if (exact) return exact.lenS > 0 ? exact.lenS / recSr() : b2sSec(exact.len);
      }
    }
    if (trackId != null && slotIdx != null) {
      const cached = slotLenCache.get(trackId + ':' + slotIdx);
      if (cached > 0) return cached;
    }
    return 0;
  }
  const isLoopingSlot = (s) => !!(s && (s.followAction === 'again' || s.loop === true));
  const engineArrRecTool = () => {
    if (!HX.mcp || !HX.mcp.connected || !HX.mcp.has) return null;
    return ['session_set_arrangement_record', 'cue_record_to_arrangement'].find((n) => HX.mcp.has(n)) || null;
  };
  C.hasEngineArrRec = () => !!engineArrRecTool();

  function currentPunchBounds() {
    const lp = S.session && S.session.loop;
    if (!lp || !Number.isFinite(lp.start) || !Number.isFinite(lp.end) || lp.end <= lp.start) return { punchIn: null, punchOut: null };
    return {
      punchIn: HX.T && HX.T.punchIn ? viewBeatToSample(lp.start) : null,
      punchOut: HX.T && HX.T.punchOut ? viewBeatToSample(lp.end) : null,
    };
  }
  function activeLoopBounds() {
    const lp = S.session && S.session.loop;
    if (!lp || !lp.on || !Number.isFinite(lp.start) || !Number.isFinite(lp.end) || lp.end <= lp.start) return null;
    const start = viewBeatToSample(lp.start);
    const end = viewBeatToSample(lp.end);
    return end > start ? { start, end } : null;
  }
  function handleLoopWrap(lpStart, lpEnd) {
    const tol = Math.round(recSr() * 0.05);
    /* Move any queued expectedStartSample at/past loop.end to loop.start on wrap */
    for (const qTid of Object.keys(rec.queued)) {
      const q = rec.queued[qTid];
      if (q && q.expectedStartSample >= lpEnd - tol) {
        q.expectedStartSample = lpStart;
      }
    }
    const openTids = Object.keys(rec.active);
    if (!openTids.length) return;
    for (const tid of openTids) {
      const seg = rec.active[tid];
      if (!seg || seg.closed) continue;
      const slot = seg.slot;
      const slotObj = C.slot(tid, slot) || {
        lengthSamples: seg.clipLenSamples,
        loop: seg.looping,
        name: seg.name,
      };
      const done = closeActiveRecord(tid, lpEnd, { pinnedEnd: true });
      if (done) done.pinnedEnd = true;
      openActiveRecord(tid, slot, lpStart, slotObj);
    }
  }
  C.onLoopWrap = function (startBeat, endBeat) {
    if (C.hasEngineArrRec()) return;
    if (!(HX.T && HX.T.rec && HX.T.playing)) return;
    if (!Object.keys(rec.active).length) return;
    const lpStart = viewBeatToSample(startBeat);
    const lpEnd = viewBeatToSample(endBeat);
    if (lpEnd > lpStart) handleLoopWrap(lpStart, lpEnd);
  };
  function openActiveRecord(trackId, slot, launchSample, slotObj, idOverride, extra) {
    const tid = String(trackId);
    const start = Math.max(0, Math.round(launchSample));
    if (rec.active[tid]) {
      closeActiveRecord(tid, Math.max(rec.active[tid].launchSample, start));
    }
    const lenSec = slotLenSecAt(slotObj, start, tid, slot);
    const id = idOverride || allocLaunchId();
    rec.active[tid] = Object.assign({
      id,
      trackId: tid,
      slot,
      launchSample: start,
      clipLenSamples: lenSec > 0 ? Math.round(lenSec * recSr()) : 0,
      looping: isLoopingSlot(slotObj),
      name: (slotObj && slotObj.name) || '',
      closed: false,
      lastFrac: -1,
      lastSeenPlayingSample: start,
    }, extra || {});
    saveArrRecState();
    return rec.active[tid];
  }
  function pushCompletedSegment(seg, tid, launchSample, rawStart, rawEnd, punch, pinnedEnd) {
    const winStart = punch.punchIn != null ? Math.max(rawStart, punch.punchIn) : rawStart;
    const winEnd = punch.punchOut != null ? Math.min(rawEnd, punch.punchOut) : rawEnd;
    const minSamples = Math.round(recSr() * 0.02);
    if (winEnd - winStart < minSamples) return null;
    const done = {
      id: seg.id,
      trackId: tid,
      slot: seg.slot,
      launchSample, // un-clamped phase origin (Punch In trims head to startSample without shifting phase)
      startSample: winStart,
      endSample: winEnd,
      punchOutSample: punch.punchOut,
      clipLenSamples: seg.clipLenSamples,
      looping: seg.looping,
      name: seg.name,
      pinnedEnd: !!pinnedEnd,
    };
    rec.completed.push(done);
    saveArrRecState();
    return done;
  }
  function closeActiveRecord(trackId, endSample, opts) {
    const tid = String(trackId);
    const seg = rec.active[tid];
    if (!seg || seg.closed || rec.closedIds.has(seg.id)) {
      delete rec.active[tid];
      return null;
    }
    seg.closed = true;
    rec.closedIds.add(seg.id);
    delete rec.active[tid];
    delete rec.stoppingAt[tid];

    const endRounded = Math.max(0, Math.round(endSample));
    const punch = currentPunchBounds();
    const baseStart = seg.recStartSample != null ? Math.max(seg.launchSample, seg.recStartSample) : seg.launchSample;
    const lp = activeLoopBounds();
    const prevSample = (opts && opts.prevPollSample != null) ? opts.prevPollSample : rec.lastPollSample;
    const wrapTol = Math.round(recSr() * 0.1);
    const wrappedBeforeClose = !!(lp && !(opts && opts.pinnedEnd) && (endRounded < seg.launchSample || (prevSample != null && endRounded < prevSample - wrapTol)));
    /* If transport wrapped across the loop boundary right before Stop (before a poll observed the wrap),
       never drop the take: close pass 1 at loop.end and also emit pass 2 from loop.start to endRounded. */
    if (wrappedBeforeClose) {
      const pass1 = pushCompletedSegment(seg, tid, seg.launchSample, baseStart, lp.end, punch, true);
      const pass2Seg = Object.assign({}, seg, { id: allocLaunchId() });
      const pass2 = pushCompletedSegment(pass2Seg, tid, lp.start, lp.start, endRounded, punch, false);
      return pass2 || pass1;
    }
    const rawEnd = Math.max(seg.launchSample, endRounded);
    const done = pushCompletedSegment(seg, tid, seg.launchSample, baseStart, rawEnd, punch, !!(opts && opts.pinnedEnd));
    if (done && prevSample != null) done.prevPollSample = prevSample;
    return done;
  }
  function closeAllActiveRecords(endSample) {
    stopSeq = ++cmdSeq;
    const prevPoll = rec.lastPollSample;
    rec.lastPollSample = null;
    const end = Math.max(0, Math.round(endSample));
    const closed = [];
    Object.keys(rec.active).forEach((tid) => {
      const done = closeActiveRecord(tid, end, { prevPollSample: prevPoll });
      if (done && !done.pinnedEnd) closed.push(done.id);
    });
    /* Pending quantized launches that never started playing are discarded (zero phantom clips). */
    rec.queued = {};
    rec.stoppingAt = {};
    rec.lastStopIds = closed;
    saveArrRecState();
    return closed;
  }
  function recordLaunchEvent(trackId, slot, atSample, fromStopped, slotObj) {
    if (!isLeaderTab()) return;
    const tid = String(trackId);
    delete rec.stoppingAt[tid];
    const qCode = resolveQuant(slotObj && slotObj.quantize);
    const lenSec = slotLenSecAt(slotObj, atSample, tid, slot);
    const atRounded = Math.max(0, Math.round(atSample));
    const expectedStart = qCode === 'none' ? atRounded : snapSampleToQuant(atRounded, slotObj && slotObj.quantize, 'ceil');
    const onGridNow = Math.abs(expectedStart - atRounded) <= Math.round(recSr() * 0.02);
    const prevSlot = rec.active[tid] ? rec.active[tid].slot : null;
    const isHandover = prevSlot != null && prevSlot !== slot;
    const isRetrigger = prevSlot != null && prevSlot === slot;
    if ((qCode === 'none' && !isHandover && !isRetrigger) || (fromStopped && onGridNow)) {
      delete rec.queued[tid];
      const launchAt = qCode === 'none' ? atRounded : expectedStart;
      openActiveRecord(tid, slot, launchAt, slotObj, null, {
        fromStopped: !!fromStopped,
        confirmedByPoll: !fromStopped,
      });
      return;
    }
    /* Quantized launches and same-track None-quantize handovers/retriggers wait in rec.queued until
       cue_list confirms after the launch RPC settles, so rejected retriggers never split the active take. */
    const prevQueued = rec.queued[tid] || null;
    rec.queued[tid] = {
      id: allocLaunchId(),
      trackId: tid,
      slot,
      queuedAtSeq: cmdSeq,
      queuedAtSample: atRounded,
      expectedStartSample: expectedStart,
      fromStopped: !!fromStopped,
      quantize: qCode,
      isRetrigger,
      isHandover,
      missedPolls: 0,
      prevQueued,
      clipLenSamples: lenSec > 0 ? Math.round(lenSec * recSr()) : 0,
      looping: isLoopingSlot(slotObj),
      name: (slotObj && slotObj.name) || '',
    };
    saveArrRecState();
  }
  function dropQueuedForFailedLaunch(trackIds, slot, queuedSeq) {
    let changed = false;
    let optCleared = false;
    for (const rawTid of trackIds) {
      const tid = String(rawTid);
      const opt = optimisticQueued.get(tid);
      if (opt && opt.slot === slot && (queuedSeq == null || opt.seq === queuedSeq)) {
        optimisticQueued.delete(tid);
        optCleared = true;
      }
      const ql = trackQueuedLaunchSlot[tid];
      if (ql && ql.slot === slot && (queuedSeq == null || ql.seq === queuedSeq)) {
        delete trackQueuedLaunchSlot[tid];
      }
      const q = rec.queued[tid];
      if (!q) continue;
      if (q.slot === slot && (queuedSeq == null || q.queuedAtSeq === queuedSeq)) {
        let fallback = q.prevQueued || null;
        while (fallback && fallback._failed) fallback = fallback.prevQueued || null;
        if (fallback) rec.queued[tid] = fallback;
        else delete rec.queued[tid];
        changed = true;
      } else if (queuedSeq != null) {
        let cur = q.prevQueued;
        while (cur) {
          if (cur.slot === slot && cur.queuedAtSeq === queuedSeq) {
            cur._failed = true;
            break;
          }
          cur = cur.prevQueued;
        }
      }
    }
    if (changed) saveArrRecState();
    if (optCleared) HX.emit('cues');
  }
  function resolveStoppedEndSample(tr, tid, act, nowSample, tolSamples, rSr) {
    const stopTarget = rec.stoppingAt[tid];
    if (stopTarget != null && nowSample >= stopTarget - tolSamples && nowSample <= stopTarget + rSr * 1.5) {
      return stopTarget;
    }
    const prevSlot = (tr && tr.slots && tr.slots[act.slot]) || C.slot(tid, act.slot);
    if (act.confirmedByPoll && act.lastSeenPlayingSample != null) {
      const lastSeen = Math.max(act.launchSample, act.lastSeenPlayingSample);
      const qCode = resolveQuant(prevSlot && prevSlot.quantize);
      if (qCode !== 'none') {
        const snappedUp = snapSampleToQuant(lastSeen, prevSlot && prevSlot.quantize, 'ceil');
        if (snappedUp > lastSeen && snappedUp <= nowSample) {
          return snappedUp;
        }
      }
      return lastSeen;
    }
    const snapped = snapSampleToQuant(nowSample, prevSlot && prevSlot.quantize, 'nearest');
    if (Math.abs(snapped - nowSample) <= rSr * 0.45) return snapped;
    return nowSample;
  }
  function trackArrRecordingFromCues(r, tracks, pollSeq, pollDoneGen) {
    if (C.hasEngineArrRec() || !isLeaderTab()) return;
    if (pollSeq != null && pollSeq < stopSeq) return; // stale poll started before stop / rec-off / BTA: never reopen
    const nowSample = (r && typeof r.sample === 'number') ? r.sample : viewBeatToSample(curBeat());
    const rSr = (r && r.sampleRate) || recSr();
    /* Ignore any rolling:false poll whose request was issued before the latest launch generation completed */
    if (r && !r.rolling) {
      if (launchInFlight > 0) return;
      if (pollDoneGen != null && pollDoneGen < launchGen) return;
      if (pollSeq != null && pollSeq < launchDoneSeq) return;
    }
    const recActive = !!(HX.T && HX.T.rec && HX.T.playing && r && r.rolling);
    if (!recActive) {
      if (Object.keys(rec.active).length) {
        closeAllActiveRecords(nowSample);
        C.flushArrangementRec();
      }
      return;
    }
    const tolSamples = Math.round(rSr * 0.04);
    const lp = activeLoopBounds();
    if (lp && rec.lastPollSample != null && nowSample < rec.lastPollSample - Math.round(rSr * 0.1)) {
      handleLoopWrap(lp.start, lp.end);
    }
    rec.lastPollSample = nowSample;
    if (Object.keys(rec.active).length > 0) saveArrRecState();
    const launchPending = launchInFlight > 0 ||
      (pollSeq != null && pendingLaunchSeq > 0 && pollSeq < pendingLaunchSeq) ||
      (pollSeq != null && pollSeq < launchDoneSeq) ||
      (pollDoneGen != null && pollDoneGen < launchGen);
    for (const tid of Object.keys(tracks)) {
      const tr = tracks[tid];
      const pSlot = tr.playingSlot;
      const s = pSlot >= 0 ? tr.slots[pSlot] : null;
      const isPlayingNow = !!(s && (s.state === 'running' || s.state === 'waiting_to_stop' || s.state === 'waiting_to_switch' || s.state === 'waiting_for_retrigger'));
      const isOutgoingState = !!(s && (s.state === 'waiting_to_switch' || s.state === 'waiting_to_stop'));
      const canOpenNew = !!(s && (s.state === 'running' || s.state === 'waiting_for_retrigger'));
      const hasQueuedSlotOnTrack = Object.values(tr.slots || {}).some((sl) => sl && (sl.queued || sl.state === 'waiting_to_start'));
      let q = rec.queued[tid];
      const act = rec.active[tid];
      if (q && q.isHandover && q.quantize === 'none' && !launchPending && (pollSeq == null || pollSeq >= q.queuedAtSeq)) {
        const qSlotObj = tr.slots && tr.slots[q.slot];
        const incomingPlaying = pSlot === q.slot && isPlayingNow;
        const incomingQueued = !!(qSlotObj && (qSlotObj.queued || qSlotObj.state === 'waiting_to_start')) || !!(s && s.state === 'waiting_to_switch');
        if (incomingPlaying || incomingQueued) {
          q.missedPolls = 0;
        } else {
          q.missedPolls = (q.missedPolls || 0) + 1;
          if (q.missedPolls >= 2) {
            delete rec.queued[tid];
            q = null;
            saveArrRecState();
          }
        }
      }
      const noneHandoverPending = !!(q && q.isHandover && q.quantize === 'none');

      if (isPlayingNow) {
        /* 1. Queued re-trigger of the same slot: wait for boundary / wrap (and settled RPC for None), then close old and open new */
        if (q && q.isRetrigger && q.slot === pSlot && canOpenNew && !(q.quantize === 'none' && launchPending) && (pollSeq == null || pollSeq >= q.queuedAtSeq)) {
          const frac = s.positionFraction;
          const wrapped = act && frac != null && act.lastFrac >= 0 && frac + 0.05 < act.lastFrac;
          const pastBoundary = nowSample >= q.expectedStartSample - tolSamples && s.state !== 'waiting_for_retrigger';
          if (wrapped || pastBoundary) {
            let retriggerAt = q.expectedStartSample;
            if (q.quantize === 'none') {
              const lenSec = slotLenSecAt(s, nowSample, tid, pSlot);
              if (s.positionFraction != null && lenSec > 0 && s.positionFraction >= 0) {
                const est = Math.max(0, Math.round(nowSample - s.positionFraction * lenSec * rSr));
                retriggerAt = act ? Math.max(act.launchSample, Math.min(nowSample, est)) : Math.min(nowSample, est);
              }
            }
            delete rec.queued[tid];
            openActiveRecord(tid, pSlot, retriggerAt, s, q.id);
          }
        } else if (q && !q.isRetrigger && q.slot === pSlot && canOpenNew && (pollSeq == null || pollSeq >= q.queuedAtSeq)) {
          /* 2. Queued switch / new clip launch confirmed playing: open incoming and close outgoing at the same sample */
          const lenSec = slotLenSecAt(s, nowSample, tid, pSlot);
          let startSample = q.expectedStartSample;
          if (lp && startSample >= lp.end - tolSamples && nowSample < lp.end - tolSamples) {
            startSample = lp.start;
          }
          if (q.quantize === 'none') {
            if (s.positionFraction != null && lenSec > 0 && s.positionFraction >= 0) {
              const est = Math.max(0, Math.round(nowSample - s.positionFraction * lenSec * rSr));
              startSample = act ? Math.max(act.launchSample, Math.min(nowSample, est)) : Math.min(nowSample, est);
            } else {
              startSample = nowSample;
            }
          } else if (s.positionFraction != null && lenSec > 0 && s.positionFraction >= 0) {
            const est = Math.max(0, Math.round(nowSample - s.positionFraction * lenSec * rSr));
            if (q.fromStopped && Math.abs(est - q.queuedAtSample) < Math.abs(est - startSample) && Math.abs(est - q.queuedAtSample) <= rSr * 0.5) {
              startSample = q.queuedAtSample;
            } else if (Math.abs(est - startSample) > rSr * 0.5) {
              startSample = snapSampleToQuant(est, s.quantize, 'nearest');
            }
          } else if (startSample > nowSample + tolSamples) {
            /* Unknown clip length (e.g. MIDI on 0.5.0): never open with launchSample ahead of nowSample */
            const snapped = snapSampleToQuant(nowSample, s.quantize, 'nearest');
            startSample = snapped <= nowSample + tolSamples ? snapped : nowSample;
          }
          delete rec.queued[tid];
          openActiveRecord(tid, pSlot, startSample, s, q.id);
        } else if (canOpenNew && !launchPending && !isOutgoingState && !hasQueuedSlotOnTrack && !q && (!act || act.slot !== pSlot)) {
          /* 3. Clip started via follow-action or external trigger (no local queue entry);
                never reopen or backdate while the outgoing slot is waiting_to_switch / waiting_to_stop or any slot is queued. */
          const lenSec = slotLenSecAt(s, nowSample, tid, pSlot);
          let startSample = nowSample;
          if (s.positionFraction != null && lenSec > 0 && s.positionFraction >= 0) {
            const raw = Math.max(0, Math.round(nowSample - s.positionFraction * lenSec * rSr));
            startSample = snapSampleToQuant(raw, s.quantize, 'nearest');
          } else {
            startSample = snapSampleToQuant(nowSample, s.quantize, 'nearest');
          }
          openActiveRecord(tid, pSlot, startSample, s);
        }
        /* Keep clipLenSamples, lastFrac, and lastSeenPlayingSample up to date on active record */
        const cur = rec.active[tid];
        if (cur && cur.slot === pSlot) {
          const wasConfirmed = !!cur.confirmedByPoll;
          cur.confirmedByPoll = true;
          cur.lastSeenPlayingSample = nowSample;
          if (cur.fromStopped && !wasConfirmed) {
            if (lp && (cur.launchSample < lp.start - tolSamples || cur.launchSample >= lp.end) && nowSample >= lp.start - tolSamples && nowSample < lp.end) {
              cur.launchSample = lp.start;
              saveArrRecState();
            } else {
              const lenSec = slotLenSecAt(s, nowSample, tid, pSlot);
              if (s.positionFraction != null && lenSec > 0 && s.positionFraction >= 0) {
                const est = Math.max(0, Math.round(nowSample - s.positionFraction * lenSec * rSr));
                if (Math.abs(est - cur.launchSample) > rSr * 0.5) {
                  cur.launchSample = snapSampleToQuant(est, s.quantize, 'nearest');
                  saveArrRecState();
                }
              }
            }
          }
          if (!cur.clipLenSamples) {
            const lenSec = slotLenSecAt(s, cur.launchSample, tid, pSlot);
            if (lenSec > 0) cur.clipLenSamples = Math.round(lenSec * rSr);
          }
          if (s.positionFraction != null) cur.lastFrac = s.positionFraction;
        } else if (cur && cur.slot !== pSlot && !launchPending && !noneHandoverPending) {
          const curSlotObj = tr.slots && tr.slots[cur.slot];
          if (!curSlotObj || curSlotObj.state === 'stopped') {
            closeActiveRecord(tid, resolveStoppedEndSample(tr, tid, cur, nowSample, tolSamples, rSr));
          }
        }
      } else if (act && !launchPending && !noneHandoverPending && !(s && s.state === 'waiting_to_start' && pSlot === act.slot)) {
        /* Track stopped playing: snap to quantize boundary in (lastSeen, nowSample] when quantized, else lastSeenPlayingSample */
        closeActiveRecord(tid, resolveStoppedEndSample(tr, tid, act, nowSample, tolSamples, rSr));
      }
    }
  }
  C.onRecChange = function (isRec) {
    cmdSeq++;
    const engTool = engineArrRecTool();
    if (engTool) {
      return call(engTool, { enabled: !!isRec }, 'Arrangement Record');
    }
    if (!isLeaderTab()) return Promise.resolve({ written: 0, trackIds: [] });
    if (isRec) {
      if ((HX.T && HX.T.playing) || C.rolling) {
        const at = viewBeatToSample(curBeat());
        if (C.available()) {
          for (const tid of Object.keys(C.tracks || {})) {
            const tr = C.tracks[tid];
            if (!tr || tr.playingSlot < 0) continue;
            const s = tr.slots && tr.slots[tr.playingSlot];
            if (s && (s.state === 'running' || s.state === 'waiting_to_stop' || s.state === 'waiting_to_switch' || s.state === 'waiting_for_retrigger')) {
              const lenSec = slotLenSecAt(s, at, tid, tr.playingSlot);
              /* Punching Rec ON mid-clip: keep clip's real launch phase so Punch-In head trim aligns if needed */
              const phaseStart = (s.positionFraction != null && lenSec > 0) ? Math.max(0, Math.round(at - s.positionFraction * lenSec * recSr())) : at;
              const r0 = openActiveRecord(tid, tr.playingSlot, phaseStart, s);
              /* Store explicit punch-in start = at by adjusting after? Keep launchSample=phaseStart and cap start via recStartSample */
              r0.recStartSample = at;
            }
          }
          C.kick();
        } else {
          for (const tid of Object.keys(S.launched || {})) {
            const L = S.launched[tid];
            if (L && !L.queued) {
              const r0 = openActiveRecord(tid, L.scene, viewBeatToSample(L.startBeat), { lengthSeconds: b2sSec(L.len || 4), loop: true });
              r0.recStartSample = at;
            }
          }
        }
      }
      return Promise.resolve({ written: 0, trackIds: [] });
    }
    closeAllActiveRecords(viewBeatToSample(curBeat()));
    return C.flushArrangementRec();
  };
  C.captureStopForArrRec = function (stopBeat) {
    if (C.hasEngineArrRec() || !isLeaderTab()) return false;
    let stopSample = viewBeatToSample(stopBeat != null ? stopBeat : curBeat());
    if (!hydratedArrRec && C.hasPersistedArrRec()) {
      const saved = readArrRecState();
      if (saved && saved.lastPollSample != null && saved.lastPollSample > stopSample) {
        stopSample = saved.lastPollSample;
      }
      const synthTracks = {};
      if (saved && saved.active) {
        for (const tid of Object.keys(saved.active)) {
          const seg = saved.active[tid];
          if (!seg) continue;
          synthTracks[tid] = { playingSlot: seg.slot, slots: { [seg.slot]: { state: 'running' } } };
        }
      }
      hydratePersistedArrRec({ sample: stopSample, rolling: true }, synthTracks, true);
    }
    if (!Object.keys(rec.active).length && !Object.keys(rec.queued).length && !rec.completed.length) {
      stopSeq = ++cmdSeq;
      return false;
    }
    closeAllActiveRecords(stopSample);
    return rec.completed.length > 0;
  };
  C.updateStopSampleForArrRec = function (engSample) {
    if (typeof engSample !== 'number' || !isFinite(engSample) || !rec.lastStopIds.length) return;
    const ids = new Set(rec.lastStopIds);
    const minSamples = Math.round(recSr() * 0.02);
    const lp = activeLoopBounds();
    const engRounded = Math.max(0, Math.round(engSample));
    const wrapTol = Math.round(recSr() * 0.1);
    for (let i = rec.completed.length - 1; i >= 0; i--) {
      const seg = rec.completed[i];
      if (!ids.has(seg.id) || seg.pinnedEnd) continue;
      const wrappedBeforeStop = !!(lp && (engRounded < seg.startSample || (seg.prevPollSample != null && engRounded < seg.prevPollSample - wrapTol)));
      if (wrappedBeforeStop) {
        /* Engine wrapped past loop.end right before stop: preserve pass 1 up to loop.end and emit pass 2 from loop.start */
        seg.endSample = seg.punchOutSample != null ? Math.min(lp.end, seg.punchOutSample) : lp.end;
        seg.pinnedEnd = true;
        const punch = currentPunchBounds();
        const pass2Seg = Object.assign({}, seg, { id: allocLaunchId() });
        pushCompletedSegment(pass2Seg, seg.trackId, lp.start, lp.start, engRounded, punch, false);
        continue;
      }
      let winEnd = Math.max(seg.startSample, engRounded);
      if (seg.punchOutSample != null) winEnd = Math.min(winEnd, seg.punchOutSample);
      if (winEnd - seg.startSample < minSamples) rec.completed.splice(i, 1);
      else seg.endSample = winEnd;
    }
    rec.lastStopIds = [];
  };

  async function undoEngineStepBatch(steps, dir, trackIds, restoreLengthBeats) {
    const tool = dir === 'undo' ? 'session_undo' : 'session_redo';
    const back = dir === 'undo' ? 'session_redo' : 'session_undo';
    const seq = dir === 'undo' ? [...steps].reverse() : steps;
    let done = 0;
    let bad = null;
    for (let i = 0; i < seq.length; i++) {
      const want = seq[i];
      let r;
      try { r = await HX.mcp.call(tool, { count: 1 }); } catch (e) { bad = cueErr(e); break; }
      const moved = dir === 'undo' ? r.undoDepthAfter < r.undoDepthBefore : r.redoDepthAfter < r.redoDepthBefore;
      const name = dir === 'undo' ? r.nextRedo : r.nextUndo;
      if (!moved) { bad = 'the engine has nothing to ' + (dir === 'undo' ? 'undo' : 'redo'); break; }
      if (HX.passesStep && HX.passesStep(name, want)) { done++; i--; continue; }   // the loop was moved after it
      if (want && name && String(name).toLowerCase() !== want) {
        await HX.mcp.call(back, { count: 1 }).catch(() => {});
        bad = 'the engine\u2019s last step is \u201c' + name + '\u201d, not this edit';
        break;
      }
      done++;
    }
    if (bad) {
      if (done) await HX.mcp.call(back, { count: done }).catch(() => {});
      if (HX.refreshRegions && trackIds.length) await HX.refreshRegions(trackIds).catch(() => {});
      throw new Error(bad);
    }
    if (typeof restoreLengthBeats === 'number' && S.session) S.session.lengthBeats = restoreLengthBeats;
    if (HX.refreshRegions && trackIds.length) await HX.refreshRegions(trackIds).catch(() => {});
    if (HX.arrange) HX.arrange.dirty = true;
    HX.emit('arrange');
  }

  async function snapshotTrackRegionIds(trackId) {
    if (!HX.mcp || !HX.mcp.has || !HX.mcp.has('track_get_regions')) return new Set();
    try {
      const r = await HX.mcp.call('track_get_regions', { id: trackId }, { quiet: true });
      return new Set(((r && r.regions) || []).map((rg) => String(rg.regionId || rg.id)));
    } catch (_) {
      return new Set();
    }
  }
  async function findInsertedRegionId(trackId, reqStart, beforeIds, fallbackName) {
    if (!HX.mcp || !HX.mcp.has || !HX.mcp.has('track_get_regions')) return null;
    try {
      const r = await HX.mcp.call('track_get_regions', { id: trackId }, { quiet: true });
      const regs = (r && r.regions) || [];
      const fresh = regs.filter((rg) => !beforeIds.has(String(rg.regionId || rg.id)));
      const pool = fresh.length ? fresh : regs;
      let best = null, bestDist = Infinity;
      for (const rg of pool) {
        const s = rg.positionSamples != null ? rg.positionSamples : rg.startSample;
        if (typeof s !== 'number') continue;
        const d = Math.abs(s - reqStart);
        if (d < bestDist) { bestDist = d; best = rg; }
      }
      if (best && (fresh.length || bestDist <= recSr() * 1.0 || (fallbackName && best.name === fallbackName))) {
        return String(best.regionId || best.id);
      }
    } catch (_) {}
    return null;
  }
  async function resizeCapturedRegion(trackId, res, reqStart, trimStart, trimEnd, beforeIds) {
    const canSamples = !!(HX.mcp && HX.mcp.has && HX.mcp.has('region_resize_samples'));
    const canBbt = !!(HX.mcp && HX.mcp.has && HX.mcp.has('region_resize_bbt'));
    if (!canSamples && !canBbt) return { ok: true, resized: false, regionId: res.regionId };
    let targetId = String(res.regionId);
    let lastErr = null;
    if (canSamples) {
      try {
        const rr = await HX.mcp.call('region_resize_samples', {
          regionId: targetId,
          startSample: Math.round(trimStart),
          endSample: Math.round(trimEnd),
        });
        return { ok: true, resized: !(rr && rr.resized === false), regionId: targetId };
      } catch (e) {
        lastErr = e;
        /* MIDI "Region has no playlist" on 0.5.0: recover real playlist regionId via track_get_regions and retry */
        const recovered = await findInsertedRegionId(trackId, reqStart, beforeIds, res.name);
        if (recovered && recovered !== targetId) {
          targetId = recovered;
          beforeIds.add(targetId);
          try {
            const rr2 = await HX.mcp.call('region_resize_samples', {
              regionId: targetId,
              startSample: Math.round(trimStart),
              endSample: Math.round(trimEnd),
            });
            return { ok: true, resized: !(rr2 && rr2.resized === false), regionId: targetId };
          } catch (e2) {
            lastErr = e2;
          }
        }
      }
    }
    if (canBbt) {
      const b0 = sampleToBbt(trimStart), b1 = sampleToBbt(trimEnd);
      try {
        const rb = await HX.mcp.call('region_resize_bbt', {
          regionId: targetId,
          startBar: b0.bar,
          startBeat: b0.beat,
          endBar: b1.bar,
          endBeat: b1.beat,
        });
        return { ok: true, resized: !(rb && rb.resized === false), regionId: targetId };
      } catch (e3) {
        lastErr = e3;
      }
    }
    const tr = HX.track ? HX.track(trackId) : null;
    const tName = (tr && tr.name) || ('Track ' + trackId);
    const msg = 'Could not trim recorded clip on ' + tName + ': ' + (lastErr ? lastErr.message : 'resize failed');
    HX.log && HX.log('err', 'region_resize · ' + msg);
    HX.toast && HX.toast(msg, 4200);
    return { ok: false, resized: false, error: lastErr ? lastErr.message : 'resize failed', regionId: targetId };
  }

  C.flushArrangementRec = function () {
    if (C.hasEngineArrRec() || !isLeaderTab()) { rec.completed = []; return Promise.resolve({ written: 0, trackIds: [] }); }
    const doFlush = async () => {
      const batch = rec.completed.splice(0, rec.completed.length);
      if (!batch.length) { saveArrRecState(); return { written: 0, trackIds: [] }; }
      const prevLengthBeats = (S.session && S.session.lengthBeats) || 0;
      const writtenTracks = new Set();
      let written = 0;
      let maxEndBeat = 0;

      if (!C.available()) {
        const addedClips = []; // [{ trackId, clip }]
        for (const seg of batch) {
          const t = HX.track(seg.trackId);
          if (!t) continue;
          const sc = S.scenes && S.scenes[seg.slot];
          const tIdx = S.session.tracks.indexOf(t);
          const slot = sc && sc.slots && sc.slots[tIdx];
          const src = slot && slot.clipId && HX.findClip ? HX.findClip(slot.clipId) : null;
          const winStartBeat = sampleToViewBeat(seg.startSample);
          const winEndBeat = sampleToViewBeat(seg.endSample);
          const launchBeat = sampleToViewBeat(seg.launchSample);
          const baseLen = (slot && slot.len) || (src && src.clip && src.clip.len) || Math.max(0.25, winEndBeat - launchBeat);
          let copyStart = launchBeat;
          const maxIter = seg.looping ? MAX_LOOP_COPIES : 1;
          for (let iter = 0; iter < maxIter && copyStart < winEndBeat - 1e-4; iter++) {
            const copyEnd = copyStart + baseLen;
            if (copyEnd <= winStartBeat + 1e-4) {
              if (!seg.looping) break;
              copyStart = copyEnd;
              continue;
            }
            const trimStart = Math.max(copyStart, winStartBeat);
            const trimEnd = Math.min(copyEnd, winEndBeat);
            const pieceLen = trimEnd - trimStart;
            if (pieceLen < 0.05) break;
            const headOffset = Math.max(0, trimStart - copyStart);
            const c = src && src.clip ? Object.assign({}, src.clip, {
              id: 'arrrec-' + seg.trackId + '-' + Date.now() + '-' + written,
              start: trimStart,
              len: pieceLen,
              offset: (src.clip.offset || 0) + headOffset,
            }) : {
              id: 'arrrec-' + seg.trackId + '-' + Date.now() + '-' + written,
              name: seg.name || (slot && slot.name) || (t.name + ' Clip'),
              kind: t.kind || 'audio',
              start: trimStart,
              len: pieceLen,
              offset: headOffset,
              peaks: [],
              notes: [],
            };
            t.clips.push(c);
            addedClips.push({ trackId: seg.trackId, clip: c });
            written++;
            writtenTracks.add(seg.trackId);
            maxEndBeat = Math.max(maxEndBeat, trimEnd);
            if (!seg.looping) break;
            copyStart = copyEnd;
          }
        }
        let nextLengthBeats = prevLengthBeats;
        if (written && maxEndBeat > prevLengthBeats) {
          const bar = recBarBeats();
          nextLengthBeats = Math.ceil((maxEndBeat + bar * 4) / bar) * bar;
          S.session.lengthBeats = nextLengthBeats;
        }
        rec.lastWritten = written;
        if (written) {
          const label = 'Record Session to Arrangement (' + written + ' clip' + (written === 1 ? '' : 's') + ')';
          S.history.push({
            label,
            ops: [],
            source: 'you',
            t: Date.now(),
            undo: () => {
              for (const item of addedClips) {
                const tr = HX.track(item.trackId);
                if (!tr) continue;
                const ix = tr.clips.indexOf(item.clip);
                if (ix >= 0) tr.clips.splice(ix, 1);
              }
              if (S.session) S.session.lengthBeats = prevLengthBeats;
              if (HX.arrange) HX.arrange.dirty = true;
              HX.emit('arrange');
              HX.emit('session-light');
            },
            redo: () => {
              for (const item of addedClips) {
                const tr = HX.track(item.trackId);
                if (tr && !tr.clips.includes(item.clip)) tr.clips.push(item.clip);
              }
              if (S.session) S.session.lengthBeats = nextLengthBeats;
              if (HX.arrange) HX.arrange.dirty = true;
              HX.emit('arrange');
              HX.emit('session-light');
            },
          });
          S.future = [];
          HX.emit('history');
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
      const tol = Math.round(recSr() * 0.02);
      const engineSteps = [];
      const trackBeforeIds = new Map();
      const resizeErrors = [];

      for (const seg of batch) {
        if (!trackBeforeIds.has(seg.trackId)) {
          const trMeta = C.tracks && C.tracks[seg.trackId];
          const isMidi = (trMeta && trMeta.dataType === 'midi') || (HX.track && (HX.track(seg.trackId) || {}).kind === 'midi');
          trackBeforeIds.set(seg.trackId, isMidi ? await snapshotTrackRegionIds(seg.trackId) : new Set());
        }
        const beforeIds = trackBeforeIds.get(seg.trackId);
        let copyStart = seg.launchSample;
        const winStart = seg.startSample;
        let nextStartOnTrack = null;
        for (const other of batch) {
          if (other === seg || other.trackId !== seg.trackId) continue;
          if (other.startSample > winStart && (nextStartOnTrack == null || other.startSample < nextStartOnTrack)) {
            nextStartOnTrack = other.startSample;
          }
        }
        const winEnd = nextStartOnTrack != null ? Math.min(seg.endSample, nextStartOnTrack) : seg.endSample;
        const maxIter = seg.looping ? MAX_LOOP_COPIES : 1;

        for (let iter = 0; iter < maxIter && copyStart < winEnd - tol; iter++) {
          if (seg.clipLenSamples > 0 && copyStart + seg.clipLenSamples <= winStart + tol) {
            if (!seg.looping) break;
            copyStart += seg.clipLenSamples;
            continue;
          }
          const reqStart = Math.round(copyStart);
          let res = null;
          try {
            res = await HX.mcp.call('cue_capture_to_arrangement', {
              track_id: seg.trackId,
              slot: seg.slot,
              at_sample: reqStart,
            });
          } catch (e) {
            HX.log && HX.log('err', 'cue_capture_to_arrangement · ' + cueErr(e));
            HX.toast && HX.toast('Could not capture clip: ' + cueErr(e), 4200);
            break;
          }
          if (!res || !res.regionId) break;
          engineSteps.push('capture cue to arrangement');
          const gotLen = typeof res.lengthSamples === 'number' && res.lengthSamples > 0 ? res.lengthSamples : seg.clipLenSamples;
          const copyEnd = reqStart + gotLen;

          /* If actual clip ended wholly before Punch In, undo this capture and advance to next loop iteration */
          if (gotLen > 0 && copyEnd <= winStart + tol) {
            if (HX.mcp.has && HX.mcp.has('session_undo')) {
              await HX.mcp.call('session_undo', { count: 1 }).catch(() => {});
              engineSteps.pop();
            }
            if (!seg.looping) break;
            copyStart = copyEnd;
            continue;
          }

          written++;
          writtenTracks.add(seg.trackId);
          const trimStart = Math.max(reqStart, winStart);
          const trimEnd = gotLen > 0 ? Math.min(copyEnd, winEnd) : winEnd;
          const needHeadTrim = trimStart > reqStart + tol;
          const clampedToNext = nextStartOnTrack != null && copyEnd > nextStartOnTrack;
          const needTailTrim = gotLen > 0 && (clampedToNext ? copyEnd > trimEnd : copyEnd > trimEnd + tol);

          if ((needHeadTrim || needTailTrim) && trimEnd > trimStart) {
            const rz = await resizeCapturedRegion(seg.trackId, res, reqStart, trimStart, trimEnd, beforeIds);
            if (rz.ok && rz.resized) engineSteps.push('resize region');
            if (!rz.ok) resizeErrors.push(rz.error);
            if (rz.regionId) beforeIds.add(String(rz.regionId));
            maxEndBeat = Math.max(maxEndBeat, sampleToViewBeat(trimEnd));
          } else {
            beforeIds.add(String(res.regionId));
            maxEndBeat = Math.max(maxEndBeat, sampleToViewBeat(gotLen > 0 ? copyEnd : winEnd));
          }

          if (!gotLen || gotLen <= 0 || !seg.looping || copyEnd >= winEnd - tol) break;
          const nextPos = reqStart + gotLen;
          if (nextPos <= copyStart) break;
          copyStart = nextPos;
        }
      }

      const tids = Array.from(writtenTracks);
      let nextLengthBeats = prevLengthBeats;
      if (written && maxEndBeat > prevLengthBeats) {
        const bar = recBarBeats();
        nextLengthBeats = Math.ceil((maxEndBeat + bar * 4) / bar) * bar;
        S.session.lengthBeats = nextLengthBeats;
      }
      rec.lastWritten = written;
      if (tids.length) {
        if (engineSteps.length) {
          const label = 'Record Session to Arrangement (' + written + ' clip' + (written === 1 ? '' : 's') + ')';
          const stepSnap = engineSteps.slice();
          const tidSnap = tids.slice();
          S.history.push({
            label,
            ops: [],
            source: 'you',
            t: Date.now(),
            engineSteps: stepSnap,
            trackIds: tidSnap,
            undo: () => undoEngineStepBatch(stepSnap, 'undo', tidSnap, prevLengthBeats),
            redo: () => undoEngineStepBatch(stepSnap, 'redo', tidSnap, nextLengthBeats),
          });
          S.future = [];
          HX.emit('history');
        }
        if (HX.refreshRegions) {
          try { await HX.refreshRegions(tids); } catch (_) {}
        }
        if (HX.arrange) HX.arrange.dirty = true;
        HX.emit('arrange');
        if (!resizeErrors.length) {
          HX.toast && HX.toast('Recorded ' + written + ' Session clip' + (written === 1 ? '' : 's') + ' to Arrangement', 2600);
        }
      }
      saveArrRecState();
      return { written, trackIds: tids, engineSteps: engineSteps.slice(), resizeErrors };
    };
    const run = () => (typeof HX.serial === 'function' ? HX.serial(doFlush) : doFlush());
    const next = (rec.flushing ? rec.flushing.then(run, run) : run());
    rec.flushing = next;
    next.then(() => { if (rec.flushing === next) rec.flushing = null; }, () => { if (rec.flushing === next) rec.flushing = null; });
    return next;
  };
  C.apply = apply;

  function apply(r, pollSeq, pollDoneGen, opts) {
    if (pollSeq != null && pollSeq < btaSeq) return;
    if (pollSeq != null) {
      lastAppliedPollSeq = Math.max(lastAppliedPollSeq, pollSeq);
      if (pendingLaunchSeq > 0 && lastAppliedPollSeq >= pendingLaunchSeq) pendingLaunchSeq = 0;
    }
    const gridNow = readGridEditState();
    const preserveStructure = (opts && typeof opts.preserveStructure === 'boolean')
      ? opts.preserveStructure
      : !!(gridNow && (gridNow.inFlight || (opts && opts.pollGridGen != null && gridNow.gen !== opts.pollGridGen)));
    const pollStartMs = (opts && typeof opts.pollStartMs === 'number' && isFinite(opts.pollStartMs)) ? opts.pollStartMs : null;
    const isStaleTrackBta = (tid) => !!(
      (pollSeq != null && trackBtaSeq[tid] && pollSeq < trackBtaSeq[tid]) ||
      (pollStartMs != null && trackBtaAt[tid] && pollStartMs < trackBtaAt[tid])
    );
    const isPendingStopActive = (tid) => {
      const entry = trackBtaPendingStop.get(tid);
      if (!entry) return false;
      const since = typeof entry === 'number' ? entry : entry.at;
      if (since == null || (Date.now() - since) > BTA_PENDING_SAFETY_MS) {
        trackBtaPendingStop.delete(tid);
        return false;
      }
      return true;
    };
    const prevTracks = C.tracks || {};
    const tracks = {};
    const engineTracks = {};
    let maxRow = -1;
    if (r && Array.isArray(r.overriddenTrackIds)) {
      C.overridden.clear();
      for (const oid of r.overriddenTrackIds) {
        const sOid = String(oid);
        if (isStaleTrackBta(sOid) || isPendingStopActive(sOid)) continue;
        C.overridden.add(sOid);
      }
    }
    const hasTopBool = !!(r && (
      typeof r.backToArrangement === 'boolean' ||
      typeof r.sessionDiffers === 'boolean' ||
      typeof r.sessionDiffersFromArrangement === 'boolean' ||
      Array.isArray(r.overriddenTrackIds)
    ));
    if (r && typeof r.backToArrangement === 'boolean') {
      C._engineDiffers = r.backToArrangement;
      if (!r.backToArrangement) C.overridden.clear();
    } else if (r && typeof r.sessionDiffers === 'boolean') {
      C._engineDiffers = r.sessionDiffers;
      if (!r.sessionDiffers) C.overridden.clear();
    } else if (r && typeof r.sessionDiffersFromArrangement === 'boolean') {
      C._engineDiffers = r.sessionDiffersFromArrangement;
      if (!r.sessionDiffersFromArrangement) C.overridden.clear();
    } else {
      C._engineDiffers = null;
    }
    let hasPerTrackBool = false;
    let anyActiveNow = false;
    let anyRawEngActive = false;
    let suppressedStaleTrack = false;
    let anyClearedPendingOnStop = false;
    if (pollSeq != null) {
      for (const qtid of Object.keys(trackQueuedLaunchSlot)) {
        const ql = trackQueuedLaunchSlot[qtid];
        if (!ql || pollSeq >= ql.seq) delete trackQueuedLaunchSlot[qtid];
      }
    }
    /* a reply whose tracks is not a list, or a list with an empty slot, is read as no tracks there */
    for (const t of (r && Array.isArray(r.tracks) ? r.tracks : [])) {
      if (!t || typeof t !== 'object') continue;
      const tid = String(t.trackId);
      const rawEngActive = t.playingSlot >= 0 || (t.slots || []).some((s) => s && (s.state !== 'stopped' || s.queued));
      if (rawEngActive) anyRawEngActive = true;
      if (trackBtaPendingStop.has(tid)) {
        if (!rawEngActive) {
          trackBtaPendingStop.delete(tid);
          C.overridden.delete(tid);
          anyClearedPendingOnStop = true;
        } else {
          const pendingEntry = trackBtaPendingStop.get(tid);
          if (pendingEntry && typeof pendingEntry === 'object') {
            const suppressedSlots = pendingEntry.slots instanceof Set
              ? pendingEntry.slots
              : (typeof pendingEntry.slot === 'number' ? new Set([pendingEntry.slot]) : null);
            if (suppressedSlots && suppressedSlots.size > 0) {
              const diffPlaying = t.playingSlot >= 0 && !suppressedSlots.has(t.playingSlot);
              const diffSlotActive = (t.slots || []).some((s) => s && !suppressedSlots.has(s.slot) && (s.state !== 'stopped' || s.queued));
              if (diffPlaying || diffSlotActive) trackBtaPendingStop.delete(tid);
            }
          }
        }
      }
      const staleTrackBta = isStaleTrackBta(tid) || (isPendingStopActive(tid) && rawEngActive);
      const slots = {};
      const explicitTrackOverride = typeof t.sessionOverride === 'boolean' ? t.sessionOverride
        : typeof t.leftArrangement === 'boolean' ? t.leftArrangement
        : typeof t.cueOverridesDisk === 'boolean' ? t.cueOverridesDisk
        : typeof t.backToArrangement === 'boolean' ? t.backToArrangement
        : typeof t.cueOverride === 'boolean' ? t.cueOverride : null;
      if (explicitTrackOverride !== null) hasPerTrackBool = true;
      let active = !staleTrackBta && t.playingSlot >= 0;
      for (const s of t.slots || []) {
        const slotCopy = staleTrackBta ? Object.assign({}, s, { state: 'stopped', queued: false }) : s;
        slots[s.slot] = slotCopy;
        maxRow = Math.max(maxRow, s.slot);
        if (!staleTrackBta && (s.state !== 'stopped' || s.queued)) active = true;
      }
      if (staleTrackBta) {
        suppressedStaleTrack = true;
        C.overridden.delete(tid);
        optimisticQueued.delete(tid);
      } else {
        if (active) anyActiveNow = true;
        if (explicitTrackOverride === true || active) C.overridden.add(tid);
        else if (explicitTrackOverride === false && !active) C.overridden.delete(tid);
        const opt = optimisticQueued.get(tid);
        if (opt) {
          const optSlot = slots[opt.slot];
          const confirmed = (t.playingSlot === opt.slot) || !!(optSlot && (optSlot.state !== 'stopped' || optSlot.queued));
          const minAge = typeof opt.confirmAfterMs === 'number' ? opt.confirmAfterMs : 0;
          const postLaunchPoll = opt.doneSeq != null && pollSeq != null && pollSeq >= opt.doneSeq && (Date.now() - opt.at) >= minAge;
          const expired = (Date.now() - opt.at) > OPTIMISTIC_QUEUED_TTL_MS;
          if (confirmed || postLaunchPoll || expired) optimisticQueued.delete(tid);
        }
      }
      const engPlayingSlot = staleTrackBta ? -1 : t.playingSlot;
      engineTracks[t.trackId] = { playingSlot: engPlayingSlot, slots, name: t.name, dataType: t.dataType };
      const stopPend = trackStopPending.get(tid);
      let suppressPendingStop = false;
      if (stopPend) {
        if (!rawEngActive || (trackLaunchSeq[tid] || 0) > stopPend.seq || performance.now() > stopPend.until) {
          trackStopPending.delete(tid);
        } else {
          suppressPendingStop = true;
        }
      }
      /* A poll is stale for a track when it was read before the reply now shown for it. A poll that started WHILE that
         track's launch was in flight carries the launch's own seq (a launch bumps cmdSeq again only when it ends), and it
         may have read the engine before it switched: it is stale too. Not for a stop: a stop does not bump cmdSeq when it
         ends, so the polls after it carry the stop's seq and must be read. */
      const appliedSeq = trackAppliedSeq[tid];
      const readBeforeReply = pollSeq != null && appliedSeq && (pollSeq < appliedSeq || (pollSeq === appliedSeq && trackLaunchSeq[tid] === appliedSeq));
      const staleTrackLaunch = !staleTrackBta && readBeforeReply && Object.prototype.hasOwnProperty.call(prevTracks, t.trackId) && prevTracks[t.trackId];
      if (suppressPendingStop) {
        const stoppedSlots = {};
        for (const sk of Object.keys(slots)) {
          stoppedSlots[sk] = Object.assign({}, slots[sk], { state: 'stopped', queued: false });
        }
        tracks[t.trackId] = { playingSlot: -1, slots: stoppedSlots, name: t.name, dataType: t.dataType };
      } else if (staleTrackLaunch) {
        const prevTr = prevTracks[t.trackId];
        tracks[t.trackId] = prevTr;
        if (prevTr.playingSlot >= 0 || Object.values(prevTr.slots || {}).some((s) => s && (s.state !== 'stopped' || s.queued))) {
          anyActiveNow = true;
          anyRawEngActive = true;
        }
      } else if (preserveStructure && Object.prototype.hasOwnProperty.call(prevTracks, t.trackId) && prevTracks[t.trackId]) {
        const prevTr = prevTracks[t.trackId];
        tracks[t.trackId] = {
          playingSlot: engPlayingSlot,
          slots: mergeGridEditSlots(prevTr.slots, slots, staleTrackBta),
          name: prevTr.name != null ? prevTr.name : t.name,
          dataType: prevTr.dataType != null ? prevTr.dataType : t.dataType,
        };
      } else {
        tracks[t.trackId] = engineTracks[t.trackId];
      }
    }
    rawEngineActive = anyRawEngActive;
    if ((suppressedStaleTrack || anyClearedPendingOnStop) && !anyActiveNow && C.overridden.size === 0) {
      C._engineDiffers = false;
    }
    pruneStaleStorageKeys();
    if (!hydratedBta) {
      hydratedBta = true;
      if (!hasTopBool && !hasPerTrackBool) {
        /* Engine 0.5.0 lacks explicit BTA booleans in cue_list: restore engine-instance-scoped
           (sessionPath + enginePid) state regardless of sample === 0 so reload at 1.1.1 preserves BTA. */
        for (const id of loadOverridden(engineTracks)) C.overridden.add(String(id));
      }
    }
    if (!hasTopBool && !hasPerTrackBool) saveOverridden();
    C.tracks = tracks; C.sample = Number(r.sample) || 0; C.rolling = !!r.rolling; C.sr = r.sampleRate || (S.session && S.session.sampleRate) || C.sr; C.at = performance.now();
    if (!preserveStructure || !C.rows) {
      /* a missing or non-numeric scene count must not make the grid NaN rows tall */
      const scenes = Number(r.scenes);
      C.rows = Math.max(8, Math.min(Number.isFinite(scenes) && scenes > 0 ? scenes : 64, maxRow + 2));
    }
    hydratePersistedArrRec(r, engineTracks);
    trackArrRecordingFromCues(r, engineTracks, pollSeq, pollDoneGen);
    C.syncBackToArr();
    /* what the grid shows (names, filled slots, rows, launch settings) vs what only its lights show (states) */
    const sig = C.rows + '|' + Object.keys(tracks).map((id) => id + ':' + Object.values(tracks[id].slots).map((s) => [s.slot, s.name, s.regionId, s.launchStyle, s.quantize, s.followAction, s.followAction2, s.followProbability, s.followCount, s.useFollowLength && s.followLength ? s.followLength.bars : 0, s.gainDb, s.stretchable, s.tempo, s.beats, s.cueIsolated, (s.jumpTargets || []).join('.'), (s.jumpTargets2 || []).join('.')].join('/')).join(',')).join(';');
    if (!preserveStructure && sig !== C.sig) { C.sig = sig; HX.emit('cues-structure'); } else HX.emit('cues');
  }

  const LAUNCH_REPLY_KEYS = [
    'playing', 'activelyPlaying', 'queuedStop',
    'position', 'positionFraction', 'positionSamples', 'positionSeconds', 'remainingSeconds',
    'lengthSamples', 'lengthSeconds', 'beats', 'tempo', 'quantize', 'launchStyle',
  ];
  function applyLaunchReply(trackId, slotIdx, r, myQueuedSeq) {
    if (!r || typeof r !== 'object' || typeof r.state !== 'string') return false;
    const stid = String(trackId);
    const n = Number(slotIdx);
    if (r.trackId != null && String(r.trackId) !== stid) return false;
    if (r.slot != null && Number(r.slot) !== n) return false;
    if ((trackCmdSeq[stid] || 0) !== myQueuedSeq) return false;
    if (allStopSeq >= myQueuedSeq || btaSeq >= myQueuedSeq) return false;
    if ((trackBtaSeq[stid] && trackBtaSeq[stid] >= myQueuedSeq) || trackBtaPendingStop.has(stid)) return false;
    const tr = (C.tracks && (C.tracks[stid] || C.tracks[trackId])) || null;
    if (!tr || !tr.slots) return false;
    const prevSlot = tr.slots[n] || tr.slots[String(n)] || null;
    const nextSlot = Object.assign({}, prevSlot || { slot: n, empty: false }, {
      slot: n,
      empty: r.empty !== undefined ? !!r.empty : false,
      state: r.state,
      queued: !!r.queued,
    });
    for (const k of LAUNCH_REPLY_KEYS) {
      if (r[k] !== undefined) nextSlot[k] = r[k];
    }
    const isRunning = (
      r.state === 'running' ||
      r.state === 'waiting_to_switch' ||
      r.state === 'waiting_to_stop' ||
      r.state === 'waiting_for_retrigger' ||
      (r.activelyPlaying === true && r.state !== 'waiting_to_start' && r.state !== 'stopped')
    );
    const isQueued = !isRunning && (!!r.queued || r.state === 'waiting_to_start');
    tr.slots[n] = nextSlot;
    const opt = optimisticQueued.get(stid);
    if (isRunning) {
      tr.playingSlot = n;
      for (const k of Object.keys(tr.slots)) {
        if (Number(k) === n) continue;
        const other = tr.slots[k];
        if (other && (other.state !== 'stopped' || other.queued)) {
          other.state = 'stopped';
          other.queued = false;
          for (const pk of LIVE_SLOT_PLAYBACK_KEYS) delete other[pk];
        }
      }
      if (opt && opt.seq === myQueuedSeq) optimisticQueued.delete(stid);
      rawEngineActive = true;
      C.rolling = true;
      C.at = performance.now();
      trackAppliedSeq[stid] = Math.max(trackAppliedSeq[stid] || 0, myQueuedSeq);
      C.overridden.add(stid);
      C.syncBackToArr();
      HX.emit('cues');
      return 'running';
    }
    if (isQueued) {
      if (opt && opt.seq === myQueuedSeq) optimisticQueued.delete(stid);
      trackAppliedSeq[stid] = Math.max(trackAppliedSeq[stid] || 0, myQueuedSeq);
      HX.emit('cues');
      return 'queued';
    }
    if (r.state === 'stopped' && !r.queued) {
      if (opt && opt.seq === myQueuedSeq) optimisticQueued.delete(stid);
      trackAppliedSeq[stid] = Math.max(trackAppliedSeq[stid] || 0, myQueuedSeq);
      HX.emit('cues');
      return 'stopped';
    }
    return false;
  }

  async function call(name, args, label, opts) {
    if (HX.exportBusy && HX.exportBusy() && name !== 'cue_list') { HX.transportBusy && HX.transportBusy(); return null; }
    const skipKick = !!(opts && opts.skipKick);
    const kickMs = opts && typeof opts.kickMs === 'number' ? opts.kickMs : undefined;
    try { const r = await HX.mcp.call(name, args); if (!skipKick) C.kick(kickMs); return r; }
    catch (e) { if (!(HX.exportRefused && HX.exportRefused(e))) HX.toast((label || name) + ': ' + cueErr(e), 3600); C.kick(kickMs); return null; }
  }

  function extractEngineSample(res) {
    if (!res || typeof res !== 'object') return null;
    if (typeof res.sample === 'number' && isFinite(res.sample)) return Math.max(0, Math.round(res.sample));
    if (res.transport && typeof res.transport.sample === 'number' && isFinite(res.transport.sample)) return Math.max(0, Math.round(res.transport.sample));
    return null;
  }
  function resolveFromStoppedAtSample(rawSample, loopOnFromStopped) {
    if (loopOnFromStopped) {
      const lp = activeLoopBounds();
      if (lp && (rawSample < lp.start || rawSample >= lp.end)) return lp.start;
    }
    return rawSample;
  }
  function reconcileFromStoppedLaunch(trackIds, playRes, loopOnFromStopped) {
    let engSample = extractEngineSample(playRes);
    const lp = loopOnFromStopped ? activeLoopBounds() : null;
    if (lp && engSample != null && (engSample < lp.start || engSample >= lp.end)) engSample = lp.start;
    if (engSample == null) return;
    const tol = Math.round(recSr() * 0.15);
    let changed = false;
    for (const rawTid of trackIds) {
      const tid = String(rawTid);
      const act = rec.active[tid];
      if (act && act.fromStopped && !act.confirmedByPoll) {
        const slotObj = C.slot(tid, act.slot);
        const qCode = resolveQuant(slotObj && slotObj.quantize);
        const snapped = qCode === 'none' ? engSample : snapSampleToQuant(engSample, slotObj && slotObj.quantize, 'nearest');
        const nextStart = Math.abs(snapped - engSample) <= tol ? snapped : engSample;
        if (Math.abs(nextStart - act.launchSample) > Math.round(recSr() * 0.02)) {
          act.launchSample = nextStart;
          changed = true;
        }
      }
      const q = rec.queued[tid];
      if (q && q.fromStopped) {
        q.queuedAtSample = engSample;
        q.expectedStartSample = q.quantize === 'none' ? engSample : snapSampleToQuant(engSample, q.quantize, 'ceil');
      }
    }
    if (changed) {
      if (HX.T && HX.T.playing) {
        HX.T.anchorBeat = sampleToViewBeat(engSample);
        HX.T.anchorT = performance.now();
      }
      saveArrRecState();
    }
  }
  async function ensureRolling() {
    if (!(HX.T && HX.T.playing)) {
      if (typeof HX.play === 'function') return await HX.play(undefined, { fromSession: true });
      else if (HX.mcp && HX.mcp.has && HX.mcp.has('transport_play')) {
        try { return await HX.mcp.call('transport_play', {}); } catch (_) {}
      }
    }
    return null;
  }
  HX.launch = async function (trackId, n, opts) {
    const extra = {};
    if (opts && typeof opts === 'object') {
      if (typeof opts.velocity === 'number' && Number.isFinite(opts.velocity)) {
        extra.velocity = Math.max(0, Math.min(1, opts.velocity));
      }
      if (opts.legato === true) extra.legato = true;
    }
    const hasExtra = Object.keys(extra).length > 0;
    if (!C.available()) {
      const r = mock.launch(trackId, n, hasExtra ? extra : undefined);
      const L = S.launched && S.launched[trackId];
      if (L) {
        delete trackBtaSeq[String(trackId)];
        delete trackBtaAt[String(trackId)];
        trackBtaPendingStop.delete(String(trackId));
        C.overridden.add(String(trackId));
        if (HX.T && HX.T.rec) openActiveRecord(trackId, n, viewBeatToSample(L.startBeat), { lengthSeconds: b2sSec(L.len || 4), loop: true });
      } else {
        if (HX.T && HX.T.playing) C.overridden.add(String(trackId));
        if (HX.T && HX.T.rec) closeActiveRecord(trackId, viewBeatToSample(curBeat()));
      }
      C.syncBackToArr();
      return r;
    }
    const slotObj = C.slot(trackId, n);
    if (!slotObj) return HX.stopTrackClip(trackId);
    if (HX.exportBusy && HX.exportBusy()) { HX.transportBusy && HX.transportBusy(); return null; }
    const fromStopped = !(HX.T && HX.T.playing);
    const loopOnFromStopped = !!(fromStopped && S.session && S.session.loop && S.session.loop.on);
    const atSample = resolveFromStoppedAtSample(viewBeatToSample(curBeat()), loopOnFromStopped);
    if (HX.T && HX.T.rec && HX.tabLeader && HX.tabLeader.claim) HX.tabLeader.claim(true);
    const myGen = ++launchGen;
    launchInFlight++;
    const myQueuedSeq = ++cmdSeq;
    pendingLaunchSeq = myQueuedSeq;
    const stid = String(trackId);
    trackLaunchSeq[stid] = myQueuedSeq;
    trackCmdSeq[stid] = myQueuedSeq;
    trackLaunchAt[stid] = Date.now();
    trackLaunchInFlight[stid] = (trackLaunchInFlight[stid] || 0) + 1;
    trackQueuedLaunchSlot[stid] = { slot: n, seq: myQueuedSeq };
    optimisticQueued.set(stid, { slot: n, seq: myQueuedSeq, doneSeq: null, at: trackLaunchAt[stid] });
    if (HX.T && HX.T.rec && !C.hasEngineArrRec()) {
      recordLaunchEvent(trackId, n, atSample, fromStopped, slotObj);
    }
    delete trackBtaSeq[stid];
    delete trackBtaAt[stid];
    trackBtaPendingStop.delete(stid);
    trackStopPending.delete(stid);
    C.overridden.add(stid);
    const launchArgs = hasExtra ? Object.assign({ track_id: trackId, slot: n }, extra) : { track_id: trackId, slot: n };
    let launchOk = false;
    let appliedKind = false;
    let kickDelay = 0;
    try {
      let playRes = null;
      let launchPromise = null;
      if (loopOnFromStopped) {
        saveOverridden('set', [stid]);
        C.syncBackToArr();
        HX.emit('cues');
        playRes = await ensureRolling();
        if (fromStopped && HX.T && HX.T.rec && !C.hasEngineArrRec()) reconcileFromStoppedLaunch([trackId], playRes, true);
        launchPromise = call('cue_launch', launchArgs, 'Launch', { skipKick: true });
      } else {
        /* Dispatch POST /mcp before localStorage + DOM paint so the engine starts processing in parallel */
        launchPromise = call('cue_launch', launchArgs, 'Launch', { skipKick: true });
        saveOverridden('set', [stid]);
        C.syncBackToArr();
        HX.emit('cues');
      }
      const r = await launchPromise;
      const refused = !r || r.ok === false || !!r.error;
      if (refused) {
        dropQueuedForFailedLaunch([trackId], n, myQueuedSeq);
      } else {
        launchOk = true;
        appliedKind = applyLaunchReply(trackId, n, r, myQueuedSeq);
        if (appliedKind === 'queued' && r && r.quantize === 'none') kickDelay = 10;
      }
      if (!refused && !loopOnFromStopped) {
        playRes = await ensureRolling();
        if (fromStopped && HX.T && HX.T.rec && !C.hasEngineArrRec()) reconcileFromStoppedLaunch([trackId], playRes, false);
      }
      return r;
    } catch (err) {
      dropQueuedForFailedLaunch([trackId], n, myQueuedSeq);
      throw err;
    } finally {
      trackLaunchInFlight[stid] = Math.max(0, (trackLaunchInFlight[stid] || 1) - 1);
      launchInFlight = Math.max(0, launchInFlight - 1);
      launchCompletedGen = Math.max(launchCompletedGen, myGen);
      launchDoneSeq = ++cmdSeq;
      if (launchOk) {
        const opt = optimisticQueued.get(stid);
        if (opt && opt.seq === myQueuedSeq) opt.doneSeq = launchDoneSeq;
      }
      C.kick(kickDelay);
    }
  };
  HX.launchScene = async function (n) {
    if (!C.available()) {
      const r = mock.launchScene(n);
      const nowSample = viewBeatToSample(curBeat());
      Object.keys(S.launched || {}).forEach((tid) => {
        const L = S.launched[tid];
        C.overridden.add(String(tid));
        if (HX.T && HX.T.rec && L) openActiveRecord(tid, n, viewBeatToSample(L.startBeat), { lengthSeconds: b2sSec(L.len || 4), loop: true });
      });
      if (HX.T && HX.T.rec) {
        Object.keys(rec.active).forEach((tid) => { if (!S.launched[tid]) closeActiveRecord(tid, nowSample); });
      }
      C.syncBackToArr();
      return r;
    }
    if (HX.exportBusy && HX.exportBusy()) { HX.transportBusy && HX.transportBusy(); return null; }
    if (HX.T && HX.T.rec && HX.tabLeader && HX.tabLeader.claim) HX.tabLeader.claim(true);
    const myGen = ++launchGen;
    launchInFlight++;
    const myQueuedSeq = ++cmdSeq;
    const fromStopped = !(HX.T && HX.T.playing);
    const loopOnFromStopped = !!(fromStopped && S.session && S.session.loop && S.session.loop.on);
    const atSample = resolveFromStoppedAtSample(viewBeatToSample(curBeat()), loopOnFromStopped);
    const launchedTids = [];
    const overriddenTids = [];
    const sceneLaunchAt = Date.now();
    const prevStoppingByTid = {};
    const clearedQueuedByTid = {};
    for (const tid of Object.keys(C.tracks || {})) {
      const tr = C.tracks[tid];
      if (!tr) continue;
      const rawTarget = tr.slots && tr.slots[n];
      const slotObj = rawTarget && !rawTarget.empty ? rawTarget : null;
      if (slotObj) {
        const stid = String(tid);
        launchedTids.push(tid);
        overriddenTids.push(stid);
        trackLaunchSeq[stid] = myQueuedSeq;
        trackCmdSeq[stid] = myQueuedSeq;
        trackLaunchAt[stid] = sceneLaunchAt;
        trackLaunchInFlight[stid] = (trackLaunchInFlight[stid] || 0) + 1;
        trackQueuedLaunchSlot[stid] = { slot: n, seq: myQueuedSeq };
        optimisticQueued.set(stid, { slot: n, seq: myQueuedSeq, doneSeq: null, at: sceneLaunchAt, confirmAfterMs: 35 });
        delete trackBtaSeq[stid];
        delete trackBtaAt[stid];
        trackBtaPendingStop.delete(stid);
        trackStopPending.delete(stid);
        C.overridden.add(stid);
        if (HX.T && HX.T.rec && !C.hasEngineArrRec()) {
          recordLaunchEvent(tid, n, atSample, fromStopped, slotObj);
        }
      } else if (tr.playingSlot >= 0 || rec.active[tid] || rec.queued[tid]) {
        const slotKey = String(tid) + ':' + n;
        const targetIsolated = !!(
          (rawTarget && (rawTarget.cueIsolated || rawTarget.cue_isolated)) ||
          (typeof HX.isEmptySlotNoStop === 'function' && HX.isEmptySlotNoStop(tid, n)) ||
          (S && S.noStopSlots && (typeof S.noStopSlots.has === 'function' ? S.noStopSlots.has(slotKey) : !!S.noStopSlots[slotKey])) ||
          (typeof document !== 'undefined' && document && typeof document.querySelector === 'function' && (() => {
            try {
              const el = document.querySelector('.slot.no-stop[data-key="' + String(tid).replace(/"/g, '\\"') + ':' + n + '"]');
              return !!el;
            } catch (_) { return false; }
          })())
        );
        if (targetIsolated) continue;
        if (tr.playingSlot >= 0) {
          const stid = String(tid);
          overriddenTids.push(stid);
          C.overridden.add(stid);
        }
        if (HX.T && HX.T.rec && !C.hasEngineArrRec()) {
          if (rec.queued[tid]) {
            clearedQueuedByTid[tid] = rec.queued[tid];
            delete rec.queued[tid];
          }
          if (rec.active[tid]) {
            prevStoppingByTid[tid] = Object.prototype.hasOwnProperty.call(rec.stoppingAt, tid) ? rec.stoppingAt[tid] : undefined;
            const actSlot = C.slot(tid, rec.active[tid].slot);
            rec.stoppingAt[tid] = snapSampleToQuant(atSample, actSlot && actSlot.quantize, 'ceil');
          }
        }
      }
    }
    const rollbackSceneLaunch = () => {
      dropQueuedForFailedLaunch(launchedTids, n, myQueuedSeq);
      let changed = false;
      for (const tid of Object.keys(prevStoppingByTid)) {
        const prevVal = prevStoppingByTid[tid];
        if (prevVal === undefined) delete rec.stoppingAt[tid];
        else rec.stoppingAt[tid] = prevVal;
        changed = true;
      }
      for (const tid of Object.keys(clearedQueuedByTid)) {
        if (!rec.queued[tid]) {
          rec.queued[tid] = clearedQueuedByTid[tid];
          changed = true;
        }
      }
      if (changed) saveArrRecState();
    };
    if (launchedTids.length) pendingLaunchSeq = cmdSeq;
    let sceneLaunchOk = false;
    try {
      let playRes = null;
      let scenePromise = null;
      if (loopOnFromStopped) {
        saveOverridden('set', overriddenTids);
        C.syncBackToArr();
        if (launchedTids.length) HX.emit('cues');
        playRes = await ensureRolling();
        if (fromStopped && HX.T && HX.T.rec && !C.hasEngineArrRec()) reconcileFromStoppedLaunch(launchedTids, playRes, true);
        scenePromise = call('scene_launch', { scene: n }, 'Scene', { skipKick: true });
      } else {
        scenePromise = call('scene_launch', { scene: n }, 'Scene', { skipKick: true });
        saveOverridden('set', overriddenTids);
        C.syncBackToArr();
        if (launchedTids.length) HX.emit('cues');
      }
      const r = await scenePromise;
      const refused = !r || r.ok === false || !!r.error;
      if (refused) rollbackSceneLaunch();
      else sceneLaunchOk = true;
      if (!refused && !loopOnFromStopped) {
        playRes = await ensureRolling();
        if (fromStopped && HX.T && HX.T.rec && !C.hasEngineArrRec()) reconcileFromStoppedLaunch(launchedTids, playRes, false);
      }
      return r;
    } catch (err) {
      rollbackSceneLaunch();
      throw err;
    } finally {
      for (const tid of launchedTids) {
        const stid = String(tid);
        trackLaunchInFlight[stid] = Math.max(0, (trackLaunchInFlight[stid] || 1) - 1);
      }
      launchInFlight = Math.max(0, launchInFlight - 1);
      launchCompletedGen = Math.max(launchCompletedGen, myGen);
      launchDoneSeq = ++cmdSeq;
      if (sceneLaunchOk) {
        sceneConfirmUntil = performance.now() + 75;
        for (const tid of launchedTids) {
          const stid = String(tid);
          const opt = optimisticQueued.get(stid);
          if (opt && opt.seq === myQueuedSeq) opt.doneSeq = launchDoneSeq;
        }
      }
      C.kick(15);
    }
  };
  HX.stopTrackClip = async function (trackId, opts) {
    const tid = String(trackId);
    const now = !!(opts && opts.now);
    if (!C.available()) {
      const wasLaunched = !!(S.launched && S.launched[trackId]);
      const r = mock.stopTrackClip(trackId, opts);
      if (wasLaunched || (HX.T && HX.T.playing)) C.overridden.add(tid);
      if (HX.T && HX.T.rec) closeActiveRecord(tid, viewBeatToSample(curBeat()));
      C.syncBackToArr();
      return r;
    }
    const myStopSeq = ++cmdSeq;
    trackCmdSeq[tid] = myStopSeq;
    const tr = C.tracks && C.tracks[trackId];
    const hasRunningSlot = !!(tr && Object.values(tr.slots || {}).some((s) => s && (s.state === 'running' || s.state === 'waiting_to_switch' || s.state === 'waiting_for_retrigger')));
    const hadQueuedOnly = !hasRunningSlot && !rec.active[tid] && (!!rec.queued[tid] || !!(tr && Object.values(tr.slots || {}).some((s) => s && (s.state === 'waiting_to_start' || s.queued))));
    /* Cancelling a queued launch deletes it immediately so it writes 0 regions */
    delete rec.queued[tid];
    delete trackQueuedLaunchSlot[tid];
    if (optimisticQueued.delete(tid)) HX.emit('cues');
    if (HX.T && HX.T.rec && rec.active[tid] && !C.hasEngineArrRec()) {
      const nowSample = viewBeatToSample(curBeat());
      if (now) {
        closeActiveRecord(tid, nowSample);
      } else {
        const actSlot = C.slot(tid, rec.active[tid].slot);
        rec.stoppingAt[tid] = snapSampleToQuant(nowSample, actSlot && actSlot.quantize, 'ceil');
      }
    }
    const wasActive = !!(tr && (tr.playingSlot >= 0 || Object.values(tr.slots || {}).some((s) => s && (s.state !== 'stopped' || s.queued))));
    if (wasActive || (HX.T && HX.T.playing) || C.rolling) {
      C.overridden.add(tid);
      saveOverridden('set', [tid]);
      C.syncBackToArr();
    }
    const activeSlotObj = tr && tr.slots && (
      tr.playingSlot >= 0
        ? tr.slots[tr.playingSlot]
        : Object.values(tr.slots).find((s) => s && (s.state === 'running' || s.state === 'waiting_to_switch' || s.state === 'waiting_for_retrigger'))
    );
    const activeQuantNone = !!(activeSlotObj && (
      activeSlotObj.quantize === 'none' ||
      (HX.launch && typeof HX.launch.getEffectiveQuantize === 'function' && HX.launch.getEffectiveQuantize(trackId, activeSlotObj.slot) === 'none')
    ));
    const stopNow = !!(now || hadQueuedOnly || activeQuantNone);
    const res = await call('cue_stop', stopNow ? { track_id: trackId, now: true } : { track_id: trackId }, 'Stop');
    if (stopNow && res && res.ok !== false && !res.error && (trackLaunchSeq[tid] || 0) <= myStopSeq) {
      trackAppliedSeq[tid] = Math.max(trackAppliedSeq[tid] || 0, myStopSeq);
      trackStopPending.set(tid, { seq: myStopSeq, until: performance.now() + STOP_PENDING_MS });
      clearLocalTrackSlots(tid);
      HX.emit('cues');
    }
    return res;
  };
  HX.stopAllClips = async function (opts) {
    const now = !!(opts && opts.now);
    if (!C.available()) {
      const activeIds = Object.keys(S.launched || {});
      const nowSample = viewBeatToSample(curBeat());
      activeIds.forEach((tid) => {
        if (HX.T && HX.T.playing) C.overridden.add(String(tid));
        if (HX.T && HX.T.rec) closeActiveRecord(tid, nowSample);
        mock.stopTrackClip(tid);
      });
      C.syncBackToArr();
      return;
    }
    allStopSeq = ++cmdSeq;
    /* All queued launches are cancelled immediately */
    rec.queued = {};
    trackQueuedLaunchSlot = {};
    if (optimisticQueued.size > 0) { optimisticQueued.clear(); HX.emit('cues'); }
    if (HX.T && HX.T.rec && !C.hasEngineArrRec()) {
      const nowSample = viewBeatToSample(curBeat());
      if (now) {
        Object.keys(rec.active).forEach((tid) => closeActiveRecord(tid, nowSample));
      } else {
        Object.keys(rec.active).forEach((tid) => {
          const actSlot = C.slot(tid, rec.active[tid].slot);
          rec.stoppingAt[tid] = snapSampleToQuant(nowSample, actSlot && actSlot.quantize, 'ceil');
        });
      }
    }
    if (now) { pendingLaunchSeq = 0; clearLocalActiveSlots(); }
    const res = await call('cue_stop', { now }, 'Stop all');
    saveOverridden('set');
    C.syncBackToArr();
    C.kick();
    return res;
  };
  HX.backToArrangement = async function (trackId) {
    const singleTrack = trackId != null && String(trackId) !== '';
    const isDemo = !C.available();
    const rolling = !!(HX.T && HX.T.playing);

    if (singleTrack) {
      const tid = String(trackId);
      const wasOverridden = C.overridden.has(tid);
      const trBefore = C.tracks && C.tracks[tid];
      const btaSlots = collectTrackActiveSlots(trBefore, tid);
      const btaSlot = (trBefore && trBefore.playingSlot >= 0)
        ? trBefore.playingSlot
        : (btaSlots.size ? btaSlots.values().next().value : null);
      delete trackQueuedLaunchSlot[tid];
      optimisticQueued.delete(tid);
      const hadTrackRec = !C.hasEngineArrRec() && (!!rec.active[tid] || rec.completed.some((seg) => seg && seg.trackId === tid));
      if (rec.active[tid]) closeActiveRecord(tid, viewBeatToSample(curBeat()));
      delete rec.queued[tid];
      delete rec.stoppingAt[tid];
      const myBtaSeq = (trackBtaSeq[tid] = ++cmdSeq);
      trackCmdSeq[tid] = myBtaSeq;
      const btaStartAt = Date.now();
      trackBtaAt[tid] = Math.max(trackBtaAt[tid] || 0, btaStartAt);
      C.overridden.delete(tid);
      clearLocalTrackSlots(tid);
      if (C.overridden.size === 0 && !C.hasActive()) C._engineDiffers = false;
      saveOverridden();
      HX.emit('back-to-arrangement', { rolling, demo: isDemo, trackId: tid });
      if (isDemo) {
        if (S.launched) {
          delete S.launched[tid];
          delete S.launched[trackId];
        }
        C.syncBackToArr();
        HX.emit('launch');
        HX.emit('cues');
        if (hadTrackRec) await C.flushArrangementRec();
        return { ok: true, rolling, trackId: tid };
      }
      C.syncBackToArr();
      const restoreFailedBta = () => {
        const superseded = trackBtaSeq[tid] !== myBtaSeq || (trackLaunchSeq[tid] || 0) > myBtaSeq;
        if (!superseded) {
          delete trackBtaSeq[tid];
          delete trackBtaAt[tid];
          trackBtaPendingStop.delete(tid);
          if (wasOverridden) C.overridden.add(tid);
          saveOverridden();
          C.syncBackToArr();
          HX.emit('cues');
        }
        C.kick();
      };
      const btaTool = ['cue_back_to_arrangement', 'session_back_to_arrangement', 'back_to_arrangement'].find((n) => HX.mcp && HX.mcp.has && HX.mcp.has(n));
      let res = null;
      let fellBackGlobal = false;
      if (btaTool) {
        if (HX.exportBusy && HX.exportBusy()) { HX.transportBusy && HX.transportBusy(); restoreFailedBta(); return null; }
        try {
          res = await HX.mcp.call(btaTool, { track_id: tid });
        } catch (e) {
          if (HX.exportRefused && HX.exportRefused(e)) { restoreFailedBta(); return null; }
          if (HX.mcp && HX.mcp.has && HX.mcp.has('cue_stop')) {
            res = await call('cue_stop', { track_id: tid, now: true }, 'Back to Arrangement');
          } else {
            fellBackGlobal = true;
            res = await call(btaTool, {}, 'Back to Arrangement');
          }
        }
      } else {
        res = await call('cue_stop', { track_id: tid, now: true }, 'Back to Arrangement');
      }
      if (!res) {
        restoreFailedBta();
        return null;
      }
      const supersededByLaunch = trackBtaSeq[tid] !== myBtaSeq || (trackLaunchSeq[tid] || 0) > myBtaSeq;
      if (fellBackGlobal) {
        btaSeq = ++cmdSeq;
        trackBtaSeq = {};
        trackBtaAt = {};
        trackQueuedLaunchSlot = {};
        trackBtaPendingStop.clear();
        C.overridden.clear();
        C._engineDiffers = false;
        clearLocalActiveSlots();
        saveOverridden('clear');
      } else if (!supersededByLaunch) {
        trackBtaSeq[tid] = ++cmdSeq;
        const doneAt = Date.now();
        trackBtaAt[tid] = Math.max(trackBtaAt[tid] || 0, doneAt);
        trackBtaPendingStop.set(tid, { at: doneAt, slots: btaSlots.size ? btaSlots : null });
        C.overridden.delete(tid);
        clearLocalTrackSlots(tid);
        if (C.overridden.size === 0 && !C.hasActive()) C._engineDiffers = false;
        saveOverridden('clear-track', tid, Object.assign(
          { startedAt: btaStartAt },
          btaSlot != null ? { slot: btaSlot } : null,
          btaSlots.size ? { slots: Array.from(btaSlots) } : null
        ));
      }
      C.syncBackToArr();
      HX.emit('cues');
      if (hadTrackRec) await C.flushArrangementRec();
      C.kick();
      return res;
    }

    const hadRec = !C.hasEngineArrRec() && (Object.keys(rec.active).length > 0 || rec.completed.length > 0);
    if (hadRec || Object.keys(rec.queued).length > 0) closeAllActiveRecords(viewBeatToSample(curBeat()));
    btaSeq = ++cmdSeq;
    allStopSeq = btaSeq;
    trackBtaSeq = {};
    trackBtaAt = {};
    trackQueuedLaunchSlot = {};
    optimisticQueued.clear();
    trackBtaPendingStop.clear();
    pendingLaunchSeq = 0;
    C.overridden.clear();
    C._engineDiffers = false;
    clearLocalActiveSlots();
    saveOverridden('clear');
    HX.emit('back-to-arrangement', { rolling, demo: isDemo });
    if (isDemo) {
      Object.keys(S.launched || {}).forEach((tid) => { delete S.launched[tid]; });
      C.syncBackToArr();
      HX.emit('launch');
      HX.emit('cues');
      if (hadRec) await C.flushArrangementRec();
      return { ok: true, rolling };
    }
    C.syncBackToArr();
    const btaTool = ['cue_back_to_arrangement', 'session_back_to_arrangement', 'back_to_arrangement'].find((n) => HX.mcp && HX.mcp.has && HX.mcp.has(n));
    let res = null;
    if (btaTool) {
      res = await call(btaTool, {}, 'Back to Arrangement');
    } else {
      res = await call('cue_stop', { now: true }, 'Back to Arrangement');
    }
    btaSeq = ++cmdSeq;
    trackBtaSeq = {};
    trackBtaAt = {};
    trackQueuedLaunchSlot = {};
    optimisticQueued.clear();
    trackBtaPendingStop.clear();
    pendingLaunchSeq = 0;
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
  const SET_CLIP_PROPS = [
    'name', 'beats', 'launch_style', 'quantize',
    'follow_action', 'follow_action2', 'follow_probability', 'follow_count',
    'follow_length_bars', 'follow_length_beats', 'follow_length_sixteenths',
    'gain_db', 'semitones', 'cents', 'loop_start_beats', 'loop_end_beats',
    'stretchable', 'tempo', 'cue_isolated',
  ];
  HX.cueSetClip = async function (trackId, n, src) {
    if (!C.available()) throw new Error('clips go into slots on the engine (connect first)');
    if (HX.editBlocked && HX.editBlocked()) throw new Error(HX.editBlocked());
    const args = Object.assign({ track_id: trackId, slot: n }, src.regionId ? { region_id: src.regionId } : src.file ? { file: src.file } : { clear: true });
    if (!args.clear && src.props) for (const k of SET_CLIP_PROPS) if (src.props[k] != null) args[k] = src.props[k];
    const M = HX.mcp;
    if (!M._longCalls) M._baseTimeout = M.timeoutMs;
    M._longCalls = (M._longCalls || 0) + 1; M.timeoutMs = 90000;
    try {
      const r = await M.call('cue_set_clip', args);
      const stid = String(trackId);
      if (args.clear) {
        slotLenCache.delete(trackId + ':' + n);
        const tr = C.tracks && (C.tracks[trackId] || C.tracks[stid]);
        if (tr && tr.slots) {
          delete tr.slots[n];
          if (tr.playingSlot === n) tr.playingSlot = -1;
        }
      } else {
        if (args.region_id && typeof HX.findClip === 'function') {
          const f = HX.findClip(args.region_id);
          if (f && f.clip) {
            const sec = f.clip.lenS > 0 ? f.clip.lenS / recSr() : f.clip.len > 0 ? b2sSec(f.clip.len) : 0;
            if (sec > 0) slotLenCache.set(trackId + ':' + n, sec);
          }
        }
        /* Synchronously reflect engine-allocated regionId / slot object in C.tracks (R11-2) */
        const tr = C.tracks && (C.tracks[trackId] || C.tracks[stid]);
        if (tr) {
          tr.slots = tr.slots || {};
          if (r && typeof r === 'object' && !r.empty && (r.regionId != null || r.name != null)) {
            tr.slots[n] = Object.assign({}, tr.slots[n] || {}, r, { slot: n, empty: false });
          } else if (args.region_id || (src && src.props)) {
            const prev = tr.slots[n] || {};
            tr.slots[n] = Object.assign({}, prev, {
              slot: n,
              empty: false,
              regionId: (r && (r.regionId || r.region_id)) || args.region_id || prev.regionId || '',
              name: (src && src.props && src.props.name) || (r && r.name) || prev.name || '',
              state: prev.state || 'stopped',
              queued: !!prev.queued,
            });
          }
        }
      }
      return r;
    }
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

  /* a drop on a slot: a region from the strip (application/x-hx-region), a chat audio card, or audio files from the Finder */
  HX.cueDrop = async function (trackId, n, e) {
    const rid = e.dataTransfer && e.dataTransfer.getData ? e.dataTransfer.getData('application/x-hx-region') : '';
    const isChatCard = Array.from((e.dataTransfer && e.dataTransfer.types) || []).includes('application/x-hypnomix-chat-card');
    const chatCard = isChatCard && HX.chatCards && HX.chatCards.readDragPayload ? HX.chatCards.readDragPayload(e.dataTransfer) : null;
    HX._dragChatCard = null;                                 // whatever was dropped, that drag is over
    const t = HX.track(trackId), was = slotRegion(trackId, n);
    try {
      if (rid) {
        HX.toast('Putting the clip into ' + t.name + ' · slot ' + (n + 1) + '…', 3000);
        await HX.cueSetClip(trackId, n, { regionId: rid });
        recordSlot(trackId, n, was, rid, 'Put a clip into ' + t.name + ' slot ' + (n + 1));
      } else if (chatCard && (chatCard.path || chatCard.url)) {
        let filePath = chatCard.path || '';
        if (!filePath && chatCard.url && HX.uploadForImport) {
          const resp = await fetch(chatCard.url, { credentials: 'same-origin' });
          if (!resp.ok) throw new Error('could not read audio from chat card');
          const blob = await resp.blob();
          const fname = /\.[a-z0-9]{2,5}$/i.test(chatCard.name || '') ? chatCard.name : ((chatCard.name || 'chat-audio').replace(/[^a-z0-9._-]+/gi, '_') + '.wav');
          const fObj = typeof File === 'function' ? new File([blob], fname, { type: blob.type || 'audio/wav' }) : Object.assign(blob, { name: fname });
          const up = await HX.uploadForImport(fObj);
          filePath = up.path;
        }
        if (!filePath) return;
        HX.toast('Loading ' + (chatCard.name || 'chat audio') + ' into slot ' + (n + 1) + '…', 3000);
        await HX.cueSetClip(trackId, n, { file: filePath });
      } else if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
        const f = e.dataTransfer.files[0];
        const up = await HX.uploadForImport(f, (p) => HX.toast('Sending ' + f.name + ' to the app · ' + Math.round(p * 100) + '%', 3000));
        HX.toast('Loading ' + f.name + ' into slot ' + (n + 1) + '…', 3000);
        await HX.cueSetClip(trackId, n, { file: up.path });
      } else return;
      HX.toast('In ' + t.name + ' · slot ' + (n + 1) + ': click it to launch (on the next bar)', 2600);
    } catch (err) { HX.toast('Not put into the slot: ' + cueErr(err), 4200); }
  };
  /* a region put into a slot by keyboard (a picked chip, then Enter on the slot): the same call and words as a drop */
  HX.cuePut = async function (trackId, n, regionId) {
    const t = HX.track(trackId), was = slotRegion(trackId, n);
    try {
      HX.toast('Putting the clip into ' + t.name + ' · slot ' + (n + 1) + '…', 3000);
      await HX.cueSetClip(trackId, n, { regionId });
      recordSlot(trackId, n, was, regionId, 'Put a clip into ' + t.name + ' slot ' + (n + 1));
      HX.toast('In ' + t.name + ' · slot ' + (n + 1) + ': Enter launches it (on the next bar)', 2600);
    } catch (err) { HX.toast('Not put into the slot: ' + cueErr(err), 4200); }
  };
  HX.cueClear = async function (trackId, n) {
    const was = slotRegion(trackId, n);
    try { await HX.cueSetClip(trackId, n, { clear: true }); recordSlot(trackId, n, was, null, 'Clear ' + ((HX.track(trackId) || {}).name || 'track') + ' slot ' + (n + 1)); } catch (err) { HX.toast('Not cleared: ' + cueErr(err), 3600); }
  };

  /* change one or more launch/clip properties on a cue slot (cue_set_props): one call per change */
  const PROP_CAMEL = {
    name: 'name', launch_style: 'launchStyle', quantize: 'quantize',
    follow_action: 'followAction', jump_targets: 'jumpTargets',
    follow_action2: 'followAction2', jump_targets2: 'jumpTargets2',
    follow_probability: 'followProbability', follow_count: 'followCount',
    follow_length_bars: 'followLengthBars',
    follow_length_beats: 'followLengthBeats',
    follow_length_sixteenths: 'followLengthSixteenths',
    gain_db: 'gainDb', semitones: 'semitones', cents: 'cents',
    loop_start_beats: 'loopStartBeats', loop_end_beats: 'loopEndBeats',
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
      if (!(HX.exportRefused && HX.exportRefused(err))) HX.toast('Cue settings: ' + cueErr(err), 3600);
      HX.emit('cues-structure');
      C.kick();
      return null;
    }
  };

  /* where a playing clip is, between polls: the engine's fraction, moved on by the wall clock */
  C.fraction = function (s) {
    const lenSec = slotLenSecAt(s, C.sample);
    if (s.positionFraction == null || !lenSec) return null;
    const run = !C.error && C.rolling && (s.state === 'running' || s.state === 'waiting_to_stop' || s.state === 'waiting_to_switch');
    const f = Number(s.positionFraction) + (run ? (performance.now() - C.at) / 1000 / lenSec : 0);
    return Number.isFinite(f) ? f - Math.floor(f) : null;   /* never a NaN playhead */
  };

  HX.on('view', () => schedule(S.ui && S.ui.view === 'session' ? 0 : null));
  HX.on('session', () => { C.sig = ''; C.sceneNames = {}; C.sceneNamesLoaded = false; sceneNamesGen++; sceneNamesFetching = false; sceneNamesRetryAfter = 0; optimisticQueued.clear(); pendingKickMs = null; sceneConfirmUntil = 0; prunedStorageKey = ''; hydratedBta = false; hydratedArrRec = false; pendingLaunchSeq = 0; lastAppliedPollSeq = 0; launchInFlight = 0; launchDoneSeq = 0; trackBtaSeq = {}; trackBtaAt = {}; trackLaunchSeq = {}; trackLaunchAt = {}; trackLaunchInFlight = {}; trackQueuedLaunchSlot = {}; trackCmdSeq = {}; trackAppliedSeq = {}; allStopSeq = 0; rawEngineActive = false; trackBtaPendingStop.clear(); trackStopPending.clear(); C.overridden.clear(); C._engineDiffers = null; slotLenCache.clear(); rec.active = {}; rec.queued = {}; rec.stoppingAt = {}; rec.completed = []; rec.closedIds.clear(); rec.lastStopIds = []; rec.lastPollSample = null; pruneStaleStorageKeys(); C.syncBackToArr(); schedule(0); });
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
