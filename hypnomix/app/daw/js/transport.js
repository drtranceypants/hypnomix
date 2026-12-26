/* Hypnomix · transport clock, the single rAF loop, meters (simulated on the mock session).
   The playhead is interpolated locally every frame; when connected, live.js polls the engine (meters_get carries
   the transport's sample) and re-anchors the local clock to it. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S;

  /* batchd.js loads first and keeps click/count-in state on HX.T: extend that object, never replace it, or the toolbar,
     the engine and Settings would each read a different count-in */
  const T = (HX.T = Object.assign(HX.T || {}, { playing: false, rec: false, metro: false, punchIn: false, punchOut: false, anchorBeat: 0, anchorT: 0, stopBeat: 0, lastStop: 0, graceUntil: 0, trim: 0, speed: 1 }));
  /* after a command, the engine's next replies may still show the old state for a moment; never shorten an existing longer grace window */
  const bumpGrace = (ms) => { T.graceUntil = Math.max(T.graceUntil || 0, performance.now() + ms); };
  const sent = () => { bumpGrace(600); if (HX.liveEngine) HX.liveEngine.kick(); };

  /* ── Multi-tab leader election (BroadcastChannel + localStorage heartbeat lock) ──
     Exactly one tab owns Session->Arrangement capture and the past-end transport stop policy;
     followers never write regions or call transport_stop at song end. */
  const LEADER_KEY = 'hx_daw_leader_v1';
  const LEADER_HB_MS = 1000;
  const LEADER_TTL_MS = 3500;
  const tabId = 'tab-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 8);
  let isLeaderFlag = true;
  let lsWritable = true;
  let myClaimTs = 0;
  let seenLeaderTs = 0;
  let leaderChan = null;
  function hasLS() {
    try { return typeof localStorage !== 'undefined' && localStorage && typeof localStorage.getItem === 'function'; }
    catch (_) { return false; }
  }
  function readLeaderLock() {
    if (!hasLS()) return null;
    try {
      const raw = localStorage.getItem(LEADER_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch (_) { return null; }
  }
  function writeLeaderLock(ts) {
    if (!hasLS()) return false;
    try { localStorage.setItem(LEADER_KEY, JSON.stringify({ id: tabId, ts })); return true; }
    catch (_) { return false; }
  }
  function setLeaderState(next) {
    const prev = isLeaderFlag;
    isLeaderFlag = !!next;
    if (prev !== isLeaderFlag) HX.emit('tab-leader', isLeaderFlag);
  }
  function postLeaderMsg(msg) {
    if (!leaderChan) return;
    try { leaderChan.postMessage(Object.assign({ id: tabId, ts: Date.now() }, msg)); } catch (_) {}
  }
  function claimLeader(force) {
    const now = Date.now();
    const claimTs = force ? Math.max(now, seenLeaderTs + 1) : Math.max(now, seenLeaderTs);
    if (!hasLS() || !lsWritable) {
      myClaimTs = claimTs;
      seenLeaderTs = Math.max(seenLeaderTs, claimTs);
      setLeaderState(true);
      postLeaderMsg({ type: 'leader', ts: claimTs });
      return true;
    }
    const cur = readLeaderLock();
    const expired = !cur || !cur.id || (now - (cur.ts || 0) > LEADER_TTL_MS);
    if (force || expired || cur.id === tabId) {
      const wrote = writeLeaderLock(now);
      const check = wrote ? readLeaderLock() : null;
      if (!wrote || !check) {
        /* localStorage threw (e.g. QuotaExceededError / SecurityError) or refused persistence:
           fall back to single-tab leader + BroadcastChannel coordination, never demote the only tab. */
        lsWritable = false;
        myClaimTs = claimTs;
        seenLeaderTs = Math.max(seenLeaderTs, claimTs);
        setLeaderState(true);
        postLeaderMsg({ type: 'leader', ts: claimTs });
        return true;
      }
      const won = check.id === tabId;
      if (won) {
        myClaimTs = claimTs;
        seenLeaderTs = Math.max(seenLeaderTs, claimTs);
      }
      setLeaderState(won);
      if (won) postLeaderMsg({ type: 'leader', ts: claimTs });
      return won;
    }
    setLeaderState(false);
    return false;
  }
  function leaderHeartbeat() {
    if (!hasLS() || !lsWritable) return;
    const now = Date.now();
    const cur = readLeaderLock();
    if (isLeaderFlag) {
      if (cur && cur.id && cur.id !== tabId && (now - (cur.ts || 0) <= LEADER_TTL_MS)) {
        setLeaderState(false);
      } else if (!writeLeaderLock(now)) {
        lsWritable = false;
      }
    } else if (!cur || !cur.id || (now - (cur.ts || 0) > LEADER_TTL_MS)) {
      claimLeader(false);
    }
  }
  function resignLeader() {
    const was = isLeaderFlag;
    if (was) HX.emit('tab-before-resign');
    setLeaderState(false);
    if (hasLS() && lsWritable) {
      const cur = readLeaderLock();
      if (cur && cur.id === tabId) {
        try { localStorage.removeItem(LEADER_KEY); } catch (_) {}
      }
    }
    if (was) postLeaderMsg({ type: 'resign' });
  }
  if (typeof BroadcastChannel === 'function') {
    try {
      leaderChan = new BroadcastChannel('hx-daw-leader');
      if (typeof leaderChan.unref === 'function') leaderChan.unref();
      leaderChan.onmessage = (ev) => {
        const msg = ev && ev.data;
        if (!msg || msg.id === tabId) return;
        if (msg.type === 'leader') {
          const msgTs = typeof msg.ts === 'number' ? msg.ts : 0;
          if (msgTs > seenLeaderTs) seenLeaderTs = msgTs;
          if (hasLS() && lsWritable) {
            const cur = readLeaderLock();
            if (cur && cur.id === tabId) return;
            setLeaderState(false);
          } else if (!isLeaderFlag || msgTs > myClaimTs || (msgTs === myClaimTs && String(msg.id) > tabId)) {
            setLeaderState(false);
          } else if (!msg.confirm) {
            postLeaderMsg({ type: 'leader', ts: myClaimTs, confirm: true });
          }
        }
        else if (msg.type === 'resign') claimLeader(false);
        else if (msg.type === 'bta-sync') HX.emit('bta-sync', msg);
        else if (msg.type === 'session-rec-sync') HX.emit('session-rec-sync', msg);
      };
    } catch (_) { leaderChan = null; }
  }
  if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
    window.addEventListener('storage', (ev) => {
      if (!ev || ev.key !== LEADER_KEY) return;
      leaderHeartbeat();
    });
    window.addEventListener('beforeunload', resignLeader);
    window.addEventListener('pagehide', resignLeader);
  }
  claimLeader(false);
  if (typeof setInterval === 'function') {
    const hb = setInterval(leaderHeartbeat, LEADER_HB_MS);
    if (hb && typeof hb.unref === 'function') hb.unref();
  }
  HX.tabLeader = {
    id: tabId,
    isLeader: () => isLeaderFlag,
    claim: claimLeader,
    resign: resignLeader,
    broadcast: postLeaderMsg,
    _heartbeat: leaderHeartbeat,
  };

  function barBeats() {
    const m = (S.session && (S.session.meter || S.session.sig)) || [4, 4];
    return Math.max(1, (m[0] || 4) * (4 / (m[1] || 4)));
  }
  function keepRollingPastEnd() {
    if (T.rec) return true;
    if (HX.cues && typeof HX.cues.hasActive === 'function' && HX.cues.hasActive()) return true;
    if (HX.cues && typeof HX.cues.hasPending === 'function' && HX.cues.hasPending()) return true;
    if (HX.cues && typeof HX.cues.hasPersistedArrRec === 'function' && HX.cues.hasPersistedArrRec()) return true;
    if (HX.cues && HX.cues.available && HX.cues.available() && typeof HX.cues.isHydrated === 'function' && !HX.cues.isHydrated()) return true;
    if (S.launched && Object.keys(S.launched).length > 0) return true;
    return false;
  }

  HX.pos = function () {
    if (!T.playing) return T.stopBeat;
    let b = T.anchorBeat + ((performance.now() - T.anchorT) / 1000) * (S.session.tempo / 60) * (T.speed || 1) * (1 + (T.trim || 0)); // speed, trim: live.js follows the engine's clock
    const L = S.session.loop;
    /* a loop with no length (both ends on one grid line, or a range read back end-before-start) is not wrapped:
       the remainder of a division by zero is NaN, and the playhead never came back from it */
    if (L.on && L.end - L.start > 1e-6 && T.anchorBeat < L.end && b >= L.end) {
      b = L.start + ((b - L.start) % (L.end - L.start));
      T.anchorBeat = b; T.anchorT = performance.now();
      if (!HX.mcp.connected && HX.cues && typeof HX.cues.onLoopWrap === 'function') HX.cues.onLoopWrap(L.start, L.end);
    }
    if (b >= S.session.lengthBeats) {
      if (keepRollingPastEnd()) return b;
      /* Never stop a rolling engine that was already past song end (e.g. page reload mid-session/mid-record) */
      if (T.anchorBeat >= S.session.lengthBeats) return b;
      /* Follower tabs never stop the transport past song end: only the elected leader owns the past-end policy */
      if (HX.tabLeader && !HX.tabLeader.isLeader()) return b;
      T.playing = false; T.stopBeat = S.session.lengthBeats; T.lastStop = performance.now();
      setTimeout(() => HX.emit('transport'));
      /* plain Arrangement playback stops at the song end (engine does not stop by itself) */
      if (HX.mcp.connected) { T.graceUntil = Math.max(T.graceUntil || 0, performance.now() + 2000); HX.mcp.stop().then(sent, refused); }
      return T.stopBeat;
    }
    return b;
  };

  /* while an export runs the engine refuses the transport (-32003, live.js): nothing moves here either */
  const busy = () => { if (!HX.mcp.connected || !HX.exportBusy || !HX.exportBusy()) return false; HX.transportBusy(); return true; };
  /* a refused play / stop / locate: say why; the next poll puts the playhead back where the engine has it */
  const refused = (e) => {
    T.graceUntil = 0;
    if (HX.exportRefused(e) && T.playing) { T.stopBeat = HX.pos(); T.playing = false; HX.emit('transport'); }
    else if (!/-32003/.test(e.message)) HX.toast(e.message);
    if (HX.liveEngine) HX.liveEngine.kick();
  };
  let transportChain = Promise.resolve();
  let transportBusy = 0;
  let playSeq = 0;
  function queueTransport(fn) {
    const run = () => {
      try { return Promise.resolve(fn()); }
      catch (e) { return Promise.reject(e); }
    };
    const p = transportBusy === 0 ? run() : transportChain.then(run, run);
    transportBusy++;
    const done = () => { transportBusy = Math.max(0, transportBusy - 1); };
    transportChain = p.then(done, done);
    return p;
  }

  HX.play = async function (fromBeat, opts) {
    if (busy()) return;
    const seq = ++playSeq;
    const fromSession = !!(opts && opts.fromSession);
    const lp = S.session && S.session.loop;
    const inArrangeHost = S.ui && (S.ui.view === 'arrange' || (S.ui.view === 'dj' && (!HX.djState || HX.djState.peek === 'arrange')));
    const hasInsert = !fromSession && inArrangeHost && typeof S.ui.insertBeat === 'number' && Number.isFinite(S.ui.insertBeat);
    let locateTarget = null;
    if (fromBeat != null) {
      T.stopBeat = fromBeat;
      locateTarget = fromBeat;
    } else if (hasInsert) {
      T.stopBeat = S.ui.insertBeat;
      locateTarget = S.ui.insertBeat;
    } else if (!fromSession && lp && lp.on && Number.isFinite(lp.start)) {
      T.stopBeat = lp.start;
      locateTarget = lp.start;
    } else if (fromSession && lp && lp.on && Number.isFinite(lp.start) && (T.stopBeat < lp.start || (Number.isFinite(lp.end) && lp.end > lp.start && T.stopBeat >= lp.end))) {
      T.stopBeat = lp.start;
    }
    T.anchorBeat = T.stopBeat; T.anchorT = performance.now(); T.playing = true; T.trim = 0;
    /* Set grace window BEFORE emit & awaits so 20 Hz WS rolling:false meter frames during locate never clear T.playing (SPD-BUG-A) */
    if (HX.mcp.connected) bumpGrace(2000);
    HX.emit('transport');
    if (HX.mcp.connected) {
      return queueTransport(async () => {
        if (seq !== playSeq || !T.playing || !HX.mcp.connected) return;
        bumpGrace(2000);
        if (locateTarget != null && S.session && S.session.sampleRate) {
          const sample = Math.round(HX.beatsToSec(locateTarget) * S.session.sampleRate);
          try { await HX.mcp.locate(sample); } catch (_) {}
        }
        if (seq !== playSeq || !T.playing || !HX.mcp.connected) return;
        bumpGrace(2000);
        if (lp && lp.on && HX.liveEngine && HX.liveEngine.loop) {
          try { const r = await HX.liveEngine.loop(true); if (seq === playSeq && T.playing) sent(r); return r; } catch (e) { if (seq === playSeq) refused(e); }
        } else {
          try { const r = await HX.mcp.play(); if (seq === playSeq && T.playing) sent(r); return r; } catch (e) { if (seq === playSeq) refused(e); }
        }
      });
    }
    else HX.log('mock', 'transport_play {}');
  };
  HX.stop = async function () {
    if (busy()) return;
    const seq = ++playSeq;
    if (!T.playing) {
      // second stop returns to 1.1.1 and ensures the whole Set is stopped (Live-style): cue_stop -> transport_stop -> locate(0)
      if (S.launched && Object.keys(S.launched).length) {
        Object.keys(S.launched).forEach((k) => delete S.launched[k]);
        HX.emit('launch');
      }
      T.stopBeat = 0; T.anchorBeat = 0; T.anchorT = performance.now(); T.trim = 0;
      if (HX.mcp.connected) bumpGrace(2000);
      HX.emit('transport');
      if (!HX.mcp.connected) {
        HX.log('mock', 'transport_locate_sample {"sample":0}');
        return;
      }
      return queueTransport(async () => {
        if (!HX.mcp.connected) return null;
        if (HX.cues && HX.cues.available && HX.cues.available() && HX.cues.hasActive && HX.cues.hasActive()) {
          try { await HX.stopAllClips({ now: true }); } catch (_) {}
        }
        bumpGrace(2000);
        try { const r = await HX.mcp.locate(0); sent(r); return r; } catch (e) { if (seq === playSeq) refused(e); }
      });
    }
    const wasRec = T.rec;
    const stopBeat = HX.pos();
    T.stopBeat = stopBeat; T.playing = false; T.lastStop = performance.now();
    const hadActiveCues = !!(HX.mcp.connected && HX.cues && HX.cues.available && HX.cues.available() && ((HX.cues.hasActive && HX.cues.hasActive()) || (HX.cues.hasPending && HX.cues.hasPending())));
    if (HX.cues && HX.cues.clearPending) HX.cues.clearPending();
    const hasArrRec = !!(HX.cues && HX.cues.captureStopForArrRec && HX.cues.captureStopForArrRec(stopBeat));
    Object.keys(S.launched).forEach((k) => delete S.launched[k]);
    if (HX.mcp.connected) bumpGrace(2000);
    HX.emit('transport'); HX.emit('launch');
    if (HX.mcp.connected) {
      return queueTransport(async () => {
        if (!HX.mcp.connected) return null;
        if (hadActiveCues) {
          try { await HX.stopAllClips({ now: true }); } catch (_) {}
        }
        bumpGrace(2000);
        let stopRes = null;
        try {
          stopRes = await HX.mcp.stop();
          sent(stopRes);
          /* the engine takes Record off when it stops: the button follows, or the next press would switch it off instead of on */
          if (wasRec && T.rec) {
            T.rec = false; HX.emit('transport');
            if (HX.cues && HX.cues.hasEngineArrRec && HX.cues.hasEngineArrRec()) HX.cues.onRecChange(false);      // an engine that records the Session view itself
          }
          if (wasRec && HX.refreshRegions) setTimeout(() => HX.refreshRegions(HX.allTracks().filter((t) => t.arm && t.real).map((t) => t.id)), 300);
        } catch (e) {
          if (seq === playSeq) refused(e);
        }
        if (hasArrRec && HX.cues && HX.cues.flushArrangementRec) {
          const engSample = stopRes && typeof stopRes.sample === 'number' ? stopRes.sample : null;
          if (engSample != null && HX.cues.updateStopSampleForArrRec) HX.cues.updateStopSampleForArrRec(engSample);
          return await HX.cues.flushArrangementRec();
        }
        return stopRes;
      });
    }
    HX.log('mock', 'transport_stop {}');
    if (hasArrRec && HX.cues && HX.cues.flushArrangementRec) {
      return HX.cues.flushArrangementRec();
    }
  };
  HX.toggle = () => (T.playing ? HX.stop() : HX.play());
  /* the engine is gone (or stopped answering): the view stops where it was, it does not keep playing by itself */
  HX.freezeTransport = function () {
    ++playSeq;
    if (!T.playing) return;
    T.stopBeat = HX.pos(); T.playing = false; T.lastStop = performance.now(); T.trim = 0;
    Object.keys(S.launched).forEach((k) => delete S.launched[k]);
    HX.emit('transport'); HX.emit('launch');
  };
  /* Go to start (⏮, Home): the playhead and the insert marker both go to 1.1.1. Play starts at the insert marker when there
     is one, so leaving it where it was made the next Play jump back there (even past the end of the song). */
  HX.goToStart = function () {
    if (S.ui && typeof S.ui.insertBeat === 'number') S.ui.insertBeat = 0;
    return HX.locate(0);
  };
  HX.locate = function (beat, quiet) {
    if (!quiet && busy()) return;
    beat = Math.max(0, Number.isFinite(+beat) ? +beat : 0);
    T.stopBeat = beat; T.anchorBeat = beat; T.anchorT = performance.now(); T.trim = 0;
    if (!quiet && HX.mcp.connected) bumpGrace(2000);
    HX.emit('transport');
    const sample = Math.round(HX.beatsToSec(beat) * S.session.sampleRate);
    if (quiet) return;
    if (HX.mcp.connected) {
      return queueTransport(async () => {
        bumpGrace(2000);
        try { const r = await HX.mcp.locate(sample); sent(r); return r; } catch (e) { refused(e); }
      });
    }
    else HX.log('mock', 'transport_locate_sample {"sample":' + sample + '}');
  };
  HX.toggleLoop = function () {
    if (busy()) return;
    S.session.loop.on = !S.session.loop.on;
    HX.emit('transport');
    /* The engine's loop switch also starts playback. While stopped, Loop on is only remembered here (and the range
       is sent); HX.play asks the engine for the loop. Turning it off, or on while playing, goes to the engine at once. */
    if (HX.mcp.connected) HX.liveEngine.loop(S.session.loop.on, !T.playing && S.session.loop.on);
    else HX.log('mock', 'transport_loop_toggle ' + JSON.stringify({ enabled: S.session.loop.on }));
  };
  /* enable: also switch the loop on (shift-drag sets a new loop); moving the brace only moves the range, one call */
  HX.setLoopRange = function (start, end, enable) {
    if (busy()) return;
    const L = S.session.loop || (S.session.loop = {});    // the brace and the Loop button show it at once, whoever asked
    L.start = start; L.end = end;
    if (enable) L.on = true;
    HX.emit('transport');
    if (HX.arrange) HX.arrange.dirty = true;
    if (HX.mcp.connected) {
      const sr = S.session.sampleRate;
      const p = HX.mcp.loopRange(HX.beatsToSec(start) * sr, HX.beatsToSec(end) * sr);
      (enable && T.playing ? p.then(() => HX.mcp.loopToggle(true)) : p).catch((e) => HX.exportRefused(e));   // stopped: the range only (the engine's loop switch starts playback)
    } else HX.log('mock', 'transport_loop_location_samples ' + JSON.stringify({ startBeat: start, endBeat: end }));
  };
  HX.loopToSelectedClip = function () {
    if (busy()) return false;
    const f = S.ui.clipId && HX.findClip(S.ui.clipId);
    if (!f) { HX.toast('Select a clip to loop'); return false; }
    const c = f.clip, start = c.start, end = c.start + c.len;
    const wasOn = !!(S.session.loop && S.session.loop.on);
    S.session.loop.start = start;
    S.session.loop.end = end;
    S.session.loop.on = true;
    HX.emit('transport');
    if (HX.arrange) HX.arrange.dirty = true;
    if (HX.mcp.connected) {
      const sr = S.session.sampleRate;
      const p = HX.mcp.loopRange(HX.beatsToSec(start) * sr, HX.beatsToSec(end) * sr);
      (wasOn || !T.playing ? p : p.then(() => HX.mcp.loopToggle(true))).catch((e) => HX.exportRefused(e));
    } else {
      HX.log('mock', 'transport_loop_location_samples ' + JSON.stringify({ startBeat: start, endBeat: end }));
      if (!wasOn) HX.log('mock', 'transport_loop_toggle ' + JSON.stringify({ enabled: true }));
    }
    HX.toast('Loop: ' + c.name);
    return true;
  };
  HX.toggleRec = function (opts) {
    if (busy()) return;
    T.rec = !T.rec; HX.emit('transport');
    if (T.rec && HX.tabLeader && HX.tabLeader.claim) HX.tabLeader.claim(true);
    if (HX.cues && HX.cues.onRecChange) HX.cues.onRecChange(T.rec);
    if (T.rec && S.session && !HX.allTracks().some((t) => t.arm) && !(S.launched && Object.keys(S.launched).length)) {
      HX.toast('Nothing will be recorded yet: no track is armed. Click ● on a track first, or add one with + Audio.', 5200);
    }
    if (HX.mcp.connected) HX.liveEngine.rec(T.rec);
    else HX.log('mock', 'transport_set_record_enable {"enabled":' + T.rec + '}');
    const startWithRec = !(opts && opts.noPlay) && HX.settings && typeof HX.settings.get === 'function' && HX.settings.get('record_warp_launch', 'start_playback_with_rec') === true;
    if (T.rec && !T.playing && startWithRec && typeof HX.play === 'function') {
      HX.play();
    }
  };
  HX.setPunch = async function (patch) {
    if (busy()) return null;
    if (patch && typeof patch.punch_in === 'boolean') T.punchIn = patch.punch_in;
    if (patch && typeof patch.punch_out === 'boolean') T.punchOut = patch.punch_out;
    const args = { punch_in: !!T.punchIn, punch_out: !!T.punchOut };
    HX.emit('transport');
    if (HX.mcp.connected) {
      try {
        return await HX.mcp.call('transport_set_punch', args);
      } catch (e) {
        if (HX.toast) HX.toast(e.message);
        return null;
      }
    }
    HX.log('mock', 'transport_set_punch ' + JSON.stringify(args));
    return args;
  };
  HX.togglePunchIn = () => HX.setPunch({ punch_in: !T.punchIn });
  HX.togglePunchOut = () => HX.setPunch({ punch_out: !T.punchOut });

  /* engine poll (connected only): live.js */
  HX.startPoll = () => HX.liveEngine.start();

  /* ── frame loop: runs only while something can move ──
     It used to run sixty times a second for ever, even stopped on an empty song. Now it sleeps (0 frames a second)
     when the window is hidden, the Start screen (#noEngine) covers the app, or nothing can move: the transport is
     stopped, no launch is waiting, every meter has fallen back to rest, no pointer is held, and FRAME_IDLE_TAIL
     frames went by since the last thing that happened. It wakes at once on any HX event (play, locate, transport,
     view, an edit ...), a meter frame with sound in it, a pointer / key / wheel, a resize, the window coming back,
     the arrangement marking itself dirty, or HX.wakeFrame(). */
  const frameFns = [];
  const FRAME_IDLE_TAIL = 6;          // frames drawn after the last change, so every dirty view paints its final picture
  const METER_REST_DB = -99;          // a meter bar at or below this has nothing left to show
  const PEAK_REST_DB = -70;           // a held peak under this is not drawn (HX.drawMeter) and reads -∞ in every peak box
  let lastT = performance.now();
  let mainRafId = null;
  let idleFrames = 0;
  let pointerHeld = false;
  const frameStats = { frames: 0, wakes: 0, sleeps: 0 };
  const hasRaf = () => typeof requestAnimationFrame === 'function';
  function frameSuspended() {
    if (typeof document !== 'undefined' && document.hidden) return true;
    return HX.mode === 'noengine';
  }
  /* The bars rest when they are too short to draw. A held peak rests as soon as it is under the line where the app
     stops showing it: it used to keep the loop drawing for about two more seconds after Stop (the hold, then the
     fall from -70 to -99) with nothing on screen changing. */
  function meterAtRest(m) {
    if (!m) return true;
    return !(m.l > METER_REST_DB || m.r > METER_REST_DB || m.pk >= PEAK_REST_DB || m.pkL >= PEAK_REST_DB || m.pkR >= PEAK_REST_DB);
  }
  /* every meter has fallen back (and no reverb tail is still ringing in the simulated returns) */
  function metersSettled() {
    const sess = S.session;
    if (!sess) return true;
    const trs = sess.tracks || [];
    for (let i = 0; i < trs.length; i++) if (!meterAtRest(trs[i].meter)) return false;
    const rets = sess.returns || [];
    for (let i = 0; i < rets.length; i++) { if (!meterAtRest(rets[i].meter) || (rets[i]._tail || 0) > 1e-7) return false; }
    return meterAtRest(sess.master && sess.master.meter);
  }
  function launchPending() {
    for (const k in S.launched) if (S.launched[k] && S.launched[k].queued) return true;
    return false;
  }
  /* a meter frame from the engine with sound on any channel (a live input, a played note while stopped) */
  function liveSignal(m) {
    if (m && m.rolling) return true;
    const sess = S.session;
    if (!sess) return false;
    const loud = (t) => !!(t && t._mt && (t._mt.l > METER_REST_DB || t._mt.r > METER_REST_DB));
    const trs = sess.tracks || [];
    for (let i = 0; i < trs.length; i++) if (loud(trs[i])) return true;
    const rets = sess.returns || [];
    for (let i = 0; i < rets.length; i++) if (loud(rets[i])) return true;
    return loud(sess.master);
  }
  function frameBusy() {
    return !!(T.playing || pointerHeld || launchPending() || !metersSettled());
  }
  /* the arrangement redraws from a dirty flag in this loop: marking it dirty while the loop sleeps wakes it */
  let dirtyTrapped = null;
  function trapArrangeDirty() {
    const A = HX.arrange;
    if (!A || typeof A !== 'object' || dirtyTrapped === A) return;
    const d = Object.getOwnPropertyDescriptor(A, 'dirty');
    if (d && d.configurable === false) { dirtyTrapped = A; return; }
    if (d && (d.get || d.set)) {
      const prevGet = d.get, prevSet = d.set;
      try {
        Object.defineProperty(A, 'dirty', {
          configurable: true, enumerable: true,
          get() { return prevGet ? prevGet.call(this) : false; },
          set(x) { if (prevSet) prevSet.call(this, x); if (x) wakeFrame(); },
        });
      } catch (_) {}
      dirtyTrapped = A;
      return;
    }
    let v = d ? d.value : false;
    try {
      Object.defineProperty(A, 'dirty', {
        configurable: true, enumerable: true,
        get() { return v; },
        set(x) { v = x; if (x) wakeFrame(); },
      });
    } catch (_) {}
    dirtyTrapped = A;
  }
  function wakeFrame() {
    idleFrames = 0;
    if (dirtyTrapped !== HX.arrange) trapArrangeDirty();
    if (mainRafId != null || !hasRaf() || frameSuspended()) return false;
    lastT = performance.now() - 16;      // the first frame after a sleep steps one frame, not the whole sleep
    frameStats.wakes++;
    mainRafId = requestAnimationFrame(frame);
    return true;
  }
  function sleepFrame() {
    if (mainRafId != null && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(mainRafId);
    mainRafId = null;
  }
  HX.onFrame = (fn) => { frameFns.push(fn); wakeFrame(); };
  HX.wakeFrame = wakeFrame;
  HX.frameLoop = {
    running: () => mainRafId != null,
    stats: () => Object.assign({ idleFrames, running: mainRafId != null }, frameStats),
  };
  function frame(now) {
    mainRafId = null;
    trapArrangeDirty();
    if (frameSuspended()) return;
    frameStats.frames++;
    const dt = Math.min(0.1, Math.max(0, (now - lastT) / 1000)); lastT = now;
    if (S.session) {
      const t0 = performance.now();
      const beat = HX.pos();
      quantizeLaunches(beat);
      try {
        if (HX.liveEngine && HX.liveEngine.on && HX.liveEngine.metersLive) HX.liveEngine.frameMeters(dt, now);
        else simulateMeters(beat, dt, now);
      } catch (e) {}
      try { metronome(beat); } catch (e) {}
      for (const fn of frameFns) {
        try { fn(beat, dt, now); } catch (e) { if (typeof console !== 'undefined' && console.error) console.error('HX frame error:', e); }
      }
      const ms = performance.now() - t0;
      T.frameMs = T.frameMs == null ? ms : T.frameMs * 0.95 + ms * 0.05; // UI cost per frame (EMA), for the budget check
      T.frameMax = Math.max(T.frameMax || 0, ms);
    }
    if (frameBusy()) idleFrames = 0;
    else idleFrames++;
    if (idleFrames < FRAME_IDLE_TAIL && hasRaf()) mainRafId = requestAnimationFrame(frame);
    else { idleFrames = 0; frameStats.sleeps++; }
  }
  if (hasRaf()) mainRafId = requestAnimationFrame(frame);
  /* A status check that repeats on a timer says the same thing nearly every time (the app asks the engine how it
     is every 3 seconds, playing or not). It wakes the loop only when what it reports has changed: before, each
     check drew about 7 frames on a stopped page for nothing. */
  const STATUS_EVENTS = { 'engine-app': true };
  const lastStatus = {};
  function statusChanged(ev, data) {
    let sig;
    try { sig = JSON.stringify(data); } catch (_) { return true; }      // cannot be compared: treat it as news
    if (sig === undefined) sig = String(data);
    if (lastStatus[ev] === sig) return false;
    lastStatus[ev] = sig;
    return true;
  }
  if (typeof HX.on === 'function') {
    /* every app event can change what a view shows; the engine's meter stream wakes it only when it carries sound,
       and a repeating status check only when it has news */
    HX.on('*', (ev, data) => {
      if (ev === 'meter-frame') { if (mainRafId == null && liveSignal(data)) wakeFrame(); return; }
      if (STATUS_EVENTS[ev] === true && !statusChanged(ev, data)) return;
      wakeFrame();
    });
  }
  if (typeof document !== 'undefined' && document.addEventListener) {
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) {
        stopClickTimer();
        sleepFrame();
      } else wakeFrame();
    });
    const opt = { capture: true, passive: true };
    const held = () => { pointerHeld = true; wakeFrame(); };
    const released = () => { pointerHeld = false; wakeFrame(); };
    const nudge = () => { wakeFrame(); };     // running: only restarts the idle count
    document.addEventListener('pointerdown', held, opt);
    document.addEventListener('pointerup', released, opt);
    document.addEventListener('pointercancel', released, opt);
    ['pointermove', 'wheel', 'keydown', 'keyup'].forEach((ev) => document.addEventListener(ev, nudge, opt));
  }
  if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
    window.addEventListener('resize', () => wakeFrame(), { passive: true });
    window.addEventListener('blur', () => { pointerHeld = false; });
  }

  /* ── session clip launches, quantized to the next bar ── */
  HX.launch = function (trackId, sceneIdx, opts) {
    const sc = S.scenes[sceneIdx];
    const slot = sc && sc.slots[S.session.tracks.findIndex((t) => t.id === trackId)];
    if (!slot) { delete S.launched[trackId]; HX.emit('launch'); return; }
    const bar = barBeats();
    const prev = S.launched[trackId];
    const extra = {};
    if (opts && typeof opts === 'object') {
      if (typeof opts.velocity === 'number' && Number.isFinite(opts.velocity)) {
        extra.velocity = Math.max(0, Math.min(1, opts.velocity));
      }
      if (opts.legato === true) {
        extra.legato = true;
        if (T.playing && prev && typeof prev.startBeat === 'number') {
          const elapsed = Math.max(0, HX.pos() - prev.startBeat);
          extra.phaseOffset = elapsed % Math.max(0.25, slot.len || 4);
        }
      }
    }
    if (!T.playing) { S.launched[trackId] = Object.assign({ scene: sceneIdx, clipId: slot.clipId, startBeat: T.stopBeat, len: slot.len }, extra); HX.play(undefined, { fromSession: true }); }
    else S.launched[trackId] = Object.assign({ scene: sceneIdx, clipId: slot.clipId, startBeat: Math.ceil(HX.pos() / bar + 0.0001) * bar, len: slot.len, queued: true }, extra);
    HX.log('mock', 'clip launch ' + JSON.stringify(Object.assign({ track: HX.track(trackId).name, scene: sc.name }, extra)) + ' (no MCP tool for cues yet)');
    HX.emit('launch');
  };
  HX.launchScene = function (i) {
    const sc = S.scenes && S.scenes[i];
    /* the Session grid's launchScene wrapper (clips.js) applies the header itself; only apply it here without one */
    if (sc && sc.name && HX.applySceneHeader && HX._sceneHeaderApplied == null) HX.applySceneHeader(sc.name);
    const wasPlaying = T.playing;
    const bar = barBeats();
    const startBeat = wasPlaying ? Math.ceil(HX.pos() / bar + 0.0001) * bar : T.stopBeat;
    let launchedAny = false;
    S.session.tracks.forEach((t, idx) => {
      const slot = sc && sc.slots[idx];
      if (!slot) { delete S.launched[t.id]; return; }
      S.launched[t.id] = wasPlaying
        ? { scene: i, clipId: slot.clipId, startBeat, len: slot.len, queued: true }
        : { scene: i, clipId: slot.clipId, startBeat, len: slot.len };
      launchedAny = true;
    });
    if (!wasPlaying && (launchedAny || sc)) HX.play(undefined, { fromSession: true });
    HX.emit('launch');
  };
  HX.stopTrackClip = function (trackId) { delete S.launched[trackId]; HX.emit('launch'); };
  function quantizeLaunches(beat) {
    let changed = false;
    for (const k in S.launched) { const L = S.launched[k]; if (L.queued && beat >= L.startBeat) { L.queued = false; changed = true; } }
    if (changed) HX.emit('launch');
  }

  /* ── simulated levels ── */
  function ampAt(t, beat) {
    const L = S.launched[t.id];
    let c, local;
    if (L && !L.queued) {
      const f = HX.findClip(L.clipId); c = f && f.clip;
      local = c ? (beat - L.startBeat) % L.len : 0;
    } else {
      c = t.clips.find((c) => beat >= c.start && beat < c.start + c.len);
      local = c ? beat - c.start : 0;
    }
    if (!c || c.muted) return 0;
    const g = HX.dbToGain(c.gainDb || 0);
    if (c.kind === 'midi') {
      const on = c.notes.filter((n) => local >= n.t && local < n.t + n.len).length;
      return Math.min(0.75, on * 0.16) * g * (0.9 + Math.random() * 0.1);
    }
    const i = Math.floor(local * (c.pres || HX.PEAK_RES));
    return (c.peaks[i] || 0) * g;
  }
  const releaseDbPerSec = 28;
  const PEAK_HOLD = 1600;
  const PEAK_FALL = 18;
  function ballistics(m, l, r, dt, now) {
    if (!m) return;
    if (m.pkT === 0 && m.pk <= -100) {
      m.pkL = m.pk; m.pkR = m.pk; m.pkLT = 0; m.pkRT = 0;
    }
    if (m.pkL == null) { m.pkL = -100; m.pkLT = 0; }
    if (m.pkR == null) { m.pkR = -100; m.pkRT = 0; }
    m.l = l > m.l ? l : Math.max(l, m.l - releaseDbPerSec * dt);
    m.r = r > m.r ? r : Math.max(r, m.r - releaseDbPerSec * dt);
    const pk = Math.max(l, r);
    if (pk >= m.pk || now - m.pkT > PEAK_HOLD) { m.pk = pk > m.pk ? pk : Math.max(pk, m.pk - PEAK_FALL * dt); if (pk >= m.pk) m.pkT = now; }
    if (l >= m.pkL || now - m.pkLT > PEAK_HOLD) { m.pkL = l > m.pkL ? l : Math.max(l, m.pkL - PEAK_FALL * dt); if (l >= m.pkL) m.pkLT = now; }
    if (r >= m.pkR || now - m.pkRT > PEAK_HOLD) { m.pkR = r > m.pkR ? r : Math.max(r, m.pkR - PEAK_FALL * dt); if (r >= m.pkR) m.pkRT = now; }
    /* a held peak that has fallen under the line where it is shown goes straight to rest (see meterAtRest) */
    if (m.pk < PEAK_REST_DB && pk < PEAK_REST_DB) m.pk = Math.max(pk, -100);
    if (m.pkL < PEAK_REST_DB && l < PEAK_REST_DB) m.pkL = Math.max(l, -100);
    if (m.pkR < PEAK_REST_DB && r < PEAK_REST_DB) m.pkR = Math.max(r, -100);
    if (pk > 0) { m.clip = true; m.clipT = now; }
  }
  function panLR(db, pan) {
    const a = ((pan + 1) / 2) * (Math.PI / 2);
    return [db + HX.gainToDb(Math.cos(a) * Math.SQRT2), db + HX.gainToDb(Math.sin(a) * Math.SQRT2)];
  }
  function simulateMeters(beat, dt, now) {
    const sess = S.session;
    const anySolo = sess.tracks.some((t) => t.solo);
    let mL = 0, mR = 0, rvIn = 0;
    for (const t of sess.tracks) {
      if (!t.meter) t.meter = { l: -100, r: -100, pk: -100, pkT: 0, pkL: -100, pkR: -100, pkLT: 0, pkRT: 0, clip: false };
      let l = -120, r = -120;
      if (T.playing && !t.mute && (!anySolo || t.solo)) {
        const a = ampAt(t, beat);
        if (a > 0) {
          const pre = HX.gainToDb(a) + (Math.random() - 0.5) * 1.2;
          [l, r] = panLR(pre + t.faderDb, t.pan);
          const gl = HX.dbToGain(l), gr = HX.dbToGain(r);
          mL += gl * gl; mR += gr * gr;
          t.sends.forEach((s) => { const g = HX.dbToGain(pre + t.faderDb + s.db); rvIn += g * g; });
        }
      }
      ballistics(t.meter, l, r, dt, now);
    }
    for (const rt of sess.returns) {
      rt._tail = Math.max(rvIn, (rt._tail || 0) * Math.exp(-dt * 1.4));
      let l = -120, r = -120;
      if (!rt.mute && rt._tail > 1e-7) { const db = 10 * Math.log10(rt._tail) + 4 + rt.faderDb + (Math.random() - 0.5); l = db; r = db - 0.6; const g = HX.dbToGain(db); mL += g * g; mR += g * g; }
      ballistics(rt.meter, l, r, dt, now);
    }
    const ms = sess.master;
    let l = mL > 0 ? 10 * Math.log10(mL) + ms.faderDb + 3 : -120, r = mR > 0 ? 10 * Math.log10(mR) + ms.faderDb + 3 : -120;
    const lim = ms.devices.find((d) => d.kind === 'limiter' && d.on);
    if (lim) { const gain = lim.params[0].v, ceil = lim.params[1].v; l = Math.min(ceil, l + gain); r = Math.min(ceil, r + gain); }
    ballistics(ms.meter, l, r, dt, now);
  }

  /* Meter deflection aligned 1:1 with the fader scale (0 dB sits exactly on the gold 0.0 dB unity line, +6 dB at top) */
  HX.meterPos = function (db) {
    if (typeof HX.dbToPos === 'function') return HX.clamp(HX.dbToPos(db), 0, 1);
    let d;
    if (db < -70) d = 0;
    else if (db < -60) d = (db + 70) * 0.25;
    else if (db < -50) d = (db + 60) * 0.5 + 2.5;
    else if (db < -40) d = (db + 50) * 0.75 + 7.5;
    else if (db < -30) d = (db + 40) * 1.5 + 15;
    else if (db < -20) d = (db + 30) * 2 + 30;
    else d = (db + 20) * 2.5 + 50;
    return HX.clamp(d / 115, 0, 1);
  };
  /* draw a meter only when something about it changed (or its size, or the theme) and it is on screen: at 200 tracks the
     idle page draws nothing. cv carries what was last drawn. */
  let meterEpoch = 0;
  HX.meterStyle = (HX.prefs && HX.prefs.get && HX.prefs.get('meterStyle', 'classic')) || 'classic';
  HX.setMeterStyle = function (style) {
    HX.meterStyle = style === 'rainbow' ? 'rainbow' : 'classic';
    if (HX.prefs && HX.prefs.set) HX.prefs.set('meterStyle', HX.meterStyle);
    meterEpoch++;
    return HX.meterStyle;
  };
  HX.drawMeterIfChanged = function (cv, ctx, w, h, m, opts) {
    if (!HX.isVisible(cv)) return;
    const k = cv._mk || (cv._mk = [NaN, 0, 0, 0, 0, 0, -999, -999]);
    const rl = m.rmsL == null ? -999 : m.rmsL, rr = m.rmsR == null ? -999 : m.rmsR;
    const pkL = m.pkL != null ? m.pkL : m.pk, pkR = m.pkR != null ? m.pkR : m.pk;
    const qPkL = isFinite(pkL) ? Math.round(pkL * 20) : -2400;
    const qPkR = isFinite(pkR) ? Math.round(pkR * 20) : -2400;
    if (cv._ep === meterEpoch && cv._mw === w && cv._mh === h && Math.abs(k[0] - m.l) < 0.05 && Math.abs(k[1] - m.r) < 0.05 && Math.abs(k[2] - m.pk) < 0.05 && Math.abs(k[3] - rl) < 0.05 && Math.abs(k[4] - rr) < 0.05 && k[5] === !!m.clip && k[6] === qPkL && k[7] === qPkR) return;
    k[0] = m.l; k[1] = m.r; k[2] = m.pk; k[3] = rl; k[4] = rr; k[5] = !!m.clip; k[6] = qPkL; k[7] = qPkR; cv._ep = meterEpoch; cv._mw = w; cv._mh = h;
    HX.drawMeter(ctx, w, h, m, opts);
  };
  const METER_TICKS = [0, -6, -12, -24, -48];
  let _segTile = null;
  function getSegPattern(ctx) {
    if (ctx._segPat !== undefined) return ctx._segPat;
    if (!_segTile && typeof document !== 'undefined' && document.createElement) {
      const c = document.createElement('canvas');
      c.width = 1; c.height = 3;
      const g = c.getContext && c.getContext('2d');
      if (g) { g.fillStyle = 'rgba(0,0,0,.38)'; g.fillRect(0, 2, 1, 1); _segTile = c; }
    }
    ctx._segPat = (_segTile && ctx.createPattern) ? ctx.createPattern(_segTile, 'repeat') : null;
    return ctx._segPat;
  }
  function getRainbowGrad(ctx, h) {
    if (ctx._rbGrad && ctx._rbGradH === h) return ctx._rbGrad;
    const g = ctx.createLinearGradient(0, h, 0, 0);
    g.addColorStop(0.00, '#7c3aed');
    g.addColorStop(0.18, '#3b82f6');
    g.addColorStop(0.36, '#06b6d4');
    g.addColorStop(0.54, '#10b981');
    g.addColorStop(0.70, '#eab308');
    g.addColorStop(0.82, '#f97316');
    g.addColorStop(0.92, '#ef4444');
    g.addColorStop(1.00, '#ff1f5a');
    ctx._rbGrad = g;
    ctx._rbGradH = h;
    return g;
  }
  /* vertical stereo meter; w/h in CSS px */
  HX.drawMeter = function (ctx, w, h, m, opts) {
    const C = HX.meterColors || (HX.meterColors = readMeterColors());
    ctx.fillStyle = C.bg; ctx.fillRect(0, 0, w, h);
    const gap = 1, bw = (w - gap) / 2;
    const yClip = h * (1 - HX.meterPos(-0.5)), y12 = h * (1 - HX.meterPos(-12));
    const isRainbow = HX.meterStyle === 'rainbow';
    const rainbowGrad = isRainbow ? getRainbowGrad(ctx, h) : null;
    const zones = (x, top, bot) => {
      if (top >= bot) return;
      if (isRainbow && rainbowGrad) {
        ctx.fillStyle = rainbowGrad;
        ctx.fillRect(x, top, bw, bot - top);
        return;
      }
      // three pro DAW zones: Blue (<-12 dB), Amber (-12..-0.5 dB), Red (>=-0.5 dB clip/overs at 0 dB unity)
      if (bot > y12) { ctx.fillStyle = C.lo; ctx.fillRect(x, Math.max(top, y12), bw, bot - Math.max(top, y12)); }
      if (top < y12 && bot > yClip) { ctx.fillStyle = C.mid; ctx.fillRect(x, Math.max(top, yClip), bw, Math.min(bot, y12) - Math.max(top, yClip)); }
      if (top < yClip) { ctx.fillStyle = C.hi; ctx.fillRect(x, top, bw, Math.min(bot, yClip) - top); }
    };
    const rms = m.rmsL != null;
    for (let i = 0; i < 2; i++) {
      const db = i === 0 ? m.l : m.r;
      const x = i * (bw + gap);
      const top = h * (1 - HX.meterPos(db));
      if (top >= h) continue;
      if (!rms) { zones(x, top, h); continue; }
      // peak as a lighter column above the solid RMS body
      const rtop = Math.max(top, h * (1 - HX.meterPos(i ? m.rmsR : m.rmsL)));
      ctx.globalAlpha = 0.42; zones(x, top, rtop); ctx.globalAlpha = 1;
      zones(x, rtop, h);
    }
    const dsT = (typeof document !== 'undefined' && document.documentElement && document.documentElement.dataset) || {};
    const isLight = (dsT.theme === 'light' || dsT.theme === 'paper') && (!dsT.emulator || dsT.emulator === 'default');
    const hasSig = Math.max(m.l, m.r) > -68;
    if (h >= 60 && (!isLight || hasSig)) {
      const pat = getSegPattern(ctx);
      if (pat) {
        ctx.fillStyle = pat;
        ctx.fillRect(0, 0, w, h);
      } else {
        ctx.fillStyle = 'rgba(0,0,0,.38)';
        for (let y = 2; y < h; y += 3) ctx.fillRect(0, y, w, 1);
      }
    }
    if (!opts || !opts.noTicks) {
      ctx.fillStyle = isLight ? 'rgba(15,23,42,.10)' : 'rgba(0,0,0,.55)';
      for (let i = 0; i < METER_TICKS.length; i++) ctx.fillRect(0, Math.round(h * (1 - HX.meterPos(METER_TICKS[i]))), w, 1);
    }
    const pkL = m.pkL != null ? m.pkL : m.pk;
    const pkR = m.pkR != null ? m.pkR : m.pk;
    for (let i = 0; i < 2; i++) {
      const pkDb = i === 0 ? pkL : pkR;
      if (pkDb == null || pkDb <= -70) continue;
      const x = i * (bw + gap);
      const y = Math.max(0, Math.min(h - 2, Math.round(h * (1 - HX.meterPos(pkDb)))));
      ctx.fillStyle = pkDb > -6 ? C.hi : pkDb > -18 ? (C.acc || C.mid) : C.tx;
      ctx.fillRect(x, y, bw, 2);
    }
  };
  function readMeterColors() { return { bg: HX.css('--m-bg'), lo: HX.css('--m-lo'), mid: HX.css('--m-mid'), hi: HX.css('--m-hi'), acc: HX.css('--acc'), tx: HX.css('--tx1') }; }
  HX.on('theme', () => { HX.meterColors = null; meterEpoch++; });

  /* metronome: a short WebAudio blip on each beat */
  let actx = null, lastBeatInt = -1, clickedUpTo = -1;
  const CLICK_AHEAD = 0.1;
  function clickAt(when, accent) {
    const o = actx.createOscillator(), g = actx.createGain();
    o.frequency.value = accent ? 1760 : 1320;
    g.gain.setValueAtTime(0.12, when); g.gain.exponentialRampToValueAtTime(0.0001, when + 0.05);
    o.connect(g).connect(actx.destination); o.start(when); o.stop(when + 0.06);
  }
  function metronome(beat) {
    const bi = Math.floor(beat);
    if (!T.playing || !T.metro || (HX.mcp.connected && HX.batchd && HX.batchd.canClick())) { lastBeatInt = bi; clickedUpTo = -1; return; }   // the engine clicks itself
    if (bi < lastBeatInt) clickedUpTo = -1;
    lastBeatInt = bi;
    try {
      actx = actx || new (window.AudioContext || window.webkitAudioContext)();
      startClickTimer();
      if (actx.state === 'suspended' && actx.resume) actx.resume();
      const bps = (S.session.tempo / 60) * (T.speed || 1) * (1 + (T.trim || 0));
      const next = bi + 1;
      if (next > clickedUpTo && bps > 0 && (next - beat) / bps <= CLICK_AHEAD) {
        clickAt(actx.currentTime + (next - beat) / bps, next % 4 === 0);
        clickedUpTo = next;
      }
    } catch (e) {}
  }
  let clickTimer = null;
  function stopClickTimer() {
    if (clickTimer != null) {
      clearInterval(clickTimer);
      clickTimer = null;
    }
  }
  function startClickTimer() {
    if (clickTimer || typeof setInterval !== 'function') return;
    clickTimer = setInterval(() => {
      if (!T.playing || !T.metro || !S.session || (typeof document !== 'undefined' && document.hidden)) {
        stopClickTimer();
        return;
      }
      try { metronome(HX.pos()); } catch (e) {}
    }, 25);
  }

  /* ── tempo, tap tempo and time signature editing (kept in its own block for clean merges) ── */
  const MIN_BPM = 20, MAX_BPM = 999, TAP_RESET_MS = 2000, TAP_MIN = 4, TAP_MAX = 8;
  const VALID_NOTE_VALUES = [1, 2, 4, 8, 16];
  let tapTimes = [], tapTimer = null, tapPendingBpm = null, tapFlashTimer = null;

  function parseBpm(raw) {
    const v = typeof raw === 'number' ? raw : parseFloat(String(raw || '').trim());
    if (!isFinite(v) || v < MIN_BPM || v > MAX_BPM) return null;
    return Math.round(v * 100) / 100;
  }

  function parseMeter(raw) {
    const m = String(raw || '').trim().match(/^(\d+)\s*\/\s*(\d+)$/);
    if (!m) return null;
    const num = parseInt(m[1], 10), den = parseInt(m[2], 10);
    if (!Number.isInteger(num) || num < 1 || num > 99) return null;
    if (!VALID_NOTE_VALUES.includes(den)) return null;
    return [num, den];
  }

  function playheadBarBeat() {
    const m = (S.session && S.session.meter) || [4, 4];
    const q = 4 / m[1], barLen = m[0] * q, pos = Math.max(0, HX.pos());
    const bar = Math.floor(pos / barLen) + 1;
    const beat = Math.floor(((pos % barLen) / q) * 100) / 100 + 1;
    return { bar, beat };
  }

  function playheadWholeBarBeat(refBpm) {
    const bpm = refBpm || (S.session && S.session.tempo) || 120;
    const secs = Math.max(0, HX.pos()) * 60 / bpm;
    const tm = HX.grid && typeof HX.grid.get === 'function' ? HX.grid.get() : null;
    if (tm && typeof tm.secToBeat === 'function' && typeof tm.beatToBar === 'function' && typeof tm.barToBeat === 'function' && typeof tm.meterAtBar === 'function') {
      const mb = Math.max(0, tm.secToBeat(secs));
      const bar = Math.max(1, Math.floor(tm.beatToBar(mb) + 1e-7));
      const m = tm.meterAtBar(bar);
      const beatQ = 4 / (m.den || 4);
      const beat = Math.max(1, Math.min(m.num || 4, Math.floor((mb - tm.barToBeat(bar)) / beatQ + 1e-6) + 1));
      return { bar, beat };
    }
    const pb = playheadBarBeat();
    return { bar: Math.max(1, pb.bar), beat: Math.max(1, Math.floor(pb.beat)) };
  }

  /* The view's time axis is measured in beats of the first tempo (js/tempogrid.js). When that tempo changes, recorded
     audio stays where it plays, so its place in those beats changes. MIDI and audio that follows the tempo move with
     the bars instead: they keep their beats here, and are read again from the engine (HX.tempo.settle). */
  function keepAudioInPlace(was, bpm) {
    if (!(HX.mcp && HX.mcp.connected) || !(was > 0) || !(bpm > 0) || was === bpm) return;
    const k = bpm / was;
    for (const t of HX.allTracks()) {
      for (const c of (t && t.clips) || []) {
        if (!c || !c.real || c.kind !== 'audio' || c.followTempo) continue;
        for (const f of ['start', 'len', 'fadeIn', 'fadeOut', 'loopBaseLen']) if (typeof c[f] === 'number') c[f] *= k;
        if (c.pres > 0) c.pres /= k;                       // the drawn waveform is so many points a beat
      }
    }
    if (S.session.lengthBeats > 0 && k > 1) S.session.lengthBeats = Math.ceil((S.session.lengthBeats * k) / 4) * 4;
    if (HX.arrange) HX.arrange.dirty = true;
  }
  function applyLocalBpm(bpm) {
    const oldBpm = (S.session && S.session.tempo) || 120;
    const pos = HX.pos();
    const sec = (pos * 60) / oldBpm;
    S.session.tempo = bpm;
    keepAudioInPlace(oldBpm, bpm);
    const newBeat = (sec * bpm) / 60;
    if (T.playing) { T.anchorBeat = newBeat; T.anchorT = performance.now(); }
    else { T.stopBeat = newBeat; T.anchorBeat = newBeat; }
    const el = HX.$ && HX.$('#tempo');
    if (el) el.textContent = bpm.toFixed(2);
  }
  /* A song with more than one tempo: the readout is the tempo where the playhead is, the one a typed or dragged number
     changes. S.session.tempo stays the song's first tempo, which the view's time axis is measured in. */
  let previewHere = null;
  const manyTempos = () => !!(HX.grid && HX.grid.map && HX.grid.map.tempos.length > 1);
  function tempoHere() {
    if (previewHere !== null) return previewHere;
    if (!manyTempos()) return S.session.tempo;
    const v = HX.grid.get().bpmAt(HX.grid.music(HX.pos()) + 2e-4);
    return v > 0 && isFinite(v) ? Math.round(v * 100) / 100 : S.session.tempo;
  }
  function showTempoHere() {
    const el = HX.$ && HX.$('#tempo');
    if (!el || !S.session) return;
    const text = tempoHere().toFixed(2);
    if (el.textContent !== text) el.textContent = text;
  }
  HX.on('tempo-change', () => { if (manyTempos()) showTempoHere(); });
  async function reloadTempoGrid() {
    if (HX.grid) {
      if (HX.mcp && HX.mcp.connected && typeof HX.grid.load === 'function') {
        try { await HX.grid.load(); } catch (_) {}
      } else if (typeof HX.grid.set === 'function') {
        HX.grid.set(null);
      }
    }
    HX.emit('tempo-change', { tempo: S.session && S.session.tempo, meter: S.session && S.session.meter });
  }
  let tempoSyncPending = false;
  HX.on('meter-frame', (m) => {
    if (!m || typeof m.tempoBpm !== 'number' || !isFinite(m.tempoBpm) || !S.session || tempoSyncPending) return;
    if (HX.grid && HX.grid.knows ? !HX.grid.knows(m.tempoBpm) : Math.abs(m.tempoBpm - S.session.tempo) > 0.005) {
      tempoSyncPending = true;
      HX.tempo.changedElsewhere(m.tempoBpm).finally(() => { tempoSyncPending = false; });
    }
  });

  /* a live preview (drag or tap) remembers the tempo it started from, so a refused edit goes back to it */
  let previewBase = null;
  function previewBpm(bpm) {
    if (manyTempos()) { previewHere = bpm; showTempoHere(); return; }   // the bars move once the engine has it
    if (previewBase === null) previewBase = S.session.tempo;
    applyLocalBpm(bpm);
  }

  function applyLocalMeter(num, den) {
    S.session.meter = [num, den];
    S.session.sig = [num, den];
    const el = HX.$ && HX.$('#timeSig');
    if (el) el.textContent = num + ' / ' + den;
  }

  HX.tempo = {
    MIN_BPM, MAX_BPM, TAP_RESET_MS, TAP_MAX,
    parseBpm,
    parseMeter,
    playheadBarBeat,
    canEditTempo: () => !HX.mcp.connected || HX.mcp.has('tempo_set_points'),
    canEditMeter: () => !HX.mcp.connected || HX.mcp.has('tempo_set_meter'),
    applyLocalBpm,
    /* After the engine took a new tempo or time signature: the grid as the engine keeps it, and what moved with the bars
       (MIDI, audio that follows the tempo, markers, the loop) at its new place. */
    async settle() {
      await reloadTempoGrid();
      if (!(HX.mcp && HX.mcp.connected)) return;
      const moved = HX.allTracks().filter((t) => t && t.real && !t.isMaster && (t.clips || []).some((c) => c.kind === 'midi' || c.followTempo));
      if (moved.length && typeof HX.refreshRegions === 'function') await HX.refreshRegions(moved.map((t) => t.id), { fromEngineOp: true });
      if (HX.liveEngine && typeof HX.liveEngine.readMarkers === 'function') await HX.liveEngine.readMarkers();
    },
    /* the tempo was changed by someone else (the Assistant, a script): read the map, and take its first tempo */
    async changedElsewhere(reported) {
      const at = S.session;
      if (HX.grid && typeof HX.grid.load === 'function') { try { await HX.grid.load(); } catch (_) {} }
      if (S.session !== at || !at) return;
      const first = (HX.grid && HX.grid.firstBpm && HX.grid.firstBpm()) || Math.round(Number(reported) * 100) / 100;
      if (first > 0 && Math.abs(first - at.tempo) > 0.005) applyLocalBpm(first);
      await HX.tempo.settle();
    },
    previewBpm,
    here: tempoHere,
    showHere: showTempoHere,
    endPreview: () => { previewBase = null; if (previewHere !== null) { previewHere = null; showTempoHere(); } },

    async setBpm(raw, opts) {
      const bpm = parseBpm(raw);
      if (bpm === null) {
        HX.toast('Tempo must be between ' + MIN_BPM + ' and ' + MAX_BPM + ' BPM', 3000);
        return false;
      }
      /* the tempo before any live preview: a refused or skipped edit goes back to it */
      const before = previewBase !== null ? previewBase : S.session.tempo;
      HX.tempo.endPreview();
      const fromEmptyDrop = !!(opts && opts.fromEmptyDrop);
      if (!HX.mcp.connected) {
        applyLocalBpm(bpm);
        if (!fromEmptyDrop && S.session) S.session._userSetTempo = true;
        await reloadTempoGrid();
        if (HX.sync && HX.sync.state && HX.sync.state.linkEnabled && HX.sync.canLinkTempo()) {
          HX.sync.setLinkTempo(bpm).catch(() => {});
        }
        HX.log('mock', 'tempo ' + bpm + ' (the demo song: nothing is sent)');
        return true;
      }
      if (!HX.mcp.has('tempo_set_points')) {
        applyLocalBpm(before);
        HX.toast('Tempo editing is not yet available in Studio.', 3600);
        return false;
      }
      if (busy()) { applyLocalBpm(before); return false; }
      /* chosen from the moment it is typed: an automatic tempo still on its way (js/regions.js) must not replace it */
      const chosen = S.session, wasChosen = !!chosen._userSetTempo;
      const edit = !fromEmptyDrop && HX.tempoEdit ? HX.tempoEdit({ tempo: before, userSetTempo: wasChosen }) : null;
      let sent = null;
      if (!fromEmptyDrop) chosen._userSetTempo = true;
      try {
        let pts = [];
        if (HX.mcp.has('tempo_get_map')) {
          const map = await HX.mcp.call('tempo_get_map', {}, { quiet: true });
          pts = (map && Array.isArray(map.tempos)) ? map.tempos : [];
        }
        const recordAtPlayhead = !!(T.rec || (opts && opts.atPlayhead));
        const curBB = recordAtPlayhead ? playheadWholeBarBeat(before) : null;
        if (recordAtPlayhead && curBB && (curBB.bar > 1 || curBB.beat > 1)) {
          /* Arrangement Record: write a tempo change at the playhead bar/beat without overwriting bar 1|1|0 */
          sent = await HX.mcp.call('tempo_set_points', {
            points: [{ bar: curBB.bar, beat: curBB.beat, bpm }],
            mode: 'replace-range',
          });
          if (S.session.tempo !== before) applyLocalBpm(before);   // the song still begins with the tempo it had
        } else if (pts.length > 1) {
          /* the tempo point in effect at the playhead (the playhead's seconds at the tempo before the preview), changed
             where it is: a replace-range with no range touches only that beat, so every other point stays */
          const secs = Math.max(0, HX.pos()) * 60 / before;
          let at = pts[0];
          for (const p of pts) if (typeof p.time === 'number' && p.time <= secs + 1e-6) at = p;
          const b = at.bbt || { bar: 1, beat: 1 };
          const point = { bar: b.bar || 1, beat: b.beat || 1, bpm };
          if (at.ramped && typeof at.bpmEnd === 'number') point.bpm_end = at.bpmEnd;
          sent = await HX.mcp.call('tempo_set_points', { points: [point], mode: 'replace-range' });
          if (at === pts[0]) applyLocalBpm(bpm);
          HX.toast('Tempo set to ' + bpm.toFixed(2) + ' BPM from bar ' + point.bar + ' (this song has more than one tempo: only the one at the playhead changed)', 4200);
        } else {
          sent = await HX.mcp.call('tempo_set_points', {
            points: [{ bar: 1, beat: 1, bpm }],
            mode: 'replace-all',
          });
          applyLocalBpm(bpm);
        }
        if (!fromEmptyDrop && S.session) S.session._userSetTempo = true;
        if (edit) edit.sent('Tempo: ' + Math.round(bpm * 100) / 100 + ' BPM', sent, 'set tempo map');
        if (HX.sync && HX.sync.state && HX.sync.state.linkEnabled && HX.sync.canLinkTempo()) {
          HX.sync.setLinkTempo(bpm).catch(() => {});
        }
        await HX.tempo.settle();
        if (edit) edit.shown();
        if (HX.auto && HX.auto.tempo && HX.auto.tempo.shown) HX.auto.loadTempo().catch(() => {});
        return true;
      } catch (e) {
        chosen._userSetTempo = wasChosen;
        applyLocalBpm(before);
        HX.toast('Could not set tempo: ' + e.message, 4000);
        return false;
      }
    },

    async setMeter(raw, barOverride, opts) {
      const m = parseMeter(raw);
      if (!m) {
        HX.toast('Time signature must be like 4/4 (1–99 beats, note value 1, 2, 4, 8 or 16)', 3600);
        return false;
      }
      const [num, den] = m;
      const fromEmptyDrop = !!(opts && opts.fromEmptyDrop);
      /* the transport's field sets bar 1 normally, or the playhead bar while Arrangement Record is active */
      const home = HX.grid && typeof HX.grid.pickup === 'function' && HX.grid.pickup() ? 2 : 1;   // after a pickup the song's own time signature starts at bar 2
      const bar = barOverride != null ? barOverride : (T.rec ? playheadWholeBarBeat().bar : home);
      if (!HX.mcp.connected) {
        applyLocalMeter(num, den);
        if (!fromEmptyDrop && S.session) S.session._userSetMeter = true;
        await reloadTempoGrid();
        HX.log('mock', 'tempo_set_meter ' + JSON.stringify({ bar, divisions_per_bar: num, note_value: den }));
        return true;
      }
      if (!HX.mcp.has('tempo_set_meter')) {
        HX.toast('Time signature editing is not yet available in Studio.', 3600);
        return false;
      }
      if (busy()) return false;
      const before = (S.session.meter || [4, 4]).slice();
      const chosen = S.session, wasChosen = !!chosen._userSetMeter;
      if (!fromEmptyDrop) chosen._userSetMeter = true;
      /* The whole song's time signature: one Undo, and in a song whose tempo changes every beat stays on the music. */
      const map = !fromEmptyDrop && bar === home && HX.grid && HX.grid.map;
      if (map && Array.isArray(map.meters) && HX.grid.pointsIn && HX.applyTempoMapToSession) {
        try {
          const meters = map.meters.map((x) => ({ bar: (x.bbt && x.bbt.bar) || x.bar || 1, divisions_per_bar: x.divisionsPerBar, note_value: x.noteValue }));
          const own = meters.find((x) => x.bar === bar);
          if (own) Object.assign(own, { divisions_per_bar: num, note_value: den });
          else meters.push({ bar, divisions_per_bar: num, note_value: den });
          const pts = HX.grid.pointsIn(meters);
          await HX.applyTempoMapToSession(pts, meters, S.session.tempo, { label: 'Time signature ' + num + '/' + den, chosen: { userSetTempo: !!chosen._userSetTempo, userSetMeter: true } });
          if (map.tempos.length > 1) HX.toast('Time signature set to ' + num + ' / ' + den + '. The beats stay on the music. If the bars start in the wrong place now: in Tempo Map choose ' + num + '/' + den + ', click where a bar starts, press This is 1, then Apply to session.', 9000);
          return true;
        } catch (e) {
          chosen._userSetMeter = wasChosen;
          applyLocalMeter(before[0], before[1]);
          HX.toast('Could not set time signature: ' + e.message, 4000);
          return false;
        }
      }
      const edit = !fromEmptyDrop && HX.tempoEdit ? HX.tempoEdit({ userSetMeter: wasChosen }) : null;
      try {
        const sent = await HX.mcp.call('tempo_set_meter', { bar, divisions_per_bar: num, note_value: den });
        if (bar === home) applyLocalMeter(num, den);
        if (!fromEmptyDrop && S.session) S.session._userSetMeter = true;
        if (edit) edit.sent('Time signature: ' + num + '/' + den + (bar > home ? ' at bar ' + bar : ''), sent, 'set meter');
        await reloadTempoGrid();
        if (edit) edit.shown();
        if (bar > home) HX.toast('Time signature set to ' + num + ' / ' + den + ' at bar ' + bar, 3000);
        return true;
      } catch (e) {
        chosen._userSetMeter = wasChosen;
        applyLocalMeter(before[0], before[1]);
        HX.toast('Could not set time signature: ' + e.message, 4000);
        return false;
      }
    },

    tap(nowMs) {
      const now = typeof nowMs === 'number' ? nowMs : performance.now();
      if (!HX.tempo.canEditTempo()) { HX.toast('Tempo editing is not yet available in Studio.', 3600); return { count: 0, bpm: null }; }
      if (tapTimes.length && now - tapTimes[tapTimes.length - 1] > TAP_RESET_MS) {
        tapTimes = [];
        tapPendingBpm = null;
        clearTimeout(tapTimer); tapTimer = null;
      }
      tapTimes.push(now);
      if (tapTimes.length > TAP_MAX) tapTimes.shift();

      const btn = HX.$ && HX.$('#btnTap');
      if (btn) {
        btn.classList.add('tapping');
        clearTimeout(tapFlashTimer);
        tapFlashTimer = setTimeout(() => btn.classList.remove('tapping'), 140);
      }

      if (tapTimes.length < 2) return { count: tapTimes.length, bpm: null };
      const avgMs = (tapTimes[tapTimes.length - 1] - tapTimes[0]) / (tapTimes.length - 1);
      if (avgMs <= 0) return { count: tapTimes.length, bpm: null };
      const bpm = parseBpm(60000 / avgMs);
      if (bpm === null) return { count: tapTimes.length, bpm: null };

      previewBpm(bpm);
      tapPendingBpm = bpm;
      clearTimeout(tapTimer);
      const delay = Math.min(1800, Math.max(800, Math.round(avgMs * 1.5)));
      tapTimer = setTimeout(() => HX.tempo.flushTap(), delay);
      return { count: tapTimes.length, bpm };
    },

    flushTap() {
      clearTimeout(tapTimer); tapTimer = null;
      if (tapPendingBpm == null) return Promise.resolve(false);
      const bpm = tapPendingBpm;
      tapPendingBpm = null;
      /* fewer than 4 taps (a stray press of T, say) changes nothing: the preview goes back */
      if (tapTimes.length < TAP_MIN) {
        if (previewBase !== null) applyLocalBpm(previewBase);
        HX.tempo.endPreview();
        HX.toast('Tap at least ' + TAP_MIN + ' times to set the tempo', 2600);
        return Promise.resolve(false);
      }
      return HX.tempo.setBpm(bpm);
    },

    resetTap() {
      tapTimes = [];
      tapPendingBpm = null;
      clearTimeout(tapTimer); tapTimer = null;
    },
  };
})();
