/* Hypnomix · state, edits, undo, and the engine adapter (mock ⇄ MCP).
   Every change is an "op": { trackId, param, key, before, after }. A history entry is a list of ops.
   Undo re-sends the "before" values, so it works the same against the mock and against the engine. */
(function () {
  'use strict';
  const HX = window.HX;

  const S = (HX.S = {
    session: null,
    scenes: [],
    findings: [],
    scanned: false,
    ui: { view: 'arrange', trackId: 't1', clipId: null, zoom: 7, scrollX: 0, follow: true, followPaused: false, theme: 'dark', bottom: 'devices', trackSel: [], selAnchor: null, grid: 'adaptive', triplet: false, snap: true },
    history: [],
    future: [],
    log: [],
    launched: {}, // trackId → { slot, startBeat, queued }
    clipboard: null, // { clip, sourceTrackId, sourceClipId }
  });

  HX.allTracks = () => (S.session ? [...(S.session.tracks || []), ...(S.session.returns || []), S.session.master].filter(Boolean) : []);
  /* id → position in tracks / returns: the answer is always read from the arrays themselves, so a track that was
     moved, removed or replaced is never handed out stale; when the position no longer holds that id, it is rebuilt */
  let trackIdxMap = new Map();
  let trackMissSess = null;
  let trackMissIds = new Set();
  const trackAt = (sess, id) => { const e = trackIdxMap.get(id); const t = e && sess[e[0]][e[1]]; return t && t.id === id ? t : undefined; };
  HX.track = (id) => {
    const sess = S.session;
    if (!sess) return undefined;
    if (sess.master && sess.master.id === id) return sess.master;
    const hit = trackAt(sess, id);
    if (hit) return hit;
    if (trackMissSess === sess && trackMissIds.has(id)) return undefined;
    trackIdxMap = new Map();
    trackMissSess = sess;
    trackMissIds = new Set();
    sess.tracks.forEach((t, i) => t && !trackIdxMap.has(t.id) && trackIdxMap.set(t.id, ['tracks', i]));
    sess.returns.forEach((t, i) => t && !trackIdxMap.has(t.id) && trackIdxMap.set(t.id, ['returns', i]));
    const found = trackAt(sess, id);
    if (!found) trackMissIds.add(id);
    return found;
  };
  HX.on('session', () => { trackMissIds.clear(); });
  HX.on('session-light', () => { trackMissIds.clear(); });
  const cueClipCache = new Map();
  HX.cueSources = HX.cueSources || {};
  const CUE_STYLE_TO_MODE = { oneshot: 'trigger', retrigger: 'trigger', gate: 'gate', toggle: 'toggle', repeat: 'repeat' };
  function stripEngineCloneSuffix(name) {
    return String(name || '').trim().replace(/\.\d+$/, '');
  }
  HX.resolveCueSourceRegion = function (tid, slotIdx, s) {
    const t = HX.track(tid);
    if (!t || !Array.isArray(t.clips) || !t.clips.length || !s) return null;
    if (s.regionId) {
      const exact = t.clips.find((c) => c && c.id === s.regionId);
      if (exact) return exact;
    }
    const key = tid + ':' + slotIdx;
    const meta = (HX.cueSources && HX.cueSources[key]) || null;
    if (meta && meta.sourceRegionId) {
      const mapped = t.clips.find((c) => c && c.id === meta.sourceRegionId);
      if (mapped) return mapped;
    }
    if (s.regionId && HX.cueSources) {
      for (const mk in HX.cueSources) {
        const entry = HX.cueSources[mk];
        if (entry && entry.triggerRegionId === s.regionId && entry.sourceRegionId) {
          const byTrig = t.clips.find((c) => c && c.id === entry.sourceRegionId);
          if (byTrig) return byTrig;
        }
      }
    }
    const hintId = s.sourceRegionId || s.origRegionId;
    if (hintId) {
      const byHint = t.clips.find((c) => c && c.id === hintId);
      if (byHint) return byHint;
    }
    const rawName = String(s.name || '').trim();
    if (rawName) {
      const byName = t.clips.find((c) => c && String(c.name || '').trim() === rawName);
      if (byName) return byName;
      const base = stripEngineCloneSuffix(rawName);
      if (base) {
        const byBase = t.clips.find((c) => c && (String(c.name || '').trim() === base || stripEngineCloneSuffix(c.name) === base));
        if (byBase) return byBase;
      }
    }
    return null;
  };
  function findCueClip(clipId) {
    if (typeof clipId !== 'string' || !clipId.startsWith('cue:')) return null;
    const rest = clipId.slice(4), i = rest.lastIndexOf(':');
    if (i < 0) return null;
    const tid = rest.slice(0, i), slotIdx = +rest.slice(i + 1);
    if (!Number.isInteger(slotIdx) || slotIdx < 0) return null;
    const t = HX.track(tid);
    const s = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(tid, slotIdx) : null;
    if (!t || !s || s.empty) { cueClipCache.delete(clipId); return null; }
    const reg = HX.resolveCueSourceRegion(tid, slotIdx, s);
    const srcMeta = HX.cueSources && HX.cueSources[tid + ':' + slotIdx];
    const cTrack = HX.cues && HX.cues.tracks && HX.cues.tracks[tid];
    const kind = (t.kind === 'midi' || (cTrack && cTrack.dataType === 'midi')) ? 'midi' : ((reg && reg.kind) || 'audio');
    const tempo = (S.session && Number(S.session.tempo)) || 120;
    const knownLen = Number(s.beats) > 0
      ? Number(s.beats)
      : (Number(s.lengthSeconds) > 0
        ? Math.round(((Number(s.lengthSeconds) * tempo) / 60) * 100) / 100
        : (reg && Number(reg.len) > 0
          ? Number(reg.len)
          : (srcMeta && Number(srcMeta.len) > 0
            ? Number(srcMeta.len)
            : (S.sceneBeats && Number(S.sceneBeats[slotIdx]) > 0 ? Number(S.sceneBeats[slotIdx]) : null))));
    let proxy = cueClipCache.get(clipId);
    if (!proxy) { proxy = { id: clipId }; cueClipCache.set(clipId, proxy); }
    const changedSource = proxy.regionId !== (s.regionId || null) || proxy._slotName !== (s.name || '');
    proxy.isCue = true;
    proxy.real = false;
    proxy.slotIdx = slotIdx;
    proxy.trackId = tid;
    proxy.regionId = s.regionId || null;
    proxy.sourceRegionId = (reg && reg.id) || (srcMeta && srcMeta.sourceRegionId) || null;
    proxy._slotName = s.name || '';
    proxy.name = s.name || (reg && reg.name) || (t.name + ' · Slot ' + (slotIdx + 1));
    proxy.kind = kind;
    proxy.start = reg && typeof reg.start === 'number' ? reg.start : 0;
    proxy.lenKnown = knownLen != null;
    proxy.len = knownLen != null ? knownLen : 0;
    proxy.gainDb = typeof s.gainDb === 'number' ? s.gainDb : (typeof s.gain_db === 'number' ? s.gain_db : 0);
    proxy.fadeIn = reg && typeof reg.fadeIn === 'number' ? reg.fadeIn : 0;
    proxy.fadeOut = reg && typeof reg.fadeOut === 'number' ? reg.fadeOut : 0;
    proxy.peaks = reg && reg.peaks ? reg.peaks : (changedSource ? null : (proxy.peaks || null));
    if (kind === 'midi') proxy.notes = reg && Array.isArray(reg.notes) ? reg.notes : (changedSource ? [] : (Array.isArray(proxy.notes) ? proxy.notes : []));
    proxy.loop = (s.followAction || s.follow_action) === 'again';
    proxy.warped = !!s.stretchable;
    proxy.source = 'Session Slot ' + (slotIdx + 1) + (s.regionId ? ' · region ' + s.regionId : '');
    const fa1 = s.followAction || s.follow_action || 'none';
    const fa2 = s.followAction2 || s.follow_action2 || 'none';
    const fBars = Number(s.followLengthBars || (s.useFollowLength && s.followLength && s.followLength.bars) || 1) || 1;
    const rawProb = typeof s.followProbability === 'number' ? s.followProbability
      : (typeof s.follow_probability === 'number' ? s.follow_probability : null);
    const followObj = {
      enabled: fa1 !== 'none',
      bars: Math.max(1, Math.min(64, Math.round(fBars))),
      actionA: fa1,
      actionB: fa2,
      chanceA: rawProb != null ? Math.max(0, Math.min(100, 100 - Math.round(rawProb))) : 100,
    };
    const jtA = s.jumpTargets || s.jump_targets;
    const jtB = s.jumpTargets2 || s.jump_targets2;
    if (Array.isArray(jtA) && jtA.length) followObj.jumpTargetsA = jtA.slice();
    if (Array.isArray(jtB) && jtB.length) followObj.jumpTargetsB = jtB.slice();
    proxy.launch = {
      mode: CUE_STYLE_TO_MODE[s.launchStyle || s.launch_style] || 'trigger',
      quantize: s.quantize || 'global',
      legato: !!s.legato,
      follow: followObj,
    };
    return { track: t, clip: proxy };
  }
  /* clip id → [list, track index, clip index]. Like the track map above, an answer is always read back from the session's
     own arrays and checked by id, so a clip that was moved, split, re-ordered or deleted (or a track that went away) can
     never be handed out stale: a position that no longer holds that id falls back to one plain scan, and a scan that
     finds the clip somewhere else rebuilds the map. Hovering and dragging (HX.findClip on every pointer move) used to
     walk every clip of every track and copy the track list each time. */
  let clipIdxMap = new Map();
  let clipIdxSess = null;
  const CLIP_LISTS = ['tracks', 'returns'];
  const trackOfList = (sess, li, ti) => (li === 2 ? sess.master : (sess[CLIP_LISTS[li]] || [])[ti]);
  const clipAt = (sess, e, id) => {
    const t = trackOfList(sess, e[0], e[1]);
    const c = t && Array.isArray(t.clips) ? t.clips[e[2]] : null;
    return c && c.id === id ? { track: t, clip: c } : null;
  };
  function rebuildClipIdx(sess) {
    clipIdxMap = new Map();
    clipIdxSess = sess;
    const add = (t, li, ti) => {
      const cs = t && t.clips;
      if (!Array.isArray(cs)) return;
      for (let ci = 0; ci < cs.length; ci++) { const c = cs[ci]; if (c && !clipIdxMap.has(c.id)) clipIdxMap.set(c.id, [li, ti, ci]); }
    };
    for (let li = 0; li < 2; li++) { const arr = sess[CLIP_LISTS[li]] || []; for (let ti = 0; ti < arr.length; ti++) add(arr[ti], li, ti); }
    add(sess.master, 2, 0);
  }
  function scanClip(sess, clipId) {
    for (let li = 0; li < 3; li++) {
      const arr = li === 2 ? [sess.master] : (sess[CLIP_LISTS[li]] || []);
      for (let ti = 0; ti < arr.length; ti++) {
        const t = arr[ti], cs = t && t.clips;
        if (!Array.isArray(cs)) continue;
        for (let ci = 0; ci < cs.length; ci++) if (cs[ci] && cs[ci].id === clipId) return { track: t, clip: cs[ci] };
      }
    }
    return null;
  }
  HX.findClip = (clipId) => {
    if (typeof clipId === 'string' && clipId.startsWith('cue:')) return findCueClip(clipId);
    const sess = S.session;
    if (sess) {
      if (clipIdxSess === sess) {
        const e = clipIdxMap.get(clipId);
        const hit = e && clipAt(sess, e, clipId);
        if (hit) return hit;
      }
      const found = scanClip(sess, clipId);                  // a miss is never trusted: the map may simply be behind
      if (found) { rebuildClipIdx(sess); return found; }
    }
    return (HX.takes && HX.takes.findClip(clipId)) || null;   // a region on a take lane (js/takes.js)
  };
  HX.findClip._invalidate = () => { clipIdxSess = null; };
  HX.on('session', () => { clipIdxSess = null; });
  HX.trackByName = (name) => HX.allTracks().find((t) => t.name.toLowerCase() === String(name).toLowerCase());
  HX.beatsToSec = (b) => (b * 60) / S.session.tempo;
  HX.secToBeats = (s) => (s * S.session.tempo) / 60;

  HX.log = function (src, text) {
    const d = new Date();
    const ts = d.toTimeString().slice(0, 8) + '.' + String(d.getMilliseconds()).padStart(3, '0').slice(0, 1);
    S.log.push({ ts, src, text });
    if (S.log.length > 400) S.log.shift();
    HX.emit('log');
  };

  /* ── reading and writing one parameter locally ── */
  function ref(op) {
    const x = HX.liveEngine && HX.liveEngine.ref(op); // colour and track order (live.js)
    if (x) return x;
    const t = HX.track(op.trackId);
    switch (op.param) {
      case 'vol':
      case 'fader': return [t, 'faderDb'];
      case 'pan': return [t, 'pan'];
      case 'panMode': return [t, 'panMode'];
      case 'panL': return [t, 'panL'];
      case 'panR': return [t, 'panR'];
      case 'panWidth': return [t, 'panWidth'];
      case 'mute': return [t, 'mute'];
      case 'solo': return [t, 'solo'];
      case 'arm': return [t, 'arm'];
      case 'name': return [t, 'name'];
      case 'send': return [t && t.sends && t.sends.find((s) => s.index === op.key), 'db'];
      case 'sendPos': return [t && t.sends && t.sends.find((s) => s.index === op.key), 'postFader'];
      case 'frozen': return [t, 'frozen'];
      case 'crossfadeAssign': return [t, 'crossfadeAssign'];
      case 'crossfader': return [S.session, 'crossfader'];
      case 'crossfaderCurve': return [S.session, 'crossfaderCurve'];
      case 'devOn': return [t && t.devices && t.devices[op.key], 'on'];
      case 'devParam': { const d = t && t.devices && t.devices[op.key[0]]; return [d && d.params && d.params[op.key[1]], 'v']; }
      case 'clipGain': { const f = HX.findClip(op.key); return [f && f.clip, 'gainDb']; }
      case 'clipStart': { const f = HX.findClip(op.key); return [f && f.clip, 'start']; }
      case 'clipColor': { const f = HX.findClip(op.key); return [f && f.clip, 'color']; }
      case 'trackDelay': return [t, 'delayMs'];
    }
    return [null, null];
  }
  /* region ops (move, trim, split, fades, mute, remove: js/regions.js) bring their own get / apply */
  const handler = (op) => HX.opHandlers && HX.opHandlers[op.param];
  HX.getVal = function (op) { const hd = handler(op); if (hd && hd.get) return hd.get(op); const [o, k] = ref(op); return o ? o[k] : undefined; };
  HX.setLocal = function (op, v) {
    const hd = handler(op);
    if (hd && hd.apply) { hd.apply(op, v); HX.emit('param', op); return; }
    const [o, k] = ref(op);
    if (!o) return;
    o[k] = v;
    HX.emit('param', op);
  };

  function mcpHasTool(name) {
    if (!HX.mcp) return false;
    const alt = name.includes('/') ? name.replace(/\//g, '_') : name.replace(/_/, '/');
    if (typeof HX.mcp.has === 'function') return !!(HX.mcp.has(name) || HX.mcp.has(alt));
    return Array.isArray(HX.mcp.tools) && (HX.mcp.tools.includes(name) || HX.mcp.tools.includes(alt));
  }
  function mcpToolName(name) {
    const alt = name.includes('/') ? name.replace(/\//g, '_') : name.replace(/_/, '/');
    if (HX.mcp && Array.isArray(HX.mcp.tools)) {
      if (HX.mcp.tools.includes(name)) return name;
      if (HX.mcp.tools.includes(alt)) return alt;
    }
    return name;
  }

  function normalizePanModeForEngine(mode) {
    const m = String(mode || '').toLowerCase();
    if (m === 'split' || m === 'split_stereo') return 'split_stereo';
    return 'stereo_balance';
  }
  function clampPanWidth(val) {
    const n = Number(val != null ? val : 1);
    if (!Number.isFinite(n)) return 1;
    return Math.max(-1, Math.min(1, n));
  }

  /* Extend HX.describeOp with vol alias, trackDelay, split stereo pan, width & engine 0.6.0 crossfader tools */
  if (typeof HX.describeOp === 'function') {
    const baseDescribeOp = HX.describeOp;
    HX.describeOp = function (op) {
      if (!op) return baseDescribeOp(op);
      if (op.param === 'vol') {
        return { tool: 'track_set_fader_db', args: { id: op.trackId, db: +Number(op.after || 0).toFixed(2) } };
      }
      if (op.param === 'trackDelay') {
        return { tool: 'track_set_delay', args: { id: op.trackId, ms: +Number(op.after || 0).toFixed(2) } };
      }
      if (op.param === 'panMode') {
        return { tool: 'track_set_pan_mode', args: { id: op.trackId, mode: normalizePanModeForEngine(op.after) } };
      }
      if (op.param === 'panWidth') {
        return { tool: 'track_set_pan_width', args: { id: op.trackId, width: +clampPanWidth(op.after).toFixed(3) } };
      }
      if (op.param === 'panL' || op.param === 'panR') {
        const t = HX.track && HX.track(op.trackId);
        const l = Math.max(-1, Math.min(1, op.param === 'panL' ? Number(op.after) : Number(t && t.panL != null ? t.panL : -1)));
        const r = Math.max(-1, Math.min(1, op.param === 'panR' ? Number(op.after) : Number(t && t.panR != null ? t.panR : 1)));
        return { tool: 'track_set_pan_mode', args: { id: op.trackId, mode: 'split_stereo', pan_l: +l.toFixed(3), pan_r: +r.toFixed(3) } };
      }
      if (op.param === 'crossfadeAssign') {
        return { tool: 'track_set_crossfade_assign', args: { id: op.trackId, assign: op.after || 'none' } };
      }
      if (op.param === 'crossfader') {
        const curve = (S.session && S.session.crossfaderCurve) || 'constant_power';
        const pos = Math.max(-1, Math.min(1, Number(op.after || 0)));
        return { tool: 'session_set_crossfader', args: { position: +pos.toFixed(3), curve } };
      }
      if (op.param === 'crossfaderCurve') {
        const pos = Math.max(-1, Math.min(1, Number((S.session && S.session.crossfader) || 0)));
        return { tool: 'session_set_crossfader', args: { position: +pos.toFixed(3), curve: op.after || 'constant_power' } };
      }
      return baseDescribeOp(op);
    };
  }

  /* ── engine adapter ── */
  async function send(op, value) {
    if (HX.isRegionOp && HX.isRegionOp(op)) return HX.sendRegionOp(op, value);
    const hd = handler(op);
    if (hd && hd.send) return hd.send(op, value);
    const x = HX.liveEngine && HX.liveEngine.send(op, value); // colour and track order (live.js)
    if (x !== undefined) return x;
    if (op.param === 'clipGain' && typeof op.key === 'string' && op.key.startsWith('cue:')) {
      const hit = HX.findClip(op.key);
      if (hit && hit.clip && hit.clip.isCue && HX.cueSetProps) {
        return HX.cueSetProps(hit.track.id, hit.clip.slotIdx, { gain_db: value });
      }
      if (!HX.mcp.connected) HX.log('mock', 'cue_set_props ' + JSON.stringify({ key: op.key, gain_db: value }));
      return;
    }
    const d = HX.describeOp(Object.assign({}, op, { after: value }));
    if (op.param === 'arm') {
      if (HX.mcp.connected) return HX.mcp.setRecEnable(op.trackId, value);
      return HX.log('mock', 'track_set_rec_enable ' + JSON.stringify({ id: op.trackId, value }));
    }
    if (op.param === 'panMode') {
      const args = { id: op.trackId, mode: normalizePanModeForEngine(value) };
      const tr = HX.track(op.trackId);
      if (HX.mcp.connected && tr && tr.real && mcpHasTool('track_set_pan_mode')) {
        try { return await HX.mcp.call(mcpToolName('track_set_pan_mode'), args); } catch (e) { HX.log('mock', 'track_set_pan_mode fallback: ' + e.message); return; }
      }
      if (!HX.mcp.connected) HX.log('mock', 'track_set_pan_mode ' + JSON.stringify(args));
      return;
    }
    if (op.param === 'panWidth') {
      const args = { id: op.trackId, width: +clampPanWidth(value).toFixed(3) };
      const tr = HX.track(op.trackId);
      if (HX.mcp.connected && tr && tr.real && mcpHasTool('track_set_pan_width')) {
        try { return await HX.mcp.call(mcpToolName('track_set_pan_width'), args); } catch (e) { HX.log('mock', 'track_set_pan_width fallback: ' + e.message); return; }
      }
      if (!HX.mcp.connected) HX.log('mock', 'track_set_pan_width ' + JSON.stringify(args));
      return;
    }
    if (op.param === 'panL' || op.param === 'panR') {
      const tr = HX.track(op.trackId);
      const l = Math.max(-1, Math.min(1, op.param === 'panL' ? Number(value) : Number(tr && tr.panL != null ? tr.panL : -1)));
      const r = Math.max(-1, Math.min(1, op.param === 'panR' ? Number(value) : Number(tr && tr.panR != null ? tr.panR : 1)));
      const center = Math.max(-1, Math.min(1, (l + r) / 2));
      const width = Math.max(-1, Math.min(1, (r - l) / 2));
      if (tr) { tr.pan = center; tr.panWidth = width; }
      if (!HX.mcp.connected) {
        HX.log('mock', 'track_set_pan_mode ' + JSON.stringify({ id: op.trackId, mode: 'split_stereo', pan_l: +l.toFixed(3), pan_r: +r.toFixed(3) }));
        return;
      }
      if (!tr || !tr.real) return;
      if (mcpHasTool('track_set_pan_mode')) {
        return HX.mcp.call(mcpToolName('track_set_pan_mode'), {
          id: op.trackId, mode: 'split_stereo', pan_l: +l.toFixed(3), pan_r: +r.toFixed(3),
        }).catch(() => {});
      }
      const calls = [];
      if (mcpHasTool('track_set_pan_width')) calls.push(HX.mcp.call(mcpToolName('track_set_pan_width'), { id: op.trackId, width: +width.toFixed(3) }).catch(() => {}));
      calls.push(HX.mcp.call('track_set_pan', { id: op.trackId, position: +((1 - center) / 2).toFixed(3) }).catch(() => {}));
      return Promise.all(calls);
    }
    if (op.param === 'crossfadeAssign') {
      const args = { id: op.trackId, assign: value || 'none' };
      const tr = HX.track(op.trackId);
      if (HX.mcp.connected && tr && tr.real && mcpHasTool('track_set_crossfade_assign')) {
        try { return await HX.mcp.call(mcpToolName('track_set_crossfade_assign'), args); } catch (e) { HX.log('mock', 'track_set_crossfade_assign fallback: ' + e.message); return; }
      }
      if (!HX.mcp.connected) HX.log('mock', 'track_set_crossfade_assign ' + JSON.stringify(args));
      return;
    }
    if (op.param === 'crossfader' || op.param === 'crossfaderCurve') {
      const rawPos = op.param === 'crossfader' ? Number(value || 0) : Number((S.session && S.session.crossfader) || 0);
      const position = +Math.max(-1, Math.min(1, Number.isFinite(rawPos) ? rawPos : 0)).toFixed(3);
      const curve = op.param === 'crossfaderCurve' ? (value || 'constant_power') : ((S.session && S.session.crossfaderCurve) || 'constant_power');
      const args = { position, curve };
      if (HX.mcp.connected && mcpHasTool('session_set_crossfader')) {
        try { return await HX.mcp.call(mcpToolName('session_set_crossfader'), args); } catch (e) { HX.log('mock', 'session_set_crossfader fallback: ' + e.message); return; }
      }
      if (!HX.mcp.connected) HX.log('mock', 'session_set_crossfader ' + JSON.stringify(args));
      return;
    }
    if (op.param === 'trackDelay') {
      const args = { id: op.trackId, ms: +Number(value || 0).toFixed(2) };
      if (HX.mcp.connected && mcpHasTool('track_set_delay')) return HX.mcp.call(mcpToolName('track_set_delay'), args);
      return HX.log('mock', 'track_set_delay ' + JSON.stringify(args));
    }
    if (op.param === 'clipColor') {
      if (HX.mcp.connected && HX.mcp.tools && HX.mcp.tools.includes('region_set_color')) return HX.mcp.call('region_set_color', { id: op.key, color: value });
      if (HX.mcp.connected) return;            // live.js remembers it: this engine keeps no colour for a clip
      return HX.log('mock', 'region_set_color ' + JSON.stringify({ id: op.key, color: value }));
    }
    if (!HX.mcp.connected) { HX.log('mock', d.tool + ' ' + JSON.stringify(d.args)); return; }
    const tr = HX.track(op.trackId);
    if (op.param === 'devParam' || op.param === 'devOn') {
      const dv = tr && Array.isArray(tr.devices) ? tr.devices[op.param === 'devOn' ? op.key : op.key[0]] : null;
      if (!dv || !dv.real) { HX.log('err', d.tool + ' skipped: this device is mock-only'); return; }
    }
    if ((!tr || !tr.real) && op.param !== 'clipGain' && op.param !== 'clipStart') { HX.log('err', d.tool + ' skipped: mock track'); return; }
    if (op.param === 'clipGain' || op.param === 'clipStart') {
      const hit = HX.findClip(op.key);
      if (!hit || !hit.clip || !hit.clip.real) { HX.log('err', 'region_set_gain_db skipped: mock clip'); return; }
    }
    return HX.mcp.call(d.tool, d.args);
  }

  /* edits wait while the engine cannot take them: an export (the scan's bounce) holds the session, or the engine
     stopped by itself. The local change is put back and the reason said; nothing is sent, nothing enters history. */
  HX.EXPORT_WAIT = 'An export is running: edits wait until it finishes';
  HX.ENGINE_WAIT = 'The engine stopped: edits wait until it is started again (Start, top right)';
  HX.editBlocked = function () {
    if (HX.exportBusy && HX.exportBusy()) return HX.EXPORT_WAIT;
    if (HX.engineLost) return HX.ENGINE_WAIT;
    return '';
  };
  HX.refuseEdit = function (ops) {
    const why = HX.editBlocked();
    if (!why) return false;
    for (const o of [...(ops || [])].reverse()) HX.setLocal(o, o.before);
    HX.arrange && (HX.arrange.dirty = true);
    HX.toast(why, 3600);
    HX.log('err', 'edit refused · ' + why);
    return true;
  };

  /* throttled live sends while dragging (at most one RPC in flight per key) */
  const liveQueues = new Map();
  const LIVE_MIN_MS = 16;
  const opKey = (op) => op.trackId + '|' + op.param + '|' + JSON.stringify(op.key);
  function flushLive(k) {
    const entry = liveQueues.get(k);
    if (!entry || entry.inflight || entry.timer) return;
    const wait = Math.max(0, LIVE_MIN_MS - (Date.now() - (entry.lastSentAt || 0)));
    const fire = () => {
      entry.timer = null;
      if (!HX.mcp || !HX.mcp.connected || (HX.editBlocked && HX.editBlocked())) {
        liveQueues.delete(k);
        return;
      }
      const val = entry.latest;
      if (entry.hasSent && val === entry.sent) {
        liveQueues.delete(k);
        return;
      }
      entry.inflight = true;
      entry.sent = val;
      entry.hasSent = true;
      entry.lastSentAt = Date.now();
      Promise.resolve()
        .then(() => awaitPendingAutoRelease(entry.op))
        .then(() => send(entry.op, val))
        .catch(() => {})
        .finally(() => {
          entry.inflight = false;
          if (entry.latest !== entry.sent && HX.mcp && HX.mcp.connected && !(HX.editBlocked && HX.editBlocked())) {
            flushLive(k);
          } else {
            liveQueues.delete(k);
          }
        });
    };
    if (wait > 0) entry.timer = setTimeout(fire, wait);
    else fire();
  }
  HX.live = function (op, v) {
    HX.setLocal(op, v);
    if (HX.editBlocked()) return;                       // shown while dragging, put back on release (HX.commit)
    if (HX.engineUndoOp && HX.engineUndoOp(op)) return; // one engine undo step per edit: sent once, on release
    if (HX.liveEngine) HX.liveEngine.touch(op.trackId);
    const k = opKey(op);
    if (!HX.mcp.connected) return; // the mock logs only the committed value
    let entry = liveQueues.get(k);
    if (!entry) {
      entry = { op, latest: v, sent: undefined, hasSent: false, inflight: false, timer: null, lastSentAt: 0 };
      liveQueues.set(k, entry);
      flushLive(k);
      return;
    }
    entry.op = op;
    entry.latest = v;
    if (!entry.inflight && !entry.timer) flushLive(k);
  };

  /* commit = record in history (+ send). ops carry before/after. */
  /* engine calls of commits, undos and redos run one after another (an undo never overtakes the edit it undoes) */
  let chain = Promise.resolve(), inflight = 0;
  const forwardCommits = new Set();
  const isGridBusy = () => !!(typeof HX.gridEditActive === 'function' && HX.gridEditActive().inFlight > 0);
  const serial = (fn) => {
    inflight++;
    const run = () => Promise.resolve().then(fn).finally(() => { inflight--; });
    return (chain = chain.then(run, run));
  };
  HX.serial = serial;                                  // js/live.js runs a plug-in add / remove in this queue, so an undo waits for it
  HX.editBusy = () => inflight > 0;                    // an edit, undo or redo is still on its way to the engine
  const HISTORY_IDLE_TIMEOUT_MS = 12000;
  const raceWithDeadline = (promise, ms) => {
    const waitMs = Math.max(1, Number(ms) || 1);
    if (typeof setTimeout !== 'function') return promise.then(() => true, () => true);
    let tmr = null;
    const timeoutP = new Promise((resolve) => {
      tmr = setTimeout(() => { tmr = null; resolve(false); }, waitMs);
      if (tmr && typeof tmr.unref === 'function') tmr.unref();
    });
    return Promise.race([
      Promise.resolve(promise).then(() => true, () => true),
      timeoutP,
    ]).finally(() => { if (tmr) { clearTimeout(tmr); tmr = null; } });
  };
  HX.historyIdle = async (opts) => {
    const maxWaitMs = (opts && typeof opts.maxWaitMs === 'number' && opts.maxWaitMs > 0)
      ? opts.maxWaitMs
      : ((typeof HX._historyIdleTimeoutMs === 'number' && HX._historyIdleTimeoutMs > 0)
          ? HX._historyIdleTimeoutMs : HISTORY_IDLE_TIMEOUT_MS);
    const deadline = Date.now() + maxWaitMs;
    for (let guard = 0; guard < 32; guard++) {
      const rem = deadline - Date.now();
      if (rem <= 0) break;
      const pending = Array.from(forwardCommits);
      if (pending.length) {
        const done = await raceWithDeadline(Promise.all(pending.map((p) => p.catch(() => {}))), rem);
        if (!done) break;
        continue;
      }
      if (typeof HX.gridEditIdle === 'function') {
        const rem2 = deadline - Date.now();
        if (rem2 <= 0) break;
        const done = await raceWithDeadline(HX.gridEditIdle().catch(() => {}), rem2);
        if (!done) break;
      }
      if (inflight > 0) {
        const rem3 = deadline - Date.now();
        if (rem3 <= 0) break;
        const done = await raceWithDeadline(chain.catch(() => {}), rem3);
        if (!done) break;
      }
      if (forwardCommits.size === 0 && !isGridBusy() && inflight === 0) return true;
    }
    return forwardCommits.size === 0 && !isGridBusy() && inflight === 0;
  };
  HX.commit = function (label, ops, source) {
    ops = ops.filter((o) => o.before !== o.after);
    if (!ops.length) return Promise.resolve();
    if (HX.refuseEdit(ops)) return Promise.resolve();
    const heldOps = ops.filter((o) => HX.autoHeld(o));   // a control that follows its automation
    let releasePromises = [];
    if (heldOps.length) {
      if (source && source !== 'you') {
        heldOps.forEach((o) => HX.setLocal(o, o.before));
        HX.log('err', 'edit refused · ' + HX.heldReason(heldOps[0]));
        HX.toast(HX.heldReason(heldOps[0]), 4200, { subtle: true });
        ops = ops.filter((o) => !heldOps.includes(o));
        if (!ops.length) return Promise.resolve();
      } else {
        const seen = new Set();
        heldOps.forEach((o) => {
          const rk = autoReleaseKey(o);
          if (rk && !seen.has(rk)) {
            seen.add(rk);
            releasePromises.push(HX.releaseHeld(o));
          }
        });
      }
    }
    ops.forEach((o) => {
      const lq = liveQueues.get(opKey(o));
      if (lq) {
        if (lq.timer) { clearTimeout(lq.timer); lq.timer = null; }
        lq.latest = o.after;
        lq.sent = o.after;
        lq.hasSent = true;
        if (!lq.inflight) liveQueues.delete(opKey(o));
      }
      HX.setLocal(o, o.after);
      if (HX.liveEngine) HX.liveEngine.touch(o.trackId);
    });   // a poll asked before this says the old state: ignored
    const entry = { label, ops, source: source || 'you', t: Date.now() };
    S.history.push(entry);
    S.future = [];
    HX.emit('history');
    HX.emit('edit', entry);                            // one change made (the guided tours listen for it)
    const commitP = serial(async () => {
      if (releasePromises.length) await Promise.all(releasePromises);
      for (const o of ops) {
        try {
          await awaitPendingAutoRelease(o);
          const r = await send(o, o.after);
          /* the engine answered without an error but kept another value (js/live.js): not done, and said so */
          const why = HX.liveEngine && HX.liveEngine.notTaken ? await HX.liveEngine.notTaken(o, r) : '';
          if (why) { const e = new Error(why); e.plain = true; throw e; }
        } catch (e) {
          o.failed = true;
          HX.setLocal(o, o.before);
          HX.toast(e.plain ? e.message : 'Engine refused: ' + e.message, e.plain ? 4200 : 3200);
        }
      }
      if (ops.some((o) => o.failed)) {            // what the engine refused is not in its history: not in ours either
        entry.ops = ops.filter((o) => !o.failed);
        if (!entry.ops.length) { const i = S.history.indexOf(entry); if (i >= 0) S.history.splice(i, 1); HX.emit('history'); }
      }
      if (HX.liveEngine) HX.liveEngine.afterChange(ops.filter((o) => !viaEngine(o))); // read the engine's mixer state back (refused ops too: it puts the real value back)
      if (HX.afterEngineOps && HX.mcp.connected) { try { await HX.afterEngineOps(ops); } catch (e) { HX.log('err', 'refresh · ' + e.message); } }
    });
    forwardCommits.add(commitP);
    commitP.finally(() => { forwardCommits.delete(commitP); });
    return commitP;
  };
  /* Commit any custom reversible action (groups, routing, racks, locators, freeze, tempo, scenes) into Studio Undo History.
     Supports either HX.commitUndoable(label, doFn, undoFn, opts) or HX.commitUndoable(label, { do, undo, redo, source, ops, alreadyApplied }). */
  HX.commitUndoable = function (label, doFnOrSpec, undoFn, opts) {
    let doFn = doFnOrSpec;
    let undo = undoFn;
    let redo = null;
    let o = opts || {};
    if (doFnOrSpec && typeof doFnOrSpec === 'object') {
      doFn = doFnOrSpec.do || doFnOrSpec.redo || null;
      undo = doFnOrSpec.undo || null;
      redo = doFnOrSpec.redo || doFn;
      o = doFnOrSpec;
    } else {
      redo = (o && typeof o.redo === 'function') ? o.redo : doFn;
    }
    if (HX.editBlocked && HX.editBlocked()) {
      const why = HX.editBlocked();
      HX.toast && HX.toast(why, 3600);
      HX.log && HX.log('err', 'edit refused · ' + why);
      return Promise.resolve(null);
    }
    const run = async () => {
      let result = null;
      if (!o.alreadyApplied && !o.skipDo && typeof doFn === 'function') {
        result = await doFn();
      }
      const entry = {
        label: String(label || 'Edit'),
        ops: Array.isArray(o.ops) ? o.ops : [],
        source: o.source || 'you',
        t: Date.now(),
        undo: typeof undo === 'function' ? undo : undefined,
        redo: typeof redo === 'function' ? redo : undefined,
      };
      S.history.push(entry);
      S.future = [];
      HX.emit('history');
      HX.emit('edit', entry);
      return result;
    };
    const p = serial(run);
    forwardCommits.add(p);
    p.finally(() => { forwardCommits.delete(p); });
    return p;
  };
  HX.edit = function (op, after, label) {
    const before = op.before !== undefined ? op.before : HX.getVal(op);
    const more = HX.groups && HX.groups.withMembers ? HX.groups.withMembers(op, after) : [];   // a group bus's solo / mute is its members' too
    return HX.commit(label || describe(op, after), [Object.assign({}, op, { before, after }), ...(Array.isArray(more) ? more : [])]);
  };
  /* Settings, Record & Launch: with Exclusive Solo / Exclusive Arm on, one track at a time (Cmd/Ctrl-click adds one) */
  const oneAtATime = (key, e) => !(e && (e.metaKey || e.ctrlKey)) && !!(HX.settings && HX.settings.get && HX.settings.get('record_warp_launch', key, false));
  HX.armTrack = function (t, e) {
    if (!t || t.isMaster || t.isReturn) return Promise.resolve();
    const others = !t.arm && oneAtATime('exclusive_arm', e) ? HX.allTracks().filter((x) => x.id !== t.id && x.arm) : [];
    if (!others.length) return HX.edit({ trackId: t.id, param: 'arm' }, !t.arm, (t.arm ? 'Disarm ' : 'Arm ') + t.name);
    return HX.commit('Arm only ' + t.name, [
      ...others.map((x) => ({ trackId: x.id, param: 'arm', before: true, after: false })),
      { trackId: t.id, param: 'arm', before: false, after: true },
    ]);
  };
  /* solo: plain click toggles one track; Alt/Option-click solos only that track (and its group members if a group bus) */
  HX.soloTrack = function (t, exclusive, e) {
    if (!t || t.isMaster) return Promise.resolve();
    if (!exclusive && !t.solo && oneAtATime('exclusive_solo', e)) exclusive = true;
    if (!exclusive) return HX.edit({ trackId: t.id, param: 'solo' }, !t.solo, (t.solo ? 'Unsolo ' : 'Solo ') + t.name);
    const keepIds = new Set([t.id]);
    const members = HX.groups && typeof HX.groups.members === 'function' ? HX.groups.members(t) : [];
    members.forEach((m) => { if (m && m.id) keepIds.add(m.id); });
    const ops = [];
    HX.allTracks().forEach((x) => {
      if (x.isMaster) return;
      if (!keepIds.has(x.id) && x.solo) ops.push({ trackId: x.id, param: 'solo', before: true, after: false });
    });
    if (!t.solo) ops.push({ trackId: t.id, param: 'solo', before: false, after: true });
    members.forEach((m) => {
      if (m && m.id !== t.id && !m.solo) ops.push({ trackId: m.id, param: 'solo', before: false, after: true });
    });
    return ops.length ? HX.commit('Solo only ' + t.name, ops) : Promise.resolve();
  };
  /* clear every soloed track in one batch (plus engine-level session_clear_solos to purge any stale solo/listen latches) */
  HX.clearAllSolos = function () {
    const ops = HX.allTracks().filter((x) => !x.isMaster && x.solo)
      .map((x) => ({ trackId: x.id, param: 'solo', before: true, after: false }));
    const p = ops.length ? HX.commit('Clear all solos', ops) : Promise.resolve();
    if (HX.mcp && typeof HX.mcp.has === 'function' && HX.mcp.has('session_clear_solos')) {
      return p.finally(() => HX.mcp.call('session_clear_solos', {}).catch(() => {}));
    }
    return p;
  };
  function describe(op, v) {
    const t = HX.track(op.trackId);
    return (t ? t.name + ' ' : '') + op.param;
  }

  /* put ops back to their before values (locally and in the engine) without touching history */
  HX.revert = async function (ops) {
    for (const o of [...(ops || [])].reverse()) { HX.setLocal(o, o.before); try { await send(o, o.before); } catch (e) {} }
  };
  /* region edits on the engine are undone by the engine (session_undo / session_redo, js/regions.js);
     everything else re-sends its "before" (or "after") value */
  const viaEngine = (o) => o.gone || !!(HX.engineUndoOp && HX.engineUndoOp(o));
  /* undo (dir 'undo': send each op's "before") or redo (send its "after"). An op the engine refuses is put back where it
     was (locally, and its entry stays on the stack it came from), the engine's reason is shown, and the view is read
     back from the engine: the history never says something the engine did not do. */
  async function step(h, dir) {
    const from = dir === 'undo' ? S.history : S.future, to = dir === 'undo' ? S.future : S.history;
    const ops = dir === 'undo' ? [...(h.ops || [])].reverse() : (h.ops || []), key = dir === 'undo' ? 'before' : 'after', back = dir === 'undo' ? 'after' : 'before';
    const done = [], bad = [];
    let why = '';
    const heldOps = ops.filter((o) => !viaEngine(o) && HX.autoHeld(o));   // disable automation on that control instead of blocking with a modal
    if (heldOps.length) {
      const seen = new Set();
      const rels = [];
      heldOps.forEach((o) => {
        const rk = autoReleaseKey(o);
        if (rk && !seen.has(rk)) { seen.add(rk); rels.push(HX.releaseHeld(o)); }
      });
      if (rels.length) await Promise.all(rels);
    }
    for (const o of ops) {
      if (viaEngine(o)) { done.push(o); continue; }
      HX.setLocal(o, o[key]);
      if (HX.liveEngine && HX.liveEngine.touch) HX.liveEngine.touch(o.trackId);
      try {
        await awaitPendingAutoRelease(o);
        const r = await send(o, o[key]);
        const no = HX.liveEngine && HX.liveEngine.notTaken ? await HX.liveEngine.notTaken(Object.assign({}, o, { before: o[back], after: o[key] }), r) : '';
        if (no) throw new Error(no);
        done.push(o);
      } catch (e) { bad.push(o); why = e.message; HX.setLocal(o, o[back]); }
    }
    const inOrder = (list) => h.ops.filter((o) => list.includes(o));
    if (bad.length) {
      from.push(Object.assign({}, h, { ops: inOrder(bad) }));                          // still applied in the engine: stays here
      if (done.length) to.push(Object.assign({}, h, { ops: inOrder(done) }));          // what did go through can be taken back
      HX.toast('Engine refused the ' + dir + ' of ' + h.label + ': ' + why, 4200);
      HX.log('err', dir + ' · ' + h.label + ' · ' + why);
    } else to.push(h);
    if (HX.liveEngine) HX.liveEngine.afterChange(h.ops.filter((o) => !viaEngine(o)));  // the engine's own values, whatever happened
    HX.emit('history');
    if (!bad.length) HX.toast((dir === 'undo' ? 'Undo: ' : 'Redo: ') + h.label);
  }
  /* the engine's own name of a step ("insert file", "split region") in the words the page uses */
  const STEP_WORDS = { 'insert file': 'Import audio', 'import notes': 'Notes', 'write automation': 'Automation', 'add marker': 'Add marker', 'remove marker': 'Delete marker' };
  function plainStep(name) {
    const raw = String(name || '').trim();
    if (STEP_WORDS[raw.toLowerCase()]) return STEP_WORDS[raw.toLowerCase()];
    const said = raw.replace(/_/g, ' ').replace(/\bregions?\b/gi, (w) => (/s$/i.test(w) ? 'clips' : 'clip')).replace(/\bplaylist\b/gi, 'track');
    return said ? said[0].toUpperCase() + said.slice(1) : 'last edit';
  }
  /* The redo just done was only the marker js/engine_job.js sets to count the engine's steps: it goes again. */
  async function redidProbe(er) {
    const name = HX.engineJob && HX.engineJob.PROBE;
    if (!name || !/marker/i.test(String(er.nextUndo || 'marker'))) return false;
    const r = await HX.mcp.call('markers_list', {}, { quiet: true });
    if (!((r && r.markers) || []).some((m) => m && m.name === name)) return false;
    await HX.mcp.call('session_undo', { count: 1 }, { quiet: true });
    return true;
  }
  async function runHistoryStep(dir, onDone) {
    const isUndo = dir === 'undo';
    for (let attempt = 0; attempt < 16; attempt++) {
      if (HX.editBlocked()) return HX.toast(HX.editBlocked(), 3600);
      const idle = await HX.historyIdle();
      if (HX.editBlocked()) return HX.toast(HX.editBlocked(), 3600);
      if (!idle || forwardCommits.size > 0 || isGridBusy() || inflight > 0) {
        HX.toast('Still waiting for an edit to finish — try again in a moment', 3600);
        return false;
      }
      const gridGenBefore = typeof HX.getGridEditGen === 'function' ? HX.getGridEditGen() : 0;
      let retry = false;
      const res = await serial(async () => {
        if (HX.dragging) return;
        if (HX.editBlocked()) return HX.toast(HX.editBlocked(), 3600);
        if (forwardCommits.size > 0 || isGridBusy()
            || (typeof HX.getGridEditGen === 'function' && HX.getGridEditGen() !== gridGenBefore)) {
          retry = true;
          return;
        }
        const stack = isUndo ? S.history : S.future;
        const other = isUndo ? S.future : S.history;
        const h = stack.pop();
        if (!h) {
          // If client-side history is empty (e.g. after a refresh) but the live engine still has
          // undo/redo steps on its own stack, fall back directly to session_undo / session_redo!
          const engTool = isUndo ? 'session_undo' : 'session_redo';
          if (HX.mcp && HX.mcp.connected && HX.mcp.has && HX.mcp.has(engTool)) {
            try {
              const er = await HX.mcp.call(engTool, { count: 1 });
              const moved = isUndo
                ? (er && er.undoDepthAfter < er.undoDepthBefore)
                : (er && er.redoDepthAfter < er.redoDepthBefore);
              if (moved && !isUndo && await redidProbe(er)) return HX.toast('Nothing to redo');
              if (moved) {
                const stepName = plainStep(isUndo ? er.nextRedo : er.nextUndo);
                if (typeof HX.refreshRegions === 'function') {
                  const allTids = HX.allTracks().filter((t) => !t.isMaster && !t.isReturn).map((t) => t.id);   // a bus has no clips
                  await HX.refreshRegions(allTids, { fromUndo: true });
                } else if (typeof HX.loadFromEngine === 'function') {
                  await HX.loadFromEngine();
                }
                HX.toast((isUndo ? 'Undo: ' : 'Redo: ') + stepName);
                return;
              }
            } catch (_) {}
          }
          return HX.toast(isUndo ? 'Nothing to undo' : 'Nothing to redo');
        }
        const customFn = isUndo ? h.undo : h.redo;
        if (typeof customFn === 'function') {
          try {
            await customFn();
          } catch (err) {
            stack.push(h);
            HX.emit('history');
            if (!(err && err._hxEditTimedOut)) HX.toast((isUndo ? 'Undo' : 'Redo') + ' failed: ' + (err && err.message ? err.message : err), 3600);
            return;
          }
          other.push(h);
          HX.emit('history');
          onDone(h);
          HX.toast((isUndo ? 'Undo: ' : 'Redo: ') + h.label);
          return;
        }
        if (h.ops.some(viaEngine) && !(await HX.engineUndo(h, dir))) { stack.push(h); HX.emit('history'); return; }
        await step(h, dir);
        if (other.includes(h)) onDone(h);    // taken back (the guided tours listen for it)
      });
      if (!retry) return res;
    }
  }
  /* Undo and Redo pressed again before the last one is through take their turn: each press is one step. */
  let turn = Promise.resolve(), turns = 0;
  async function historyStep(dir, onDone) {
    const before = turn, wait = turns > 0;
    let done;
    turn = new Promise((ok) => { done = ok; });
    turns++;
    try {
      if (wait) await raceWithDeadline(before, HX._historyIdleTimeoutMs > 0 ? HX._historyIdleTimeoutMs : HISTORY_IDLE_TIMEOUT_MS);
      return await runHistoryStep(dir, onDone);
    } finally { turns--; done(); }
  }
  /* Gain, pan, mute and solo changed from a paired phone (hypnomix/app/studio_link.py) come with the app's state. Each is
     one entry of the undo list, a drag too: its last value may still change here. The engine has them, nothing is sent. */
  const PHONE = { gain_db: ['fader', 'gain'], pan: ['pan', 'pan'], mute: ['mute', 'mute'], solo: ['solo', 'solo'] };
  const phoneEntries = new Map();
  let phoneSeen = null;                                // the last one there is; those from before this page was opened are not its own
  HX.phoneEdits = function (st) {
    const list = (st && st.phone_edits) || [], first = phoneSeen === null, seen = phoneSeen || 0;
    phoneSeen = list.reduce((m, e) => Math.max(m, e.n), seen);
    if (first) return;
    let news = false;
    list.forEach((e) => {
      const had = phoneEntries.get(e.n), t = HX.track(e.id), what = PHONE[e.key];
      if (had) { had.ops[0].after = e.after; return; }
      if (e.n <= seen || !t || !what || !HX.mcp.connected) return;
      const entry = { label: t.name + ' ' + what[1] + ' (from the phone)', ops: [{ trackId: t.id, param: what[0], before: e.before, after: e.after }], source: 'phone', t: e.t };
      let i = S.history.length;
      while (i > 0 && S.history[i - 1].t > e.t) i--;   // something was changed here after it
      S.history.splice(i, 0, entry);
      phoneEntries.set(e.n, entry);
      news = true;
    });
    if (news) { S.future = []; HX.emit('history'); }
  };
  HX.undo = async () => {
    if (HX.dragging) return;
    if (HX.editBlocked()) return HX.toast(HX.editBlocked(), 3600);
    if (HX.engineState && HX.engineState.phone_edits) {   // the state is read every 3 seconds: the phone may have changed something since
      try { HX.phoneEdits(await HX.api.get('/api/daw/state')); } catch (e) { /* the list as it is */ }
    }
    return historyStep('undo', (h) => { HX.emit('undone', h); });
  };
  HX.redo = async () => {
    if (HX.dragging) return;
    if (HX.editBlocked()) return HX.toast(HX.editBlocked(), 3600);
    return historyStep('redo', (h) => { HX.emit('redone', h); });
  };

  HX.select = function (trackId, clipId) {
    if (trackId) { S.ui.trackId = trackId; S.ui.trackSel = [trackId]; S.ui.selAnchor = trackId; S.ui.insertTrackId = trackId; }
    S.ui.clipId = clipId || null;
    S.ui.clipSel = clipId ? [clipId] : [];
    S.ui.clipAnchor = clipId ? { trackId: trackId || S.ui.trackId, clipId } : null;
    HX.emit('select');
  };
  HX.selectedClipIds = function () {
    const out = [];
    const seen = new Set();
    const add = (id) => {
      if (!id || seen.has(id)) return;
      if (HX.findClip && !HX.findClip(id)) return;
      seen.add(id); out.push(id);
    };
    (S.ui.clipSel || []).forEach(add);
    if (S.ui.clipId) add(S.ui.clipId);
    return out;
  };
  let _clipSelArrRef = null, _clipSelLen = -1, _clipSelSet = new Set();
  HX.isClipSelected = (id) => {
    if (!id) return false;
    if (id === S.ui.clipId) return true;
    const arr = S.ui.clipSel;
    if (!arr || !arr.length) return false;
    if (arr.length <= 4) return arr.includes(id);
    if (arr !== _clipSelArrRef || arr.length !== _clipSelLen) {
      _clipSelArrRef = arr;
      _clipSelLen = arr.length;
      _clipSelSet = new Set(arr);
    }
    return _clipSelSet.has(id);
  };
  HX.setSelectedClips = function (ids, focusTrackId) {
    const clean = [];
    const seen = new Set();
    (ids || []).forEach((id) => { if (id && !seen.has(id)) { seen.add(id); clean.push(id); } });
    if (focusTrackId) { S.ui.trackId = focusTrackId; S.ui.trackSel = [focusTrackId]; S.ui.selAnchor = focusTrackId; }
    S.ui.clipSel = clean;
    S.ui.clipId = clean[0] || null;
    HX.emit('select');
  };
  HX.toggleClipSelection = function (trackId, clipId) {
    if (!clipId) return;
    const cur = HX.selectedClipIds();
    const idx = cur.indexOf(clipId);
    if (idx >= 0) {
      cur.splice(idx, 1);
      S.ui.clipSel = cur;
      S.ui.clipId = cur[0] || null;
    } else {
      cur.push(clipId);
      S.ui.clipSel = cur;
      S.ui.clipId = clipId;
    }
    if (trackId) { S.ui.trackId = trackId; S.ui.trackSel = [trackId]; S.ui.selAnchor = trackId; }
    S.ui.clipAnchor = { trackId: trackId || S.ui.trackId, clipId };
    HX.emit('select');
  };
  HX.selectClipRange = function (trackId, clipId) {
    if (!clipId) return;
    const tracks = HX.allTracks().filter((t) => !t.isMaster);
    const targetHit = HX.findClip ? HX.findClip(clipId) : null;
    const targetTrack = (targetHit && targetHit.track) || (trackId && HX.track(trackId)) || null;
    const targetClip = targetHit && targetHit.clip;
    if (!targetTrack || !targetClip) return HX.select(trackId, clipId);

    const anchorId = (S.ui.clipAnchor && S.ui.clipAnchor.clipId) || S.ui.clipId;
    const anchorHit = anchorId && HX.findClip ? HX.findClip(anchorId) : null;
    if (!anchorHit || !anchorHit.clip || !anchorHit.track) {
      // No prior anchor clip: select all clips on this track
      const allIds = (targetTrack.clips || []).map((c) => c && c.id).filter(Boolean);
      S.ui.trackId = targetTrack.id;
      S.ui.trackSel = [targetTrack.id];
      S.ui.selAnchor = targetTrack.id;
      S.ui.clipSel = allIds.length ? allIds : [clipId];
      S.ui.clipId = clipId;
      S.ui.clipAnchor = { trackId: targetTrack.id, clipId };
      HX.emit('select');
      return;
    }

    const rA = tracks.findIndex((t) => t.id === anchorHit.track.id);
    const rB = tracks.findIndex((t) => t.id === targetTrack.id);
    const r0 = Math.min(rA < 0 ? 0 : rA, rB < 0 ? 0 : rB);
    const r1 = Math.max(rA < 0 ? 0 : rA, rB < 0 ? 0 : rB);

    const aStart = Number(anchorHit.clip.start) || 0;
    const aEnd = aStart + (Number(anchorHit.clip.len) || 0);
    const bStart = Number(targetClip.start) || 0;
    const bEnd = bStart + (Number(targetClip.len) || 0);
    const tMin = Math.min(aStart, bStart);
    const tMax = Math.max(aEnd, bEnd);

    const pickedClips = [];
    const pickedTracks = [];
    for (let i = r0; i <= r1; i++) {
      const tr = tracks[i];
      if (!tr) continue;
      pickedTracks.push(tr.id);
      (tr.clips || []).forEach((c) => {
        if (!c || !c.id) return;
        const cs = Number(c.start) || 0;
        const ce = cs + (Number(c.len) || 0);
        if (ce > tMin + 1e-6 && cs < tMax - 1e-6) {
          pickedClips.push(c.id);
        } else if (c.id === clipId || c.id === anchorHit.clip.id) {
          pickedClips.push(c.id);
        }
      });
    }
    S.ui.trackId = targetTrack.id;
    S.ui.trackSel = pickedTracks.length ? pickedTracks : [targetTrack.id];
    S.ui.clipSel = pickedClips.length ? [...new Set(pickedClips)] : [clipId];
    S.ui.clipId = clipId;
    HX.emit('select');
  };
  /* more than one track selected, as in the app's other lists: shift-click picks the range from the last plain click
     (in the order the tracks are shown), ⌘-click (Ctrl-click on Windows) adds or takes away one. S.ui.trackId stays
     the focused track (the device chain, M / S, the strip under the Session grid); Group… ticks every selected one. */
  HX.selectedTrackIds = function () {
    const ids = (S.ui.trackSel || []).filter((id) => HX.track(id));
    if (S.ui.trackId && HX.track(S.ui.trackId) && !ids.includes(S.ui.trackId)) ids.unshift(S.ui.trackId);
    return ids;
  };
  HX.isTrackSelected = (id) => id === S.ui.trackId || (S.ui.trackSel || []).includes(id);
  HX.selectClick = function (e, trackId) {
    const shift = !!(e && e.shiftKey), mod = !!(e && (e.metaKey || e.ctrlKey));
    if (!shift && !mod) return HX.select(trackId);
    const order = HX.allTracks().filter((t) => !t.isMaster).map((t) => t.id);
    let sel = HX.selectedTrackIds();
    if (shift) {
      const a = order.indexOf(S.ui.selAnchor && HX.track(S.ui.selAnchor) ? S.ui.selAnchor : S.ui.trackId), b = order.indexOf(trackId);
      if (a < 0 || b < 0) return HX.select(trackId);
      const range = order.slice(Math.min(a, b), Math.max(a, b) + 1);
      sel = mod ? [...new Set([...sel, ...range])] : range;
      S.ui.trackId = trackId;
    } else if (sel.includes(trackId)) {
      if (sel.length === 1) return;                            /* the last selected track stays selected */
      sel = sel.filter((id) => id !== trackId);
      if (S.ui.trackId === trackId) S.ui.trackId = sel[sel.length - 1];
      S.ui.selAnchor = trackId;
    } else { sel = sel.concat(trackId); S.ui.trackId = trackId; S.ui.selAnchor = trackId; }
    S.ui.trackSel = sel;
    if (shift) {
      // Shift-clicking a track selects all clips across every track in the selected range
      const allClips = [];
      sel.forEach((tid) => {
        const tr = HX.track(tid);
        if (tr && Array.isArray(tr.clips)) {
          tr.clips.forEach((c) => { if (c && c.id) allClips.push(c.id); });
        }
      });
      S.ui.clipSel = allClips;
      S.ui.clipId = allClips[0] || null;
    } else {
      S.ui.clipId = null;
      S.ui.clipSel = [];
    }
    HX.emit('select');
  };
  /* a press on a track header or strip: a control inside it (a button, a value to drag, the Mixer's fader and knobs,
     where shift means fine) keeps a selection the track is already in, so shift-dragging a fader never picks a range */
  HX.selectPress = function (e, trackId) {
    if (e && e.target && e.target.closest && e.target.closest('button, input, select, .val, .fader, .knob')) {
      if (!HX.isTrackSelected(trackId) || HX.selectedTrackIds().length === 1) HX.select(trackId);
      return;
    }
    HX.selectClick(e, trackId);
  };

  function wantBigMock(opts) {
    if (opts && typeof opts.big === 'boolean') return opts.big;
    try {
      const q = typeof location !== 'undefined' && location.search;
      if (!q) return false;
      const v = new URLSearchParams(q).get('big');
      return v === '1' || v === 'true';
    } catch (_) { return false; }
  }

  HX.loadMock = function (opts) {
    S.session = HX.makeMockSession({ big: wantBigMock(opts) });
    S.scenes = HX.buildScenes(S.session);
    S.history = []; S.future = [];
    S.ui.trackId = 't1'; S.ui.clipId = null; S.ui.trackSel = []; S.ui.selAnchor = null;
    HX.emit('session');
  };

  /* ── connect: read the real session through MCP and build the same model ── */
  HX.RAINBOW_PALETTE = HX.RAINBOW_PALETTE || [
    '#e05a54', '#e07b53', '#de9b52', '#d2ba57',
    '#8cbe68', '#56b986', '#4fb3a9', '#56a6cf',
    '#6488dc', '#8578de', '#ab75da', '#cf72b2',
  ];
  HX.STUDIO_COLORS = HX.RAINBOW_PALETTE;
  HX.applyRainbowTrackColors = HX.applyRainbowTrackColors || function (sess) {
    if (!sess) return sess;
    const pal = HX.RAINBOW_PALETTE;
    const tracks = Array.isArray(sess.tracks) ? sess.tracks : [];
    if (!tracks.length || !pal || !pal.length) return sess;
    let ci = 0;
    tracks.forEach((t) => {
      if (!t || t.isMaster || t.isReturn || t.kind === 'bus' || t.isGroup) return;
      t.color = pal[ci++ % pal.length];
    });
    /* a group bus takes its first track's colour (the track right under it), so grouping never shifts the others' */
    tracks.forEach((t, i) => {
      if (!t || !t.isGroup) return;
      const next = tracks.slice(i + 1).find((x) => x && !x.isGroup && !x.isMaster && !x.isReturn);
      if (next && next.color) t.color = next.color;
    });
    return sess;
  };
  HX.isInternalSidechainSend = function (s, returnsList) {
    if (!s) return false;
    const rawName = String(s.rawName != null ? s.rawName : (s.name || '')).trim();
    const targetName = s.targetRouteName != null ? String(s.targetRouteName).trim() : '';
    const effName = targetName || String(s.name || '').trim();
    if (s.targetRouteName !== undefined && !targetName && /^send\s+\d+$/i.test(rawName)) return true;
    if (/^send\s+\d+$/i.test(effName)) {
      const rets = Array.isArray(returnsList) ? returnsList : (S.session && Array.isArray(S.session.returns) ? S.session.returns : []);
      const matchesReturn = rets.some((r) => r && String(r.name || '').trim().toLowerCase() === effName.toLowerCase());
      if (!matchesReturn) return true;
    }
    return false;
  };
  const PALETTE = HX.RAINBOW_PALETTE;
  function roleOf(name) {
    const n = name.toLowerCase();
    if (/vox|vocal|voc|lead|harm|bgv|choir/.test(n)) return 'vocal';
    if (/drum|kick|snare|hat|perc|room|oh\b/.test(n)) return 'drums';
    if (/bass|sub/.test(n)) return 'bass';
    if (/key|piano|e-?piano|synth|pad|organ/.test(n)) return 'keys';
    return 'guitar';
  }
  /* the session's markers (markers_list) as the page's sections and locators. A marker keeps its bar when the tempo
     changes, so they are read again then (js/live.js readMarkers). */
  HX.takeMarkers = function (sess, ml) {
    const s2b = (smp) => (smp / (sess.sampleRate || 48000)) * (sess.tempo / 60);
    const arr = Array.isArray(ml) ? ml : (ml && ml.markers) || [];
    /* section markers are the arrangement's sections; fall back to plain marks when a session has none */
    const usable = arr.filter((k) => !k.isSynthetic && !k.isAutoLoop && !k.isAutoPunch && !k.isSessionRange && !k.isXrun && !k.isCue && !k.isHidden);
    const secs = usable.filter((k) => k.isSection);
    const pts = (secs.length ? secs : usable.filter((k) => !k.isRange || k.isRangeMarker)).map((k) => ({ name: k.name, start: s2b(k.startSample) })).sort((a, b) => a.start - b.start);
    sess.sections = pts.map((p, i) => ({ name: p.name, start: p.start, len: ((pts[i + 1] ? pts[i + 1].start : sess.lengthBeats) - p.start) }));
    sess.locators = usable.filter((k) => !k.isRange || k.isRangeMarker).map((k, i) => ({
      id: k.locationId != null ? 'loc-' + k.locationId : 'loc-' + i,
      locationId: k.locationId != null ? k.locationId : undefined,
      beat: s2b(k.startSample),
      name: k.name || ('Locator ' + (i + 1)),
      real: true,
    })).sort((a, b) => a.beat - b.beat);
  };
  HX.loadFromEngine = async function () {
    const m = HX.mcp;
    const info = await m.sessionInfo();
    const tl = await m.tracksList();
    const routes = (tl && tl.tracks) || [];
    /* session_get_info gives the tempo at the playhead. The view is measured in beats of the first tempo, wherever the
       playhead stands, so a song with a tempo map is asked for its map (js/tempogrid.js). */
    let first = null, meter = null;
    if (HX.grid && typeof HX.grid.firstBpm === 'function' && Array.isArray(m.tools) && m.tools.includes('tempo_get_map')) {
      try { const map = await m.call('tempo_get_map', {}, { quiet: true }); first = HX.grid.firstBpm(map); meter = HX.grid.songMeter(map); } catch (e) {}
    }
    const sr = info.sampleRate || 48000, bpm = first || info.tempoBpm || 120;
    const sess = HX.makeMockSession(); // keep the shape; replace the content
    sess.name = info.sessionName || 'Untitled';
    if (HX.engineSessionPath) sess.path = HX.engineSessionPath;
    else if (HX.engineState && HX.engineState.session) sess.path = HX.engineState.session;
    else if (info.sessionPath || info.path) sess.path = info.sessionPath || info.path;
    sess.tempo = Math.round(bpm * 100) / 100; sess.sampleRate = sr;
    if (meter) sess.meter = meter;
    sess.tracks = []; sess.returns = []; sess.master = null;
    let maxBeat = 64, ci = 0;
    for (const r of routes) {
      const ti = await m.trackInfo(r.id);
      const isMaster = /^master$/i.test(r.name);
      const kind = r.type === 'midi_track' ? 'midi' : r.type === 'bus' ? 'bus' : 'audio';
      const role = isMaster ? 'master' : kind === 'bus' ? 'return' : roleOf(r.name);
      const t = {
        id: r.id, name: r.name, role, kind, color: isMaster ? '#bdb6aa' : kind === 'bus' ? '#9aa3ad' : PALETTE[ci++ % PALETTE.length],
        faderDb: ti.fader && ti.fader.db != null && isFinite(ti.fader.db) ? Math.max(-193, ti.fader.db) : ti.fader ? -193 : 0, pan: ti.pan ? 1 - 2 * ti.pan.position : 0,
        panMode: (ti.pan && ti.pan.mode) || ti.panMode || 'stereo',
        panWidth: (ti.pan && typeof ti.pan.width === 'number') ? ti.pan.width : (typeof ti.panWidth === 'number' ? ti.panWidth : 1),
        panL: (ti.pan && typeof ti.pan.left === 'number') ? ti.pan.left : -1,
        panR: (ti.pan && typeof ti.pan.right === 'number') ? ti.pan.right : 1,
        delayMs: typeof ti.delayMs === 'number' ? ti.delayMs : (typeof ti.delay_ms === 'number' ? ti.delay_ms : 0),
        frozen: !!(ti.frozen || ti.freezeState === 'frozen'),
        crossfadeAssign: ti.crossfadeAssign || ti.crossfade_assign || null,
        mute: !!ti.mute, solo: !!ti.solo, arm: !!ti.recEnabled, monitor: ti.monitoring || 'auto', clips: [], height: 60,
        sends: (ti.sends || []).map((s) => ({ index: s.index, name: s.targetRouteName || s.name, rawName: s.name || '', targetRouteName: s.targetRouteName || '', db: s.db, postFader: s.postFader !== false })),
        devices: (ti.plugins || []).map((p) => ({ id: 'p' + p.index + ':' + (p.displayName || p.name), name: p.displayName || p.name, kind: 'plugin', on: !!p.enabled, params: [], outs: [], real: true, index: p.index, post: !!p.postFader })),
        meter: { l: -100, r: -100, pk: -100, pkT: 0, clip: false }, real: true,
      };
      if (kind !== 'bus') {
        try {
          const rg = await m.trackRegions(r.id);
          (rg.regions || []).forEach((g) => {
            const c = HX.regionToClip(g, sr, bpm, sess.name); // real peaks, gain and fades load afterwards (js/regions.js)
            t.clips.push(c);
            maxBeat = Math.max(maxBeat, c.start + c.len);
          });
        } catch (e) {}
      }
      if (isMaster) { t.isMaster = true; sess.master = t; }
      else if (kind === 'bus') { t.isReturn = true; sess.returns.push(t); }
      else sess.tracks.push(t);
    }
    [...sess.tracks, ...sess.returns].forEach((t) => {
      t.sends = (t.sends || []).filter((s) => !HX.isInternalSidechainSend(s, sess.returns));
    });
    HX.applyRainbowTrackColors(sess);
    if (!sess.master) sess.master = { id: 'master-local', name: 'Master', role: 'master', kind: 'master', color: '#bdb6aa', faderDb: 0, pan: 0, mute: false, solo: false, arm: false, clips: [], sends: [], devices: [], height: 60, meter: { l: -100, r: -100, pk: -100, pkT: 0, clip: false }, isMaster: true };
    sess.lengthBeats = Math.ceil(maxBeat / 4) * 4 + 16;
    sess.sections = [];
    sess.locators = [];
    try { HX.takeMarkers(sess, await m.call('markers_list')); } catch (e) {}
    sess.snapshots = [{ name: sess.name, when: 'current', current: true }];
    /* the same session read again (an import, an approved change): a tempo or time signature chosen by hand is still chosen.
       The engine keeps no such note, and it does not report the time signature with the session. _enginePath is the path
       this was read from: .path is moved to the next session's while that one is opening (js/app.js). */
    sess._enginePath = sess.path || '';
    const prev = S.session;
    if (prev && prev.name === sess.name && (!prev._enginePath || !sess._enginePath || prev._enginePath === sess._enginePath)) {
      if (prev._userSetTempo) sess._userSetTempo = true;
      if (prev._userSetMeter) sess._userSetMeter = true;
      if (prev._enginePath != null && Array.isArray(prev.meter)) sess.meter = prev.meter.slice();
    }
    S.session = sess;
    S.scenes = HX.buildScenes(sess);
    S.history = []; S.future = [];
    S.ui.trackId = sess.tracks[0] ? sess.tracks[0].id : sess.master.id; S.ui.clipId = null; S.ui.trackSel = []; S.ui.selAnchor = null;
    S.findings = []; S.scanned = false;
    HX.emit('session');
    return sess;
  };

  /* plug-in parameters are fetched when a real device is shown */
  HX.loadDeviceParams = async function (track, dev) {
    if (!dev.real || dev.loaded) return;
    dev.loaded = true;
    try {
      const d = await HX.mcp.call('plugin_get_description', { id: track.id, pluginIndex: dev.index });
      dev.params = (d.parameters || []).filter((p) => p.isControl && p.isInput && !p.isHidden).slice(0, 8).map((p) => ({ n: p.label, v: p.currentValue, min: p.lower, max: p.upper, unit: '', realIndex: p.index }));
      HX.emit('devices');
    } catch (e) { dev.loaded = false; }
  };

  /* ── a control that follows its automation ──
     While a control's automation plays (state play; touch and latch while stopped) the engine keeps the control on its automation
     line and ignores a move made by hand, WITHOUT an error: the fader used to follow the mouse and jump back at the
     next read. The page keeps each track's automation states (t.auto: control → state, read by js/live.js) and
     refuses such a move before it is sent: the control is drawn held, says why, and a press on it asks whether to
     switch that automation off (its points are kept). */
  const AUTO_CONTROL = { fader: () => 'gain', vol: () => 'gain', pan: () => 'pan_azimuth', mute: () => 'mute', send: (op) => 'send:' + op.key };
  const AUTO_WORD = { fader: 'volume', vol: 'volume', pan: 'pan', mute: 'mute', send: 'send level' };
  const AUTO_HOLDS = ['play', 'touch', 'latch'];
  HX.autoControl = (op) => (AUTO_CONTROL[op.param] ? AUTO_CONTROL[op.param](op) : null);
  HX.autoHeld = function (op) {
    const t = HX.track(op.trackId), c = HX.autoControl(op), st = t && t.auto && c ? t.auto[c] : '';
    if (st === 'touch' || st === 'latch') return HX.T && HX.T.playing ? '' : st;   // rolling: a move is a touch, the engine records it
    return st === 'play' ? st : '';
  };
  /* Touch and Latch hold or free their controls as the transport starts and stops: the controls are drawn again */
  HX.on('transport', () => HX.allTracks().forEach((t) => { if (t.auto && Object.keys(t.auto).some((k) => t.auto[k] === 'touch' || t.auto[k] === 'latch')) HX.emit('param', { trackId: t.id, param: 'auto' }); }));
  HX.heldReason = function (op) {
    if (!HX.autoHeld(op)) return '';
    const t = HX.track(op.trackId);
    return t.name + ' ' + AUTO_WORD[op.param] + ' follows its automation: it cannot be moved by hand while that plays';
  };
  /* the states of one track, as read from the engine (or changed here): what changed is drawn again */
  HX.setAuto = function (trackId, states) {
    const t = HX.track(trackId); if (!t) return;
    const old = t.auto || {};
    t.auto = Object.assign({}, old, states);
    if (Object.keys(t.auto).some((k) => AUTO_HOLDS.includes(t.auto[k]) !== AUTO_HOLDS.includes(old[k]))) HX.emit('param', { trackId, param: 'auto' });
  };
  /* a control that follows its automation shows a subtle cue; dragging or editing it disables automation for that
     track's control automatically (keeping points) and shows a discreet bottom popup with a Re-enable button. */
  HX.markHeld = function (el, op) {
    if (!el) return;
    const why = HX.heldReason(op);
    if (!why && !el._hxHeld) return;                     // never held: nothing of its own is touched
    if (!el._hxHeld) el._hxInfo = el.getAttribute('data-info') || '';
    el._hxHeld = !!why;
    el.classList.toggle('held', !!why);
    el.setAttribute('data-info', why ? why + ' · move to disable automation for this track (points kept)' : el._hxInfo);
    el.setAttribute('aria-disabled', 'false');
  };
  const pendingAutoRelease = new Map();
  function autoReleaseKey(op) {
    const c = op && HX.autoControl(op);
    return c ? (op.trackId + '|' + c) : '';
  }
  async function awaitPendingAutoRelease(op) {
    const rk = autoReleaseKey(op);
    const p = rk && pendingAutoRelease.get(rk);
    if (p) { try { await p; } catch (e) {} }
  }
  /* Automatically disable automation for one track's control when moved by hand (no fullscreen modal). */
  HX.releaseHeld = function (op) {
    const prevState = HX.autoHeld(op);
    if (!prevState) return Promise.resolve(false);
    const t = HX.track(op.trackId), control = HX.autoControl(op);
    if (!t || !control) return Promise.resolve(false);
    const rk = autoReleaseKey(op);
    if (pendingAutoRelease.has(rk)) return pendingAutoRelease.get(rk);
    const word = AUTO_WORD[op.param] || op.param;
    const label = t.name + ' ' + word;
    HX.setAuto(op.trackId, { [control]: 'manual' });
    if (HX.auto && HX.auto.stateChanged) HX.auto.stateChanged(op.trackId, control, 'manual');
    const reenable = () => {
      HX.setAuto(op.trackId, { [control]: prevState });
      if (HX.auto && HX.auto.stateChanged) HX.auto.stateChanged(op.trackId, control, prevState);
      if (HX.mcp && HX.mcp.connected) {
        return HX.mcp.call('automation_set_state', { track_id: op.trackId, control, state: prevState })
          .then(() => { HX.toast(label + ' automation re-enabled', 2400, { subtle: true }); })
          .catch((e) => {
            HX.setAuto(op.trackId, { [control]: 'manual' });
            if (HX.auto && HX.auto.stateChanged) HX.auto.stateChanged(op.trackId, control, 'manual');
            HX.toast('Engine refused: ' + e.message, 3600, { subtle: true });
          });
      }
      HX.toast(label + ' automation re-enabled', 2400, { subtle: true });
      return Promise.resolve();
    };
    const showSubtleToast = () => {
      HX.toast(label + ' automation disabled (points kept)', 4200, {
        subtle: true,
        action: { label: 'Re-enable', onClick: reenable },
      });
    };
    if (!HX.mcp || !HX.mcp.connected) {
      showSubtleToast();
      return Promise.resolve(true);
    }
    const p = Promise.resolve()
      .then(() => HX.mcp.call('automation_set_state', { track_id: op.trackId, control, state: 'manual' }))
      .then(() => {
        showSubtleToast();
        return true;
      })
      .catch((e) => {
        HX.setAuto(op.trackId, { [control]: prevState });
        if (HX.auto && HX.auto.stateChanged) HX.auto.stateChanged(op.trackId, control, prevState);
        HX.toast('Engine refused: ' + e.message, 3600, { subtle: true });
        return false;
      })
      .finally(() => {
        if (pendingAutoRelease.get(rk) === p) pendingAutoRelease.delete(rk);
      });
    pendingAutoRelease.set(rk, p);
    return p;
  };
  HX.askHeld = function (op) { return HX.releaseHeld(op); };

  /* ── drag-to-edit binding shared by headers, mixer and devices ──
     getOp() → op; opts: min, max, sens (units/px), toPos/fromPos (drag in another space), reset, label */
  HX.bindDrag = function (el, getOp, opts) {
    let before, cur, op;
    HX.dragY(el, () => {
      op = getOp();
      before = HX.getVal(op); cur = opts.toPos ? opts.toPos(before) : before;
      document.body.style.cursor = 'ns-resize'; HX.dragging = true;
    }, (dy, fine) => {
      if (!dy) return;
      if (HX.autoHeld(op)) HX.releaseHeld(op);            // disable automation for this track's control on first move
      const sens = (opts.sens || 1) * (fine ? 0.1 : 1);
      cur = HX.clamp(cur + dy * sens, opts.toPos ? 0 : opts.min, opts.toPos ? 1 : opts.max);
      let v = opts.fromPos ? opts.fromPos(cur) : cur;
      if (opts.step) v = Math.round(v / opts.step) * opts.step;
      HX.live(op, v);
    }, () => {
      document.body.style.cursor = ''; HX.dragging = false;
      const after = HX.getVal(op);
      if (after !== before) HX.commit(opts.label ? opts.label(op, after) : (HX.track(op.trackId).name + ' ' + op.param), [Object.assign({}, op, { before, after })]);
    });
    if (opts.reset !== undefined) el.addEventListener('dblclick', () => { const o = getOp(); HX.edit(o, opts.reset, (opts.label ? opts.label(o, opts.reset) : 'reset')); });
  };
})();
