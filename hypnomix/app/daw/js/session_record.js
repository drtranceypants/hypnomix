/* HypnoMix · Session View Selected Scene Navigation & Session Record:
   - Selected Scene Up/Down/Launch
   - Session Record (#btnSessionRec), armed empty-slot Clip Record buttons & Alt+dblclick
   - Safely awaits track_set_rec_enable(false) via track_get_info polling before cue_record_arm (fixes F-01 & F-11)
   - Async wait:true stop with "finishing…" feedback, cue_list clip verification before loop playback & real regionId Redo (fixes F-01 & F-12) */
(function () {
  'use strict';
  const HX = window.HX || (window.HX = {});
  const L = HX.launch;
  if (!L || !L._internal) return;
  const I = L._internal;
  const S = I.S;
  const H = (HX.opHandlers = HX.opHandlers || {});

  /* ── Selected Scene Tracking (single source of truth: S.ui.selectedScene) ── */
  let fallbackSelectedScene = (S.ui && Number.isInteger(S.ui.selectedScene)) ? S.ui.selectedScene : 0;
  function clampSceneIdx(idx) {
    return Math.max(0, Math.min(Math.max(0, I.totalSceneRows() - 1), Math.floor(Number(idx) || 0)));
  }
  L.getSelectedScene = function () {
    return clampSceneIdx(S.ui && Number.isInteger(S.ui.selectedScene) ? S.ui.selectedScene : fallbackSelectedScene);
  };
  L.setSelectedScene = function (idx) {
    const next = clampSceneIdx(idx);
    fallbackSelectedScene = next;
    if (S.ui) S.ui.selectedScene = next;
    if (typeof L.syncSlotDecorations === 'function') L.syncSlotDecorations();
    if (HX.emit) HX.emit('selected-scene', next);
    return next;
  };

  L.moveSelectedScene = function (delta) {
    const next = L.setSelectedScene(L.getSelectedScene() + (delta < 0 ? -1 : 1));
    if (typeof HX.info === 'function') HX.info('Selected Scene ' + (next + 1));
    return next;
  };

  L.launchSelectedScene = function () {
    const idx = L.getSelectedScene();
    if (typeof HX.launchScene === 'function') HX.launchScene(idx);
    else if (typeof L.onSceneLaunched === 'function') L.onSceneLaunched(idx);
    return idx;
  };

  /* ── Session Record State & Helpers ── */
  const activeRecordingSlots = new Map(); /* slotKey -> { trackId, slot, startedAt, prevTrackRecEnabled, prevRegionId, finishing } */
  const slotSourceRegion = Object.create(null); /* slotKey -> persistent RegionFactory ID (survives the engine's cue-clone IDs on Redo/overwrite) */
  let sessionRecFinishing = 0; /* a counter: with N parallel stops the first to finish must not clear "finishing" */
  const pendingStarts = new Set(); /* slotKey of a cue_record_arm still in flight: a second click must not arm twice */

  function sleepMs(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  function formatErrorSentence(err, fallback) {
    const raw = String((err && err.message) || err || fallback || 'Session Record failed.').replace(/\s+/g, ' ').trim();
    if (!raw) return fallback || 'Session Record failed.';
    const m = raw.match(/^.*?[.!?](?=\s+|$)/);
    const first = (m ? m[0] : raw).slice(0, 140);
    return /[.!?]$/.test(first) ? first : (first + '.');
  }

  function persistRecordingSlots(broadcast) {
    const list = Array.from(activeRecordingSlots.values()).map((it) => ({
      trackId: it.trackId, slot: it.slot, startedAt: it.startedAt,
      prevTrackRecEnabled: !!it.prevTrackRecEnabled, prevRegionId: it.prevRegionId || null,
    }));
    I.writePersistedSession({ activeRecordingSlots: list });
    if (broadcast !== false && HX.tabLeader && typeof HX.tabLeader.broadcast === 'function') {
      HX.tabLeader.broadcast({ type: 'session-rec-sync', slots: list });
    }
  }

  function getEngineRecordingSlots() {
    const out = [];
    if (!(HX.cues && HX.cues.tracks)) return out;
    for (const tid of Object.keys(HX.cues.tracks)) {
      const tr = HX.cues.tracks[tid];
      if (!tr || !tr.slots) continue;
      for (const sk of Object.keys(tr.slots)) {
        const s = tr.slots[sk];
        if (s && (s.recording || s.recordState === 'recording' || s.recordState === 'armed')) {
          out.push({ trackId: tid, slot: Number(s.slot != null ? s.slot : sk) });
        }
      }
    }
    return out;
  }

  function getAllActiveRecordingSlots() {
    const seen = new Set(), out = [];
    for (const it of activeRecordingSlots.values()) {
      const k = I.slotKey(it.trackId, it.slot);
      if (!seen.has(k)) { seen.add(k); out.push({ trackId: it.trackId, slot: it.slot }); }
    }
    const eng = getEngineRecordingSlots();
    for (let i = 0; i < eng.length; i++) {
      const k = I.slotKey(eng[i].trackId, eng[i].slot);
      if (!seen.has(k)) { seen.add(k); out.push(eng[i]); }
    }
    return out;
  }

  function hydrateRecordingSlots(overrideList) {
    const hasOverride = Array.isArray(overrideList);
    const saved = hasOverride ? null : I.readPersistedSession();
    const hasPersisted = hasOverride || (saved && Array.isArray(saved.activeRecordingSlots));
    const list = hasOverride ? overrideList : (hasPersisted ? saved.activeRecordingSlots : []);
    const rolling = !!(HX.cues && HX.cues.rolling) || !!(HX.T && HX.T.playing);
    const hasLiveCuePoll = !!(HX.cues && HX.cues.available && HX.cues.available() && Number(HX.cues.at) > 0);
    const desired = new Set();
    let pruned = false, changed = false;
    for (let i = 0; i < list.length; i++) {
      const it = list[i];
      if (!it || it.trackId == null || !Number.isInteger(Number(it.slot))) continue;
      const k = I.slotKey(it.trackId, Number(it.slot));
      if (!hasOverride) {
        const cs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(it.trackId, Number(it.slot)) : null;
        const alreadyCaptured = !!(hasLiveCuePoll && cs && !cs.empty && (!it.prevRegionId || String(cs.regionId || '') !== String(it.prevRegionId)) && cs.recordState !== 'recording' && cs.recordState !== 'armed');
        const oldEnough = !it.startedAt || (Date.now() - it.startedAt > 2500);
        const engineConnectedStopped = !!(hasLiveCuePoll && !rolling && oldEnough && (!cs || (cs.recordState !== 'recording' && cs.recordState !== 'armed')));
        if (alreadyCaptured || engineConnectedStopped) { pruned = true; continue; }
      }
      desired.add(k);
      if (!activeRecordingSlots.has(k)) {
        activeRecordingSlots.set(k, { trackId: String(it.trackId), slot: Number(it.slot), startedAt: it.startedAt || Date.now(), prevTrackRecEnabled: !!it.prevTrackRecEnabled, prevRegionId: it.prevRegionId || null, finishing: false });
        changed = true;
      }
    }
    if (hasPersisted) {
      for (const [k, entry] of Array.from(activeRecordingSlots.entries())) {
        if ((!entry || !entry.finishing) && !desired.has(k)) { activeRecordingSlots.delete(k); changed = true; }
      }
    }
    if (pruned) persistRecordingSlots(false);
    syncSessionRecordButton();
    if (changed && typeof L.syncSlotDecorations === 'function') L.syncSlotDecorations();
  }

  L.isSlotRecording = function (trackId, slot) {
    if (activeRecordingSlots.has(I.slotKey(trackId, slot))) return true;
    const cs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null;
    return !!(cs && (cs.recording || cs.recordState === 'recording' || cs.recordState === 'armed'));
  };

  L.isSessionRecordActive = function () {
    return getAllActiveRecordingSlots().length > 0;
  };
  L.isSessionRecording = L.isSessionRecordActive;
  L.getRecordingSlots = function () {
    return getAllActiveRecordingSlots();
  };

  /* Button state is ALWAYS derived from actual/engine recording state — never stuck lit on failed arm! */
  function syncSessionRecordButton() {
    const active = L.isSessionRecordActive();
    if (S.ui) S.ui.sessionRec = active;
    const doc = typeof document !== 'undefined' ? document : null;
    if (!doc || typeof doc.getElementById !== 'function') return;
    const btn = doc.getElementById('btnSessionRec');
    if (!btn) return;
    if (btn.classList) {
      btn.classList.toggle('on', active);
      btn.classList.toggle('rec', active);
      btn.classList.toggle('finishing', sessionRecFinishing > 0);
    }
    btn.setAttribute('aria-pressed', String(active));
    btn.setAttribute('aria-busy', String(sessionRecFinishing > 0));
    if (btn.dataset) btn.dataset.status = sessionRecFinishing > 0 ? 'finishing' : (active ? 'recording' : 'idle');
  }

  function armedTrackIds() {
    const out = [];
    const tracks = (S.session && Array.isArray(S.session.tracks)) ? S.session.tracks : [];
    for (let i = 0; i < tracks.length; i++) {
      const t = tracks[i];
      if (t && t.arm) out.push(t.id);
    }
    if (!out.length && HX.cues && HX.cues.tracks) {
      for (const tid of Object.keys(HX.cues.tracks)) {
        const ct = HX.cues.tracks[tid];
        if (ct && (ct.armed || ct.recEnabled)) out.push(tid);
      }
    }
    return out;
  }

  function findFirstEmptySlotOnTrack(trackId, preferredSlot) {
    const rows = I.totalSceneRows();
    const isOccupied = (n) => {
      if (HX.cues && typeof HX.cues.slot === 'function' && HX.cues.available && HX.cues.available()) {
        const s = HX.cues.slot(trackId, n);
        return !!(s && !s.empty);
      }
      return !!I.findDemoClip(trackId, n);
    };
    if (Number.isInteger(preferredSlot) && preferredSlot >= 0 && preferredSlot < rows && !isOccupied(preferredSlot)) return preferredSlot;
    for (let i = 0; i < rows; i++) if (!isOccupied(i)) return i;
    return Number.isInteger(preferredSlot) ? preferredSlot : 0;
  }

  /* Engine 0.5.0's track_set_rec_enable is async (submitted:true). Poll track_get_info until recEnabled === false before cue_record_arm! */
  async function ensureTrackDisarmedForCueRecord(trackId) {
    if (!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function')) return { wasEnabled: false };
    let wasEnabled = false;
    const canInfo = !HX.mcp.has || HX.mcp.has('track_get_info');
    if (canInfo) {
      try {
        const info = await HX.mcp.call('track_get_info', { id: trackId }, { quiet: true });
        if (info && (info.recEnabled || info.rec_enabled || info.armed)) wasEnabled = true;
      } catch (_) {}
    } else {
      const t = S.session && Array.isArray(S.session.tracks) ? S.session.tracks.find((x) => x && String(x.id) === String(trackId)) : null;
      wasEnabled = !!(t && t.arm);
    }
    if (!wasEnabled) return { wasEnabled: false };
    if (HX.mcp.has && !HX.mcp.has('track_set_rec_enable')) return { wasEnabled: true };

    await HX.mcp.call('track_set_rec_enable', { id: trackId, value: false }, { quiet: true });
    if (canInfo) {
      const deadline = Date.now() + 1500;
      while (Date.now() < deadline) {
        try {
          const info = await HX.mcp.call('track_get_info', { id: trackId }, { quiet: true });
          if (info && !info.recEnabled && !info.rec_enabled && !info.armed) return { wasEnabled: true, disarmed: true };
        } catch (_) { break; }
        await sleepMs(25);
      }
    }
    return { wasEnabled: true, disarmed: true };
  }

  async function restoreTrackRecEnable(trackId, wasEnabled) {
    if (!wasEnabled) return;
    if (!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function')) return;
    if (HX.mcp.has && !HX.mcp.has('track_set_rec_enable')) return;
    try { await HX.mcp.call('track_set_rec_enable', { id: trackId, value: true }, { quiet: true }); } catch (_) {}
  }

  /* Non-blocking cue_list poll (<= 8 s, 150 ms interval) so MCP stays responsive during bar-boundary finalization (R2-02, R2-03) */
  async function verifyRecordedSlotClip(trackId, slot, stopRes, prevRegionId, opts) {
    const o = opts || {};
    const intervalMs = Math.max(10, Number(o.pollIntervalMs) || 150);
    const maxWaitMs = Math.max(intervalMs, Number(o.pollTimeoutMs) || 8000);
    const stopRid = stopRes && (stopRes.regionId || stopRes.region_id || stopRes.id) ? String(stopRes.regionId || stopRes.region_id || stopRes.id) : null;
    const isNewRegion = (rid) => !!(rid && (!prevRegionId || String(rid) !== String(prevRegionId)));
    const stopImmediateDone = !!(stopRes && stopRes.recordState === 'disabled');
    let regionId = isNewRegion(stopRid) ? stopRid : null;
    let hasClip = !!(stopRes && (stopRes.hasClip || stopRes.has_clip) && (!prevRegionId || isNewRegion(stopRid)));
    let lastCueList = null;

    if (HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function' && (!HX.mcp.has || HX.mcp.has('cue_list'))) {
      const deadline = Date.now() + (stopImmediateDone ? Math.min(maxWaitMs, intervalMs * 3) : maxWaitMs);
      let seenActiveInCueList = false;
      for (let attempt = 0; ; attempt++) {
        try {
          const cl = await HX.mcp.call('cue_list', {}, { quiet: true });
          if (cl && Array.isArray(cl.tracks)) lastCueList = cl;
          const tracks = (cl && Array.isArray(cl.tracks)) ? cl.tracks : [];
          const tr = tracks.find((t) => t && String(t.trackId != null ? t.trackId : t.id) === String(trackId));
          const sl = tr && Array.isArray(tr.slots) ? tr.slots.find((s) => Number(s.slot) === Number(slot)) : null;
          if (sl && (sl.recording || sl.recordState === 'recording' || sl.recordState === 'armed')) {
            seenActiveInCueList = true;
          }
          if (sl && !sl.empty) {
            const slRid = sl.regionId || sl.region_id ? String(sl.regionId || sl.region_id) : null;
            const notRec = sl.recordState !== 'recording' && sl.recordState !== 'armed';
            if (notRec && (!prevRegionId || isNewRegion(slRid))) {
              hasClip = true;
              if (slRid) regionId = slRid;
              break;
            }
          } else if (seenActiveInCueList && (!sl || sl.recordState === 'disabled')) {
            break;
          }
        } catch (_) { break; }
        if (hasClip && regionId && stopImmediateDone) break;
        if (Date.now() >= deadline) break;
        await sleepMs(intervalMs);
      }
    }

    if (hasClip && !regionId && HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function' && (!HX.mcp.has || HX.mcp.has('track_get_regions'))) {
      try {
        const regs = await HX.mcp.call('track_get_regions', { id: trackId }, { quiet: true });
        const list = Array.isArray(regs) ? regs : (regs && Array.isArray(regs.regions) ? regs.regions : []);
        const last = list.length ? list[list.length - 1] : null;
        if (last) regionId = last.regionId || last.region_id || last.id || null;
      } catch (_) {}
    }

    return { hasClip, regionId, cueList: lastCueList };
  }

  /* ── Store Undo/Redo handler for recorded Session takes via real Engine 0.5.0 cue_set_clip + send() (R2-01 / F-12).
     NOTE: Do NOT set `undo:` property — regions.js:HX.engineUndoOp checks `H[param].undo !== undefined` and would route to the engine's arrangement session_undo! ── */
  H.sessionRecordTake = {
    storeOwned: true,
    get: (op) => {
      if (op.demoSlot) {
        const sc = S.scenes && S.scenes[op.slot];
        return sc && sc.slots ? sc.slots[op.trackIdx] || null : null;
      }
      const cs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(op.trackId, op.slot) : null;
      return cs && !cs.empty && (cs.regionId || cs.region_id) ? String(cs.regionId || cs.region_id) : null;
    },
    apply(op, v) {
      if (op.demoSlot && S.scenes && S.scenes[op.slot] && Array.isArray(S.scenes[op.slot].slots)) {
        S.scenes[op.slot].slots[op.trackIdx] = v || null;
        if (typeof L.syncSlotDecorations === 'function') L.syncSlotDecorations({ full: true });
      }
    },
    async send(op, v) {
      if (op && op.demoSlot) return { ok: true };
      if (op && op._skipInitialSend && v === op.after) {
        op._skipInitialSend = false;
        return { ok: true };
      }
      if (!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function')) return { ok: true };
      const k = I.slotKey(op.trackId, op.slot);
      const runSet = async (rid) => {
        if (typeof HX.cueSetClip === 'function') {
          return HX.cueSetClip(op.trackId, op.slot, rid ? { regionId: String(rid) } : { clear: true });
        }
        if (!HX.mcp.has || HX.mcp.has('cue_set_clip')) {
          const args = Object.assign({ track_id: op.trackId, slot: op.slot }, rid ? { region_id: String(rid) } : { clear: true });
          const r = await HX.mcp.call('cue_set_clip', args, { quiet: true, timeoutMs: 35000 });
          if (HX.cues && HX.cues.kick) HX.cues.kick();
          return r;
        }
        if (!rid && HX.mcp.has && HX.mcp.has('cue_clear')) {
          const r = await HX.mcp.call('cue_clear', { track_id: op.trackId, slot: op.slot }, { quiet: true });
          if (HX.cues && HX.cues.kick) HX.cues.kick();
          return r;
        }
        if (typeof rid === 'string' && rid !== 'recorded' && HX.mcp.has && HX.mcp.has('cue_set_region')) {
          const r = await HX.mcp.call('cue_set_region', { track_id: op.trackId, slot: op.slot, region_id: rid }, { quiet: true });
          if (HX.cues && HX.cues.kick) HX.cues.kick();
          return r;
        }
        return { ok: true };
      };
      if (v) {
        /* Engine 0.5.0 cue_set_clip can stall when overwriting a playing/occupied slot; clear first when occupied */
        const cs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(op.trackId, op.slot) : null;
        if (cs && !cs.empty) await runSet(null);
        slotSourceRegion[k] = String(v);
        return runSet(String(v));
      }
      delete slotSourceRegion[k];
      return runSet(null);
    },
  };

  /* ── Start Recording Into a Slot (never lights #btnSessionRec until cue_record_arm succeeds!) ── */
  L.startSlotRecord = async function (trackId, slot, opts) {
    const o = opts || {};
    const k = I.slotKey(trackId, slot);
    const eng = !!(HX.cues && typeof HX.cues.available === 'function' ? HX.cues.available() : (HX.mcp && HX.mcp.connected));

    if (!eng) {
      activeRecordingSlots.set(k, { trackId, slot, startedAt: Date.now(), prevTrackRecEnabled: false, finishing: false, demo: true });
      syncSessionRecordButton();
      if (typeof L.syncSlotDecorations === 'function') L.syncSlotDecorations();
      if (typeof I.ensureTransportRolling === 'function') await I.ensureTransportRolling();
      if (typeof HX.toast === 'function') HX.toast('Session Record armed on slot ' + (slot + 1), 1600);
      return { recording: true, mode: 'demo', trackId, slot };
    }

    if (HX.mcp.has && !HX.mcp.has('cue_record_arm')) {
      if (typeof HX.toast === 'function') HX.toast('This engine build does not support Session clip recording.', 2600);
      return { recording: false, unsupported: true };
    }
    if (pendingStarts.has(k)) return { recording: false, pending: true, trackId, slot }; pendingStarts.add(k); /* one arm in flight per slot */
    let wasEnabled = false;
    const prevCs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null;
    const csRid = prevCs && !prevCs.empty && (prevCs.regionId || prevCs.region_id) ? String(prevCs.regionId || prevCs.region_id) : null;
    const prevRegionId = (csRid && slotSourceRegion[k]) ? slotSourceRegion[k] : csRid;
    const prevSlotDisplayRid = csRid;
    try {
      const disarm = await ensureTrackDisarmedForCueRecord(trackId);
      wasEnabled = !!disarm.wasEnabled;
      const args = { track_id: trackId, slot };
      if (Number.isInteger(o.bars) && o.bars >= 0) args.bars = o.bars;
      if (o.startTransport) args.start_transport = true;
      await HX.mcp.call('cue_record_arm', args, { quiet: true });

      /* Only mark active & light button AFTER cue_record_arm succeeds! */
      activeRecordingSlots.set(k, { trackId, slot, startedAt: Date.now(), prevTrackRecEnabled: wasEnabled, prevRegionId, prevSlotDisplayRid, finishing: false });
      persistRecordingSlots();
      const cs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null;
      if (cs) cs.recording = true;
      if (HX.cues && typeof HX.cues.kick === 'function') HX.cues.kick();
      if (typeof I.ensureTransportRolling === 'function') await I.ensureTransportRolling();
      syncSessionRecordButton();
      if (typeof L.syncSlotDecorations === 'function') L.syncSlotDecorations();
      if (typeof HX.toast === 'function') HX.toast('Recording into slot ' + (slot + 1) + ' — press again to loop', 2000);
      return { recording: true, trackId, slot };
    } catch (err) {
      await restoreTrackRecEnable(trackId, wasEnabled);
      activeRecordingSlots.delete(k);
      persistRecordingSlots();
      syncSessionRecordButton();
      if (typeof L.syncSlotDecorations === 'function') L.syncSlotDecorations();
      const msg = formatErrorSentence(err, 'Could not start Session Record on slot ' + (slot + 1) + '.');
      if (typeof HX.toast === 'function') HX.toast(msg, 3200);
      return { recording: false, error: msg };
    } finally { pendingStarts.delete(k); }
  };

  /* ── Stop Recording Into a Slot (wait:true async + "finishing…" + cue_list clip verification!) ── */
  L.stopSlotRecord = async function (trackId, slot, opts) {
    const o = opts || {};
    const k = I.slotKey(trackId, slot);
    const entry = activeRecordingSlots.get(k);
    const eng = !!(HX.cues && typeof HX.cues.available === 'function' ? HX.cues.available() : (HX.mcp && HX.mcp.connected));
    if (entry && entry.finishing) return { stopped: false, finishing: true, trackId, slot };
    if (!eng && entry && !entry.demo) { /* engine lost mid-take: clear the stuck Record state, never invent a demo take */
      activeRecordingSlots.delete(k); persistRecordingSlots(); const cs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null; if (cs) cs.recording = false;
      syncSessionRecordButton(); if (typeof L.syncSlotDecorations === 'function') L.syncSlotDecorations();
      const msg = 'Session Record stopped: the engine is not connected, so this take may not have been saved.'; if (typeof HX.toast === 'function') HX.toast(msg, 3600);
      return { stopped: true, captured: false, engineLost: true, error: msg, trackId, slot };
    }
    if (!eng) {
      activeRecordingSlots.delete(k);
      if (S.scenes && S.scenes[slot] && Array.isArray(S.scenes[slot].slots) && S.session && Array.isArray(S.session.tracks)) {
        const ti = S.session.tracks.findIndex((t) => t && t.id === trackId);
        if (ti >= 0) {
          const clipObj = { clipId: 'rec:' + trackId + ':' + slot + ':' + Date.now(), name: 'Rec ' + (slot + 1) };
          S.scenes[slot].slots[ti] = clipObj;
          const op = { trackId, param: 'sessionRecordTake', slot, trackIdx: ti, demoSlot: true, before: null, after: clipObj, _skipInitialApply: true };
          if (typeof HX.commit === 'function') await HX.commit('Session Record take', [op]);
          else if (Array.isArray(S.history)) S.history.push({ label: 'Session Record take', ops: [op] });
        }
      }
      syncSessionRecordButton();
      if (typeof L.syncSlotDecorations === 'function') L.syncSlotDecorations();
      if (!o.stopPlayback && typeof HX.launch === 'function') HX.launch(trackId, slot);
      if (typeof HX.toast === 'function') HX.toast('Session Record → Loop playback', 1800);
      return { stopped: true, captured: true, mode: 'demo', trackId, slot };
    }

    sessionRecFinishing++;
    if (entry) entry.finishing = true;
    syncSessionRecordButton();
    if (typeof HX.toast === 'function') HX.toast('Finishing Session Record…', 1800);

    try {
      let stopRes = null;
      if (!HX.mcp.has || HX.mcp.has('cue_record_stop')) {
        /* Use wait:false so Engine 0.5.0 MCP never stalls meters_get/cue_list; poll cue_list (<=8s, 150ms) below (R2-03) */
        stopRes = await HX.mcp.call(
          'cue_record_stop',
          { track_id: trackId, slot, stop_transport: !!o.stopTransport, wait: false },
          { quiet: true, timeoutMs: 40000 },
        );
      }

      const prevDisplayRid = entry && (entry.prevSlotDisplayRid || entry.prevRegionId) ? String(entry.prevSlotDisplayRid || entry.prevRegionId) : null;
      const verified = await verifyRecordedSlotClip(trackId, slot, stopRes, prevDisplayRid, o);
      if (verified.cueList && HX.cues && typeof HX.cues.apply === 'function') HX.cues.apply(verified.cueList);
      if (HX.cues && typeof HX.cues.kick === 'function') HX.cues.kick();
      if (!verified.hasClip) {
        if (typeof HX.toast === 'function') HX.toast('Session Record stopped — no clip was captured yet.', 2600);
        return { stopped: true, captured: false, trackId, slot, stopRes };
      }
      if (!o.stopPlayback) {
        if (!HX.mcp.has || HX.mcp.has('cue_set_props')) { try { await HX.mcp.call('cue_set_props', { track_id: trackId, slot, follow_action: 'again' }, { quiet: true }); } catch (_) {} }
        const csAfter = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null;
        if (csAfter) csAfter.followAction = 'again';
        if (typeof HX.launch === 'function' && csAfter) { try { await HX.launch(trackId, slot); } catch (_) {} }
        else if (!HX.mcp.has || HX.mcp.has('cue_launch')) { try { await HX.mcp.call('cue_launch', { track_id: trackId, slot }, { quiet: true }); } catch (_) {} }
        if (HX.cues && typeof HX.cues.kick === 'function') HX.cues.kick();
      }

      if (verified.regionId) slotSourceRegion[k] = String(verified.regionId);
      if (verified.regionId && typeof HX.commit === 'function') {
        const beforeVal = entry && entry.prevRegionId ? String(entry.prevRegionId) : null;
        try {
          await HX.commit('Session Record take', [{ trackId, param: 'sessionRecordTake', slot, before: beforeVal, after: String(verified.regionId), _skipInitialSend: true }]);
        } catch (_) {}
      }

      if (typeof HX.toast === 'function') HX.toast('Session Record → Loop playback', 2000);
      return { stopped: true, captured: true, regionId: verified.regionId, trackId, slot, stopRes };
    } catch (err) {
      const msg = formatErrorSentence(err, 'Could not finish Session Record.');
      if (typeof HX.toast === 'function') HX.toast(msg, 3200);
      return { stopped: false, captured: false, error: msg };
    } finally {
      activeRecordingSlots.delete(k);
      persistRecordingSlots();
      const cs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null;
      if (cs) cs.recording = false;
      if (entry && entry.prevTrackRecEnabled) await restoreTrackRecEnable(trackId, true);
      sessionRecFinishing = Math.max(0, sessionRecFinishing - 1);
      syncSessionRecordButton();
      if (typeof L.syncSlotDecorations === 'function') L.syncSlotDecorations();
    }
  };

  /* ── Global Session Record Button (#btnSessionRec) ── */
  L.toggleSessionRecord = async function () {
    try {
      if (sessionRecFinishing > 0) return { recording: false, finishing: true };
      const liveRec = getAllActiveRecordingSlots();
      if (liveRec.length > 0) {
        const results = await Promise.all(liveRec.map((it) => L.stopSlotRecord(it.trackId, it.slot)));
        return { recording: false, stopped: true, results };
      }
      const armed = armedTrackIds();
      if (!armed.length) {
        syncSessionRecordButton();
        if (typeof HX.toast === 'function') HX.toast('Arm a track first to start Session Record.', 2200);
        return { recording: false, reason: 'no-armed-tracks' };
      }
      const sel = L.getSelectedScene();
      const results = await Promise.all(armed.map((tid) => L.startSlotRecord(tid, findFirstEmptySlotOnTrack(tid, sel))));
      syncSessionRecordButton();
      return { recording: results.some((r) => r && r.recording), scene: sel, results };
    } catch (err) {
      syncSessionRecordButton();
      const msg = formatErrorSentence(err, 'Session Record error.');
      if (typeof HX.toast === 'function') HX.toast(msg, 3000);
      return { recording: false, error: msg };
    }
  };

  /* ── Alt+Double-Click on Empty Slot: set UI arm flag without racing track_set_rec_enable(true) (fixes F-11) ── */
  L.altDoubleClickEmptySlot = async function (trackId, slot) {
    try {
      const tracks = S.session && Array.isArray(S.session.tracks) ? S.session.tracks : [];
      const t = tracks.find((x) => x && String(x.id) === String(trackId));
      const armedHere = !!(t && !t.arm), deco = () => { if (typeof L.syncSlotDecorations === 'function') L.syncSlotDecorations(); };
      if (armedHere) { t.arm = true; deco(); }
      let res = null; /* a refused or failed start must not leave the track looking armed with nothing recording */
      try { res = await L.startSlotRecord(trackId, slot); } finally { if (armedHere && !(res && res.recording)) { t.arm = false; deco(); } }
      return res;
    } catch (err) {
      const msg = formatErrorSentence(err, 'Could not start clip recording.');
      if (typeof HX.toast === 'function') HX.toast(msg, 3000);
      return { recording: false, error: msg };
    }
  };

  function handleSessionRecordClick(e) {
    const tgt = e && e.target;
    if (!tgt || typeof tgt.closest !== 'function') return;
    if (tgt.closest('#btnSessionRec')) {
      if ((HX.midiMap && HX.midiMap.isMapMode && HX.midiMap.isMapMode()) || (HX.keyMap && HX.keyMap.isMode && HX.keyMap.isMode())) return;
      if (typeof e.preventDefault === 'function') e.preventDefault();
      if (typeof e.stopPropagation === 'function') e.stopPropagation();
      if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
      L.toggleSessionRecord().catch(() => {});
      return;
    }
    const recBtn = tgt.closest('.cue-rec-btn');
    if (recBtn && recBtn.dataset) {
      const tid = recBtn.dataset.trackId, n = Number(recBtn.dataset.slot);
      if (tid && Number.isInteger(n)) {
        if (typeof e.preventDefault === 'function') e.preventDefault();
        if (typeof e.stopPropagation === 'function') e.stopPropagation();
        if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
        const op = L.isSlotRecording(tid, n) ? L.stopSlotRecord(tid, n) : L.startSlotRecord(tid, n);
        op.catch(() => {});
      }
    }
  }

  function handleSessionEmptyDblClick(e) {
    if (!e || !e.altKey) return;
    const tgt = e.target;
    if (!tgt || typeof tgt.closest !== 'function') return;
    const slotEl = tgt.closest('#viewSession .slot.empty:not(.group-slot)');
    if (!slotEl) return;
    const parsed = I.parseSlotKey(slotEl.dataset && slotEl.dataset.key);
    if (!parsed) return;
    if (typeof e.preventDefault === 'function') e.preventDefault();
    if (typeof e.stopPropagation === 'function') e.stopPropagation();
    if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
    L.altDoubleClickEmptySlot(parsed.trackId, parsed.slot).catch(() => {});
  }

  if (typeof document !== 'undefined' && document && typeof document.addEventListener === 'function') {
    document.addEventListener('click', handleSessionRecordClick, true);
    document.addEventListener('dblclick', handleSessionEmptyDblClick, true);
  }
  hydrateRecordingSlots();
  if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
    window.addEventListener('storage', () => { if (!sessionRecFinishing) hydrateRecordingSlots(); });
  }
  if (typeof HX.on === 'function') {
    HX.on('cues', () => { if (!sessionRecFinishing) { hydrateRecordingSlots(); syncSessionRecordButton(); } });
    HX.on('live', () => { if (!sessionRecFinishing) hydrateRecordingSlots(); });
    HX.on('session-rec-sync', (msg) => { if (!sessionRecFinishing && msg && Array.isArray(msg.slots)) hydrateRecordingSlots(msg.slots); });
    HX.on('selected-scene', (idx) => { if (Number.isFinite(Number(idx))) { const n = clampSceneIdx(idx); fallbackSelectedScene = n; if (S.ui) S.ui.selectedScene = n; } });
    HX.on('session', () => { activeRecordingSlots.clear(); pendingStarts.clear(); sessionRecFinishing = 0; for (const key of Object.keys(slotSourceRegion)) delete slotSourceRegion[key]; hydrateRecordingSlots(); });
  }
})();
