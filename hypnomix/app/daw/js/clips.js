/* HypnoMix · Session view: clip grid (tracks × scenes), launches quantised to the next bar.
   On the engine (cues.js): the tracks' real cue slots (cue_list), launched with cue_launch / scene_launch / cue_stop,
   filled by dragging a region from the strip under the grid (or an audio file) onto a slot (cue_set_clip).
   On the mock session: scenes from the arrangement's sections, launched locally. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;
  function getEmulator() {
    return (HX.emulator && typeof HX.emulator.get === 'function')
      ? HX.emulator.get()
      : ((typeof document !== 'undefined' && document.documentElement && document.documentElement.dataset && document.documentElement.dataset.emulator) || 'default');
  }
  function sessionReturns() {
    if (getEmulator() !== 'ableton') return [];
    const rets = (S.session && Array.isArray(S.session.returns)) ? S.session.returns : [];
    return rets.filter((r) => r && !(HX.trackMatchesFilter && !HX.trackMatchesFilter(r)));
  }
  const COL = 118, SCN = 176;
  const MAX_SCENES = 64, MAX_SCENE_IDX = 63;
  HX.MAX_SCENES = MAX_SCENES;
  let mixMeterGen = 1;   // goes up when the Session mixer bar is resized: its meters are measured again (per-frame loop)
  let emptyHint = null;
  let root, sgBar, scrollBox, grid, mix, strip, propsPanel, propsHost = null, devObs = null, devObservedEl = null, dockPending = false, qbarEl = null, slotEls = {}, slotMeta = {}, colHeadEls = {}, statusRefs = {}, sceneEls = {}, navEls = {}, mixRefs = {}, engine = false;
  let playingSlotKeys = [], playingStatusTids = [];
  const slotPlayState = {};
  let colMinW = COL, fixedColW = false;
  function sceneColWidth() {
    const w = (scrollBox && scrollBox.clientWidth) || (root && root.clientWidth) || (typeof window !== 'undefined' && Number(window.innerWidth)) || 0;
    const coarse = typeof window !== 'undefined' && typeof window.matchMedia === 'function' && window.matchMedia('(pointer: coarse)').matches;
    if (w > 0 && w <= 600) return 160;
    if (w > 0 && w <= 760) return coarse ? 160 : 140;
    return SCN;
  }
  /* repeat(0, …) is not valid CSS: with no tracks the whole rule was dropped and the scenes fell into a row of cut-off labels */
  const colTemplate = (n) => (n > 0 ? 'repeat(' + n + ', ' + colMinW + 'px) ' : '') + sceneColWidth() + 'px';
  /* the keyboard: the grid is one Tab stop (a roving tabindex: the cell last focused holds it): the slots, each row's
     scene at its right and the stop buttons under them. Arrows move as the grid looks (left / right between tracks,
     up / down between slots), Enter or Space is a click, Delete or Backspace is the slot's ×; moving onto a track's
     slot selects that track, so the strip under the grid shows its regions. A region chip (a button) is picked with
     Enter, then Enter on a slot puts it there (as a drop does; Esc lets go). cells[row][col] is the grid as shown;
     focusKey ('trackId:row', 'scene:row', 'stop:trackId', 'stop:all') survives a redraw. */
  let cells = [], focusKey = null, pick = null;
  const selectedSlots = new Set();
  const deactivatedSlots = new Set();
  const noStopSlots = new Set();
  let selSlotAnchor = null;
  let minEngineRows = 0;
  let sceneOpBusy = false;
  let activeSlotDrag = null;
  let engineCannotCancelSwitch = false;
  const CUE_EDIT_TIMEOUT_MS = 10000;
  const ABANDON_RESYNC_MAX_MS = 30000;
  HX.CUE_EDIT_TIMEOUT_MS = CUE_EDIT_TIMEOUT_MS;
  HX.ABANDON_RESYNC_MAX_MS = ABANDON_RESYNC_MAX_MS;
  let cueEditQueue = Promise.resolve();
  let gridEditGen = 0;
  let gridEditInFlight = 0;
  let nextCueEditId = 0;
  const metaFieldGen = { sceneNames: 0, sceneBeats: 0, launchMaps: 0 };
  HX.bumpGridEditGen = () => { metaFieldGen.launchMaps++; return ++gridEditGen; };
  HX.getGridEditGen = () => gridEditGen;
  HX.gridEditActive = () => ({ gen: gridEditGen, inFlight: gridEditInFlight });
  HX.gridEditIdle = async () => {
    while (true) {
      const q = cueEditQueue;
      await q.catch(() => {});
      if (q === cueEditQueue && gridEditInFlight === 0) break;
    }
  };
  function makeEditTimedOutError() {
    const e = new Error('Cue edit timed out');
    e._hxEditTimedOut = true;
    return e;
  }
  function assertEditAlive(tok) {
    if (tok && tok.timedOut) throw makeEditTimedOutError();
  }
  function touchEdit(tok) {
    assertEditAlive(tok);
    if (tok && typeof tok.touch === 'function') tok.touch();
  }
  function captureCurrentSlotsByKey() {
    const out = {};
    const trks = (HX.cues && HX.cues.tracks) || {};
    for (const tid in trks) {
      const sls = (trks[tid] && trks[tid].slots) || {};
      for (const rk in sls) {
        const s = sls[rk];
        if (s && !s.empty) {
          out[tid + ':' + rk] = { regionId: s.regionId || '', file: s.file || s.path || s.sourcePath || '', name: s.name || '' };
        }
      }
    }
    return out;
  }
  function applyAuthoritativeEngineResync(res, prevSlotsByKey, preEditMeta, resyncMetaGen) {
    if (!res || typeof res !== 'object') return;
    if (HX.cues && typeof HX.cues.apply === 'function') {
      HX.cues.apply(res);
    } else if (HX.cues && Array.isArray(res.tracks)) {
      const nextTrks = {};
      for (let i = 0; i < res.tracks.length; i++) {
        const rt = res.tracks[i];
        if (!rt || rt.trackId == null) continue;
        const slMap = {};
        for (const s of (rt.slots || [])) if (s && !s.empty) slMap[s.slot] = Object.assign({}, s);
        nextTrks[rt.trackId] = { trackId: rt.trackId, name: rt.name, dataType: rt.dataType, playingSlot: rt.playingSlot, slots: slMap };
      }
      HX.cues.tracks = nextTrks;
    }
    const engByKey = {};
    let maxFilled = -1;
    noStopSlots.clear();
    deactivatedSlots.clear();
    for (const rt of (res.tracks || [])) {
      if (!rt || rt.trackId == null) continue;
      const tid = String(rt.trackId);
      for (const s of (rt.slots || [])) {
        if (!s || s.slot == null) continue;
        const k = tid + ':' + s.slot;
        if (s.empty) {
          if (s.cueIsolated || s.cue_isolated) noStopSlots.add(k);
        } else {
          engByKey[k] = s;
          if (+s.slot > maxFilled) maxFilled = +s.slot;
          if (s.cueIsolated || s.cue_isolated || s.deactivated) deactivatedSlots.add(k);
        }
      }
    }
    const refNamesGen = preEditMeta && preEditMeta.gen ? preEditMeta.gen.sceneNames : (resyncMetaGen ? resyncMetaGen.sceneNames : null);
    const namesUnchanged = refNamesGen == null || metaFieldGen.sceneNames === refNamesGen;
    if (res.sceneNames && typeof res.sceneNames === 'object' && namesUnchanged) {
      Object.keys(sceneNames).forEach((k) => { delete sceneNames[k]; });
      Object.keys(res.sceneNames).forEach((k) => { if (res.sceneNames[k]) sceneNames[k] = String(res.sceneNames[k]); });
    } else if (preEditMeta && preEditMeta.touched && preEditMeta.touched.sceneNames && namesUnchanged && JSON.stringify(sceneNames) === preEditMeta.afterEdit.sceneNames) {
      Object.keys(sceneNames).forEach((k) => { delete sceneNames[k]; });
      Object.keys(preEditMeta.sceneNames || {}).forEach((k) => { sceneNames[k] = preEditMeta.sceneNames[k]; });
    }
    if (preEditMeta && preEditMeta.touched && preEditMeta.touched.sceneBeats && metaFieldGen.sceneBeats === preEditMeta.gen.sceneBeats && JSON.stringify(S.sceneBeats || null) === preEditMeta.afterEdit.sceneBeats) {
      if (preEditMeta.sceneBeats) S.sceneBeats = Object.assign({}, preEditMeta.sceneBeats);
      else delete S.sceneBeats;
    }
    minEngineRows = Math.min(MAX_SCENES, Math.max(8, maxFilled + 1));
    if (HX.cues) HX.cues.rows = Math.max(8, Math.min(res.scenes || MAX_SCENES, Math.max(maxFilled + 2, 8)));
    if (HX.cueSources) {
      for (const k of Object.keys(HX.cueSources)) {
        const es = engByKey[k];
        const meta = HX.cueSources[k];
        if (!es || (es.regionId && meta && meta.triggerRegionId && meta.triggerRegionId !== es.regionId && meta.sourceRegionId !== es.regionId)) {
          delete HX.cueSources[k];
        }
      }
    }
    try { syncCueSourcesFromEngine(); } catch (_) {}
    if (HX.launch && typeof HX.launch._captureLaunchMaps === 'function' && typeof HX.launch._restoreLaunchMaps === 'function') {
      if (preEditMeta && preEditMeta.touched && preEditMeta.touched.launchMaps && preEditMeta.launchMaps && metaFieldGen.launchMaps === preEditMeta.gen.launchMaps) {
        HX.launch._restoreLaunchMaps(preEditMeta.launchMaps);
      }
      const maps = HX.launch._captureLaunchMaps();
      const qMap = maps.quant || (maps.quant = {});
      const mObj = maps.mode || (maps.mode = { modes: {}, legato: {} });
      const modesMap = mObj.modes || (mObj.modes = {});
      const legMap = mObj.legato || (mObj.legato = {});
      const uFollow = maps.userFollow || (maps.userFollow = {});
      const ovFollow = maps.overridden || (maps.overridden = {});
      const suFollow = maps.suspended || (maps.suspended = {});
      const remFollow = maps.remembered || (maps.remembered = {});
      const allKeys = new Set([
        ...Object.keys(engByKey), ...Object.keys(qMap), ...Object.keys(modesMap),
        ...Object.keys(legMap), ...Object.keys(uFollow), ...Object.keys(ovFollow),
        ...Object.keys(suFollow), ...Object.keys(remFollow),
      ]);
      for (const k of allKeys) {
        const es = engByKey[k] || null;
        const prev = (prevSlotsByKey && prevSlotsByKey[k]) || null;
        const esFile = es ? (es.file || es.path || es.sourcePath || '') : '';
        const mismatch = !es || !prev || (es.regionId || '') !== (prev.regionId || '') || esFile !== (prev.file || '') || (es.name || '') !== (prev.name || '');
        if (!es) {
          delete qMap[k]; delete modesMap[k]; delete legMap[k];
          delete uFollow[k]; delete ovFollow[k]; delete suFollow[k]; delete remFollow[k];
        } else if (mismatch) {
          delete qMap[k]; delete modesMap[k]; delete legMap[k];
          delete uFollow[k]; delete ovFollow[k]; delete suFollow[k]; delete remFollow[k];
          if (es.quantize && es.quantize !== 'global' && es.quantize !== 'bar' && typeof HX.launch.toQuantKey === 'function') {
            const qk = HX.launch.toQuantKey(es.quantize);
            if (qk) qMap[k] = qk;
          }
          const ls = es.launchStyle || es.launch_style;
          if (ls === 'gate' || ls === 'toggle' || ls === 'repeat') modesMap[k] = ls;
          if (es.legato === true) legMap[k] = true;
        }
      }
      HX.launch._restoreLaunchMaps(maps);
    }
    saveGridState();
    if (HX.cues && typeof HX.cues.kick === 'function') HX.cues.kick();
    if (typeof render === 'function' && root) render();
  }
  function resyncGridFromCueList(capMs, opts) {
    const o = opts || {};
    if (!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function') || (HX.mcp.has && !HX.mcp.has('cue_list'))) {
      if (HX.cues && typeof HX.cues.kick === 'function') HX.cues.kick();
      return Promise.resolve(null);
    }
    const syncGen = gridEditGen;
    const p = HX.mcp.call('cue_list', {}, { quiet: true }).then((res) => {
      if (res && gridEditInFlight === 0 && (o.authoritative || syncGen === gridEditGen)) {
        if (o.authoritative) {
          applyAuthoritativeEngineResync(res, o.prevSlotsByKey, syncGen === gridEditGen ? o.preEditMeta : null, o.resyncMetaGen || null);
        } else {
          if (HX.cues && typeof HX.cues.apply === 'function') HX.cues.apply(res);
          if (typeof render === 'function' && root) render();
        }
      }
      if (HX.cues && typeof HX.cues.kick === 'function') HX.cues.kick();
      return res;
    }).catch(() => {
      if (HX.cues && typeof HX.cues.kick === 'function') HX.cues.kick();
      return null;
    });
    const waitCap = Math.max(50, Math.min(2000, Number(capMs) || 2000));
    let capTimer = null;
    const capP = new Promise((r) => { capTimer = setTimeout(() => r(null), waitCap); });
    return Promise.race([p, capP]).finally(() => { if (capTimer) { clearTimeout(capTimer); capTimer = null; } });
  }
  function scheduleAbandonResync(workP, resyncMetaGen) {
    const maxMs = (typeof HX._abandonResyncMaxMs === 'number' && HX._abandonResyncMaxMs > 0)
      ? HX._abandonResyncMaxMs : ABANDON_RESYNC_MAX_MS;
    let fallbackTimer = null;
    const triggerResync = () => {
      const runNow = () => {
        if (gridEditInFlight > 0) return cueEditQueue.then(runNow, runNow);
        return resyncGridFromCueList(2000, { authoritative: true, prevSlotsByKey: captureCurrentSlotsByKey(), preEditMeta: null, resyncMetaGen: resyncMetaGen || null });
      };
      return runNow();
    };
    const onLateSettle = () => {
      if (fallbackTimer) { clearTimeout(fallbackTimer); fallbackTimer = null; }
      triggerResync();
    };
    fallbackTimer = setTimeout(() => {
      fallbackTimer = null;
      triggerResync();
    }, maxMs);
    if (fallbackTimer && typeof fallbackTimer.unref === 'function') fallbackTimer.unref();
    workP.then(onLateSettle, onLateSettle);
  }
  let inGridEditLock = false;
  let sawOtherTabGridLock = false;
  let lastKnownEngineScenes = null;
  let queuedStructuralCount = 0;
  let ownStructuralCommitGen = 0;
  let lastOwnCommittedSnap = null;
  let tabLockHeartbeat = 0;
  const hasPerfNow = () => typeof performance !== 'undefined' && performance && typeof performance.now === 'function';
  const monoNow = () => (hasPerfNow() ? performance.now() : Date.now());
  const GRID_LOCK_X = 'hx.gridEditLock.x';
  const GRID_LOCK_Y = 'hx.gridEditLock';
  const GRID_LOCK_TTL_MS = 12000;
  const GRID_LOCK_SETTLE_MS = 35;
  const TAB_LOCK_ID = 'hxtab-' + Math.random().toString(36).slice(2) + '-' + Date.now();
  if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
    window.addEventListener('storage', (ev) => {
      if (!ev || (ev.key !== GRID_LOCK_X && ev.key !== GRID_LOCK_Y) || !ev.newValue) return;
      try {
        const p = JSON.parse(ev.newValue);
        if (p && p.owner && p.owner !== TAB_LOCK_ID) sawOtherTabGridLock = true;
      } catch (_) {}
    });
  }
  function readRawLockKey(key) {
    try {
      if (typeof localStorage === 'undefined' || !localStorage || typeof localStorage.getItem !== 'function') return null;
      const raw = localStorage.getItem(key);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (!parsed || typeof parsed !== 'object' || !parsed.owner) return null;
      return parsed;
    } catch (_) { return null; }
  }
  function readLockKey(key) {
    const parsed = readRawLockKey(key);
    if (!parsed) return null;
    if (!hasPerfNow() && typeof parsed.expiresAt === 'number' && parsed.expiresAt <= Date.now()) return null;
    return parsed;
  }
  function writeLockKey(key, ttlMs, hb) {
    const beat = hb != null ? hb : (++tabLockHeartbeat);
    localStorage.setItem(key, JSON.stringify({ owner: TAB_LOCK_ID, hb: beat, expiresAt: Date.now() + ttlMs }));
  }
  function clearLockKey(key) {
    try {
      if (typeof localStorage.removeItem === 'function') localStorage.removeItem(key);
      else localStorage.setItem(key, '');
    } catch (_) {}
  }
  function hasRealLocalStorage() {
    try {
      if (typeof localStorage === 'undefined' || !localStorage
          || typeof localStorage.getItem !== 'function' || typeof localStorage.setItem !== 'function') return false;
      const probeKey = 'hx.gridEditLock.p.' + TAB_LOCK_ID;
      localStorage.setItem(probeKey, '1');
      const ok = localStorage.getItem(probeKey) === '1';
      clearLockKey(probeKey);
      return ok;
    } catch (_) { return false; }
  }
  function waitLockMs(ms, abortOnYChange) {
    /* In synchronous unit-test harnesses where setTimeout is a 0-arg no-op stub, yield a microtask instead of hanging */
    if (typeof setTimeout !== 'function' || setTimeout.length === 0) return Promise.resolve();
    const dur = Math.max(1, Number(ms) || 1);
    return new Promise((resolve) => {
      let done = false;
      let tmr = null;
      const finish = () => {
        if (done) return;
        done = true;
        if (tmr) { clearTimeout(tmr); tmr = null; }
        if (abortOnYChange && typeof window !== 'undefined' && typeof window.removeEventListener === 'function') {
          window.removeEventListener('storage', onStorage);
        }
        resolve();
      };
      const onStorage = (ev) => { if (!ev || ev.key === GRID_LOCK_Y) finish(); };
      if (abortOnYChange && typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
        window.addEventListener('storage', onStorage);
      }
      tmr = setTimeout(finish, dur);
    });
  }
  /* Lamport's fast mutual exclusion over two localStorage keys (X/Y) with settle, monotonic heartbeat & lease TTL (R10-1, R11-6).
     Never falls through unlocked: if waitDeadline expires without ownership, refuses the edit. */
  async function withLocalStorageGridLock(workFn, opts) {
    if (!hasRealLocalStorage()) return workFn(false);
    const ttlMs = (typeof HX._gridLockTtlMs === 'number' && HX._gridLockTtlMs > 0) ? HX._gridLockTtlMs : GRID_LOCK_TTL_MS;
    const waitMs = (typeof HX._gridLockWaitMs === 'number' && HX._gridLockWaitMs > 0) ? HX._gridLockWaitMs : ttlMs * 2;
    const settleMs = (typeof HX._gridLockSettleMs === 'number' && HX._gridLockSettleMs > 0) ? HX._gridLockSettleMs : GRID_LOCK_SETTLE_MS;
    const useMono = hasPerfNow();
    const nowClock = () => (useMono ? performance.now() : Date.now());
    const waitDeadline = nowClock() + waitMs;
    let acquired = false;
    let waited = false;
    let observedForeign = null; /* { owner, hb, sinceMono } */
    const isForeignLockLive = (parsed) => {
      if (!parsed || parsed.owner === TAB_LOCK_ID) {
        observedForeign = null;
        return false;
      }
      if (!useMono) {
        return !(typeof parsed.expiresAt === 'number' && parsed.expiresAt <= Date.now());
      }
      if (parsed.hb === undefined && typeof parsed.expiresAt === 'number' && parsed.expiresAt <= Date.now()) {
        observedForeign = null;
        return false;
      }
      const now = performance.now();
      if (observedForeign && observedForeign.owner === parsed.owner && observedForeign.hb === parsed.hb) {
        if ((now - observedForeign.sinceMono) >= ttlMs) return false;
      } else {
        observedForeign = { owner: parsed.owner, hb: parsed.hb, sinceMono: now };
      }
      return true;
    };
    while (nowClock() < waitDeadline) {
      /* Step 1: write X */
      try { writeLockKey(GRID_LOCK_X, ttlMs); } catch (_) { break; }
      /* Step 2: check if Y is already held by another tab */
      const yCur = readRawLockKey(GRID_LOCK_Y);
      if (isForeignLockLive(yCur)) {
        waited = true;
        const rem = waitDeadline - nowClock();
        if (rem <= 0) break;
        await waitLockMs(Math.min(20 + Math.floor(Math.random() * 20), rem), true);
        continue;
      }
      /* Step 3: claim Y synchronously after seeing Y free (or expired on monotonic clock) */
      try { writeLockKey(GRID_LOCK_Y, ttlMs); } catch (_) { break; }
      /* Step 4: settle window so concurrent cross-process localStorage IPC converges */
      const fastSettle = settleMs + Math.floor(Math.random() * Math.max(4, Math.floor(settleMs / 2)));
      await waitLockMs(fastSettle, false);
      /* Step 5: Lamport fast-path verification — re-read X and Y */
      const xAfter = readRawLockKey(GRID_LOCK_X);
      const yAfter = readRawLockKey(GRID_LOCK_Y);
      if (xAfter && xAfter.owner === TAB_LOCK_ID && yAfter && yAfter.owner === TAB_LOCK_ID) {
        acquired = true;
        break;
      }
      /* Step 6: Lamport slow-path — X saw contention; wait a second settle so contending Y writes land */
      waited = true;
      const slowSettle = settleMs * 2 + Math.floor(Math.random() * Math.max(4, settleMs));
      await waitLockMs(slowSettle, false);
      const ySlow = readRawLockKey(GRID_LOCK_Y);
      if (ySlow && ySlow.owner === TAB_LOCK_ID) {
        acquired = true;
        break;
      }
      /* Lost contention — jittered backoff until Y clears or deadline expires */
      const rem = waitDeadline - nowClock();
      if (rem <= 0) break;
      await waitLockMs(Math.min(25 + Math.floor(Math.random() * 35), rem), true);
    }
    if (!acquired) {
      if (HX.toast) HX.toast('Another window is editing — try again', 3600);
      if (opts && opts.rejectOnLockRefused) throw makeEditTimedOutError();
      return false;
    }
    let renewTimer = null;
    if (typeof setInterval === 'function') {
      const renewEvery = Math.max(50, Math.floor(ttlMs / 3));
      renewTimer = setInterval(() => {
        const cur = readRawLockKey(GRID_LOCK_Y);
        if (cur && cur.owner === TAB_LOCK_ID) {
          try { writeLockKey(GRID_LOCK_Y, ttlMs, ++tabLockHeartbeat); } catch (_) {}
        }
      }, renewEvery);
      if (renewTimer && typeof renewTimer.unref === 'function') renewTimer.unref();
    }
    const shouldApplyLocal = waited || sawOtherTabGridLock;
    if (shouldApplyLocal) sawOtherTabGridLock = false;
    try {
      return await workFn(shouldApplyLocal);
    } finally {
      if (renewTimer) { clearInterval(renewTimer); renewTimer = null; }
      const cur = readRawLockKey(GRID_LOCK_Y);
      if (cur && cur.owner === TAB_LOCK_ID) clearLockKey(GRID_LOCK_Y);
    }
  }
  function captureLocalGridSnap() {
    const slotsByKey = {};
    let maxRow = -1;
    const trks = (HX.cues && HX.cues.tracks) || {};
    for (const tid in trks) {
      const sls = (trks[tid] && trks[tid].slots) || {};
      for (const rk in sls) {
        const s = sls[rk];
        if (s && !s.empty) {
          slotsByKey[tid + ':' + rk] = slotIdentitySnap(s);
          const rn = Number(rk);
          if (Number.isInteger(rn) && rn > maxRow) maxRow = rn;
        }
      }
    }
    return { slotsByKey, maxRow, knownEngineScenes: lastKnownEngineScenes };
  }
  function buildGridSignature(slotsByKey, sceneCount, relevantTids) {
    const tidSet = Array.isArray(relevantTids) && relevantTids.length ? new Set(relevantTids.map(String)) : null;
    const keys = Object.keys(slotsByKey || {}).sort();
    const parts = ['scenes=' + (Number(sceneCount) || 8)];
    for (let i = 0; i < keys.length; i++) {
      const k = keys[i];
      if (tidSet) {
        const sep = k.lastIndexOf(':');
        const tid = sep >= 0 ? k.slice(0, sep) : k;
        if (!tidSet.has(tid)) continue;
      }
      const s = slotsByKey[k];
      if (!s || s.empty) continue;
      parts.push(k + '=' + String(s.regionId || '') + '|' + String(s.file || s.path || s.sourcePath || '') + '|' + String(s.name || ''));
    }
    return parts.join(';');
  }
  async function readFreshEngineCueList(timeoutMs, applyToLocal) {
    if (!(HX.cues && typeof HX.cues.available === 'function' && HX.cues.available())) return null;
    if (!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function') || (HX.mcp.has && !HX.mcp.has('cue_list'))) return null;
    const cap = Math.max(50, Math.min(timeoutMs || CUE_EDIT_TIMEOUT_MS, 5000));
    let tmr = null;
    try {
      const res = await Promise.race([
        HX.mcp.call('cue_list', {}, { quiet: true }),
        new Promise((r) => { tmr = setTimeout(() => r(null), cap); }),
      ]);
      if (res && Array.isArray(res.tracks)) {
        const engMap = {};
        let maxRow = -1;
        for (const rt of res.tracks) {
          if (!rt || rt.trackId == null) continue;
          const tid = String(rt.trackId);
          for (const s of (rt.slots || [])) {
            if (s && !s.empty && s.slot != null) {
              engMap[tid + ':' + s.slot] = Object.assign({}, s);
              const rn = Number(s.slot);
              if (Number.isInteger(rn) && rn > maxRow) maxRow = rn;
            }
          }
        }
        const scenes = typeof res.scenes === 'number' && res.scenes > 0 ? res.scenes : 16;
        if (applyToLocal && HX.cues && typeof HX.cues.apply === 'function') {
          HX.cues.apply(res);
          try { syncCueSourcesFromEngine(); } catch (_) {}
        }
        return { engMap, res, maxRow, scenes };
      }
    } catch (_) {
    } finally {
      if (tmr) { clearTimeout(tmr); tmr = null; }
    }
    return null;
  }
  function slotIdentitySnap(s) {
    if (!s || s.empty) return null;
    return { regionId: s.regionId || '', file: s.file || s.path || s.sourcePath || '', name: s.name || '' };
  }
  function slotIdentityMatches(reqSnap, engSlot) {
    if (!reqSnap) return true;
    if (!engSlot || engSlot.empty) return false;
    if (reqSnap.regionId && engSlot.regionId && engSlot.regionId !== reqSnap.regionId) return false;
    const ef = engSlot.file || engSlot.path || engSlot.sourcePath || '';
    if (reqSnap.file && ef && ef !== reqSnap.file) return false;
    if (reqSnap.name && engSlot.name && engSlot.name !== reqSnap.name) return false;
    return true;
  }
  function authoritativeSlotForCheck(tok, tid, row) {
    if (tok && tok.freshEngineSlots) return tok.freshEngineSlots[String(tid) + ':' + row] || null;
    return C() && typeof C().slot === 'function' ? C().slot(tid, row) : null;
  }
  function enqueueCueEdit(fn, opts) {
    const o = opts || {};
    const reqGridSnap = o.structural ? captureLocalGridSnap() : null;
    const queuedBehindOwn = !!(o.structural && queuedStructuralCount > 0);
    const enqueuedAtOwnGen = ownStructuralCommitGen;
    if (o.structural) queuedStructuralCount++;
    gridEditGen++;
    const run = async () => {
      const timeoutMs = (typeof HX._cueEditTimeoutMs === 'number' && HX._cueEditTimeoutMs > 0)
        ? HX._cueEditTimeoutMs : CUE_EDIT_TIMEOUT_MS;
      const executeBody = async (freshEngineSlots) => {
        const preEditMeta = {
          sceneNames: Object.assign({}, sceneNames),
          sceneBeats: S.sceneBeats ? Object.assign({}, S.sceneBeats) : null,
          launchMaps: (HX.launch && typeof HX.launch._captureLaunchMaps === 'function') ? HX.launch._captureLaunchMaps() : null,
          slotsByKey: captureCurrentSlotsByKey(),
          gen: {
            sceneNames: metaFieldGen.sceneNames,
            sceneBeats: metaFieldGen.sceneBeats,
            launchMaps: metaFieldGen.launchMaps,
          },
          touched: { sceneNames: false, sceneBeats: false, launchMaps: false },
          afterEdit: { sceneNames: null, sceneBeats: null },
        };
        const tok = {
          id: ++nextCueEditId, timedOut: false, abandoned: false,
          freshEngineSlots: freshEngineSlots || null, touch: null,
          markMetaTouch: (field) => {
            if (!preEditMeta.touched || !(field in preEditMeta.touched)) return;
            metaFieldGen[field]++;
            preEditMeta.touched[field] = true;
            preEditMeta.gen[field] = metaFieldGen[field];
            if (field === 'sceneNames') preEditMeta.afterEdit.sceneNames = JSON.stringify(sceneNames);
            else if (field === 'sceneBeats') preEditMeta.afterEdit.sceneBeats = JSON.stringify(S.sceneBeats || null);
          },
        };
        gridEditInFlight++;
        gridEditGen++;
        let released = false;
        const release = () => {
          if (released) return;
          released = true;
          gridEditInFlight = Math.max(0, gridEditInFlight - 1);
          gridEditGen++;
        };
        let timer = null;
        let onTimeout = null;
        const resetTimer = () => {
          if (tok.timedOut || released || !onTimeout) return;
          if (timer) clearTimeout(timer);
          timer = setTimeout(onTimeout, timeoutMs);
        };
        tok.touch = resetTimer;
        let workP = null;
        const timeoutP = new Promise((_, reject) => {
          onTimeout = async () => {
            timer = null;
            if (tok.timedOut || released) return;
            tok.timedOut = true;
            tok.abandoned = true;
            release();
            sceneOpBusy = false;
            if (HX.launch && typeof HX.launch._setSceneOpBusy === 'function') HX.launch._setSceneOpBusy(false);
            if (HX.toast) HX.toast("Couldn't finish that edit — the engine didn't answer", 4000);
            await resyncGridFromCueList(Math.min(timeoutMs, 2000), { authoritative: true, prevSlotsByKey: preEditMeta.slotsByKey, preEditMeta });
            if (workP) scheduleAbandonResync(workP, { sceneNames: metaFieldGen.sceneNames });
            reject(makeEditTimedOutError());
          };
          resetTimer();
        });
        workP = Promise.resolve().then(() => fn(tok));
        /* Swallow late rejection if fn throws _hxEditTimedOut after watchdog already settled */
        workP.catch(() => {});
        try {
          return await Promise.race([workP, timeoutP]);
        } finally {
          if (timer) { clearTimeout(timer); timer = null; }
          release();
        }
      };
      const runInsideLock = async (hasCrossTabLock) => {
        inGridEditLock = true;
        try {
          const fresh = o.skipPreRefresh ? null : await readFreshEngineCueList(timeoutMs, !!hasCrossTabLock);
          if (fresh && fresh.res) {
            const engScenesVal = typeof fresh.res.scenes === 'number' && fresh.res.scenes > 0 ? fresh.res.scenes : null;
            if (o.structural && reqGridSnap) {
              const baseSnap = (queuedBehindOwn && ownStructuralCommitGen > enqueuedAtOwnGen && lastOwnCommittedSnap)
                ? lastOwnCommittedSnap
                : reqGridSnap;
              const reqSceneCount = Math.max(8, Math.min(fresh.scenes, baseSnap.maxRow + 2));
              const engSceneCount = Math.max(8, Math.min(fresh.scenes, fresh.maxRow + 2));
              const reqSig = buildGridSignature(baseSnap.slotsByKey, reqSceneCount, o.relevantTids);
              const engSig = buildGridSignature(fresh.engMap, engSceneCount, o.relevantTids);
              const scenesDrifted = baseSnap.knownEngineScenes != null && engScenesVal != null && engScenesVal !== baseSnap.knownEngineScenes;
              if (engScenesVal != null) lastKnownEngineScenes = engScenesVal;
              if (reqSig !== engSig || scenesDrifted) {
                if (HX.cues && typeof HX.cues.apply === 'function') {
                  HX.cues.apply(fresh.res);
                  try { syncCueSourcesFromEngine(); } catch (_) {}
                }
                if (typeof render === 'function' && root) render();
                if (HX.toast) HX.toast('That slot changed in another window', 3200);
                return false;
              }
            } else if (engScenesVal != null) {
              lastKnownEngineScenes = engScenesVal;
            }
          }
          const result = await executeBody(fresh ? fresh.engMap : null);
          /* Re-sync local HX.cues.tracks from engine cue_list before releasing the cross-tab lock
             so Engine 0.5.0 newly-allocated regionIds are immediately authoritative for sequential/queued same-tab edits (R11-2). */
          if (o.structural && result !== false && !o.skipPostRefresh) {
            const post = await readFreshEngineCueList(timeoutMs, true);
            if (post && post.res) {
              const postScenes = typeof post.res.scenes === 'number' && post.res.scenes > 0 ? post.res.scenes : null;
              if (postScenes != null) lastKnownEngineScenes = postScenes;
              lastOwnCommittedSnap = { slotsByKey: post.engMap, maxRow: post.maxRow, knownEngineScenes: lastKnownEngineScenes };
              ownStructuralCommitGen++;
              if (typeof render === 'function' && root) render();
            }
          }
          return result;
        } finally {
          inGridEditLock = false;
        }
      };
      try {
        const locks = (!inGridEditLock && typeof navigator !== 'undefined' && navigator && navigator.locks && typeof navigator.locks.request === 'function')
          ? navigator.locks : null;
        if (locks) return await locks.request('hx-grid-edit', () => runInsideLock(true));
        if (!inGridEditLock) return await withLocalStorageGridLock((acquired) => runInsideLock(acquired), o);
        return await executeBody(null);
      } finally {
        if (o.structural) queuedStructuralCount = Math.max(0, queuedStructuralCount - 1);
      }
    };
    const p = cueEditQueue.then(run, run);
    cueEditQueue = p.catch(() => {});
    return p;
  }
  function pushGridUndo(label, undoFn, redoFn) {
    if (!S || !Array.isArray(S.history)) return;
    S.history.push({
      label,
      ops: [],
      source: 'you',
      t: Date.now(),
      undo: () => enqueueCueEdit((tok) => undoFn(tok), { rejectOnLockRefused: true }),
      redo: () => enqueueCueEdit((tok) => redoFn(tok), { rejectOnLockRefused: true }),
    });
    S.future = [];
    if (HX.emit) HX.emit('history');
  }
  const live = () => !!(HX.cues && HX.cues.available());
  const sceneNames = {};
  let sessionSceneNamesGen = 0;
  const GRID_STATE_PREFIX = 'hx.sessionGrid.';
  let loadedGridKey = null;
  function gridSessionKey() {
    return String((S.session && (S.session.path || S.session.file || S.session.name)) || 'default');
  }
  function saveGridState() {
    try {
      if (typeof localStorage === 'undefined') return;
      const key = gridSessionKey();
      if (loadedGridKey !== key) return;
      const payload = {
        sceneNames: Object.assign({}, sceneNames),
        deactivated: Array.from(deactivatedSlots),
        noStop: Array.from(noStopSlots),
        cueSources: Object.assign({}, HX.cueSources || {}),
      };
      localStorage.setItem(GRID_STATE_PREFIX + key, JSON.stringify(payload));
    } catch (_) {}
  }
  function loadGridState(force) {
    const key = gridSessionKey();
    if (!force && loadedGridKey === key) return;
    const switched = !!force || (loadedGridKey !== null && loadedGridKey !== key);
    loadedGridKey = key;
    if (switched) {
      Object.keys(sceneNames).forEach((k) => { delete sceneNames[k]; });
      deactivatedSlots.clear();
      noStopSlots.clear();
      if (HX.cueSources) Object.keys(HX.cueSources).forEach((k) => { delete HX.cueSources[k]; });
    }
    try {
      if (typeof localStorage === 'undefined') return;
      const raw = localStorage.getItem(GRID_STATE_PREFIX + key);
      if (!raw) return;
      const j = JSON.parse(raw);
      if (!j || typeof j !== 'object') return;
      if (j.sceneNames && typeof j.sceneNames === 'object') {
        Object.keys(sceneNames).forEach((k) => { delete sceneNames[k]; });
        Object.keys(j.sceneNames).forEach((k) => {
          if (j.sceneNames[k]) sceneNames[k] = String(j.sceneNames[k]);
        });
      }
      if (Array.isArray(j.deactivated)) {
        deactivatedSlots.clear();
        j.deactivated.forEach((key) => { if (typeof key === 'string') deactivatedSlots.add(key); });
      }
      if (Array.isArray(j.noStop)) {
        noStopSlots.clear();
        j.noStop.forEach((key) => { if (typeof key === 'string') noStopSlots.add(key); });
      }
      if (j.cueSources && typeof j.cueSources === 'object') {
        HX.cueSources = HX.cueSources || {};
        Object.keys(j.cueSources).forEach((k) => {
          if (j.cueSources[k] && typeof j.cueSources[k] === 'object') HX.cueSources[k] = Object.assign({}, j.cueSources[k]);
        });
      }
    } catch (_) {}
  }
  function recordCueSource(tid, slotIdx, src, res) {
    HX.cueSources = HX.cueSources || {};
    const key = tid + ':' + slotIdx;
    if (!src || src.clear) {
      delete HX.cueSources[key];
      saveGridState();
      return;
    }
    const t = HX.track ? HX.track(tid) : null;
    const reg = src.regionId && t && Array.isArray(t.clips) ? t.clips.find((c) => c && c.id === src.regionId) : null;
    const existing = HX.cueSources[key] || {};
    const entry = {
      sourceRegionId: (reg && reg.id) || src.sourceRegionId || src.regionId || existing.sourceRegionId || null,
      triggerRegionId: (res && (res.regionId || res.region_id)) || existing.triggerRegionId || null,
      len: (reg && Number(reg.len) > 0)
        ? Number(reg.len)
        : (src.props && Number(src.props.beats) > 0 ? Number(src.props.beats) : (existing.len || null)),
      name: (src.props && src.props.name) || (reg && reg.name) || existing.name || null,
    };
    HX.cueSources[key] = entry;
    saveGridState();
  }
  function wrapCueSetClipSourceTracker() {
    if (typeof HX.cueSetClip !== 'function' || HX.cueSetClip._gridSrcWrapped) return;
    const orig = HX.cueSetClip;
    const wrapped = async function (trackId, n, src) {
      const res = await orig.apply(this, arguments);
      try { recordCueSource(trackId, n, src, res); } catch (_) {}
      return res;
    };
    wrapped._gridSrcWrapped = true;
    HX.cueSetClip = wrapped;
  }
  wrapCueSetClipSourceTracker();
  function syncCueSourcesFromEngine() {
    loadGridState();
    const trks = (C() && C().tracks) || {};
    HX.cueSources = HX.cueSources || {};
    let dirty = false;
    for (const tid in trks) {
      const slots = (trks[tid] && trks[tid].slots) || {};
      for (const rk in slots) {
        const s = slots[rk];
        const key = tid + ':' + rk;
        if (!s || s.empty) continue;
        const entry = HX.cueSources[key];
        if (entry && s.regionId && entry.triggerRegionId !== s.regionId) {
          entry.triggerRegionId = s.regionId;
          dirty = true;
        } else if (!entry && HX.resolveCueSourceRegion) {
          const reg = HX.resolveCueSourceRegion(tid, +rk, s);
          if (reg && reg.id) {
            HX.cueSources[key] = {
              sourceRegionId: reg.id,
              triggerRegionId: s.regionId || null,
              len: Number(reg.len) > 0 ? Number(reg.len) : null,
              name: reg.name || s.name || null,
            };
            dirty = true;
          }
        }
      }
    }
    if (C() && C().sceneNames && typeof C().sceneNames === 'object') {
      if (C().sceneNamesLoaded && metaFieldGen.sceneNames === sessionSceneNamesGen) {
        const prevJson = JSON.stringify(sceneNames);
        Object.keys(sceneNames).forEach((k) => { delete sceneNames[k]; });
        Object.keys(C().sceneNames).forEach((k) => {
          const nm = C().sceneNames[k];
          if (nm && !isAutoSceneName(nm)) sceneNames[k] = String(nm);
        });
        if (JSON.stringify(sceneNames) !== prevJson) dirty = true;
      } else {
        Object.keys(C().sceneNames).forEach((k) => {
          const nm = C().sceneNames[k];
          if (nm && !isAutoSceneName(nm) && !sceneNames[k]) { sceneNames[k] = String(nm); dirty = true; }
        });
      }
    }
    if (dirty) saveGridState();
  }
  async function applyEmptyStopButton(tid, n, noStop, tok) {
    assertEditAlive(tok);
    const key = tid + ':' + n;
    if (noStop) noStopSlots.add(key);
    else noStopSlots.delete(key);
    saveGridState();
    const el = slotEls[key];
    if (el && el.classList.contains('empty')) {
      el.classList.toggle('no-stop', !!noStop);
      const t = HX.track ? HX.track(tid) : null;
      if (noStop) el.classList.remove('armed');
      else if (t && t.arm) el.classList.add('armed');
    }
    if (engine && HX.mcp && HX.mcp.has && HX.mcp.has('cue_set_props')) {
      touchEdit(tok);
      try { await HX.mcp.call('cue_set_props', { track_id: tid, slot: n, cue_isolated: !!noStop }); } catch (_) {}
      touchEdit(tok);
    }
    render();
    return true;
  }
  async function setEmptyStopButton(tid, n, noStop, opts) {
    const key = tid + ':' + n;
    const prev = noStopSlots.has(key);
    const next = !!noStop;
    if (prev === next) return false;
    const ok = await enqueueCueEdit((tok) => applyEmptyStopButton(tid, n, next, tok));
    if (ok === false) return false;
    if (!(opts && opts.noUndo)) {
      const t = HX.track ? HX.track(tid) : null;
      const lbl = (next ? 'Remove' : 'Add') + ' Stop Button (' + (t ? t.name : tid) + ' · Slot ' + (n + 1) + ')';
      pushGridUndo(lbl, (tok) => applyEmptyStopButton(tid, n, prev, tok), (tok) => applyEmptyStopButton(tid, n, next, tok));
    }
    return true;
  }
  HX.setEmptyStopButton = setEmptyStopButton;
  HX.isEmptySlotNoStop = (tid, n) => noStopSlots.has(String(tid) + ':' + n);
  const selectOnLaunch = () => !(HX.settings && typeof HX.settings.get === 'function' && HX.settings.get('record_warp_launch', 'select_on_launch', true) === false);
  const selectNextSceneOnLaunch = () => {
    if (HX.settings && typeof HX.settings.get === 'function') {
      const v = HX.settings.get('record_warp_launch', 'select_next_scene_on_launch', undefined);
      if (typeof v === 'boolean') return v;
    }
    if (HX.prefs && typeof HX.prefs.get === 'function') {
      const p = HX.prefs.get('selectNextSceneOnLaunch', undefined);
      if (typeof p === 'boolean') return p;
    }
    return true;
  };
  HX.getSelectNextSceneOnLaunch = selectNextSceneOnLaunch;
  HX.setSelectNextSceneOnLaunch = function (on) {
    const v = !!on;
    if (HX.prefs && typeof HX.prefs.set === 'function') HX.prefs.set('selectNextSceneOnLaunch', v);
    return v;
  };
  let fallbackSelectedScene = (S.ui && Number.isInteger(S.ui.selectedScene)) ? S.ui.selectedScene : 0;
  let syncingSelectedScene = false;
  function currentSelectedScene() {
    const maxR = totalSceneRows();
    const raw = (S.ui && Number.isInteger(S.ui.selectedScene)) ? S.ui.selectedScene : fallbackSelectedScene;
    return maxR > 0 ? Math.max(0, Math.min(maxR - 1, raw)) : Math.max(0, raw);
  }
  function sceneNameForIndex(n) {
    const idx = Number(n);
    if (!Number.isInteger(idx) || idx < 0) return '';
    if (sceneNames[idx]) return sceneNames[idx];
    if (S.scenes && S.scenes[idx] && S.scenes[idx].name) return S.scenes[idx].name;
    return 'Scene ' + (idx + 1);
  }
  function totalSceneRows() {
    return engine ? engineRowsCount() : (Array.isArray(S.scenes) ? S.scenes.length : 0);
  }
  function selectSceneRow(idx, opts) {
    const maxR = totalSceneRows();
    if (!maxR) return null;
    const next = Math.max(0, Math.min(maxR - 1, Number(idx) || 0));
    fallbackSelectedScene = next;
    if (S.ui) S.ui.selectedScene = next;
    Object.keys(sceneEls).forEach((k) => {
      if (sceneEls[k]) sceneEls[k].classList.toggle('sel', Number(k) === next);
    });
    const key = 'scene:' + next;
    if (!(opts && opts.fromEvent) && navEls[key]) {
      const hadGridFocus = !!(grid && typeof document !== 'undefined' && document.activeElement && grid.contains(document.activeElement));
      focusKey = key;
      rove();
      if ((opts && opts.focus) || hadGridFocus) {
        try { navEls[key].focus({ preventScroll: true }); } catch (_) {}
      }
    }
    if (!syncingSelectedScene && !(opts && opts.fromEvent) && HX.launch && typeof HX.launch.setSelectedScene === 'function') {
      syncingSelectedScene = true;
      try { HX.launch.setSelectedScene(next); } finally { syncingSelectedScene = false; }
    }
    return next;
  }
  HX.getSelectedScene = currentSelectedScene;
  HX.selectSceneRow = selectSceneRow;
  if (HX.on) {
    HX.on('selected-scene', (idx) => {
      if (syncingSelectedScene) return;
      if (!Number.isFinite(Number(idx))) return;
      selectSceneRow(Number(idx), { fromEvent: true });
    });
  }
  const makeBatch = (parent) => (typeof document !== 'undefined' && typeof document.createDocumentFragment === 'function' && typeof Node !== 'undefined' ? document.createDocumentFragment() : parent);
  const flushBatch = (parent, batch) => { if (batch && batch !== parent) parent.append(batch); };
  /* Clip names keep 4.5:1 on every clip colour. Each theme draws a slot from the clip colour its own way (dark mixes it
     toward black) and gives one ink for all of them, which fell to 3.3:1 on the darker colours. The theme's ink stays
     wherever it reads; elsewhere the name takes white or near-black, whichever reads better, as the Arrangement's titles
     do. One measure per colour and theme. */
  const slotInk = new Map();
  let inkCx = null;
  const cssRgba = (c) => {
    if (!inkCx) { const cv = document.createElement('canvas'); cv.width = cv.height = 1; inkCx = cv.getContext('2d', { willReadFrequently: true }); }
    if (!inkCx) return null;
    inkCx.clearRect(0, 0, 1, 1); inkCx.fillStyle = '#000'; inkCx.fillStyle = c; inkCx.fillRect(0, 0, 1, 1);
    const d = inkCx.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255];
  };
  const relLum = (c) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }; return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
  const over = (fg, bg) => [0, 1, 2].map((i) => fg[i] * fg[3] + bg[i] * (1 - fg[3]));
  const ratioOf = (a, b) => { const x = relLum(a), y = relLum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  function fitSlotInk(scope) {
    if (!scope || typeof getComputedStyle !== 'function' || typeof document === 'undefined' || !document.createElement) return;
    const themeInk = getComputedStyle(document.documentElement).getPropertyValue('--clip-tx').trim();
    scope.querySelectorAll('.slot.clip:not(.group-slot)').forEach((el) => {
      const c = el.style.getPropertyValue('--c');
      const cs = getComputedStyle(el);
      const key = themeInk + '|' + c + '|' + cs.backgroundColor;
      let ink = slotInk.get(key);
      if (ink === undefined) {
        ink = '';
        const bg = cssRgba(cs.backgroundColor), tx = cssRgba(themeInk || cs.color);
        if (bg && tx && bg[3] > 0.99) {
          if (ratioOf(over(tx, bg), bg) < 4.5) {
            /* opaque: a mid-tone clip (orange, #e07b53 in dark) needs every bit of the dark ink to pass */
            const dark = [8, 9, 12], light = [255, 255, 255];
            ink = ratioOf(dark, bg) >= ratioOf(light, bg) ? '#08090c' : '#ffffff';
          }
        }
        slotInk.set(key, ink);
      }
      if (ink) el.style.setProperty('--clip-tx', ink); else el.style.removeProperty('--clip-tx');
    });
  }

  function findDevicesRoot() {
    return (HX.$ && HX.$('#devices')) || null;
  }
  function attachDevicesObserver(dev) {
    if (!dev || devObservedEl === dev) return;
    if (devObs && typeof devObs.disconnect === 'function') { try { devObs.disconnect(); } catch (_) {} }
    devObservedEl = dev;
    if (typeof MutationObserver === 'function') {
      devObs = new MutationObserver(() => scheduleDockProps());
      try {
        devObs.observe(dev, { childList: true, subtree: true, attributes: true, attributeFilter: ['class', 'aria-pressed'] });
      } catch (_) {}
    }
    if (typeof dev.addEventListener === 'function' && !dev._hxCuePropsClickBound) {
      dev._hxCuePropsClickBound = true;
      dev.addEventListener('click', (e) => {
        if (e && e.target && e.target.closest && e.target.closest('button')) {
          scheduleDockProps();
          if (typeof setTimeout === 'function') setTimeout(dockPropsPanel, 0);
        }
      });
    }
  }
  function openBottomClipView(forceExpand) {
    if (forceExpand) {
      const app = HX.$ && HX.$('#app');
      if (app && app.classList && app.classList.contains('bottom-min') && typeof HX.toggleBottom === 'function') HX.toggleBottom();
    }
    if (S.ui && S.ui.bottom !== 'clip') {
      S.ui.bottom = 'clip';
      if (HX.emit) HX.emit('bottom');
    }
  }
  function dockPropsPanel() {
    if (!propsPanel) return;
    const dev = findDevicesRoot();
    if (dev) {
      attachDevicesObserver(dev);
      if (!propsHost) {
        propsHost = h('div.cue-props-host');
        propsHost.hidden = true;
      }
      if (propsHost.parentNode !== dev) dev.append(propsHost);
      if (propsPanel.parentNode !== propsHost) propsHost.append(propsPanel);
      const show = !!(engine && !propsPanel.hidden && S.ui && S.ui.bottom === 'clip' && selectedCue());
      propsPanel.classList.toggle('cue-props-docked', show);
      propsHost.hidden = !show;
      if (dev.classList) dev.classList.toggle('has-cue-props', show);
    } else {
      propsPanel.classList.remove('cue-props-docked');
      if (root && propsPanel.parentNode !== root) root.append(propsPanel);
    }
  }
  function scheduleDockProps() {
    if (dockPending) return;
    dockPending = true;
    dockPropsPanel();
    if (typeof Promise === 'function') {
      Promise.resolve().then(() => { dockPending = false; dockPropsPanel(); });
    } else {
      dockPending = false;
    }
  }
  function selectSlotCell(el, tid, row, clipId, opts) {
    const o = opts || {};
    const key = tid + ':' + row;
    if (o.modKey) {
      if (selectedSlots.has(key)) selectedSlots.delete(key);
      else selectedSlots.add(key);
      selSlotAnchor = { tid, row };
    } else if (o.shiftKey && selSlotAnchor) {
      const tracks = engine ? C().columns() : S.session.tracks.filter((t) => !(HX.groups && HX.groups.hidden && HX.groups.hidden(t)));
      const aCol = tracks.findIndex((t) => t.id === selSlotAnchor.tid);
      const bCol = tracks.findIndex((t) => t.id === tid);
      if (aCol >= 0 && bCol >= 0) {
        selectedSlots.clear();
        const c0 = Math.min(aCol, bCol), c1 = Math.max(aCol, bCol);
        const r0 = Math.min(selSlotAnchor.row, row), r1 = Math.max(selSlotAnchor.row, row);
        for (let rr = r0; rr <= r1; rr++) {
          for (let cc = c0; cc <= c1; cc++) {
            selectedSlots.add(tracks[cc].id + ':' + rr);
          }
        }
      } else {
        selectedSlots.clear();
        selectedSlots.add(key);
      }
    } else {
      selectedSlots.clear();
      selectedSlots.add(key);
      selSlotAnchor = { tid, row };
    }
    focusKey = key;
    rove();
    if (el && typeof el.focus === 'function') el.focus({ preventScroll: true });
    if ((o.shiftKey || o.modKey) && selectedSlots.size > 1 && HX.setSelectedClips) {
      const slotClipIds = [];
      const slotTrackIds = [];
      selectedSlots.forEach((sk) => {
        const parts = sk.split(':');
        const stid = parts[0], srow = Number(parts[1]);
        if (stid && !slotTrackIds.includes(stid)) slotTrackIds.push(stid);
        const tr = HX.track && HX.track(stid);
        const sc = S.scenes && S.scenes[srow];
        const cid = (sc && sc.clips && sc.clips[stid]) || (tr && tr.clips && tr.clips[srow] && tr.clips[srow].id) || null;
        if (cid) slotClipIds.push(cid);
      });
      if (slotTrackIds.length) {
        S.ui.trackId = tid;
        S.ui.trackSel = slotTrackIds;
      }
      if (slotClipIds.length) {
        HX.setSelectedClips(slotClipIds, tid);
      } else if (HX.select) {
        HX.select(tid, clipId || null);
      }
    } else if (HX.select) {
      HX.select(tid, clipId || null);
    }
    if (o.openClipView && clipId) openBottomClipView(!!o.forceExpand);
  }

  /* ── Scene tempo & time signature headers (e.g. "Chorus 128 BPM 4/4") ── */
  HX.parseSceneHeader = function (name) {
    const str = String(name || '');
    let bpm = null, meter = null, num = null, den = null;
    const bm = str.match(/\b(\d+(?:\.\d+)?)\s*bpm\b/i);
    if (bm) {
      const v = parseFloat(bm[1]);
      if (isFinite(v) && v >= 20 && v <= 999) bpm = Math.round(v * 100) / 100;
    }
    const mm = str.match(/\b(\d{1,2})\s*\/\s*(1|2|4|8|16)\b/);
    if (mm) {
      const a = parseInt(mm[1], 10), b = parseInt(mm[2], 10);
      if (a >= 1 && a <= 99) { num = a; den = b; meter = a + '/' + b; }
    }
    return { bpm, meter, num, den };
  };

  HX.setSceneTempo = function (idx, bpm, num, den) {
    const args = { scene: Number(idx) };
    if (bpm != null && isFinite(Number(bpm))) args.bpm = Math.round(Number(bpm) * 100) / 100;
    if (num != null && den != null) { args.meter_num = Number(num); args.meter_den = Number(den); }
    if (HX.mcp && HX.mcp.connected && HX.mcp.has && HX.mcp.has('scene_set_tempo')) {
      return HX.mcp.call('scene_set_tempo', args, { quiet: true }).catch(() => null);
    }
    return Promise.resolve(null);
  };

  HX.applySceneHeader = function (name, sceneIdx) {
    const parsed = HX.parseSceneHeader(name);
    if (sceneIdx != null && (parsed.bpm != null || parsed.meter != null) && HX.mcp && HX.mcp.connected && HX.mcp.has && HX.mcp.has('scene_set_tempo')) {
      HX.setSceneTempo(sceneIdx, parsed.bpm, parsed.num, parsed.den);
    }
    if (parsed.bpm != null) {
      if (HX.tempo && HX.tempo.setBpm) HX.tempo.setBpm(parsed.bpm);
      else if (S.session) {
        S.session.tempo = parsed.bpm;
        const el = HX.$ && HX.$('#tempo');
        if (el) el.textContent = parsed.bpm.toFixed(2);
      }
    }
    if (parsed.meter != null) {
      if (HX.tempo && HX.tempo.setMeter) HX.tempo.setMeter(parsed.meter);
      else if (S.session) {
        S.session.meter = [parsed.num, parsed.den];
        const el = HX.$ && HX.$('#timeSig');
        if (el) el.textContent = parsed.num + ' / ' + parsed.den;
      }
    }
    return parsed;
  };

  function applySceneRenameLocal(idx, name) {
    const trimmed = String(name || '').trim();
    const hdr = HX.parseSceneHeader(trimmed);
    if (live()) {
      if (!trimmed || isAutoSceneName(trimmed)) delete sceneNames[idx];
      else sceneNames[idx] = trimmed;
      if (C() && C().sceneNames && typeof C().sceneNames === 'object') {
        if (!trimmed || isAutoSceneName(trimmed)) delete C().sceneNames[idx];
        else C().sceneNames[idx] = trimmed;
      }
      metaFieldGen.sceneNames++;
      saveGridState();
      if (HX.mcp && HX.mcp.has && HX.mcp.has('scene/rename')) {
        try { HX.mcp.call('scene/rename', { index: Number(idx), name: trimmed || ('Scene ' + (idx + 1)) }).catch(() => {}); } catch (_) {}
      }
      if ((hdr.bpm != null || hdr.meter != null) && HX.mcp && HX.mcp.has && HX.mcp.has('scene_set_tempo')) {
        HX.setSceneTempo(idx, hdr.bpm, hdr.num, hdr.den);
      }
    } else if (S.scenes && S.scenes[idx]) {
      S.scenes[idx].name = trimmed || ('Scene ' + (idx + 1));
      if (!trimmed || isAutoSceneName(trimmed)) delete sceneNames[idx];
      else sceneNames[idx] = trimmed;
      metaFieldGen.sceneNames++;
      saveGridState();
    } else {
      return false;
    }
    render();
    return true;
  }
  HX.renameScene = function (idx, nextName, opts) {
    const trimmed = String(nextName || '').trim();
    if (!trimmed) return false;
    const prevName = live()
      ? (sceneNames[idx] || ('Scene ' + (idx + 1)))
      : ((S.scenes && S.scenes[idx] && S.scenes[idx].name) || ('Scene ' + (idx + 1)));
    if (prevName === trimmed) return false;
    if (!applySceneRenameLocal(idx, trimmed)) return false;
    if (!(opts && opts.noUndo)) {
      pushGridUndo('Rename Scene ' + (idx + 1),
        () => { applySceneRenameLocal(idx, prevName); },
        () => { applySceneRenameLocal(idx, trimmed); });
    }
    return true;
  };

  /* ── Live-style grid & scene editing helpers (work in both Engine and Demo modes) ── */
  function focusedSceneRow() {
    if (!focusKey) return null;
    if (focusKey.startsWith('scene:')) return +focusKey.slice(6);
    if (!focusKey.startsWith('stop:')) {
      const i = focusKey.lastIndexOf(':');
      if (i >= 0) { const n = +focusKey.slice(i + 1); if (Number.isInteger(n) && n >= 0) return n; }
    }
    return null;
  }
  function mapJumpTargetsList(raw, rowMapFn) {
    const arr = Array.isArray(raw) ? raw : [];
    const mapped = [];
    for (let i = 0; i < arr.length; i++) {
      const r = Number(arr[i]);
      if (!Number.isInteger(r) || r < 0 || r > MAX_SCENE_IDX) continue;
      const next = typeof rowMapFn === 'function' ? rowMapFn(r) : r;
      if (Number.isInteger(next) && next >= 0 && next <= MAX_SCENE_IDX && mapped.indexOf(next) < 0) mapped.push(next);
    }
    mapped.sort((a, b) => a - b);
    return mapped;
  }
  function extractSlotProps(s) {
    if (!s) return {};
    const out = {};
    if (s.name) out.name = s.name;
    const ls = prop(s, 'launchStyle', 'launch_style', null); if (ls) out.launch_style = ls;
    const q = prop(s, 'quantize', 'quantize', null); if (q) out.quantize = q;
    const fa = prop(s, 'followAction', 'follow_action', null); if (fa && fa !== 'jump') out.follow_action = fa;
    const fa2 = prop(s, 'followAction2', 'follow_action2', null); if (fa2 && fa2 !== 'jump') out.follow_action2 = fa2;
    const fp = prop(s, 'followProbability', 'follow_probability', null); if (fp != null && fa && fa !== 'none' && fa2 && fa2 !== 'none') out.follow_probability = fp;
    const fc = prop(s, 'followCount', 'follow_count', null); if (fc != null && fc > 0) out.follow_count = fc;
    const fl = prop(s, 'followLengthBars', 'follow_length_bars', s.useFollowLength && s.followLength ? s.followLength.bars : null);
    if (fl != null && fl > 0) out.follow_length_bars = fl;
    const flb = prop(s, 'followLengthBeats', 'follow_length_beats', s.useFollowLength && s.followLength ? s.followLength.beats : null);
    if (flb != null && flb > 0) out.follow_length_beats = flb;
    const fls = prop(s, 'followLengthSixteenths', 'follow_length_sixteenths', s.useFollowLength && s.followLength ? s.followLength.sixteenths : null);
    if (fls != null && fls > 0) out.follow_length_sixteenths = fls;
    const g = prop(s, 'gainDb', 'gain_db', null); if (g != null) out.gain_db = g;
    const semi = prop(s, 'semitones', 'semitones', null); if (semi != null && semi !== 0) out.semitones = semi;
    const cnts = prop(s, 'cents', 'cents', null); if (cnts != null && cnts !== 0) out.cents = cnts;
    const lsb = prop(s, 'loopStartBeats', 'loop_start_beats', null); if (lsb != null) out.loop_start_beats = lsb;
    const leb = prop(s, 'loopEndBeats', 'loop_end_beats', null); if (leb != null) out.loop_end_beats = leb;
    const st = prop(s, 'stretchable', 'stretchable', null); if (st != null) out.stretchable = !!st;
    const tp = prop(s, 'tempo', 'tempo', null); if (st && tp != null && tp > 0) out.tempo = tp;
    const bt = prop(s, 'beats', 'beats', null); if (bt != null && bt > 0) out.beats = bt;
    const iso = prop(s, 'cueIsolated', 'cue_isolated', null); if (iso != null) out.cue_isolated = !!iso;
    return out;
  }
  function extractJumpProps(s, rowMapFn) {
    if (!s) return null;
    const fa = prop(s, 'followAction', 'follow_action', 'none');
    const fa2 = prop(s, 'followAction2', 'follow_action2', 'none');
    if (fa !== 'jump' && fa2 !== 'jump') return null;
    const jp = {};
    if (fa === 'jump') {
      const jt = mapJumpTargetsList(prop(s, 'jumpTargets', 'jump_targets', []), rowMapFn);
      if (jt.length) { jp.follow_action = 'jump'; jp.jump_targets = jt; }
      else { jp.follow_action = 'none'; }
    }
    if (fa2 === 'jump') {
      const jt2 = mapJumpTargetsList(prop(s, 'jumpTargets2', 'jump_targets2', []), rowMapFn);
      if (jt2.length) { jp.follow_action2 = 'jump'; jp.jump_targets2 = jt2; }
      else { jp.follow_action2 = 'none'; }
    }
    const fp = prop(s, 'followProbability', 'follow_probability', null);
    if (fp != null && fa && fa !== 'none' && fa2 && fa2 !== 'none') jp.follow_probability = fp;
    const fc = prop(s, 'followCount', 'follow_count', null);
    if (fc != null && fc > 0) jp.follow_count = fc;
    const fl = prop(s, 'followLengthBars', 'follow_length_bars', s.useFollowLength && s.followLength ? s.followLength.bars : null);
    if (fl != null && fl > 0) jp.follow_length_bars = fl;
    return Object.keys(jp).length ? jp : null;
  }
  function cloneSlotObj(s, rowMapFn) {
    if (!s || s.empty) return null;
    const copy = Object.assign({}, s);
    const jt = prop(s, 'jumpTargets', 'jump_targets', null);
    if (Array.isArray(jt)) {
      const mapped = mapJumpTargetsList(jt, rowMapFn);
      copy.jumpTargets = mapped;
      if (copy.followAction === 'jump' && !mapped.length) copy.followAction = 'none';
    }
    const jt2 = prop(s, 'jumpTargets2', 'jump_targets2', null);
    if (Array.isArray(jt2)) {
      const mapped2 = mapJumpTargetsList(jt2, rowMapFn);
      copy.jumpTargets2 = mapped2;
      if (copy.followAction2 === 'jump' && !mapped2.length) copy.followAction2 = 'none';
    }
    return copy;
  }
  const SNAP_MODE_TO_STYLE = { trigger: 'retrigger', gate: 'gate', toggle: 'toggle', repeat: 'repeat' };
  function effectiveSlotForSnapshot(s, tid, slotIdx) {
    if (!s || s.empty || tid == null || slotIdx == null) return s;
    const L = HX.launch;
    if (!L) return s;
    let patch = null;
    const real = typeof L._getUnsuppressedSlotFollow === 'function' ? L._getUnsuppressedSlotFollow(tid, slotIdx) : null;
    if (real) {
      patch = {
        followAction: real.follow_action,
        follow_action: real.follow_action,
        followAction2: real.follow_action2 || 'none',
        follow_action2: real.follow_action2 || 'none',
        jumpTargets: real.jump_targets || [],
        jump_targets: real.jump_targets || [],
        jumpTargets2: real.jump_targets2 || [],
        jump_targets2: real.jump_targets2 || [],
      };
    }
    if (typeof L.getSlotQuantize === 'function') {
      const q = L.getSlotQuantize(tid, slotIdx);
      if (q && q !== 'global') {
        const engQ = typeof L.toEngineQuantize === 'function' ? (L.toEngineQuantize(q) || q) : q;
        if (engQ) { patch = patch || {}; patch.quantize = engQ; }
      }
    }
    if (typeof L._getExplicitSlotMode === 'function') {
      const m = L._getExplicitSlotMode(tid, slotIdx);
      if (m && SNAP_MODE_TO_STYLE[m]) {
        patch = patch || {};
        patch.launchStyle = SNAP_MODE_TO_STYLE[m];
        patch.launch_style = SNAP_MODE_TO_STYLE[m];
      }
    }
    return patch ? Object.assign({}, s, patch) : s;
  }
  function slotSourceSpec(s, rowMapFn, tid, slotIdx) {
    if (!s || s.empty) return null;
    const eff = effectiveSlotForSnapshot(s, tid, slotIdx);
    const props = extractSlotProps(eff);
    const jumpProps = extractJumpProps(eff, rowMapFn);
    const srcMeta = (tid != null && slotIdx != null && HX.cueSources && HX.cueSources[tid + ':' + slotIdx]) || null;
    const srcRid = (srcMeta && srcMeta.sourceRegionId) || null;
    if (eff.regionId) return { regionId: eff.regionId, sourceRegionId: srcRid || eff.regionId, props, jumpProps };
    const f = eff.file || eff.path || eff.sourcePath;
    if (f) return { file: f, props, jumpProps };
    return null;
  }
  async function stopSlotIfLive(tid, row, tok) {
    if (!engine || !(HX.mcp && HX.mcp.has && HX.mcp.has('cue_stop'))) return false;
    const tr = C() && C().tracks && C().tracks[tid];
    const sl = tr && tr.slots && tr.slots[row];
    const isLive = !!((tr && tr.playingSlot === row) || (sl && !sl.empty && (isSlotPlayingState(sl.state) || isSlotQueuedState(sl))));
    if (!isLive) return false;
    touchEdit(tok);
    try { await HX.mcp.call('cue_stop', { track_id: tid, now: true }); } catch (_) {}
    touchEdit(tok);
    if (tr && tr.playingSlot === row) tr.playingSlot = -1;
    if (sl) { sl.state = 'stopped'; sl.queued = false; }
    return true;
  }
  async function applySlotSpec(tid, slot, spec, tok) {
    touchEdit(tok);
    await stopSlotIfLive(tid, slot, tok);
    touchEdit(tok);
    await HX.cueSetClip(tid, slot, spec);
    touchEdit(tok);
    if (!spec.clear && spec.jumpProps && HX.mcp && HX.mcp.has && HX.mcp.has('cue_set_props')) {
      await HX.mcp.call('cue_set_props', Object.assign({ track_id: tid, slot }, spec.jumpProps));
      touchEdit(tok);
    }
  }
  async function runSlotBatch(jobs, tok) {
    if (!jobs.length) return;
    /* Strict FIFO serialization: never issue parallel cue_set_clip calls to the engine */
    for (let i = 0; i < jobs.length; i++) {
      assertEditAlive(tok);
      const j = jobs[i];
      try { await applySlotSpec(j.tid, j.slot, j.src, tok); } catch (e) { if (e && e._hxEditTimedOut) throw e; }
      assertEditAlive(tok);
    }
  }
  async function remapAllJumpTargets(rowMapFn, skipKeysSet, tok) {
    const trks = (C() && C().tracks) || {};
    for (const tid in trks) {
      const slots = (trks[tid] && trks[tid].slots) || {};
      for (const rk in slots) {
        assertEditAlive(tok);
        const row = +rk;
        const s = slots[rk];
        if (!s || s.empty) continue;
        if (skipKeysSet && skipKeysSet.has(tid + ':' + row)) continue;
        const fa = prop(s, 'followAction', 'follow_action', 'none');
        const fa2 = prop(s, 'followAction2', 'follow_action2', 'none');
        if (fa !== 'jump' && fa2 !== 'jump') continue;
        const old1 = mapJumpTargetsList(prop(s, 'jumpTargets', 'jump_targets', []));
        const new1 = fa === 'jump' ? mapJumpTargetsList(old1, rowMapFn) : old1;
        const old2 = mapJumpTargetsList(prop(s, 'jumpTargets2', 'jump_targets2', []));
        const new2 = fa2 === 'jump' ? mapJumpTargetsList(old2, rowMapFn) : old2;
        const changed1 = fa === 'jump' && JSON.stringify(old1) !== JSON.stringify(new1);
        const changed2 = fa2 === 'jump' && JSON.stringify(old2) !== JSON.stringify(new2);
        if (!changed1 && !changed2) continue;
        const jp = {};
        if (changed1) {
          if (new1.length) { jp.follow_action = 'jump'; jp.jump_targets = new1; s.jumpTargets = new1; }
          else { jp.follow_action = 'none'; s.followAction = 'none'; s.jumpTargets = []; }
        }
        if (changed2) {
          if (new2.length) { jp.follow_action2 = 'jump'; jp.jump_targets2 = new2; s.jumpTargets2 = new2; }
          else { jp.follow_action2 = 'none'; s.followAction2 = 'none'; s.jumpTargets2 = []; }
        }
        if (HX.mcp && HX.mcp.has && HX.mcp.has('cue_set_props')) {
          touchEdit(tok);
          try { await HX.mcp.call('cue_set_props', Object.assign({ track_id: tid, slot: row }, jp)); } catch (_) {}
          touchEdit(tok);
        }
      }
    }
  }
  function remapSetRowKeys(setObj, rowMapFn) {
    const next = new Set();
    setObj.forEach((k) => {
      const i = k.lastIndexOf(':');
      if (i < 0) return;
      const tid = k.slice(0, i), r = +k.slice(i + 1);
      const nr = rowMapFn(r);
      if (Number.isInteger(nr) && nr >= 0 && nr <= MAX_SCENE_IDX) next.add(tid + ':' + nr);
    });
    setObj.clear();
    next.forEach((k) => setObj.add(k));
  }
  function remapSourcesRowKeys(rowMapFn) {
    if (!HX.cueSources) return;
    const next = {};
    for (const k in HX.cueSources) {
      const i = k.lastIndexOf(':');
      if (i < 0) continue;
      const tid = k.slice(0, i), r = +k.slice(i + 1);
      const nr = rowMapFn(r);
      if (Number.isInteger(nr) && nr >= 0 && nr <= MAX_SCENE_IDX) next[tid + ':' + nr] = Object.assign({}, HX.cueSources[k]);
    }
    HX.cueSources = next;
  }
  function captureEngineGridSnapshot() {
    const trks = (C() && C().tracks) || {};
    const slots = {};
    for (const tid in trks) {
      slots[tid] = {};
      const sls = (trks[tid] && trks[tid].slots) || {};
      for (const rk in sls) {
        const s = sls[rk];
        if (s && !s.empty) slots[tid][+rk] = cloneSlotObj(effectiveSlotForSnapshot(s, tid, +rk));
      }
    }
    return {
      slots,
      sceneNames: Object.assign({}, sceneNames),
      sceneBeats: S.sceneBeats ? Object.assign({}, S.sceneBeats) : null,
      sceneFollowActions: S.session && S.session.sceneFollowActions ? JSON.parse(JSON.stringify(S.session.sceneFollowActions)) : null,
      launchMaps: HX.launch && typeof HX.launch._captureLaunchMaps === 'function' ? HX.launch._captureLaunchMaps() : null,
      deactivated: Array.from(deactivatedSlots),
      noStop: Array.from(noStopSlots),
      cueSources: Object.assign({}, HX.cueSources || {}),
      minEngineRows,
      rows: (C() && C().rows) || 8,
    };
  }
  function slotSigForDiff(s) {
    if (!s || s.empty) return '';
    return JSON.stringify([s.regionId || '', s.file || '', s.name || '', prop(s, 'followAction', 'follow_action', ''), prop(s, 'jumpTargets', 'jump_targets', []), prop(s, 'followAction2', 'follow_action2', ''), prop(s, 'jumpTargets2', 'jump_targets2', []), prop(s, 'launchStyle', 'launch_style', ''), prop(s, 'quantize', 'quantize', ''), prop(s, 'gainDb', 'gain_db', 0), prop(s, 'cueIsolated', 'cue_isolated', false)]);
  }
  async function restoreEngineGridSnapshot(snap, rowMapFn, tok) {
    if (!snap) return;
    assertEditAlive(tok);
    /* Restore cueSources, launchMaps, and local slot sets BEFORE computing slotSourceSpec so
       effectiveSlotForSnapshot and sourceRegionId resolution read the target snapshot's state (R6-4). */
    HX.cueSources = Object.assign({}, snap.cueSources || {});
    if (snap.launchMaps && HX.launch && typeof HX.launch._restoreLaunchMaps === 'function') {
      HX.launch._restoreLaunchMaps(snap.launchMaps, rowMapFn);
      if (tok && tok.markMetaTouch) tok.markMetaTouch('launchMaps');
    } else if (S.session) {
      if (snap.sceneFollowActions) S.session.sceneFollowActions = JSON.parse(JSON.stringify(snap.sceneFollowActions));
      else delete S.session.sceneFollowActions;
    }
    deactivatedSlots.clear();
    (snap.deactivated || []).forEach((k) => deactivatedSlots.add(k));
    noStopSlots.clear();
    (snap.noStop || []).forEach((k) => noStopSlots.add(k));
    const trks = (C() && C().tracks) || {};
    const tids = new Set([...Object.keys(trks), ...Object.keys(snap.slots || {})]);
    const jobs = [];
    const expectedSlots = [];
    for (const tid of tids) {
      for (let r = 0; r < MAX_SCENES; r++) {
        const cur = trks[tid] && trks[tid].slots && trks[tid].slots[r];
        const rawWant = snap.slots && snap.slots[tid] && snap.slots[tid][r];
        const want = rawWant ? effectiveSlotForSnapshot(rawWant, tid, r) : null;
        expectedSlots.push({ tid, r, want });
        if (slotSigForDiff(cur) === slotSigForDiff(want)) continue;
        if (want) {
          const spec = slotSourceSpec(want, null, tid, r);
          if (spec) { jobs.push({ tid, slot: r, src: spec }); localSetEngineSlot(tid, r, want); }
        } else if (cur && !cur.empty) {
          jobs.push({ tid, slot: r, src: { clear: true } });
          localSetEngineSlot(tid, r, null);
        }
      }
    }
    await runSlotBatch(jobs, tok);
    assertEditAlive(tok);
    /* Synchronously re-assert deterministic local post-restore slots so no interleaved poll can drift UI cache */
    for (let i = 0; i < expectedSlots.length; i++) {
      const e = expectedSlots[i];
      localSetEngineSlot(e.tid, e.r, e.want || null);
    }
    Object.keys(sceneNames).forEach((k) => { delete sceneNames[k]; });
    Object.keys(snap.sceneNames || {}).forEach((k) => { sceneNames[k] = snap.sceneNames[k]; });
    if (tok && tok.markMetaTouch) tok.markMetaTouch('sceneNames');
    if (snap.sceneBeats) S.sceneBeats = Object.assign({}, snap.sceneBeats);
    else delete S.sceneBeats;
    if (tok && tok.markMetaTouch) tok.markMetaTouch('sceneBeats');
    minEngineRows = snap.minEngineRows || 0;
    if (C()) C().rows = snap.rows || 8;
    await persistSceneNamesRange(0, Math.min(MAX_SCENE_IDX, Math.max(engineRowsCount() - 1, Object.keys(sceneNames).reduce((a, b) => Math.max(a, +b), 0))), tok);
    assertEditAlive(tok);
    saveGridState();
    if (C() && C().kick) C().kick();
    render();
  }
  function captureDemoGridSnapshot() {
    return {
      scenes: (S.scenes || []).map((sc) => ({
        name: sc.name, len: sc.len, loopable: sc.loopable,
        slots: (sc.slots || []).map((x) => (x ? Object.assign({}, x) : null)),
      })),
      launched: JSON.parse(JSON.stringify(S.launched || {})),
      deactivated: Array.from(deactivatedSlots),
      noStop: Array.from(noStopSlots),
      sceneNames: Object.assign({}, sceneNames),
      sceneFollowActions: S.session && S.session.sceneFollowActions ? JSON.parse(JSON.stringify(S.session.sceneFollowActions)) : null,
      launchMaps: HX.launch && typeof HX.launch._captureLaunchMaps === 'function' ? HX.launch._captureLaunchMaps() : null,
    };
  }
  function restoreDemoGridSnapshot(snap, rowMapFn) {
    if (!snap) return;
    S.scenes = (snap.scenes || []).map((sc) => ({
      name: sc.name, len: sc.len, loopable: sc.loopable,
      slots: (sc.slots || []).map((x) => (x ? Object.assign({}, x) : null)),
    }));
    S.launched = JSON.parse(JSON.stringify(snap.launched || {}));
    deactivatedSlots.clear();
    (snap.deactivated || []).forEach((k) => deactivatedSlots.add(k));
    noStopSlots.clear();
    (snap.noStop || []).forEach((k) => noStopSlots.add(k));
    Object.keys(sceneNames).forEach((k) => { delete sceneNames[k]; });
    Object.keys(snap.sceneNames || {}).forEach((k) => { sceneNames[k] = snap.sceneNames[k]; });
    metaFieldGen.sceneNames++;
    if (snap.launchMaps && HX.launch && typeof HX.launch._restoreLaunchMaps === 'function') {
      HX.launch._restoreLaunchMaps(snap.launchMaps, rowMapFn);
      metaFieldGen.launchMaps++;
    } else if (S.session) {
      if (snap.sceneFollowActions) S.session.sceneFollowActions = JSON.parse(JSON.stringify(snap.sceneFollowActions));
      else delete S.session.sceneFollowActions;
    }
    saveGridState();
    render();
  }
  function engineRowsCount() {
    return Math.min(MAX_SCENES, Math.max(inDjHost() ? 4 : 1, (C() && C().rows) || 0, minEngineRows));
  }
  function engineLastFilledRow() {
    let last = -1;
    const trks = (C() && C().tracks) || {};
    for (const tid in trks) {
      const slots = (trks[tid] && trks[tid].slots) || {};
      for (const rk in slots) {
        if (slots[rk] && !slots[rk].empty) last = Math.max(last, +rk);
      }
    }
    return last;
  }
  async function persistSceneNamesRange(lo, hi, tok) {
    if (C() && C().sceneNames && typeof C().sceneNames === 'object') {
      for (let i = lo; i <= hi; i++) {
        if (sceneNames[i] && !isAutoSceneName(sceneNames[i])) C().sceneNames[i] = sceneNames[i];
        else delete C().sceneNames[i];
      }
    }
    if (!(HX.mcp && HX.mcp.has && HX.mcp.has('scene/rename'))) return;
    for (let i = lo; i <= hi; i++) {
      touchEdit(tok);
      const nm = sceneNames[i] || ('Scene ' + (i + 1));
      try { await HX.mcp.call('scene/rename', { index: i, name: nm }); } catch (_) {}
      touchEdit(tok);
    }
  }
  function isAutoSceneName(nm) { return !nm || /^Scene\s+\d+$/i.test(String(nm).trim()); }
  function localSetEngineSlot(tid, n, srcSlot) {
    const trks = (C() && C().tracks) || (C().tracks = {});
    if (!trks[tid]) trks[tid] = { playingSlot: -1, slots: {} };
    if (!srcSlot) {
      delete trks[tid].slots[n];
    } else {
      trks[tid].slots[n] = Object.assign({}, srcSlot, { slot: n, empty: false, state: 'stopped', queued: false });
    }
  }
  async function moveOrCopySlot(srcTid, srcRow, dstTid, dstRow, copy) {
    if (srcTid === dstTid && srcRow === dstRow) return false;
    const srcTrack = HX.track ? HX.track(srcTid) : null;
    const dstTrack = HX.track ? HX.track(dstTid) : null;
    if (srcTrack && dstTrack && srcTrack.kind && dstTrack.kind && srcTrack.kind !== dstTrack.kind) {
      HX.toast && HX.toast('Cannot drop ' + srcTrack.kind.toUpperCase() + ' clip onto ' + dstTrack.kind.toUpperCase() + ' track', 2800);
      return false;
    }
    if (!engine) {
      const allTracks = (S.session && S.session.tracks) || [];
      const srcTi = allTracks.findIndex((t) => t && t.id === srcTid);
      const dstTi = allTracks.findIndex((t) => t && t.id === dstTid);
      if (srcTi < 0 || dstTi < 0 || !S.scenes || !S.scenes[srcRow] || !S.scenes[dstRow]) return false;
      const src = S.scenes[srcRow].slots[srcTi];
      if (!src) return false;
      const beforeSnap = captureDemoGridSnapshot();
      const beforeLaunchMaps = HX.launch && typeof HX.launch._captureLaunchMaps === 'function' ? HX.launch._captureLaunchMaps() : null;
      S.scenes[dstRow].slots[dstTi] = Object.assign({}, src);
      if (!copy) {
        S.scenes[srcRow].slots[srcTi] = null;
        if (S.launched && S.launched[srcTid] && S.launched[srcTid].scene === srcRow) {
          if (srcTid === dstTid) S.launched[srcTid].scene = dstRow;
        }
      }
      if (HX.launch && typeof HX.launch._onSlotsMoved === 'function') await HX.launch._onSlotsMoved([{ srcTid, srcRow, dstTid, dstRow }], !!copy);
      const afterLaunchMaps = HX.launch && typeof HX.launch._captureLaunchMaps === 'function' ? HX.launch._captureLaunchMaps() : null;
      const afterSnap = captureDemoGridSnapshot();
      pushGridUndo((copy ? 'Copy ' : 'Move ') + src.name + ' to slot ' + (dstRow + 1),
        () => { restoreDemoGridSnapshot(beforeSnap); if (HX.launch && typeof HX.launch._restoreLaunchMaps === 'function') HX.launch._restoreLaunchMaps(beforeLaunchMaps); },
        () => { restoreDemoGridSnapshot(afterSnap); if (HX.launch && typeof HX.launch._restoreLaunchMaps === 'function') HX.launch._restoreLaunchMaps(afterLaunchMaps); });
      render();
      HX.toast && HX.toast((copy ? 'Copied ' : 'Moved ') + src.name + ' to slot ' + (dstRow + 1), 2000);
      return true;
    }
    if (HX.editBlocked && HX.editBlocked()) { HX.toast && HX.toast(HX.editBlocked(), 3600); return false; }
    /* Snapshot source & target slots immutably at request time before waiting for the cross-tab lock (R9-1) */
    const reqSrcSnap = slotIdentitySnap(C().slot(srcTid, srcRow));
    const reqDstEmpty = !slotIdentitySnap(C().slot(dstTid, dstRow));
    return enqueueCueEdit(async (tok) => {
      const engDst = authoritativeSlotForCheck(tok, dstTid, dstRow);
      const engSrc = authoritativeSlotForCheck(tok, srcTid, srcRow);
      if ((reqDstEmpty && engDst && !engDst.empty) || (reqSrcSnap && !slotIdentityMatches(reqSrcSnap, engSrc))) {
        HX.toast && HX.toast('That slot changed in another window', 2800);
        return false;
      }
      const src = C().slot(srcTid, srcRow);
      const spec = slotSourceSpec(src, null, srcTid, srcRow);
      if (!spec) { HX.toast && HX.toast('Cannot move this clip slot (missing source region/file)', 3200); return false; }
      const beforeLaunchMaps = HX.launch && typeof HX.launch._captureLaunchMaps === 'function' ? HX.launch._captureLaunchMaps() : null;
      const moveSnap = HX.launch && typeof HX.launch._snapshotSlotMoves === 'function' ? HX.launch._snapshotSlotMoves([{ srcTid, srcRow, dstTid, dstRow }]) : null;
      const srcClone = cloneSlotObj(effectiveSlotForSnapshot(src, srcTid, srcRow));
      const dstPrev = cloneSlotObj(effectiveSlotForSnapshot(C().slot(dstTid, dstRow), dstTid, dstRow));
      const dstPrevSpec = dstPrev ? slotSourceSpec(dstPrev, null, dstTid, dstRow) : null;
      const srcKey = srcTid + ':' + srcRow, dstKey = dstTid + ':' + dstRow;
      const prevDeactSrc = deactivatedSlots.has(srcKey), prevDeactDst = deactivatedSlots.has(dstKey);
      const prevNoStopDst = noStopSlots.has(dstKey);
      const prevSrcMeta = HX.cueSources && HX.cueSources[srcKey] ? Object.assign({}, HX.cueSources[srcKey]) : null;
      const prevDstMeta = HX.cueSources && HX.cueSources[dstKey] ? Object.assign({}, HX.cueSources[dstKey]) : null;
      let srcWasPlaying = false;
      try {
        /* 1. Stop destination first if it is currently playing or queued (prevents engine 0.5.0 deadlock/timeout) */
        await stopSlotIfLive(dstTid, dstRow, tok);
        /* 2. If moving a playing clip, stop source before modifying its trigger */
        if (!copy) srcWasPlaying = await stopSlotIfLive(srcTid, srcRow, tok);
        touchEdit(tok);
        /* 3. Set destination clip + jump properties */
        let dstWritten = false;
        try {
          await applySlotSpec(dstTid, dstRow, spec, tok);
          dstWritten = true;
        } catch (setErr) {
          if (setErr && setErr._hxEditTimedOut) throw setErr;
          touchEdit(tok);
          /* Verify via fresh cue_list whether destination actually accepted the clip before giving up */
          try {
            const check = await HX.mcp.call('cue_list', {}, { quiet: true });
            touchEdit(tok);
            const cTr = check && Array.isArray(check.tracks) && check.tracks.find((x) => x && x.trackId === dstTid);
            const cSl = cTr && Array.isArray(cTr.slots) && cTr.slots.find((x) => x && x.slot === dstRow && !x.empty);
            if (cSl && (cSl.name === srcClone.name || cSl.regionId === srcClone.regionId)) dstWritten = true;
          } catch (chkErr) { if (chkErr && chkErr._hxEditTimedOut) throw chkErr; }
          if (!dstWritten) throw setErr;
        }
        touchEdit(tok);
        localSetEngineSlot(dstTid, dstRow, srcClone);
        noStopSlots.delete(dstKey);
        if (prevDeactSrc) deactivatedSlots.add(dstKey);
        else deactivatedSlots.delete(dstKey);
        if (prevSrcMeta) { HX.cueSources = HX.cueSources || {}; HX.cueSources[dstKey] = Object.assign({}, prevSrcMeta); }
        /* 4. If moving, ALWAYS clear source so no duplicate is ever left behind */
        if (!copy) {
          touchEdit(tok);
          await HX.cueSetClip(srcTid, srcRow, { clear: true });
          touchEdit(tok);
          localSetEngineSlot(srcTid, srcRow, null);
          deactivatedSlots.delete(srcKey);
          if (HX.cueSources) delete HX.cueSources[srcKey];
        }
        /* 5. Re-launch moved clip if it was playing on the same track */
        if (!copy && srcWasPlaying && srcTid === dstTid && HX.mcp && HX.mcp.has && HX.mcp.has('cue_launch')) {
          touchEdit(tok);
          try { await HX.mcp.call('cue_launch', { track_id: dstTid, slot: dstRow }); } catch (_) {}
          touchEdit(tok);
        }
        if (HX.launch && typeof HX.launch._onSlotsMoved === 'function') { touchEdit(tok); await HX.launch._onSlotsMoved([{ srcTid, srcRow, dstTid, dstRow }], !!copy, moveSnap); if (tok && tok.markMetaTouch) tok.markMetaTouch('launchMaps'); }
        touchEdit(tok);
        localSetEngineSlot(dstTid, dstRow, srcClone);
        if (!copy) localSetEngineSlot(srcTid, srcRow, null);
        const afterLaunchMaps = HX.launch && typeof HX.launch._captureLaunchMaps === 'function' ? HX.launch._captureLaunchMaps() : null;
        saveGridState();
        if (C() && C().kick) C().kick();
        render();
        const label = (copy ? 'Copy ' : 'Move ') + (srcClone.name || 'clip') + ' to slot ' + (dstRow + 1);
        pushGridUndo(label, async (utok) => {
          assertEditAlive(utok);
          if (HX.launch && typeof HX.launch._restoreLaunchMaps === 'function') { HX.launch._restoreLaunchMaps(beforeLaunchMaps); if (utok && utok.markMetaTouch) utok.markMetaTouch('launchMaps'); }
          if (!copy) {
            if (prevDeactSrc) deactivatedSlots.add(srcKey); else deactivatedSlots.delete(srcKey);
            if (prevSrcMeta) { HX.cueSources = HX.cueSources || {}; HX.cueSources[srcKey] = Object.assign({}, prevSrcMeta); }
          }
          if (prevDeactDst) deactivatedSlots.add(dstKey); else deactivatedSlots.delete(dstKey);
          if (prevNoStopDst) noStopSlots.add(dstKey); else noStopSlots.delete(dstKey);
          if (prevDstMeta) { HX.cueSources = HX.cueSources || {}; HX.cueSources[dstKey] = Object.assign({}, prevDstMeta); }
          else if (HX.cueSources) delete HX.cueSources[dstKey];
          await stopSlotIfLive(dstTid, dstRow, utok);
          if (!copy) {
            await applySlotSpec(srcTid, srcRow, spec, utok);
            localSetEngineSlot(srcTid, srcRow, srcClone);
          }
          if (dstPrevSpec) {
            await applySlotSpec(dstTid, dstRow, dstPrevSpec, utok);
            localSetEngineSlot(dstTid, dstRow, dstPrev);
          } else {
            touchEdit(utok);
            await HX.cueSetClip(dstTid, dstRow, { clear: true });
            touchEdit(utok);
            localSetEngineSlot(dstTid, dstRow, null);
          }
          if (!copy) localSetEngineSlot(srcTid, srcRow, srcClone);
          localSetEngineSlot(dstTid, dstRow, dstPrevSpec ? dstPrev : null);
          saveGridState();
          if (C() && C().kick) C().kick();
          render();
        }, async (utok) => {
          touchEdit(utok);
          if (HX.launch && typeof HX.launch._restoreLaunchMaps === 'function') { HX.launch._restoreLaunchMaps(afterLaunchMaps); if (utok && utok.markMetaTouch) utok.markMetaTouch('launchMaps'); }
          noStopSlots.delete(dstKey);
          if (prevDeactSrc) deactivatedSlots.add(dstKey); else deactivatedSlots.delete(dstKey);
          if (prevSrcMeta) { HX.cueSources = HX.cueSources || {}; HX.cueSources[dstKey] = Object.assign({}, prevSrcMeta); }
          if (!copy) {
            deactivatedSlots.delete(srcKey);
            if (HX.cueSources) delete HX.cueSources[srcKey];
          }
          await stopSlotIfLive(dstTid, dstRow, utok);
          if (!copy) await stopSlotIfLive(srcTid, srcRow, utok);
          await applySlotSpec(dstTid, dstRow, spec, utok);
          localSetEngineSlot(dstTid, dstRow, srcClone);
          if (!copy) {
            touchEdit(utok);
            await HX.cueSetClip(srcTid, srcRow, { clear: true });
            touchEdit(utok);
            localSetEngineSlot(srcTid, srcRow, null);
          }
          localSetEngineSlot(dstTid, dstRow, srcClone);
          if (!copy) localSetEngineSlot(srcTid, srcRow, null);
          saveGridState();
          if (C() && C().kick) C().kick();
          render();
        });
        HX.toast && HX.toast((copy ? 'Copied ' : 'Moved ') + (srcClone.name || 'clip') + ' to slot ' + (dstRow + 1), 2200);
        return true;
      } catch (err) {
        if (err && err._hxEditTimedOut) return false;
        HX.toast && HX.toast('Slot drag failed: ' + ((err && err.message) || err), 3600);
        return false;
      }
    }, { structural: true, relevantTids: [srcTid, dstTid] });
  }
  moveOrCopySlot._handlesLaunchMaps = true;
  HX.moveOrCopySlot = moveOrCopySlot;
  function visibleGridTracks() {
    if (engine && C() && typeof C().columns === 'function') return C().columns();
    return ((S.session && S.session.tracks) || []).filter((t) => t && !(HX.groups && HX.groups.hidden && HX.groups.hidden(t)));
  }
  function collectDragSlotItems(anchorTid, anchorRow, anchorKind) {
    const anchorKey = anchorTid + ':' + anchorRow;
    if (!selectedSlots.has(anchorKey) || selectedSlots.size <= 1) {
      return [{ trackId: anchorTid, slot: anchorRow, kind: anchorKind || null }];
    }
    const items = [];
    selectedSlots.forEach((k) => {
      const el = slotEls[k];
      if (!el || !el.classList.contains('clip') || el.classList.contains('group-slot')) return;
      const i = k.lastIndexOf(':');
      if (i < 0) return;
      const tid = k.slice(0, i), r = +k.slice(i + 1);
      if (!Number.isInteger(r) || r < 0) return;
      const tr = HX.track ? HX.track(tid) : null;
      items.push({ trackId: tid, slot: r, kind: (tr && tr.kind) || null });
    });
    if (!items.some((x) => x.trackId === anchorTid && x.slot === anchorRow)) {
      items.unshift({ trackId: anchorTid, slot: anchorRow, kind: anchorKind || null });
    }
    return items;
  }
  function planMultiSlotDrop(anchorTid, anchorRow, items, dstTid, dstRow) {
    if (!Array.isArray(items) || !items.length) return null;
    const cols = visibleGridTracks();
    const maxRows = engine ? MAX_SCENES : ((S.scenes && S.scenes.length) || 0);
    const aCol = cols.findIndex((x) => x && x.id === anchorTid);
    const tCol = cols.findIndex((x) => x && x.id === dstTid);
    if (aCol < 0 || tCol < 0) return null;
    const dCol = tCol - aCol;
    const dRow = dstRow - anchorRow;
    const plan = [];
    const seenDst = new Set();
    for (let i = 0; i < items.length; i++) {
      const it = items[i];
      const sCol = cols.findIndex((x) => x && x.id === it.trackId);
      if (sCol < 0) return null;
      const dstCol = sCol + dCol;
      const dstR = it.slot + dRow;
      if (dstCol < 0 || dstCol >= cols.length || dstR < 0 || dstR >= maxRows) return null;
      const srcT = cols[sCol], dstT = cols[dstCol];
      if (!srcT || !dstT || srcT.isGroup || dstT.isGroup) return null;
      const srcKind = it.kind || srcT.kind || null;
      if (srcKind && dstT.kind && srcKind !== dstT.kind) return null;
      const dstKey = dstT.id + ':' + dstR;
      if (seenDst.has(dstKey)) return null;
      seenDst.add(dstKey);
      plan.push({ srcTid: it.trackId, srcRow: it.slot, dstTid: dstT.id, dstRow: dstR });
    }
    return { dCol, dRow, plan };
  }
  async function moveOrCopySlotSelection(anchorTid, anchorRow, items, dstTid, dstRow, copy) {
    if (!Array.isArray(items) || items.length <= 1) {
      return HX.moveOrCopySlot(anchorTid, anchorRow, dstTid, dstRow, copy);
    }
    const planned = planMultiSlotDrop(anchorTid, anchorRow, items, dstTid, dstRow);
    if (!planned) {
      HX.toast && HX.toast('Cannot drop selection here (target out of range or mismatched track type)', 2800);
      return false;
    }
    if (planned.dCol === 0 && planned.dRow === 0) return false;
    const plan = planned.plan;
    if (!engine) {
      const allTracks = (S.session && S.session.tracks) || [];
      const beforeSnap = captureDemoGridSnapshot();
      const snapshots = [];
      for (let i = 0; i < plan.length; i++) {
        const p = plan[i];
        const sTi = allTracks.findIndex((x) => x && x.id === p.srcTid);
        const dTi = allTracks.findIndex((x) => x && x.id === p.dstTid);
        const clip = sTi >= 0 && S.scenes && S.scenes[p.srcRow] ? S.scenes[p.srcRow].slots[sTi] : null;
        if (!clip || dTi < 0 || !S.scenes[p.dstRow]) return false;
        snapshots.push({ p, sTi, dTi, clip: Object.assign({}, clip), wasDeact: deactivatedSlots.has(p.srcTid + ':' + p.srcRow) });
      }
      if (!copy) {
        snapshots.forEach(({ p, sTi }) => {
          S.scenes[p.srcRow].slots[sTi] = null;
          deactivatedSlots.delete(p.srcTid + ':' + p.srcRow);
        });
      }
      selectedSlots.clear();
      snapshots.forEach(({ p, dTi, clip, wasDeact }) => {
        S.scenes[p.dstRow].slots[dTi] = Object.assign({}, clip);
        const dstKey = p.dstTid + ':' + p.dstRow;
        if (wasDeact) deactivatedSlots.add(dstKey); else deactivatedSlots.delete(dstKey);
        selectedSlots.add(dstKey);
      });
      if (HX.launch && typeof HX.launch._onSlotsMoved === 'function') await HX.launch._onSlotsMoved(plan, !!copy);
      saveGridState();
      const afterSnap = captureDemoGridSnapshot();
      pushGridUndo((copy ? 'Copy ' : 'Move ') + plan.length + ' clips',
        () => restoreDemoGridSnapshot(beforeSnap),
        () => restoreDemoGridSnapshot(afterSnap));
      render();
      HX.toast && HX.toast((copy ? 'Copied ' : 'Moved ') + plan.length + ' clips', 2200);
      return true;
    }
    if (HX.editBlocked && HX.editBlocked()) { HX.toast && HX.toast(HX.editBlocked(), 3600); return false; }
    const reqSrcSnaps = plan.map((p) => ({ tid: p.srcTid, row: p.srcRow, snap: slotIdentitySnap(C().slot(p.srcTid, p.srcRow)) }));
    const reqEmptyDsts = plan.filter((p) => !slotIdentitySnap(C().slot(p.dstTid, p.dstRow))).map((p) => ({ tid: p.dstTid, row: p.dstRow }));
    return enqueueCueEdit(async (tok) => {
      for (let i = 0; i < reqEmptyDsts.length; i++) {
        const d = reqEmptyDsts[i];
        const engDst = authoritativeSlotForCheck(tok, d.tid, d.row);
        if (engDst && !engDst.empty) {
          HX.toast && HX.toast('That slot changed in another window', 2800);
          return false;
        }
      }
      for (let i = 0; i < reqSrcSnaps.length; i++) {
        const s = reqSrcSnaps[i];
        if (s.snap && !slotIdentityMatches(s.snap, authoritativeSlotForCheck(tok, s.tid, s.row))) {
          HX.toast && HX.toast('That slot changed in another window', 2800);
          return false;
        }
      }
      const beforeSnap = captureEngineGridSnapshot();
      const moveSnap = HX.launch && typeof HX.launch._snapshotSlotMoves === 'function' ? HX.launch._snapshotSlotMoves(plan) : null;
      const entries = [];
      const dstKeySet = new Set();
      for (let i = 0; i < plan.length; i++) {
        const p = plan[i];
        const src = C().slot(p.srcTid, p.srcRow);
        const spec = slotSourceSpec(src, null, p.srcTid, p.srcRow);
        if (!spec) {
          HX.toast && HX.toast('Cannot move selection (a selected slot is missing its source region/file)', 3200);
          return false;
        }
        const srcKey = p.srcTid + ':' + p.srcRow, dstKey = p.dstTid + ':' + p.dstRow;
        dstKeySet.add(dstKey);
        entries.push({
          srcTid: p.srcTid, srcRow: p.srcRow, dstTid: p.dstTid, dstRow: p.dstRow,
          srcKey, dstKey,
          srcClone: cloneSlotObj(effectiveSlotForSnapshot(src, p.srcTid, p.srcRow)),
          spec,
          wasDeact: deactivatedSlots.has(srcKey),
          srcMeta: HX.cueSources && HX.cueSources[srcKey] ? Object.assign({}, HX.cueSources[srcKey]) : null,
        });
      }
      try {
        /* 1. Stop any live destination slots (and source slots if moving) first */
        for (let i = 0; i < entries.length; i++) {
          await stopSlotIfLive(entries[i].dstTid, entries[i].dstRow, tok);
          if (!copy) await stopSlotIfLive(entries[i].srcTid, entries[i].srcRow, tok);
        }
        /* 2. Write all destination slots sequentially */
        for (let i = 0; i < entries.length; i++) {
          const e = entries[i];
          await applySlotSpec(e.dstTid, e.dstRow, e.spec, tok);
          localSetEngineSlot(e.dstTid, e.dstRow, e.srcClone);
          noStopSlots.delete(e.dstKey);
          if (e.wasDeact) deactivatedSlots.add(e.dstKey); else deactivatedSlots.delete(e.dstKey);
          if (e.srcMeta) { HX.cueSources = HX.cueSources || {}; HX.cueSources[e.dstKey] = Object.assign({}, e.srcMeta); }
        }
        /* 3. Clear every source slot not overwritten by another item in the selection */
        if (!copy) {
          for (let i = 0; i < entries.length; i++) {
            const e = entries[i];
            if (dstKeySet.has(e.srcKey)) continue;
            touchEdit(tok);
            await HX.cueSetClip(e.srcTid, e.srcRow, { clear: true });
            touchEdit(tok);
            localSetEngineSlot(e.srcTid, e.srcRow, null);
            deactivatedSlots.delete(e.srcKey);
            if (HX.cueSources) delete HX.cueSources[e.srcKey];
          }
        }
        selectedSlots.clear();
        entries.forEach((e) => selectedSlots.add(e.dstKey));
        const maxDstRow = entries.reduce((m, e) => Math.max(m, e.dstRow), 0);
        if (C() && maxDstRow + 1 > (C().rows || 0)) {
          minEngineRows = Math.min(MAX_SCENES, Math.max(minEngineRows, maxDstRow + 1));
          C().rows = Math.min(MAX_SCENES, Math.max(C().rows || 8, maxDstRow + 1));
        }
        if (HX.launch && typeof HX.launch._onSlotsMoved === 'function') { touchEdit(tok); await HX.launch._onSlotsMoved(plan, !!copy, moveSnap); if (tok && tok.markMetaTouch) tok.markMetaTouch('launchMaps'); }
        touchEdit(tok);
        /* Re-assert deterministic local post-move state synchronously before capturing afterSnap so a
           racing 150ms cue_list poll cannot re-populate cleared source slots and duplicate them on Redo (R5-3) */
        for (let i = 0; i < entries.length; i++) localSetEngineSlot(entries[i].dstTid, entries[i].dstRow, entries[i].srcClone);
        if (!copy) {
          for (let i = 0; i < entries.length; i++) {
            if (!dstKeySet.has(entries[i].srcKey)) localSetEngineSlot(entries[i].srcTid, entries[i].srcRow, null);
          }
        }
        saveGridState();
        const afterSnap = captureEngineGridSnapshot();
        pushGridUndo((copy ? 'Copy ' : 'Move ') + entries.length + ' clips',
          (utok) => restoreEngineGridSnapshot(beforeSnap, null, utok),
          (utok) => restoreEngineGridSnapshot(afterSnap, null, utok));
        if (C() && C().kick) C().kick();
        render();
        HX.toast && HX.toast((copy ? 'Copied ' : 'Moved ') + entries.length + ' clips', 2200);
        return true;
      } catch (err) {
        if (err && err._hxEditTimedOut) return false;
        HX.toast && HX.toast('Multi-clip drag failed: ' + ((err && err.message) || err), 3600);
        return false;
      }
    }, { structural: true, relevantTids: Array.from(new Set(plan.flatMap((p) => [p.srcTid, p.dstTid]))) });
  }
  HX.moveOrCopySlotSelection = moveOrCopySlotSelection;

  /* ── Copy / Cut / Paste between Arrangement view and Session view (and within Session view) ── */
  const COPY_EPS = 1e-4;
  function sessionBeatsToSamples(beats) {
    if (typeof HX.beatsToSamples === 'function') return HX.beatsToSamples(beats);
    const sr = (S.session && Number(S.session.sampleRate)) || 48000;
    const bpm = (S.session && Number(S.session.tempo)) || 120;
    return Math.max(0, Math.round((Number(beats) || 0) * (sr * 60) / bpm));
  }
  function hasPasteableClipboard() {
    const cb = S.clipboard;
    if (!cb) return false;
    if (cb.source === 'session') return Array.isArray(cb.slots) && cb.slots.length > 0;
    return !!(cb.clip || (Array.isArray(cb.clips) && cb.clips.length > 0));
  }
  function parseSlotKey(key) {
    if (typeof key !== 'string') return null;
    const idx = key.lastIndexOf(':');
    if (idx <= 0) return null;
    const tid = key.slice(0, idx);
    const row = parseInt(key.slice(idx + 1), 10);
    if (!tid || !Number.isInteger(row) || row < 0 || row > MAX_SCENE_IDX) return null;
    return { tid, row };
  }
  function getSessionPasteTarget(explicitTid, explicitRow) {
    if (explicitTid != null && explicitRow != null) {
      const r = Number(explicitRow);
      return { tid: explicitTid, row: Math.max(0, Math.min(MAX_SCENE_IDX, Number.isFinite(r) ? Math.floor(r) : 0)) };
    }
    if (selectedSlots.size > 0) {
      const parsed = [];
      selectedSlots.forEach((k) => { const p = parseSlotKey(k); if (p) parsed.push(p); });
      if (parsed.length) {
        const minRow = parsed.reduce((m, p) => Math.min(m, p.row), MAX_SCENE_IDX);
        if (selSlotAnchor && selectedSlots.has(selSlotAnchor.tid + ':' + selSlotAnchor.row)) {
          return { tid: selSlotAnchor.tid, row: minRow };
        }
        const atTop = parsed.find((p) => p.row === minRow) || parsed[0];
        return { tid: atTop.tid, row: minRow };
      }
    }
    const fk = parseSlotKey(focusKey);
    if (fk) return fk;
    const tracks = engine ? C().columns() : ((S.session && S.session.tracks) || []).filter((t) => t && !t.isMaster && !t.isReturn);
    const fallbackTid = (S.ui && S.ui.trackId) || (tracks[0] && tracks[0].id) || null;
    const fallbackRow = Math.max(0, Math.min(MAX_SCENE_IDX, currentSelectedScene() >= 0 ? currentSelectedScene() : 0));
    return { tid: fallbackTid, row: fallbackRow };
  }
  function compatibleSessionTrack(tid, kind) {
    const t = HX.track ? HX.track(tid) : null;
    if (!t || t.isMaster || t.isReturn || t.isGroup) return null;
    if (kind === 'midi' && t.kind !== 'midi') return null;
    if (kind !== 'midi' && t.kind === 'midi') return null;
    return t;
  }
  function collectSessionCopyItems(explicitTid, explicitRow) {
    const keys = [];
    const expKey = (explicitTid != null && explicitRow != null) ? (explicitTid + ':' + explicitRow) : null;
    if (expKey && selectedSlots.has(expKey) && selectedSlots.size > 1) {
      selectedSlots.forEach((k) => keys.push(k));
    } else if (expKey) {
      keys.push(expKey);
    } else if (selectedSlots.size > 0) {
      selectedSlots.forEach((k) => keys.push(k));
    } else if (focusKey) {
      keys.push(focusKey);
    }
    const allTracks = (S.session && S.session.tracks) || [];
    const raw = [];
    for (let i = 0; i < keys.length; i++) {
      const p = parseSlotKey(keys[i]);
      if (!p) continue;
      const t = HX.track ? HX.track(p.tid) : allTracks.find((x) => x && x.id === p.tid);
      if (!t || t.isMaster || t.isReturn || t.isGroup) continue;
      if (engine) {
        const s = C() && typeof C().slot === 'function' ? C().slot(p.tid, p.row) : null;
        if (!s || s.empty) continue;
        const spec = slotSourceSpec(s, null, p.tid, p.row);
        const srcMeta = HX.cueSources && HX.cueSources[p.tid + ':' + p.row] ? Object.assign({}, HX.cueSources[p.tid + ':' + p.row]) : null;
        const foundReg = (spec && spec.sourceRegionId && HX.findClip) ? HX.findClip(spec.sourceRegionId) : null;
        const beats = (Number(s.beats) > 0 && Number(s.beats))
          || (srcMeta && Number(srcMeta.len) > 0 && Number(srcMeta.len))
          || (foundReg && foundReg.clip && Number(foundReg.clip.len) > 0 && Number(foundReg.clip.len))
          || (S.sceneBeats && Number(S.sceneBeats[p.row]) > 0 && Number(S.sceneBeats[p.row]))
          || 4;
        raw.push({
          trackId: p.tid,
          row: p.row,
          kind: t.kind === 'midi' ? 'midi' : 'audio',
          name: s.name || (foundReg && foundReg.clip && foundReg.clip.name) || (t.name + ' Clip'),
          len: beats,
          beats,
          regionId: (spec && spec.regionId) || s.regionId || null,
          sourceRegionId: (spec && spec.sourceRegionId) || (srcMeta && srcMeta.sourceRegionId) || s.regionId || null,
          file: (spec && spec.file) || s.file || s.path || null,
          spec: spec ? Object.assign({}, spec, { props: spec.props ? Object.assign({}, spec.props) : undefined, jumpProps: spec.jumpProps ? Object.assign({}, spec.jumpProps) : undefined }) : null,
          srcClone: cloneSlotObj(effectiveSlotForSnapshot(s, p.tid, p.row)),
          wasDeact: deactivatedSlots.has(p.tid + ':' + p.row),
          srcMeta,
          clip: foundReg && foundReg.clip ? Object.assign({}, foundReg.clip) : null,
        });
      } else {
        const ti = allTracks.findIndex((x) => x && x.id === p.tid);
        const sc = S.scenes && S.scenes[p.row];
        const sl = (ti >= 0 && sc && Array.isArray(sc.slots)) ? sc.slots[ti] : null;
        if (!sl) continue;
        const foundReg = sl.clipId && HX.findClip ? HX.findClip(sl.clipId) : null;
        const beats = (Number(sl.len) > 0 && Number(sl.len))
          || (foundReg && foundReg.clip && Number(foundReg.clip.len) > 0 && Number(foundReg.clip.len))
          || (Number(sc.len) > 0 && Number(sc.len))
          || 4;
        raw.push({
          trackId: p.tid,
          row: p.row,
          kind: t.kind === 'midi' ? 'midi' : 'audio',
          name: sl.name || (t.name + ' Clip'),
          len: beats,
          beats,
          slotObj: Object.assign({}, sl),
          wasDeact: !!(sl.deactivated || deactivatedSlots.has(p.tid + ':' + p.row)),
          clip: sl.clip ? Object.assign({}, sl.clip) : (foundReg && foundReg.clip ? Object.assign({}, foundReg.clip) : null),
        });
      }
    }
    if (!raw.length) return [];
    raw.sort((a, b) => (a.row - b.row) || String(a.trackId).localeCompare(String(b.trackId)));
    const minRow = raw.reduce((m, x) => Math.min(m, x.row), 15);
    raw.forEach((x) => { x.rowOffset = x.row - minRow; });
    return raw;
  }
  async function copyOrCutSessionSlots(isCut, explicitTid, explicitRow) {
    engine = live();
    const items = collectSessionCopyItems(explicitTid, explicitRow);
    if (!items.length) {
      HX.toast && HX.toast(isCut ? 'Select a filled Session slot to cut' : 'Select a filled Session slot to copy', 2200);
      return false;
    }
    if (isCut && HX.editBlocked && HX.editBlocked()) { HX.toast && HX.toast(HX.editBlocked(), 3600); return false; }
    S.clipboard = {
      source: 'session',
      wasCut: !!isCut,
      slots: items,
      clip: items[0].clip || { id: items[0].sourceRegionId || items[0].regionId || ('ses_' + Date.now()), name: items[0].name, kind: items[0].kind, len: items[0].len },
      sourceTrackId: items[0].trackId,
      sourceClipId: items[0].sourceRegionId || items[0].regionId || null,
    };
    if (!isCut) {
      HX.toast && HX.toast(items.length > 1 ? ('Copied ' + items.length + ' Session clips') : ('Copied ' + items[0].name), 2000);
      return true;
    }
    if (!engine) {
      const allTracks = (S.session && S.session.tracks) || [];
      const beforeSnap = captureDemoGridSnapshot();
      items.forEach((it) => {
        const ti = allTracks.findIndex((x) => x && x.id === it.trackId);
        if (ti >= 0 && S.scenes && S.scenes[it.row] && Array.isArray(S.scenes[it.row].slots)) {
          S.scenes[it.row].slots[ti] = null;
        }
        deactivatedSlots.delete(it.trackId + ':' + it.row);
      });
      saveGridState();
      const afterSnap = captureDemoGridSnapshot();
      pushGridUndo(items.length > 1 ? ('Cut ' + items.length + ' Session clips') : ('Cut ' + items[0].name),
        () => restoreDemoGridSnapshot(beforeSnap),
        () => restoreDemoGridSnapshot(afterSnap));
      render();
      HX.toast && HX.toast(items.length > 1 ? ('Cut ' + items.length + ' Session clips') : ('Cut ' + items[0].name), 2000);
      return true;
    }
    return enqueueCueEdit(async (tok) => {
      const beforeSnap = captureEngineGridSnapshot();
      try {
        for (let i = 0; i < items.length; i++) {
          const it = items[i];
          await stopSlotIfLive(it.trackId, it.row, tok);
          touchEdit(tok);
          await HX.cueSetClip(it.trackId, it.row, { clear: true });
          touchEdit(tok);
          localSetEngineSlot(it.trackId, it.row, null);
          deactivatedSlots.delete(it.trackId + ':' + it.row);
          if (HX.cueSources) delete HX.cueSources[it.trackId + ':' + it.row];
        }
        saveGridState();
        const afterSnap = captureEngineGridSnapshot();
        pushGridUndo(items.length > 1 ? ('Cut ' + items.length + ' Session clips') : ('Cut ' + items[0].name),
          (utok) => restoreEngineGridSnapshot(beforeSnap, null, utok),
          (utok) => restoreEngineGridSnapshot(afterSnap, null, utok));
        if (C() && C().kick) C().kick();
        render();
        HX.toast && HX.toast(items.length > 1 ? ('Cut ' + items.length + ' Session clips') : ('Cut ' + items[0].name), 2000);
        return true;
      } catch (err) {
        if (err && err._hxEditTimedOut) return false;
        HX.toast && HX.toast('Cut failed: ' + ((err && err.message) || err), 3200);
        return false;
      }
    }, { structural: true, relevantTids: Array.from(new Set(items.map((x) => x.trackId))) });
  }
  HX.copySessionSlots = function (tid, row) { return copyOrCutSessionSlots(false, tid, row); };
  HX.cutSessionSlots = function (tid, row) { return copyOrCutSessionSlots(true, tid, row); };

  function buildDemoMergedClip(track, entries, rangeLen) {
    const first = entries[0].clip;
    const len = Math.max(0.25, Number(rangeLen) || first.len || 4);
    const name = entries.length === 1 ? (first.name || track.name) : ((track && track.name ? track.name + ' · ' : '') + entries.length + ' clips');
    const merged = {
      id: 'sesmerge_' + track.id + '_' + Date.now() + '_' + Math.floor(Math.random() * 10000),
      name,
      kind: track.kind === 'midi' ? 'midi' : 'audio',
      start: 0,
      len,
      offs: 0,
      gain: 0,
      muted: false,
      color: first.color || track.color,
    };
    if (merged.kind === 'midi') {
      const notes = [];
      entries.forEach((e) => {
        const off = Number(e.offset) || 0;
        const srcNotes = (e.clip && Array.isArray(e.clip.notes)) ? e.clip.notes : [];
        srcNotes.forEach((n) => {
          const nt = (Number(n.t) || 0) + off;
          if (nt >= len - COPY_EPS) return;
          const nd = Math.min(Number(n.d) || 0.25, len - nt);
          if (nd > COPY_EPS) notes.push(Object.assign({}, n, { t: nt, d: nd }));
        });
      });
      notes.sort((a, b) => (a.t - b.t) || (a.p - b.p));
      merged.notes = notes;
    }
    return merged;
  }
  function isSingleExactArrangeRegion(entries, cb) {
    if (!entries || entries.length !== 1) return false;
    const e = entries[0];
    if (!e || !e.sourceClipId || !e.clip) return false;
    const off = Math.abs(Number(e.offset) || 0);
    const tl = Math.abs(Number(e.trimLeft) || 0);
    const srcLen = Number(e.srcLen) || Number(e.clip.len) || 0;
    const clipLen = Number(e.clip.len) || 0;
    const rangeLen = Number(cb.rangeLen) || clipLen;
    return off <= COPY_EPS && tl <= COPY_EPS && Math.abs(clipLen - srcLen) <= COPY_EPS && Math.abs(clipLen - rangeLen) <= COPY_EPS;
  }
  function longestEntry(entries) {
    return entries.reduce((best, cur) => (!best || ((cur.clip && cur.clip.len) || 0) > ((best.clip && best.clip.len) || 0) ? cur : best), null);
  }
  async function pasteSessionToSession(cb, targetTid, targetRow) {
    const slots = cb.slots || [];
    if (!slots.length) return false;
    const uniqueTids = new Set(slots.map((s) => s.trackId));
    const multiTrack = uniqueTids.size > 1;
    const plan = [];
    for (let i = 0; i < slots.length; i++) {
      const sl = slots[i];
      const dstRow = targetRow + (Number(sl.rowOffset) || 0);
      if (dstRow < 0 || dstRow > MAX_SCENE_IDX) continue;
      let dstTrack = null;
      if (multiTrack) {
        dstTrack = compatibleSessionTrack(sl.trackId, sl.kind);
      } else if (targetTid != null) {
        dstTrack = compatibleSessionTrack(targetTid, sl.kind);
        if (!dstTrack) {
          const targetObj = HX.track ? HX.track(targetTid) : null;
          const wantLabel = sl.kind === 'midi' ? 'MIDI' : 'audio';
          const gotLabel = targetObj ? (targetObj.name + ' (' + (targetObj.kind === 'midi' ? 'MIDI' : 'audio') + ')') : 'selected track';
          HX.toast && HX.toast('Cannot paste ' + wantLabel + ' clip onto ' + gotLabel + ' — track types do not match', 3000);
          return false;
        }
      } else {
        dstTrack = compatibleSessionTrack(sl.trackId, sl.kind);
      }
      if (!dstTrack) continue;
      plan.push({ sl, dstTid: dstTrack.id, dstRow });
    }
    if (!plan.length) {
      HX.toast && HX.toast('No compatible Session slot to paste into', 2600);
      return false;
    }
    if (!engine) {
      const allTracks = (S.session && S.session.tracks) || [];
      const beforeSnap = captureDemoGridSnapshot();
      const maxRow = plan.reduce((m, p) => Math.max(m, p.dstRow), 0);
      while (S.scenes.length <= maxRow) {
        S.scenes.push({ name: 'Scene ' + (S.scenes.length + 1), len: 16, slots: allTracks.map(() => null) });
      }
      selectedSlots.clear();
      plan.forEach(({ sl, dstTid, dstRow }) => {
        const dTi = allTracks.findIndex((x) => x && x.id === dstTid);
        if (dTi < 0) return;
        const obj = sl.slotObj ? Object.assign({}, sl.slotObj) : { name: sl.name, clipId: 'ses_' + dstTid + '_' + dstRow + '_' + Date.now(), len: sl.len, clip: sl.clip ? Object.assign({}, sl.clip) : null };
        S.scenes[dstRow].slots[dTi] = obj;
        const dstKey = dstTid + ':' + dstRow;
        if (sl.wasDeact) deactivatedSlots.add(dstKey); else deactivatedSlots.delete(dstKey);
        selectedSlots.add(dstKey);
      });
      saveGridState();
      const afterSnap = captureDemoGridSnapshot();
      const lbl = plan.length > 1 ? ('Paste ' + plan.length + ' Session clips') : ('Paste ' + plan[0].sl.name + ' to Scene ' + (plan[0].dstRow + 1));
      pushGridUndo(lbl, () => restoreDemoGridSnapshot(beforeSnap), () => restoreDemoGridSnapshot(afterSnap));
      render();
      HX.toast && HX.toast(lbl, 2200);
      return true;
    }
    return enqueueCueEdit(async (tok) => {
      const beforeSnap = captureEngineGridSnapshot();
      let pasted = 0;
      const pastedKeys = [];
      try {
        for (let i = 0; i < plan.length; i++) {
          const { sl, dstTid, dstRow } = plan[i];
          const spec = sl.spec
            ? Object.assign({}, sl.spec, { props: sl.spec.props ? Object.assign({}, sl.spec.props) : undefined, jumpProps: sl.spec.jumpProps ? Object.assign({}, sl.spec.jumpProps) : undefined })
            : (sl.regionId || sl.sourceRegionId ? { regionId: sl.regionId || sl.sourceRegionId, props: { name: sl.name, beats: sl.beats || sl.len } } : (sl.file ? { file: sl.file, props: { name: sl.name, beats: sl.beats || sl.len } } : null));
          if (!spec) continue;
          await applySlotSpec(dstTid, dstRow, spec, tok);
          const dstKey = dstTid + ':' + dstRow;
          noStopSlots.delete(dstKey);
          if (sl.wasDeact) deactivatedSlots.add(dstKey); else deactivatedSlots.delete(dstKey);
          if (sl.srcMeta) { HX.cueSources = HX.cueSources || {}; HX.cueSources[dstKey] = Object.assign({}, sl.srcMeta); }
          pastedKeys.push(dstKey);
          pasted++;
        }
        if (!pasted) { HX.toast && HX.toast('Could not paste Session clip (missing source region/file)', 3000); return false; }
        selectedSlots.clear();
        pastedKeys.forEach((k) => selectedSlots.add(k));
        const maxDstRow = plan.reduce((m, p) => Math.max(m, p.dstRow), 0);
        if (C() && maxDstRow + 1 > (C().rows || 0)) {
          minEngineRows = Math.min(MAX_SCENES, Math.max(minEngineRows, maxDstRow + 1));
          C().rows = Math.min(MAX_SCENES, Math.max(C().rows || 8, maxDstRow + 1));
        }
        saveGridState();
        const afterSnap = captureEngineGridSnapshot();
        const lbl = pasted > 1 ? ('Paste ' + pasted + ' Session clips') : ('Paste ' + plan[0].sl.name + ' to Scene ' + (plan[0].dstRow + 1));
        pushGridUndo(lbl,
          (utok) => restoreEngineGridSnapshot(beforeSnap, null, utok),
          (utok) => restoreEngineGridSnapshot(afterSnap, null, utok));
        if (C() && C().kick) C().kick();
        render();
        HX.toast && HX.toast(lbl, 2200);
        return true;
      } catch (err) {
        if (err && err._hxEditTimedOut) return false;
        HX.toast && HX.toast('Paste failed: ' + ((err && err.message) || err), 3400);
        return false;
      }
    }, { structural: true, relevantTids: Array.from(new Set(plan.map((p) => p.dstTid))) });
  }
  async function pasteArrangeToSession(cb, targetTid, targetRow) {
    const entries = (Array.isArray(cb.clips) && cb.clips.length)
      ? cb.clips
      : (cb.clip ? [{ clip: cb.clip, sourceTrackId: cb.sourceTrackId, sourceClipId: cb.sourceClipId, offset: 0, trimLeft: 0, srcLen: cb.clip.len }] : []);
    if (!entries.length) {
      HX.toast && HX.toast('Nothing to paste — copy a clip or selection first (⌘C)', 2400);
      return false;
    }
    /* Group entries by source track in track order */
    const byTrack = new Map();
    for (let i = 0; i < entries.length; i++) {
      const e = entries[i];
      if (!e || !e.clip) continue;
      const tid = e.sourceTrackId;
      if (!byTrack.has(tid)) byTrack.set(tid, []);
      byTrack.get(tid).push(e);
    }
    const groups = [];
    byTrack.forEach((list, srcTid) => {
      list.sort((a, b) => (Number(a.offset) || 0) - (Number(b.offset) || 0));
      groups.push({ srcTid, entries: list });
    });
    if (!groups.length) return false;
    const multiTrack = groups.length > 1;
    const isRangeMerge = !!(cb.fromTimeSel && Number(cb.rangeLen) > COPY_EPS);

    /* Resolve target track for each group */
    const resolved = [];
    for (let i = 0; i < groups.length; i++) {
      const g = groups[i];
      const kind = (g.entries[0].clip && g.entries[0].clip.kind === 'midi') ? 'midi' : 'audio';
      let dstTrack = null;
      if (multiTrack) {
        dstTrack = compatibleSessionTrack(g.srcTid, kind);
      } else if (targetTid != null) {
        dstTrack = compatibleSessionTrack(targetTid, kind);
        if (!dstTrack) {
          const targetObj = HX.track ? HX.track(targetTid) : null;
          const wantLabel = kind === 'midi' ? 'MIDI' : 'audio';
          const gotLabel = targetObj ? (targetObj.name + ' (' + (targetObj.kind === 'midi' ? 'MIDI' : 'audio') + ')') : 'selected track';
          HX.toast && HX.toast('Cannot paste ' + wantLabel + ' clip onto ' + gotLabel + ' — track types do not match', 3000);
          return false;
        }
      } else {
        dstTrack = compatibleSessionTrack(g.srcTid, kind);
      }
      if (!dstTrack) continue;
      resolved.push({ srcTid: g.srcTid, dstTid: dstTrack.id, dstTrack, kind, entries: g.entries });
    }
    if (!resolved.length) {
      HX.toast && HX.toast('No compatible track in Session view for the copied clip(s)', 2800);
      return false;
    }

    if (!engine) {
      const allTracks = (S.session && S.session.tracks) || [];
      const beforeSnap = captureDemoGridSnapshot();
      const placements = [];
      for (let i = 0; i < resolved.length; i++) {
        const g = resolved[i];
        const dTi = allTracks.findIndex((x) => x && x.id === g.dstTid);
        if (dTi < 0) continue;
        if (isRangeMerge) {
          const merged = buildDemoMergedClip(g.dstTrack, g.entries, cb.rangeLen);
          placements.push({ dstTid: g.dstTid, dTi, row: targetRow, slotObj: { name: merged.name, clipId: merged.id, len: merged.len, clip: merged } });
        } else {
          for (let j = 0; j < g.entries.length; j++) {
            const row = targetRow + j;
            if (row > MAX_SCENE_IDX) break;
            const e = g.entries[j];
            placements.push({
              dstTid: g.dstTid,
              dTi,
              row,
              slotObj: { name: e.clip.name || g.dstTrack.name, clipId: e.sourceClipId || e.clip.id, len: e.clip.len || 4, clip: Object.assign({}, e.clip) },
            });
          }
        }
      }
      if (!placements.length) return false;
      const maxRow = placements.reduce((m, p) => Math.max(m, p.row), 0);
      while (S.scenes.length <= maxRow) {
        S.scenes.push({ name: 'Scene ' + (S.scenes.length + 1), len: isRangeMerge ? cb.rangeLen : 16, slots: allTracks.map(() => null) });
      }
      selectedSlots.clear();
      placements.forEach((p) => {
        S.scenes[p.row].slots[p.dTi] = p.slotObj;
        const k = p.dstTid + ':' + p.row;
        deactivatedSlots.delete(k);
        selectedSlots.add(k);
      });
      if (isRangeMerge && S.scenes[targetRow]) S.scenes[targetRow].len = cb.rangeLen;
      saveGridState();
      const afterSnap = captureDemoGridSnapshot();
      const lbl = placements.length > 1
        ? ('Paste ' + placements.length + ' clips into Scene ' + (targetRow + 1))
        : ('Paste ' + placements[0].slotObj.name + ' into Scene ' + (targetRow + 1));
      pushGridUndo(lbl, () => restoreDemoGridSnapshot(beforeSnap), () => restoreDemoGridSnapshot(afterSnap));
      render();
      HX.toast && HX.toast(lbl + (isRangeMerge ? ' (merged per track)' : ''), 2400);
      return true;
    }

    return enqueueCueEdit(async (tok) => {
      const beforeSnap = captureEngineGridSnapshot();
      const canConsolidate = !!(HX.mcp && HX.mcp.has && HX.mcp.has('region_consolidate'));
      const canUndoEngine = !!(HX.mcp && HX.mcp.has && HX.mcp.has('session_undo'));
      const pastedKeys = [];
      let mergedCount = 0;
      let fallbackCount = 0;
      let maxDstRow = targetRow;
      try {
        for (let i = 0; i < resolved.length; i++) {
          const g = resolved[i];
          if (isRangeMerge) {
            const row = targetRow;
            if (row > MAX_SCENE_IDX) continue;
            const exact = isSingleExactArrangeRegion(g.entries, cb);
            const primary = longestEntry(g.entries) || g.entries[0];
            const clipName = g.entries.length === 1
              ? (primary.clip.name || g.dstTrack.name)
              : (g.dstTrack.name + ' (Scene ' + (row + 1) + ')');
            const props = {
              name: clipName,
              beats: cb.rangeLen,
              launch_style: 'oneshot',
              follow_action: 'again',
              quantize: 'bar',
            };
            if (!exact && !cb.wasCut && canConsolidate && cb.rangeStart != null && cb.rangeEnd != null) {
              const startSample = sessionBeatsToSamples(cb.rangeStart);
              const endSample = sessionBeatsToSamples(cb.rangeEnd);
              let didConsolidate = false;
              let loaded = false;
              try {
                touchEdit(tok);
                const cons = await HX.mcp.call('region_consolidate', {
                  track_id: g.srcTid,
                  start: startSample,
                  end: endSample,
                  mode: 'render',
                  name: clipName,
                });
                touchEdit(tok);
                const consId = cons && (cons.regionId || cons.region_id || cons.id);
                if (cons && cons.ok !== false && consId) {
                  didConsolidate = true;
                  await applySlotSpec(g.dstTid, row, { regionId: String(consId), props }, tok);
                  mergedCount++;
                  loaded = true;
                }
              } catch (_) {
                /* Locked region or consolidate error: fall back below */
              } finally {
                if (didConsolidate && canUndoEngine) {
                  try { await HX.mcp.call('session_undo', { count: 1 }); } catch (_) {}
                }
              }
              if (!loaded && primary && primary.sourceClipId) {
                await applySlotSpec(g.dstTid, row, { regionId: String(primary.sourceClipId), props }, tok);
                fallbackCount++;
                loaded = true;
              }
              if (loaded) {
                const k = g.dstTid + ':' + row;
                noStopSlots.delete(k);
                deactivatedSlots.delete(k);
                pastedKeys.push(k);
                maxDstRow = Math.max(maxDstRow, row);
              }
            } else if (primary && primary.sourceClipId) {
              await applySlotSpec(g.dstTid, row, { regionId: String(primary.sourceClipId), props }, tok);
              const k = g.dstTid + ':' + row;
              noStopSlots.delete(k);
              deactivatedSlots.delete(k);
              pastedKeys.push(k);
              maxDstRow = Math.max(maxDstRow, row);
            }
          } else {
            for (let j = 0; j < g.entries.length; j++) {
              const row = targetRow + j;
              if (row > MAX_SCENE_IDX) break;
              const e = g.entries[j];
              if (!e || !e.sourceClipId) continue;
              const props = {
                name: (e.clip && e.clip.name) || g.dstTrack.name,
                beats: (e.clip && Number(e.clip.len) > 0) ? Number(e.clip.len) : undefined,
                launch_style: 'oneshot',
                follow_action: 'again',
                quantize: 'bar',
              };
              await applySlotSpec(g.dstTid, row, { regionId: String(e.sourceClipId), props }, tok);
              const k = g.dstTid + ':' + row;
              noStopSlots.delete(k);
              deactivatedSlots.delete(k);
              pastedKeys.push(k);
              maxDstRow = Math.max(maxDstRow, row);
            }
          }
        }
        if (!pastedKeys.length) {
          HX.toast && HX.toast('Could not paste Arrangement clip(s) into Session view', 3000);
          return false;
        }
        selectedSlots.clear();
        pastedKeys.forEach((k) => selectedSlots.add(k));
        if (C() && maxDstRow + 1 > (C().rows || 0)) {
          minEngineRows = Math.min(MAX_SCENES, Math.max(minEngineRows, maxDstRow + 1));
          C().rows = Math.min(MAX_SCENES, Math.max(C().rows || 8, maxDstRow + 1));
        }
        if (isRangeMerge && cb.rangeLen > 0) {
          S.sceneBeats = S.sceneBeats || {};
          if (!S.sceneBeats[targetRow]) S.sceneBeats[targetRow] = cb.rangeLen;
        }
        saveGridState();
        const afterSnap = captureEngineGridSnapshot();
        const lbl = pastedKeys.length > 1
          ? ('Paste ' + pastedKeys.length + ' clips into Scene ' + (targetRow + 1))
          : ('Paste into Scene ' + (targetRow + 1));
        pushGridUndo(lbl,
          (utok) => restoreEngineGridSnapshot(beforeSnap, null, utok),
          (utok) => restoreEngineGridSnapshot(afterSnap, null, utok));
        if (C() && C().kick) C().kick();
        render();
        const detail = mergedCount ? (' · ' + mergedCount + ' merged/sliced') : '';
        const fbNote = fallbackCount ? (' (' + fallbackCount + ' used full region)') : '';
        HX.toast && HX.toast(lbl + detail + fbNote, 2600);
        return true;
      } catch (err) {
        if (err && err._hxEditTimedOut) return false;
        HX.toast && HX.toast('Paste into Session failed: ' + ((err && err.message) || err), 3600);
        return false;
      }
    }, { structural: true, relevantTids: Array.from(new Set(resolved.map((g) => g.dstTid))) });
  }
  HX.pasteToSession = function (explicitTid, explicitRow) {
    engine = live();
    if (!hasPasteableClipboard()) {
      HX.toast && HX.toast('Nothing to paste — copy a clip or selection first (⌘C)', 2200);
      return false;
    }
    if (HX.editBlocked && HX.editBlocked()) { HX.toast && HX.toast(HX.editBlocked(), 3600); return false; }
    const target = getSessionPasteTarget(explicitTid, explicitRow);
    const cb = S.clipboard;
    if (cb.source === 'session') {
      return pasteSessionToSession(cb, target.tid, target.row);
    }
    return pasteArrangeToSession(cb, target.tid, target.row);
  };
  if (HX.launch && typeof HX.launch._wrapGridOps === 'function') HX.launch._wrapGridOps();
  function applyExpectedLocalSlots(expected) {
    if (!Array.isArray(expected)) return;
    for (let i = 0; i < expected.length; i++) {
      const e = expected[i];
      localSetEngineSlot(e.tid, e.slot, e.obj || null);
    }
  }
  async function shiftEngineRowsDown(fromRow, totalRows, tok) {
    assertEditAlive(tok);
    const trks = (C() && C().tracks) || {};
    const tids = Object.keys(trks);
    const mapRow = (r) => (r >= fromRow ? (r + 1 < MAX_SCENES ? r + 1 : -1) : r);
    const snap = {};
    for (let r = fromRow; r < totalRows; r++) {
      snap[r] = {};
      for (const tid of tids) {
        const s = trks[tid] && trks[tid].slots && trks[tid].slots[r];
        if (s && !s.empty) snap[r][tid] = cloneSlotObj(effectiveSlotForSnapshot(s, tid, r));
      }
    }
    const jobs = [];
    const writtenKeys = new Set();
    const expectedLocal = [];
    for (let r = totalRows - 1; r >= fromRow; r--) {
      const dstRow = r + 1;
      for (const tid of tids) {
        const prev = snap[r][tid];
        const existingAtDst = trks[tid] && trks[tid].slots && trks[tid].slots[dstRow];
        if (prev) {
          const mappedPrev = cloneSlotObj(prev, mapRow);
          const spec = slotSourceSpec(prev, mapRow, tid, r);
          if (spec) { jobs.push({ tid, slot: dstRow, src: spec }); localSetEngineSlot(tid, dstRow, mappedPrev); expectedLocal.push({ tid, slot: dstRow, obj: mappedPrev }); writtenKeys.add(tid + ':' + dstRow); }
        } else if (existingAtDst && !existingAtDst.empty) {
          jobs.push({ tid, slot: dstRow, src: { clear: true } });
          localSetEngineSlot(tid, dstRow, null);
          expectedLocal.push({ tid, slot: dstRow, obj: null });
          writtenKeys.add(tid + ':' + dstRow);
        }
      }
      const oldName = sceneNames[r];
      if (oldName && !isAutoSceneName(oldName)) sceneNames[dstRow] = oldName;
      else delete sceneNames[dstRow];
      if (S.sceneBeats) {
        if (S.sceneBeats[r] != null) S.sceneBeats[dstRow] = S.sceneBeats[r];
        else delete S.sceneBeats[dstRow];
      }
    }
    /* clear the inserted row */
    for (const tid of tids) {
      if (snap[fromRow] && snap[fromRow][tid]) {
        jobs.push({ tid, slot: fromRow, src: { clear: true } });
        localSetEngineSlot(tid, fromRow, null);
        expectedLocal.push({ tid, slot: fromRow, obj: null });
        writtenKeys.add(tid + ':' + fromRow);
      }
    }
    delete sceneNames[fromRow];
    if (S.sceneBeats) delete S.sceneBeats[fromRow];
    if (tok && tok.markMetaTouch) { tok.markMetaTouch('sceneNames'); if (S.sceneBeats) tok.markMetaTouch('sceneBeats'); }
    remapSetRowKeys(deactivatedSlots, mapRow);
    remapSetRowKeys(noStopSlots, mapRow);
    remapSourcesRowKeys(mapRow);
    await runSlotBatch(jobs, tok);
    assertEditAlive(tok);
    applyExpectedLocalSlots(expectedLocal);
    await remapAllJumpTargets(mapRow, writtenKeys, tok);
    assertEditAlive(tok);
    await persistSceneNamesRange(fromRow, totalRows, tok);
    assertEditAlive(tok);
    saveGridState();
    return expectedLocal;
  }
  HX.insertScene = async function (afterIdx) {
    if (!engine) {
      if (!S.scenes) return false;
      const beforeSnap = captureDemoGridSnapshot();
      const ins = afterIdx != null ? Math.max(0, Math.min(S.scenes.length, afterIdx + 1)) : (focusedSceneRow() != null ? Math.min(S.scenes.length, focusedSceneRow() + 1) : S.scenes.length);
      S.scenes.splice(ins, 0, { name: 'Scene ' + (ins + 1), len: 16, slots: S.session.tracks.map(() => null) });
      for (const tid in S.launched) { if (S.launched[tid] && S.launched[tid].scene >= ins) S.launched[tid].scene += 1; }
      const mapDemoIns = (r) => (r >= ins ? r + 1 : r);
      remapSetRowKeys(deactivatedSlots, mapDemoIns);
      remapSetRowKeys(noStopSlots, mapDemoIns);
      if (HX.launch && typeof HX.launch._remapSceneRows === 'function') HX.launch._remapSceneRows(mapDemoIns);
      saveGridState();
      const afterSnap = captureDemoGridSnapshot();
      const mapDemoInsUndo = (r) => (r === ins ? -1 : r > ins ? r - 1 : r);
      pushGridUndo('Insert Scene ' + (ins + 1), () => restoreDemoGridSnapshot(beforeSnap, mapDemoInsUndo), () => restoreDemoGridSnapshot(afterSnap, mapDemoIns));
      focusKey = 'scene:' + ins;
      render();
      HX.toast && HX.toast('Inserted Scene ' + (ins + 1), 2000);
      return true;
    }
    if (sceneOpBusy) return false;
    if (HX.editBlocked && HX.editBlocked()) { HX.toast && HX.toast(HX.editBlocked(), 3600); return false; }
    return enqueueCueEdit(async (tok) => {
      const curRows = engineRowsCount();
      const lastFilled = engineLastFilledRow();
      const ins = afterIdx != null ? Math.max(0, Math.min(curRows, afterIdx + 1)) : (focusedSceneRow() != null ? Math.min(curRows, focusedSceneRow() + 1) : curRows);
      if (ins >= MAX_SCENES || (lastFilled >= MAX_SCENE_IDX && ins <= lastFilled)) {
        HX.toast && HX.toast('All ' + MAX_SCENES + ' engine scene rows are full; clear the last row first', 3400);
        return false;
      }
      sceneOpBusy = true;
      if (HX.launch && typeof HX.launch._setSceneOpBusy === 'function') HX.launch._setSceneOpBusy(true);
      try {
        const beforeSnap = captureEngineGridSnapshot();
        const nextRows = Math.min(MAX_SCENES, Math.max(curRows + (ins <= lastFilled || curRows < MAX_SCENES ? 1 : 0), ins + 1));
        minEngineRows = nextRows;
        if (C()) C().rows = nextRows;
        const mapIns = (r) => (r >= ins ? (r + 1 < MAX_SCENES ? r + 1 : -1) : r);
        let shiftedExpected = null;
        if (ins <= lastFilled) {
          shiftedExpected = await shiftEngineRowsDown(ins, lastFilled + 1, tok);
        } else {
          await remapAllJumpTargets(mapIns, null, tok);
        }
        assertEditAlive(tok);
        if (HX.launch && typeof HX.launch._remapSceneRows === 'function') { HX.launch._remapSceneRows(mapIns); if (tok && tok.markMetaTouch) tok.markMetaTouch('launchMaps'); }
        applyExpectedLocalSlots(shiftedExpected);
        const afterSnap = captureEngineGridSnapshot();
        const mapInsUndo = (r) => (r === ins ? -1 : r > ins ? r - 1 : r);
        pushGridUndo('Insert Scene ' + (ins + 1), (utok) => restoreEngineGridSnapshot(beforeSnap, mapInsUndo, utok), (utok) => restoreEngineGridSnapshot(afterSnap, mapIns, utok));
        focusKey = 'scene:' + ins;
        if (C() && C().kick) C().kick();
        render();
        HX.toast && HX.toast('Inserted Scene ' + (ins + 1), 2200);
        return true;
      } catch (err) {
        if (err && err._hxEditTimedOut) return false;
        throw err;
      } finally {
        if (!tok || !tok.timedOut) {
          sceneOpBusy = false;
          if (HX.launch && typeof HX.launch._setSceneOpBusy === 'function') HX.launch._setSceneOpBusy(false);
        }
      }
    }, { structural: true });
  };
  HX.captureAndInsertScene = async function (afterIdx) {
    if (!engine) {
      if (!S.scenes) return false;
      const any = S.launched && Object.keys(S.launched).length > 0;
      if (!any) { HX.toast && HX.toast('No playing clips to capture — launch one or more clips first', 2800); return false; }
      const beforeSnap = captureDemoGridSnapshot();
      const ins = afterIdx != null ? Math.max(0, Math.min(S.scenes.length, afterIdx + 1)) : (focusedSceneRow() != null ? Math.min(S.scenes.length, focusedSceneRow() + 1) : S.scenes.length);
      const slots = S.session.tracks.map((t, ti) => {
        const L = S.launched && S.launched[t.id];
        const src = L && S.scenes[L.scene] && S.scenes[L.scene].slots[ti];
        return src ? Object.assign({}, src) : null;
      });
      S.scenes.splice(ins, 0, { name: 'Captured ' + (ins + 1), len: 16, slots });
      for (const tid in S.launched) {
        const L = S.launched[tid];
        if (!L) continue;
        L.scene = ins; /* seamless handoff: keeps startBeat so there is zero audible gap */
      }
      const mapCapDemo = (r) => (r >= ins ? r + 1 : r);
      const mapCapDemoUndo = (r) => (r === ins ? -1 : r > ins ? r - 1 : r);
      if (HX.launch && typeof HX.launch._remapSceneRows === 'function') HX.launch._remapSceneRows(mapCapDemo);
      const afterSnap = captureDemoGridSnapshot();
      pushGridUndo('Capture Scene ' + (ins + 1), () => restoreDemoGridSnapshot(beforeSnap, mapCapDemoUndo), () => restoreDemoGridSnapshot(afterSnap, mapCapDemo));
      focusKey = 'scene:' + ins;
      render();
      HX.toast && HX.toast('Captured playing clips into Scene ' + (ins + 1), 2200);
      return true;
    }
    if (sceneOpBusy) return false;
    if (HX.editBlocked && HX.editBlocked()) { HX.toast && HX.toast(HX.editBlocked(), 3600); return false; }
    return enqueueCueEdit(async (tok) => {
      const running = [];
      const trks = (C() && C().tracks) || {};
      for (const tid in trks) {
        const tr = trks[tid];
        if (!tr || !tr.slots) continue;
        let found = null, foundRow = -1;
        if (tr.playingSlot >= 0 && tr.slots[tr.playingSlot] && !tr.slots[tr.playingSlot].empty) {
          found = tr.slots[tr.playingSlot]; foundRow = tr.playingSlot;
        } else {
          for (const rk in tr.slots) {
            const sl = tr.slots[rk];
            if (sl && !sl.empty && isSlotPlayingState(sl.state)) { found = sl; foundRow = +rk; break; }
          }
        }
        if (found) {
          const effFound = effectiveSlotForSnapshot(found, tid, foundRow);
          const spec = slotSourceSpec(effFound, null, tid, foundRow);
          if (spec) running.push({ tid, row: foundRow, slotObj: cloneSlotObj(effFound), spec });
        }
      }
      if (!running.length) {
        HX.toast && HX.toast('No playing clips to capture — launch one or more clips first', 2800);
        return false;
      }
      const curRows = engineRowsCount();
      const lastFilled = engineLastFilledRow();
      const ins = afterIdx != null ? Math.max(0, Math.min(curRows, afterIdx + 1)) : Math.min(MAX_SCENE_IDX, Math.max(lastFilled + 1, focusedSceneRow() != null ? focusedSceneRow() + 1 : lastFilled + 1));
      if (ins >= MAX_SCENES || (lastFilled >= MAX_SCENE_IDX && ins <= lastFilled)) {
        HX.toast && HX.toast('All ' + MAX_SCENES + ' engine scene rows are full; clear a row before capturing', 3400);
        return false;
      }
      sceneOpBusy = true;
      if (HX.launch && typeof HX.launch._setSceneOpBusy === 'function') HX.launch._setSceneOpBusy(true);
      try {
        const beforeSnap = captureEngineGridSnapshot();
        const nextRows = Math.min(MAX_SCENES, Math.max(curRows, ins + 1, lastFilled + (ins <= lastFilled ? 2 : 1)));
        minEngineRows = nextRows;
        if (C()) C().rows = nextRows;
        const mapRow = (r) => (r >= ins ? (r + 1 < MAX_SCENES ? r + 1 : -1) : r);
        const shiftedExpected = ins <= lastFilled ? await shiftEngineRowsDown(ins, lastFilled + 1, tok) : null;
        assertEditAlive(tok);
        const capturedExpected = [];
        const jobs = running.map((item) => {
          const mappedObj = cloneSlotObj(item.slotObj, mapRow);
          const mappedSpec = slotSourceSpec(item.slotObj, mapRow, item.tid, item.row);
          localSetEngineSlot(item.tid, ins, mappedObj);
          capturedExpected.push({ tid: item.tid, slot: ins, obj: mappedObj });
          return { tid: item.tid, slot: ins, src: mappedSpec };
        });
        await runSlotBatch(jobs, tok);
        assertEditAlive(tok);
        sceneNames[ins] = 'Captured ' + (ins + 1);
        if (tok && tok.markMetaTouch) tok.markMetaTouch('sceneNames');
        await persistSceneNamesRange(ins, ins, tok);
        assertEditAlive(tok);
        if (HX.launch && typeof HX.launch._remapSceneRows === 'function') { HX.launch._remapSceneRows(mapRow); if (tok && tok.markMetaTouch) tok.markMetaTouch('launchMaps'); }
        applyExpectedLocalSlots(shiftedExpected);
        applyExpectedLocalSlots(capturedExpected);
        saveGridState();
        const afterSnap = captureEngineGridSnapshot();
        const mapCapUndo = (r) => (r === ins ? -1 : r > ins ? r - 1 : r);
        pushGridUndo('Capture Scene ' + (ins + 1), (utok) => restoreEngineGridSnapshot(beforeSnap, mapCapUndo, utok), (utok) => restoreEngineGridSnapshot(afterSnap, mapRow, utok));
        focusKey = 'scene:' + ins;
        if (typeof HX.launchScene === 'function') HX.launchScene(ins);
        if (C() && C().kick) C().kick();
        render();
        HX.toast && HX.toast('Captured ' + running.length + ' playing clip' + (running.length === 1 ? '' : 's') + ' into Scene ' + (ins + 1), 2600);
        return true;
      } catch (err) {
        if (err && err._hxEditTimedOut) return false;
        throw err;
      } finally {
        if (!tok || !tok.timedOut) {
          sceneOpBusy = false;
          if (HX.launch && typeof HX.launch._setSceneOpBusy === 'function') HX.launch._setSceneOpBusy(false);
        }
      }
    }, { structural: true });
  };
  HX.duplicateScene = async function (idx) {
    if (!engine) {
      if (!S.scenes || !S.scenes[idx]) return false;
      const beforeSnap = captureDemoGridSnapshot();
      const sc = S.scenes[idx];
      const dstDemo = idx + 1;
      const mapDemoDup = (r) => (r >= dstDemo ? r + 1 : r);
      const srcDeactTids = [];
      const srcNoStopTids = [];
      ((S.session && S.session.tracks) || []).forEach((tr) => {
        if (!tr) return;
        if (deactivatedSlots.has(tr.id + ':' + idx)) srcDeactTids.push(tr.id);
        if (noStopSlots.has(tr.id + ':' + idx)) srcNoStopTids.push(tr.id);
      });
      S.scenes.splice(dstDemo, 0, { name: sc.name + ' (Copy)', len: sc.len, slots: sc.slots.map((x) => (x ? Object.assign({}, x) : null)) });
      for (const tid in S.launched) { if (S.launched[tid] && S.launched[tid].scene > idx) S.launched[tid].scene += 1; }
      remapSetRowKeys(deactivatedSlots, mapDemoDup);
      remapSetRowKeys(noStopSlots, mapDemoDup);
      srcDeactTids.forEach((tid) => deactivatedSlots.add(tid + ':' + dstDemo));
      srcNoStopTids.forEach((tid) => noStopSlots.add(tid + ':' + dstDemo));
      if (HX.launch && typeof HX.launch._remapSceneRows === 'function') HX.launch._remapSceneRows(mapDemoDup, { from: idx, to: dstDemo });
      saveGridState();
      const afterSnap = captureDemoGridSnapshot();
      const mapDemoDupUndo = (r) => (r === dstDemo ? -1 : r > dstDemo ? r - 1 : r);
      pushGridUndo('Duplicate ' + sc.name, () => restoreDemoGridSnapshot(beforeSnap, mapDemoDupUndo), () => restoreDemoGridSnapshot(afterSnap, mapDemoDup));
      focusKey = 'scene:' + dstDemo;
      render();
      HX.toast && HX.toast('Duplicated scene ' + sc.name, 2200);
      return true;
    }
    if (sceneOpBusy) return false;
    if (HX.editBlocked && HX.editBlocked()) { HX.toast && HX.toast(HX.editBlocked(), 3600); return false; }
    return enqueueCueEdit(async (tok) => {
      const lastFilled = engineLastFilledRow();
      const curRows = engineRowsCount();
      const dst = idx + 1;
      if (dst >= MAX_SCENES || (lastFilled >= MAX_SCENE_IDX && dst <= lastFilled)) {
        HX.toast && HX.toast('All ' + MAX_SCENES + ' engine scene rows are full; cannot duplicate scene', 3400);
        return false;
      }
      sceneOpBusy = true;
      if (HX.launch && typeof HX.launch._setSceneOpBusy === 'function') HX.launch._setSceneOpBusy(true);
      try {
        const beforeSnap = captureEngineGridSnapshot();
        const trks = (C() && C().tracks) || {};
        const mapRow = (r) => (r >= dst ? (r + 1 < MAX_SCENES ? r + 1 : -1) : r);
        const srcRowSlots = [];
        const srcNoStopTids = [];
        for (const tid in trks) {
          const s = trks[tid] && trks[tid].slots && trks[tid].slots[idx];
          const wasDeact = deactivatedSlots.has(tid + ':' + idx);
          if (noStopSlots.has(tid + ':' + idx)) srcNoStopTids.push(tid);
          const effS = effectiveSlotForSnapshot(s, tid, idx);
          const spec = slotSourceSpec(effS, mapRow, tid, idx);
          if (spec) {
            if (wasDeact) { spec.props = Object.assign({}, spec.props, { cue_isolated: true }); }
            const srcMeta = HX.cueSources && HX.cueSources[tid + ':' + idx] ? Object.assign({}, HX.cueSources[tid + ':' + idx]) : null;
            srcRowSlots.push({ tid, slotObj: cloneSlotObj(effS, mapRow), spec, wasDeact, srcMeta });
          }
        }
        const nextRows = Math.min(MAX_SCENES, Math.max(curRows, dst + 1, lastFilled + (dst <= lastFilled ? 2 : 1)));
        minEngineRows = nextRows;
        if (C()) C().rows = nextRows;
        const shiftedExpected = dst <= lastFilled ? await shiftEngineRowsDown(dst, lastFilled + 1, tok) : null;
        assertEditAlive(tok);
        const dupExpected = [];
        const jobs = srcRowSlots.map((item) => {
          localSetEngineSlot(item.tid, dst, item.slotObj);
          dupExpected.push({ tid: item.tid, slot: dst, obj: item.slotObj });
          if (item.wasDeact) deactivatedSlots.add(item.tid + ':' + dst);
          if (item.srcMeta) { HX.cueSources = HX.cueSources || {}; HX.cueSources[item.tid + ':' + dst] = Object.assign({}, item.srcMeta); }
          return { tid: item.tid, slot: dst, src: item.spec };
        });
        srcNoStopTids.forEach((tid) => noStopSlots.add(tid + ':' + dst));
        await runSlotBatch(jobs, tok);
        assertEditAlive(tok);
        const srcName = sceneNames[idx] || ('Scene ' + (idx + 1));
        sceneNames[dst] = srcName + ' (Copy)';
        if (tok && tok.markMetaTouch) tok.markMetaTouch('sceneNames');
        await persistSceneNamesRange(dst, dst, tok);
        assertEditAlive(tok);
        if (HX.launch && typeof HX.launch._remapSceneRows === 'function') { HX.launch._remapSceneRows(mapRow, { from: idx, to: dst }); if (tok && tok.markMetaTouch) tok.markMetaTouch('launchMaps'); }
        applyExpectedLocalSlots(shiftedExpected);
        applyExpectedLocalSlots(dupExpected);
        saveGridState();
        const afterSnap = captureEngineGridSnapshot();
        const mapDupUndo = (r) => (r === dst ? -1 : r > dst ? r - 1 : r);
        pushGridUndo('Duplicate ' + srcName, (utok) => restoreEngineGridSnapshot(beforeSnap, mapDupUndo, utok), (utok) => restoreEngineGridSnapshot(afterSnap, mapRow, utok));
        focusKey = 'scene:' + dst;
        if (C() && C().kick) C().kick();
        render();
        HX.toast && HX.toast('Duplicated ' + srcName, 2200);
        return true;
      } catch (err) {
        if (err && err._hxEditTimedOut) return false;
        throw err;
      } finally {
        if (!tok || !tok.timedOut) {
          sceneOpBusy = false;
          if (HX.launch && typeof HX.launch._setSceneOpBusy === 'function') HX.launch._setSceneOpBusy(false);
        }
      }
    }, { structural: true });
  };
  HX.deleteScene = async function (idx) {
    if (!engine) {
      if (!S.scenes || S.scenes.length <= 1 || !S.scenes[idx]) return false;
      const beforeSnap = captureDemoGridSnapshot();
      const nm = S.scenes[idx].name;
      S.scenes.splice(idx, 1);
      for (const tid in S.launched) {
        const L = S.launched[tid];
        if (!L) continue;
        if (L.scene === idx) delete S.launched[tid];
        else if (L.scene > idx) L.scene -= 1;
      }
      const mapDemoDel = (r) => (r === idx ? -1 : r > idx ? r - 1 : r);
      remapSetRowKeys(deactivatedSlots, mapDemoDel);
      remapSetRowKeys(noStopSlots, mapDemoDel);
      if (HX.launch && typeof HX.launch._remapSceneRows === 'function') HX.launch._remapSceneRows(mapDemoDel);
      saveGridState();
      const afterSnap = captureDemoGridSnapshot();
      const mapDemoDelUndo = (r) => (r >= idx ? r + 1 : r);
      pushGridUndo('Delete ' + nm, () => restoreDemoGridSnapshot(beforeSnap, mapDemoDelUndo), () => restoreDemoGridSnapshot(afterSnap, mapDemoDel));
      focusKey = 'scene:' + Math.min(idx, S.scenes.length - 1);
      render();
      HX.toast && HX.toast('Deleted scene ' + nm, 2200);
      return true;
    }
    if (sceneOpBusy) return false;
    if (HX.editBlocked && HX.editBlocked()) { HX.toast && HX.toast(HX.editBlocked(), 3600); return false; }
    return enqueueCueEdit(async (tok) => {
      const curRows = engineRowsCount();
      const lastFilled = engineLastFilledRow();
      const hi = Math.max(idx, lastFilled);
      sceneOpBusy = true;
      if (HX.launch && typeof HX.launch._setSceneOpBusy === 'function') HX.launch._setSceneOpBusy(true);
      try {
        const beforeSnap = captureEngineGridSnapshot();
        const trks = (C() && C().tracks) || {};
        const tids = Object.keys(trks);
        const mapRow = (r) => (r === idx ? -1 : r > idx ? r - 1 : r);
        const snap = {};
        for (let r = idx; r <= hi; r++) {
          snap[r] = {};
          for (const tid of tids) {
            const s = trks[tid] && trks[tid].slots && trks[tid].slots[r];
            if (s && !s.empty) snap[r][tid] = cloneSlotObj(effectiveSlotForSnapshot(s, tid, r));
          }
        }
        const jobs = [];
        const writtenKeys = new Set();
        const expectedLocal = [];
        for (let r = idx; r < hi; r++) {
          for (const tid of tids) {
            const next = snap[r + 1] && snap[r + 1][tid];
            if (next) {
              const mappedNext = cloneSlotObj(next, mapRow);
              const spec = slotSourceSpec(next, mapRow, tid, r + 1);
              if (spec) { jobs.push({ tid, slot: r, src: spec }); localSetEngineSlot(tid, r, mappedNext); expectedLocal.push({ tid, slot: r, obj: mappedNext }); writtenKeys.add(tid + ':' + r); }
            } else if (snap[r] && snap[r][tid]) {
              jobs.push({ tid, slot: r, src: { clear: true } });
              localSetEngineSlot(tid, r, null);
              expectedLocal.push({ tid, slot: r, obj: null });
              writtenKeys.add(tid + ':' + r);
            }
          }
          const nextName = sceneNames[r + 1];
          if (nextName && !isAutoSceneName(nextName)) sceneNames[r] = nextName;
          else delete sceneNames[r];
          if (S.sceneBeats) {
            if (S.sceneBeats[r + 1] != null) S.sceneBeats[r] = S.sceneBeats[r + 1];
            else delete S.sceneBeats[r];
          }
        }
        for (const tid of tids) {
          if (snap[hi] && snap[hi][tid]) {
            jobs.push({ tid, slot: hi, src: { clear: true } });
            localSetEngineSlot(tid, hi, null);
            expectedLocal.push({ tid, slot: hi, obj: null });
            writtenKeys.add(tid + ':' + hi);
          }
        }
        delete sceneNames[hi];
        if (S.sceneBeats) delete S.sceneBeats[hi];
        if (tok && tok.markMetaTouch) { tok.markMetaTouch('sceneNames'); if (S.sceneBeats) tok.markMetaTouch('sceneBeats'); }
        remapSetRowKeys(deactivatedSlots, mapRow);
        remapSetRowKeys(noStopSlots, mapRow);
        remapSourcesRowKeys(mapRow);
        await runSlotBatch(jobs, tok);
        assertEditAlive(tok);
        applyExpectedLocalSlots(expectedLocal);
        await remapAllJumpTargets(mapRow, writtenKeys, tok);
        assertEditAlive(tok);
        await persistSceneNamesRange(idx, hi, tok);
        assertEditAlive(tok);
        if (HX.launch && typeof HX.launch._remapSceneRows === 'function') { HX.launch._remapSceneRows(mapRow); if (tok && tok.markMetaTouch) tok.markMetaTouch('launchMaps'); }
        applyExpectedLocalSlots(expectedLocal);
        if (minEngineRows > 8) minEngineRows = Math.max(8, curRows - 1);
        saveGridState();
        const afterSnap = captureEngineGridSnapshot();
        const mapDelUndo = (r) => (r >= idx ? (r + 1 < MAX_SCENES ? r + 1 : -1) : r);
        pushGridUndo('Delete Scene ' + (idx + 1), (utok) => restoreEngineGridSnapshot(beforeSnap, mapDelUndo, utok), (utok) => restoreEngineGridSnapshot(afterSnap, mapRow, utok));
        focusKey = 'scene:' + Math.max(0, Math.min(idx, engineRowsCount() - 1));
        if (C() && C().kick) C().kick();
        render();
        HX.toast && HX.toast('Deleted Scene ' + (idx + 1), 2200);
        return true;
      } catch (err) {
        if (err && err._hxEditTimedOut) return false;
        throw err;
      } finally {
        if (!tok || !tok.timedOut) {
          sceneOpBusy = false;
          if (HX.launch && typeof HX.launch._setSceneOpBusy === 'function') HX.launch._setSceneOpBusy(false);
        }
      }
    }, { structural: true });
  };
  HX.reorderScene = async function (fromIdx, toIdx) {
    const f = Number(fromIdx), t = Number(toIdx);
    if (!Number.isInteger(f) || !Number.isInteger(t) || f === t) return false;
    if (!engine) {
      if (!S.scenes || f < 0 || f >= S.scenes.length || t < 0 || t >= S.scenes.length) return false;
      const beforeSnap = captureDemoGridSnapshot();
      const [moved] = S.scenes.splice(f, 1);
      S.scenes.splice(t, 0, moved);
      for (const tid in S.launched) {
        const L = S.launched[tid];
        if (!L) continue;
        if (L.scene === f) L.scene = t;
        else if (f < t && L.scene > f && L.scene <= t) L.scene -= 1;
        else if (t < f && L.scene >= t && L.scene < f) L.scene += 1;
      }
      const mapDemoReo = (r) => (r === f ? t : (f < t && r > f && r <= t) ? r - 1 : (t < f && r >= t && r < f) ? r + 1 : r);
      remapSetRowKeys(deactivatedSlots, mapDemoReo);
      remapSetRowKeys(noStopSlots, mapDemoReo);
      if (HX.launch && typeof HX.launch._remapSceneRows === 'function') HX.launch._remapSceneRows(mapDemoReo);
      saveGridState();
      const afterSnap = captureDemoGridSnapshot();
      const mapDemoReoUndo = (r) => (r === t ? f : (t < f && r > t && r <= f) ? r - 1 : (f < t && r >= f && r < t) ? r + 1 : r);
      pushGridUndo('Reorder Scene ' + (f + 1) + ' → ' + (t + 1), () => restoreDemoGridSnapshot(beforeSnap, mapDemoReoUndo), () => restoreDemoGridSnapshot(afterSnap, mapDemoReo));
      focusKey = 'scene:' + t;
      render();
      HX.toast && HX.toast('Moved scene to row ' + (t + 1), 1800);
      return true;
    }
    const maxRows = engineRowsCount();
    if (f < 0 || f >= maxRows || t < 0 || t >= maxRows) return false;
    if (sceneOpBusy) return false;
    if (HX.editBlocked && HX.editBlocked()) { HX.toast && HX.toast(HX.editBlocked(), 3600); return false; }
    return enqueueCueEdit(async (tok) => {
      sceneOpBusy = true;
      if (HX.launch && typeof HX.launch._setSceneOpBusy === 'function') HX.launch._setSceneOpBusy(true);
      try {
        const beforeSnap = captureEngineGridSnapshot();
        const lo = Math.min(f, t), hi = Math.max(f, t);
        const trks = (C() && C().tracks) || {};
        const tids = Object.keys(trks);
        const order = [];
        for (let r = lo; r <= hi; r++) order.push(r);
        const [mv] = order.splice(f - lo, 1);
        order.splice(t - lo, 0, mv);
        const mapRow = (r) => {
          if (r === f) return t;
          if (f < t && r > f && r <= t) return r - 1;
          if (t < f && r >= t && r < f) return r + 1;
          return r;
        };
        const snapSlots = {}, snapNames = {}, snapBeats = {};
        for (let r = lo; r <= hi; r++) {
          snapSlots[r] = {};
          for (const tid of tids) {
            const s = trks[tid] && trks[tid].slots && trks[tid].slots[r];
            if (s && !s.empty) snapSlots[r][tid] = cloneSlotObj(effectiveSlotForSnapshot(s, tid, r));
          }
          snapNames[r] = sceneNames[r];
          snapBeats[r] = S.sceneBeats ? S.sceneBeats[r] : undefined;
        }
        const jobs = [];
        const writtenKeys = new Set();
        const expectedLocal = [];
        for (let i = 0; i < order.length; i++) {
          const dstRow = lo + i, srcRow = order[i];
          const nm = snapNames[srcRow];
          if (nm && !isAutoSceneName(nm)) sceneNames[dstRow] = nm;
          else delete sceneNames[dstRow];
          if (S.sceneBeats) {
            if (snapBeats[srcRow] != null) S.sceneBeats[dstRow] = snapBeats[srcRow];
            else delete S.sceneBeats[dstRow];
          }
          for (const tid of tids) {
            const want = snapSlots[srcRow][tid] || null;
            const had = snapSlots[dstRow][tid] || null;
            if (want) {
              const mappedWant = cloneSlotObj(want, mapRow);
              const spec = slotSourceSpec(want, mapRow, tid, srcRow);
              if (spec) { jobs.push({ tid, slot: dstRow, src: spec }); localSetEngineSlot(tid, dstRow, mappedWant); expectedLocal.push({ tid, slot: dstRow, obj: mappedWant }); writtenKeys.add(tid + ':' + dstRow); }
            } else if (had) {
              jobs.push({ tid, slot: dstRow, src: { clear: true } });
              localSetEngineSlot(tid, dstRow, null);
              expectedLocal.push({ tid, slot: dstRow, obj: null });
              writtenKeys.add(tid + ':' + dstRow);
            }
          }
        }
        if (tok && tok.markMetaTouch) { tok.markMetaTouch('sceneNames'); if (S.sceneBeats) tok.markMetaTouch('sceneBeats'); }
        remapSetRowKeys(deactivatedSlots, mapRow);
        remapSetRowKeys(noStopSlots, mapRow);
        remapSourcesRowKeys(mapRow);
        await runSlotBatch(jobs, tok);
        assertEditAlive(tok);
        applyExpectedLocalSlots(expectedLocal);
        await remapAllJumpTargets(mapRow, writtenKeys, tok);
        assertEditAlive(tok);
        await persistSceneNamesRange(lo, hi, tok);
        assertEditAlive(tok);
        if (HX.launch && typeof HX.launch._remapSceneRows === 'function') { HX.launch._remapSceneRows(mapRow); if (tok && tok.markMetaTouch) tok.markMetaTouch('launchMaps'); }
        applyExpectedLocalSlots(expectedLocal);
        saveGridState();
        const afterSnap = captureEngineGridSnapshot();
        const mapReoUndo = (r) => (r === t ? f : (t < f && r > t && r <= f) ? r - 1 : (f < t && r >= f && r < t) ? r + 1 : r);
        pushGridUndo('Reorder Scene ' + (f + 1) + ' → ' + (t + 1), (utok) => restoreEngineGridSnapshot(beforeSnap, mapReoUndo, utok), (utok) => restoreEngineGridSnapshot(afterSnap, mapRow, utok));
        focusKey = 'scene:' + t;
        if (C() && C().kick) C().kick();
        render();
        HX.toast && HX.toast('Moved scene to row ' + (t + 1), 1800);
        return true;
      } catch (err) {
        if (err && err._hxEditTimedOut) return false;
        throw err;
      } finally {
        if (!tok || !tok.timedOut) {
          sceneOpBusy = false;
          if (HX.launch && typeof HX.launch._setSceneOpBusy === 'function') HX.launch._setSceneOpBusy(false);
        }
      }
    }, { structural: true });
  };
  HX.reorderScene._handlesSceneRemap = true;
  function findWaitingStopSlot(tr, excludeIdx) {
    if (!tr || !tr.slots) return null;
    if (tr.playingSlot >= 0 && tr.playingSlot !== excludeIdx) {
      const ps = tr.slots[tr.playingSlot];
      if (ps && !ps.empty && ps.state === 'waiting_to_stop') return { slot: tr.playingSlot, obj: ps };
    }
    for (const rk in tr.slots) {
      const r = +rk;
      if (r === excludeIdx) continue;
      const ps = tr.slots[rk];
      if (ps && !ps.empty && ps.state === 'waiting_to_stop') return { slot: r, obj: ps };
    }
    return null;
  }
  function sceneQueueState(idx) {
    let queued = 0, switching = 0;
    if (!engine) {
      for (const tid in S.launched) {
        if (S.launched[tid] && S.launched[tid].scene === idx && S.launched[tid].queued) queued += 1;
      }
      return { queued, switching: 0 };
    }
    const trks = (C() && C().tracks) || {};
    for (const tid in trks) {
      const tr = trks[tid];
      const s = tr && tr.slots && tr.slots[idx];
      if (s && !s.empty && isSlotQueuedState(s)) {
        queued += 1;
        if (tr.playingSlot >= 0 && tr.playingSlot !== idx) switching += 1;
      } else if ((!s || s.empty) && findWaitingStopSlot(tr, idx)) {
        queued += 1;
        switching += 1;
      }
    }
    return { queued, switching };
  }
  HX.cancelSceneLaunch = async function (idx) {
    const sName = sceneNames[idx] || (S.scenes && S.scenes[idx] && S.scenes[idx].name) || ('Scene ' + (idx + 1));
    if (!engine) {
      let cancelled = 0;
      for (const tid in S.launched) {
        if (S.launched[tid] && S.launched[tid].scene === idx && S.launched[tid].queued) {
          delete S.launched[tid];
          cancelled += 1;
        }
      }
      if (HX.emit) HX.emit('launch');
      HX.toast && HX.toast(cancelled ? ('Cancelled queued launch of ' + sName) : (sName + ' is not queued'), 2200);
      return cancelled > 0;
    }
    return enqueueCueEdit(async (tok) => {
      const hasSceneCancel = !!(HX.mcp && HX.mcp.has && HX.mcp.has('scene_cancel'));
      const hasCueCancel = !!(HX.mcp && HX.mcp.has && HX.mcp.has('cue_cancel'));
      const waitStopTrackIds = new Set();
      if (hasSceneCancel) {
        touchEdit(tok);
        try { await HX.mcp.call('scene_cancel', { scene: idx }); } catch (_) {}
        touchEdit(tok);
      } else {
        const trks = (C() && C().tracks) || {};
        const targets = [];
        for (const tid in trks) {
          const tr = trks[tid];
          const s = tr && tr.slots && tr.slots[idx];
          if (s && !s.empty && isSlotQueuedState(s)) {
            const otherRunning = tr.playingSlot >= 0 && tr.playingSlot !== idx;
            targets.push({ tid, kind: 'start', otherRunning, playingSlot: tr.playingSlot, slot: s });
          } else if (!s || s.empty) {
            const ws = findWaitingStopSlot(tr, idx);
            if (ws) {
              waitStopTrackIds.add(tid);
              targets.push({ tid, kind: 'stop', otherRunning: true, playingSlot: ws.slot, slot: ws.obj });
            }
          }
        }
        if (!targets.length) {
          HX.toast && HX.toast(sName + ' is not queued', 2200);
          return false;
        }
        for (let i = 0; i < targets.length; i++) {
          touchEdit(tok);
          const item = targets[i];
          if (hasCueCancel) {
            try { await HX.mcp.call('cue_cancel', { track_id: item.tid, slot: item.kind === 'stop' ? item.playingSlot : idx }); } catch (_) {}
          } else if (item.kind === 'stop' && item.playingSlot >= 0 && HX.mcp && HX.mcp.has && HX.mcp.has('cue_launch')) {
            /* Empty slot in target scene caused waiting_to_stop: re-launch currently playing slot so it stays running */
            try { await HX.mcp.call('cue_launch', { track_id: item.tid, slot: item.playingSlot }); } catch (_) {}
          } else if (item.otherRunning && item.playingSlot >= 0 && HX.mcp && HX.mcp.has && HX.mcp.has('cue_launch')) {
            /* Attempt to re-launch the currently playing slot so it wins over the pending switch */
            try { await HX.mcp.call('cue_launch', { track_id: item.tid, slot: item.playingSlot }); } catch (_) {}
          } else if (!item.otherRunning && HX.mcp && HX.mcp.has && HX.mcp.has('cue_stop')) {
            try { await HX.mcp.call('cue_stop', { track_id: item.tid, now: true }); } catch (_) {}
          }
          touchEdit(tok);
        }
      }
      /* Verify via fresh cue_list read-back — NEVER toast "Cancelled" unless engine confirms zero slots remain queued or waiting_to_stop */
      let stillQueued = 0;
      let verifiedByEngine = false;
      if (HX.mcp && HX.mcp.has && HX.mcp.has('cue_list')) {
        try {
          touchEdit(tok);
          const fresh = await HX.mcp.call('cue_list', {}, { quiet: true });
          touchEdit(tok);
          if (fresh && Array.isArray(fresh.tracks)) {
            verifiedByEngine = true;
            for (let ti = 0; ti < fresh.tracks.length; ti++) {
              const ft = fresh.tracks[ti];
              const fSlots = (ft && Array.isArray(ft.slots)) ? ft.slots : [];
              const fs = fSlots.find((x) => x && x.slot === idx);
              if (fs && !fs.empty && isSlotQueuedState(fs)) {
                stillQueued += 1;
              } else if (!fs || fs.empty) {
                const stillWaitStop = fSlots.some((x) => x && !x.empty && x.slot !== idx && (x.state === 'waiting_to_stop' || x.state === 'waiting_to_switch'));
                if (stillWaitStop && (waitStopTrackIds.size === 0 || waitStopTrackIds.has(ft.trackId))) stillQueued += 1;
              }
            }
          }
        } catch (err) { if (err && err._hxEditTimedOut) return false; }
      }
      assertEditAlive(tok);
      if (C() && C().kick) C().kick();
      if (verifiedByEngine && stillQueued > 0) {
        if (!hasSceneCancel && !hasCueCancel) engineCannotCancelSwitch = true;
        syncLaunch();
        HX.toast && HX.toast('Engine cannot cancel queued launch of ' + sName + ' on this version', 3200);
        return false;
      }
      const trks = (C() && C().tracks) || {};
      for (const tid in trks) {
        const s = trks[tid] && trks[tid].slots && trks[tid].slots[idx];
        if (s && isSlotQueuedState(s)) {
          s.queued = false;
          if (s.state === 'waiting_to_start') s.state = 'stopped';
        } else if (!s || s.empty) {
          const ws = findWaitingStopSlot(trks[tid], idx);
          if (ws && ws.obj) ws.obj.state = 'running';
        }
      }
      syncLaunch();
      HX.toast && HX.toast('Cancelled queued launch of ' + sName, 2200);
      return true;
    }, { skipPreRefresh: true });
  };
  async function applyDeactivateKeys(keys, nextDeact, tok) {
    for (let ki = 0; ki < keys.length; ki++) {
      assertEditAlive(tok);
      const k = keys[ki];
      const i = k.lastIndexOf(':');
      const tid = k.slice(0, i), row = +k.slice(i + 1);
      if (nextDeact) deactivatedSlots.add(k);
      else deactivatedSlots.delete(k);
      if (slotEls[k]) slotEls[k].classList.toggle('deactivated', nextDeact);
      if (engine) {
        const s = C().slot(tid, row);
        if (s && !s.empty) {
          if (HX.cueSetProps) { touchEdit(tok); await HX.cueSetProps(tid, row, { cue_isolated: nextDeact }); }
          touchEdit(tok);
          if (nextDeact && isSlotPlayingState(s.state) && HX.stopTrackClip) { touchEdit(tok); await HX.stopTrackClip(tid); }
          touchEdit(tok);
        }
      } else {
        const allTracks = (S.session && S.session.tracks) || [];
        const ti = allTracks.findIndex((t) => t && t.id === tid);
        const sc = S.scenes && S.scenes[row];
        if (sc && sc.slots && sc.slots[ti]) sc.slots[ti].deactivated = nextDeact;
        if (nextDeact && S.launched && S.launched[tid] && S.launched[tid].scene === row && HX.stopTrackClip) HX.stopTrackClip(tid);
      }
    }
    assertEditAlive(tok);
    saveGridState();
    syncLaunch();
  }
  HX.toggleDeactivateSelectedSlots = async function () {
    const keys = [];
    if (selectedSlots.size > 0) {
      selectedSlots.forEach((k) => {
        const el = slotEls[k];
        if (el && el.classList.contains('clip') && !el.classList.contains('group-slot')) keys.push(k);
      });
    }
    if (!keys.length && S.ui && typeof S.ui.clipId === 'string' && S.ui.clipId.startsWith('cue:')) {
      const k = S.ui.clipId.slice(4);
      const el = slotEls[k];
      if (el && el.classList.contains('clip') && !el.classList.contains('group-slot')) keys.push(k);
    }
    if (!keys.length && focusKey && slotEls[focusKey] && slotEls[focusKey].classList.contains('clip') && !slotEls[focusKey].classList.contains('group-slot')) {
      keys.push(focusKey);
    }
    if (!keys.length) {
      /* No clip slot selected: toggle track mute on selected track (Ableton Live 0 key) */
      const t = S.ui && S.ui.trackId ? HX.track(S.ui.trackId) : null;
      if (t && !t.isMaster && HX.edit) {
        HX.edit({ trackId: t.id, param: 'mute' }, !t.mute, (t.mute ? 'Activate ' : 'Deactivate ') + t.name);
        return true;
      }
      return false;
    }
    const prevStates = keys.map((k) => ({ k, was: deactivatedSlots.has(k) }));
    const allDeact = keys.every((k) => deactivatedSlots.has(k));
    const nextDeact = !allDeact;
    const ok = await enqueueCueEdit((tok) => applyDeactivateKeys(keys, nextDeact, tok));
    if (ok === false) return false;
    pushGridUndo((nextDeact ? 'Deactivate ' : 'Activate ') + keys.length + ' clip' + (keys.length === 1 ? '' : 's'),
      async (tok) => {
        for (const it of prevStates) await applyDeactivateKeys([it.k], it.was, tok);
      },
      (tok) => applyDeactivateKeys(keys, nextDeact, tok));
    HX.toast && HX.toast((nextDeact ? 'Deactivated ' : 'Activated ') + keys.length + ' clip' + (keys.length === 1 ? '' : 's'), 2000);
    return true;
  };

  function editSceneName(scnEl, idx, currentName) {
    if (scnEl.classList.contains('editing')) return;
    scnEl.classList.add('editing');
    const prevPos = scnEl.style ? scnEl.style.position : '';
    const compPos = typeof getComputedStyle === 'function' ? getComputedStyle(scnEl).position : '';
    const setRel = !!(scnEl.style && (!compPos || compPos === 'static'));
    if (setRel) scnEl.style.position = 'relative';
    const inp = h('input.scene-edit', {
      type: 'text', value: currentName, 'aria-label': 'Edit scene ' + (idx + 1) + ' name',
      style: {
        position: 'absolute',
        left: '4px',
        right: '4px',
        top: '2px',
        bottom: '2px',
        width: 'calc(100% - 8px)',
        height: 'calc(100% - 4px)',
        boxSizing: 'border-box',
        zIndex: '3',
      },
      onclick: (e) => e.stopPropagation(),
      onkeydown: (e) => {
        e.stopPropagation();
        if (e.key === 'Enter') { e.preventDefault(); finish(true); }
        else if (e.key === 'Escape') { e.preventDefault(); finish(false); }
      },
      onblur: () => finish(true),
    });
    let done = false;
    const finish = (commit) => {
      if (done) return;
      done = true;
      const val = inp.value;
      scnEl.classList.remove('editing');
      if (setRel && scnEl.style) scnEl.style.position = prevPos;
      inp.remove();
      if (commit && val.trim() && val.trim() !== currentName) HX.renameScene(idx, val);
    };
    scnEl.append(inp);
    if (inp.focus) inp.focus();
    if (inp.select) inp.select();
  }

  HX.mountSession = function () {
    wrapCueSetClipSourceTracker();
    loadGridState();
    root = HX.$('#viewSession');
    root.innerHTML = '';
    grid = h('div.sg.sg-grid');
    mix = h('div.sg-mix');
    strip = h('div.cue-strip');
    propsPanel = h('div.cue-props', { role: 'region', 'aria-label': 'Selected cue slot settings' });
    propsPanel.hidden = true;
    let mixResizer = null, bottomTabsBar = null;
    const mixBounds = () => {
      const sc = HX.getUiScaleValue ? HX.getUiScaleValue() : 1;
      const djHost = inDjHost();
      const sesH = (root && root.clientHeight) || 0;
      const sesW = (root && root.clientWidth) || (typeof window !== 'undefined' && Number(window.innerWidth)) || 0;
      const isPhone = sesW > 0 && sesW <= 600;
      if (djHost) {
        const minH = 48;
        const maxH = sesH > 0 ? Math.max(56, Math.min(260, Math.floor(sesH - 110))) : 140;
        return [minH, Math.max(minH, maxH)];
      }
      const barH = (sgBar && sgBar.offsetHeight) || (isPhone ? 26 : 30);
      const stripH = (strip && !strip.hidden && strip.offsetHeight) || 0;
      const resizerH = (mixResizer && !mixResizer.hidden && mixResizer.offsetHeight) || 4;
      const tabsH = (bottomTabsBar && !bottomTabsBar.hidden && bottomTabsBar.offsetHeight) || (isPhone ? 23 : 26);
      const compactH = sesH > 0 && sesH <= 340;
      const minScenesH = isPhone ? 108 : compactH ? 112 : 120;
      const csMin = (typeof getComputedStyle === 'function' && scrollBox)
        ? (parseFloat(getComputedStyle(scrollBox).minHeight) || 0)
        : 0;
      const effMinScenes = Math.max(minScenesH, Math.ceil(csMin));
      const minH = isPhone ? 42 : compactH ? 46 : Math.round(96 * Math.min(1.2, Math.max(0.95, sc)));
      if (sesH <= 0) return [minH, isPhone ? 56 : 420];
      const avail = Math.floor(sesH - barH - stripH - resizerH - tabsH - effMinScenes);
      const cap = isPhone ? Math.min(88, avail) : avail;
      const effMin = Math.min(minH, Math.max(40, cap));
      const maxH = Math.max(effMin, cap);
      return [effMin, maxH];
    };
    const applyMixHeight = (rawH, save) => {
      if (!root || !root.style || !root.style.setProperty) return null;
      const [minH, maxH] = mixBounds();
      const nextH = HX.clamp(Math.round(rawH), minH, maxH);
      root.style.setProperty('--sg-mix-h', nextH + 'px');
      if (save && HX.prefs) HX.prefs.set('sesMixH', nextH);
      return nextH;
    };
    const syncResponsiveClasses = () => {
      if (!root || !root.classList) return;
      const sesH = (root.clientHeight || (root.getBoundingClientRect ? root.getBoundingClientRect().height : 0) || 0);
      const sesW = (root.clientWidth || (root.getBoundingClientRect ? root.getBoundingClientRect().width : 0) || 0);
      root.classList.toggle('sg-compact-h', !inDjHost() && sesH > 0 && sesH <= 340);
      root.classList.toggle('sg-narrow-w', !inDjHost() && sesW > 0 && sesW <= 640);
    };
    const reclampMixHeight = () => {
      syncResponsiveClasses();
      if (!root || !root.style || !mix || root.classList.contains('sg-hide-mix')) return;
      const djHost = inDjHost();
      const saved = HX.prefs ? HX.prefs.get('sesMixH', null) : null;
      const curProp = root.style.getPropertyValue ? parseFloat(root.style.getPropertyValue('--sg-mix-h')) : NaN;
      if (djHost) {
        if (Number.isFinite(curProp) && curProp > 0) applyMixHeight(curProp, false);
        else if (root.style.removeProperty) root.style.removeProperty('--sg-mix-h');
        return;
      }
      if (saved != null && Number.isFinite(Number(saved)) && Number(saved) > 0) {
        applyMixHeight(Number(saved), false);
        return;
      }
      /* No saved user height: clear inline override first so CSS media rules apply, then clamp only if taller than maxH */
      if (root.style.removeProperty) root.style.removeProperty('--sg-mix-h');
      const [, maxH] = mixBounds();
      const curH = mix.getBoundingClientRect ? (mix.getBoundingClientRect().height || 0) : 0;
      if (curH > maxH) applyMixHeight(maxH, false);
    };
    const syncMixScrollbar = () => {
      if (!mix || !scrollBox || !mix.style) return;
      const sbW = Math.max(0, (scrollBox.offsetWidth || 0) - (scrollBox.clientWidth || 0));
      mix.style.paddingRight = sbW > 0 ? sbW + 'px' : '';
    };
    const savedMixH = HX.prefs ? HX.prefs.get('sesMixH', null) : null;
    if (savedMixH && savedMixH >= 72 && savedMixH <= 260 && !inDjHost()) {
      applyMixHeight(savedMixH, false);
    }
    /* plain keys stay in the panel (Space, Enter and the arrows answer its controls, not the transport); Escape and
       the app's ⌘ / Ctrl shortcuts (save, views, assistant) still reach the page */
    propsPanel.addEventListener('keydown', (e) => { if (e.key !== 'Escape' && !e.metaKey && !e.ctrlKey) e.stopPropagation(); });
    grid.setAttribute('role', 'grid');
    grid.setAttribute('aria-label', 'Clip slots: arrow keys move, Enter or Space launches, Delete clears');
    grid.addEventListener('keydown', slotKey);
    grid.addEventListener('focusin', (e) => { const el = e.target.closest && e.target.closest('.cell-k'); if (el && el.dataset.key) { focusKey = el.dataset.key; rove(); } });
    if (typeof MutationObserver === 'function') {
      try {
        const gridBtnObs = new MutationObserver((muts) => {
          for (let i = 0; i < muts.length; i++) {
            const added = muts[i].addedNodes;
            if (!added || !added.length) continue;
            for (let j = 0; j < added.length; j++) {
              const nd = added[j];
              if (!nd || !nd.parentNode) continue;
              if (String(nd.tagName || '').toUpperCase() === 'BUTTON' && nd.parentNode.classList && nd.parentNode.classList.contains('cell-k')) {
                if (nd.tabIndex !== -1) { nd.tabIndex = -1; if (nd.setAttribute) nd.setAttribute('tabindex', '-1'); }
              }
            }
          }
        });
        gridBtnObs.observe(grid, { childList: true, subtree: true });
      } catch (_) {}
    }
    qbarEl = HX.launch && HX.launch.mountGlobalBar ? HX.launch.mountGlobalBar() : null;
    const MIN_SES_COL_W = 64;
    const savedColW = HX.prefs ? HX.prefs.get('sesColW', null) : null;
    fixedColW = !!(savedColW && savedColW >= MIN_SES_COL_W && savedColW <= 320);
    colMinW = fixedColW ? Math.max(MIN_SES_COL_W, Math.round(savedColW)) : COL;
    if (root.style && root.style.setProperty) root.style.setProperty('--sg-col-w', colMinW + 'px');
    root.classList.toggle('fixed-w', fixedColW);
    const fmtSesScale = (px) => Math.round((px / 140) * 100) + '%';
    const sesWidthVal = h('span.hx-width-val', null, fmtSesScale(colMinW));
    const fitTrackWidth = () => {
      const tracks = engine ? C().columns() : S.session.tracks;
      const n = Math.max(1, ((tracks && tracks.length) || 0) + sessionReturns().length);
      const avail = (scrollBox && scrollBox.clientWidth) || (root && root.clientWidth) || 0;
      const scnW = sceneColWidth();
      if (root && root.style && root.style.setProperty) root.style.setProperty('--sg-scn-w', scnW + 'px');
      if (avail <= scnW + MIN_SES_COL_W) return MIN_SES_COL_W;
      return Math.max(MIN_SES_COL_W, Math.min(220, Math.floor((avail - scnW) / n)));
    };
    const syncFitSlider = () => {
      if (root && root.style && root.style.setProperty) root.style.setProperty('--sg-scn-w', sceneColWidth() + 'px');
      if (fixedColW) {
        const tracks = engine ? C().columns() : S.session.tracks;
        if (grid && tracks) grid.style.gridTemplateColumns = colTemplate(tracks.length + sessionReturns().length);
        return;
      }
      const fw = fitTrackWidth();
      colMinW = fw;
      if (root.style && root.style.setProperty) root.style.setProperty('--sg-col-w', fw + 'px');
      const tracks = engine ? C().columns() : S.session.tracks;
      if (grid && tracks) grid.style.gridTemplateColumns = colTemplate(tracks.length + sessionReturns().length);
      sesWidthSlider.value = String(fw);
      sesWidthVal.textContent = fmtSesScale(fw);
    };
    const applyColW = (w, save, useFixed) => {
      fixedColW = !!useFixed;
      colMinW = fixedColW
        ? Math.max(MIN_SES_COL_W, Math.min(320, Math.round(w) || COL))
        : fitTrackWidth();
      root.classList.toggle('fixed-w', fixedColW);
      if (root.style && root.style.setProperty) {
        root.style.setProperty('--sg-col-w', colMinW + 'px');
        root.style.setProperty('--sg-scn-w', sceneColWidth() + 'px');
      }
      const tracks = engine ? C().columns() : S.session.tracks;
      if (grid && tracks) grid.style.gridTemplateColumns = colTemplate(tracks.length + sessionReturns().length);
      sesWidthSlider.value = String(colMinW);
      sesWidthVal.textContent = fmtSesScale(colMinW);
      syncMixScrollbar();
      if (save && HX.prefs) HX.prefs.set('sesColW', fixedColW ? colMinW : null);
    };
    const resetSesWidth = () => { applyColW(fitTrackWidth(), false, false); if (HX.prefs) HX.prefs.set('sesColW', null); };
    const fitSceneRows = () => {
      if (!grid || !scrollBox || !scrollBox.clientHeight) return;
      const availH = scrollBox.clientHeight;
      if (availH < 40) return;
      const djHost = inDjHost();
      const sesW = (root && root.clientWidth) || (typeof window !== 'undefined' && Number(window.innerWidth)) || 0;
      const sesH = (root && root.clientHeight) || 0;
      const isPhone = sesW > 0 && sesW <= 600;
      const compactH = sesH > 0 && sesH <= 320;
      const sc = HX.getUiScaleValue ? HX.getUiScaleValue() : 1;
      const hdrEl = grid.querySelector && grid.querySelector('.col-h');
      const stpEl = grid.querySelector && grid.querySelector('.stoprow');
      const hdrH = (hdrEl && hdrEl.offsetHeight) || (djHost ? 20 : isPhone || compactH ? 22 : 24);
      const stpH = (stpEl && stpEl.offsetHeight) || (djHost ? 18 : isPhone || compactH ? 20 : 22);
      const domScenes = grid.querySelectorAll ? grid.querySelectorAll('.scene').length : 0;
      const fallbackScenes = engine ? Math.max(djHost ? 4 : 1, (C() && C().rows) || 1) : Math.max(djHost ? 4 : 1, (S.scenes && S.scenes.length) || 1);
      const sceneCount = Math.max(djHost ? 4 : 1, domScenes || fallbackScenes);
      const gaps = sceneCount + 1;
      const minRowH = djHost ? 20 : (isPhone || compactH) ? 22 : Math.round(24 * Math.min(1.35, Math.max(0.95, sc)));
      const maxRowH = djHost ? 68 : isPhone ? 44 : 140;
      const rawRowH = Math.floor((availH - hdrH - stpH - gaps - 2) / sceneCount);
      const effMinRowH = sceneCount <= 8 ? Math.min(minRowH, Math.max(18, rawRowH)) : minRowH;
      let rowH = HX.clamp(rawRowH, effMinRowH, maxRowH);
      /* Wave 39: when the scenes don't all fit, show whole rows only — no sliver of a cut-off scene peeking
         above the pinned stop row. Rows grow by a fraction of a pixel so N rows exactly fill the view. */
      if (!djHost && rawRowH < effMinRowH) {
        const gcs = typeof getComputedStyle === 'function' ? getComputedStyle(grid) : null;
        const rg = (gcs && parseFloat(gcs.rowGap)) || 0;
        const body = availH - hdrH - stpH;
        const vis = Math.max(1, Math.floor((body + rg) / (rowH + rg)));
        const snapped = Math.floor(((body + rg) / vis - rg) * 100) / 100;
        if (snapped >= rowH && snapped <= maxRowH) rowH = snapped;
      }
      if (grid.style && grid.style.setProperty) {
        grid.style.setProperty('--sg-row-h', rowH + 'px');
        grid.style.gridTemplateRows = hdrH + 'px repeat(' + sceneCount + ', ' + rowH + 'px) ' + stpH + 'px';
      }
      if (djHost && scrollBox.scrollTop > 0) scrollBox.scrollTop = 0;
      syncMixScrollbar();
    };
    HX.fitSession = function (opts) {
      const auto = !!(opts && opts.auto);
      reclampMixHeight();
      if (!auto || !fixedColW) resetSesWidth();
      else syncFitSlider();
      fitSceneRows();
      syncMixScrollbar();
      if (sgBar && sgBar._hxOverflow && typeof sgBar._hxOverflow.reflow === 'function') sgBar._hxOverflow.reflow(true);
    };
    const sesWidthSlider = h('input.hx-width-slider#sesWidthSlider', {
      type: 'range', min: String(MIN_SES_COL_W), max: '320', step: '2', value: String(colMinW),
      'aria-label': 'Session track width',
      title: 'Drag to narrow or widen Session track columns (64px–320px) · double-click or click Fit to fill window',
      'data-info': 'Narrow or widen Session View columns (84px–320px) · double-click or click Fit to fill window',
      oninput: (e) => applyColW(parseInt(e.target.value, 10), true, true),
      ondblclick: () => HX.fitSession(),
    });
    const sesWidthFitBtn = h('button.hx-width-fit#sesWidthFitBtn', {
      type: 'button',
      'aria-label': 'Fit all Session tracks and scenes to window',
      'data-info': 'Fit all Session track columns and scene rows cleanly into view',
      onclick: (e) => { e.preventDefault(); e.stopPropagation(); HX.fitSession(); },
    }, 'Fit');
    let showSesMix = HX.prefs ? HX.prefs.get('sesShowMix', true) !== false : true;
    let showSesKnobs = HX.prefs ? HX.prefs.get('sesShowKnobs', true) !== false : true;
    let showSesRegions = HX.prefs ? HX.prefs.get('sesShowRegions', false) === true : false;
    root.classList.toggle('sg-hide-mix', !showSesMix);
    root.classList.toggle('sg-hide-knobs', !showSesKnobs);
    root.dataset.showRegions = showSesRegions ? '1' : '0';
    const sesMixBtn = h('button.btn.ghost.sg-bar-btn.mx-sec-btn' + (showSesMix ? '.on' : ''), {
      type: 'button', 'aria-pressed': String(showSesMix),
      title: 'Show or hide the bottom Session mixer strip',
      'data-info': 'Show/hide the Session View bottom mixer strip',
      onclick: () => {
        showSesMix = !showSesMix;
        root.classList.toggle('sg-hide-mix', !showSesMix);
        sesMixBtn.classList.toggle('on', showSesMix); sesMixBtn.setAttribute('aria-pressed', String(showSesMix));
        HX.prefs && HX.prefs.set('sesShowMix', showSesMix);
      },
    }, 'Mixer');
    const sesKnobsBtn = h('button.btn.ghost.sg-bar-btn.mx-sec-btn' + (showSesKnobs ? '.on' : ''), {
      type: 'button', 'aria-pressed': String(showSesKnobs),
      title: 'Show or hide Reverb / Delay / Pan knobs in Session mixer',
      'data-info': 'Show/hide Rev / Dly / Pan knobs in the Session footer',
      onclick: () => {
        showSesKnobs = !showSesKnobs;
        root.classList.toggle('sg-hide-knobs', !showSesKnobs);
        sesKnobsBtn.classList.toggle('on', showSesKnobs); sesKnobsBtn.setAttribute('aria-pressed', String(showSesKnobs));
        HX.prefs && HX.prefs.set('sesShowKnobs', showSesKnobs);
      },
    }, 'Sends');
    const sesRegionsBtn = h('button.btn.ghost.sg-bar-btn.mx-sec-btn' + (showSesRegions ? '.on' : ''), {
      type: 'button', 'aria-pressed': String(showSesRegions),
      title: 'Show or hide the track Regions tray (off by default so mini-faders expand cleanly)',
      'data-info': 'Show/hide the selected track Regions tray in Session View',
      onclick: () => {
        showSesRegions = !showSesRegions;
        root.dataset.showRegions = showSesRegions ? '1' : '0';
        sesRegionsBtn.classList.toggle('on', showSesRegions);
        sesRegionsBtn.setAttribute('aria-pressed', String(showSesRegions));
        HX.prefs && HX.prefs.set('sesShowRegions', showSesRegions);
        if (strip) strip.hidden = !engine || inDjHost() || !showSesRegions;
        reclampMixHeight();
        renderStrip();
      },
    }, 'Regions');
    const sesClearSolo = h('button.btn.ghost.sg-bar-btn.mx-solo-clr#sesClearSolo', {
      type: 'button', title: 'Clear all soloed tracks', 'data-info': 'Clear Solo on all channels',
      onclick: () => HX.clearAllSolos && HX.clearAllSolos(),
    }, 'Clear Solo');
    const sesUnmuteAll = h('button.btn.ghost.sg-bar-btn.mx-mute-clr#sesUnmuteAll', {
      type: 'button', title: 'Unmute all muted tracks', 'data-info': 'Unmute all muted channels',
      onclick: () => HX.unmuteAll && HX.unmuteAll(),
    }, 'Unmute All');
    const sesAddTrkBtn = h('button.btn.ghost.sg-bar-btn', {
      type: 'button', title: 'Add a new track column', 'data-info': 'Insert a new Audio track column',
      onclick: () => HX.addTrack && HX.addTrack('audio'),
    }, '+ Track');
    const captureSceneBtn = h('button.btn.ghost.sg-bar-btn', {
      type: 'button', title: 'Capture currently playing clips into a new scene row',
      'data-info': 'Capture and Insert Scene from currently playing clips',
      onclick: () => Promise.resolve(HX.captureAndInsertScene()).catch(() => {}),
    }, 'Capture Scene');
    const addSceneBtn = h('button.btn.ghost.sg-bar-btn', {
      type: 'button', 'data-info': 'Insert a new empty scene row below the selection',
      onclick: () => Promise.resolve(HX.insertScene()).catch(() => {}),
    }, '+ Scene');
    function bestClipForSection(clips, sec) {
      if (!Array.isArray(clips) || !clips.length || !sec) return null;
      const sStart = Number(sec.start) || 0;
      const sEnd = Number(sec.end != null ? sec.end : (sStart + (Number(sec.len) || 16)));
      const minOv = Math.min(0.5, Math.max(0.05, (sEnd - sStart) * 0.05));
      let best = null, bestOv = 0;
      for (let i = 0; i < clips.length; i++) {
        const c = clips[i];
        if (!c || c.muted) continue;
        const cStart = Number(c.start) || 0;
        const cEnd = cStart + Math.max(0.25, Number(c.len) || 4);
        const ov = Math.min(cEnd, sEnd) - Math.max(cStart, sStart);
        if (ov >= minOv && ov > bestOv) { best = c; bestOv = ov; }
      }
      if (best) return best;
      for (let i = 0; i < clips.length; i++) {
        const c = clips[i];
        if (!c) continue;
        const cStart = Number(c.start) || 0;
        const cEnd = cStart + Math.max(0.25, Number(c.len) || 4);
        const ov = Math.min(cEnd, sEnd) - Math.max(cStart, sStart);
        if (ov >= minOv && ov > bestOv) { best = c; bestOv = ov; }
      }
      return best;
    }
    function clipSectionHint(name) {
      const s = String(name || '').trim().toLowerCase();
      if (!s) return null;
      if (/\bpre[\s_-]*chor(?:us)?\b|\bpre[\s_-]*drop\b|\bbuild(?:[\s_-]*up)?\b|\briser\b/.test(s)) return 'Pre-Chorus';
      if (/\bpost[\s_-]*chor(?:us)?\b|\bpost[\s_-]*drop\b/.test(s)) return 'Post-Chorus';
      if (/\bchor(?:us)?\b|\bhook\b|\bdrop\b|\brefrain\b/.test(s)) return 'Chorus';
      if (/\bintro\b/.test(s)) return 'Intro';
      if (/\boutro\b|\bending\b/.test(s)) return 'Outro';
      if (/\bbridge\b|\bbreak(?:down)?\b|\bmiddle\s*8\b|\binterlude\b|\bsolo\b/.test(s)) return 'Bridge';
      if (/\bverse\b|\bv[1-9]\b/.test(s)) return 'Verse';
      return null;
    }
    function normClipKey(name) {
      return String(name || '').trim().toLowerCase().replace(/\s+/g, ' ');
    }
    function autoDetectSongSections(session, maxRows) {
      if (!session || !Array.isArray(session.tracks)) return [];
      const cap = Math.max(2, Math.min(16, Number(maxRows) || 16));
      const allWithClips = session.tracks.filter((t) => t && !t.isMaster && !t.isReturn && Array.isArray(t.clips) && t.clips.length > 0);
      if (!allWithClips.length) return [];
      const unmutedTracks = allWithClips.filter((t) => !t.mute);
      const tracks = unmutedTracks.length ? unmutedTracks : allWithClips;
      let minStart = Infinity, maxEnd = 0;
      tracks.forEach((t) => t.clips.forEach((c) => {
        if (!c || c.muted) return;
        const st = Number(c.start) || 0;
        const en = st + Math.max(0.25, Number(c.len) || 4);
        if (st < minStart) minStart = st;
        if (en > maxEnd) maxEnd = en;
      }));
      if (!Number.isFinite(minStart) || maxEnd <= minStart) {
        tracks.forEach((t) => t.clips.forEach((c) => {
          if (!c) return;
          const st = Number(c.start) || 0;
          const en = st + Math.max(0.25, Number(c.len) || 4);
          if (st < minStart) minStart = st;
          if (en > maxEnd) maxEnd = en;
        }));
      }
      if (!Number.isFinite(minStart) || maxEnd <= minStart) return [];
      const totalBeats = maxEnd - minStart;
      // Separate segmented tracks from full-song single-stem tracks so full-song stems don't hide boundaries
      const segTracks = tracks.filter((t) => {
        const activeClips = t.clips.filter((c) => c && !c.muted);
        const list = activeClips.length ? activeClips : t.clips;
        if (list.length > 1) return true;
        const c = list[0];
        return c && (Number(c.len) || 0) < totalBeats * 0.8;
      });
      const analTracks = segTracks.length ? segTracks : tracks;
      // Measure how many distinct clip names each track uses so tracks that change patterns carry higher weight
      const trackDistinctNames = analTracks.map((t) => {
        const s = new Set();
        (t.clips || []).forEach((c) => { if (c && !c.muted) s.add(normClipKey(c.name || t.name)); });
        return s.size;
      });
      const stepBeats = totalBeats >= 96 ? 16 : 8;
      const gridStart = Math.floor(minStart / stepBeats) * stepBeats;
      const markers = Array.isArray(session.markers) ? session.markers : [];
      const blocks = [];
      for (let b = gridStart; b < maxEnd - 0.5; b += stepBeats) {
        const bEnd = Math.min(maxEnd, b + stepBeats);
        const secWin = { start: b, end: bEnd };
        const activeSet = new Set();
        const clipMap = {};
        let hint = null, hintStarts = false, startsHere = 0;
        for (let m = 0; m < markers.length; m++) {
          const mk = markers[m];
          if (mk && Math.abs((Number(mk.beat ?? mk.pos ?? 0)) - b) <= 1.5) {
            const mh = clipSectionHint(mk.name || mk.label);
            if (mh) { hint = mh; hintStarts = true; break; }
          }
        }
        for (let ti = 0; ti < analTracks.length; ti++) {
          const t = analTracks[ti];
          const best = bestClipForSection(t.clips, secWin);
          if (!best) continue;
          activeSet.add(ti);
          clipMap[ti] = normClipKey(best.name || t.name);
          const cStart = Number(best.start) || 0;
          const isStart = Math.abs(cStart - b) <= 1.5;
          if (isStart) startsHere += 1;
          const hLabel = clipSectionHint(best.name);
          if (hLabel && (!hint || (isStart && !hintStarts))) {
            hint = hLabel;
            if (isStart) hintStarts = true;
          }
        }
        if (activeSet.size > 0) {
          blocks.push({ start: b, end: bEnd, activeSet, clipMap, hint, hintStarts, startsHere, energy: activeSet.size });
        }
      }
      if (!blocks.length) return [];

      function blockSim(a, b) {
        let interW = 0, unionW = 0, sameNameW = 0, sharedNameW = 0;
        const seen = new Set();
        a.activeSet.forEach((k) => {
          seen.add(k);
          const w = trackDistinctNames[k] > 1 ? 2.5 : 1.0;
          if (b.activeSet.has(k)) {
            interW += w;
            const nw = trackDistinctNames[k] > 1 ? 2.5 : 0.25;
            sharedNameW += nw;
            if (a.clipMap[k] && b.clipMap[k] && a.clipMap[k] === b.clipMap[k]) sameNameW += nw;
          }
        });
        b.activeSet.forEach((k) => seen.add(k));
        seen.forEach((k) => { unionW += (trackDistinctNames[k] > 1 ? 2.5 : 1.0); });
        if (!unionW) return 0;
        const jacc = interW / unionW;
        const nameRatio = sharedNameW > 0 ? (sameNameW / sharedNameW) : 0;
        return 0.45 * jacc + 0.55 * nameRatio;
      }
      function clipChangeRatio(a, b) {
        let shared = 0, changed = 0;
        a.activeSet.forEach((k) => {
          if (b.activeSet.has(k)) {
            const w = trackDistinctNames[k] > 1 ? 2.5 : 0.5;
            shared += w;
            if (a.clipMap[k] !== b.clipMap[k]) changed += w;
          }
        });
        return shared ? (changed / shared) : 1;
      }

      // 1. Merge adjacent similar blocks into musical sections
      const maxPhraseBeats = totalBeats >= 384 ? 64 : 32;
      const sections = [];
      for (let i = 0; i < blocks.length; i++) {
        const blk = blocks[i];
        const prev = sections[sections.length - 1];
        if (!prev) {
          sections.push({ start: blk.start, end: blk.end, blocks: [blk], hint: blk.hint, energy: blk.energy });
          continue;
        }
        const lastBlk = prev.blocks[prev.blocks.length - 1];
        const hintConflict = (blk.hint !== prev.hint) && (blk.hint || prev.hint);
        const sim = blockSim(lastBlk, blk);
        const chg = clipChangeRatio(lastBlk, blk);
        const lenAfter = blk.end - prev.start;
        const strongBoundary = blk.startsHere >= Math.max(3, Math.ceil(analTracks.length * 0.35)) && chg >= 0.25;
        const canMerge = !hintConflict && !strongBoundary && sim >= 0.78 && chg < 0.35 && lenAfter <= maxPhraseBeats;
        if (canMerge) {
          prev.end = blk.end;
          prev.blocks.push(blk);
          prev.energy = Math.max(prev.energy, blk.energy);
          if (!prev.hint && blk.hint) prev.hint = blk.hint;
        } else {
          sections.push({ start: blk.start, end: blk.end, blocks: [blk], hint: blk.hint, energy: blk.energy });
        }
      }

      // Compute representative fingerprint for each section
      function summarizeSection(sec) {
        const freq = {};
        const nameVotes = {};
        sec.blocks.forEach((blk) => {
          blk.activeSet.forEach((k) => {
            freq[k] = (freq[k] || 0) + 1;
            const nm = blk.clipMap[k];
            if (nm) {
              if (!nameVotes[k]) nameVotes[k] = {};
              nameVotes[k][nm] = (nameVotes[k][nm] || 0) + 1;
            }
          });
        });
        const activeSet = new Set();
        const clipMap = {};
        const thresh = Math.max(1, Math.ceil(sec.blocks.length * 0.5));
        Object.keys(freq).forEach((k) => {
          if (freq[k] >= thresh) {
            const ki = Number(k);
            activeSet.add(ki);
            const votes = nameVotes[k] || {};
            let bestNm = '', bestCnt = 0;
            Object.keys(votes).forEach((nm) => { if (votes[nm] > bestCnt) { bestNm = nm; bestCnt = votes[nm]; } });
            clipMap[ki] = bestNm;
          }
        });
        sec.activeSet = activeSet;
        sec.clipMap = clipMap;
        sec.energy = sec.blocks.reduce((acc, blk) => acc + blk.energy, 0) / Math.max(1, sec.blocks.length);
      }
      sections.forEach(summarizeSection);

      // 2. If more sections than cap (16), merge the most similar adjacent pair iteratively so the whole song is covered
      while (sections.length > cap) {
        let bestIdx = -1, bestScore = -1;
        for (let i = 0; i < sections.length - 1; i++) {
          const a = sections[i], b = sections[i + 1];
          const conflictPenalty = ((a.hint !== b.hint) && (a.hint || b.hint)) ? -1 : 0;
          const sc = blockSim(a, b) + conflictPenalty;
          if (sc > bestScore) { bestScore = sc; bestIdx = i; }
        }
        if (bestIdx < 0) break;
        const a = sections[bestIdx], b = sections[bestIdx + 1];
        a.end = b.end;
        a.blocks = a.blocks.concat(b.blocks);
        if (!a.hint && b.hint) a.hint = b.hint;
        summarizeSection(a);
        sections.splice(bestIdx + 1, 1);
      }

      // 3. Cluster repeating sections across the entire song (never mix explicit-hint sections with unlabeled ones)
      const clusters = [];
      for (let i = 0; i < sections.length; i++) {
        const sec = sections[i];
        let matched = -1, bestSim = 0;
        for (let ci = 0; ci < clusters.length; ci++) {
          const rep = sections[clusters[ci].members[0]];
          if (sec.hint || rep.hint) {
            if (sec.hint && rep.hint && sec.hint === rep.hint) { matched = ci; bestSim = 1; break; }
            continue;
          }
          const sim = blockSim(rep, sec);
          if (sim >= 0.68 && sim > bestSim) { matched = ci; bestSim = sim; }
        }
        if (matched >= 0) {
          clusters[matched].members.push(i);
          if (!clusters[matched].label && sec.hint) clusters[matched].label = sec.hint;
          sec.cluster = matched;
        } else {
          const cid = clusters.length;
          clusters.push({ id: cid, members: [i], label: sec.hint || null });
          sec.cluster = cid;
        }
      }
      // Compute average energy per cluster
      clusters.forEach((cl) => {
        cl.avgEnergy = cl.members.reduce((acc, idx) => acc + sections[idx].energy, 0) / Math.max(1, cl.members.length);
      });
      const peakEnergy = Math.max(...sections.map((s) => s.energy), 1);

      // 4. Deduplicate repeating clusters into unique loopable scenes named Scene 1, Scene 2, ...
      const picked = clusters.map((cl) => {
        const bestSi = cl.members.reduce((best, idx) => {
          const curLen = sections[idx].end - sections[idx].start;
          const bestLen = sections[best].end - sections[best].start;
          const curClean = (curLen === 16 || curLen === 32) ? 1 : 0;
          const bestClean = (bestLen === 16 || bestLen === 32) ? 1 : 0;
          if (curClean !== bestClean) return curClean > bestClean ? idx : best;
          if (sections[idx].energy !== sections[best].energy) return sections[idx].energy > sections[best].energy ? idx : best;
          return idx < best ? idx : best;
        }, cl.members[0]);
        const sec = sections[bestSi];
        return { start: sec.start, end: sec.end, len: sec.end - sec.start, repeats: cl.members.length, loopable: true };
      });
      picked.sort((a, b) => a.start - b.start);
      return picked.slice(0, cap).map((sec, i) => ({
        name: `Scene ${i + 1}`,
        start: sec.start,
        end: sec.end,
        len: sec.len,
        bars: Math.max(2, Math.round(sec.len / 4)),
        repeats: sec.repeats,
        loopable: true,
      }));
    }
    HX.autoDetectSongSections = autoDetectSongSections;
    HX.bestClipForSection = bestClipForSection;
    HX.createSceneFromRange = async function (startBeat, endBeat, sceneName) {
      const s0 = Math.max(0, Number(startBeat) || 0);
      const s1 = Math.max(s0 + 1, Number(endBeat) || (s0 + 16));
      const lenBeats = Math.max(4, Math.round(s1 - s0));
      const label = String(sceneName || '').trim() || ('Section Bar ' + (HX.barOf ? Math.floor(HX.barOf(s0)) : Math.floor(s0 / 4) + 1));
      const tracks = (S.session && S.session.tracks) || [];
      const secWin = { start: s0, end: s1 };
      const picks = [];
      tracks.forEach((t, ti) => {
        if (!t || t.isMaster || t.isReturn) return;
        const best = bestClipForSection(t.clips, secWin);
        if (best) picks.push({ t, ti, best });
      });

      if (!engine) {
        if (!S.scenes) S.scenes = [];
        const beforeSnap = captureDemoGridSnapshot();
        const ins = S.scenes.length;
        const slots = tracks.map(() => null);
        picks.forEach(({ t, ti, best }) => {
          slots[ti] = {
            name: best.name || t.name || label,
            len: lenBeats,
            regionId: best.id,
            color: best.color || t.color,
            kind: best.kind || t.kind || 'audio',
          };
        });
        S.scenes.push({ name: label, len: lenBeats, slots });
        saveGridState();
        const afterSnap = captureDemoGridSnapshot();
        const mapIns = (r) => (r >= ins ? r + 1 : r);
        const mapUndo = (r) => (r === ins ? -1 : r > ins ? r - 1 : r);
        pushGridUndo('Add Range to Scene "' + label + '"', () => restoreDemoGridSnapshot(beforeSnap, mapUndo), () => restoreDemoGridSnapshot(afterSnap, mapIns));
        focusKey = 'scene:' + ins;
        render();
        HX.toast && HX.toast('Added "' + label + '" to Session Scene ' + (ins + 1) + ' (' + picks.length + ' clip' + (picks.length === 1 ? '' : 's') + ')', 2600);
        return { ok: true, sceneIdx: ins, clipCount: picks.length, name: label };
      }

      if (sceneOpBusy) return { ok: false, reason: 'busy' };
      if (HX.editBlocked && HX.editBlocked()) { HX.toast && HX.toast(HX.editBlocked(), 3600); return { ok: false, reason: 'blocked' }; }
      return enqueueCueEdit(async (tok) => {
        const lastFilled = engineLastFilledRow();
        const ins = Math.max(0, lastFilled + 1);
        if (ins >= MAX_SCENES) {
          HX.toast && HX.toast('All ' + MAX_SCENES + ' engine scene rows are full; clear a row first', 3400);
          return { ok: false, reason: 'full' };
        }
        sceneOpBusy = true;
        try {
          minEngineRows = Math.max(engineRowsCount(), ins + 1);
          if (C()) C().rows = minEngineRows;
          sceneNames[ins] = label;
          metaFieldGen.sceneNames++;
          if (tok && tok.markMetaTouch) tok.markMetaTouch('sceneNames');
          let loaded = 0;
          for (let i = 0; i < picks.length; i++) {
            const { t, best } = picks[i];
            if (best && best.id != null) {
              try {
                await HX.cueSetClip(t.id, ins, { regionId: best.id });
                loaded++;
              } catch (_) {}
            }
          }
          saveGridState();
          focusKey = 'scene:' + ins;
          if (C() && C().kick) C().kick();
          render();
          HX.toast && HX.toast('Added "' + label + '" to Session Scene ' + (ins + 1) + ' (' + loaded + ' clip' + (loaded === 1 ? '' : 's') + ')', 2600);
          return { ok: true, sceneIdx: ins, clipCount: loaded, name: label };
        } finally {
          if (!tok || !tok.timedOut) sceneOpBusy = false;
        }
      }, { structural: true });
    };
    /* Clear every filled cue slot first so scenes from an earlier run never linger */
    async function clearCueSlots() {
      const clearJobs = [];
      const curTracks = (C() && C().tracks) || {};
      Object.keys(curTracks).forEach((tid) => {
        const slots = (curTracks[tid] && curTracks[tid].slots) || {};
        Object.keys(slots).forEach((rk) => {
          const sl = slots[rk];
          if (sl && !sl.empty) clearJobs.push({ tid, ri: Number(rk) });
        });
      });
      if (!clearJobs.length) return 0;
      for (let ci = 0; ci < clearJobs.length; ci++) {
        const j = clearJobs[ci];
        try { await HX.cueSetClip(j.tid, j.ri, { clear: true }); } catch (_) {}
      }
      return clearJobs.length;
    }
    /* filled cue slots right now (Auto Scenes replaces them, so it asks first) */
    function filledSlotCount() {
      let n = 0;
      const curTracks = (C() && C().tracks) || {};
      Object.values(curTracks).forEach((t) => Object.values((t && t.slots) || {}).forEach((sl) => { if (sl && !sl.empty) n += 1; }));
      return n;
    }
    /* /api/daw/auto-scenes-slice: scenes + arrangement_order + sample-accurate sliced clips (one WAV per track per scene,
       every clip of a scene exactly bars*4 beats). {res} when it has clips, else {error} (said in the toast; the run
       then falls back to the arrangement's own regions). */
    async function fetchSlicedScenes(maxScenes, tempo) {
      if (!(HX.api && HX.api.inApp)) return { error: '' };
      try {
        const res = await HX.api.post('/api/daw/auto-scenes-slice', { max_scenes: maxScenes, tempo }, { timeoutMs: 600000 });
        if (res && Array.isArray(res.scenes) && res.scenes.length && Array.isArray(res.clips) && res.clips.length) return { res };
        return { error: (res && res.error) || 'no audio to slice in this session' };
      } catch (e) {
        return { error: (e && e.body && e.body.error) || (e && e.message) || 'slicing failed' };
      }
    }
    /* MIDI tracks are not rendered to audio: each scene gets the track's own region that best covers that section
       (short regions only: a long MIDI region can overflow the engine's clip buffer) */
    function midiRegionJobs(s, scenes) {
      const jobs = [];
      (s.tracks || []).forEach((t) => {
        if (!t || t.kind !== 'midi' || t.isMaster || t.isReturn || t.mute || !Array.isArray(t.clips) || !t.clips.length) return;
        scenes.forEach((sc, i) => {
          const idx = Number.isFinite(Number(sc.index)) ? Number(sc.index) : i;
          const sec = { start: Number(sc.start) || 0, end: sc.end != null ? Number(sc.end) : (Number(sc.start) || 0) + (Number(sc.len) || 16) };
          const m = bestClipForSection(t.clips, sec);
          if (m && m.id && (Number(m.len) || 0) <= 64) jobs.push({ tid: t.id, slot: idx, regionId: m.id });
        });
      });
      return jobs;
    }
    async function loadSlicedScenes(res, s, onProgress) {
      const scenes = res.scenes.slice(0, MAX_SCENES);
      // 1. clear old slots, 2. name the scene rows, 3. remember the arrangement order + per-scene lengths
      await clearCueSlots();
      Object.keys(sceneNames).forEach((k) => { delete sceneNames[k]; });
      const beatsByScene = {};
      scenes.forEach((sc, i) => {
        const idx = Number.isFinite(Number(sc.index)) ? Number(sc.index) : i;
        sceneNames[idx] = sc.label || sc.name || `Scene ${idx + 1}`;
        const b = Number(sc.beats) || (Number(sc.bars) > 0 ? Number(sc.bars) * 4 : 0) || Number(sc.len) || 0;
        if (b > 0) beatsByScene[idx] = b;
      });
      S.sceneBeats = beatsByScene;
      if (HX.autoSwitch) HX.autoSwitch.setOrder(res.arrangement_order);
      else S.arrangementOrder = Array.isArray(res.arrangement_order) ? res.arrangement_order.map((e) => (e && typeof e === 'object' ? e.scene_index : e)) : null;
      s.sections = scenes.slice();
      if (C()) C().rows = Math.max(8, Math.min(MAX_SCENES, scenes.length));
      // 4. load every slice with its launch settings in the same cue_set_clip call
      const jobs = [];
      let skipped = 0;
      for (const c of res.clips) {
        const slot = Number.isFinite(Number(c.slot)) ? Number(c.slot) : Number(c.scene_index);
        const file = c.file || c.path;
        const wantId = c.track_id != null ? String(c.track_id) : c.trackId != null ? String(c.trackId) : '';
        const wantName = String(c.track_name || '').toLowerCase();
        const t = s.tracks.find((x) => x && wantId && String(x.id) === wantId) || s.tracks.find((x) => x && wantName && String(x.name || '').toLowerCase() === wantName);
        const tid = t ? t.id : wantId;
        if (!tid || !file || !Number.isFinite(slot) || slot < 0 || slot > MAX_SCENE_IDX) { skipped += 1; continue; }
        jobs.push({ tid, slot, file, beats: Number(c.beats) || beatsByScene[slot], name: c.name });
      }
      midiRegionJobs(s, scenes).forEach((j) => { if (j.slot <= MAX_SCENE_IDX) jobs.push(j); });
      let done = 0, cursor = 0, filled = 0;
      const tracksFilled = new Set();
      async function worker() {
        while (cursor < jobs.length) {
          const j = jobs[cursor++];
          try {
            const props = { launch_style: 'oneshot', follow_action: 'again', quantize: 'bar' };
            if (j.beats > 0) props.beats = j.beats;
            if (j.name) props.name = j.name;
            await HX.cueSetClip(j.tid, j.slot, j.regionId ? { regionId: j.regionId, props } : { file: j.file, props });
            filled += 1; tracksFilled.add(j.tid);
          } catch (_) { skipped += 1; }
          done += 1;
          if (onProgress) onProgress(done, jobs.length);
        }
      }
      await Promise.all(Array.from({ length: Math.min(4, Math.max(1, jobs.length)) }, worker));
      // 5. rename the scene rows on the engine
      if (HX.mcp && HX.mcp.has && HX.mcp.has('scene/rename')) {
        for (const idx of Object.keys(sceneNames)) {
          try { await HX.mcp.call('scene/rename', { index: Number(idx), name: sceneNames[idx] }); } catch (_) {}
        }
      }
      if (C() && C().kick) C().kick();
      return { scenes: scenes.length, filled, tracks: tracksFilled.size, skipped };
    }
    const fillFromSongBtn = h('button.btn.ghost.sg-bar-btn.sg-auto-scenes-btn', {
      type: 'button',
      title: 'Study the song (audio, vocals, repeating sections) and create unique loopable Scene 1, Scene 2… across every track with clips',
      'data-info': 'Auto-detect unique song sections and populate loopable Session scenes for every track with clips',
      onclick: () => HX.autoScenesRun(),
    }, '✦ Auto Scenes');
    let autoScenesBusy = false;
    HX.autoScenesRun = async () => {
      if (autoScenesBusy) return;
      {
        const s = S.session;
        if (!s || !s.tracks || !s.tracks.length) { HX.toast && HX.toast('Auto Scenes: open a song with clips first', 3200); return; }
        const maxRows = 12;
        const tracksWithClips = s.tracks.filter((t) => t && !t.isMaster && !t.isReturn && Array.isArray(t.clips) && t.clips.length > 0);
        if (engine && typeof HX.cueSetClip === 'function') {
          if (HX.editBlocked && HX.editBlocked()) { HX.toast && HX.toast('Auto Scenes: ' + HX.editBlocked(), 3600); return; }
          const already = filledSlotCount();
          if (already && HX.confirm) {
            const ok = await HX.confirm('Replace the Session clips?', 'Auto Scenes clears the ' + already + ' filled clip slot' + (already === 1 ? '' : 's')
              + ' and fills new scenes from the song. Your Arrangement and its recordings are not changed.', 'Replace');
            if (!ok) return;
          }
          autoScenesBusy = true;
          fillFromSongBtn.disabled = true;
          fillFromSongBtn.textContent = 'Listening…';
          let filled = 0;
          const tracksFilled = new Set();
          try {
            // 0. Sample-accurate sliced scenes (same bar length on every track) when the backend can slice the session
            const sliced = await fetchSlicedScenes(maxRows, s.tempo || 120);
            if (sliced.res) {
              const r = await loadSlicedScenes(sliced.res, s, (d, n) => { fillFromSongBtn.textContent = `Filling ${d}/${n}…`; });
              const stale = sliced.res.unsaved ? ' · sliced from the last save: save and run again to include newer edits' : '';
              HX.toast && HX.toast(`Created ${r.scenes} scenes from the song's audio · ${r.filled} clips across ${r.tracks} tracks` + (r.skipped ? ` (${r.skipped} skipped)` : '') + stale, stale ? 6500 : 4000);
              return;
            }
            const sliceWhy = sliced.error || '';
            fillFromSongBtn.textContent = 'Scanning…';
            // 1. Detect unique loopable scenes via backend audio+vocal+arrangement scanner (fallback to local JS)
            let secs = [];
            let analyzedAudio = false;
            if (HX.api && HX.api.inApp) {
              try {
                const res = await HX.api.post('/api/daw/auto-scenes', {
                  max_scenes: maxRows,
                  tempo: s.tempo || 120,
                  /* the arrangement as the page has it: used when the session file cannot be read (new / unsaved) */
                  tracks: tracksWithClips.map((t) => ({ id: t.id, name: t.name, clips: (t.clips || []).map((c) => ({ id: c.id, name: c.name, start: c.start, len: c.len, muted: !!c.muted, sourceId: c.sourceId })) })),
                }, { timeoutMs: 600000 });
                if (res && Array.isArray(res.scenes) && res.scenes.length) {
                  secs = res.scenes.slice(0, maxRows);
                  analyzedAudio = !!res.analyzed_audio;
                }
              } catch (_) {}
            }
            if (!secs.length) secs = autoDetectSongSections(s, maxRows);
            if (secs.length) s.sections = secs.slice();

            // 2. Clear existing cue slots first so old scenes don't linger
            fillFromSongBtn.textContent = 'Clearing…';
            await clearCueSlots();

            // 3. Set Scene 1, Scene 2, ... names and expand grid rows
            Object.keys(sceneNames).forEach((k) => { delete sceneNames[k]; });
            for (let ri = 0; ri < secs.length; ri++) {
              sceneNames[ri] = (secs[ri] && secs[ri].name) || (`Scene ${ri + 1}`);
            }
            if (C() && secs.length) C().rows = Math.max(8, Math.min(MAX_SCENES, secs.length));

            // 4. Populate every track with clips and mark each loaded slot loopable (launch_style: 'repeat')
            // Guard against Ardour's 8192-byte MIDITrigger MidiBuffer overflow: skip MIDI tracks that already have a (stem) audio track or long (>64 beat) MIDI regions
            const audioNames = new Set(tracksWithClips.filter((t) => t.kind !== 'midi').map((t) => String(t.name || '').toLowerCase()));
            const jobs = [];
            for (let ti = 0; ti < tracksWithClips.length; ti++) {
              const t = tracksWithClips[ti];
              const clips = t.clips || [];
              if (!clips.length) continue;
              const isMidi = t.kind === 'midi';
              const hasStem = isMidi && audioNames.has(String(t.name || '').toLowerCase() + ' (stem)');
              if (hasStem) continue;
              if (secs.length) {
                for (let ri = 0; ri < secs.length; ri++) {
                  const match = bestClipForSection(clips, secs[ri]);
                  if (!match || !match.id) continue;
                  if (isMidi && (Number(match.len) || 0) > 64) continue;
                  jobs.push({ track: t, ri, clip: match });
                }
              } else {
                const sorted = clips.slice().sort((a, b) => (a.start || 0) - (b.start || 0));
                for (let ri = 0; ri < Math.min(maxRows, sorted.length); ri++) {
                  const c = sorted[ri];
                  if (!sceneNames[ri]) sceneNames[ri] = `Scene ${ri + 1}`;
                  if (!c || !c.id) continue;
                  if (isMidi && (Number(c.len) || 0) > 64) continue;
                  jobs.push({ track: t, ri, clip: c });
                }
              }
            }
            const canSetProps = !!(HX.mcp && HX.mcp.has && HX.mcp.has('cue_set_props'));
            let done = 0;
            const total = jobs.length;
            const concurrency = 4;
            let cursor = 0;
            async function worker() {
              while (cursor < jobs.length) {
                const job = jobs[cursor++];
                try {
                  await HX.cueSetClip(job.track.id, job.ri, { regionId: job.clip.id });
                  if (canSetProps) {
                    try {
                      await HX.mcp.call('cue_set_props', {
                        track_id: job.track.id,
                        slot: job.ri,
                        launch_style: 'oneshot',
                        follow_action: 'again',
                        quantize: 'bar',
                      });
                    } catch (_) {}
                  }
                  filled += 1;
                  tracksFilled.add(job.track.id);
                } catch (_) {}
                done += 1;
                if (total > 0) fillFromSongBtn.textContent = `Filling ${done}/${total}…`;
              }
            }
            await Promise.all(Array.from({ length: Math.min(concurrency, Math.max(1, total)) }, worker));
            if (C() && C().kick) C().kick();
            const why = sliceWhy ? ' (audio slices not made: ' + sliceWhy + '; the Arrangement regions were used)' : '';
            HX.toast && HX.toast(
              (secs.length
                ? `Created ${secs.length} unique loopable scenes across ${tracksFilled.size} tracks (${filled} clips${analyzedAudio ? ' · audio + vocals analyzed' : ''})`
                : (filled ? `Loaded ${filled} clips across ${tracksFilled.size} tracks` : 'No arrangement clips found to load')) + why,
              why ? 6500 : 4000
            );
          } catch (e) {
            HX.toast && HX.toast('Auto Scenes stopped: ' + ((e && e.message) || e), 5200);
          } finally {
            autoScenesBusy = false;
            fillFromSongBtn.disabled = false;
            fillFromSongBtn.textContent = '✦ Auto Scenes';
            render();
          }
        } else {
          if (!tracksWithClips.length) { HX.toast && HX.toast('Auto Scenes: no clips in the Arrangement to find sections in', 3200); return; }
          const secs = autoDetectSongSections(s, maxRows);
          if (secs.length) {
            s.sections = secs.slice();
            S.scenes = secs.map((sec, idx) => ({
              name: sec.name || (`Scene ${idx + 1}`),
              len: sec.len || 16,
              loopable: true,
              slots: s.tracks.map((t) => {
                const match = bestClipForSection(t && t.clips, sec);
                return match ? { name: match.name || t.name, len: match.len || sec.len || 16, clipId: match.id } : null;
              }),
            }));
          }
          render();
          HX.toast && HX.toast(secs.length ? `Created ${secs.length} unique loopable scenes across ${tracksWithClips.length} tracks` : 'Auto Scenes: no loopable song sections detected', 2800);
        }
      }
    };
    const stopAllBtn = h('button.btn.ghost.sg-bar-btn', {
      type: 'button', 'data-info': 'Stop all playing clips (and Auto-Switch)',
      onclick: () => {
        if (HX.autoSwitch && HX.autoSwitch.active) HX.autoSwitch.stop();
        if (engine) HX.stopAllClips && HX.stopAllClips(); else Object.keys(S.launched).forEach(HX.stopTrackClip);
      },
    }, '■ Stop All');
    /* ── Auto-Switch: plays the scenes in Arrangement View order, queuing each next scene just before the current one ends ── */
    const autoSwitchBtn = h('button.btn.ghost.sg-bar-btn.sg-autoswitch-btn', {
      type: 'button',
      'aria-pressed': 'false',
      title: 'Auto-switch scenes in Arrangement View order',
      'data-info': 'Auto-switch scenes in Arrangement View order: each next scene is queued right before the current one ends, so it lands on the bar',
      onclick: () => HX.autoSwitch.toggle(),
    }, '\u21E2 Auto-Switch');
    const AUTO_LEAD_BEATS = 1;
    const AUTO_KEY = 'hx.autoSwitch.order';
    const bpbNow = () => {
      const m = S.session && S.session.meter;
      const n = Array.isArray(m) ? Number(m[0]) : 4, d = Array.isArray(m) ? Number(m[1]) : 4;
      return n > 0 && d > 0 ? (n * 4) / d : 4;
    };
    const sessionKey = () => String((S.session && (S.session.path || S.session.file || S.session.name)) || '');
    const validRow = (n) => Number.isInteger(n) && n >= 0 && n <= MAX_SCENE_IDX;
    /* arrangement_order entries are scene indices or {scene_index, bars, …}: -> {order: [row], beats: [beats|0]} */
    function normalizeOrder(raw) {
      const order = [], beats = [];
      for (const e of Array.isArray(raw) ? raw : []) {
        const idx = e && typeof e === 'object' ? (e.scene_index != null ? e.scene_index : e.scene != null ? e.scene : e.index) : e;
        const n = Number(idx);
        if (!validRow(n)) continue;
        order.push(n);
        beats.push(e && typeof e === 'object' && Number(e.bars) > 0 ? Number(e.bars) * bpbNow() : 0);
      }
      return { order, beats };
    }
    const AS = (HX.autoSwitch = {
      active: false, order: [], cur: null, queued: null, lastBeat: null, armedStep: 0, _internal: false,
      sceneName(idx) { return sceneNames[idx] || (S.scenes && S.scenes[idx] && S.scenes[idx].name) || ('Scene ' + (idx + 1)); },
      filledScenes() {
        const rows = new Set();
        if (engine && C() && C().tracks) {
          Object.values(C().tracks).forEach((t) => Object.keys((t && t.slots) || {}).forEach((k) => { if (!t.slots[k].empty) rows.add(Number(k)); }));
        } else (S.scenes || []).forEach((sc, i) => { if (sc && (sc.slots || []).some(Boolean)) rows.add(i); });
        return Array.from(rows).sort((a, b) => a - b);
      },
      /* the order that plays: the stored arrangement order, else every filled scene top to bottom */
      effectiveOrder() { return this.order.length ? this.order : this.filledScenes(); },
      sceneBeats(idx) {
        const stored = S.sceneBeats && Number(S.sceneBeats[idx]);
        if (stored > 0) return stored;
        if (engine && C() && C().tracks) {
          let b = 0;
          Object.values(C().tracks).forEach((t) => { const sl = t && t.slots && t.slots[idx]; if (sl && !sl.empty && Number(sl.beats) > b) b = Number(sl.beats); });
          if (b > 0) return b;
        } else if (S.scenes && S.scenes[idx] && Number(S.scenes[idx].len) > 0) return Number(S.scenes[idx].len);
        return 16;
      },
      stepBeats(step) {
        const own = this.order.length ? this.stepOwn && this.stepOwn[step] : 0;
        return own > 0 ? own : this.sceneBeats(this.effectiveOrder()[step]);
      },
      setOrder(raw) {
        const n = normalizeOrder(raw);
        this.order = n.order; this.stepOwn = n.beats;
        S.arrangementOrder = n.order.length ? n.order.slice() : null;
        try {
          if (typeof localStorage !== 'undefined') localStorage.setItem(AUTO_KEY, JSON.stringify({ key: sessionKey(), order: n.order, beats: n.beats, sceneBeats: S.sceneBeats || {} }));
        } catch (_) {}
        if (this.active && this.cur) {
          const step = this.effectiveOrder().indexOf(this.cur.scene);
          if (step < 0) this.stop(); else { this.cur.step = step; this.queued = null; }
        }
        this._paint();
        return this.order.slice();
      },
      restore() {
        if (this.order.length) return;
        try {
          const j = typeof localStorage !== 'undefined' && JSON.parse(localStorage.getItem(AUTO_KEY) || 'null');
          if (j && Array.isArray(j.order) && j.order.length && (!j.key || j.key === sessionKey())) {
            this.order = j.order.filter(validRow); this.stepOwn = Array.isArray(j.beats) ? j.beats : [];
            if (j.sceneBeats && !S.sceneBeats) S.sceneBeats = j.sceneBeats;
            S.arrangementOrder = this.order.slice();
          }
        } catch (_) {}
      },
      _playing() { return !!((HX.T && HX.T.playing) || (C() && C().rolling)); },
      _beat() { return typeof HX.pos === 'function' ? Math.max(0, Number(HX.pos()) || 0) : 0; },
      /* when a scene launched now starts: the next bar line while rolling (the engine's quantize), at once when stopped */
      _startFor(beat) {
        if (!this._playing()) return beat;
        const bpb = bpbNow();
        return Math.ceil(beat / bpb + 1e-4) * bpb;
      },
      _enter(step, start) {
        const scene = this.effectiveOrder()[step];
        this.cur = { step, scene, start, end: start + this.stepBeats(step) };
        this.queued = null; this.armedStep = step;
        this._paint();
      },
      _launch(scene) {
        this._internal = true;
        try { return HX.launchScene && HX.launchScene(scene); } finally { this._internal = false; }
      },
      /* begin at the scene that is already playing (a manual launch), else at step 0 */
      start(fromScene, atBeat) {
        if (this.active && this.cur && fromScene == null) return;
        this.restore();
        const ord = this.effectiveOrder();
        if (!ord.length) { HX.toast && HX.toast('Auto-Switch: no scenes to play yet \u2014 run \u2726 Auto Scenes first', 3200); this._paint(); return; }
        this.active = true; this.lastBeat = null;
        let scene = fromScene;
        if (scene == null) {
          const live = this._playingScene();
          scene = live != null && ord.indexOf(live) >= 0 ? live : null;
        }
        const beat = atBeat != null ? atBeat : this._beat();
        if (scene != null) {
          const ix = Math.max(0, ord.indexOf(scene));
          const elapsed = atBeat != null ? 0 : this._elapsedIn(scene);
          this._enter(ix, Math.max(0, beat - elapsed));   // already playing: its start is the playhead minus how far into it we are
        } else {
          this._enter(0, this._startFor(beat));
          this._launch(ord[0]);
        }
        this._paint();
      },
      stop() {
        const was = this.active;
        this.active = false; this.cur = null; this.queued = null; this.lastBeat = null; this.armedStep = 0;
        if (was) this._paint();
      },
      toggle() { if (this.active) this.stop(); else this.start(); return this.active; },
      /* beats already played of the scene that is playing (engine: the slot's position fraction; mock: since its start) */
      _elapsedIn(scene) {
        const beats = this.sceneBeats(scene);
        if (engine && C() && C().tracks) {
          for (const t of Object.values(C().tracks)) {
            const sl = t && t.playingSlot >= 0 && t.slots && t.slots[t.playingSlot];
            const f = sl && C().fraction ? C().fraction(sl) : null;
            if (f != null && isFinite(f)) return f * beats;
          }
          return 0;
        }
        for (const k of Object.keys(S.launched || {})) {
          const L = S.launched[k];
          if (L && L.scene === scene && !L.queued && Number(L.len) > 0) return Math.max(0, (this._beat() - L.startBeat) % L.len);
        }
        return 0;
      },
      /* a scene row playing right now, if the engine/mock says so */
      _playingScene() {
        if (engine && C() && C().tracks) {
          for (const t of Object.values(C().tracks)) if (t && t.playingSlot >= 0) return t.playingSlot;
          return null;
        }
        for (const k of Object.keys(S.launched || {})) if (S.launched[k] && S.launched[k].scene != null && !S.launched[k].queued) return S.launched[k].scene;
        return null;
      },
      /* a scene launched by hand while Auto-Switch is on: follow it (step = its place in the order) */
      onLaunch(scene) {
        if (!this.active || this._internal) return;
        const ord = this.effectiveOrder();
        const from = this.cur ? this.cur.step : 0;
        let step = ord.indexOf(scene, from);
        if (step < 0) step = ord.indexOf(scene);
        if (step < 0) { this.stop(); return; }
        this.lastBeat = null;
        this._enter(step, this._startFor(this._beat()));
      },
      /* called every frame with the playhead beat; queues the next scene shortly before the current one ends */
      tick(beat) {
        const b = Number(beat);
        if (!this.active || !this.cur || !Number.isFinite(b)) return false;
        if (this.lastBeat != null && b < this.lastBeat - 1) {   /* the playhead jumped back (transport loop, locate): keep the position within the scene */
          const shift = this.lastBeat - b;
          this.cur.start -= shift; this.cur.end -= shift;
          if (this.queued) { this.queued.start -= shift; this.queued.end -= shift; }
        }
        this.lastBeat = b;
        let changed = false;
        for (let guard = 0; guard < 64; guard++) {
          if (this.queued && b >= this.queued.start - 0.02) { this.cur = this.queued; this.queued = null; this.armedStep = this.cur.step; changed = true; continue; }
          if (this.queued || b < this.cur.end - AUTO_LEAD_BEATS) break;
          const ord = this.effectiveOrder();
          let next = this.cur.step + 1;
          if (next >= ord.length) {
            if (S.session && S.session.loop && S.session.loop.on) next = 0;
            else {
              if (b >= this.cur.end - 0.02) { this.stop(); if (HX.stopAllClips) HX.stopAllClips(); HX.toast && HX.toast('Auto-Switch: arrangement finished', 2200); return true; }
              break;
            }
          }
          this.queued = { step: next, scene: ord[next], start: this.cur.end, end: this.cur.end + this.stepBeats(next) };
          this._launch(ord[next]);
          changed = true;
        }
        if (changed) this._paint();
        return changed;
      },
      label() {
        if (!this.active) return '\u21E2 Auto-Switch';
        if (!this.cur) return '\u21E2 Auto armed';
        return '\u21E2 Auto ' + (this.cur.step + 1) + '/' + this.effectiveOrder().length + ' \u00b7 ' + this.sceneName(this.cur.scene);
      },
      decorate(el, idx) {
        el.classList.toggle('auto-cur', !!(this.active && this.cur && this.cur.scene === idx));
        el.classList.toggle('auto-next', !!(this.active && this.queued && this.queued.scene === idx));
      },
      _paint() {
        autoSwitchBtn.classList.toggle('on', this.active);
        autoSwitchBtn.setAttribute('aria-pressed', String(this.active));
        autoSwitchBtn.textContent = this.label();
        if (this.queued) autoSwitchBtn.setAttribute('title', 'Auto-switch scenes in Arrangement View order \u2014 next: ' + this.sceneName(this.queued.scene));
        else autoSwitchBtn.setAttribute('title', 'Auto-switch scenes in Arrangement View order');
        Object.keys(sceneEls).forEach((k) => this.decorate(sceneEls[k], Number(k)));
      },
    });
    AS.restore();
    /* Unified scene-launch entry point: every caller (click, menu, keys 1-8, MIDI, sv-launch, API)
       applies scene tempo/time-signature headers, sends the launch, emits 'scene-launched' once,
       notifies autoSwitch, and optionally advances scene selection. */
    ['launchScene', 'stopAllClips'].forEach((fnName) => {
      const orig = HX[fnName];
      if (typeof orig !== 'function' || orig._sessionLaunchWrapped) return;
      const wrapped = function (n, opts) {
        const sceneIdx = Number(n);
        if (fnName === 'launchScene') {
          const sName = sceneNameForIndex(sceneIdx);
          if (sName) HX.applySceneHeader(sName, sceneIdx);
        }
        let out;
        HX._sceneHeaderApplied = fnName === 'launchScene' ? sceneIdx : null;
        try { out = orig.apply(this, arguments); } finally { HX._sceneHeaderApplied = null; }
        try {
          if (fnName === 'launchScene') {
            const quantize = (opts && opts.quantize != null)
              ? opts.quantize
              : (HX.launch && typeof HX.launch.getGlobalQuantize === 'function'
                ? HX.launch.getGlobalQuantize()
                : (HX.settings && typeof HX.settings.get === 'function'
                  ? HX.settings.get('record_warp_launch', 'default_launch_quantization', '1bar')
                  : '1bar'));
            const viaFollow = Boolean((opts && opts.viaFollow) || (HX.autoSwitch && HX.autoSwitch._internal));
            if (HX.emit) HX.emit('scene-launched', { scene: sceneIdx, quantize, viaFollow });
            if (HX.autoSwitch) HX.autoSwitch.onLaunch(sceneIdx);
            const maxR = totalSceneRows();
            if (maxR > 0) {
              if (selectNextSceneOnLaunch() && !viaFollow) selectSceneRow(Math.min(sceneIdx + 1, maxR - 1));
              else selectSceneRow(sceneIdx);
            }
          } else if (HX.autoSwitch) {
            HX.autoSwitch.stop();
          }
        } catch (_) {}
        return out;
      };
      wrapped._sessionLaunchWrapped = true;
      wrapped._autoSwitchWrapped = true;
      HX[fnName] = wrapped;
    });
    HX.onFrame((beat) => { if (AS.active) AS.tick(beat); });
    let asWasPlaying = !!(HX.T && HX.T.playing);
    HX.on('transport', () => {
      const p = !!(HX.T && HX.T.playing);
      if (p === asWasPlaying) return;
      asWasPlaying = p;
      if (!AS.active) return;
      if (!p) { AS.cur = null; AS.queued = null; AS.lastBeat = null; AS._paint(); return; }   /* stopped: armed on the same step */
      if (!AS.cur) {   /* playing again: start from the step it was on, unless a scene launch is already starting it */
        const ord = AS.effectiveOrder();
        const step = Math.min(AS.armedStep || 0, ord.length - 1);
        if (step >= 0) { AS._enter(step, AS._beat()); AS._launch(ord[step]); }
      }
    });

    sgBar = h('div.sg-bar', null,
      h('div.hx-width-ctl', { role: 'group', 'aria-label': 'Session track width' }, h('span.hx-width-lbl', null, 'Track Width'), sesWidthSlider, sesWidthVal, sesWidthFitBtn),
      h('div.mx-bar-grp', { role: 'group', 'aria-label': 'Session sections' }, sesMixBtn, sesKnobsBtn, sesRegionsBtn, fillFromSongBtn, autoSwitchBtn),
      h('div.mx-bar-grp', { role: 'group', 'aria-label': 'Mute and solo reset' }, sesClearSolo, sesUnmuteAll),
      h('div.hx-bar-spacer', { 'aria-hidden': 'true' }),
      sesAddTrkBtn, captureSceneBtn, addSceneBtn, stopAllBtn);

    /* a session with no tracks says how to add one, as the Arrangement does */
    emptyHint = h('div.sg-empty', { hidden: true },
      h('span', { role: 'status' }, 'No tracks yet. '),
      h('button.btn.hx-empty-add', { type: 'button', title: 'Add an audio track (⌘T)', onclick: () => HX.addTrack && HX.addTrack('audio') }, '+ Audio track'),
      h('span', null, ' (⌘T), or drop audio files in Arrange.'));
    scrollBox = h('div.sg-scroll', null, emptyHint, grid);
    scrollBox.addEventListener('scroll', () => { if (mix) mix.scrollLeft = scrollBox.scrollLeft; }, { passive: true });
    if (root && root.addEventListener) root.addEventListener('wheel', (e) => {
      if (!e.shiftKey || e.ctrlKey || e.metaKey || e.altKey) return;
      const raw = (Math.abs(e.deltaY) >= Math.abs(e.deltaX) ? e.deltaY : e.deltaX) * (e.deltaMode === 1 ? 16 : 1);
      if (Math.abs(raw) < 0.01) return;
      e.preventDefault();
      const baseW = fixedColW ? colMinW : fitTrackWidth();
      const step = HX.clamp(Math.round(-raw * 0.22), -24, 24) || (raw < 0 ? 4 : -4);
      const sb = scrollBox;
      let ptrX = 0, relX = 0;
      const anchor = !!(sb && sb.getBoundingClientRect && sb.scrollWidth > 0);
      if (anchor) {
        const sr = sb.getBoundingClientRect();
        ptrX = HX.clamp(e.clientX - sr.left, 0, sr.width);
        relX = (sb.scrollLeft + ptrX) / Math.max(1, sb.scrollWidth);
      }
      applyColW(baseW + step, true, true);
      if (anchor && sb.scrollWidth > 0) {
        sb.scrollLeft = Math.max(0, Math.min(sb.scrollWidth - sb.clientWidth, relX * sb.scrollWidth - ptrX));
        if (mix) mix.scrollLeft = sb.scrollLeft;
      }
    }, { passive: false });
    const syncMixPill = (isCompact) => {
      if (mixPill.classList) mixPill.classList.toggle('compact', !!isCompact);
      if (mixPill.setAttribute) mixPill.setAttribute('aria-pressed', String(!!isCompact));
    };
    const toggleMixHeight = () => {
      const [minH] = mixBounds();
      const propH = root && root.style && root.style.getPropertyValue
        ? parseFloat(root.style.getPropertyValue('--sg-mix-h'))
        : NaN;
      const rectH = mix && mix.getBoundingClientRect ? mix.getBoundingClientRect().height : 0;
      const curH = (Number.isFinite(propH) && propH > 0) ? propH : rectH;
      const isCompact = Number.isFinite(curH) && curH > 0 && curH <= minH + 4;
      if (isCompact) {
        if (root && root.style && root.style.removeProperty) root.style.removeProperty('--sg-mix-h');
        if (!inDjHost() && HX.prefs) HX.prefs.set('sesMixH', null);
        HX.fitSession && HX.fitSession({ auto: true });
        syncMixPill(false);
      } else {
        applyMixHeight(minH, !inDjHost());
        fitSceneRows();
        syncMixPill(true);
      }
    };
    const mixPill = h('button.split-pill.split-pill-h', {
      type: 'button',
      'aria-label': 'Reset or toggle Session mixer height',
      'aria-pressed': 'false',
      title: 'Toggle Session mixer height',
      'data-info': 'Click to toggle between compact and default Session mixer height',
      onpointerdown: (e) => { e.stopPropagation(); },
      ondblclick: (e) => { e.stopPropagation(); },
      onclick: (e) => {
        e.stopPropagation();
        toggleMixHeight();
      },
    });
    if (savedMixH != null && !inDjHost()) {
      syncMixPill(savedMixH <= mixBounds()[0] + 4);
    }
    mixResizer = h('div.sg-mix-resizer', {
      role: 'separator',
      'aria-orientation': 'horizontal',
      'aria-label': 'Resize Session mixer height',
      'data-info': 'Drag up or down to resize the Session mixer bar · double-click to reset',
    }, mixPill);
    mixResizer.ondblclick = () => {
      if (root && root.style && root.style.removeProperty) root.style.removeProperty('--sg-mix-h');
      if (HX.prefs) HX.prefs.set('sesMixH', null);
      HX.fitSession && HX.fitSession({ auto: true });
      syncMixPill(false);
    };
    mixResizer.onpointerdown = (e) => {
      if (e.target && e.target.closest && e.target.closest('.split-pill')) return;
      if (e.button !== 0 || !mix || !mix.getBoundingClientRect) return;
      e.preventDefault();
      mixResizer.classList.add('dragging');
      const startY = e.clientY;
      const startH = mix.getBoundingClientRect().height || 108;
      const mv = (ev) => {
        applyMixHeight(startH - (ev.clientY - startY), false);
        fitSceneRows();
      };
      const up = () => {
        mixResizer.classList.remove('dragging');
        window.removeEventListener('pointermove', mv);
        window.removeEventListener('pointerup', up);
        window.removeEventListener('pointercancel', up);
        if (mix && mix.getBoundingClientRect) {
          const nextH = applyMixHeight(mix.getBoundingClientRect().height, !inDjHost());
          const [minH] = mixBounds();
          syncMixPill(nextH != null && nextH <= minH + 4);
        }
        fitSceneRows();
      };
      window.addEventListener('pointermove', mv);
      window.addEventListener('pointerup', up);
      window.addEventListener('pointercancel', up);
    };
    if (typeof ResizeObserver === 'function') {
      let sesRoRaf = 0;
      const sesRO = new ResizeObserver(() => {
        mixMeterGen++;                    // the mixer bar may be taller or shorter now: its meters are measured again
        if (sesRoRaf) return;
        if (typeof requestAnimationFrame === 'function') {
          sesRoRaf = requestAnimationFrame(() => { sesRoRaf = 0; HX.fitSession({ auto: true }); });
        } else {
          HX.fitSession({ auto: true });
        }
      });
      sesRO.observe(scrollBox);
      if (root) sesRO.observe(root);
    }
    /* ── Bottom tab switcher: Mini-Mixer (default) vs DJ Mode ── */
    S.ui.sesBottomTab = S.ui.sesBottomTab === 'dj' ? 'dj' : 'mixer';
    const djDock = h('div.sg-dj-dock');
    djDock.hidden = true;
    let djHomeParent = null, djHomeNext = null;
    const restoreDjHome = () => {
      const viewDj = typeof document !== 'undefined' && document.getElementById ? document.getElementById('viewDj') : null;
      if (viewDj && djDock.contains(viewDj) && djHomeParent) {
        viewDj.classList.remove('dj-docked-in-session');
        if (djHomeNext && djHomeNext.parentNode === djHomeParent) djHomeParent.insertBefore(viewDj, djHomeNext);
        else djHomeParent.appendChild(viewDj);
      }
    };
    const tabMixBtn = h('button.sg-btab.on', {
      type: 'button', 'aria-pressed': 'true',
      title: 'Show compact Mini-Mixer faders & knobs at the bottom of Session View',
      onclick: () => setBottomTab('mixer'),
    }, 'Mini-Mixer');
    const tabDjBtn = h('button.sg-btab', {
      type: 'button', 'aria-pressed': 'false',
      title: 'Switch the Session bottom panel to DJ Mode (Entrancer EQ, Filter & FX)',
      onclick: () => setBottomTab('dj'),
    }, 'DJ Mode');
    bottomTabsBar = h('div.sg-bottom-tabs', { role: 'group', 'aria-label': 'Session bottom panel' }, tabMixBtn, tabDjBtn);
    bottomTabsBar.hidden = !!(S.ui && S.ui.view && S.ui.view !== 'session');
    function setBottomTab(which) {
      const next = which === 'dj' ? 'dj' : 'mixer';
      S.ui.sesBottomTab = next;
      const isDj = next === 'dj';
      tabMixBtn.classList.toggle('on', !isDj);
      tabMixBtn.setAttribute('aria-pressed', String(!isDj));
      tabDjBtn.classList.toggle('on', isDj);
      tabDjBtn.setAttribute('aria-pressed', String(isDj));
      root.classList.toggle('sg-bottom-dj', isDj);
      mixResizer.hidden = isDj;
      if (isDj) {
        mix.hidden = true;
        djDock.hidden = false;
        const viewDj = typeof document !== 'undefined' && document.getElementById ? document.getElementById('viewDj') : null;
        if (viewDj && !djDock.contains(viewDj)) {
          djHomeParent = viewDj.parentNode;
          djHomeNext = viewDj.nextSibling;
          viewDj.classList.add('dj-docked-in-session');
          djDock.appendChild(viewDj);
        }
        if (HX.djActivate) HX.djActivate(); else if (HX.renderDj) HX.renderDj();
      } else {
        if (HX.djDeactivate) HX.djDeactivate();
        restoreDjHome();
        djDock.hidden = true;
        mix.hidden = false;
      }
      fitSceneRows();
      syncMixScrollbar();
    }
    HX.setSessionBottomTab = setBottomTab;
    /* DJ Mode lives in one element: give it back before any other view shows (the DJ view, or the Session peek inside
       it, which then shows its mini-mixer); the tab choice is kept and comes back with the Session view */
    HX.on('view', () => {
      bottomTabsBar.hidden = !!(S.ui && S.ui.view !== 'session');
      if (S.ui && S.ui.view !== 'session') {
        restoreDjHome();
        djDock.hidden = true; mix.hidden = false; mixResizer.hidden = false;
        root.classList.remove('sg-bottom-dj');
      } else if (S.ui && S.ui.sesBottomTab === 'dj') setBottomTab('dj');
    });
    root._syncFitSlider = () => HX.fitSession({ auto: true });
    root._fitSceneRows = fitSceneRows;
    root._reclampMixHeight = reclampMixHeight;
    root._mixBounds = mixBounds;
    root._syncMixScrollbar = syncMixScrollbar;
    if (findDevicesRoot()) {
      root.append(sgBar, scrollBox, strip, mixResizer, mix, djDock, bottomTabsBar);
      dockPropsPanel();
    } else {
      root.append(sgBar, scrollBox, propsPanel, strip, mixResizer, mix, djDock, bottomTabsBar);
    }
    if (HX.bindToolbarOverflow) HX.bindToolbarOverflow(sgBar, { keepFirst: 1, label: 'More' });
    render();
    if (HX.syncMuteSoloButtons) HX.syncMuteSoloButtons();
    if (typeof requestAnimationFrame === 'function') requestAnimationFrame(() => HX.fitSession({ auto: true }));
  };

  function inDjHost() {
    return !!(S.ui && S.ui.view === 'dj') || !!(root && root.closest && root.closest('#djTrackDeck'));
  }

  function scenesHeaderCell() {
    const isAbl = getEmulator() === 'ableton';
    return h('div.col-h.col-h-scenes', {
      role: 'columnheader',
      'data-emu-main': isAbl ? '1' : null,
      style: isAbl ? { overflow: 'visible', lineHeight: '1.2' } : null,
    },
      qbarEl,
      h('span.col-h-scenes-lbl', {
        style: isAbl ? { display: 'inline-flex', alignItems: 'center', lineHeight: '1.2', whiteSpace: 'nowrap', overflow: 'visible' } : null,
      }, isAbl ? 'Main' : 'Scenes'));
  }

  let sessionDirty = false;
  function isSessionVisible() {
    if (!S || !S.ui || !S.ui.view) return true;
    if (S.ui.view === 'session') return true;
    return S.ui.view === 'dj' && !!(HX.djState && HX.djState.peek === 'session');
  }
  function renderOrDefer() {
    if (!root) return;
    if (isSessionVisible()) render();
    else sessionDirty = true;
  }

  function render() {
    if (!grid || !strip) return;
    sessionDirty = false;
    const refocus = !!(grid && grid.contains(document.activeElement) && document.activeElement.closest('.cell-k'));
    draw();
    rove();
    if (refocus) { const el = navEls[focusKey]; if (el) el.focus({ preventScroll: true }); }
    if (root && root._fitSceneRows) {
      root._fitSceneRows();
      if (typeof requestAnimationFrame === 'function') requestAnimationFrame(root._fitSceneRows);
    }
  }
  function makeColHead(t, infoText) {
    const grp = HX.groups && HX.groups.ofBus && HX.groups.ofBus(t);
    const memGrp = !grp && HX.groups && HX.groups.ofMember && HX.groups.ofMember(t);
    const cls = 'div.col-h' + (S.ui.trackId === t.id ? '.sel' : '') + (t.isReturn ? '.col-return' : '') + (grp ? '.col-group.is-group' : '') + (memGrp ? '.col-member' : '');
    const foldBtn = grp ? h('button.grp-fold', {
      type: 'button',
      'aria-expanded': String(!grp.folded),
      'aria-label': (grp.folded ? 'Unfold ' : 'Fold ') + grp.name,
      onclick: (e) => { e.stopPropagation(); HX.groups.toggleFold(grp); },
    }, grp.folded ? '▸' : '▾') : null;
    const selBtn = h('button.col-h-sel', {
      type: 'button',
      'aria-label': 'Select ' + t.name + ' track',
      'data-info': infoText,
      onclick: (e) => {
        HX.selectClick(e, t.id);
        if (e && e.shiftKey) {
          const selTids = HX.selectedTrackIds ? HX.selectedTrackIds() : [t.id];
          const nRows = Math.max((S.scenes && S.scenes.length) || 0, 8);
          selectedSlots.clear();
          selTids.forEach((stid) => {
            for (let rr = 0; rr < nRows; rr++) {
              const cell = cellEls && cellEls[stid + ':' + rr];
              if (cell && (cell.classList.contains('has') || cell.dataset.clipId || cell.dataset.filled === '1')) {
                selectedSlots.add(stid + ':' + rr);
              }
            }
          });
          if (selectedSlots.size === 0) {
            selTids.forEach((stid) => { for (let rr = 0; rr < nRows; rr++) selectedSlots.add(stid + ':' + rr); });
          }
          rove();
        }
      },
    }, h('i', { style: { background: t.color } }), h('span.col-h-name', null, t.name), h('i.col-h-play', { 'aria-hidden': 'true' }));
    const el = h(cls, {
      'data-tid': t.id,
      'data-return': t.isReturn ? '1' : null,
      role: 'columnheader',
    }, foldBtn, selBtn);
    if (el.style && el.style.setProperty) el.style.setProperty('--tc', t.color || '#d4a24e');
    colHeadEls[t.id] = el;
    return el;
  }

  function bindSlotDrop(el, t, row, tracks, ti) {
    el.addEventListener('dragover', (e) => {
      if (dragOk(e, t, row)) {
        e.preventDefault();
        if (e.dataTransfer) e.dataTransfer.dropEffect = e.altKey ? 'copy' : 'move';
        el.classList.add('drop');
      }
    });
    el.addEventListener('dragleave', () => el.classList.toggle('drop', false));
    el.addEventListener('drop', async (e) => {
      activeSlotDrag = null;
      e.preventDefault();
      el.classList.toggle('drop', false);
      const rawSlot = e.dataTransfer && e.dataTransfer.getData ? e.dataTransfer.getData('application/x-hx-cue-slot') : '';
      if (rawSlot) {
        try {
          const parsed = JSON.parse(rawSlot);
          if (parsed && parsed.trackId != null && Number.isInteger(parsed.slot)) {
            if (Array.isArray(parsed.items) && parsed.items.length > 1) {
              await HX.moveOrCopySlotSelection(parsed.trackId, parsed.slot, parsed.items, t.id, row, !!e.altKey);
            } else {
              await HX.moveOrCopySlot(parsed.trackId, parsed.slot, t.id, row, !!e.altKey);
            }
          }
        } catch (_) {}
        return;
      }
      if (!engine) return;
      /* Cmd/Ctrl-drag multiple audio files spreads them across consecutive tracks starting at ti */
      const files = e.dataTransfer && e.dataTransfer.files;
      if ((e.metaKey || e.ctrlKey) && files && files.length > 1 && HX.uploadForImport && HX.cueSetClip) {
        let placed = 0;
        for (let fi = 0; fi < files.length; fi++) {
          const targetT = tracks[ti + fi];
          if (!targetT || targetT.kind !== 'audio') continue;
          try {
            const up = await HX.uploadForImport(files[fi]);
            await HX.cueSetClip(targetT.id, row, { file: up.path });
            placed += 1;
          } catch (_) {}
        }
        if (placed) HX.toast && HX.toast('Spread ' + placed + ' files across tracks in Scene ' + (row + 1), 2600);
        return;
      }
      if (HX.cueDrop) HX.cueDrop(t.id, row, e);
    });
  }
  function bindSceneDragAndMenu(scn, idx, sName, totalRows) {
    scn.setAttribute('draggable', 'true');
    scn.addEventListener('dragstart', (e) => {
      if (e.dataTransfer) {
        e.dataTransfer.setData('application/x-hx-scene', String(idx));
        e.dataTransfer.effectAllowed = 'move';
      }
      scn.classList.add('dragging');
    });
    scn.addEventListener('dragend', () => {
      scn.classList.remove('dragging');
      Object.values(sceneEls).forEach((el) => el.classList.remove('drop-before', 'drop-after'));
    });
    scn.addEventListener('dragover', (e) => {
      const ty = Array.from((e.dataTransfer && e.dataTransfer.types) || []);
      if (!ty.includes('application/x-hx-scene')) return;
      e.preventDefault();
      if (e.dataTransfer) e.dataTransfer.dropEffect = 'move';
      const rect = scn.getBoundingClientRect ? scn.getBoundingClientRect() : null;
      const before = rect ? (e.clientY < rect.top + rect.height / 2) : true;
      scn.classList.toggle('drop-before', before);
      scn.classList.toggle('drop-after', !before);
    });
    scn.addEventListener('dragleave', () => scn.classList.remove('drop-before', 'drop-after'));
    scn.addEventListener('drop', (e) => {
      const fromRaw = e.dataTransfer && e.dataTransfer.getData ? e.dataTransfer.getData('application/x-hx-scene') : '';
      scn.classList.remove('drop-before', 'drop-after');
      if (fromRaw === '') return;
      e.preventDefault();
      const fromIdx = Number(fromRaw);
      if (Number.isInteger(fromIdx) && fromIdx !== idx) Promise.resolve(HX.reorderScene(fromIdx, idx)).catch(() => {});
    });
    scn.addEventListener('contextmenu', (e) => {
      e.preventDefault();
      if (!HX.openContextMenu) return;
      const hasCancelTool = !!(HX.mcp && HX.mcp.has && (HX.mcp.has('scene_cancel') || HX.mcp.has('cue_cancel')));
      const qState = sceneQueueState(idx);
      const cancelDisabled = engine && !hasCancelTool && (!qState.queued || (engineCannotCancelSwitch && qState.switching > 0));
      const items = [
        { header: sName },
        HX.askAIForSelection && { label: '✦ Ask AI about "' + sName + '"…', run: () => HX.askAIForSelection({ kind: 'scene', sceneIndex: idx, sceneName: sName }) },
        { sep: true },
        { label: 'Launch Scene', run: () => HX.launchScene(idx) },
        { label: 'Cancel Scene Launch', disabled: cancelDisabled, run: () => Promise.resolve(HX.cancelSceneLaunch(idx)).catch(() => {}) },
        { label: 'Select Next Scene on Launch', checked: selectNextSceneOnLaunch(), run: () => {
          const on = HX.setSelectNextSceneOnLaunch(!selectNextSceneOnLaunch());
          HX.toast && HX.toast('Select Next Scene on Launch: ' + (on ? 'On' : 'Off'), 2200);
        } },
        { sep: true },
        { label: 'Rename Scene…', run: () => editSceneName(scn, idx, sName) },
        { label: 'Insert Scene', run: () => Promise.resolve(HX.insertScene(idx)).catch(() => {}) },
        { label: 'Capture and Insert Scene', run: () => Promise.resolve(HX.captureAndInsertScene(idx)).catch(() => {}) },
        { label: 'Duplicate Scene', kbd: '⌘D', run: () => Promise.resolve(HX.duplicateScene(idx)).catch(() => {}) },
        { sep: true },
        idx > 0 && { label: 'Move Scene Up', kbd: '⌃↑', run: () => Promise.resolve(HX.reorderScene(idx, idx - 1)).catch(() => {}) },
        idx < totalRows - 1 && { label: 'Move Scene Down', kbd: '⌃↓', run: () => Promise.resolve(HX.reorderScene(idx, idx + 1)).catch(() => {}) },
        { sep: true },
        totalRows > 1 && { label: 'Delete Scene', danger: true, run: () => Promise.resolve(HX.deleteScene(idx)).catch(() => {}) },
      ].filter(Boolean);
      HX.openContextMenu(e.clientX, e.clientY, items, sName + ' scene options');
    });
  }

  function attachTrackColMenu(colH, t) {
    colH.addEventListener('contextmenu', (e) => {
      e.preventDefault();
      if (!HX.openContextMenu) return;
      HX.select(t.id);
      HX.openContextMenu(e.clientX, e.clientY, [
        { header: t.name },
        HX.askAIForSelection && { label: '✦ Ask AI about ' + t.name + '…', run: () => HX.askAIForSelection({ kind: 'track', track: t }) },
        { sep: true },
        { label: 'Rename Track', kbd: '⌘R', run: () => HX.renameSelectedTrack && HX.renameSelectedTrack() },
        { label: 'Stop Track Clips', run: () => HX.stopTrackClip && HX.stopTrackClip(t.id) },
        { label: t.mute ? 'Unmute Track' : 'Mute Track', checked: !!t.mute, run: () => HX.edit({ trackId: t.id, param: 'mute' }, !t.mute, (t.mute ? 'Unmute ' : 'Mute ') + t.name) },
        { label: t.solo ? 'Unsolo Track' : 'Solo Track', checked: !!t.solo, run: () => HX.soloTrack && HX.soloTrack(t, false) },
        { sep: true },
        HX.gainStaging && { label: 'Gain Staging & Headroom…', kbd: '⌥⇧W', run: () => HX.gainStaging.open() },
        HX.sendMatrix && { label: 'Send & Sidechain Matrix…', kbd: '⌥⇧Y', run: () => HX.sendMatrix.open() },
        { label: 'Insert Audio Track', kbd: '⌘T', run: () => HX.addTrack && HX.addTrack('audio') },
        { label: 'Insert MIDI Track', kbd: '⇧⌘T', run: () => HX.addTrack && HX.addTrack('midi') },
        { sep: true },
        { swatches: HX.STUDIO_COLORS, active: t.color, onPick: (col) => HX.edit({ trackId: t.id, param: 'color' }, col, t.name + ' color') },
        { label: 'Delete Track', danger: true, run: () => HX.deleteTrack && HX.deleteTrack(t) },
      ], t.name + ' options');
    });
  }

  function attachReturnColMenu(retH, rt, ri) {
    retH.addEventListener('contextmenu', (e) => {
      e.preventDefault();
      if (!HX.openContextMenu) return;
      HX.select(rt.id);
      HX.openContextMenu(e.clientX, e.clientY, [
        { header: rt.name + ' (Return ' + String.fromCharCode(65 + ri) + ')' },
        HX.askAIForSelection && { label: '✦ Ask AI about ' + rt.name + '…', run: () => HX.askAIForSelection({ kind: 'track', track: rt }) },
        { sep: true },
        { label: 'Rename Return', kbd: '⌘R', run: () => HX.renameSelectedTrack && HX.renameSelectedTrack() },
        { label: rt.mute ? 'Unmute Return' : 'Mute Return', checked: !!rt.mute, run: () => HX.edit({ trackId: rt.id, param: 'mute' }, !rt.mute, (rt.mute ? 'Unmute ' : 'Mute ') + rt.name) },
        { label: rt.solo ? 'Unsolo Return' : 'Solo Return', checked: !!rt.solo, run: () => HX.soloTrack && HX.soloTrack(rt, false) },
        HX.sendMatrix && { sep: true },
        HX.sendMatrix && { label: 'Send & Sidechain Matrix…', kbd: '⌥⇧Y', run: () => HX.sendMatrix.open() },
      ], rt.name + ' return options');
    });
  }

  function draw() {
    cells = [];
    engine = live();
    strip.hidden = !engine || inDjHost() || (root && root.dataset.showRegions !== '1');
    if (!engine && propsPanel) propsPanel.hidden = true;
    if (engine) return renderEngine();
    const allTracks = S.session.tracks;
    const tracks = allTracks.filter((t) => !(HX.groups && HX.groups.hidden && HX.groups.hidden(t)));
    const rets = sessionReturns();
    const totalCols = tracks.length + rets.length;
    if (emptyHint) emptyHint.hidden = tracks.length > 0;
    if (root && root.style && root.style.setProperty) root.style.setProperty('--sg-scn-w', sceneColWidth() + 'px');
    grid.style.gridTemplateColumns = colTemplate(totalCols);
    grid.innerHTML = ''; slotEls = {}; slotMeta = {}; colHeadEls = {}; statusRefs = {}; sceneEls = {}; navEls = {};
    const frag = makeBatch(grid);
    const hdrRow = h('div.sg-row', { role: 'row' });
    tracks.forEach((t) => {
      const colH = makeColHead(t, t.name + ' · click to select (shift-click a range, ⌘-click one more)');
      attachTrackColMenu(colH, t);
      hdrRow.append(colH);
    });
    rets.forEach((rt, ri) => {
      const retH = makeColHead(rt, rt.name + ' · Return ' + String.fromCharCode(65 + ri) + ' · click to select');
      attachReturnColMenu(retH, rt, ri);
      hdrRow.append(retH);
    });
    hdrRow.append(scenesHeaderCell());
    frag.append(hdrRow);
    const baseScenes = Array.isArray(S.scenes) ? S.scenes : [];
    const minScenes = inDjHost() ? 4 : 0;
    const sceneList = baseScenes.length >= minScenes
      ? baseScenes
      : baseScenes.concat(Array.from({ length: minScenes - baseScenes.length }, (_, idx) => ({
          name: 'Scene ' + (baseScenes.length + idx + 1),
          len: 16,
          slots: allTracks.map(() => null),
          _virtual: true,
        })));
    sceneList.forEach((sc, si) => {
      const rowEl = h('div.sg-row', { role: 'row' });
      tracks.forEach((t, ti) => {
        const origIdx = allTracks.indexOf(t);
        const s = sc.slots[origIdx >= 0 ? origIdx : ti];
        const slotIdx = origIdx >= 0 ? origIdx : ti;
        const key = t.id + ':' + si;
        let el;
        if (s) {
          const isDeact = !!(s.deactivated || deactivatedSlots.has(key));
          const launchDemo = () => {
            if (s.deactivated || deactivatedSlots.has(key)) { HX.toast && HX.toast('Clip is deactivated — press 0 to activate', 2000); return; }
            if (selectOnLaunch()) selectSlotCell(el, t.id, si, s.clipId, { openClipView: false });
            else { focusKey = key; rove(); }
            HX.launch(t.id, si);
          };
          const launchBtn = h('button.slot-launch', {
            type: 'button', tabindex: '-1', 'aria-label': 'Launch ' + s.name,
            'data-info': 'Launch ' + s.name + ' (quantised)',
            onclick: (e) => { e.stopPropagation(); launchDemo(); },
          }, h('i.tri'));
          const progEl = h('i.prog');
          el = h('div.slot.clip' + (isDeact ? '.deactivated' : ''), { draggable: 'true', style: { '--c': t.color }, 'data-info': s.name + ' · click triangle or Enter to launch, click name to select in Clip View, drag to move · ' + sc.name },
            launchBtn, h('span.slot-name', null, s.name), progEl);
          el._prog = progEl;
          el._launch = launchDemo;
          el.addEventListener('dragstart', (e) => {
            const items = collectDragSlotItems(t.id, si, t.kind || null);
            activeSlotDrag = { trackId: t.id, slot: si, kind: t.kind || null, items };
            if (e.dataTransfer) {
              e.dataTransfer.setData('application/x-hx-cue-slot', JSON.stringify({ trackId: t.id, slot: si, kind: t.kind || null, items }));
              e.dataTransfer.setData('text/plain', s.name || '');
              e.dataTransfer.effectAllowed = 'copyMove';
            }
            el.classList.add('dragging');
          });
          el.addEventListener('dragend', () => { activeSlotDrag = null; el.classList.remove('dragging'); });
          el.addEventListener('click', (e) => {
            selectSlotCell(el, t.id, si, s.clipId, { shiftKey: !!e.shiftKey, modKey: !!(e.metaKey || e.ctrlKey), openClipView: true });
          });
          el.addEventListener('dblclick', (e) => {
            if (e.target && e.target.closest && e.target.closest('.slot-launch')) return;
            selectSlotCell(el, t.id, si, s.clipId, { openClipView: true, forceExpand: true });
          });
          el.addEventListener('contextmenu', (e) => {
            e.preventDefault();
            if (!HX.openContextMenu) return;
            selectSlotCell(el, t.id, si, s.clipId, { openClipView: false });
            HX.openContextMenu(e.clientX, e.clientY, [
              { header: s.name },
              { label: 'Launch Clip', run: launchDemo },
              { label: 'Stop Track', run: () => HX.stopTrackClip && HX.stopTrackClip(t.id) },
              { label: (s.deactivated || deactivatedSlots.has(key)) ? 'Activate Clip' : 'Deactivate Clip', kbd: '0', run: () => Promise.resolve(HX.toggleDeactivateSelectedSlots()).catch(() => {}) },
              { sep: true },
              { label: 'Show Clip in Bottom Bar', run: () => openBottomClipView(true) },
              { label: 'Copy', kbd: '⌘C', run: () => Promise.resolve(HX.copySessionSlots(t.id, si)).catch(() => {}) },
              { label: 'Cut', kbd: '⌘X', run: () => Promise.resolve(HX.cutSessionSlots(t.id, si)).catch(() => {}) },
              hasPasteableClipboard() && { label: 'Paste', kbd: '⌘V', run: () => Promise.resolve(HX.pasteToSession(t.id, si)).catch(() => {}) },
              { label: 'Rename Slot…', run: async () => {
                const next = typeof HX.promptDialog === 'function'
                  ? await HX.promptDialog({ title: 'Rename Clip Slot', label: 'Clip name:', value: s.name, confirmLabel: 'Rename' })
                  : (typeof prompt === 'function' ? prompt('Rename clip:', s.name) : null);
                if (next && next.trim()) { s.name = next.trim(); render(); }
              } },
              HX.askAIForSelection && { label: '✦ Ask AI about "' + s.name + '"…', run: () => HX.askAIForSelection({ kind: 'scene', sceneIndex: si, sceneName: sc.name, track: t }) },
              { label: 'Duplicate to Next Scene', run: () => { if (S.scenes[si + 1]) { S.scenes[si + 1].slots[slotIdx] = Object.assign({}, s); render(); HX.toast('Duplicated ' + s.name); } else HX.toast('No scene below'); } },
              { sep: true },
              { label: 'Remove Clip from Slot', danger: true, run: () => { sc.slots[slotIdx] = null; render(); HX.toast('Removed ' + s.name); } },
            ].filter(Boolean), s.name + ' slot actions');
          });
        } else {
          const stopDemo = () => { HX.select(t.id); HX.stopTrackClip(t.id); };
          el = h('div.slot.empty', { 'data-info': 'Empty slot · click to stop this track\'s clip' });
          el._launch = stopDemo;
          el.addEventListener('click', () => { selectedSlots.clear(); selectedSlots.add(key); selSlotAnchor = { tid: t.id, row: si }; focusKey = key; rove(); if (el.focus) el.focus({ preventScroll: true }); stopDemo(); });
          el.addEventListener('contextmenu', (e) => {
            e.preventDefault();
            if (!HX.openContextMenu) return;
            selectedSlots.clear(); selectedSlots.add(key); selSlotAnchor = { tid: t.id, row: si }; focusKey = key; rove();
            HX.select(t.id);
            HX.openContextMenu(e.clientX, e.clientY, [
              { header: t.name + ' · ' + sc.name },
              HX.askAIForSelection && { label: '✦ Ask AI to generate clip here…', run: () => HX.askAIForSelection({ kind: 'scene', sceneIndex: si, sceneName: sc.name, track: t }) },
              { sep: true },
              hasPasteableClipboard() && { label: 'Paste Here', kbd: '⌘V', run: () => Promise.resolve(HX.pasteToSession(t.id, si)).catch(() => {}) },
              { label: 'Insert Clip Here', run: () => { sc.slots[slotIdx] = { name: t.name + ' ' + sc.name, clipId: t.id + '_s' + si + '_' + Date.now() }; render(); } },
              { label: 'Stop Track', run: () => HX.stopTrackClip && HX.stopTrackClip(t.id) },
            ].filter(Boolean), 'Empty slot actions');
          });
        }
        bindSlotDrop(el, t, si, tracks, ti);
        cell(el, t, si, ti, t.name + ', slot ' + (si + 1) + ' (' + sc.name + '), ' + (s ? s.name : 'empty'));
        slotEls[key] = el;
        slotMeta[key] = { el, prog: el._prog || null, tid: t.id, row: si, isGroup: false };
        rowEl.append(el);
      });
      rets.forEach((rt) => {
        rowEl.append(h('div.slot.slot-return', {
          'data-tid': rt.id,
          'aria-hidden': 'true',
          onclick: () => HX.select && HX.select(rt.id),
        }));
      });
      const n = sc.slots.filter(Boolean).length;
      const hdrMeta = HX.parseSceneHeader(sc.name);
      const scn = h('div.scene' + (hdrMeta.bpm != null || hdrMeta.meter != null ? '.has-tempo' : '') + (currentSelectedScene() === si ? '.sel' : ''), {
        onclick: () => HX.launchScene(si),
        ondblclick: (e) => { e.stopPropagation(); editSceneName(scn, si, sc.name); },
        'data-info': 'Launch scene “' + sc.name + '” (' + n + ' clips) · drag to reorder · double-click to edit name/tempo/meter · keys 1–8',
      }, h('i.tri'), h('span.scene-name', null, sc.name), h('small', null, (sc.len / 4) + ' bars'));
      bindSceneDragAndMenu(scn, si, sc.name, sceneList.length);
      sceneEls[si] = scn; if (HX.autoSwitch) HX.autoSwitch.decorate(scn, si);
      cell(scn, null, si, totalCols, 'Launch scene ' + (si + 1) + ', ' + sc.name + ', ' + n + ' clip' + (n === 1 ? '' : 's'), 'scene:' + si);
      rowEl.append(scn);
      frag.append(rowEl);
    });
    stopRow(tracks, sceneList.length, () => Object.keys(S.launched).forEach(HX.stopTrackClip), '', frag, rets);
    flushBatch(grid, frag);
    fitSlotInk(grid);
    renderMix(tracks, rets);
    syncLaunch();
  }

  /* ── the engine's cue slots ── */
  const C = () => HX.cues;
  function renderEngine() {
    const tracks = C().columns(), rows = engineRowsCount();
    const rets = sessionReturns();
    const totalCols = tracks.length + rets.length;
    if (emptyHint) emptyHint.hidden = tracks.length > 0;
    if (root && root.style && root.style.setProperty) root.style.setProperty('--sg-scn-w', sceneColWidth() + 'px');
    grid.style.gridTemplateColumns = colTemplate(totalCols);
    grid.innerHTML = ''; slotEls = {}; slotMeta = {}; colHeadEls = {}; statusRefs = {}; sceneEls = {}; navEls = {};
    const frag = makeBatch(grid);
    const hdrRow = h('div.sg-row', { role: 'row' });
    tracks.forEach((t) => {
      const colH = makeColHead(t, t.name + ' · click to select, shift-click a range, ⌘-click one more (its regions show under the grid, to drag into a slot)');
      attachTrackColMenu(colH, t);
      hdrRow.append(colH);
    });
    rets.forEach((rt, ri) => {
      const retH = makeColHead(rt, rt.name + ' · Return ' + String.fromCharCode(65 + ri) + ' · click to select');
      attachReturnColMenu(retH, rt, ri);
      hdrRow.append(retH);
    });
    hdrRow.append(scenesHeaderCell());
    frag.append(hdrRow);
    for (let n = 0; n < rows; n++) {
      let filled = 0;
      const rowEl = h('div.sg-row', { role: 'row' });
      tracks.forEach((t, ti) => {
        const s = C().slot(t.id, n);
        const grp = t.isGroup && HX.groups && HX.groups.ofBus ? HX.groups.ofBus(t) : null;
        const grpMemSlots = grp
          ? (grp.members || []).map((m) => ({ tid: m.trackId, sl: C().slot(m.trackId, n) })).filter((x) => x.sl && !x.sl.empty)
          : [];
        const key = t.id + ':' + n;
        let el;
        if (s && !s.empty) {
          filled++;
          const cueId = 'cue:' + key;
          const isDeact = deactivatedSlots.has(key);
          const launchEng = () => {
            if (deactivatedSlots.has(key)) { HX.toast && HX.toast('Clip is deactivated — press 0 to activate', 2000); return; }
            HX.launch(t.id, n);
            if (selectOnLaunch()) selectSlotCell(el, t.id, n, cueId, { openClipView: false });
            else { focusKey = key; rove(); }
          };
          const launchBtn = h('button.slot-launch', {
            type: 'button', tabindex: '-1', 'aria-label': 'Launch ' + s.name,
            'data-info': 'Launch ' + s.name + ' (' + quantWords(s.quantize) + ')',
            onclick: (e) => { e.stopPropagation(); launchEng(); },
          }, h('i.tri'));
          const x = h('button.cue-x', { tabindex: '-1', 'aria-label': 'Clear the slot of ' + t.name, 'data-info': 'Clear this slot (the clip goes; the Arrangement is not touched) · Delete on the focused slot', onclick: (e) => { e.stopPropagation(); HX.cueClear(t.id, n); } }, '×');
          const hasFa = prop(s, 'followAction', 'follow_action', 'none') !== 'none';
          const progEl = h('i.prog');
          el = h('div.slot.clip' + (hasFa ? '.has-follow' : '') + (isDeact ? '.deactivated' : ''), { draggable: 'true', style: { '--c': t.color }, 'data-info': slotInfo(s) },
            launchBtn, h('span.slot-name', null, s.name), x, progEl);
          el._prog = progEl;
          el._launch = launchEng;
          el.addEventListener('dragstart', (e) => {
            const items = collectDragSlotItems(t.id, n, t.kind || null);
            activeSlotDrag = { trackId: t.id, slot: n, kind: t.kind || null, items };
            if (e.dataTransfer) {
              e.dataTransfer.setData('application/x-hx-cue-slot', JSON.stringify({ trackId: t.id, slot: n, kind: t.kind || null, items }));
              e.dataTransfer.setData('text/plain', s.name || '');
              e.dataTransfer.effectAllowed = 'copyMove';
            }
            el.classList.add('dragging');
          });
          el.addEventListener('dragend', () => { activeSlotDrag = null; el.classList.remove('dragging'); });
          el.addEventListener('click', (e) => {
            selectSlotCell(el, t.id, n, cueId, { shiftKey: !!e.shiftKey, modKey: !!(e.metaKey || e.ctrlKey), openClipView: true });
          });
          el.addEventListener('dblclick', (e) => {
            if (e.target && e.target.closest && e.target.closest('.slot-launch, .cue-x')) return;
            selectSlotCell(el, t.id, n, cueId, { openClipView: true, forceExpand: true });
          });
          el.addEventListener('contextmenu', (e) => {
            e.preventDefault();
            if (!HX.openContextMenu) return;
            selectSlotCell(el, t.id, n, cueId, { openClipView: false });
            HX.openContextMenu(e.clientX, e.clientY, [
              { header: s.name || (t.name + ' · Slot ' + (n + 1)) },
              { label: 'Launch Clip', run: launchEng },
              { label: 'Stop Track', run: () => HX.stopTrackClip && HX.stopTrackClip(t.id) },
              { label: deactivatedSlots.has(key) ? 'Activate Clip' : 'Deactivate Clip', kbd: '0', run: () => Promise.resolve(HX.toggleDeactivateSelectedSlots()).catch(() => {}) },
              { sep: true },
              { label: 'Show in Clip View', run: () => openBottomClipView(true) },
              { label: 'Copy', kbd: '⌘C', run: () => Promise.resolve(HX.copySessionSlots(t.id, n)).catch(() => {}) },
              { label: 'Cut', kbd: '⌘X', run: () => Promise.resolve(HX.cutSessionSlots(t.id, n)).catch(() => {}) },
              hasPasteableClipboard() && { label: 'Paste', kbd: '⌘V', run: () => Promise.resolve(HX.pasteToSession(t.id, n)).catch(() => {}) },
              n + 1 < MAX_SCENES && { label: 'Duplicate to Next Scene', run: () => Promise.resolve(HX.moveOrCopySlot(t.id, n, t.id, n + 1, true)).catch(() => {}) },
              { sep: true },
              { label: 'Clear Slot', kbd: '⌫', danger: true, run: () => HX.cueClear(t.id, n) },
            ].filter(Boolean), (s.name || 'Clip') + ' slot actions');
          });
        } else if (grpMemSlots.length > 0) {
          /* a member shown in its own column already counts its clip; a folded group's members count here */
          filled += grpMemSlots.filter((m) => HX.groups.hidden && HX.groups.hidden(HX.track(m.tid))).length;
          const lbl = grpMemSlots.length === 1 ? grpMemSlots[0].sl.name : (grpMemSlots.length + ' clips');
          const launchGrp = () => { HX.select(t.id); grpMemSlots.forEach((m) => HX.launch(m.tid, n)); };
          const launchBtn = h('button.slot-launch', {
            type: 'button', tabindex: '-1', 'aria-label': 'Launch ' + t.name + ' group scene ' + (n + 1),
            onclick: (e) => { e.stopPropagation(); launchGrp(); },
          }, h('i.tri'));
          const progEl = h('i.prog');
          el = h('div.slot.clip.group-slot', { style: { '--c': t.color }, 'data-info': t.name + ' group · click to launch all ' + grpMemSlots.length + ' member clip(s) in Scene ' + (n + 1) },
            launchBtn, h('span.slot-name', null, lbl), progEl);
          el._prog = progEl;
          el._launch = launchGrp;
          el.addEventListener('click', launchGrp);
        } else {
          const isIsoEmpty = noStopSlots.has(key) || !!(s && prop(s, 'cueIsolated', 'cue_isolated', false));
          const stopEng = () => {
            HX.select(t.id);
            if (isIsoEmpty && !grp) return;
            if (grp) (grp.members || []).forEach((m) => HX.stopTrackClip(m.trackId));
            else HX.stopTrackClip(t.id);
          };
          const isArmedEmpty = !!(t.arm && !grp && !isIsoEmpty);
          el = h('div.slot.empty' + (isIsoEmpty ? '.no-stop' : '') + (isArmedEmpty ? '.armed' : ''), { 'data-info': grp ? ('Empty slot · click to stop the clips of ' + t.name + '’s members · drop a region or an audio file here') : isArmedEmpty ? ('Armed empty slot on ' + t.name + ' · clip record ready') : isIsoEmpty ? ('Empty slot (stop button removed · scenes do not stop ' + t.name + ')') : ('Empty slot · click to stop ' + t.name + '’s clip · drop a region or an audio file here') });
          el._launch = stopEng;
          el.addEventListener('click', () => { selectedSlots.clear(); selectedSlots.add(key); selSlotAnchor = { tid: t.id, row: n }; focusKey = key; rove(); if (el.focus) el.focus({ preventScroll: true }); stopEng(); });
          if (!grp) {
            el.addEventListener('contextmenu', (e) => {
              e.preventDefault();
              if (!HX.openContextMenu) return;
              selectedSlots.clear(); selectedSlots.add(key); selSlotAnchor = { tid: t.id, row: n }; focusKey = key; rove();
              HX.select(t.id);
              HX.openContextMenu(e.clientX, e.clientY, [
                { header: t.name + ' · Slot ' + (n + 1) },
                hasPasteableClipboard() && { label: 'Paste Here', kbd: '⌘V', run: () => Promise.resolve(HX.pasteToSession(t.id, n)).catch(() => {}) },
                { label: 'Stop Track', run: () => HX.stopTrackClip && HX.stopTrackClip(t.id) },
                { label: isIsoEmpty ? 'Add Stop Button' : 'Remove Stop Button', run: () => Promise.resolve(setEmptyStopButton(t.id, n, !isIsoEmpty)).catch(() => {}) },
              ].filter(Boolean), 'Empty slot actions');
            });
          }
        }
        cell(el, t, n, ti, t.name + ', slot ' + (n + 1) + ', ' + (s && !s.empty ? s.name
          : grpMemSlots.length ? ('group, launches ' + grpMemSlots.length + ' member clip' + (grpMemSlots.length === 1 ? '' : 's')) : 'empty'));
        if (!grp) bindSlotDrop(el, t, n, tracks, ti);
        slotEls[key] = el;
        slotMeta[key] = { el, prog: el._prog || null, tid: t.id, row: n, isGroup: !!grp, grp };
        rowEl.append(el);
      });
      rets.forEach((rt) => {
        rowEl.append(h('div.slot.slot-return', {
          'data-tid': rt.id,
          'aria-hidden': 'true',
          onclick: () => HX.select && HX.select(rt.id),
        }));
      });
      const sName = sceneNames[n] || ('Scene ' + (n + 1));
      const hdrMeta = HX.parseSceneHeader(sName);
      const scn = h('div.scene' + (hdrMeta.bpm != null || hdrMeta.meter != null ? '.has-tempo' : '') + (currentSelectedScene() === n ? '.sel' : ''), {
        onclick: () => HX.launchScene(n),
        ondblclick: (e) => { e.stopPropagation(); editSceneName(scn, n, sName); },
        'data-info': 'Launch ' + sName + ' (' + filled + ' clips): every track’s clip in this row, on the bar · drag to reorder · double-click to edit · keys 1–8',
      }, h('i.tri'), h('span.scene-name', null, sName), h('small', null, filled ? filled + '' : ''));
      bindSceneDragAndMenu(scn, n, sName, rows);
      sceneEls[n] = scn; if (HX.autoSwitch) HX.autoSwitch.decorate(scn, n);
      cell(scn, null, n, totalCols, 'Launch ' + (sceneNames[n] ? sName : ('scene ' + (n + 1))) + ', ' + filled + ' clip' + (filled === 1 ? '' : 's'), 'scene:' + n);
      rowEl.append(scn);
      frag.append(rowEl);
    }
    stopRow(tracks, rows, () => HX.stopAllClips(), ' (on the bar)', frag, rets);
    flushBatch(grid, frag);
    fitSlotInk(grid);
    renderMix(tracks, rets);
    renderStrip();
    renderProps();
    syncLaunch();
  }
  const dragOk = (e, t, dstRow) => {
    const ty = Array.from((e.dataTransfer && e.dataTransfer.types) || []);
    if (ty.includes('application/x-hx-cue-slot')) {
      if (activeSlotDrag && Array.isArray(activeSlotDrag.items) && activeSlotDrag.items.length > 1 && t && Number.isInteger(dstRow)) {
        return !!planMultiSlotDrop(activeSlotDrag.trackId, activeSlotDrag.slot, activeSlotDrag.items, t.id, dstRow);
      }
      if (activeSlotDrag && activeSlotDrag.kind && t && t.kind && activeSlotDrag.kind !== t.kind) return false;
      return true;
    }
    return ty.includes('application/x-hx-region')
      || ((ty.includes('Files') || ty.includes('application/x-hypnomix-chat-card')) && t.kind === 'audio');
  };
  const quantWords = (q) => ({ none: 'at once', bar: 'on the next bar', '2bars': 'on the next 2 bars', '4bars': 'on the next 4 bars', '8bars': 'on the next 8 bars', half: 'on the next half bar', beat: 'on the next beat', eighth: 'on the next eighth', sixteenth: 'on the next sixteenth' })[q] || 'quantised';
  const styleWords = (st) => ({ oneshot: 'one-shot', retrigger: 'retrigger', gate: 'gate', toggle: 'toggle', repeat: 'repeat' })[st] || '';
  const loopWords = (s) => {
    const fa = prop(s, 'followAction', 'follow_action', 'none');
    return fa === 'again' ? 'loops' : fa === 'stop' ? 'plays once' : fa === 'none' ? 'no follow action' : 'then ' + fa;
  };
  const slotInfo = (s) => {
    const st = styleWords(prop(s, 'launchStyle', 'launch_style', ''));
    return s.name + ' · click or Enter to launch (' + quantWords(s.quantize) + (st ? ', ' + st : '') + ') · ' + loopWords(s) + ' · Delete clears';
  };
  const prop = (s, camel, snake, fallback) => (s && s[camel] !== undefined ? s[camel] : s && s[snake] !== undefined ? s[snake] : fallback);

  /* exact cue_set_props schema options and plain-English labels */
  const LAUNCH_STYLES = [
    ['oneshot', 'One-shot'], ['retrigger', 'Retrigger'], ['gate', 'Gate'],
    ['toggle', 'Toggle'], ['repeat', 'Repeat'],
  ];
  const QUANTIZES = [
    ['none', 'At once (none)'], ['sixteenth', '1/16'], ['eighth', '1/8'],
    ['beat', '1 beat'], ['half', '1/2 bar'], ['bar', '1 bar'],
    ['2bars', '2 bars'], ['4bars', '4 bars'], ['8bars', '8 bars'],
  ];
  const FOLLOW_ACTIONS = [
    ['none', 'None'], ['stop', 'Stop'], ['again', 'Loop (again)'],
    ['next', 'Next slot'], ['prev', 'Previous slot'], ['first', 'First slot'],
    ['last', 'Last slot'], ['jump', 'Jump to slot'],
  ];

  function selectedCue() {
    if (!engine || !S.ui.clipId || !String(S.ui.clipId).startsWith('cue:')) return null;
    const rest = String(S.ui.clipId).slice(4), i = rest.lastIndexOf(':');
    if (i < 0) return null;
    const tid = rest.slice(0, i), n = +rest.slice(i + 1);
    const s = C().slot(tid, n);
    if (!s || s.empty) return null;
    return { tid, n, slot: s, track: HX.track(tid) };
  }

  function renderProps() {
    if (!propsPanel) return;
    const act = document.activeElement, had = !!(act && propsPanel.contains(act));
    if (had && act.tagName === 'INPUT' && act.type !== 'checkbox') return;
    /* a rebuild keeps the keyboard where it was: the control with the same id, or the same jump button */
    const keep = had ? (act.id || (act.parentNode && act.parentNode.dataset && act.parentNode.dataset.prop ? act.parentNode.dataset.prop + ':' + act.textContent : '')) : '';
    const sel = selectedCue();
    if (!sel) { propsPanel.hidden = true; propsPanel.innerHTML = ''; dockPropsPanel(); return; }
    const { tid, n, slot: s, track: t } = sel;
    propsPanel.hidden = false;
    propsPanel.innerHTML = '';

    const send = (field, value) => HX.cueSetProps(tid, n, { [field]: value });
    const wrap = (id, label, ctl, info) => {
      const box = h('div.cue-prop', info ? { 'data-info': info } : null, h('label', { for: id }, label), ctl);
      return box;
    };
    const mkSelect = (id, field, opts, cur, info) => {
      const selEl = h('select', { id, 'data-prop': field }, ...opts.map(([v, txt]) => {
        const o = h('option', { value: v }, txt);
        if (v === cur) o.selected = true;
        return o;
      }));
      selEl.addEventListener('change', () => {
        /* the engine takes a jump only with its target slots, so picking jump sends both (the slot below by default) */
        if (selEl.value === 'jump') {
          const tk = field === 'follow_action' ? 'jump_targets' : 'jump_targets2';
          const had0 = prop(s, field === 'follow_action' ? 'jumpTargets' : 'jumpTargets2', tk, []);
          const tg = Array.isArray(had0) && had0.length ? had0 : [(n + 1) % Math.max(16, engineRowsCount())];
          HX.cueSetProps(tid, n, { [field]: 'jump', [tk]: tg });
        } else send(field, selEl.value);
      });
      return selEl;
    };
    const mkNum = (id, field, val, min, max, step, opts) => {
      const o = opts || {};
      const inp = h('input', { id, type: 'number', 'data-prop': field, value: val == null ? '' : String(val), min: String(min), max: String(max), step: String(step) });
      inp.addEventListener('change', () => {
        const raw = Number(inp.value);
        if (!Number.isFinite(raw) || (o.exclusiveMin && raw <= min) || (!o.exclusiveMin && raw < min) || raw > max) {
          inp.value = val == null ? '' : String(val);
          return;
        }
        const v = o.integer ? Math.round(raw) : raw;
        inp.value = String(v);
        send(field, v);
      });
      return inp;
    };
    const mkJumps = (field, cur) => {
      const nSlots = Math.max(16, Math.min(MAX_SCENES, engineRowsCount()));
      const set = new Set((Array.isArray(cur) ? cur : []).filter((x) => Number.isInteger(x) && x >= 0 && x <= MAX_SCENE_IDX));
      const row = h('div.cue-jumps', { 'data-prop': field, role: 'group', 'aria-label': field === 'jump_targets' ? 'Jump target slots' : 'Second jump target slots' });
      for (let i = 0; i < nSlots; i++) {
        const on = set.has(i);
        const btn = h('button.cue-jump', { type: 'button', 'aria-pressed': String(on), 'aria-label': 'Slot ' + (i + 1) }, String(i + 1));
        btn.addEventListener('click', () => {
          const next = new Set(set);
          if (next.has(i)) next.delete(i); else next.add(i);
          if (!next.size) { HX.toast('A jump needs at least one slot to jump to', 2600); return; }
          /* the engine reads jump targets only with their jump follow action, so both go in the one call */
          HX.cueSetProps(tid, n, { [field === 'jump_targets' ? 'follow_action' : 'follow_action2']: 'jump', [field]: Array.from(next).sort((a, b) => a - b) });
        });
        row.append(btn);
      }
      return row;
    };

    const head = h('div.cue-props-head', null,
      h('i', { style: { background: (t && t.color) || 'var(--acc)' } }),
      (t ? t.name + ' · ' : '') + 'Slot ' + (n + 1),
      h('small', null, s.name || ''));

    const gridEl = h('div.cue-props-grid');

    /* name */
    const nameInp = h('input', { id: 'cuePropName', type: 'text', 'data-prop': 'name', value: s.name || '' });
    nameInp.addEventListener('change', () => { if (nameInp.value !== (s.name || '')) send('name', nameInp.value); });
    gridEl.append(wrap('cuePropName', 'Name', nameInp, 'Clip name in this slot'));

    /* launch_style */
    const launchStyle = prop(s, 'launchStyle', 'launch_style', 'oneshot');
    gridEl.append(wrap('cuePropStyle', 'Launch style', mkSelect('cuePropStyle', 'launch_style', LAUNCH_STYLES, launchStyle), 'How pressing the slot behaves'));

    /* quantize */
    const quantize = prop(s, 'quantize', 'quantize', 'bar');
    gridEl.append(wrap('cuePropQuant', 'Launch quantise', mkSelect('cuePropQuant', 'quantize', QUANTIZES, quantize), 'When the clip starts after you trigger it'));

    /* follow_action */
    const followAction = prop(s, 'followAction', 'follow_action', 'none');
    gridEl.append(wrap('cuePropFollow', 'Follow action', mkSelect('cuePropFollow', 'follow_action', FOLLOW_ACTIONS, followAction), 'What happens after the clip finishes'));

    if (followAction === 'jump') {
      gridEl.append(h('div.cue-prop', { 'data-info': 'Slots this clip can jump to (1–16)' }, h('label', null, 'Jump targets'), mkJumps('jump_targets', prop(s, 'jumpTargets', 'jump_targets', []))));
    }

    if (followAction !== 'none') {
      const followAction2 = prop(s, 'followAction2', 'follow_action2', 'none');
      gridEl.append(wrap('cuePropFollow2', 'Second follow action', mkSelect('cuePropFollow2', 'follow_action2', FOLLOW_ACTIONS, followAction2), 'Optional alternative follow action'));
      if (followAction2 === 'jump') {
        gridEl.append(h('div.cue-prop', { 'data-info': 'Slots the second follow action can jump to (1–16)' }, h('label', null, 'Second jump targets'), mkJumps('jump_targets2', prop(s, 'jumpTargets2', 'jump_targets2', []))));
      }
      if (followAction2 !== 'none') {
        const prob = prop(s, 'followProbability', 'follow_probability', 0);
        gridEl.append(wrap('cuePropProb', 'Second action chance %', mkNum('cuePropProb', 'follow_probability', prob, 0, 100, 1), 'Chance (0–100%) that the second follow action is taken instead of the first'));
      }
      const count = prop(s, 'followCount', 'follow_count', 1);
      gridEl.append(wrap('cuePropCount', 'Follow after (plays)', mkNum('cuePropCount', 'follow_count', count, 1, 128, 1, { integer: true }), 'Number of plays (1–128) before the follow action runs'));
      /* the engine reports useFollowLength and followLength {bars, beats, sixteenths}; 0 means the clip's own length */
      const lenBars = prop(s, 'followLengthBars', 'follow_length_bars', s.useFollowLength && s.followLength ? s.followLength.bars : 0);
      gridEl.append(wrap('cuePropLenBars', 'Follow length (bars)', mkNum('cuePropLenBars', 'follow_length_bars', lenBars, 0, 1024, 1, { integer: true }), 'Length in bars before following (0 = clip length)'));
      const lenBeats = prop(s, 'followLengthBeats', 'follow_length_beats', s.useFollowLength && s.followLength ? (s.followLength.beats || 0) : 0);
      gridEl.append(wrap('cuePropLenBeats', 'Follow length (beats)', mkNum('cuePropLenBeats', 'follow_length_beats', lenBeats, 0, 15, 1, { integer: true }), 'Additional beats before follow action fires'));
      const len16 = prop(s, 'followLengthSixteenths', 'follow_length_sixteenths', s.useFollowLength && s.followLength ? (s.followLength.sixteenths || 0) : 0);
      gridEl.append(wrap('cuePropLen16', 'Follow length (16ths)', mkNum('cuePropLen16', 'follow_length_sixteenths', len16, 0, 15, 1, { integer: true }), 'Additional sixteenth notes before follow action fires'));
    }

    /* gain_db */
    const gainDb = prop(s, 'gainDb', 'gain_db', 0);
    gridEl.append(wrap('cuePropGain', 'Gain (dB)', mkNum('cuePropGain', 'gain_db', gainDb, -60, 12, 0.5), 'Clip gain in decibels (-60 to +12 dB)'));

    /* Session Clip View Pitch (semitones / cents) & Loop Start / End via cue_set_props */
    const semiVal = prop(s, 'semitones', 'semitones', 0);
    gridEl.append(wrap('cuePropSemi', 'Pitch (st)', mkNum('cuePropSemi', 'semitones', semiVal, -48, 48, 1, { integer: true }), 'Transpose Session clip pitch (-48 to +48 semitones)'));
    const centsVal = prop(s, 'cents', 'cents', 0);
    gridEl.append(wrap('cuePropCents', 'Detune (¢)', mkNum('cuePropCents', 'cents', centsVal, -50, 50, 1, { integer: true }), 'Fine-tune Session clip pitch (-50 to +50 cents)'));
    const loopStartVal = prop(s, 'loopStartBeats', 'loop_start_beats', 0);
    gridEl.append(wrap('cuePropLoopStart', 'Loop Start (beats)', mkNum('cuePropLoopStart', 'loop_start_beats', loopStartVal, 0, 4096, 0.25), 'Session clip loop start position in beats'));
    const loopEndVal = prop(s, 'loopEndBeats', 'loop_end_beats', prop(s, 'beats', 'beats', 4));
    gridEl.append(wrap('cuePropLoopEnd', 'Loop End (beats)', mkNum('cuePropLoopEnd', 'loop_end_beats', loopEndVal, 0.25, 4096, 0.25), 'Session clip loop end position in beats'));

    /* stretchable, tempo, beats */
    const stretchable = !!prop(s, 'stretchable', 'stretchable', false);
    const stretchCb = h('input', { id: 'cuePropStretch', type: 'checkbox', 'data-prop': 'stretchable' });
    stretchCb.checked = stretchable;
    stretchCb.addEventListener('change', () => send('stretchable', stretchCb.checked));
    gridEl.append(wrap('cuePropStretch', 'Time-stretch', stretchCb, 'Match the clip to the session tempo'));

    if (stretchable) {
      const tempo = prop(s, 'tempo', 'tempo', S.session.tempo || 120);
      gridEl.append(wrap('cuePropTempo', 'Clip tempo (BPM)', mkNum('cuePropTempo', 'tempo', tempo, 20, 400, 0.5), 'Original tempo of the clip (20–400 BPM)'));
      /* cue_list reports beats for an audio clip only; a MIDI clip's box starts empty */
      const beats = prop(s, 'beats', 'beats', null);
      gridEl.append(wrap('cuePropBeats', 'Length (beats)', mkNum('cuePropBeats', 'beats', beats, 0, 4096, 0.25, { exclusiveMin: true }), 'Clip length in beats (must be greater than 0, up to 4096)'));
    }

    /* cue_isolated */
    const isolated = !!prop(s, 'cueIsolated', 'cue_isolated', false);
    const isoCb = h('input', { id: 'cuePropIso', type: 'checkbox', 'data-prop': 'cue_isolated' });
    isoCb.checked = isolated;
    isoCb.addEventListener('change', () => send('cue_isolated', isoCb.checked));
    gridEl.append(wrap('cuePropIso', 'Isolate from scenes', isoCb, 'Keep this slot from being triggered or stopped by scenes'));

    propsPanel.append(head, gridEl);
    scheduleDockProps();
    if (keep) {
      const ci = keep.indexOf(':');
      let to = ci < 0 ? propsPanel.querySelector('#' + keep) : null;
      if (ci >= 0) {
        const row = propsPanel.querySelector('[data-prop="' + keep.slice(0, ci) + '"]');
        to = row ? Array.from(row.children).find((b) => b.textContent === keep.slice(ci + 1)) : null;
      }
      if (to && to.focus) to.focus();
    }
  }

  function fmtRemTime(sec) {
    const s = Math.max(0, Math.ceil(Number(sec) || 0));
    const m = Math.floor(s / 60);
    const r = s % 60;
    return m + ':' + (r < 10 ? '0' : '') + r;
  }
  function isSlotPlayingState(st) {
    return st === 'running' || st === 'waiting_to_stop' || st === 'waiting_to_switch' || st === 'stopping' || st === 'waiting_for_retrigger';
  }
  function isSlotQueuedState(s) {
    const st = s && s.state;
    return !!(s && s.queued) || st === 'waiting_to_start' || st === 'waiting_for_retrigger';
  }
  function isSlotRecordingState(s) {
    const st = s && s.state;
    return st === 'recording' || !!(s && (s.recording || s.recordState === 'recording'));
  }
  function slotStaticMeta(tid, n, s) {
    const tempo = (S.session && Number(S.session.tempo)) || 120;
    const reg = HX.resolveCueSourceRegion ? HX.resolveCueSourceRegion(tid, n, s) : null;
    const srcMeta = HX.cueSources && HX.cueSources[tid + ':' + n];
    let lengthBeats = Number(s.beats) > 0 ? Number(s.beats)
      : Number(s.lengthBeats) > 0 ? Number(s.lengthBeats)
      : (reg && Number(reg.len) > 0) ? Number(reg.len)
      : (srcMeta && Number(srcMeta.len) > 0) ? Number(srcMeta.len)
      : Number(s.lengthSeconds) > 0 ? Number(s.lengthSeconds) * (tempo / 60)
      : (S.sceneBeats && Number(S.sceneBeats[n]) > 0) ? Number(S.sceneBeats[n])
      : null;
    if (lengthBeats != null && (!Number.isFinite(lengthBeats) || lengthBeats <= 0)) lengthBeats = null;
    const lengthSec = Number(s.lengthSeconds) > 0
      ? Number(s.lengthSeconds)
      : (lengthBeats != null && lengthBeats > 0 ? (lengthBeats * 60) / tempo : null);
    const fa = prop(s, 'followAction', 'follow_action', 'none');
    const ls = prop(s, 'launchStyle', 'launch_style', 'oneshot');
    const looping = s.looping !== undefined ? !!s.looping : (s.loop !== undefined ? !!s.loop : (fa === 'again' || ls === 'repeat' || (fa === 'none' && ls !== 'oneshot')));
    return {
      lengthBeats: lengthBeats != null ? Math.round(lengthBeats * 100) / 100 : null,
      lengthSec,
      looping,
    };
  }
  function slotPlaybackInfo(tid, n, s, beat, nowOverride, preMeta) {
    if (!engine) {
      const L = S.launched && S.launched[tid];
      if (!L || L.queued || L.scene !== n) return null;
      const lenB = Math.max(0.25, Number(L.len) || 16);
      const b = Number.isFinite(Number(beat)) ? Number(beat) : (typeof HX.pos === 'function' ? Number(HX.pos()) || 0 : 0);
      const elapsedB = Math.max(0, b - (Number(L.startBeat) || 0));
      const fraction = ((elapsedB % lenB) / lenB + 1) % 1;
      const playCount = Math.floor(elapsedB / lenB) + 1;
      const tempo = (S.session && Number(S.session.tempo)) || 120;
      const lengthSec = (lenB * 60) / tempo;
      return { fraction, lengthSec, lengthBeats: lenB, remainingSec: Math.max(0, lengthSec * (1 - fraction)), looping: true, playCount };
    }
    if (C() && C().error) return null;
    if (!s || s.empty || !isSlotPlayingState(s.state)) return null;
    const meta = preMeta || slotStaticMeta(tid, n, s);
    const { lengthBeats, lengthSec, looping } = meta;
    const key = tid + ':' + n;
    const now = nowOverride != null ? nowOverride : (typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now());
    let ps = slotPlayState[key];
    if (!ps) { ps = { startedAt: now, lastNow: now, lastIncAt: now, elapsedMs: 0, lastFrac: null, count: 1 }; slotPlayState[key] = ps; }
    const rolling = !!(C() && !C().error && (C().rolling || (HX.T && HX.T.playing)));
    let fraction = (C() && typeof C().fraction === 'function') ? C().fraction(s) : null;
    if (fraction == null || !Number.isFinite(fraction)) {
      const rawPos = s.progress != null && Number.isFinite(Number(s.progress))
        ? Number(s.progress)
        : (s.positionFraction != null && Number.isFinite(Number(s.positionFraction)) ? Number(s.positionFraction) : null);
      if (rawPos != null) {
        const dt = (rolling && C().at && lengthSec != null && lengthSec > 0) ? Math.max(0, (now - C().at) / 1000) : 0;
        const f = rawPos + (lengthSec != null && lengthSec > 0 ? dt / lengthSec : 0);
        fraction = looping ? ((f % 1) + 1) % 1 : Math.min(1, Math.max(0, f));
      } else if (lengthSec != null && lengthSec > 0) {
        if (rolling) ps.elapsedMs += Math.max(0, now - ps.lastNow);
        const dt = ps.elapsedMs / 1000;
        const f = dt / lengthSec;
        fraction = looping ? ((f % 1) + 1) % 1 : Math.min(1, Math.max(0, f));
      } else {
        fraction = null;
      }
    }
    ps.lastNow = now;
    let playCount;
    if (Number(s.playCount) > 0) playCount = Math.floor(Number(s.playCount));
    else if (Number(s.loopCount) > 0) playCount = Math.floor(Number(s.loopCount));
    else {
      if (fraction != null && ps.lastFrac != null && fraction < ps.lastFrac - 0.35 && lengthSec != null && lengthSec > 0) {
        if (now - ps.lastIncAt >= lengthSec * 600) {
          ps.count += 1;
          ps.lastIncAt = now;
        }
      }
      if (fraction != null) ps.lastFrac = fraction;
      playCount = ps.count;
    }
    const remainingSec = (lengthSec != null && fraction != null) ? Math.max(0, lengthSec * (1 - fraction)) : null;
    return { fraction, lengthSec, lengthBeats, remainingSec, looping, playCount };
  }
  function paintStatusRef(ref, info) {
    if (!ref) return;
    if (!info) {
      if (ref._active) {
        ref._active = false;
        ref._aria = '';
        ref.cell.classList.remove('playing', 'group-playing');
        if (ref.info && ref.info.dataset) ref.info.dataset.mode = '';
        if (ref.sr) ref.sr.textContent = '';
      }
      return;
    }
    const mode = ref.isGroup ? 'group' : (info.looping ? 'loop' : 'oneshot');
    if (!ref._active || ref._mode !== mode) {
      ref._active = true;
      ref._mode = mode;
      ref.cell.classList.add('playing');
      ref.cell.classList.toggle('group-playing', !!ref.isGroup);
      if (ref.info && ref.info.dataset) ref.info.dataset.mode = mode;
    }
    const hasFrac = info.fraction != null && Number.isFinite(Number(info.fraction));
    const frac = hasFrac ? Math.max(0, Math.min(1, Number(info.fraction))) : 0;
    let srTxt = 'Playing';
    if (mode === 'loop' || mode === 'group') {
      const deg = (frac * 360).toFixed(1) + 'deg';
      if (ref._deg !== deg && ref.pie && ref.pie.style && ref.pie.style.setProperty) {
        ref._deg = deg;
        ref.pie.style.setProperty('--pie-deg', deg);
      }
      if (mode === 'loop') {
        const cntTxt = String(info.playCount || 1);
        if (ref._cnt !== cntTxt && ref.cnt) { ref._cnt = cntTxt; ref.cnt.textContent = cntTxt; }
        const lenTxt = info.lengthBeats != null ? String(Math.round(info.lengthBeats)) : '\u2014';
        if (ref._len !== lenTxt && ref.len) { ref._len = lenTxt; ref.len.textContent = lenTxt; }
        srTxt = 'Playing loop ' + cntTxt + (info.lengthBeats != null ? (', ' + lenTxt + ' beats') : '');
      }
    } else {
      const pct = hasFrac ? (frac * 100).toFixed(1) + '%' : '0%';
      if (ref._bw !== pct && ref.barFill && ref.barFill.style) { ref._bw = pct; ref.barFill.style.width = pct; }
      const remTxt = info.remainingSec != null ? fmtRemTime(info.remainingSec) : '\u2014';
      if (ref._rem !== remTxt && ref.rem) { ref._rem = remTxt; ref.rem.textContent = remTxt; }
      srTxt = 'Playing' + (info.remainingSec != null ? (', ' + remTxt + ' remaining') : '');
    }
    if (ref._aria !== srTxt && ref.sr) {
      ref._aria = srTxt;
      ref.sr.textContent = srTxt;
    }
  }

  /* the stop buttons & Ableton-style Track Status fields under the grid: one per track, and Stop all under the scenes */
  function stopRow(tracks, row, stopAll, when, target, returns) {
    const out = target || grid;
    const rets = Array.isArray(returns) ? returns : [];
    const rowEl = h('div.sg-row', { role: 'row' });
    tracks.forEach((t, ti) => {
      const isGrp = !!(t.isGroup || (HX.groups && HX.groups.ofBus && HX.groups.ofBus(t)));
      const stopSq = h('b.stop-sq', { 'aria-hidden': 'true' });
      const cntEl = h('span.tstat-cnt', { 'aria-hidden': 'true' });
      const pieEl = h('i.tstat-pie', { 'aria-hidden': 'true' });
      const lenEl = h('span.tstat-len', { 'aria-hidden': 'true' });
      const barFill = h('i.tstat-bar-fill');
      const barEl = h('span.tstat-bar', { 'aria-hidden': 'true' }, barFill);
      const remEl = h('span.tstat-rem', { 'aria-hidden': 'true' });
      const srId = 'tstat-sr-' + String(t.id).replace(/[^a-zA-Z0-9_-]/g, '_');
      const srEl = h('span.sr-only', { id: srId });
      const infoEl = h('span.tstat-info', null, cntEl, pieEl, lenEl, barEl, remEl, srEl);
      const stopFn = () => {
        const grp = HX.groups && HX.groups.ofBus && HX.groups.ofBus(t);
        if (grp && Array.isArray(grp.members) && grp.members.length) grp.members.forEach((m) => HX.stopTrackClip(m.trackId));
        else HX.stopTrackClip(t.id);
      };
      const el = h('div.stoprow.tstat', { 'aria-describedby': srId, onclick: stopFn, 'data-info': 'Track status & stop ' + t.name + ' clip' + (when || '') }, stopSq, infoEl);
      el._launch = stopFn;
      cell(el, null, row, ti, 'Stop the clip of ' + t.name, 'stop:' + t.id);
      statusRefs[t.id] = { cell: el, stopSq, info: infoEl, cnt: cntEl, pie: pieEl, len: lenEl, bar: barEl, barFill, rem: remEl, sr: srEl, isGroup: isGrp, _active: false, _mode: '', _aria: '' };
      rowEl.append(el);
    });
    rets.forEach((rt) => {
      rowEl.append(h('div.stoprow.stoprow-return', {
        'data-tid': rt.id,
        'aria-hidden': 'true',
      }));
    });
    const allSq = h('b.stop-sq', { 'aria-hidden': 'true' });
    const allBadge = h('span.tstat-all-cnt', { id: 'tstat-all-sr' });
    const all = h('div.stoprow.tstat.stoprow-all', { 'aria-describedby': 'tstat-all-sr', onclick: stopAll, 'data-info': 'Stop all clips' + (when || '') }, allSq, allBadge);
    all._launch = stopAll;
    cell(all, null, row, tracks.length + rets.length, 'Stop all clips', 'stop:all');
    statusRefs.__all = { cell: all, stopSq: allSq, badge: allBadge, _cnt: -1 };
    rowEl.append(all);
    out.append(rowEl);
  }
  function cell(el, t, row, col, label, key) {
    el.dataset.key = key || t.id + ':' + row;
    if (t) el.dataset.tid = t.id;
    el.classList.add('cell-k');
    navEls[el.dataset.key] = el;
    el.dataset.label = label;
    el.setAttribute('role', 'gridcell');
    el.setAttribute('aria-label', label);
    el.tabIndex = -1;
    (cells[row] || (cells[row] = []))[col] = el;
  }
  /* Keep inner helper buttons (launch triangle, clear x, scene-fa-btn, cue-rec-btn) out of Tab order
     so the grid body preserves strictly one roving Tab stop (R2-6). */
  function keepInnerButtonsOutOfTabOrder(cellEl) {
    if (!cellEl) return;
    const kids = cellEl.children || cellEl.kids;
    if (!kids) return;
    for (let i = 0; i < kids.length; i++) {
      const ch = kids[i];
      if (!ch) continue;
      if (String(ch.tagName || ch.tag || '').toUpperCase() === 'BUTTON' && ch.tabIndex !== -1) {
        ch.tabIndex = -1;
        if (ch.setAttribute) ch.setAttribute('tabindex', '-1');
      }
    }
  }
  /* one slot holds the Tab stop: the one last focused, else the first */
  function rove() {
    let keep = focusKey && navEls[focusKey];
    if (!keep) { keep = cells[0] && cells[0][0]; focusKey = keep ? keep.dataset.key : null; }
    for (const k in navEls) {
      navEls[k].tabIndex = navEls[k] === keep ? 0 : -1;
      keepInnerButtonsOutOfTabOrder(navEls[k]);
    }
  }
  /* a region chip picked by keyboard (or a click): Enter on a slot puts it there, the same call as a drop */
  function setPick(p) {
    pick = p;
    if (strip) strip.querySelectorAll('.cue-chip').forEach((c) => c.setAttribute('aria-pressed', String(!!(p && c.getAttribute('data-rid') === p.regionId))));
  }
  function where(el) {
    for (let r = 0; r < cells.length; r++) { const c = (cells[r] || []).indexOf(el); if (c >= 0) return [r, c]; }
    return null;
  }
  function inMapMode() {
    return !!((HX.keyMap && typeof HX.keyMap.isMode === 'function' && HX.keyMap.isMode())
      || (HX.midiMap && typeof HX.midiMap.isMapMode === 'function' && HX.midiMap.isMapMode()));
  }
  /* ── Consolidate Time to New Scene (Arrangement → Session) ── */
  HX.consolidateTimeToNewScene = async function (opts) {
    const o = opts || {};
    const sess = S.session;
    if (!sess || !Array.isArray(sess.tracks)) return false;
    const loop = sess.loop;
    const selHit = S.ui && S.ui.clipId && HX.findClip ? HX.findClip(S.ui.clipId) : null;
    const startBeat = typeof o.startBeat === 'number'
      ? Math.max(0, o.startBeat)
      : (loop && loop.on && typeof loop.start === 'number' ? loop.start : (selHit && selHit.clip ? selHit.clip.start : 0));
    const endBeat = typeof o.endBeat === 'number' && o.endBeat > startBeat
      ? o.endBeat
      : (loop && loop.on && typeof loop.end === 'number' && loop.end > startBeat ? loop.end : (selHit && selHit.clip ? (selHit.clip.start + (selHit.clip.len || 4)) : (startBeat + 16)));
    const spanBeats = Math.max(0.25, endBeat - startBeat);
    const barAt = (b) => (HX.barOf ? HX.barOf(b) : b / 4 + 1);
    const barStart = Math.floor(barAt(startBeat));
    const barEnd = Math.max(barStart, Math.ceil(barAt(endBeat) - 1));
    const sceneName = o.name || ('Bars ' + barStart + '–' + barEnd);

    const matches = [];
    sess.tracks.forEach((t, ti) => {
      if (!t || t.isMaster || t.isReturn || t.isGroup) return;
      const overlapping = (t.clips || []).filter((c) => c && !c.muted && (c.start + (c.len || 0)) > startBeat + 1e-4 && c.start < endBeat - 1e-4);
      if (overlapping.length) {
        overlapping.sort((a, b) => a.start - b.start);
        matches.push({ track: t, trackIdx: ti, clip: overlapping[0], all: overlapping });
      }
    });
    if (!matches.length) {
      HX.toast && HX.toast('No Arrangement clips overlap bars ' + barStart + '–' + barEnd, 2800);
      return false;
    }

    if (!live()) {
      S.scenes = S.scenes || [];
      if (S.scenes.length >= MAX_SCENES) {
        HX.toast && HX.toast('Maximum ' + MAX_SCENES + ' scenes reached', 3000);
        return false;
      }
      const beforeSnap = captureDemoGridSnapshot();
      const ins = S.scenes.length;
      const slots = sess.tracks.map(() => null);
      matches.forEach(({ track, trackIdx, clip }) => {
        const offset = Math.max(0, startBeat - (clip.start || 0));
        slots[trackIdx] = {
          name: clip.name || track.name,
          clipId: clip.id,
          len: spanBeats,
          loopStartBeats: offset,
          loopEndBeats: offset + spanBeats,
          clip: Object.assign({}, clip, { len: spanBeats }),
        };
      });
      S.scenes.push({ name: sceneName, len: spanBeats, loopable: true, slots });
      saveGridState();
      const afterSnap = captureDemoGridSnapshot();
      pushGridUndo('Consolidate Time to Scene ' + (ins + 1), () => restoreDemoGridSnapshot(beforeSnap), () => restoreDemoGridSnapshot(afterSnap));
      render();
      HX.toast && HX.toast('Consolidated ' + matches.length + ' clip' + (matches.length === 1 ? '' : 's') + ' into "' + sceneName + '" (Scene ' + (ins + 1) + ')', 2800);
      return { sceneIndex: ins, count: matches.length, name: sceneName };
    }

    return enqueueCueEdit(async (tok) => {
      const lastFilled = engineLastFilledRow();
      const ins = Math.min(MAX_SCENE_IDX, lastFilled + 1);
      if (lastFilled >= MAX_SCENE_IDX) {
        HX.toast && HX.toast('All ' + MAX_SCENES + ' engine scene rows are full', 3200);
        return false;
      }
      const beforeSnap = captureEngineGridSnapshot();
      const nextRows = Math.min(MAX_SCENES, Math.max(engineRowsCount(), ins + 1));
      minEngineRows = nextRows;
      if (C()) C().rows = nextRows;
      const jobs = matches.map(({ track, clip }) => {
        const offset = Math.max(0, startBeat - (clip.start || 0));
        return {
          tid: track.id,
          slot: ins,
          src: {
            regionId: clip.id,
            props: {
              name: clip.name || track.name,
              beats: spanBeats,
              loop_start_beats: offset,
              loop_end_beats: offset + spanBeats,
              launch_style: 'oneshot',
              follow_action: 'again',
              quantize: 'bar',
            },
          },
        };
      });
      await runSlotBatch(jobs, tok);
      assertEditAlive(tok);
      sceneNames[ins] = sceneName;
      S.sceneBeats = S.sceneBeats || {};
      S.sceneBeats[ins] = spanBeats;
      await persistSceneNamesRange(ins, ins, tok);
      saveGridState();
      const afterSnap = captureEngineGridSnapshot();
      pushGridUndo('Consolidate Time to Scene ' + (ins + 1),
        (utok) => restoreEngineGridSnapshot(beforeSnap, null, utok),
        (utok) => restoreEngineGridSnapshot(afterSnap, null, utok));
      if (C() && C().kick) C().kick();
      render();
      HX.toast && HX.toast('Consolidated ' + matches.length + ' clip' + (matches.length === 1 ? '' : 's') + ' into "' + sceneName + '" (Scene ' + (ins + 1) + ')', 2800);
      return { sceneIndex: ins, count: matches.length, name: sceneName };
    }, { structural: true });
  };

  function toggleEmptyStopShortcut(el) {
    const targets = [];
    if (selectedSlots.size > 0) {
      selectedSlots.forEach((k) => {
        const slotEl = slotEls[k];
        if (slotEl && slotEl.classList.contains('slot') && slotEl.classList.contains('empty') && !slotEl.classList.contains('group-slot')) {
          const p = parseSlotKey(k);
          if (p) targets.push({ tid: p.tid, row: p.row, key: k, noStop: slotEl.classList.contains('no-stop') || noStopSlots.has(k) });
        }
      });
    }
    if (!targets.length && el && el.classList && el.classList.contains('slot') && el.classList.contains('empty') && !el.classList.contains('group-slot')) {
      const p = parseSlotKey(el.dataset && el.dataset.key);
      if (p) targets.push({ tid: p.tid, row: p.row, key: el.dataset.key, noStop: el.classList.contains('no-stop') || noStopSlots.has(el.dataset.key) });
    }
    if (!targets.length) return false;
    const allNoStop = targets.every((t) => t.noStop);
    const nextNoStop = !allNoStop;
    targets.forEach((t) => { Promise.resolve(setEmptyStopButton(t.tid, t.row, nextNoStop)).catch(() => {}); });
    return true;
  }

  function slotKey(e) {
    if (inMapMode()) return;
    const el = e.target;
    if (!el.classList || !el.classList.contains('cell-k')) return;
    const k = e.key;
    /* ⌘E / Ctrl+E on empty Session slots toggles Stop Button (Ableton Live parity) */
    if ((e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && String(k).toLowerCase() === 'e') {
      if (toggleEmptyStopShortcut(el)) {
        e.preventDefault();
        e.stopPropagation();
        return;
      }
    }
    if (e.altKey || e.metaKey) return;
    /* Ctrl+ArrowUp / Ctrl+ArrowDown reorders the focused scene (Live 12 Spec 12.2) */
    if (e.ctrlKey) {
      if ((k === 'ArrowUp' || k === 'ArrowDown') && !e.repeat) {
        const atCtrl = where(el);
        if (atCtrl) {
          const rIdx = atCtrl[0];
          const maxR = engine ? engineRowsCount() : (S.scenes ? S.scenes.length : 0);
          if (rIdx >= 0 && rIdx < maxR) {
            const dst = k === 'ArrowUp' ? rIdx - 1 : rIdx + 1;
            if (dst >= 0 && dst < maxR) {
              e.preventDefault(); e.stopPropagation();
              Promise.resolve(HX.reorderScene(rIdx, dst)).catch(() => {});
            }
          }
        }
      }
      return;
    }
    /* Space launches only when the user Tabbed into the grid; after a mouse click, Space stays play/pause transport.
       Arrows, Home/End/PageUp/PageDown, Enter, 0, Delete/Backspace and Escape always work on the focused grid cell. */
    if (k === ' ' && HX.keyboardFocus && !HX.keyboardFocus()) return;
    const at = where(el); if (!at) return;
    let r = at[0], c = at[1];
    if (k === '0' && !e.repeat) {
      e.preventDefault(); e.stopPropagation();
      Promise.resolve(HX.toggleDeactivateSelectedSlots()).catch(() => {});
      return;
    }
    if (k === 'Escape' && pick) { e.preventDefault(); e.stopPropagation(); setPick(null); HX.toast('Let go of the region'); return; }
    if (k === 'Enter' && pick && el.classList.contains('slot') && engine) {
      e.preventDefault(); e.stopPropagation();
      if (e.repeat) return;
      const p = pick, tid = el.dataset.tid, n = +el.dataset.key.slice(el.dataset.key.lastIndexOf(':') + 1);
      setPick(null);
      HX.cuePut(tid, n, p.regionId);                   /* the same call, toasts and unsaved mark as a drop on the slot */
      return;
    }
    if (k === 'Enter' || k === ' ') {
      e.preventDefault(); e.stopPropagation();
      if (!e.repeat) {
        if (typeof el._launch === 'function') el._launch();
        else el.click();
      }
      return;
    }
    if (k === 'Delete' || k === 'Backspace') {
      e.preventDefault(); e.stopPropagation();
      if (e.repeat) return;
      const x = el.querySelector('.cue-x');
      if (x) x.click();                                /* the slot's own ×: the same call, toast and unsaved mark */
      else if (el.classList.contains('clip')) HX.toast('Slots are cleared on the engine (the demo song keeps its clips)');
      return;
    }
    const row = (i) => cells[i] || [];
    if (k === 'ArrowUp') r = Math.max(0, r - 1);
    else if (k === 'ArrowDown') r = Math.min(cells.length - 1, r + 1);
    else if (k === 'ArrowLeft') c = Math.max(0, c - 1);
    else if (k === 'ArrowRight') c = Math.min(row(r).length - 1, c + 1);
    else if (k === 'Home') { c = 0; if (e.shiftKey) r = 0; }
    else if (k === 'End') { c = row(r).length - 1; if (e.shiftKey) r = cells.length - 1; }
    else if (k === 'PageUp') r = 0;
    else if (k === 'PageDown') r = cells.length - 1;
    else return;                                       /* 1-8, M, S, ? and the rest stay the page's keys */
    e.preventDefault(); e.stopPropagation();
    const to = row(r)[Math.min(c, row(r).length - 1)];
    if (to && to !== el) {
      focusKey = to.dataset.key; rove(); to.focus(); to.scrollIntoView({ block: 'nearest', inline: 'nearest' });
      if (to.dataset.tid && HX.select) {
        const key = to.dataset.key;
        if (!e.shiftKey) selectedSlots.clear();
        selectedSlots.add(key);
        if (engine && to.classList.contains('clip') && !to.classList.contains('group-slot')) {
          HX.select(to.dataset.tid, 'cue:' + key);
        } else if (!engine && to.classList.contains('clip')) {
          const rIdx = +key.slice(key.lastIndexOf(':') + 1);
          const allTracks = S.session && S.session.tracks ? S.session.tracks : [];
          const ti = allTracks.findIndex((tr) => tr && tr.id === to.dataset.tid);
          const dSlot = S.scenes && S.scenes[rIdx] && S.scenes[rIdx].slots && S.scenes[rIdx].slots[ti];
          HX.select(to.dataset.tid, dSlot ? dSlot.clipId : null);
        } else if (to.dataset.tid !== S.ui.trackId) {
          HX.select(to.dataset.tid);
        }
      }
    }
  }
  /* what a screen reader hears follows the lights: queued, playing, stopping */
  function speak(el) {
    const st = el.classList.contains('stopping') ? ', stopping' : el.classList.contains('playing') ? ', playing' : el.classList.contains('queued') ? ', queued' : '';
    const v = (el.dataset.label || '') + st;
    if (el.getAttribute('aria-label') !== v) el.setAttribute('aria-label', v);
  }

  function renderStrip() {
    if (!engine || !strip) return;
    if (inDjHost() || (root && root.dataset.showRegions !== '1')) {
      strip.hidden = true;
      strip.innerHTML = '';
      return;
    }
    strip.innerHTML = '';
    const t = HX.track(S.ui.trackId);
    const clips = t && t.real && t.clips ? t.clips.filter((c) => c.real && !c.temp && (c.kind === 'audio' || c.kind === 'midi')) : [];
    strip.append(h('span.label', null, t ? t.name + ' regions' : 'Select a track'));
    const others = clips.length || !t ? [] : C().columns().filter((o) => o.id !== t.id && (o.clips || []).some((c) => c.real && !c.temp && (c.kind === 'audio' || c.kind === 'midi'))).map((o) => o.name);
    if (!clips.length) strip.append(h('span.hint', null, t ? 'no regions on this track' + (others.length ? ' (regions are on ' + others.join(', ') + ': select one of those)' : ': drop an audio file from the Finder on a slot instead') : ''));
    clips.slice(0, 60).forEach((c) => {
      const chip = h('button.cue-chip', { type: 'button', draggable: 'true', style: { '--c': t.color }, 'data-rid': c.id, 'aria-pressed': String(!!(pick && pick.regionId === c.id)),
        'aria-label': 'Region ' + c.name + ' of ' + t.name + ': Enter picks it, then Enter on a slot puts it there',
        'data-info': 'Drag ' + c.name + ' onto a slot, or press it (Enter) and then Enter on a slot: a copy goes into it (trimming the region later does not change the clip)' }, c.name);
      chip.addEventListener('dragstart', (e) => { e.dataTransfer.setData('application/x-hx-region', c.id); e.dataTransfer.effectAllowed = 'copy'; });
      chip.addEventListener('click', () => {
        if (pick && pick.regionId === c.id) { setPick(null); return; }
        setPick({ regionId: c.id, name: c.name });
        HX.toast('Picked ' + c.name + ': press Enter on a slot to put it there (Esc lets go)', 3600);
        const back = navEls[focusKey]; if (back) back.focus();   /* back to the grid, where the arrows choose the slot */
      });
      strip.append(chip);
    });
    if (clips.length > 60) strip.append(h('span.hint', null, '+ ' + (clips.length - 60) + ' more'));
    if (C().error) strip.append(h('span.hint.err', null, 'cue slots: ' + C().error));
    strip.hidden = !t || !!t.isMaster || (!clips.length && !C().error);
  }

  function findSend(t, re, fallbackIdx) {
    const list = Array.isArray(t && t.sends) ? t.sends : [];
    const byName = list.find((s) => s && re.test(s.name || ''));
    if (byName) return byName;
    if (list[fallbackIdx]) return list[fallbackIdx];
    return null;
  }

  function makeMiniFader(t, labelPrefix) {
    const cap = h('div.cap');
    const fill = h('div.fill');
    const fader = h('div.sg-fader', {
      style: { '--c': t.color || 'var(--acc)' },
      'data-info': labelPrefix + ' volume · drag up/down, shift = fine, double-click = 0 dB',
      title: labelPrefix + ' volume (drag up/down · double-click 0 dB)',
    }, h('div.track'), fill, cap);
    HX.bindDrag(fader, () => ({ trackId: t.id, param: 'fader' }), {
      toPos: HX.dbToPos,
      fromPos: (p) => Math.round(HX.posToDb(p) * 10) / 10,
      get sens() { return 1 / Math.max(40, (fader.clientHeight || 64) - 8); },
      reset: 0,
      label: (o, v) => labelPrefix + ' volume ' + HX.fmtDb(v) + ' dB',
    });
    return { fader, cap, fill };
  }

  function renderMix(tracks, returns) {
    mix.innerHTML = ''; mixRefs = {};
    const mfrag = makeBatch(mix);
    const emu = getEmulator();
    const isAbl = emu === 'ableton';
    const rets = Array.isArray(returns) ? returns : [];
    const mixList = tracks.concat(rets);
    let retIdx = 0;
    mixList.forEach((t, idx) => {
      const isRet = !!t.isReturn;
      const retLetter = isRet ? String.fromCharCode(65 + (retIdx++)) : '';
      const r = { emu };
      /* The two send knobs never drive the same send. Each first takes the send named for it; one with no named
         send takes another send, never the one its neighbour holds. (A track whose only send was a delay, or whose
         second send was the reverb, had both knobs on that one send: turning either moved both.) */
      const sendList = Array.isArray(t && t.sends) ? t.sends.filter(Boolean) : [];
      let revSend = findSend(t, /reverb|hall|room|plate|verb/i, 0);
      let dlySend = findSend(t, /delay|echo|dub|tape/i, 1);
      if (revSend && revSend === dlySend) {
        const revNamed = /reverb|hall|room|plate|verb/i.test(revSend.name || '');
        const dlyNamed = /delay|echo|dub|tape/i.test(dlySend.name || '');
        const other = sendList.find((x) => x !== revSend) || null;
        if (dlyNamed && !revNamed) revSend = other; else dlySend = other;
      }

      /* 3 mini knobs: Reverb send (A), Delay send (B), Pan */
      r.revK = h('div.knob.sm', {
        style: { '--c': '#8eaab8' },
        'data-info': t.name + (isAbl ? ' Send A' : ' Reverb send') + ' · drag up/down, double-click = off',
        title: isAbl ? 'Send A' : 'Reverb Send',
      });
      r.dlyK = h('div.knob.sm', {
        style: { '--c': '#b098f0' },
        'data-info': t.name + (isAbl ? ' Send B' : ' Delay send') + ' · drag up/down, double-click = off',
        title: isAbl ? 'Send B' : 'Delay Send',
      });
      r.panK = h('div.knob.sm.bi', {
        style: { '--c': 'var(--acc)' },
        'data-info': t.name + ' Pan · drag up/down, double-click = centre',
        title: 'Pan',
      });
      if (revSend) {
        r.revIdx = revSend.index;
        HX.bindDrag(r.revK, () => ({ trackId: t.id, param: 'send', key: revSend.index }), {
          toPos: HX.dbToPos, fromPos: (p) => Math.round(HX.posToDb(p) * 10) / 10,
          sens: 0.005, reset: -193, label: (o, val) => t.name + ' → ' + revSend.name + ' ' + HX.fmtDb(val) + ' dB',
        });
      }
      if (dlySend) {
        r.dlyIdx = dlySend.index;
        HX.bindDrag(r.dlyK, () => ({ trackId: t.id, param: 'send', key: dlySend.index }), {
          toPos: HX.dbToPos, fromPos: (p) => Math.round(HX.posToDb(p) * 10) / 10,
          sens: 0.005, reset: -193, label: (o, val) => t.name + ' → ' + dlySend.name + ' ' + HX.fmtDb(val) + ' dB',
        });
      }
      HX.bindDrag(r.panK, () => ({ trackId: t.id, param: 'pan' }), {
        min: -1, max: 1, sens: 0.01, step: 0.02, reset: 0, label: (o, v) => t.name + ' pan ' + HX.fmtPan(v),
      });

      const knobsRow = h('div.sg-knobs', null,
        h('div.sg-kitem', null, h('span.sg-klbl', null, isAbl ? 'A' : 'Rev'), r.revK),
        h('div.sg-kitem', null, h('span.sg-klbl', null, isAbl ? 'B' : 'Dly'), r.dlyK),
        h('div.sg-kitem', null, h('span.sg-klbl', null, 'Pan'), r.panK));

      /* Mini vertical fader + live meter + readouts + M/S (+ Record Arm in Ableton) */
      const mf = makeMiniFader(t, t.name);
      r.fader = mf.fader; r.cap = mf.cap; r.fill = mf.fill;
      r.meter = h('canvas.sg-meter');
      r.vol = h('span.val');
      r.pan = h('span.val.sg-pan-read');
      const muteClick = (e) => { e.stopPropagation(); HX.edit({ trackId: t.id, param: 'mute' }, !t.mute, (t.mute ? 'Unmute ' : 'Mute ') + t.name); };
      r.m = isAbl
        ? h('button.tog.m.emu-abl-act', { 'data-info': 'Track Activator (Mute ' + t.name + ') · M on the selected track', 'aria-label': 'Mute ' + t.name, onclick: muteClick }, isRet ? retLetter : String(idx + 1))
        : h('button.tog.m', { 'aria-label': 'Mute ' + t.name, onclick: muteClick }, 'M');
      r.s = h('button.tog.s', { 'aria-label': 'Solo ' + t.name, 'data-info': 'Solo · Alt-click for exclusive solo', onclick: (e) => { e.stopPropagation(); HX.soloTrack(t, !!e.altKey); } }, 'S');
      if (isAbl && !isRet) {
        r.r = h('button.tog.r', {
          'aria-label': 'Record arm ' + t.name,
          'data-info': 'Arm ' + t.name + ' for recording',
          onclick: (e) => { e.stopPropagation(); HX.edit({ trackId: t.id, param: 'arm' }, !t.arm, (t.arm ? 'Disarm ' : 'Arm ') + t.name); },
        }, '●');
      }
      HX.bindDrag(r.vol, () => ({ trackId: t.id, param: 'fader' }), { toPos: HX.dbToPos, fromPos: (p) => Math.round(HX.posToDb(p) * 10) / 10, sens: 0.004, reset: 0, label: (o, v) => t.name + ' volume ' + HX.fmtDb(v) + ' dB' });
      HX.bindDrag(r.pan, () => ({ trackId: t.id, param: 'pan' }), { min: -1, max: 1, sens: 0.01, step: 0.02, reset: 0, label: (o, v) => t.name + ' pan ' + HX.fmtPan(v) });

      const faderRow = h('div.sg-fader-row', null,
        h('div.sg-ctl-col', null,
          h('div.sg-top-reads', null, r.vol, r.pan),
          knobsRow,
          h('div.sg-togs', null, r.m, r.s, r.r || null)),
        h('div.sg-fader-stage', null, r.meter, r.fader));

      const cellEl = h('div.cell.trk-cell' + (isRet ? '.return-cell' : '') + (HX.isTrackSelected(t.id) ? '.sel' : ''), {
        'data-tid': t.id,
        'data-return': isRet ? '1' : null,
        onpointerdown: (e) => { if (!e.target.closest || !e.target.closest('button')) HX.selectPress(e, t.id); },
      }, faderRow);
      if (cellEl.style && cellEl.style.setProperty) cellEl.style.setProperty('--tc', t.color || '#d4a24e');
      r.cell = cellEl;
      mfrag.append(cellEl);
      mixRefs[t.id] = r; sync(t);
    });
    const m = S.session.master;
    const masterLbl = isAbl ? 'Main' : 'Master';
    const mf = makeMiniFader(m, masterLbl);
    const r = {
      emu,
      fader: mf.fader, cap: mf.cap, fill: mf.fill,
      meter: h('canvas.sg-meter', { style: { width: '9px' } }),
      vol: h('span.val.sg-master-vol'),
    };
    HX.bindDrag(r.vol, () => ({ trackId: m.id, param: 'fader' }), { toPos: HX.dbToPos, fromPos: (p) => Math.round(HX.posToDb(p) * 10) / 10, sens: 0.004, reset: 0, label: (o, v) => masterLbl + ' volume ' + HX.fmtDb(v) + ' dB' });
    mfrag.append(h('div.cell.master-cell', {
      'data-info': masterLbl + ' output · double-click to open ' + masterLbl + ' device chain',
      onclick: () => { if (S.session && S.session.master && HX.select) HX.select(S.session.master.id); },
      ondblclick: (e) => {
        if (e && e.target && e.target.closest && e.target.closest('.sg-fader, .sg-master-vol, .val, button, input')) return;
        if (HX.openMasterDevices) HX.openMasterDevices();
      },
    },
      h('div.sg-fader-row', null,
        h('div.sg-m-meta', { style: { gap: '2px' } },
          h('span.label', { style: { lineHeight: '1.2', overflow: 'visible' } }, masterLbl),
          r.vol,
          h('span.sg-m-sub', null, 'Out 1/2')),
        h('div.sg-fader-stage', null, r.meter, r.fader))));
    flushBatch(mix, mfrag);
    mixRefs[m.id] = r; sync(m);
    if (scrollBox) mix.scrollLeft = scrollBox.scrollLeft;
    if (root && root._syncMixScrollbar) root._syncMixScrollbar();
  }
  function sync(t) {
    const r = mixRefs[t.id]; if (!r) return;
    r.vol.textContent = HX.fmtDb(t.faderDb);
    const pos = HX.dbToPos ? HX.dbToPos(t.faderDb) : 0.75;
    if (r.cap) r.cap.style.top = 'calc(6px + (100% - 12px) * ' + (1 - pos).toFixed(4) + ')';
    if (r.fill) r.fill.style.height = (pos * 100).toFixed(2) + '%';
    HX.markHeld(r.vol, { trackId: t.id, param: 'fader' }); HX.markHeld(r.pan, { trackId: t.id, param: 'pan' });
    if (r.pan) r.pan.textContent = HX.fmtPan(t.pan);
    if (r.panK) {
      r.panK.style.setProperty('--v', (((t.pan || 0) + 1) / 2).toFixed(3));
      r.panK.title = 'Pan: ' + HX.fmtPan(t.pan);
    }
    if (r.revK && r.revIdx !== undefined) {
      const sv = (t.sends || []).find((x) => x.index === r.revIdx);
      const db = sv ? sv.db : -193;
      r.revK.style.setProperty('--v', (HX.dbToPos ? HX.dbToPos(db) : 0).toFixed(3));
      r.revK.title = 'Reverb: ' + HX.fmtDb(db) + ' dB';
    }
    if (r.dlyK && r.dlyIdx !== undefined) {
      const sv = (t.sends || []).find((x) => x.index === r.dlyIdx);
      const db = sv ? sv.db : -193;
      r.dlyK.style.setProperty('--v', (HX.dbToPos ? HX.dbToPos(db) : 0).toFixed(3));
      r.dlyK.title = 'Delay: ' + HX.fmtDb(db) + ' dB';
    }
    if (r.m) {
      r.m.classList.toggle('on', !!t.mute);
      r.m.setAttribute('aria-pressed', String(!!t.mute));
      if (r.emu === 'ableton') {
        r.m.classList.toggle('emu-act-on', !t.mute);
        r.m.classList.toggle('off', !!t.mute);
        r.m.setAttribute('data-active', String(!t.mute));
      }
    }
    if (r.s) {
      /* a group whose own Solo is off while a track inside it is soloed is still heard: its Solo button says so with an
         outline, as in the Mixer and Arrange (with the group folded, nothing else showed where the solo was) */
      const inside = !t.solo && groupSoloInside(t);
      r.s.classList.toggle('on', !!t.solo);
      r.s.classList.toggle('solo-inside', inside);
      r.s.setAttribute('aria-pressed', inside ? 'mixed' : String(!!t.solo));
      if (r._soloInside !== inside) {
        r._soloInside = inside;
        if (r.s.style) {
          r.s.style.boxShadow = inside ? 'inset 0 0 0 2px #5aa8ff' : '';
          r.s.style.color = inside ? '#5aa8ff' : '';
        }
        const tip = inside ? 'A track inside this group is soloed · click to solo the whole group' : 'Solo · Alt-click for exclusive solo';
        r.s.setAttribute('data-info', tip);
        r.s.setAttribute('title', tip);
      }
    }
    if (r.r) {
      r.r.classList.toggle('on', !!t.arm);
      r.r.setAttribute('aria-pressed', String(!!t.arm));
    }
    r.cell && r.cell.classList.toggle('sel', HX.isTrackSelected(t.id));
  }

  function syncLaunch() {
    if (engine) return syncEngine();
    playingSlotKeys = [];
    playingStatusTids = [];
    const playTracks = new Set(), queuedTracks = new Set();
    const scenePlayCounts = {}, sceneQueuedCounts = {};
    for (const k in slotEls) {
      const el = slotEls[k];
      el.classList.remove('playing', 'queued', 'stopping', 'recording', 'sel');
      const meta = slotMeta[k];
      if (meta && meta.prog && meta.prog._pw && meta.prog._pw !== '0') { meta.prog._pw = '0'; meta.prog.style.width = '0'; }
    }
    const beat = typeof HX.pos === 'function' ? Number(HX.pos()) || 0 : 0;
    for (const tid in S.launched) {
      const L = S.launched[tid], key = tid + ':' + L.scene, el = slotEls[key];
      if (el) el.classList.add(L.queued ? 'queued' : 'playing');
      if (L.queued) {
        queuedTracks.add(tid);
        sceneQueuedCounts[L.scene] = (sceneQueuedCounts[L.scene] || 0) + 1;
      } else {
        playTracks.add(tid);
        scenePlayCounts[L.scene] = (scenePlayCounts[L.scene] || 0) + 1;
        playingSlotKeys.push({ key, tid, row: L.scene, srcTid: tid });
        playingStatusTids.push({ tid, srcTid: tid, row: L.scene });
        const info = slotPlaybackInfo(tid, L.scene, null, beat);
        const meta = slotMeta[key];
        if (info && meta && meta.prog) {
          const nw = (info.fraction * 100).toFixed(2) + '%';
          meta.prog._pw = nw; meta.prog.style.width = nw;
        }
        paintStatusRef(statusRefs[tid], info);
      }
    }
    for (const tid in statusRefs) {
      if (tid === '__all') continue;
      if (!playTracks.has(tid)) paintStatusRef(statusRefs[tid], null);
      statusRefs[tid].cell.classList.remove('queued-stop');
    }
    if (statusRefs.__all) {
      const cnt = playTracks.size;
      statusRefs.__all.cell.classList.toggle('has-playing', cnt > 0);
      if (statusRefs.__all._cnt !== cnt) {
        statusRefs.__all._cnt = cnt;
        statusRefs.__all.badge.textContent = cnt > 0 ? cnt + ' playing' : '';
      }
    }
    S.scenes.forEach((sc, si) => S.session.tracks.forEach((t, ti) => { const k = t.id + ':' + si, el = slotEls[k]; if (el && ((sc.slots[ti] && sc.slots[ti].clipId === S.ui.clipId) || selectedSlots.has(k))) el.classList.add('sel'); }));
    for (const k in slotEls) speak(slotEls[k]);
    for (const tid in colHeadEls) {
      const el = colHeadEls[tid];
      el.classList.toggle('sel', HX.isTrackSelected(tid));
      el.classList.toggle('playing', playTracks.has(tid));
      el.classList.toggle('queued', queuedTracks.has(tid));
    }
    for (const id in mixRefs) {
      if (mixRefs[id] && mixRefs[id].cell) mixRefs[id].cell.classList.toggle('sel', HX.isTrackSelected(id));
    }
    for (const si in sceneEls) {
      sceneEls[si].classList.toggle('playing', !!(scenePlayCounts[si] > 0));
      sceneEls[si].classList.toggle('queued', !!(sceneQueuedCounts[si] > 0));
      keepInnerButtonsOutOfTabOrder(sceneEls[si]);
    }
  }

  function syncEngine() {
    playingSlotKeys = [];
    playingStatusTids = [];
    const activeSlotMap = {};     /* tid -> { row, slot } */
    const queuedTrackSet = new Set();
    const stoppingTrackSet = new Set();
    const scenePlayCounts = {}, sceneQueuedCounts = {};
    const liveKeys = new Set();
    const hasErr = !!(C() && C().error);

    /* First pass: collect real track playback states */
    for (const k in slotMeta) {
      const m = slotMeta[k];
      if (m.isGroup) continue;
      const s = hasErr ? null : C().slot(m.tid, m.row);
      const playing = !!(s && !s.empty && isSlotPlayingState(s.state));
      const optQueued = !hasErr && !!(C() && typeof C().isOptimisticQueued === 'function' && C().isOptimisticQueued(m.tid, m.row));
      const queued = !!(s && !s.empty && (isSlotQueuedState(s) || (!playing && optQueued)));
      const stopping = !!(s && !s.empty && (s.state === 'waiting_to_stop' || s.state === 'waiting_to_switch'));
      const recording = !hasErr && (!!(s && !s.empty && isSlotRecordingState(s))
        || !!(HX.launch && typeof HX.launch.isSlotRecording === 'function' && HX.launch.isSlotRecording(m.tid, m.row)));
      m.el.classList.toggle('playing', playing);
      m.el.classList.toggle('queued', queued);
      m.el.classList.toggle('stopping', stopping);
      m.el.classList.toggle('recording', recording);
      m.el.classList.toggle('sel', S.ui.clipId === 'cue:' + k || selectedSlots.has(k));
      keepInnerButtonsOutOfTabOrder(m.el);
      if (playing) {
        liveKeys.add(k);
        const pMeta = slotStaticMeta(m.tid, m.row, s);
        activeSlotMap[m.tid] = { row: m.row, slot: s, pMeta };
        scenePlayCounts[m.row] = (scenePlayCounts[m.row] || 0) + 1;
        playingSlotKeys.push({ key: k, tid: m.tid, row: m.row, srcTid: m.tid, pMeta });
        const info = slotPlaybackInfo(m.tid, m.row, s, null, null, pMeta);
        if (info && info.fraction != null && m.prog) {
          const nw = (info.fraction * 100).toFixed(2) + '%';
          if (m.prog._pw !== nw) { m.prog._pw = nw; m.prog.style.width = nw; }
        } else if (m.prog && m.prog._pw && m.prog._pw !== '0') {
          m.prog._pw = '0'; m.prog.style.width = '0';
        }
      } else if (m.prog && m.prog._pw && m.prog._pw !== '0') {
        m.prog._pw = '0'; m.prog.style.width = '0';
      }
      if (queued) {
        queuedTrackSet.add(m.tid);
        sceneQueuedCounts[m.row] = (sceneQueuedCounts[m.row] || 0) + 1;
      }
      if (s && s.state === 'waiting_to_stop') stoppingTrackSet.add(m.tid);
      speak(m.el);
    }

    /* Clean play-count state for slots no longer playing */
    for (const k in slotPlayState) {
      if (!liveKeys.has(k)) delete slotPlayState[k];
    }

    /* Second pass: update Group slots (reflecting children playing/queued/stopping even when folded) */
    const groupPlayingSrc = {};   /* gid -> { tid, row, slot } */
    const groupQueuedSet = new Set();
    const groupStoppingSet = new Set();
    for (const k in slotMeta) {
      const m = slotMeta[k];
      if (!m.isGroup || !m.grp) continue;
      let anyPlay = false, anyQueue = false, anyStop = false, firstPlay = null;
      const members = m.grp.members || [];
      if (!hasErr) {
        for (let mi = 0; mi < members.length; mi++) {
          const mtid = members[mi].trackId;
          const ms = C().slot(mtid, m.row);
          if (!ms || ms.empty) continue;
          if (isSlotPlayingState(ms.state)) { anyPlay = true; if (!firstPlay) firstPlay = { tid: mtid, row: m.row, slot: ms }; }
          const mOptQueued = !!(C() && typeof C().isOptimisticQueued === 'function' && C().isOptimisticQueued(mtid, m.row));
          if (isSlotQueuedState(ms) || (!isSlotPlayingState(ms.state) && mOptQueued)) anyQueue = true;
          if (ms.state === 'waiting_to_stop' || ms.state === 'waiting_to_switch') anyStop = true;
        }
      }
      m.el.classList.toggle('playing', anyPlay);
      m.el.classList.toggle('queued', anyQueue);
      m.el.classList.toggle('stopping', anyStop);
      m.el.classList.toggle('sel', selectedSlots.has(k));
      if (anyPlay && firstPlay) {
        const gMeta = slotStaticMeta(firstPlay.tid, firstPlay.row, firstPlay.slot);
        firstPlay.pMeta = gMeta;
        if (!groupPlayingSrc[m.tid]) groupPlayingSrc[m.tid] = firstPlay;
        playingSlotKeys.push({ key: k, tid: m.tid, row: m.row, srcTid: firstPlay.tid, pMeta: gMeta });
        const info = slotPlaybackInfo(firstPlay.tid, firstPlay.row, firstPlay.slot, null, null, gMeta);
        if (info && info.fraction != null && m.prog) {
          const nw = (info.fraction * 100).toFixed(2) + '%';
          if (m.prog._pw !== nw) { m.prog._pw = nw; m.prog.style.width = nw; }
        } else if (m.prog && m.prog._pw && m.prog._pw !== '0') {
          m.prog._pw = '0'; m.prog.style.width = '0';
        }
      } else if (m.prog && m.prog._pw && m.prog._pw !== '0') {
        m.prog._pw = '0'; m.prog.style.width = '0';
      }
      if (anyQueue) groupQueuedSet.add(m.tid);
      if (anyStop) groupStoppingSet.add(m.tid);
      speak(m.el);
    }

    /* Also check folded groups whose members play in any row */
    if (!hasErr) {
      for (const tid in colHeadEls) {
        const t = HX.track ? HX.track(tid) : null;
        const grp = t && t.isGroup && HX.groups && HX.groups.ofBus ? HX.groups.ofBus(t) : null;
        if (grp && !groupPlayingSrc[tid]) {
          for (const mem of (grp.members || [])) {
            const mt = C().tracks && C().tracks[mem.trackId];
            if (!mt || !mt.slots) continue;
            for (const rk in mt.slots) {
              const ms = mt.slots[rk];
              if (ms && !ms.empty && isSlotPlayingState(ms.state)) {
                groupPlayingSrc[tid] = { tid: mem.trackId, row: +rk, slot: ms };
                break;
              }
            }
            if (groupPlayingSrc[tid]) break;
          }
        }
      }
    }

    /* Count playing tracks across ALL non-group tracks in C().tracks (including folded group members) */
    let totalPlaying = 0;
    if (!hasErr) {
      const allCTracks = (C() && C().tracks) || {};
      const counted = new Set();
      for (const tid in allCTracks) {
        const tModel = HX.track ? HX.track(tid) : null;
        if (tModel && tModel.isGroup) continue;
        const tr = allCTracks[tid];
        if (!tr) continue;
        let isPl = false;
        if (tr.playingSlot >= 0 && tr.slots && tr.slots[tr.playingSlot] && !tr.slots[tr.playingSlot].empty && isSlotPlayingState(tr.slots[tr.playingSlot].state)) {
          isPl = true;
        } else if (tr.slots) {
          for (const rk in tr.slots) {
            const sl = tr.slots[rk];
            if (sl && !sl.empty && isSlotPlayingState(sl.state)) { isPl = true; break; }
          }
        }
        if (isPl && !counted.has(tid)) { counted.add(tid); totalPlaying += 1; }
      }
      /* Include any track present in activeSlotMap whose mock C().tracks wasn't populated (unit tests with C.slot only) */
      for (const tid in activeSlotMap) {
        if (!counted.has(tid)) { counted.add(tid); totalPlaying += 1; }
      }
    }

    /* Update track headers, Track Status indicators, mini-mixer selection, and scene lights */
    for (const tid in statusRefs) {
      if (tid === '__all') continue;
      const ref = statusRefs[tid];
      if (ref.isGroup) {
        const gsrc = groupPlayingSrc[tid];
        if (gsrc) {
          const pMeta = gsrc.pMeta || slotStaticMeta(gsrc.tid, gsrc.row, gsrc.slot);
          playingStatusTids.push({ tid, srcTid: gsrc.tid, row: gsrc.row, pMeta });
          paintStatusRef(ref, slotPlaybackInfo(gsrc.tid, gsrc.row, gsrc.slot, null, null, pMeta));
        } else {
          paintStatusRef(ref, null);
        }
        ref.cell.classList.toggle('queued-stop', groupStoppingSet.has(tid));
      } else {
        const act = activeSlotMap[tid];
        if (act) {
          playingStatusTids.push({ tid, srcTid: tid, row: act.row, pMeta: act.pMeta });
          paintStatusRef(ref, slotPlaybackInfo(tid, act.row, act.slot, null, null, act.pMeta));
        } else {
          paintStatusRef(ref, null);
        }
        ref.cell.classList.toggle('queued-stop', stoppingTrackSet.has(tid));
      }
    }
    if (statusRefs.__all) {
      const totalCnt = totalPlaying;
      statusRefs.__all.cell.classList.toggle('has-playing', totalCnt > 0);
      if (statusRefs.__all._cnt !== totalCnt) {
        statusRefs.__all._cnt = totalCnt;
        statusRefs.__all.badge.textContent = totalCnt > 0 ? totalCnt + ' playing' : '';
      }
    }
    for (const tid in colHeadEls) {
      const el = colHeadEls[tid];
      const isPlay = !!(activeSlotMap[tid] || groupPlayingSrc[tid]);
      const isQueue = queuedTrackSet.has(tid) || groupQueuedSet.has(tid);
      el.classList.toggle('sel', HX.isTrackSelected(tid));
      el.classList.toggle('playing', isPlay);
      el.classList.toggle('queued', isQueue);
    }
    for (const id in mixRefs) {
      if (mixRefs[id] && mixRefs[id].cell) mixRefs[id].cell.classList.toggle('sel', HX.isTrackSelected(id));
    }
    for (const rn in sceneEls) {
      sceneEls[rn].classList.toggle('playing', !!(scenePlayCounts[rn] > 0));
      sceneEls[rn].classList.toggle('queued', !!(sceneQueuedCounts[rn] > 0));
      keepInnerButtonsOutOfTabOrder(sceneEls[rn]);
    }
  }

  if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
    document.addEventListener('keydown', (e) => {
      if (!grid || !S.ui || S.ui.view !== 'session') return;
      if (HX.modalOpen && HX.modalOpen()) return;
      if (HX.noEngineScreen && HX.noEngineScreen()) return;
      if (inMapMode()) return;
      const act = document.activeElement;
      if (act && grid.contains(act)) return; /* handled directly by grid's slotKey */
      const tag = act && act.tagName ? String(act.tagName).toUpperCase() : '';
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (act && act.isContentEditable)) return;
      if (act && act.closest && act.closest('#devices, .cue-props, .modal, .menu-pop, .top-pop')) return;
      const k = e.key;
      /* ⌘E / Ctrl+E on empty Session slot toggles Stop Button even when grid lost focus */
      if ((e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && String(k).toLowerCase() === 'e') {
        const target = (focusKey && navEls[focusKey]) || null;
        if (toggleEmptyStopShortcut(target)) {
          e.preventDefault();
          e.stopPropagation();
          if (e.stopImmediatePropagation) e.stopImmediatePropagation();
          return;
        }
      }
      if (e.altKey || e.metaKey) return;
      if (e.ctrlKey && k !== 'ArrowUp' && k !== 'ArrowDown') return;
      if (k !== '0' && k !== 'Enter' && k !== 'ArrowUp' && k !== 'ArrowDown' && k !== 'ArrowLeft' && k !== 'ArrowRight') return;
      const target = (focusKey && navEls[focusKey]) || (cells[0] && cells[0][0]);
      if (!target) return;
      slotKey({
        target,
        key: k,
        shiftKey: !!e.shiftKey,
        altKey: !!e.altKey,
        metaKey: !!e.metaKey,
        ctrlKey: !!e.ctrlKey,
        repeat: !!e.repeat,
        preventDefault: () => e.preventDefault(),
        stopPropagation: () => { e.stopPropagation(); if (e.stopImmediatePropagation) e.stopImmediatePropagation(); },
      });
    });
  }

  HX.on('launch', () => grid && syncLaunch());
  HX.on('slot-quant', () => { metaFieldGen.launchMaps++; });
  HX.on('slot-legato', () => { metaFieldGen.launchMaps++; });
  HX.on('clip-launch', () => { metaFieldGen.launchMaps++; });
  HX.on('scene-follow', (ev) => { if (ev && (ev.restored || ev.remapped)) return; metaFieldGen.launchMaps++; });
  HX.on('select', () => {
    if (!grid) return;
    if (engine) renderStrip();
    if (!isSessionVisible()) { sessionDirty = true; return; }
    syncLaunch();
    if (engine) renderProps();
  });
  HX.on('bottom', () => {
    if (!grid || !engine) return;
    if (!isSessionVisible()) { sessionDirty = true; return; }
    renderProps(); scheduleDockProps();
  });
  HX.on('theme', () => { if (grid) fitSlotInk(grid); });
  HX.on('theme', () => {
    if (!grid || !engine) return;
    if (!isSessionVisible()) { sessionDirty = true; return; }
    renderProps(); scheduleDockProps();
  });
  HX.on('devices', () => {
    if (!grid || !engine) return;
    if (!isSessionVisible()) { sessionDirty = true; return; }
    scheduleDockProps();
  });
  /* true for a group bus that is not soloed itself while a track inside it (nested groups too) is */
  function groupSoloInside(t) {
    if (!t || t.solo || !HX.groups || typeof HX.groups.ofBus !== 'function') return false;
    const g = HX.groups.ofBus(t);
    if (!g) return false;
    const seen = new Set([t.id]);
    const walk = (grp) => {
      const ms = (grp && grp.members) || [];
      for (let i = 0; i < ms.length; i++) {
        const m = HX.track(ms[i].trackId);
        if (!m || seen.has(m.id)) continue;
        seen.add(m.id);
        if (m.solo) return true;
        const sub = HX.groups.ofBus(m);
        if (sub && walk(sub)) return true;
      }
      return false;
    };
    return walk(g);
  }
  HX.on('param', (op) => {
    const t = HX.track(op.trackId);
    if (!t) return;
    sync(t);
    if (op.param === 'solo' && HX.groups && typeof HX.groups.ancestors === 'function') {
      const anc = HX.groups.ancestors(t) || [];
      for (let i = 0; i < anc.length; i++) {
        const bus = anc[i] && anc[i].busId ? HX.track(anc[i].busId) : null;
        if (bus && mixRefs[bus.id]) sync(bus);
      }
    }
    if (op.param === 'arm' && grid) {
      for (const k in slotMeta) {
        const m = slotMeta[k];
        if (m.tid === t.id && !m.isGroup && m.el.classList.contains('empty')) {
          m.el.classList.toggle('armed', !!(t.arm && !m.el.classList.contains('no-stop')));
        }
      }
    }
  });
  HX.on('session', () => { lastKnownEngineScenes = null; lastOwnCommittedSnap = null; sessionSceneNamesGen = metaFieldGen.sceneNames; loadGridState(true); renderOrDefer(); });
  HX.on('session-light', () => renderOrDefer());
  HX.on('live', () => { if (root && live() !== engine) renderOrDefer(); });
  HX.on('cues-structure', () => { syncCueSourcesFromEngine(); renderOrDefer(); });
  HX.on('regions', () => {
    if (!grid || !engine) return;
    renderStrip();
    if (!isSessionVisible()) sessionDirty = true;
  });
  function flushVisibleSession() {
    if (!grid || !isSessionVisible()) return;
    if (engine) renderStrip();
    else if (strip) strip.hidden = true;
    if (sessionDirty || !grid.childElementCount) render();
    else {
      syncLaunch();
      if (engine) renderProps();
    }
    if (HX.fitSession) requestAnimationFrame(() => HX.fitSession({ auto: true }));
  }
  HX.on('view', () => flushVisibleSession());
  HX.on('dj-peek', (mode) => {
    if (mode === 'session') flushVisibleSession();
  });
  HX.on('cues-error', () => { if (grid && engine) { if (isSessionVisible()) { renderStrip(); syncLaunch(); } else sessionDirty = true; } });
  HX.on('cues', () => { if (!grid) return; if (live() !== engine) renderOrDefer(); else if (isSessionVisible()) syncLaunch(); });
  HX.on('scale', () => {
    if (!root || !isSessionVisible()) return;
    if (root._reclampMixHeight) root._reclampMixHeight();
    if (root._fitSceneRows) root._fitSceneRows();
    if (root._syncMixScrollbar) root._syncMixScrollbar();
  });
  HX.on('emulator', () => {
    if (root && grid) renderOrDefer();
  });

  const mctx = new WeakMap();
  const SES_SILENT_METER = Object.freeze({ l: -100, r: -100, pk: -100, pkL: -100, pkR: -100, clip: false });
  /* Per frame, nothing is allocated: the meter list and the per-slot playback info live in arrays and a map that are
     re-used (they used to be made anew sixty times a second, an object per track), and a meter scrolled out of view
     is not drawn. */
  const _sesCv = [], _sesW = [], _sesH = [], _sesM = [];
  const _sesInfo = new Map();
  HX.onFrame((beat) => {
    if (typeof document !== 'undefined' && document.hidden) return;
    const djPeekSession = S.ui.view === 'dj' && HX.djState && HX.djState.peek === 'session';
    if ((S.ui.view !== 'session' && !djPeekSession) || !grid) return;
    // Batch layout reads BEFORE style mutations so Session view never triggers 60fps synchronous reflow
    let mCount = 0;
    for (const id in mixRefs) {
      const cv = mixRefs[id].meter, t = HX.track(id);
      if (!t || !cv) continue;
      if (HX.isVisible && !HX.isVisible(cv)) continue; // scrolled out of view: nothing to draw
      /* the size is measured once and again only after the mixer bar was resized (the meters are as tall as the bar:
         a size kept from before a resize drew them stretched) */
      if (cv._mGen !== mixMeterGen || !cv._mwCached) {
        cv._mGen = mixMeterGen;
        cv._mwCached = Math.max(6, Math.round(cv.clientWidth || 7));
        cv._mhCached = Math.max(22, Math.round(cv.clientHeight || 64));
      }
      _sesCv[mCount] = cv; _sesW[mCount] = cv._mwCached; _sesH[mCount] = cv._mhCached;
      _sesM[mCount] = t.mute ? SES_SILENT_METER : t.meter;
      mCount++;
    }
    /* O(active) per-frame updates: compute each active slot's info ONCE per frame and update both .prog and .tstat (zero DOM queries or rebuilds) */
    const frameNow = typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now();
    const hasPlaying = playingSlotKeys.length > 0 || playingStatusTids.length > 0;
    if (hasPlaying) _sesInfo.clear();
    for (let pi = 0; pi < playingSlotKeys.length; pi++) {
      const item = playingSlotKeys[pi];
      const meta = slotMeta[item.key];
      if (!meta || !meta.prog) continue;
      const srcKey = item.srcTid + ':' + item.row;
      let info = _sesInfo.get(srcKey);
      if (info === undefined && !_sesInfo.has(srcKey)) {
        const s = engine ? C().slot(item.srcTid, item.row) : null;
        info = slotPlaybackInfo(item.srcTid, item.row, s, beat, frameNow, item.pMeta);
        _sesInfo.set(srcKey, info);
      }
      const nextW = (info && info.fraction != null) ? (info.fraction * 100).toFixed(2) + '%' : '0';
      if (meta.prog._pw !== nextW) { meta.prog._pw = nextW; meta.prog.style.width = nextW; }
    }
    for (let si = 0; si < playingStatusTids.length; si++) {
      const item = playingStatusTids[si];
      const ref = statusRefs[item.tid];
      if (!ref) continue;
      const srcKey = item.srcTid + ':' + item.row;
      let info = _sesInfo.get(srcKey);
      if (info === undefined && !_sesInfo.has(srcKey)) {
        const s = engine ? C().slot(item.srcTid, item.row) : null;
        info = slotPlaybackInfo(item.srcTid, item.row, s, beat, frameNow, item.pMeta);
        _sesInfo.set(srcKey, info);
      }
      paintStatusRef(ref, info);
    }
    for (let i = 0; i < mCount; i++) {
      const cv = _sesCv[i], mw = _sesW[i], mh = _sesH[i];
      let c = mctx.get(cv);
      if (!c || cv._mw !== mw || cv._mh !== mh) {
        cv.style.width = ''; cv.style.height = '';
        c = HX.fitCanvas(cv, mw, mh);
        cv.style.width = ''; cv.style.height = '';
        cv._mw = mw; cv._mh = mh;
        mctx.set(cv, c); HX.watchVisible(cv); cv._ep = -1;
      }
      HX.drawMeterIfChanged(cv, c, mw, mh, _sesM[i], { noTicks: true });
    }
    for (let i = mCount; i < _sesCv.length; i++) { _sesCv[i] = null; _sesM[i] = null; }
  });
})();
