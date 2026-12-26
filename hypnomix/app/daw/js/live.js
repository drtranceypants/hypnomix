/* Hypnomix · the live link to the engine: real meters and transport, the mixer's state read back,
   the device chain's real plug-ins, track colours, order and removal.

   The meter stream first: the engine's WebSocket (relayed by the app at /api/daw/meters, the page's token) pushes
   every route's meters, the master's loudness, the playhead and the Hypnomix devices' readings about 20 times a
   second, with no request per frame. Without it (an engine that has none, or it drops), one poll loop: meters_get (it
   also carries the transport's sample and rolling), about 15 Hz while playing and 2 Hz when stopped, one request in
   flight at a time. A light refresh (tracks_list + track_get_info per route +
   session_get_info) every few seconds picks up changes made elsewhere (the Assistant, another client), and every
   change made here is read back from the engine a moment later. Nothing here ever blocks a frame: the frame
   loop only draws what the last replies said. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, T = HX.T, h = HX.h;
  const plugName = (n) => (HX.plugName ? HX.plugName(n) : String(n));   // our plug-ins read "HypnoMix …" (util.js)

  const L = (HX.liveEngine = {
    on: false,            // connected and running
    metersLive: false,    // meters_get answers: the meters are real
    meta: null,           // /api/daw/meta: time signature + colours from the saved session file
    plugins: null,        // plugin_list_available
    rateHz: 0,
  });
  const PLAY_MS = 25, STOP_MS = 120, HIDDEN_MS = 2000, REFRESH_MS = 3000, DEV_PLAY_MS = 1000, DEV_STOP_MS = 3000;
  let trackById = new Map();
  let trackMapSess = null;
  function rebuildTrackMap() {
    trackById = new Map();
    trackMapSess = S.session;
    if (!S.session) return;
    for (const t of HX.allTracks()) {
      if (t && t.id != null) trackById.set(t.id, t);
    }
  }
  function fastTrack(id) {
    if (trackMapSess !== S.session) rebuildTrackMap();
    return trackById.get(id) || HX.track(id);
  }
  HX.on('session', rebuildTrackMap);
  HX.on('session-light', rebuildTrackMap);
  const AUTO_PER_TICK = 4; // automation states read per refresh round (the selected track always)
  const SLICE = 16;       // tracks read per refresh round (the selected one always): a session of 200 tracks is read over about 40 s, not every 3 s

  /* tools/call without the log line (the poll runs 15 times a second) */
  /* L.replyMs: how long the engine takes to answer a read, smoothed: a slow machine is asked less at once */
  async function quiet(name, args) {
    const asked = performance.now();
    let r;
    try { r = await HX.mcp.rpc('tools/call', { name, arguments: args || {} }); }
    finally { const took = performance.now() - asked; L.replyMs = L.replyMs ? L.replyMs * 0.8 + took * 0.2 : took; }
    if (r && r.isError) throw new Error((r.content && r.content[0] && r.content[0].text) || 'tool error');
    if (r && r.structuredContent !== undefined) return r.structuredContent;
    const txt = r && r.content && r.content[0] && r.content[0].text;
    try { return JSON.parse(txt); } catch (e) { return txt; }
  }
  L.quiet = quiet;

  /* ── 1. the poll: meters + transport ── */
  const DOWN_STATES = new Set(['starting', 'stopped', 'failed', 'crashed', 'exited']);
  const LOST_FAILS = 3;
  const REOPEN_MAX_MS = 180000;
  /* a poll that timed out while a change or a slow tool is still out, or just after the engine answered something
     else: the engine is busy (one control thread), not gone */
  const engineBusy = () => (HX.mcp.busy > 0) || (HX.mcp.lastReplyAt > 0 && performance.now() - HX.mcp.lastReplyAt < 1500);
  let gen = 0, timer = null, inFlight = false, soon = false, fails = 0, lost = false, pauseTries = 0, deferredInit = false, liveDeferred = false, hydratedGen = 0, ensureRms = true, lastTick = 0, ticks = [];
  let refreshGen = 0, devGen = 0;
  function scheduleRefresh(delay) {
    clearTimeout(refreshTimer);
    if (!L.on) return;
    const rg = ++refreshGen;
    refreshTimer = setTimeout(() => refreshLoop(rg), delay);
  }
  function scheduleDev(delay) {
    clearTimeout(devTimer);
    if (!L.on) return;
    const dg = ++devGen;
    devTimer = setTimeout(() => devLoop(dg), delay);
  }
  function isOffline() {
    return typeof navigator !== 'undefined' && navigator.onLine === false;
  }
  function isEngineStarting() {
    return !!(HX.mcp._starting || (HX.engineState && HX.engineState.state === 'starting'));
  }
  /* the page is reopening the engine on purpose (Time Travel, a snapshot, Review). Bounded: a caller that never clears
     the flag must not stop the meters for good. */
  let reopenSince = 0;
  function isReopening() {
    if (!HX.reopening) { reopenSince = 0; return false; }
    if (!reopenSince) reopenSince = performance.now();
    return performance.now() - reopenSince < REOPEN_MAX_MS;
  }
  function isPollPaused() {
    const reopening = isReopening();
    return isOffline() || !!(reopening || HX.mcp._starting || (HX.engineState && DOWN_STATES.has(HX.engineState.state)));
  }
  /* how long a paused poll rests: a reopen ends at a moment nobody announces, so it is looked at twice a second (no request goes out) */
  function pauseDelay() {
    return isReopening() ? 500 : Math.min(15000, 1000 * Math.pow(2, Math.min(pauseTries++, 4)));
  }
  function emitLive() {
    if (isEngineStarting()) {
      if (L.on) liveDeferred = true;
      return;
    }
    liveDeferred = false;
    if (L.on && HX.mcp.connected && hydratedGen === gen) return;
    if (L.on && HX.mcp.connected) hydratedGen = gen;
    HX.emit('live');
  }
  function runDeferredInit() {
    if (!deferredInit || !L.on || isPollPaused()) return;
    deferredInit = false;
    setTimeout(readAllAuto, 0);
    loadMeta(); L.plugsReady = L.plugsReady || loadPlugins(); readLoop(); readTransportState(); L.readExport();
    if (!ST.ws) L.openStream();
  }
  function stopCore(notify) {
    const wasOn = L.on;
    L.on = false; gen++; refreshGen++; devGen++; inFlight = false; hydratedGen = 0; fails = 0; lost = false; deferredInit = false; liveDeferred = false; pauseTries = 0; T.trim = 0; T.speed = 1; clearTimeout(timer); clearTimeout(refreshTimer); clearTimeout(devTimer);
    closeStream(); L.master = null; showLoudness(null);
    L.metersLive = false; L.plugins = null; L.plugsReady = null; restoreMockBrowser();
    clearTimeout(expTimer); if (L.exporting) { L.exporting = null; HX.emit('exporting', null); }
    HX.allTracks().forEach((t) => { t._mt = null; });
    if (notify && wasOn) {
      if (!HX.mcp.connected) HX.emit('live');
      else if (!isEngineStarting()) HX.emit('live');
    }
  }
  L.start = function () {
    stopCore(false);
    L.on = true; gen++; fails = 0; lost = false; pauseTries = 0; ensureRms = true; T.speed = 1; clk.s = null;
    L.metersLive = HX.mcp.has('meters_get');
    ST.tries = 0;
    if (isPollPaused()) {
      deferredInit = true;
    } else {
      deferredInit = false;
      setTimeout(readAllAuto, 0);
      loadMeta(); L.plugsReady = L.plugsReady || loadPlugins(); readLoop(); readTransportState(); L.readExport();
      L.openStream();
    }
    tick(gen);
    scheduleRefresh(isPollPaused() ? 5000 : REFRESH_MS);
    scheduleDev(isPollPaused() ? 5000 : DEV_STOP_MS);
    emitLive();
  };
  L.stop = function () {
    stopCore(true);
  };
  /* poll again now (after play / stop / locate), without ever having two requests out */
  L.kick = function () {
    if (!L.on || isPollPaused()) return;
    if (inFlight) { soon = true; return; }
    clearTimeout(timer); tick(gen);
  };
  async function tick(g) {
    if (g !== gen || !HX.mcp.connected) return;
    if (isPollPaused()) {
      clearTimeout(timer);
      timer = setTimeout(() => tick(g), pauseDelay());
      return;
    }
    pauseTries = 0;
    if (deferredInit) runDeferredInit();
    if (liveDeferred && HX.mcp.connected) emitLive();
    const t0 = performance.now();
    if (streamFresh()) {          // the stream carries meters and the playhead: only look now and then that it still does
      if (fails > 0 || lost) {
        fails = 0;
        if (!isEngineStarting()) { lost = false; HX.emit('engine', 'ok'); }
      }
      clearTimeout(timer);
      timer = setTimeout(() => tick(g), 500);
      return;
    }
    inFlight = true; soon = false;
    let late = false;
    try {
      if (L.metersLive) {
        const r = await quiet('meters_get', ensureRms ? { ensure_rms: true } : {});
        if (g !== gen) return;
        if (!r || typeof r !== 'object') throw new Error('meters_get: the reply is not an object');
        ensureRms = false;
        applyMeters(r);
        applyTransport(r.rolling, r.sample, performance.now() - t0);
        HX.emit('meter-frame', Object.assign({ type: 'meters' }, r));
      } else {
        const s = await quiet('transport_get_state');
        if (g !== gen) return;
        if (!s || typeof s !== 'object') throw new Error('transport_get_state: the reply is not an object');
        applyTransport(s.rolling, s.sample, performance.now() - t0);
        if (HX.batchd) HX.batchd.applyTransportState(s);
      }
      if ((lost || fails >= LOST_FAILS) && !isEngineStarting()) { lost = false; HX.emit('engine', 'ok'); }
      fails = 0;
    } catch (e) {
      if (g !== gen) return;
      if (/meters/.test(e.message) && /not found|unknown/i.test(e.message)) { L.metersLive = false; }
      if (HX.mcp._importing || isPollPaused()) {
        /* an import, restart or offline window holds the engine: the poll waits, it is not lost */
      } else if (/^timed out/.test(String(e && e.message)) && engineBusy()) {
        late = true;   // busy behind a bounce, a freeze or a long edit: asked again in a second, never "stopped answering"
      } else {
        fails++;
        if (!lost && fails >= LOST_FAILS && !streamFresh()) {
          lost = true;
          HX.emit('engine', 'lost');
          if (HX.freezeTransport) HX.freezeTransport();
          HX.toast('The engine stopped answering. Still trying…', 4000);
        }
      }
    } finally { if (g === gen) inFlight = false; }
    if (g !== gen) return;
    const now = performance.now();
    ticks.push(now); while (ticks.length && now - ticks[0] > 2000) ticks.shift();
    L.rateHz = ticks.length / 2;
    const routeCount = (S.session && Array.isArray(S.session.tracks)) ? S.session.tracks.length : 0;
    const playCadence = routeCount >= 48 ? 100 : routeCount >= 24 ? 66 : PLAY_MS;
    const stopCadence = routeCount >= 24 ? 500 : STOP_MS;
    let every = isPollPaused() ? pauseDelay() : document.hidden ? HIDDEN_MS : (fails || late) ? 1000 : T.playing ? playCadence : stopCadence;   // a hidden tab asks rarely; large sessions pace HTTP polls to prevent audio/WebKit CPU spikes
    if (streamOpen()) every = Math.max(every, 500);
    clearTimeout(timer);
    /* the engine answers on one thread: when an answer takes longer than the poll's period, the next poll used to
       leave at once, back to back, and edits waited behind a wall of polls. It now rests as long as the answer took. */
    const took = now - t0;
    timer = setTimeout(() => tick(g), soon ? 0 : Math.max(every - took, Math.min(took, 1000), 0));
  }

  /* ── 1b. the meter stream ── */
  const ST = (L.stream = { ws: null, live: false, frames: 0, last: 0, hello: null, layout: null, tries: 0, times: [] });
  let stTimer = null, loudT = 0, expAskedAt = 0;
  const streamFresh = () => ST.live && performance.now() - ST.last < 2500;
  const streamOpen = () => !!(ST.ws && ST.ws.readyState === 1 && ST.live);
  L.openStream = function () {
    clearTimeout(stTimer);
    if (!L.on || !HX.api.inApp || HX.mcp.endpoint !== '/mcp' || typeof WebSocket !== 'function') return;
    if (ST.ws) return;
    if (isPollPaused()) {
      ST.tries++;
      stTimer = setTimeout(L.openStream, Math.min(30000, 1000 * Math.pow(2, Math.min(ST.tries, 5))));
      return;
    }
    let ws;
    try { ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/api/daw/meters'); }
    catch (e) { return; }
    const g = gen;
    ST.ws = ws;
    ws.onmessage = (ev) => {
      if (g !== gen || ST.ws !== ws) return;
      let m; try { m = JSON.parse(ev.data); } catch (e) { return; }
      onStream(m);
    };
    ws.onclose = () => {
      if (ST.ws !== ws) return;
      ST.ws = null;
      const was = ST.live; ST.live = false;
      if (was) { L.metersLive = HX.mcp.has('meters_get'); L.master = null; showLoudness(null); L.kick(); }   // back to the poll at once; the loudness readout goes (it only comes with the stream), no 'live' burst on fallback
      if (L.on && g === gen) { ST.tries++; stTimer = setTimeout(L.openStream, Math.min(30000, 1000 * Math.pow(2, Math.min(ST.tries, 5)))); }
    };
  };
  function closeStream() {
    clearTimeout(stTimer);
    const w = ST.ws; ST.ws = null; ST.live = false; ST.layout = null;
    if (w) { try { w.close(); } catch (e) {} }
  }
  function writeStreamChans(t, rt) {
    const pk = rt.peakDb, rm = rt.rmsDb;
    const p0 = pk && pk[0] != null && isFinite(pk[0]) ? pk[0] : -120;
    const p1 = pk && pk[1] != null ? (isFinite(pk[1]) ? pk[1] : -120) : p0;
    const r0 = rm && rm[0] != null && isFinite(rm[0]) ? rm[0] : -120;
    const r1 = rm && rm[1] != null ? (isFinite(rm[1]) ? rm[1] : -120) : r0;
    const dst = t._mt;
    if (dst) {
      dst.l = p0; dst.r = p1; dst.rl = r0; dst.rr = r1; dst.max = p0 > p1 ? p0 : p1;
    } else {
      t._mt = { l: p0, r: p1, rl: r0, rr: r1, max: p0 > p1 ? p0 : p1 };
    }
  }
  function writeLoudOf(dst, rt) {
    if (dst) {
      dst.m = rt.momentaryLufs; dst.s = rt.shortTermLufs; dst.i = rt.integratedLufs;
      dst.tp = rt.truePeakDb; dst.tpMax = rt.maxTruePeakDb; dst.corr = rt.correlation; dst.bands = rt.bandsDb;
      return dst;
    }
    return { m: rt.momentaryLufs, s: rt.shortTermLufs, i: rt.integratedLufs, tp: rt.truePeakDb, tpMax: rt.maxTruePeakDb, corr: rt.correlation, bands: rt.bandsDb };
  }
  const _streamSeen = new Set();
  /* the Hypnomix devices' readings (Probe, Main): the stream sends a device's values when they change */
  function applyStreamDevices(t, rt) {
    if (!t || !rt.devices) return;
    const devs = t.devices;
    if (!devs || !devs.length) return;
    const sdevs = rt.devices;
    for (let si = 0; si < sdevs.length; si++) {
      const sd = sdevs[si];
      let di = -1;
      for (let j = 0; j < devs.length; j++) {
        if (devs[j].real && devs[j].index === sd.pluginIndex) { di = j; break; }
      }
      const d = di >= 0 ? devs[di] : null;
      if (!d || !d.outs || !d.outs.length || !sd.values) continue;
      let changed = false;
      const outs = d.outs;
      const vals = sd.values;
      for (let oi = 0; oi < outs.length; oi++) {
        const o = outs[oi];
        const v = vals[o.realIndex];
        if (v !== undefined && v !== o.v) { o.v = v; changed = true; }
      }
      if (changed) HX.emit('device-outs', { trackId: t.id, di });
    }
  }
  function onStream(m) {
    if (m.type === 'hello') { ST.hello = m; return; }
    if (m.type === 'layout') { ST.layout = m; return; }
    if (m.type !== 'meters') return;
    if (isPollPaused()) return;
    const now = performance.now();
    if (!ST.live) {
      ST.live = true; ST.tries = 0; L.metersLive = true;
      if (hydratedGen !== gen) emitLive();
      else if (!lost && fails === 0 && !isEngineStarting()) HX.emit('engine', 'ok');
    }
    ST.frames++; ST.last = now;
    ST.times.push(now); while (ST.times.length && now - ST.times[0] > 2000) ST.times.shift();
    L.rateHz = ST.times.length / 2;
    const routes = m.routes || [];
    _streamSeen.clear();
    for (let i = 0; i < routes.length; i++) {
      const rt = routes[i];
      const t = fastTrack(rt.id);
      if (!t) continue;
      _streamSeen.add(t);
      writeStreamChans(t, rt);
      t._loud = writeLoudOf(t._loud, rt);
      applyStreamDevices(t, rt);
    }
    if (S.session) {
      const trs = S.session.tracks || [];
      for (let i = 0; i < trs.length; i++) { if (!_streamSeen.has(trs[i])) trs[i]._mt = null; }
      const rets = S.session.returns || [];
      for (let i = 0; i < rets.length; i++) { if (!_streamSeen.has(rets[i])) rets[i]._mt = null; }
    }
    if (m.master) {
      const t = fastTrack(m.master.id) || (S.session && S.session.master);   // a frame can arrive before the session is read
      if (t) { writeStreamChans(t, m.master); t._loud = writeLoudOf(t._loud, m.master); applyStreamDevices(t, m.master); }
      L.master = writeLoudOf(L.master, m.master);
    }
    /* the frame left the engine timeMs ago (same computer, same clock): count that as half a round trip */
    const age = Math.max(0, Math.min(200, Date.now() - (m.timeMs || Date.now())));
    if (m.exporting && !L.exporting && now - expAskedAt > 1000) { expAskedAt = now; L.readExport(); }   /* at most once a second, not on every frame */
    applyTransport(m.rolling, m.sample, 2 * age);
    HX.emit('meter-frame', m);
    if (now - loudT > 200) { loudT = now; if (!(typeof document !== 'undefined' && document.hidden)) showLoudness(L.master); }
  }
  /* the master's loudness (only with the stream): one number in the transport bar (short-term LUFS); momentary LUFS,
     true peak and correlation in the status bar, so the top bar stays narrow at every width (no width rule hides it) */
  let _loudDom = null;
  function showLoudness(x) {
    if (!HX.$) return;
    if (!_loudDom || (_loudDom.el && _loudDom.el.isConnected === false)) {
      const el = HX.$('#loudField');
      if (!el) return;
      _loudDom = { el, st: HX.$('#loudStatus'), m: HX.$('#loudM'), s: HX.$('#loudS'), tp: HX.$('#loudTP'), c: HX.$('#loudC') };
    }
    const { el, st, m, s, tp, c } = _loudDom;
    if (!el) return;
    if (st && st.hidden !== !x) st.hidden = !x;
    if (!x) { if (!el.hidden) el.hidden = true; return; }
    if (el.hidden) el.hidden = false;
    const fm = x.m == null || !isFinite(x.m) || x.m <= -120 ? '–' : x.m.toFixed(1);
    const fs = x.s == null || !isFinite(x.s) || x.s <= -120 ? '–' : x.s.toFixed(1);
    const ft = x.tp == null || !isFinite(x.tp) || x.tp <= -120 ? '–' : x.tp.toFixed(1);
    const fc = x.corr == null || !isFinite(x.corr) || x.corr <= -120 ? '–' : x.corr.toFixed(2);
    if (m && m.textContent !== fm) m.textContent = fm;
    if (s && s.textContent !== fs) s.textContent = fs;
    if (tp && tp.textContent !== ft) tp.textContent = ft;
    if (c && c.textContent !== fc) c.textContent = fc;
  }

  /* the playhead: the engine's sample, corrected for half the round trip, re-anchors the local clock;
     small drift is slewed (no visible jumps), big jumps (a locate, a loop) snap */
  T.graceUntil = 0;
  const clk = { s: null, t: 0 };
  function applyTransport(rolling, sample, rttMs) {
    if (sample == null) return;
    /* an export freewheels the engine (rolling, far faster than real time): that is not playback, so the view
       stays stopped where it was until the export is done */
    if (L.exporting) {
      if (T.playing) { T.stopBeat = HX.pos(); T.playing = false; T.trim = 0; clk.s = null; HX.emit('transport'); }
      return;
    }
    const now = performance.now();
    const sr = S.session.sampleRate || 48000;
    let beat = HX.secToBeats(sample / sr);
    if ((now < T.graceUntil || now < (HX._locatingUntil || 0)) && rolling !== T.playing) return; // a play/stop/locate we just sent is still on its way
    if (rolling) beat += HX.secToBeats(rttMs / 2000);
    if (rolling !== T.playing) {
      T.playing = rolling;
      T.trim = 0; clk.s = null;
      if (rolling) { T.anchorBeat = beat; T.anchorT = now; }
      else { T.stopBeat = beat; if (L.on) scheduleRefresh(450); }
      HX.emit('transport');
      return;
    }
    if (rolling) {
      /* a gentle phase-locked clock: never steps backwards; it runs up to 8 % fast or slow for a moment
         to close the gap over about half a second, and ignores gaps under 5 ms (the reply's own jitter) */
      /* the engine's clock may not run at exactly wall-clock speed (a dummy or busy backend): learn its rate */
      const mid = now - rttMs / 2;
      if (clk.s != null && mid - clk.t > 250) {
        const r = (sample - clk.s) / sr / ((mid - clk.t) / 1000);
        if (r > 0.3 && r < 2) T.speed = HX.clamp(T.speed + (r - T.speed) * 0.25, 0.3, 2);
        clk.s = sample; clk.t = mid;
      } else if (clk.s == null) { clk.s = sample; clk.t = mid; }
      const cur = HX.pos(), d = beat - cur;
      if (Math.abs(d) > 0.5) { T.anchorBeat = beat; T.anchorT = now; T.trim = 0; clk.s = null; HX.emit('transport'); return; }
      T.anchorBeat = cur; T.anchorT = now;
      const bps = S.session.tempo / 60;
      T.trim = Math.abs(d) < 0.01 * bps ? 0 : HX.clamp(d / (0.5 * bps), -0.08, 0.08);
    } else if (now >= T.graceUntil && now >= (HX._locatingUntil || 0) && Math.abs(T.stopBeat - beat) > 1e-4) {
      T.stopBeat = beat; T.anchorBeat = beat; HX.emit('transport');
    }
  }

  /* targets from the last reply; the frame loop eases the bars toward them */
  function chans(rt) {
    const c = rt.channels || [];
    const v = (x) => (x == null || !isFinite(x) ? -120 : x);
    const a = c[0] || rt, b = c[1] || c[0] || rt;
    return { l: v(a.peakDb), r: v(b.peakDb), rl: a.rmsDb == null ? null : v(a.rmsDb), rr: b.rmsDb == null ? null : v(b.rmsDb), max: v(rt.maxPeakDb) };
  }
  function applyMeters(r) {
    if (!r) return;
    const routes = r.routes || [];
    for (let i = 0; i < routes.length; i++) {
      const rt = routes[i];
      const t = fastTrack(rt.id);
      if (t) t._mt = chans(rt);
    }
    if (r.master && S.session.master) {
      const m = fastTrack(r.master.id) || S.session.master;
      m._mt = chans(r.master);
    }
  }
  /* instant attack, ultra-snappy release (16 ms time constant — avoids double-smoothing the engine's own falloff) */
  L.frameMeters = function (dt, now) {
    const sess = S.session;
    if (!sess) return;
    const stalled = ST.live && now - ST.last > 350;
    const k = Math.min(1, dt / 0.016);
    const stepTrack = (t) => {
      if (!t || !t.meter) return;
      const m = t.meter, x = stalled ? null : t._mt;
      const tl = x ? x.l : -120, tr = x ? x.r : -120;
      m.l = tl > m.l ? tl : m.l + (tl - m.l) * k;
      m.r = tr > m.r ? tr : m.r + (tr - m.r) * k;
      if (x && x.rl != null) {
        m.rmsL = m.rmsL == null || x.rl > m.rmsL ? x.rl : m.rmsL + (x.rl - m.rmsL) * k;
        m.rmsR = m.rmsR == null || x.rr > m.rmsR ? x.rr : m.rmsR + (x.rr - m.rmsR) * k;
      } else { m.rmsL = m.rmsR = null; }
      const pk = m.l > m.r ? m.l : m.r;
      if (pk >= m.pk) { m.pk = pk; m.pkT = now; } else if (now - m.pkT > 1400) m.pk = Math.max(pk, m.pk - 24 * dt);
      if (m.pkL == null || m.l >= m.pkL) { m.pkL = m.l; m.pkLT = now; } else if (now - m.pkLT > 1400) m.pkL = Math.max(m.l, m.pkL - 24 * dt);
      if (m.pkR == null || m.r >= m.pkR) { m.pkR = m.r; m.pkRT = now; } else if (now - m.pkRT > 1400) m.pkR = Math.max(m.r, m.pkR - 24 * dt);
      if (x && (x.l > -0.001 || x.r > -0.001)) { m.clip = true; m.clipT = now; }
    };
    const trs = sess.tracks || [];
    for (let i = 0; i < trs.length; i++) stepTrack(trs[i]);
    const rets = sess.returns || [];
    for (let i = 0; i < rets.length; i++) stepTrack(rets[i]);
    if (sess.master) stepTrack(sess.master);
  };

  /* ── 2. reading the engine's state back ── */
  const touched = new Map(); // trackId → time of the last local edit (the refresh leaves it alone for a moment)
  L.touch = (id) => touched.set(id, performance.now());
  const fresh = (id) => performance.now() - (touched.get(id) || 0) < 1500;

  function dbOf(f) { return f && f.db != null && isFinite(f.db) ? Math.max(-193, f.db) : -193; }
  /* apply one track_get_info; returns true when the track's structure (sends, plug-ins) changed */
  function applyInfo(t, ti, force, asked) {
    if (!t || !ti) return false;
    const emit = (param, key) => HX.emit('param', { trackId: t.id, param, key });
    let structural = false;
    if (ti.name && ti.name !== t.name) { t.name = ti.name; structural = true; }
    const stale = asked != null && (touched.get(t.id) || 0) > asked;   // asked before the last change made here: the reply says the old state
    if (!stale && (force || !fresh(t.id))) {
      const db = dbOf(ti.fader);
      if (Math.abs(db - t.faderDb) > 0.05) { t.faderDb = Math.round(db * 100) / 100; emit('fader'); }
      if (ti.pan && ti.pan.position != null) { const p = 1 - 2 * ti.pan.position; if (Math.abs(p - t.pan) > 0.005) { t.pan = Math.round(p * 1000) / 1000; emit('pan'); } }
      if (!!ti.mute !== !!t.mute) { t.mute = !!ti.mute; emit('mute'); }
      if (!!ti.solo !== !!t.solo) { t.solo = !!ti.solo; emit('solo'); }
      if (ti.recEnabled != null && !!ti.recEnabled !== !!t.arm) { t.arm = !!ti.recEnabled; emit('arm'); }
      const sends = (ti.sends || [])
        .map((s) => ({ index: s.index, name: s.targetRouteName || s.name, rawName: s.name || '', targetRouteName: s.targetRouteName || '', db: dbOf({ db: s.db }), postFader: s.postFader !== false }))
        .filter((s) => !(HX.isInternalSidechainSend && HX.isInternalSidechainSend(s, S.session && S.session.returns)));
      if (sends.length !== t.sends.length || sends.some((s, i) => s.index !== t.sends[i].index || s.name !== t.sends[i].name)) { t.sends = sends; structural = true; }
      else sends.forEach((s, i) => {
        if (Math.abs(s.db - t.sends[i].db) > 0.05) { t.sends[i].db = s.db; emit('send', s.index); }
        if (s.postFader !== (t.sends[i].postFader !== false)) { t.sends[i].postFader = s.postFader; emit('sendPos', s.index); }
      });
    }
    const pl = ti.plugins || [];
    const realDevs = t.devices.filter((d) => d.real);
    const appDevs = t.devices.filter((d) => d.appSide);
    const same = pl.length === realDevs.length && pl.every((p, i) => realDevs[i].index === p.index && realDevs[i].name === (p.displayName || p.name));
    if (!same) { t.devices = pl.map(devFrom).concat(appDevs); dropDevUndo(t); structural = true; HX.emit('devices', t.id); HX.emit('history'); }
    else pl.forEach((p, i) => { if (!!p.enabled !== !!realDevs[i].on && !stale && (force || !fresh(t.id))) { realDevs[i].on = !!p.enabled; emit('devOn', i); } });
    return structural;
  }
  /* device indices moved (here or in another client): undo steps that point into this chain by position would
     now hit another plug-in, so drop them */
  function dropDevUndo(t) {
    const hit = (e) => Array.isArray(e.ops) && e.ops.some((o) => o.trackId === t.id && /^dev/.test(o.param));
    if (!S.history.some(hit) && !S.future.some(hit)) return;
    S.history = S.history.map((e) => (Array.isArray(e.ops) ? Object.assign(e, { ops: e.ops.filter((o) => !(o.trackId === t.id && /^dev/.test(o.param))) }) : e)).filter((e) => !Array.isArray(e.ops) || e.ops.length);
    S.future = [];
  }
  const devFrom = (p) => ({ id: 'p' + p.index + ':' + (p.displayName || p.name), name: p.displayName || p.name, kind: 'plugin', on: !!p.enabled, params: [], outs: [], real: true, index: p.index, post: !!p.postFader });

  /* ── automation states: which controls follow their automation (store.js refuses a hand move on those) ── */
  L.readAuto = async function (t) {
    if (!t || !t.real || !HX.mcp.tools.includes('automation_list')) return;
    const r = await quiet('automation_list', { track_id: t.id });
    const st = {};
    ((r && r.controls) || []).forEach((c) => { if (!String(c.control).startsWith('plugin:')) st[c.control] = c.state || 'manual'; });
    if (HX.track(t.id) === t) HX.setAuto(t.id, st);
  };
  /* every track once, after a session is read (in the background: the view does not wait for it) */
  let autoPass = false, autoAgain = false;   // one pass at a time; a request while one runs queues one follow-up
  async function readAllAuto() {
    if (autoPass) { autoAgain = true; return; }
    autoPass = true;
    const g = gen;
    try {
      const tracks = HX.allTracks() || [];
      const workers = Math.min(tracks.length, ((typeof T !== 'undefined' && T && T.playing) || L.replyMs > 150) ? 1 : 4);   // a slow engine is asked one at a time: four at once only queue behind each other
      if (workers <= 1) {
        for (const t of tracks) { if (g !== gen || !L.on) return; try { await L.readAuto(t); } catch (e) {} }
      } else {
        let idx = 0;
        const worker = async () => {
          while (idx < tracks.length) {
            if (g !== gen || !L.on) return;
            const t = tracks[idx++];
            try { await L.readAuto(t); } catch (e) {}
          }
        };
        await Promise.all(Array.from({ length: workers }, worker));
      }
    }
    finally { autoPass = false; if (autoAgain && g === gen && L.on) { autoAgain = false; setTimeout(readAllAuto, 0); } else autoAgain = false; }
  }
  HX.on('session', () => { if (L.on && HX.mcp.connected) setTimeout(readAllAuto, 0); });
  /* the engine answered a fader write without an error: did it take the value? If not (its automation plays, or
     anything else that holds it), the reason, and the states are read again so the control is drawn held. */
  /* An effect's round on/off button. The engine's plugin_set_enabled switches the plug-in's processing on or off, but a
     plug-in that has its own Enable switch (the engine's own effects all do) is only on when that switch is on as
     well: with the switch at 0 (set from the Enable control in its panel, or saved that way) the call answers
     "enabled: false" and the button could turn the effect off but never on. Then the plug-in's own switch is set
     too, and the engine is asked again what is true. */
  const isEnableSwitch = (q) => q && q.isControl && q.isInput && !q.isOutput && /^enabled?$/i.test(String(q.label || '').trim()) && q.lower === 0 && q.upper === 1;
  L.isEnableSwitch = isEnableSwitch;
  async function deviceNotTaken(op, r) {
    if (!r || typeof r.enabled !== 'boolean' || r.enabled === !!op.after) return '';
    const t = HX.track(op.trackId), d = t && t.devices[op.key];
    if (!d || !d.real) return '';
    try {
      const desc = await quiet('plugin_get_description', { id: t.id, pluginIndex: d.index });
      const sw = ((desc && desc.parameters) || []).find(isEnableSwitch);
      if (sw) {
        await HX.mcp.call('plugin_set_parameter_by_index_value', { id: t.id, pluginIndex: d.index, parameterIndex: sw.index, value: op.after ? 1 : 0 });
        const ti = await quiet('track_get_info', { id: t.id });
        const now = ((ti && ti.plugins) || []).find((p) => p.index === d.index);
        if (now && !!now.enabled === !!op.after) { readDevice(t, d, 0); return ''; }   // its Enable control in the panel shows it too
      }
    } catch (e) { HX.log('err', 'on/off of ' + d.name + ' · ' + e.message); }
    return d.name + ' stayed ' + (op.after ? 'off' : 'on') + ': the engine did not take the change';
  }
  L.notTaken = async function (op, r) {
    if (op.param === 'devOn') return deviceNotTaken(op, r);
    if (op.param !== 'fader' || !r || typeof r.db !== 'number' || !isFinite(r.db)) return '';
    if (Math.abs(Math.max(-193, r.db) - Math.max(-193, op.after)) <= 0.06) return '';
    /* the answer is not the request but not the old value either: the engine clamped it (its range ends at +6 dB), so it did move: keep that value */
    if (typeof op.before === 'number' && Math.abs(Math.max(-193, r.db) - Math.max(-193, op.before)) > 0.06) { op.after = r.db; HX.setLocal(op, r.db); return ''; }
    const t = HX.track(op.trackId);
    try { await L.readAuto(t); } catch (e) {}
    return HX.heldReason(op) || ((t ? t.name : 'The track') + ' volume stayed at ' + HX.fmtDb(r.db) + ' dB: the engine did not take the change');
  };

  /* one track, right after a change made here (debounced per track) */
  const rb = new Map();
  L.readBack = function (trackId, delay) {
    if (!L.on || !trackId || trackId === '*') return;
    clearTimeout(rb.get(trackId));
    rb.set(trackId, setTimeout(async () => {
      rb.delete(trackId);
      if (!L.on || isPollPaused()) return;
      const t = HX.track(trackId); if (!t || !t.real) return;
      const asked = performance.now();
      try { if (applyInfo(t, await quiet('track_get_info', { id: trackId }), true, asked)) HX.emit('session-light'); } catch (e) {}
    }, delay == null ? 250 : delay));
  };
  L.afterChange = function (ops) {
    if (!L.on) return;
    const ids = new Set(ops.map((o) => o.trackId));
    ids.forEach((id) => L.readBack(id));
    ops.filter((o) => o.param === 'devParam').forEach((o) => { const t = HX.track(o.trackId); const d = t && t.devices[o.key[0]]; if (d && d.real) readDevice(t, d, 300); });
  };

  /* the light refresh: other clients, the Assistant */
  let refreshTimer = null, refreshing = false;
  async function refreshLoop(rg) {
    if (!L.on || rg !== refreshGen) return;
    if (!document.hidden && !isPollPaused() && !(T.playing && !T.rec && streamFresh())) {   // nobody is looking, engine is starting/paused, or streaming playback is running: don't hammer main-thread AU XPC
      await L.refresh().catch(() => {});
      if (L.on && rg === refreshGen && !L.exporting) await L.readExport();
    }
    if (L.on && rg === refreshGen) {
      clearTimeout(refreshTimer);
      const routeCount = (S.session && Array.isArray(S.session.tracks)) ? S.session.tracks.length : 0;
      const playMult = routeCount >= 24 ? 6 : 3;
      refreshTimer = setTimeout(() => refreshLoop(rg), isPollPaused() ? 5000 : T.playing ? REFRESH_MS * playMult : REFRESH_MS);
    }
  }
  /* the tab is shown again: look at once, not up to 3 s later */
  document.addEventListener('visibilitychange', () => { if (!document.hidden && L.on && !isPollPaused()) scheduleRefresh(50); });
  /* up to SLICE of a list, round and round (cursor kept per list name); `always` ids are in every round */
  const cursors = {};
  function slice(name, list, always) {
    if (list.length <= SLICE) return list;
    const at = (cursors[name] || 0) % list.length;
    cursors[name] = at + SLICE;
    const out = [];
    for (let i = 0; i < SLICE; i++) out.push(list[(at + i) % list.length]);
    const a = list.find((x) => x.id === always);
    if (a && !out.includes(a)) out.push(a);
    return out;
  }
  /* AUTO_PER_TICK routes per round, going round every route over the rounds, and the selected track in each round */
  let autoAt = 0;
  function autoSlice(list, always) {
    if (!list.length) return list;
    const n = Math.min(AUTO_PER_TICK, list.length), out = [];
    for (let i = 0; i < n; i++) out.push(list[(autoAt + i) % list.length]);
    autoAt = (autoAt + n) % list.length;
    const a = list.find((x) => x.id === always);
    if (a && !out.includes(a)) out.push(a);
    return out;
  }
  L.refresh = async function () {
    if (refreshing || !HX.mcp.connected || HX.dragging || isPollPaused()) return;
    refreshing = true;
    const g = gen;
    try {
      const tl = await quiet('tracks_list', { includeHidden: false });
      if (g !== gen) return;
      const routes = (tl && tl.tracks) || [];
      const have = new Set(HX.allTracks().filter((t) => t.real).map((t) => t.id));
      const now = new Set(routes.map((r) => r.id));
      if (routes.length !== have.size || routes.some((r) => !have.has(r.id))) {
        /* a track was added or removed elsewhere: read the session again */
        /* (tracks that are only new leave the undo list as it is) */
        await ([...have].every((id) => now.has(id)) && HX.reloadKeepingHistory ? HX.reloadKeepingHistory() : HX.loadFromEngine());
        HX.log('mcp', 'the engine\'s track list changed: the session was read again');
        return;
      }
      let structural = applyOrder(routes);
      for (const r of slice('info', routes, S.ui.trackId)) {
        if (g !== gen) return;
        const t = HX.track(r.id); if (!t) continue;
        const asked = performance.now();
        if (applyInfo(t, await quiet('track_get_info', { id: r.id }), false, asked)) structural = true;
      }
      if (!T.playing) {
        for (const r of autoSlice(routes, S.ui.trackId)) {   // a state changed elsewhere (the Assistant, a command)
          if (g !== gen) return;
          try { await L.readAuto(HX.track(r.id)); } catch (e) {}
        }
      }
      const info = await quiet('session_get_info');
      if (g !== gen) return;   // another session was opened while this was asked: its tempo is not this one's
      if (info && info.tempoBpm && HX.grid && !HX.grid.knows(info.tempoBpm)) await HX.tempo.changedElsewhere(info.tempoBpm);
      if (g !== gen) return;
      if (structural) HX.emit('session-light');
      if (g === gen) await L.refreshRegionsCheap(g);
    } finally { refreshing = false; }
  };
  /* regions changed by another client (the Assistant, a Hypnomix window, a script), cheaply: one track_get_regions
     a track (where they are, how long, muted), and the track read again only when that differs from the view; then
     region_get_info for a few regions each time round (REGION_INFO_PER_TICK, in turn), so a fade or a gain set
     elsewhere shows up within a few refreshes without asking for every region every 3 seconds */
  const REGION_INFO_PER_TICK = 6;
  let regionCursor = 0;
  const regionSig = (list) => list.map((g) => [g.regionId, g.startSample, g.lengthSamples, !!g.muted, g.warpEngine || '', !!g.followTempo].join(':')).join('|');
  const clipSig = (t) => t.clips.filter((c) => c.real).slice().sort((a, b) => a.pos - b.pos).map((c) => [c.id, c.pos, c.lenS, !!c.muted, c.warpEngine || '', !!c.followTempo].join(':')).join('|');
  L.refreshRegionsCheap = async function (g) {
    if (!HX.refreshRegions || HX.dragging || (HX.editBusy && HX.editBusy())) return;
    const changed = [];
    const withRegions = HX.allTracks().filter((t) => t.real && !t.isMaster && !t.isReturn && t.kind !== 'bus' && t.clips);
    const armed = withRegions.filter((t) => t.arm);   // a take is being recorded on these: always looked at
    for (const t of [...new Set([...slice('regions', withRegions, S.ui.trackId), ...armed])]) {
      if (g !== gen || HX.dragging) return;
      let rg; try { rg = await quiet('track_get_regions', { id: t.id }); } catch (e) { continue; }
      const list = ((rg && rg.regions) || [])
        .filter((x) => x && !x.hidden && !(HX.timeOps && HX.timeOps.isHoldingRegion && HX.timeOps.isHoldingRegion(x)))
        .sort((a, b) => a.startSample - b.startSample);
      if (regionSig(list) !== clipSig(t)) changed.push(t.id);
    }
    if (changed.length && g === gen) { await HX.refreshRegions(changed); HX.log('mcp', 'regions changed in the engine: read again (' + changed.length + ' track' + (changed.length > 1 ? 's' : '') + ')'); }
    const clips = HX.allTracks().flatMap((t) => (t.real && t.clips ? t.clips.filter((c) => c.real && !c.temp && c.kind === 'audio') : []));
    if (!clips.length || !HX.readRegionInfo) return;
    for (let i = 0; i < Math.min(REGION_INFO_PER_TICK, clips.length); i++) {
      if (g !== gen || HX.dragging) return;
      const c = clips[(regionCursor++) % clips.length];
      try { await HX.readRegionInfo(c); } catch (e) {}
    }
  };
  /* presentation order from tracks_list → the order of the session's tracks and returns */
  function applyOrder(routes) {
    const pos = new Map(routes.map((r) => [r.id, r.presentationOrder != null ? r.presentationOrder : r.trackNumber]));
    let changed = false;
    for (const arr of [S.session.tracks, S.session.returns]) {
      const before = arr.map((t) => t.id).join();
      arr.sort((a, b) => (pos.has(a.id) ? pos.get(a.id) : 1e9) - (pos.has(b.id) ? pos.get(b.id) : 1e9));
      if (arr.map((t) => t.id).join() !== before) changed = true;
    }
    if (changed) applyColours();
    return changed;
  }

  /* ── 3. ops this file adds to the store: track colour and track order ── */
  L.ref = function (op) {
    if (op.param === 'order') return [orderRef, 'v'];
    if (op.param === 'color') return [HX.track(op.trackId), 'color'];
    return null;
  };
  const orderRef = {
    get v() { return [...((S.session && S.session.tracks) || []), ...((S.session && S.session.returns) || [])].map((t) => t.id); },
    set v(ids) {
      const ix = new Map(ids.map((id, i) => [id, i]));
      const by = (a, b) => (ix.has(a.id) ? ix.get(a.id) : 1e9) - (ix.has(b.id) ? ix.get(b.id) : 1e9);
      S.session.tracks.sort(by); S.session.returns.sort(by);
      HX.emit('session-light'); if (HX.arrange) HX.arrange.dirty = true;
    },
  };
  /* returns undefined for ops it does not handle (the store sends those) */
  L.send = function (op, value) {
    if (op.param === 'plugChain') return L.sendPlugChain(op, value);
    if (op.param === 'clipColor') {       // the engine keeps no colour for a clip: it is kept in the song's folder
      if (HX.mcp.connected) { rememberColour('clip:' + op.key, value || null); keepClipColours(); }
      return undefined;
    }
    if (op.param === 'color') {
      if (!HX.mcp.connected) return HX.log('mock', 'track_set_color ' + JSON.stringify({ track_id: op.trackId, color: value }));
      const t = HX.track(op.trackId); if (!t || !t.real) return HX.log('err', 'track_set_color skipped: mock track');
      rememberColour(op.trackId, value);
      return HX.mcp.call('track_set_color', { track_id: op.trackId, color: value });
    }
    if (op.param === 'order') {
      const ids = value.filter((id) => { const t = HX.track(id); return t && t.real; });
      if (!HX.mcp.connected) return HX.log('mock', 'track_reorder ' + JSON.stringify({ order: value }));
      return HX.mcp.call('track_reorder', { order: ids }).then(async (r) => {
        /* read the order back */
        const tl = await quiet('tracks_list', { includeHidden: false });
        if (applyOrder((tl && tl.tracks) || [])) HX.emit('session-light');
        return r;
      });
    }
    return undefined;
  };
  HX.on('param', (op) => { if (op && op.param === 'color') { HX.emit('session-light'); if (HX.arrange) HX.arrange.dirty = true; } });

  /* colours: the saved file says what was saved; this page remembers what it set since (per session, this browser) */
  const colourKey = () => 'hx.colors:' + ((HX.engineState && HX.engineState.session) || S.session.name);
  function rememberColour(id, c) {
    try { const k = colourKey(); const m = JSON.parse(localStorage.getItem(k) || '{}'); m[id] = c; localStorage.setItem(k, JSON.stringify(m)); } catch (e) {}
  }
  L.rememberColour = rememberColour;
  /* a colour the person picked for this track (Group's bus colour follows its first track only when there is none) */
  L.rememberedColour = (id) => {
    try { return JSON.parse(localStorage.getItem(colourKey()) || '{}')[id] || null; } catch (e) { return null; }
  };
  /* the colours of clips are kept in the song's folder (/api/daw/clip-colors). What this browser remembers of them is
     what the folder does not have yet: an older version kept them only here. */
  let clipCols = { session: '', map: {} }, keeping = Promise.resolve();
  const waitingColours = (key) => {
    const w = {};
    try { const m = JSON.parse(localStorage.getItem(key) || '{}') || {}; for (const k in m) if (k.startsWith('clip:')) w[k.slice(5)] = m[k]; } catch (e) {}
    return w;
  };
  function keepClipColours() {
    const key = colourKey();
    keeping = keeping.then(async () => {
      const colors = waitingColours(key), session = clipCols.session;
      if (!Object.keys(colors).length || !HX.api.inApp || !session || key !== 'hx.colors:' + session) return;
      const r = await HX.api.post('/api/daw/clip-colors', { session, colors });
      if (session === clipCols.session) clipCols.map = r.clip_colors || {};
      const m = JSON.parse(localStorage.getItem(key) || '{}');
      for (const id in colors) if (m['clip:' + id] === colors[id]) delete m['clip:' + id];      // one picked meanwhile waits for its own turn
      localStorage.setItem(key, JSON.stringify(m));
    }).catch((e) => HX.log('err', 'clip colours · ' + ((e && e.message) || e)));
    return keeping;
  }
  L.keepClipColours = keepClipColours;
  /* the colours picked for clips, put on the clips of a track that was just read (regions.js). `gone`: the clips that are
     no longer there; the pieces of one that was cut have its colour */
  L.colourClips = (clips, gone) => {
    const key = colourKey(), m = Object.assign({}, key === 'hx.colors:' + clipCols.session ? clipCols.map : {}, waitingColours(key));
    let cut = false;
    for (const c of clips || []) {
      if (!c || c.color) continue;
      const from = c.id in m ? null : (gone || []).find((g) => g.color && g.kind === c.kind && c.pos >= g.pos && c.pos + c.lenS <= g.pos + g.lenS);
      if (from) { rememberColour('clip:' + c.id, from.color); cut = true; }
      const col = from ? from.color : m[c.id];
      if (col) { c.color = col; if (HX.arrange) HX.arrange.dirty = true; }
    }
    if (cut) keepClipColours();
  };
  function applyColours() {
    if (!S.session) return;
    const prev = new Map(HX.allTracks().map((t) => [t.id, t.color]));
    if (HX.applyRainbowTrackColors) HX.applyRainbowTrackColors(S.session);
    let set = {};
    try { const m = JSON.parse(localStorage.getItem(colourKey()) || '{}'); set = Object.assign(set, m); } catch (e) {}
    for (const id in set) { const t = HX.track(id); if (t && !t.isMaster && set[id]) t.color = set[id]; }
    for (const t of HX.allTracks()) L.colourClips(t.clips);        // clips read before the song's file was known
    const any = HX.allTracks().some((t) => prev.get(t.id) !== t.color);
    if (any) { HX.emit('session-light'); if (HX.arrange) HX.arrange.dirty = true; }
  }
  L.PALETTE = HX.RAINBOW_PALETTE || ['#e05a54', '#e07b53', '#de9b52', '#d2ba57', '#8cbe68', '#56b986', '#4fb3a9', '#56a6cf', '#6488dc', '#8578de', '#ab75da', '#cf72b2', '#9aa3ad', '#bdb6aa'];

  /* time signature (and colours) from the saved session file */
  async function loadMeta() {
    if (!HX.api.inApp) return;
    if (HX.engineState && !HX.engineState.session && !HX.engineState.new && HX.engineState.state === 'attached') {
      L.meta = null; showMeter(); return;
    }
    try {
      L.meta = await HX.api.post('/api/daw/meta', {});
      /* the saved file names the first meter: a song that starts on a pickup has its own at bar 2 (js/tempogrid.js) */
      clipCols = { session: L.meta.session ? String((HX.engineState && HX.engineState.session) || '') : '', map: L.meta.clip_colors || {} };
      keepClipColours();
      if (L.meta.midiFreeze && HX.restoreMidiFreezeMap) {
        HX.restoreMidiFreezeMap();
        HX.allTracks().filter((t) => t._midiFreeze).forEach((t) => HX.emit('param', { trackId: t.id, param: 'frozen', value: true }));
      }
      if (L.meta.meter) S.session.meter = (HX.grid && HX.grid.pickup() && HX.grid.songMeter()) || L.meta.meter;
      showMeter();
      applyColours();
    } catch (e) { L.meta = null; showMeter(); }
  }
  function showMeter() {
    const el = HX.$('#timeSig'); if (!el) return;
    const m = S.session.meter || [4, 4];
    el.textContent = m[0] + ' / ' + m[1];
    el.parentElement.dataset.info = 'Time signature' + (HX.mcp.connected ? (L.meta && L.meta.meter ? ' · from the saved session' : ' · the engine does not report it: 4 / 4 assumed') : '');
  }
  /* bars and beats in the session's meter (beats are quarter notes); js/tempogrid.js reads them from the tempo map */
  const bbt4 = HX.bbtStr;
  HX.bbtStr = function (beats) {
    const m = S.session && S.session.meter;
    if (HX.grid || !m || (m[0] === 4 && m[1] === 4)) return bbt4(beats);
    const q = 4 / m[1], bar = m[0] * q;
    return (Math.floor(beats / bar) + 1) + '. ' + (Math.floor((beats % bar) / q) + 1) + '. ' + (Math.floor(((beats % q) / q) * 4) + 1);
  };

  /* click and count-in state from transport_get_state */
  async function readTransportState() {
    try {
      const s = await quiet('transport_get_state');
      if (HX.batchd) HX.batchd.applyTransportState(s);
    } catch (e) {}
  }

  /* the loop range from the session's markers */
  L.readLoop = readLoop;
  async function readLoop() {
    try {
      const ml = await quiet('markers_list');
      const arr = Array.isArray(ml) ? ml : (ml && ml.markers) || [];
      const lp = arr.find((k) => k.isAutoLoop);
      if (lp && lp.endSample > lp.startSample) {
        const sr = S.session.sampleRate;
        S.session.loop.start = HX.secToBeats(lp.startSample / sr); S.session.loop.end = HX.secToBeats(lp.endSample / sr);
        L.loopSet = true; HX.emit('transport');
      } else {
        L.loopSet = false;
        /* no loop range in the session yet: the first four bars, not the demo song's bars 25 to 41 (which can lie
           past the end of a short song) */
        if (!S.session.loop.on) { S.session.loop.start = 0; S.session.loop.end = 4 * ((S.session.meter || [4, 4])[0] * 4 / (S.session.meter || [4, 4])[1]); HX.emit('transport'); }
      }
    } catch (e) {}
  }

  /* the markers after a tempo change (js/transport.js settle): each keeps its bar, so its place in time is another one */
  L.readMarkers = async function () {
    const at = S.session;
    if (!at) return;
    let ml; try { ml = await quiet('markers_list'); } catch (e) { return; }
    if (S.session !== at) return;
    const arr = Array.isArray(ml) ? ml : (ml && ml.markers) || [], had = new Map((at.locators || []).filter((l) => l.locationId != null).map((l) => [l.locationId, l]));
    HX.takeMarkers(at, arr);
    at.locators = at.locators.map((l) => (had.has(l.locationId) ? Object.assign(had.get(l.locationId), { beat: l.beat, name: l.name }) : l));
    const lp = arr.find((k) => k.isAutoLoop);
    if (lp && lp.endSample > lp.startSample) { at.loop.start = HX.secToBeats(lp.startSample / at.sampleRate); at.loop.end = HX.secToBeats(lp.endSample / at.sampleRate); }
    HX.emit('locators'); HX.emit('transport');
    if (HX.arrange) HX.arrange.dirty = true;
  };

  /* ── 3b. an export (Review's scan bounce, the Assistant, another client) holds the transport ──
     While session_export_mix runs, the engine refuses every transport_* tool but transport_get_state with -32003,
     so a bounce cannot be cut short. export_status (no job id: every job since the session opened) is read on the
     light refresh, every second while one runs, and at once when a transport call comes back -32003. While one
     runs, the transport buttons are disabled and say why. */
  L.exporting = null;                      // { jobId, progress } while an export runs
  let expTimer = null;
  function setExporting(x) {
    const was = L.exporting;
    L.exporting = x;
    if (x && !was && T.playing) { T.stopBeat = HX.pos(); T.playing = false; T.trim = 0; HX.emit('transport'); }
    if (!!was !== !!x || (x && was && Math.round(x.progress * 100) !== Math.round(was.progress * 100))) HX.emit('exporting', x);
    if (was && !x) { HX.toast('The export finished: the transport is free again', 2600); L.kick(); }
    clearTimeout(expTimer);
    if (x && L.on) expTimer = setTimeout(() => L.readExport(), 1000);
  }
  let expReading = false;
  L.readExport = async function () {
    if (!L.on || !HX.mcp.connected || !HX.mcp.has('export_status') || expReading || isPollPaused()) {
      /* a skipped read must not leave a finished export showing for good ("Exporting 0 %" with the buttons
         disabled): no engine means no export, so drop it quietly; otherwise look again in a second */
      if (L.exporting && !HX.mcp.connected) { L.exporting = null; clearTimeout(expTimer); HX.emit('exporting', null); }
      else if (L.exporting && !expReading) { clearTimeout(expTimer); expTimer = setTimeout(() => L.readExport(), 1000); }
      return;
    }
    expReading = true;
    try {
      const r = await quiet('export_status');
      const run = ((r && r.jobs) || []).find((j) => j.state === 'running');
      setExporting(run ? { jobId: run.jobId, progress: run.progress || 0 } : null);
    } catch (e) { if (L.exporting) { clearTimeout(expTimer); expTimer = setTimeout(() => L.readExport(), 1000); } }
    finally { expReading = false; }
  };
  /* a transport call's error: true when it was refused because an export runs (it is then said plainly) */
  HX.exportRefused = function (e) {
    if (!e || !/-32003/.test(e.message || '')) return false;
    const m = /\(([^)]*export[^)]*)\)/.exec(e.message);
    if (!L.exporting) setExporting({ jobId: m ? m[1] : '?', progress: 0 });
    HX.transportBusy();
    L.readExport();
    return true;
  };
  /* say why the transport does nothing (at most once every 2 s) */
  let busySaid = 0;
  HX.transportBusy = function () {
    if (performance.now() - busySaid < 2000) return;
    busySaid = performance.now();
    HX.toast('An export is running (' + Math.round(((L.exporting && L.exporting.progress) || 0) * 100) + ' %): play, stop, locate, loop and record wait until it finishes', 3600);
  };
  HX.exportBusy = () => !!(L.on && L.exporting);

  /* ── 4. transport commands with read-back ── */
  L.loop = async function (on, rangeOnly) {
    const sr = S.session.sampleRate, lp = S.session.loop;
    const stopGuard = !rangeOnly && !!on;
    const stopAt = T.lastStop;
    try {
      if (on) await HX.mcp.loopRange(HX.beatsToSec(lp.start) * sr, HX.beatsToSec(lp.end) * sr);
      if (rangeOnly) return;                 // stopped: the engine's loop switch would start playback (HX.toggleLoop)
      if (stopGuard && (!T.playing || T.lastStop !== stopAt)) return;   // stopped while loopRange was in flight
      /* the reply's playLoop is the state *before* the request (the engine applies it on its process thread),
         so it is not read back here: the button shows what was asked */
      await HX.mcp.loopToggle(on);
      T.graceUntil = performance.now() + 500;
      L.kick();
    } catch (e) { lp.on = !on; HX.emit('transport'); if (!HX.exportRefused(e)) HX.toast('Loop: ' + e.message, 3200); }
  };
  L.rec = async function (on) {
    try {
      const r = await HX.mcp.recEnable(on);
      if (r && r.recordEnabled != null && r.recordEnabled !== T.rec) { T.rec = r.recordEnabled; HX.emit('transport'); }
    } catch (e) { T.rec = !on; HX.emit('transport'); if (!HX.exportRefused(e)) HX.toast('Record: ' + e.message, 3200); }
  };

  /* ── 5. tracks: delete (with a confirmation) ── */
  /* a confirmation: Cancel has the focus (the safe answer), Enter and Space press the focused button only, Esc cancels
     (HX.dialog, js/util.js). Resolves true when the person chose the OK button. */
  /* o.safe: nothing is lost by it (Undo takes it back), so the button isn't red and Enter says yes */
  HX.confirm = function (title, body, okLabel, o) {
    const safe = !!(o && o.safe);
    return HX.dialog({ title, body, cancel: false, buttons: [{ label: 'Cancel', value: false, focus: !safe }, { label: okLabel || 'OK', value: true, kind: safe ? 'primary' : 'danger', focus: safe }] });
  };
  /* The undo list without a deleted track. Its clip edits stay steps of the engine's own undo list, on top of what was
     done before them, so they go along (o.gone) with the entry before: its undo goes past them, or it would take back
     the wrong step. A clip edit that other tracks have a part in is not such a step. */
  const stepsOf = (id) => new Set(S.history.flatMap((e) => (typeof e.undo === 'function' ? [] : e.ops || [])).filter((o) => o.trackId === id && HX.engineUndoOp && HX.engineUndoOp(o)));
  function withoutTrack(history, id, steps) {
    const out = [];
    let gone = [];
    for (let i = history.length - 1; i >= 0; i--) {
      const e = history[i];
      if (!Array.isArray(e.ops)) { out.push(e); continue; }
      if (!e.ops.length) { if (!e.anew && typeof e.undo === 'function') out.push(e); continue; }
      const ops = e.ops.filter((o) => {
        if (o.gone || o.trackId !== id) return true;
        if (!steps.has(o)) return false;
        const other = HX.engineOpTracks(o).find((x) => HX.track(x));
        if (!other) o.gone = true;
        else if (o.param === 'regionImport') o.trackId = other;
        return !other || o.trackId === other;
      });
      if (!ops.some((o) => !o.gone)) { gone = ops.concat(gone); continue; }
      e.ops = ops;
      if (typeof e.undo !== 'function') { e.ops = ops.concat(gone); gone = []; }
      out.push(e);
    }
    return out.reverse();
  }
  HX.deleteTrack = async function (t) {
    if (!t || t.isMaster) return;
    const real = HX.mcp.connected && t.real;
    /* a group's channel: removed on its own, its tracks would play nowhere. Ungroup sends them to the master (and can be undone) */
    const group = real && HX.groups && HX.groups.ofBus ? HX.groups.ofBus(t) : null;
    if (group) return HX.groups.ungroup(group);
    const yes = await HX.confirm('Delete “' + t.name + '”?', real
      ? 'The engine cannot undo this. The track, its plug-ins and sends go; its recordings stay in the session’s sound folder.'
      : 'This is the mock session: nothing leaves this page.', 'Delete track');
    if (!yes) return;
    let steps = new Set();
    try {
      if (real) {
        /* one after the other, and never while an edit, an undo or a remix is on its way: tracks removed at the same moment can crash the engine */
        await HX.serial(() => { steps = stepsOf(t.id); return HX.mcp.call('track_remove', { track_id: t.id, confirm: true }); });
        /* the delete went through: a check that cannot be read (a slow engine) is not "Not deleted", which left a
           track on the page that the engine no longer has */
        let tl = null;
        try { tl = await quiet('tracks_list', { includeHidden: false }); } catch (e) { HX.log('err', 'track list after the delete · ' + e.message); }
        if (tl && (tl.tracks || []).some((r) => r.id === t.id)) throw new Error('the engine still lists it');
      } else HX.log('mock', 'track_remove ' + JSON.stringify({ track_id: t.id, confirm: true }));
    } catch (e) { return HX.toast('Not deleted: ' + e.message, 3600); }
    const sess = S.session;
    sess.tracks = sess.tracks.filter((x) => x !== t); sess.returns = sess.returns.filter((x) => x !== t);
    /* steps on this track are gone with it. A step without ops (a group, a tempo) is not of this track and stays; a job of
       js/engine_job.js may have made it, so those go */
    S.history = withoutTrack(S.history, t.id, steps);
    S.future = [];
    if (S.ui.trackId === t.id) S.ui.trackId = (sess.tracks[0] || sess.master).id;
    if (HX.buildScenes) S.scenes = HX.buildScenes(sess);
    HX.emit('session-light'); HX.emit('history'); HX.emit('select'); HX.emit('launch');
    if (HX.arrange) HX.arrange.dirty = true;
    if (real) L.refresh().catch(() => {}); // sends to a deleted bus go with it: read the other strips now, not in 3 s
    HX.toast('Deleted ' + t.name);
  };

  /* ── 6. devices: real plug-ins ── */
  const F_ENUM = 1, F_INT = 2, F_LOG = 4, F_TOGGLE = 64;
  /* a control of the engine's description, with what the plug-in's own files declare about it (js: L.plugInfo, from
     POST /api/daw/plugins): unit, default, group, doc. Without that, a unit is only read from the engine's print
     format, or guessed from the label for a plug-in that declares nothing. */
  function metaOf(m, p) {
    if (!m || !m.params) return null;
    if (m.by === 'port') return m.params[String(p.controlId)] || null;
    const q = m.params[String(p.index)];
    return q && q.name === p.label ? q : null;         // by position: only when the script's name at that place matches
  }
  function paramFrom(p, m) {
    const q = { n: p.label, v: p.currentValue, min: p.lower, max: p.upper, unit: '', realIndex: p.index };
    if (p.flags & F_TOGGLE) q.toggle = true;
    if ((p.flags & F_LOG) && p.lower > 0 && p.upper > p.lower) q.log = true;
    if (p.flags & F_INT) q.step = 1;
    /* named values. A choice (the enumeration flag, or a whole-number control with a name for every value) is a
       menu; a range with a few named values ("Off" at 0) stays a knob over its whole range and shows the name there */
    const sp = (p.scalePoints || []).slice().sort((a, b) => a.value - b.value);
    const every = (p.flags & F_INT) && sp.length > 1 && sp.length === Math.round(p.upper - p.lower) + 1;
    if (sp.length > 1 && ((p.flags & F_ENUM) || every)) { q.points = sp; q.menu = true; }
    else if (sp.length) q.marks = sp;
    const mm = metaOf(m, p);
    const pf = /%[-+ 0#]*\d*(?:\.\d+)?[a-zA-Z]\s*(\S.*)$/.exec(p.printFmt || '');
    if (mm) {
      if (mm.unit) q.unit = mm.unit;
      if (typeof mm.def === 'number' && mm.def >= p.lower && mm.def <= p.upper) q.def = mm.def;
      if (mm.doc) q.doc = mm.doc;
      if (mm.group) q.group = mm.group;
    }
    if (!q.unit && pf) q.unit = pf[1].trim().replace(/%%/g, '%');
    if (!q.unit && !m) {
      const lbl = p.label.toLowerCase();
      if (/\b(gain|threshold|makeup|level|ceiling|output|input)\b/.test(lbl) && p.lower < 0) q.unit = 'dB';
      else if (/\bfreq|hz\b|cutoff/.test(lbl)) q.unit = 'Hz';
      else if (/attack|release|\bms\b|delay|time/.test(lbl)) q.unit = /\bs\)|\(s\b/.test(lbl) ? 's' : 'ms';
    }
    if (!q.unit && /\bratio\b/i.test(p.label) && p.lower >= 1) q.unit = ':1';
    if (q.unit === 'coef') q.unit = '';
    return q;
  }
  function outFrom(p) { return { n: p.label, v: p.currentValue, min: p.lower, max: p.upper, fmt: p.printFmt, realIndex: p.index }; }
  HX.loadDeviceParams = async function (track, dev) {
    if (!dev.real || dev.loaded || dev.loading) return;
    dev.loading = true;
    try {
      await (L.plugsReady || (L.plugsReady = loadPlugins()));               // units, defaults and presets come with the plug-in list
      const d = await quiet('plugin_get_description', { id: track.id, pluginIndex: dev.index });
      const ps = (d.parameters || []).filter((p) => p.isControl && !p.isHidden);
      const uid = d.plugin && d.plugin.uniqueId, m = (L.plugInfo && L.plugInfo.meta || {})[uid] || null;
      dev.uid = uid;
      dev.params = ps.filter((p) => p.isInput).map((p) => paramFrom(p, m));
      /* the plug-in's own presets, as [place in dev.params, value] pairs: a value for a control this panel does not
         have, or (by position) for a control whose name is not the script's, is left out */
      const at = new Map();
      ps.filter((p) => p.isInput).forEach((p, pi) => {
        if (m && m.by === 'port') at.set(String(p.controlId), pi);
        else if (m && m.names && m.names[p.index] === p.label) at.set(String(p.index), pi);
      });
      dev.presets = ((m && m.presets) || []).map((pr) => ({ name: pr.name, values: pr.values.filter((kv) => at.has(String(kv[0]))).map((kv) => [at.get(String(kv[0])), kv[1]]) })).filter((pr) => pr.values.length);
      dev.inline = !!(m && m.inline);
      /* readings: levels and loudness first; the Probe's raw sums are for the scan, not for people */
      const score = (p) => (/lufs|peak|rms|db/i.test(p.label) ? 0 : 1);
      dev.outs = ps.filter((p) => p.isOutput && !/^raw\b/i.test(p.label)).sort((a, b) => score(a) - score(b) || a.index - b.index).map((p) => Object.assign(outFrom(p), { unit: (metaOf(m, p) || {}).unit || '' }));
      dev.maker = d.plugin && d.plugin.maker;
      dev.loaded = true;
      HX.emit('devices');
    } catch (e) { HX.log('err', 'plugin_get_description ' + dev.name + ' · ' + e.message); }
    finally { dev.loading = false; }
  };
  /* re-read one device's values (after a change, or the periodic look at the shown track) */
  const rd = new Map();
  function readDevice(t, d, delay) {
    const k = t.id + '|' + d.index;
    clearTimeout(rd.get(k));
    rd.set(k, setTimeout(async () => {
      rd.delete(k);
      try {
        const desc = await quiet('plugin_get_description', { id: t.id, pluginIndex: d.index });
        applyDescription(t, d, desc);
      } catch (e) {}
    }, delay || 0));
  }
  function applyDescription(t, d, desc) {
    const ps = (desc.parameters || []).filter((p) => p.isControl && !p.isHidden);
    const byIx = new Map(ps.map((p) => [p.index, p]));
    const di = t.devices.indexOf(d); if (di < 0) return;
    d.params.forEach((q, pi) => {
      const p = byIx.get(q.realIndex);
      if (p && Math.abs(p.currentValue - q.v) > 1e-6 && !(fresh(t.id) && HX.dragging)) { q.v = p.currentValue; HX.emit('param', { trackId: t.id, param: 'devParam', key: [di, pi] }); }
    });
    let outs = false;
    (d.outs || []).forEach((o) => { const p = byIx.get(o.realIndex); if (p && p.currentValue !== o.v) { o.v = p.currentValue; outs = true; } });
    if (outs) HX.emit('device-outs', { trackId: t.id, di });
  }
  let devTimer = null;
  async function devLoop(dg) {
    if (!L.on || dg !== devGen) return;
    const t = HX.track(S.ui.trackId);
    if (t && t.real && S.ui.bottom === 'devices' && !HX.dragging && !document.hidden && !isPollPaused() && !(T.playing && streamFresh())) {
      for (const d of t.devices) {
        if (!d.loaded || !L.on || dg !== devGen || isPollPaused()) continue;
        if (HX.isExternalPlugin && HX.isExternalPlugin(d) && !d._showRawParams) continue;
        try { applyDescription(t, d, await quiet('plugin_get_description', { id: t.id, pluginIndex: d.index })); } catch (e) {}
      }
    }
    if (L.on && dg === devGen) {
      clearTimeout(devTimer);
      devTimer = setTimeout(() => devLoop(dg), isPollPaused() ? 5000 : DEV_STOP_MS);
    }
  }

  /* the device chain's structure: re-read it from the engine after an add, remove or move */
  async function rereadDevices(t) {
    const ti = await quiet('track_get_info', { id: t.id });
    const appDevs = (t.devices || []).filter((d) => d.appSide);
    t.devices = (ti.plugins || []).map(devFrom).concat(appDevs);
    dropDevUndo(t);
    HX.emit('devices', t.id); HX.emit('session-light'); HX.emit('history');
    return t.devices;
  }
  /* ── adding or removing a plug-in is ONE undo step of the view (the engine keeps no undo for a plug-in chain).
     The op is { trackId, param: 'plugChain', key, before, after } where a state is null (not in the chain) or
     { uniqueId, type, name, index, params: [[parameterIndex, value]] }. Going to null removes the plug-in at that
     index (only when it is still the same one); going to a state adds it back by its unique id AT that index and
     puts every parameter value back. Undo of an add removes the added one; undo of a remove re-adds it. */
  async function plugSpec(t, d) {
    const desc = await quiet('plugin_get_description', { id: t.id, pluginIndex: d.index });
    const pl = (desc && desc.plugin) || {};
    const known = (L.plugins || []).find((x) => x.uniqueId === pl.uniqueId && (x.name === pl.name || x.name === d.name))
      || (L.plugins || []).find((x) => x.uniqueId === pl.uniqueId);
    const type = known ? known.type : (pl.type || '');
    const params = (desc.parameters || []).filter((q) => q.isControl && q.isInput).map((q) => [q.index, q.currentValue]);
    return { uniqueId: pl.uniqueId, type, name: d.name, index: d.index, params };
  }
  async function plugPut(t, spec) {
    const args = { id: t.id, uniqueId: spec.uniqueId, type: spec.type, position: spec.index };
    if (!args.type) delete args.type;
    const r = await HX.mcp.call('plugin_add_by_unique_id', args);
    const ix = r && typeof r.pluginIndex === 'number' ? r.pluginIndex : spec.index;
    for (const [pi, v] of spec.params || []) {
      try { await HX.mcp.call('plugin_set_parameter_by_index_value', { id: t.id, pluginIndex: ix, parameterIndex: pi, value: v }); }
      catch (e) { HX.log('err', 'parameter ' + pi + ' of ' + spec.name + ' · ' + e.message); }
    }
    return ix;
  }
  async function plugTake(t, spec) {
    const ti = await quiet('track_get_info', { id: t.id });
    const here = (ti.plugins || []).find((x) => x.index === spec.index);
    if (!here || (here.displayName || here.name) !== spec.name) throw new Error('the plug-in chain of ' + t.name + ' changed since: ' + spec.name + ' is not at place ' + (spec.index + 1) + ' any more');
    await HX.mcp.call('plugin_remove', { id: t.id, pluginIndex: spec.index });
  }
  async function plugReread(t) {           // the chain after one of these: read again, without dropping this undo step
    const ti = await quiet('track_get_info', { id: t.id });
    const appDevs = (t.devices || []).filter((d) => d.appSide);
    t.devices = (ti.plugins || []).map(devFrom).concat(appDevs);
    HX.emit('devices', t.id); HX.emit('session-light');
  }
  HX.opHandlers = HX.opHandlers || {};
  HX.opHandlers.plugChain = { storeOwned: true, get: (op) => op.before, apply() {} };
  L.sendPlugChain = async function (op, value) {
    const t = HX.track(op.trackId);
    if (!t || !t.real) return HX.log('err', 'plug-in chain: not a track of the engine’s session');
    if (!HX.mcp.connected) return HX.log('mock', (value ? 'plugin_add_by_unique_id ' : 'plugin_remove ') + op.key);
    const other = value ? null : (op.before || op.after);
    try {
      if (value) { value.index = await plugPut(t, value); L.plugShift(t, value.index, 1, value); }
      else { await plugTake(t, other); L.plugShift(t, other.index, -1, other); }
    } catch (e) { HX.toast('Plug-in chain: ' + e.message, 4200); HX.log('err', 'plug-in chain · ' + e.message); throw e; }
    finally { await plugReread(t).catch(() => {}); }
  };
  /* the chain read again after a change the engine has ALREADY made: a read that fails (a slow engine) is tried once
     more and then left to the next refresh. It never turns a change that happened into "Not removed" with no undo step. */
  async function rereadAfter(t) {
    for (let i = 0; i < 2; i++) {
      try { return await rereadDevices(t); }
      catch (e) { if (i) { HX.log('err', 'plug-in chain of ' + t.name + ' not read again · ' + e.message); scheduleRefresh(0); } }
    }
    return null;
  }
  /* Master chain order: a limiter-like plug-in (or a meter/analyzer after it) belongs at the very end. */
  L.isLimiterLike = function (nm) {
    nm = String(nm || '');
    if (/\bde[-\s_]?limit/i.test(nm)) return false;
    return /\b(limiter|maximizer|finalizer|master_me|matmlimo|brickwall|hypnomaster)\b/i.test(nm) || (/^oz/i.test(nm) && /\b\d+\b/.test(nm));
  };
  L.isMeterLike = function (nm) {
    nm = String(nm || '');
    if (/delay|reverb|\beq\b|compress|chorus|flang|phaser|satur|distort|\bde[-\s_]?limit/i.test(nm)) return false;
    return /analy[sz]er|lufs|insight|hypnobalance/i.test(nm) || /(^|[^a-z])meter(?![a-z])/i.test(nm) || /[a-z]Meter(?![a-z])/.test(nm) || /\bspan\b/i.test(nm);
  };
  /* Index the newly added plug-in (at ix) should move to, or null. Only the trailing run of limiter/meter devices counts. */
  L.masterInsertTarget = function (devs, ix, name) {
    if (L.isLimiterLike(name) || L.isMeterLike(name) || /dither/i.test(String(name || ''))) return null;   /* a new dither stays last */
    const real = (devs || []).filter((d) => d && d.real && d.index !== ix).sort((x, y) => x.index - y.index);
    /* a dither or a utility/trim after the limiter belongs to the end too ([EQ, Limiter, Dither]); on its own it does not */
    const finisher = (nm) => /dither|utility|\btrim\b/i.test(String(nm || ''));
    let target = null;
    for (let i = real.length - 1; i >= 0; i--) {
      const nm = real[i].name;
      if (L.isLimiterLike(nm) || L.isMeterLike(nm)) target = real[i].index;
      else if (!finisher(nm)) break;
    }
    return target != null && target < ix ? target : null;
  };
  /* opts.viaAdd (the Browser's Plug-ins section): one plugin_add call, no fallback (a refusal stays a refusal).
     Resolves to true when the plug-in is on the track; what went wrong is said here. */
  L.addPlugin = async function (t, p, opts) {
    t = t || HX.track(S.ui.trackId);
    if (!t || !t.real) { HX.toast('Pick a track of the engine’s session first'); return false; }
    if (HX.editBlocked()) { HX.toast(HX.editBlocked(), 3600); return false; }
    try {
      let r;
      if (opts && opts.viaAdd) {
        const a = { id: t.id, pluginId: p.pluginId, uniqueId: p.uniqueId, type: p.type };
        Object.keys(a).forEach((k) => { if (a[k] == null || a[k] === '') delete a[k]; });
        r = await HX.mcp.call('plugin_add', a);
      } else {
        try { r = await HX.mcp.call('plugin_add_by_plugin_id', { id: t.id, pluginId: p.pluginId }); }
        catch (e) { r = await HX.mcp.call('plugin_add_by_unique_id', { id: t.id, uniqueId: p.uniqueId, type: p.type }); }
      }
      let devs = await rereadAfter(t);
      if (!devs) { HX.toast('Added ' + plugName(p.name) + ' to ' + t.name + '. The device list will catch up in a moment.', 3600); return true; }
      let ix = r && typeof r.pluginIndex === 'number' ? r.pluginIndex : (devs.filter((d) => d.name === p.name).pop() || {}).index;
      /* Keep Master's trailing limiter / mastering processor / meters & analyzers last */
      if (t.isMaster && ix != null) {
        const toIx = L.masterInsertTarget(devs, ix, p.name);
        if (toIx != null) {
          try {
            await HX.mcp.call('plugin_reorder', { id: t.id, fromIndex: ix, toIndex: toIx });
            ix = toIx;
            devs = (await rereadAfter(t)) || devs;
          } catch (_) {}
        }
      }
      const nd = devs.find((d) => d.index === ix);
      if (nd) {
        L.plugShift(t, ix, 1, null);
        let spec = { uniqueId: p.uniqueId, type: p.type, name: nd.name, index: ix, params: [] };
        try { spec = await plugSpec(t, nd); if (p.type) spec.type = p.type; if (!spec.uniqueId) spec.uniqueId = p.uniqueId; } catch (e) {}
        S.history.push({ label: 'Add ' + nd.name + ' to ' + t.name, ops: [{ trackId: t.id, param: 'plugChain', key: nd.name, before: null, after: spec }], source: 'you', t: Date.now() });
        S.future = [];
        HX.emit('history');
      }
      HX.toast(nd ? 'Added ' + plugName(p.name) + ' to ' + t.name : 'The engine did not add ' + plugName(p.name), 2600);
      S.ui.bottom = 'devices'; HX.emit('bottom');
      return !!nd;
    } catch (e) { HX.toast('Could not add ' + p.name + ': ' + e.message, 3600); return false; }
  };
  const addBody = L.addPlugin;
  L.addPlugin = (t, p, opts) => (HX.serial ? HX.serial(() => addBody(t, p, opts)) : addBody(t, p, opts));   // one step in the edit queue: an early ⌘Z finds its history entry
  L.removePlugin = async function (t, d) {
    if (!d.real) { t.devices = t.devices.filter((x) => x !== d); HX.emit('devices'); HX.emit('session-light'); HX.toast('Removed ' + d.name + ' (demo devices cannot be undone)'); return; }
    if (HX.editBlocked()) return HX.toast(HX.editBlocked(), 3600);
    try {
      let spec = null;
      try { spec = await plugSpec(t, d); } catch (e) { HX.log('err', 'plug-in ' + d.name + ' · ' + e.message); }
      await HX.mcp.call('plugin_remove', { id: t.id, pluginIndex: d.index });
      L.plugShift(t, d.index, -1, spec);
      await rereadAfter(t);
      if (spec && spec.uniqueId) {
        S.history.push({ label: 'Remove ' + d.name + ' from ' + t.name, ops: [{ trackId: t.id, param: 'plugChain', key: d.name, before: spec, after: null }], source: 'you', t: Date.now() });
        S.future = [];
        HX.emit('history');
      }
      HX.toast('Removed ' + d.name);
    } catch (e) { HX.toast('Not removed: ' + e.message, 3600); }
  };
  const removeBody = L.removePlugin;
  L.removePlugin = (t, d) => (HX.serial ? HX.serial(() => removeBody(t, d)) : removeBody(t, d));
  L.movePlugin = async function (t, from, to) {
    if (from === to) return;
    const d = t.devices[from];
    if (!d || !d.real) { const [x] = t.devices.splice(from, 1); t.devices.splice(to, 0, x); HX.emit('devices'); HX.emit('session-light'); return; }
    const fromIx = d.index, toIx = t.devices[to].index;
    try {
      await HX.mcp.call('plugin_reorder', { id: t.id, fromIndex: fromIx, toIndex: toIx });
      L.plugMoved(t, fromIx, toIx);
      await rereadAfter(t);
    } catch (e) { HX.toast('Not moved: ' + e.message, 3600); }
  };
  /* where the plug-in at place i is after the one at `from` went to `to` (the ones between move up or down by one) */
  L.movedIndex = (i, from, to) => (i === from ? to : from < i && i <= to ? i - 1 : to <= i && i < from ? i + 1 : i);
  /* a move is not an undo step, but the Add / Remove steps of this chain remember a place: they follow the move, so
     ⌘Z after a reorder still takes out the plug-in that was added (it would be refused as "not at place n any more") */
  const plugSpecs = (t, fn) => [...(S.history || []), ...(S.future || [])].forEach((e) => (e.ops || []).forEach((o) => {
    if (o.trackId !== t.id || o.param !== 'plugChain') return;
    [o.before, o.after].forEach((sp) => { if (sp && typeof sp.index === 'number') fn(sp); });
  }));
  L.plugMoved = (t, from, to) => plugSpecs(t, (sp) => { sp.index = L.movedIndex(sp.index, from, to); });
  /* the same when a plug-in went into the chain at place `at` (delta 1: the ones from there on are one further along)
     or came out of it (delta -1: the ones after it are one nearer). `keep` is the step's own plug-in: its place stays */
  L.plugShift = function (t, at, delta, keep) {
    plugSpecs(t, (sp) => {
      if (sp === keep || (keep && sp.name === keep.name && sp.index === at)) return;
      if (delta > 0 ? sp.index >= at : sp.index > at) sp.index += delta;
    });
  };

  /* ── 7. the browser's plug-in lists from the engine ── */
  let mockItems = null, mockCounts = null;
  const MOCK_ONLY = ['proj', 'user', 'other'];
  const NATIVE_INST_RE = /^(?:HypnoMix\s+)?(?:HypnoBass|Simpler|Sampler)$/i;
  const NATIVE_AFX_RE = /^(?:HypnoMix\s+)?(?:HypnoMaster|HypnoChannel|HypnoVocal|HypnoBalance|The Hypnotizer|HypnoJam)$/i;
  const isHxNativeInst = (p) => NATIVE_INST_RE.test(String((p && p.name) || '').trim());
  const isHxNativeAfx = (p) => NATIVE_AFX_RE.test(String((p && p.name) || '').trim());
  const isHxNative = (p) => isHxNativeInst(p) || isHxNativeAfx(p);
  const isHx = (p) => /^HypnoMix\b/i.test((p && p.name) || '') || /hypnomix/i.test((p && (p.creator || p.maker)) || '') || isHxNative(p);
  const itemName = (x) => (typeof x === 'string' ? x : (x && x.name) || '');
  function mergeBuiltin(builtins, engineNames) {
    const base = Array.isArray(builtins) ? builtins.slice() : [];
    const seen = new Set(base.map((x) => itemName(x).toLowerCase()));
    (engineNames || []).forEach((n) => {
      const key = String(n || '').toLowerCase();
      if (key && !seen.has(key)) { seen.add(key); base.push(n); }
    });
    return base;
  }
  async function loadPlugins() {
    try {
      const r = await quiet('plugin_list_available', {});
      const raw = ((r && r.plugins) || []).filter((p) => !p.hidden && p.status !== 'hidden' && p.status !== 'concealed');
      /* Deduplicate plugins installed in multiple formats (e.g. both VST3 and AU of the same plug-in):
         keep one clean entry per (name, instrument/effect), preferring working LV2 > VST3 > AU. */
      const fmtRank = (p) => {
        const bad = p.status === 'failed' || p.status === 'blocklisted' ? 10 : 0;
        const t = String(p.typeLabel || p.type || '').toLowerCase();
        if (t.includes('lv2')) return bad + 0;
        if (t.includes('vst3')) return bad + 1;
        if (t.includes('au')) return bad + 2;
        return bad + 3;
      };
      const bestByKey = new Map();
      for (const p of raw) {
        const key = String(p.name || '').trim().toLowerCase() + '|' + (p.isInstrument ? 'i' : 'e');
        const prev = bestByKey.get(key);
        if (!prev || fmtRank(p) < fmtRank(prev)) bestByKey.set(key, p);
      }
      const all = Array.from(bestByKey.values());
      /* what each one is, in 1 to 3 words, and what its own files declare (units, defaults, groups, presets) */
      try { L.plugInfo = HX.api.inApp ? await HX.api.post('/api/daw/plugins', {}) : null; } catch (e) { L.plugInfo = null; HX.log('err', 'plug-in descriptions · ' + e.message); }
      const what = (L.plugInfo && L.plugInfo.what) || {};
      all.forEach((p) => {
        const w = what[p.pluginId] || {};
        p.what = w.what || '';
        p.mpe = w.mpe || '';
        if (w.description) p.description = w.description;
        if (w.category) p.nativeCategory = w.category;
        if (Array.isArray(w.tags)) p.tags = w.tags;
      });
      L.plugins = all;
      const B = HX.BROWSER;
      if (!mockItems) { mockItems = Object.assign({}, B.items); mockCounts = [...(B.cats || []), ...(B.places || [])].map((c) => c.n); }
      /* project/user/other-app places are populated from disk, never from mock placeholders */
      MOCK_ONLY.forEach((k) => { B.items[k] = []; });
      const name = (p) => p.name;
      const fx = all.filter((p) => (p.isEffect && !p.isInstrument && !isHx(p)) || isHxNativeAfx(p)).map(name).sort();
      const inst = all.filter((p) => p.isInstrument || isHxNativeInst(p)).map(name).sort();
      const hx = all.filter((p) => isHx(p) && !p.isInstrument && !isHxNativeInst(p)).map(name).sort();   // HypnoMix's instruments (HypnoBass, Simpler, Sampler) are listed under Instruments
      B.items.afx = mergeBuiltin(mockItems.afx, fx);
      if (HX.midiFx && Array.isArray(HX.midiFx.CATALOG)) {
        B.items.mfx = HX.midiFx.CATALOG.map((d) => ({ name: d.name, midiFxType: d.type, cat: 'MIDI FX', type: 'Built-in', sub: 'MIDI FX' }));
      }
      B.items.plug = all.filter((p) => !isHx(p) || isHxNative(p)).map((p) => p.name + ' (' + (p.typeLabel || p.type) + ')').sort();
      B.items.hx = [...hx, 'Scan session…', 'Vocal level check'];
      B.items.inst = mergeBuiltin(mockItems.inst, inst);
      [...(B.cats || []), ...(B.places || [])].forEach((c) => { if (B.items[c.id]) c.n = B.items[c.id].length; });
      if (HX.sounds) HX.sounds.fill();          // the app's real Sounds, Drums, Clips, Samples and places (js/browser.js)
      HX.emit('browser');
    } catch (e) { HX.log('err', 'plugin_list_available · ' + e.message); }
  }
  async function refreshPlugins() {
    L.plugsReady = null;
    L.plugins = null;
    const req = loadPlugins();
    L.plugsReady = req;
    await req;
    HX.emit('plugins-refreshed', L.plugins || []);
    return L.plugins || [];
  }
  L.refreshPlugins = refreshPlugins;
  if (HX.live && (typeof HX.live === 'function' || typeof HX.live === 'object')) {
    HX.live.refreshPlugins = refreshPlugins;
  } else {
    HX.live = { refreshPlugins };
  }
  function restoreMockBrowser() {
    if (!mockItems) return;
    Object.assign(HX.BROWSER.items, mockItems);
    [...(HX.BROWSER.cats || []), ...(HX.BROWSER.places || [])].forEach((c, i) => (c.n = mockCounts[i]));
    mockItems = null;
    if (HX.sounds) HX.sounds.fill();            // the places stay the app's own
    HX.emit('browser');
  }
  L.pluginByName = function (n) {
    if (!L.plugins) return null;
    const bare = String(n).replace(/ \((LV2|Lua|VST3?|AU|LADSPA|CLAP|[^()]*)\)$/, '');
    return L.plugins.find((p) => p.name === n) || L.plugins.find((p) => p.name + ' (' + (p.typeLabel || p.type) + ')' === n) || L.plugins.find((p) => p.name === bare);
  };
  /* what a plug-in is, in 1 to 3 words ("room reverb"), by the name the browser or a device shows; '' when unknown */
  L.whatFor = function (n) { const p = L.pluginByName(n); return (p && p.what) || ''; };
  /* plain-English description and tags for native HypnoMix plug-ins; '' / [] when unknown */
  L.descFor = function (n) { const p = L.pluginByName(n); return (p && p.description) || ''; };
  L.tagsFor = function (n) { const p = L.pluginByName(n); return (p && Array.isArray(p.tags) && p.tags) || []; };
  /* short MPE note for the engine's built-in instruments; '' for every other plug-in */
  L.mpeFor = function (n) { const p = L.pluginByName(n); return (p && p.mpe) || ''; };
  /* a preset of the plug-in (or its declared defaults) as ONE undo step: every value goes to the engine */
  L.applyValues = function (t, d, values, label) {
    const di = t.devices.indexOf(d); if (di < 0) return;
    if (HX.editBlocked && HX.editBlocked()) return HX.toast(HX.editBlocked(), 3600);
    const ops = [];
    values.forEach(([pi, v]) => {
      const p = d.params[pi]; if (!p) return;
      const val = HX.clamp(v, p.min, p.max);
      const op = Object.assign({ trackId: t.id, param: 'devParam', key: [di, pi], realIndex: p.realIndex }, d.real ? { pluginIndex: d.index } : null);
      const before = HX.getVal(op);
      if (Math.abs(before - val) < 1e-9) return;
      HX.live(op, val);
      ops.push(Object.assign({}, op, { before, after: val }));
    });
    if (ops.length) HX.commit(label, ops);
    return ops.length;
  };
  /* the browser's double-click: true when it was a real plug-in (added to the selected track) */
  L.browserActivate = function (cat, it) {
    if (!HX.mcp.connected || !L.plugins) return false;
    const aliases = { 'The Entrancer': 'HypnoMix Entrancer', 'HypnoMix Tempo Follower': 'Tempo Follower' };
    const p = L.pluginByName(it.name) || (aliases[it.name] && L.pluginByName(aliases[it.name]));
    if (!p) return false;
    L.addPlugin(HX.track(S.ui.trackId), p);
    return true;
  };

  /* ── wiring ── */
  const disc = HX.mcp.disconnect;
  HX.mcp.disconnect = function () { disc.apply(HX.mcp, arguments); if (L.on) L.stop(); };
  function resumeLive() {
    if (!L.on || isPollPaused()) return;
    pauseTries = 0;
    ST.tries = 0;
    if (deferredInit) runDeferredInit();
    if (liveDeferred && HX.mcp.connected) emitLive();
    if (!ST.ws) L.openStream();
    L.kick();
  }
  /* the engine is about to be restarted on purpose: the meter stream is closed from this side first (HX.reopening keeps
     it closed), and L.resume starts everything again at once when HX.reopening is cleared */
  L.holdStream = function () {
    reopenSince = 0; closeStream();
    if (!L.on) return;
    L.metersLive = HX.mcp.has('meters_get'); L.master = null; showLoudness(null);
  };
  L.resume = resumeLive;
  HX.on('engine-app', () => {
    if (isPollPaused()) {
      if (isEngineStarting() && ST.ws) closeStream();
      return;
    }
    resumeLive();
  });
  if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
    window.addEventListener('online', resumeLive);
    window.addEventListener('offline', () => { clearTimeout(stTimer); });
  }
  HX.on('session', () => { if (L.on && HX.mcp.connected) { applyColours(); if (S.session.meter == null && L.meta && L.meta.meter) S.session.meter = L.meta.meter; showMeter(); readLoop(); } else showMeter(); });
  HX.on('live', showMeter);
})();
