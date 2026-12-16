/* HypnoMix · Session View Follow Actions:
   - Global Enable Follow Actions runtime gate (persisted backup, NEVER wipes saved actions on reload)
   - Safe 1-clip Other handling, group-bounded .cue-props wiring & occupancy group-target recomputation
   - Drift-free quantized Scene Follow Actions (loop-wraparound safe, overrides clip Follow Actions) */
(function () {
  'use strict';
  const HX = window.HX || (window.HX = {}), L = HX.launch;
  if (!L || !L._internal) return;
  const I = L._internal, S = I.S;
  const suspendedEngineFollows = Object.create(null), sceneOverriddenClipFollows = Object.create(null);
  const userSlotFollows = Object.create(null), rememberedClipFollow = Object.create(null);
  let activeSceneFollow = null, internalSceneChain = false, launchSceneHooked = false, sawSceneLaunchEvent = false, handledByWrapper = null, sawBtaEvent = false;
  function persistFollowState() {
    I.writePersistedSession({
      globalFollowEnabled: !!I.state.globalFollowEnabled,
      suspendedEngineFollows: Object.assign({}, suspendedEngineFollows),
      sceneOverriddenClipFollows: Object.assign({}, sceneOverriddenClipFollows),
      userSlotFollows: Object.assign({}, userSlotFollows),
      sceneFollowActions: S.session && S.session.sceneFollowActions ? Object.assign({}, S.session.sceneFollowActions) : {},
    });
  }
  function syncGlobalFollowButton() {
    const on = !!I.state.globalFollowEnabled;
    if (S.ui) S.ui.globalFollow = on;
    const btn = typeof document !== 'undefined' && document && document.getElementById ? document.getElementById('btnGlobalFollow') : null;
    if (btn && btn.classList) { btn.classList.toggle('on', on); btn.setAttribute('aria-pressed', String(on)); }
  }
  function hydrateFollowState() {
    [suspendedEngineFollows, sceneOverriddenClipFollows, userSlotFollows].forEach((m) => { for (const k of Object.keys(m)) delete m[k]; });
    const saved = I.readPersistedSession();
    I.state.globalFollowEnabled = saved.globalFollowEnabled !== undefined ? !!saved.globalFollowEnabled : true;
    if (saved.suspendedEngineFollows && typeof saved.suspendedEngineFollows === 'object') Object.assign(suspendedEngineFollows, saved.suspendedEngineFollows);
    if (saved.sceneOverriddenClipFollows && typeof saved.sceneOverriddenClipFollows === 'object') Object.assign(sceneOverriddenClipFollows, saved.sceneOverriddenClipFollows);
    if (saved.userSlotFollows && typeof saved.userSlotFollows === 'object') Object.assign(userSlotFollows, saved.userSlotFollows);
    if (saved.sceneFollowActions && typeof saved.sceneFollowActions === 'object' && S.session) S.session.sceneFollowActions = Object.assign({}, saved.sceneFollowActions, S.session.sceneFollowActions || {});
    syncGlobalFollowButton();
    if (!activeSceneFollow && Object.keys(sceneOverriddenClipFollows).length && HX.mcp && HX.mcp.connected) restoreSceneOverriddenClips();
  }
  async function batchCueProps(calls) {
    if (!calls.length || !(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function') || (HX.mcp.has && !HX.mcp.has('cue_set_props'))) return;
    try {
      if (typeof HX.mcp.callBatch === 'function' && calls.length > 1) await HX.mcp.callBatch(calls, { quiet: true });
      else for (let i = 0; i < calls.length; i++) await HX.mcp.call(calls[i].name, calls[i].args, { quiet: true });
      if (HX.cues && typeof HX.cues.kick === 'function') HX.cues.kick();
    } catch (_) {}
  }
  function arraysEqual(a, b) { return Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((v, i) => v === b[i]); }

  /* Recompute group-bounded jump_targets when track clip occupancy changes (F-09),
     NEVER clobbering slots currently overridden by a Scene Follow Action (R2-05). */
  async function recomputeGroupFollowTargets() {
    if (!I.state.globalFollowEnabled || !(HX.cues && HX.cues.tracks)) return;
    const keys = Object.keys(userSlotFollows), calls = [];
    const pairs = [['follow_action', 'followAction', 'jump_targets', 'jumpTargets'], ['follow_action2', 'followAction2', 'jump_targets2', 'jumpTargets2']];
    for (let i = 0; i < keys.length; i++) {
      const k = keys[i];
      if (sceneOverriddenClipFollows[k]) continue;
      const parsed = I.parseSlotKey(k);
      const cs = parsed && HX.cues.slot ? HX.cues.slot(parsed.trackId, parsed.slot) : null;
      if (!cs || cs.empty) { if (parsed) delete userSlotFollows[k]; continue; }
      const entry = userSlotFollows[k], args = { track_id: parsed.trackId, slot: parsed.slot };
      let changed = false;
      for (let p = 0; p < pairs.length; p++) {
        const [fKey, cKey, tWire, tCamel] = pairs[p], logical = entry[fKey];
        if (!logical || logical === 'none' || logical === 'stop' || logical === 'again' || logical === 'jump') continue;
        const tr = I.translateFollowActionForEngine(logical, parsed.slot, parsed.trackId);
        const curT = cs[tCamel] || cs[tWire] || [];
        if (cs[cKey] !== tr.action || (tr.targets && !arraysEqual(curT, tr.targets))) {
          args[fKey] = tr.action; cs[cKey] = tr.action;
          if (tr.targets && tr.targets.length) { args[tWire] = tr.targets; cs[tCamel] = tr.targets; }
          changed = true;
        }
      }
      if (changed) calls.push({ name: 'cue_set_props', args });
    }
    if (calls.length) await batchCueProps(calls);
  }

  async function reassertSceneOverrides() {
    if (!activeSceneFollow || !(HX.cues && HX.cues.tracks)) return;
    const keys = Object.keys(sceneOverriddenClipFollows), calls = [];
    for (let i = 0; i < keys.length; i++) {
      const saved = sceneOverriddenClipFollows[keys[i]], cs = HX.cues.slot && HX.cues.slot(saved.trackId, saved.slot);
      if (!cs || cs.empty) continue;
      if ((cs.followAction || cs.follow_action || 'none') !== 'none' || (cs.followAction2 || cs.follow_action2 || 'none') !== 'none') {
        calls.push({ name: 'cue_set_props', args: { track_id: saved.trackId, slot: saved.slot, follow_action: 'none', follow_action2: 'none' } });
        cs.followAction = 'none'; cs.followAction2 = 'none';
      }
    }
    if (calls.length) await batchCueProps(calls);
  }
  function buildRestoreCall(saved) {
    const args = { track_id: saved.trackId, slot: saved.slot, follow_action: saved.follow_action, follow_action2: saved.follow_action2 || 'none' };
    if (saved.follow_action === 'jump' && saved.jump_targets && saved.jump_targets.length) args.jump_targets = saved.jump_targets;
    if (saved.follow_action2 === 'jump' && saved.jump_targets2 && saved.jump_targets2.length) args.jump_targets2 = saved.jump_targets2;
    const cs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(saved.trackId, saved.slot) : null;
    if (cs) { cs.followAction = saved.follow_action; cs.followAction2 = saved.follow_action2 || 'none'; }
    return { name: 'cue_set_props', args };
  }
  function captureAndClearSlotFollow(map, tid, n, s, calls) {
    const fa1 = s.followAction || s.follow_action || 'none', fa2 = s.followAction2 || s.follow_action2 || 'none';
    if (fa1 === 'none' && fa2 === 'none') return;
    map[I.slotKey(tid, n)] = { trackId: tid, slot: n, regionId: s.regionId || null, file: s.file || null, follow_action: fa1, follow_action2: fa2, jump_targets: s.jumpTargets || s.jump_targets || [], jump_targets2: s.jumpTargets2 || s.jump_targets2 || [] };
    calls.push({ name: 'cue_set_props', args: { track_id: tid, slot: n, follow_action: 'none', follow_action2: 'none' } });
    s.followAction = 'none'; s.followAction2 = 'none';
  }
  async function restoreSceneOverriddenClips(onlyTrackId) {
    const filterTid = onlyTrackId != null ? String(onlyTrackId) : null;
    const keys = Object.keys(sceneOverriddenClipFollows);
    if (!keys.length) return;
    const calls = [];
    for (let i = 0; i < keys.length; i++) {
      const k = keys[i], saved = sceneOverriddenClipFollows[k];
      if (filterTid != null && String(saved.trackId) !== filterTid) continue;
      delete sceneOverriddenClipFollows[k];
      if (!I.state.globalFollowEnabled) { suspendedEngineFollows[k] = saved; continue; }
      calls.push(buildRestoreCall(saved));
    }
    if (calls.length) await batchCueProps(calls);
    persistFollowState();
  }
  async function suppressClipFollowsForScene(sceneIdx) {
    if (!(HX.cues && HX.cues.tracks)) return;
    const calls = [];
    for (const tid of Object.keys(HX.cues.tracks)) {
      const tr = HX.cues.tracks[tid], s = tr && tr.slots && tr.slots[sceneIdx];
      if (s && !s.empty) captureAndClearSlotFollow(sceneOverriddenClipFollows, tid, sceneIdx, s, calls);
    }
    if (calls.length) { persistFollowState(); await batchCueProps(calls); }
  }

  /* Global Enable Follow Actions toggle: runtime gate that NEVER wipes saved follow actions across reload */
  L.setGlobalFollowEnabled = async function (on) {
    const next = !!on;
    if (next === I.state.globalFollowEnabled) { syncGlobalFollowButton(); return I.state.globalFollowEnabled; }
    I.state.globalFollowEnabled = next;
    if (!next) { activeSceneFollow = null; await restoreSceneOverriddenClips(); }
    syncGlobalFollowButton();

    if (HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function') {
      const gTool = I.hasAdvertisedTool('session_set_follow_actions_enabled') ? 'session_set_follow_actions_enabled'
        : I.hasAdvertisedTool('cue_set_follow_actions_enabled') ? 'cue_set_follow_actions_enabled' : null;
      if (gTool) { try { await HX.mcp.call(gTool, { enabled: next }, { quiet: true }); } catch (_) {} }
      else {
        const calls = [];
        if (!next && HX.cues && HX.cues.tracks) {
          for (const tid of Object.keys(HX.cues.tracks)) {
            const tr = HX.cues.tracks[tid];
            if (!tr || !tr.slots) continue;
            for (const sk of Object.keys(tr.slots)) { const s = tr.slots[sk]; if (s && !s.empty) captureAndClearSlotFollow(suspendedEngineFollows, tid, Number(s.slot != null ? s.slot : sk), s, calls); }
          }
          persistFollowState();
        } else if (next) {
          for (const k of Object.keys(suspendedEngineFollows)) { const saved = suspendedEngineFollows[k]; delete suspendedEngineFollows[k]; calls.push(buildRestoreCall(saved)); }
        }
        if (calls.length) await batchCueProps(calls);
      }
    }
    persistFollowState();
    if (typeof L.syncSlotDecorations === 'function') L.syncSlotDecorations();
    if (HX.emit) HX.emit('global-follow', I.state.globalFollowEnabled);
    if (typeof HX.toast === 'function') HX.toast('Follow Actions ' + (I.state.globalFollowEnabled ? 'Enabled' : 'Disabled'), 1500);
    if (typeof HX.info === 'function') HX.info('Global Follow Actions ' + (I.state.globalFollowEnabled ? 'ON' : 'OFF'));
    return I.state.globalFollowEnabled;
  };
  L.toggleGlobalFollowEnabled = () => L.setGlobalFollowEnabled(!I.state.globalFollowEnabled);
  L.getSuspendedFollows = () => Object.assign({}, suspendedEngineFollows);
  function clearUserSlotFollow(k, field) { if (userSlotFollows[k]) { delete userSlotFollows[k][field]; if (!Object.keys(userSlotFollows[k]).length) delete userSlotFollows[k]; } }
  async function applySlotMoves(moves, copy, savedMap) {
    if (!Array.isArray(moves) || !moves.length) return;
    if (typeof I.batchMoveSlotKeyMap === 'function') I.batchMoveSlotKeyMap(userSlotFollows, moves, copy);
    if (typeof I.batchMoveQuantSlots === 'function') I.batchMoveQuantSlots(moves, copy);
    if (typeof I.batchMoveModeSlots === 'function') I.batchMoveModeSlots(moves, copy);
    const dstSet = new Set(moves.map((m) => I.slotKey(m.dstTid, m.dstRow))), restoreCalls = [];
    let touched = false;
    moves.forEach((m) => {
      const sk = I.slotKey(m.srcTid, m.srcRow), dk = I.slotKey(m.dstTid, m.dstRow), dr = Number(m.dstRow);
      const saved = savedMap ? savedMap[sk] : (sceneOverriddenClipFollows[sk] ? Object.assign({}, sceneOverriddenClipFollows[sk]) : null);
      if (!copy && sk !== dk && !dstSet.has(sk) && sceneOverriddenClipFollows[sk]) { delete sceneOverriddenClipFollows[sk]; touched = true; }
      if (!saved) return;
      touched = true;
      const dstSaved = Object.assign({}, saved, { trackId: m.dstTid, slot: dr });
      if (activeSceneFollow && dr === activeSceneFollow.sceneIdx) sceneOverriddenClipFollows[dk] = dstSaved;
      else restoreCalls.push(buildRestoreCall(dstSaved));
    });
    if (restoreCalls.length) await batchCueProps(restoreCalls);
    if (touched) persistFollowState();
  }
  L._snapshotSlotMoves = (moves) => {
    const out = Object.create(null);
    (moves || []).forEach((m) => { const k = I.slotKey(m.srcTid, m.srcRow); if (sceneOverriddenClipFollows[k]) out[k] = Object.assign({}, sceneOverriddenClipFollows[k]); });
    return out;
  };
  L._onSlotsMoved = (moves, copy, snap) => applySlotMoves(moves, !!copy, snap);
  L._captureLaunchMaps = () => JSON.parse(JSON.stringify({ quant: I.captureQuantMap ? I.captureQuantMap() : {}, mode: I.captureModeMaps ? I.captureModeMaps() : {}, userFollow: userSlotFollows, overridden: sceneOverriddenClipFollows, suspended: suspendedEngineFollows, remembered: rememberedClipFollow, sceneFollow: (S.session && S.session.sceneFollowActions) || {} }));
  function reconcileActiveSceneFollow(mapRow) {
    if (!activeSceneFollow) return;
    const nr = typeof mapRow === 'function' ? mapRow(activeSceneFollow.sceneIdx) : activeSceneFollow.sceneIdx;
    const cfg = (Number.isInteger(nr) && nr >= 0) ? L.getSceneFollowConfig(nr) : null;
    if (!cfg || !cfg.enabled || (cfg.actionA === 'none' && cfg.actionB === 'none')) { activeSceneFollow = null; return; }
    activeSceneFollow.sceneIdx = nr; activeSceneFollow.cfg = cfg;
  }
  L._restoreLaunchMaps = (snap, rowMapFn) => {
    if (!snap) return;
    if (I.restoreQuantMap) I.restoreQuantMap(snap.quant);
    if (I.restoreModeMaps) I.restoreModeMaps(snap.mode);
    const rep = (dst, src) => { for (const k of Object.keys(dst)) delete dst[k]; if (src) Object.assign(dst, JSON.parse(JSON.stringify(src))); };
    rep(userSlotFollows, snap.userFollow); rep(sceneOverriddenClipFollows, snap.overridden); rep(suspendedEngineFollows, snap.suspended); rep(rememberedClipFollow, snap.remembered);
    if (S.session && snap.sceneFollow) S.session.sceneFollowActions = JSON.parse(JSON.stringify(snap.sceneFollow));
    reconcileActiveSceneFollow(rowMapFn);
    persistFollowState();
    if (typeof L.syncSlotDecorations === 'function') L.syncSlotDecorations();
    if (HX.emit) HX.emit('scene-follow', { restored: true });
  };
  L._getUnsuppressedSlotFollow = (tid, slot) => { const s = sceneOverriddenClipFollows[I.slotKey(tid, slot)]; return s ? Object.assign({}, s) : null; };
  let sceneOpBusyFlag = false;
  L._setSceneOpBusy = (b) => { sceneOpBusyFlag = !!b; };
  function remapSceneRows(mapRow, copyFromTo) {
    if (typeof mapRow !== 'function') return;
    if (S.session && S.session.sceneFollowActions) {
      const nextSf = {};
      for (const k of Object.keys(S.session.sceneFollowActions)) {
        const nk = mapRow(Number(k));
        if (!Number.isInteger(nk) || nk < 0) continue;
        const v = Object.assign({}, S.session.sceneFollowActions[k]);
        if (Array.isArray(v.jumpTargetsA)) v.jumpTargetsA = v.jumpTargetsA.map(mapRow).filter((x) => Number.isInteger(x) && x >= 0);
        if (Array.isArray(v.jumpTargetsB)) v.jumpTargetsB = v.jumpTargetsB.map(mapRow).filter((x) => Number.isInteger(x) && x >= 0);
        nextSf[nk] = v;
      }
      if (copyFromTo && nextSf[copyFromTo.from]) nextSf[copyFromTo.to] = Object.assign({}, nextSf[copyFromTo.from]);
      S.session.sceneFollowActions = nextSf;
    }
    /* Remap & prune per-slot maps BEFORE cancelling a deleted activeSceneFollow so deleted rows are never restored onto shifted clips (R5-2) */
    if (typeof I.remapSlotKeyMap === 'function') [sceneOverriddenClipFollows, suspendedEngineFollows, userSlotFollows, rememberedClipFollow].forEach((m) => I.remapSlotKeyMap(m, mapRow, copyFromTo));
    if (typeof I.remapQuantMaps === 'function') I.remapQuantMaps(mapRow, copyFromTo);
    if (typeof I.remapModeMaps === 'function') I.remapModeMaps(mapRow, copyFromTo);
    if (activeSceneFollow) {
      const nr = mapRow(activeSceneFollow.sceneIdx);
      if (!Number.isInteger(nr) || nr < 0) cancelActiveSceneFollow();
      else {
        activeSceneFollow.sceneIdx = nr;
        if (S.session && S.session.sceneFollowActions && S.session.sceneFollowActions[nr]) activeSceneFollow.cfg = L.getSceneFollowConfig(nr);
        else if (activeSceneFollow.cfg) {
          const c = Object.assign({}, activeSceneFollow.cfg);
          if (Array.isArray(c.jumpTargetsA)) c.jumpTargetsA = c.jumpTargetsA.map(mapRow).filter((x) => Number.isInteger(x) && x >= 0);
          if (Array.isArray(c.jumpTargetsB)) c.jumpTargetsB = c.jumpTargetsB.map(mapRow).filter((x) => Number.isInteger(x) && x >= 0);
          activeSceneFollow.cfg = c;
        }
      }
    }
    persistFollowState();
    if (typeof L.syncSlotDecorations === 'function') L.syncSlotDecorations();
    if (HX.emit) HX.emit('scene-follow', { remapped: true });
  }
  L._remapSceneRows = remapSceneRows;
  function remapSceneReorder(f, t) { remapSceneRows((r) => (r === f ? t : (f < t && r > f && r <= t) ? r - 1 : (t < f && r >= t && r < f) ? r + 1 : r)); }

  I.followStore = { userSlotFollows, suspendedEngineFollows, clearUserSlotFollow, persistFollowState };

  /* Shift+Enter toggles Follow Actions on selected Session clip (gated by Global Follow OFF) */
  L.toggleSelectedClipFollowAction = function () {
    let tid = null, n = null;
    const cid = S.ui && typeof S.ui.clipId === 'string' ? S.ui.clipId : '';
    if (cid.startsWith('cue:')) { const rest = cid.slice(4), i = rest.lastIndexOf(':'); if (i > 0) { tid = rest.slice(0, i); n = Number(rest.slice(i + 1)); } }
    if (tid == null && typeof document !== 'undefined' && document && document.activeElement && document.activeElement.classList && document.activeElement.classList.contains('slot') && document.activeElement.classList.contains('clip')) {
      const p = I.parseSlotKey(document.activeElement.dataset && document.activeElement.dataset.key);
      if (p) { tid = p.trackId; n = p.slot; }
    }
    if (tid == null || !Number.isInteger(n)) return false;
    const eng = !!(HX.cues && typeof HX.cues.available === 'function' && HX.cues.available()), k = I.slotKey(tid, n);
    if (eng && HX.cues && typeof HX.cues.slot === 'function') {
      const cs = HX.cues.slot(tid, n);
      if (!cs || cs.empty) return false;
      if (!I.state.globalFollowEnabled) {
        const curSaved = suspendedEngineFollows[k];
        if (curSaved && curSaved.follow_action && curSaved.follow_action !== 'none') {
          rememberedClipFollow[k] = Object.assign({}, curSaved); delete suspendedEngineFollows[k]; persistFollowState();
          if (typeof HX.toast === 'function') HX.toast('Follow Action OFF (Global Follow Actions is OFF)', 1600);
        } else {
          const prev = rememberedClipFollow[k], nextAction = (prev && prev.follow_action && prev.follow_action !== 'none') ? prev.follow_action : 'next';
          const tr = I.translateFollowActionForEngine(nextAction, n, tid, prev && prev.jump_targets);
          suspendedEngineFollows[k] = { trackId: tid, slot: n, follow_action: tr.action, follow_action2: 'none', jump_targets: tr.targets || [], jump_targets2: [] };
          persistFollowState();
          if (typeof HX.toast === 'function') HX.toast('Follow Action saved ON (Global Follow Actions is OFF)', 1800);
        }
        if (typeof L.syncSlotDecorations === 'function') L.syncSlotDecorations();
        return true;
      }
      const cur = cs.followAction || cs.follow_action || 'none';
      const sendProps = (props) => (typeof HX.cueSetProps === 'function' ? HX.cueSetProps(tid, n, props)
        : (HX.mcp && HX.mcp.call ? HX.mcp.call('cue_set_props', Object.assign({ track_id: tid, slot: n }, props)).catch(() => {}) : null));
      if (cur !== 'none') {
        rememberedClipFollow[k] = { follow_action: cur, jump_targets: cs.jumpTargets || cs.jump_targets || [] };
        delete userSlotFollows[k]; sendProps({ follow_action: 'none' }); cs.followAction = 'none';
        if (typeof HX.toast === 'function') HX.toast('Follow Action OFF', 1400);
      } else {
        const prev = rememberedClipFollow[k], nextAction = (prev && prev.follow_action && prev.follow_action !== 'none') ? prev.follow_action : 'next';
        userSlotFollows[k] = { follow_action: nextAction };
        const tr = I.translateFollowActionForEngine(nextAction, n, tid, prev && prev.jump_targets);
        const props = { follow_action: tr.action }; if (tr.targets && tr.targets.length) props.jump_targets = tr.targets;
        sendProps(props); cs.followAction = tr.action; if (tr.targets && tr.targets.length) cs.jumpTargets = tr.targets;
        if (typeof HX.toast === 'function') HX.toast('Follow Action ON (' + nextAction + ')', 1400);
      }
      persistFollowState(); if (typeof L.syncSlotDecorations === 'function') L.syncSlotDecorations();
      return true;
    }
    const dc = I.findDemoClip(tid, n);
    if (!dc) return false;
    const cur = L.getClipConfig(dc), nextEn = !cur.follow.enabled;
    L.setClipConfig(HX.track ? HX.track(tid) : { id: tid }, dc, { follow: { enabled: nextEn, actionA: nextEn && cur.follow.actionA === 'none' ? 'next' : cur.follow.actionA } });
    if (typeof L.syncSlotDecorations === 'function') L.syncSlotDecorations();
    return true;
  };

  /* ── Drift-Free Tempo-Map-Aware Quantized Scene Follow Actions ── */
  function currentBpm(beat) { const b = (typeof HX.bpmAt === 'function' && Number.isFinite(beat)) ? Number(HX.bpmAt(beat)) : 0; return b > 0 ? b : ((S.session && S.session.tempo > 0) ? Number(S.session.tempo) : 120); }
  function getSceneName(idx) {
    if (typeof HX.getSceneName === 'function') { const n = HX.getSceneName(idx); if (n) return String(n); }
    if (typeof document !== 'undefined' && document && typeof document.querySelector === 'function') {
      const el = document.querySelector('#viewSession .scene[data-key="scene:' + idx + '"] .scene-name');
      if (el && el.textContent) return el.textContent.trim();
    }
    return S.scenes && S.scenes[idx] && S.scenes[idx].name ? String(S.scenes[idx].name) : '';
  }
  /* quarter-note beats per bar (6/8 → 3); a malformed meter (string, 0, NaN) used to yield NaN and push every follow due beat to NaN */
  function beatsPerBar() { const m = (S.session && (S.session.meter || S.session.timeSig)) || [4, 4], num = Number(m && m[0]), den = Number(m && m[1]); return Math.max(1, (Number.isFinite(num) && num > 0 ? num : 4) * (4 / (Number.isFinite(den) && den > 0 ? den : 4))); }
  function actualTransportBeat() {
    if (HX.cues && typeof HX.cues.available === 'function' && HX.cues.available() && HX.cues.sample > 0) {
      const sec = HX.cues.sample / (HX.cues.sr || (S.session && S.session.sampleRate) || 48000);
      return typeof HX.secToBeats === 'function' ? HX.secToBeats(sec) : (sec * ((S.session && S.session.tempo > 0) ? S.session.tempo : 120)) / 60;
    }
    return typeof HX.pos === 'function' ? HX.pos() : 0;
  }
  function getSceneOccupancy() {
    const rows = I.totalSceneRows(), mask = new Array(rows).fill(false);
    if (HX.cues && typeof HX.cues.available === 'function' && HX.cues.available() && HX.cues.tracks) {
      for (const tid of Object.keys(HX.cues.tracks)) {
        const sl = HX.cues.tracks[tid] && HX.cues.tracks[tid].slots;
        if (!sl) continue;
        for (const sk of Object.keys(sl)) { const s = sl[sk], n = Number(s && s.slot != null ? s.slot : sk); if (s && !s.empty && Number.isInteger(n) && n >= 0 && n < rows) mask[n] = true; }
      }
      return mask;
    }
    if (Array.isArray(S.scenes)) for (let i = 0; i < Math.min(rows, S.scenes.length); i++) mask[i] = !!(S.scenes[i] && Array.isArray(S.scenes[i].slots) && S.scenes[i].slots.some(Boolean));
    return mask;
  }
  function sceneLinkedBeats(sceneIdx, bpb) {
    let maxBeats = 0;
    if (HX.cues && HX.cues.tracks) for (const tid of Object.keys(HX.cues.tracks)) {
      const s = HX.cues.tracks[tid] && HX.cues.tracks[tid].slots && HX.cues.tracks[tid].slots[sceneIdx];
      if (s && !s.empty && Number(s.beats) > maxBeats) maxBeats = Number(s.beats);
    }
    return maxBeats > 0 ? maxBeats : bpb;
  }
  L.getSceneFollowConfig = function (sceneIdx) { return L.normalizeSceneFollow(S.session && S.session.sceneFollowActions && S.session.sceneFollowActions[Math.max(0, Math.floor(Number(sceneIdx) || 0))]); };
  L.setSceneFollowConfig = function (sceneIdx, patch) {
    const idx = Math.max(0, Math.floor(Number(sceneIdx) || 0)), merged = L.normalizeSceneFollow(Object.assign({}, L.getSceneFollowConfig(idx), patch || {}));
    if (S.session) S.session.sceneFollowActions = Object.assign({}, S.session.sceneFollowActions || {}, { [idx]: merged });
    persistFollowState();
    if (HX.mcp && HX.mcp.connected && I.hasAdvertisedTool('scene_set_follow_action')) {
      const wire = Object.assign({
        scene: idx,
        action_a: merged.actionA,
        action_b: merged.actionB,
        chance_a: merged.chanceA,
        follow_length_bars: merged.bars,
        follow_length_beats: merged.beats,
        follow_length_sixteenths: merged.sixteenths,
      }, merged);
      HX.mcp.call('scene_set_follow_action', wire, { quiet: true }).catch(() => {});
    }
    if (typeof L.syncSlotDecorations === 'function') L.syncSlotDecorations();
    if (HX.emit) HX.emit('scene-follow', { scene: idx, config: merged });
    return merged;
  };
  L.resolveSceneFollowAction = (sceneIdx, totalScenesOrMask, cfg, rng) => L.resolveFollowAction(sceneIdx, totalScenesOrMask, Object.assign({}, L.normalizeSceneFollow(cfg || L.getSceneFollowConfig(sceneIdx)), { linked: false }), rng);
  L.getActiveSceneFollow = () => (activeSceneFollow ? Object.assign({}, activeSceneFollow) : null);
  L.onSceneLaunched = function (sceneIdx, opts) {
    const o = opts || {}, idx = Math.max(0, Math.floor(Number(sceneIdx) || 0));
    const gridAdvances = !o.viaFollow && typeof HX.getSelectNextSceneOnLaunch === 'function' && HX.getSelectNextSceneOnLaunch() && typeof HX.getSelectedScene === 'function';
    if (!gridAdvances && typeof L.setSelectedScene === 'function') L.setSelectedScene(idx);
    activeSceneFollow = null; restoreSceneOverriddenClips();
    if (!I.state.globalFollowEnabled) return null;
    const cfg = L.getSceneFollowConfig(idx);
    if (!cfg.enabled || (cfg.actionA === 'none' && cfg.actionB === 'none')) return null;
    const bpb = beatsPerBar(), curBeat = typeof o.beat === 'number' && Number.isFinite(o.beat) ? o.beat : actualTransportBeat();
    const qBeats = L.quantizeToBeats(L.getGlobalQuantize(), bpb);
    const rolling = !!(HX.T && HX.T.playing) || !!(HX.cues && HX.cues.rolling);
    const eng = !!(HX.cues && typeof HX.cues.available === 'function' && HX.cues.available());
    const startBeat = typeof o.exactStartBeat === 'number' && Number.isFinite(o.exactStartBeat)
      ? o.exactStartBeat : (rolling && qBeats > 0 ? Math.ceil((curBeat - 1e-6) / qBeats) * qBeats : curBeat);
    const durBeats = L.followDurationBeats(cfg, sceneLinkedBeats(idx, bpb), bpb), triggerBeat = startBeat + durBeats;
    const leadBeats = (eng && qBeats > 0) ? Math.min(0.5, qBeats * 0.25, durBeats * 0.25) : 0, fireAtBeat = triggerBeat - leadBeats;
    const remainingBeats = typeof o.overshootBeats === 'number' && Number.isFinite(o.overshootBeats)
      ? Math.max(0, durBeats - leadBeats + (Number(o.prevLeadBeats) || 0) - o.overshootBeats) : Math.max(0, fireAtBeat - curBeat);
    suppressClipFollowsForScene(idx);
    const nowMs = (typeof performance !== 'undefined' && performance && typeof performance.now === 'function') ? performance.now() : Date.now();
    const curSample = (eng && HX.cues && HX.cues.sample > 0) ? HX.cues.sample : null;
    activeSceneFollow = { sceneIdx: idx, startBeat, triggerBeat, fireAtBeat, leadBeats, remainingBeats, lastBeat: curBeat, lastBpm: currentBpm(curBeat), lastSample: curSample, lastNowMs: nowMs, cfg };
    return activeSceneFollow;
  };
  L.tickSceneFollow = function (beat) {
    if (sceneOpBusyFlag || !activeSceneFollow || !I.state.globalFollowEnabled || (HX.T && !HX.T.playing) || typeof beat !== 'number' || !Number.isFinite(beat)) return null;

    const cur = activeSceneFollow, bpb = beatsPerBar();
    const bpm = currentBpm(beat);
    const nowMs = (typeof performance !== 'undefined' && performance && typeof performance.now === 'function') ? performance.now() : Date.now();
    const eng = !!(HX.cues && typeof HX.cues.available === 'function' && HX.cues.available());
    const curSample = (eng && HX.cues.sample > 0) ? HX.cues.sample : null;
    let delta = 0;
    if (cur.lastBpm && Math.abs(bpm - cur.lastBpm) > 1e-3) {
      /* Tempo changed: beat was rescaled by new BPM — integrate elapsed musical beats via sample/wall time (R2-07) */
      const sr = (HX.cues && HX.cues.sr) || (S.session && S.session.sampleRate) || 48000;
      const dtSec = (curSample != null && cur.lastSample != null && curSample >= cur.lastSample)
        ? ((curSample - cur.lastSample) / sr)
        : Math.max(0, Math.min(0.25, (nowMs - (cur.lastNowMs || nowMs)) / 1000));
      delta = (dtSec * bpm) / 60;
      cur.lastBpm = bpm;
    } else if (beat >= cur.lastBeat) {
      delta = beat - cur.lastBeat;
    } else if (cur.lastBeat - beat > 0.5) {
      const loopStart = (HX.T && typeof HX.T.loopStart === 'number') ? HX.T.loopStart : 0;
      const loopEnd = (HX.T && typeof HX.T.loopEnd === 'number' && HX.T.loopEnd > loopStart)
        ? HX.T.loopEnd : Math.max(cur.lastBeat, Math.ceil(cur.lastBeat / bpb) * bpb);
      delta = Math.max(0, (loopEnd - cur.lastBeat) + Math.max(0, beat - loopStart));
    }
    cur.lastBeat = beat;
    cur.lastSample = curSample;
    cur.lastNowMs = nowMs;
    cur.remainingBeats -= delta;
    if (cur.remainingBeats > 1e-6) return null;

    const overshootBeats = Math.max(0, -cur.remainingBeats);
    activeSceneFollow = null;
    const mask = getSceneOccupancy();
    const res = L.resolveSceneFollowAction(cur.sceneIdx, mask.some(Boolean) && mask[cur.sceneIdx] ? mask : I.totalSceneRows(), cur.cfg);
    if (res.action === 'stop') {
      restoreSceneOverriddenClips();
      if (typeof HX.stopAllClips === 'function') HX.stopAllClips();
    } else if (res.targetSlot != null && typeof HX.launchScene === 'function') {
      if (!HX.launchScene._sessionLaunchWrapped) {
        const nextName = getSceneName(res.targetSlot);
        if (nextName && typeof HX.applySceneHeader === 'function') HX.applySceneHeader(nextName);
      }
      internalSceneChain = true;
      try { HX.launchScene(res.targetSlot, { viaFollow: true }); } finally { internalSceneChain = false; }
      L.onSceneLaunched(res.targetSlot, { exactStartBeat: cur.triggerBeat, beat, overshootBeats, prevLeadBeats: cur.leadBeats, viaFollow: true });
    } else {
      /* 'none' or unresolved action cleanly restores overridden clip Follow Actions (R2-12) */
      restoreSceneOverriddenClips();
    }
    if (HX.emit) HX.emit('scene-follow-fired', { from: cur.sceneIdx, targetBeat: cur.triggerBeat, result: res });
    return res;
  };

  /* Idempotent single-hook wrapper + HX.on('scene-launched') subscriber (R2-06: exactly one onSceneLaunched per launch) */
  function wrapLaunchScene() {
    if (launchSceneHooked || typeof HX.launchScene !== 'function' || HX.launchScene._hxSceneFollowWrapped) return;
    const prev = HX.launchScene;
    const wrapped = function (n) {
      sawSceneLaunchEvent = false;
      const r = prev.apply(this, arguments);
      if (!internalSceneChain && !sawSceneLaunchEvent) {
        L.onSceneLaunched(n);
        /* clips.js's mountSession wrapper sits OUTSIDE this one and emits 'scene-launched' after we
           return; mark this launch handled so the subscriber does not run it a second time. */
        handledByWrapper = Number(n);
        const clear = () => { handledByWrapper = null; };
        if (typeof queueMicrotask === 'function') queueMicrotask(clear); else Promise.resolve().then(clear);
      }
      return r;
    };
    wrapped._hxSceneFollowWrapped = true;
    if (prev._sessionLaunchWrapped) wrapped._sessionLaunchWrapped = true;
    HX.launchScene = wrapped;
    launchSceneHooked = true;
  }
  function cancelActiveSceneFollow() { if (activeSceneFollow || Object.keys(sceneOverriddenClipFollows).length) { activeSceneFollow = null; restoreSceneOverriddenClips(); } }
  function hasTrackPlayingScene(sceneIdx, excludeTid) {
    const ex = excludeTid != null ? String(excludeTid) : null;
    if (HX.cues && typeof HX.cues.available === 'function' && HX.cues.available() && HX.cues.tracks) {
      for (const tid of Object.keys(HX.cues.tracks)) {
        if (ex != null && String(tid) === ex) continue;
        const tr = HX.cues.tracks[tid], s = tr && tr.slots && tr.slots[sceneIdx];
        if (tr && (tr.playingSlot === sceneIdx || (s && !s.empty && (s.queued || s.state === 'running' || s.state === 'waiting_to_start' || s.state === 'waiting_to_switch' || s.state === 'waiting_for_retrigger')))) return true;
      }
      return false;
    }
    return !!(S.launched && Object.keys(S.launched).some((tid) => (ex == null || String(tid) !== ex) && S.launched[tid] && S.launched[tid].scene === sceneIdx));
  }
  function handleBackToArrangement(payload) {
    const tid = payload && payload.trackId != null && String(payload.trackId) !== '' ? String(payload.trackId) : null;
    if (!tid) { cancelActiveSceneFollow(); return; }
    restoreSceneOverriddenClips(tid);
    if (activeSceneFollow && !hasTrackPlayingScene(activeSceneFollow.sceneIdx, tid)) cancelActiveSceneFollow();
  }
  function wrapBackToArrangement() {
    if (typeof HX.backToArrangement !== 'function' || HX.backToArrangement._hxSceneFollowWrapped) return;
    const prev = HX.backToArrangement, wrapped = function (trackId) { sawBtaEvent = false; const r = prev.apply(this, arguments); if (!sawBtaEvent) handleBackToArrangement(trackId != null && String(trackId) !== '' ? { trackId } : null); return r; };
    wrapped._hxSceneFollowWrapped = true; HX.backToArrangement = wrapped;
  }
  let inMoveHook = false;
  function wrapGridOps() {
    if (typeof HX.moveOrCopySlot === 'function' && !HX.moveOrCopySlot._hxFollowWrapped) {
      const prevMove = HX.moveOrCopySlot;
      const wrappedMove = async function (srcTid, srcRow, dstTid, dstRow, copy) {
        if (prevMove._handlesLaunchMaps) { inMoveHook = true; try { return await prevMove.apply(this, arguments); } finally { inMoveHook = false; } }
        const m = [{ srcTid, srcRow, dstTid, dstRow }], snap = L._snapshotSlotMoves(m);
        inMoveHook = true;
        try { const ok = await prevMove.apply(this, arguments); if (ok !== false) await applySlotMoves(m, !!copy, snap); return ok; } finally { inMoveHook = false; }
      };
      wrappedMove._hxFollowWrapped = true; HX.moveOrCopySlot = wrappedMove;
    }
    if (typeof HX.cueSetClip === 'function' && !HX.cueSetClip._hxFollowWrapped) {
      const prevSet = HX.cueSetClip;
      const wrappedSet = async function (tid, n, src) {
        const wasInMove = inMoveHook, res = await prevSet.apply(this, arguments);
        if (!wasInMove && !inMoveHook && src) {
          const k = I.slotKey(tid, n);
          if (src.clear) { if (sceneOverriddenClipFollows[k]) { delete sceneOverriddenClipFollows[k]; persistFollowState(); } }
          else if (src.regionId || src.file) {
            const mk = Object.keys(sceneOverriddenClipFollows).find((ok) => { const s = sceneOverriddenClipFollows[ok]; return ok !== k && ((src.regionId && s.regionId === src.regionId) || (src.file && s.file === src.file)); });
            if (mk) { const p = I.parseSlotKey(mk); if (p) await applySlotMoves([{ srcTid: p.trackId, srcRow: p.slot, dstTid: tid, dstRow: n }], true, { [mk]: Object.assign({}, sceneOverriddenClipFollows[mk]) }); }
          }
        }
        return res;
      };
      wrappedSet._hxFollowWrapped = true; HX.cueSetClip = wrappedSet;
    }
    if (typeof HX.reorderScene === 'function' && !HX.reorderScene._hxFollowWrapped) {
      const prevReo = HX.reorderScene;
      const wrappedReo = async function (fromIdx, toIdx) {
        const f = Number(fromIdx), t = Number(toIdx), ok = await prevReo.apply(this, arguments);
        if (!prevReo._handlesSceneRemap && ok && Number.isInteger(f) && Number.isInteger(t) && f !== t) remapSceneReorder(f, t);
        return ok;
      };
      wrappedReo._hxFollowWrapped = true; HX.reorderScene = wrappedReo;
    }
  }
  L._wrapGridOps = wrapGridOps;
  wrapLaunchScene(); wrapBackToArrangement(); wrapGridOps();

  function handleGlobalFollowClick(e) {
    const tgt = e && e.target;
    if (!tgt || typeof tgt.closest !== 'function') return;
    if (tgt.closest('#btnGlobalFollow')) {
      if ((HX.midiMap && HX.midiMap.isMapMode && HX.midiMap.isMapMode()) || (HX.keyMap && HX.keyMap.isMode && HX.keyMap.isMode())) return;
      if (e.preventDefault) e.preventDefault(); if (e.stopPropagation) e.stopPropagation(); if (e.stopImmediatePropagation) e.stopImmediatePropagation();
      L.toggleGlobalFollowEnabled(); return;
    }
    if (typeof document !== 'undefined' && document && document.getElementById && document.getElementById('hxSceneFollowPopover') && !tgt.closest('#hxSceneFollowPopover, .scene-fa-btn') && typeof L.closeSceneFollowPopover === 'function') L.closeSceneFollowPopover();
  }
  L.tickDemoFollowActions = function (beat, rng) {
    if (!I.state.globalFollowEnabled || !S.launched || (HX.T && !HX.T.playing) || (HX.cues && HX.cues.available && HX.cues.available()) || typeof beat !== 'number' || !Number.isFinite(beat)) return [];
    const bpb = beatsPerBar(), fired = [];
    for (const tid of Object.keys(S.launched)) {
      const entry = S.launched[tid];
      if (!entry || entry.queued || entry._followDone || (activeSceneFollow && activeSceneFollow.sceneIdx === entry.scene)) continue;
      const dc = I.findDemoClip(tid, entry.scene) || (entry.clipId && HX.findClip && HX.findClip(entry.clipId) && HX.findClip(entry.clipId).clip);
      if (!dc) continue;
      const cfg = L.getClipConfig(dc);
      if (!cfg.follow.enabled || (cfg.follow.actionA === 'none' && cfg.follow.actionB === 'none')) continue;
      const dueBeat = (entry.startBeat || 0) + L.followDurationBeats(cfg.follow, entry.len || bpb, bpb);
      if (beat < dueBeat - 1e-6) continue;
      const res = L.resolveFollowAction(entry.scene, I.getTrackSlotOccupancy(tid), cfg, rng);
      if (res.action === 'stop') { if (typeof HX.stopTrackClip === 'function') HX.stopTrackClip(tid); }
      else if (res.targetSlot != null && typeof HX.launch === 'function') { HX.launch(tid, res.targetSlot); if (S.launched[tid]) { S.launched[tid].queued = false; S.launched[tid].startBeat = dueBeat; } }
      else entry._followDone = true;
      fired.push({ trackId: tid, from: entry.scene, result: res, dueBeat });
    }
    return fired;
  };

  hydrateFollowState();
  if (typeof HX.onFrame === 'function') HX.onFrame((beat) => { L.tickSceneFollow(beat); L.tickDemoFollowActions(beat); });
  if (typeof document !== 'undefined' && document && typeof document.addEventListener === 'function') document.addEventListener('click', handleGlobalFollowClick, true);
  if (typeof HX.on === 'function') {
    const rehook = () => { wrapLaunchScene(); wrapBackToArrangement(); wrapGridOps(); };
    HX.on('scene-launched', (payload) => {
      const idx = typeof payload === 'number' ? payload : (payload && (payload.scene != null ? payload.scene : payload.idx));
      if (!Number.isFinite(Number(idx))) return;
      sawSceneLaunchEvent = true;
      if (handledByWrapper === Number(idx)) { handledByWrapper = null; return; }
      if (!internalSceneChain) L.onSceneLaunched(Number(idx), payload && typeof payload === 'object' ? payload : undefined);
    });
    HX.on('back-to-arrangement', (p) => { sawBtaEvent = true; handleBackToArrangement(p); });
    HX.on('session', () => { activeSceneFollow = null; if (L.closeSceneFollowPopover) L.closeSceneFollowPopover(); hydrateFollowState(); rehook(); });
    HX.on('live', () => { hydrateFollowState(); rehook(); });
    HX.on('view', () => wrapGridOps());
    HX.on('cues-structure', async () => {
      wrapGridOps();
      if (!activeSceneFollow && Object.keys(sceneOverriddenClipFollows).length && HX.mcp && HX.mcp.connected) await restoreSceneOverriddenClips();
      await recomputeGroupFollowTargets(); await reassertSceneOverrides();
    });
    HX.on('transport', () => { if (HX.T && !HX.T.playing && activeSceneFollow) cancelActiveSceneFollow(); });
  }
})();
