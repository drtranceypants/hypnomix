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

  let inflight = false, timer = 0, failures = 0;
  async function poll() {
    timer = 0;
    if (!C.available()) { C.sig = ''; return; }
    if (inflight) return schedule();
    inflight = true;
    try {
      const r = await HX.mcp.call('cue_list', {}, { quiet: true });
      failures = 0;
      const was = C.error; C.error = '';
      apply(r);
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

  function apply(r) {
    const tracks = {};
    let maxRow = -1;
    if (r && typeof r.backToArrangement === 'boolean') {
      C._engineDiffers = r.backToArrangement;
      if (!r.backToArrangement) C.overridden.clear();
    } else if (r && typeof r.sessionDiffers === 'boolean') {
      C._engineDiffers = r.sessionDiffers;
      if (!r.sessionDiffers) C.overridden.clear();
    } else {
      C._engineDiffers = null;
    }
    for (const t of (r && r.tracks) || []) {
      const slots = {};
      let active = t.playingSlot >= 0 || !!t.sessionOverride || !!t.backToArrangement;
      for (const s of t.slots || []) {
        slots[s.slot] = s;
        maxRow = Math.max(maxRow, s.slot);
        if (s.state !== 'stopped' || s.queued) active = true;
      }
      if (active) C.overridden.add(String(t.trackId));
      tracks[t.trackId] = { playingSlot: t.playingSlot, slots, name: t.name, dataType: t.dataType };
    }
    C.tracks = tracks; C.sample = r.sample || 0; C.rolling = !!r.rolling; C.sr = r.sampleRate || S.session.sampleRate; C.at = performance.now();
    C.rows = Math.max(8, Math.min(r.scenes || 16, maxRow + 2));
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
      if (S.launched && S.launched[trackId]) C.overridden.add(String(trackId));
      else if (HX.T && HX.T.playing) C.overridden.add(String(trackId));
      C.syncBackToArr();
      return r;
    }
    if (!C.slot(trackId, n)) return HX.stopTrackClip(trackId);
    C.overridden.add(String(trackId));
    C.syncBackToArr();
    const r = await call('cue_launch', { track_id: trackId, slot: n }, 'Launch');
    await ensureRolling();
    return r;
  };
  HX.launchScene = async function (n) {
    if (!C.available()) {
      const r = mock.launchScene(n);
      Object.keys(S.launched || {}).forEach((tid) => C.overridden.add(String(tid)));
      C.syncBackToArr();
      return r;
    }
    let marked = false;
    for (const tid of Object.keys(C.tracks || {})) {
      const tr = C.tracks[tid];
      if (!tr) continue;
      if ((tr.slots && tr.slots[n]) || tr.playingSlot >= 0) { C.overridden.add(String(tid)); marked = true; }
    }
    if (!marked) C.overridden.add('__scene:' + n);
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
      C.syncBackToArr();
      return r;
    }
    const tr = C.tracks && C.tracks[trackId];
    const wasActive = !!(tr && (tr.playingSlot >= 0 || Object.values(tr.slots || {}).some((s) => s && (s.state !== 'stopped' || s.queued))));
    if (wasActive || (HX.T && HX.T.playing) || C.rolling) {
      C.overridden.add(String(trackId));
      C.syncBackToArr();
    }
    return call('cue_stop', { track_id: trackId }, 'Stop');
  };
  HX.stopAllClips = async function (opts) {
    const now = !!(opts && opts.now);
    if (!C.available()) {
      const activeIds = Object.keys(S.launched || {});
      activeIds.forEach((tid) => {
        if (HX.T && HX.T.playing) C.overridden.add(String(tid));
        mock.stopTrackClip(tid);
      });
      C.syncBackToArr();
      return;
    }
    const res = await call('cue_stop', { now }, 'Stop all');
    C.syncBackToArr();
    C.kick();
    return res;
  };
  HX.backToArrangement = async function () {
    C.overridden.clear();
    C._engineDiffers = false;
    if (!C.available()) {
      Object.keys(S.launched || {}).forEach((tid) => { delete S.launched[tid]; });
      C.syncBackToArr();
      HX.emit('launch');
      HX.emit('cues');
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
    C.overridden.clear();
    C._engineDiffers = false;
    C.syncBackToArr();
    HX.emit('cues');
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
  HX.on('session', () => { C.sig = ''; C.overridden.clear(); C._engineDiffers = null; C.syncBackToArr(); schedule(0); });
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
