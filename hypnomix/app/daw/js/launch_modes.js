/* HypnoMix · Session View Launch Modes (Trigger, Gate, Toggle, Repeat), Legato,
   Held-Slot Lifecycle & Non-Clashing Session Keyboard Shortcuts. */
(function () {
  'use strict';
  const HX = window.HX || (window.HX = {});
  const L = HX.launch;
  if (!L || !L._internal) return;
  const I = L._internal;
  const S = I.S;

  /* Live-like quantization shortcuts scoped strictly to Session view via Alt+Shift+6..0 (never hijacks Cmd+digit) */
  L.QUANT_SHORTCUTS = { '6': 'sixteenth', '7': 'eighth', '8': 'beat', '9': 'bar', '0': 'none' };
  const CODE_TO_DIGIT = { Digit6: '6', Digit7: '7', Digit8: '8', Digit9: '9', Digit0: '0' };

  /* User-owned launch modes & legato, persisted per-session (engine mutations NEVER overwrite user mode) */
  const userSlotModes = Object.create(null);
  const slotLegato = Object.create(null);
  const heldSlots = new Map();

  function persistModeState() {
    const modesCopy = Object.assign({}, userSlotModes);
    const legatoCopy = Object.assign({}, slotLegato);
    if (S.session) { S.session.clipLaunchModes = modesCopy; S.session.clipLegato = legatoCopy; }
    I.writePersistedSession({ clipLaunchModes: modesCopy, clipLegato: legatoCopy });
  }

  function hydrateModeState() {
    for (const k of Object.keys(userSlotModes)) delete userSlotModes[k];
    for (const k of Object.keys(slotLegato)) delete slotLegato[k];
    const saved = I.readPersistedSession();
    if (saved.clipLaunchModes && typeof saved.clipLaunchModes === 'object') Object.assign(userSlotModes, saved.clipLaunchModes);
    if (S.session && S.session.clipLaunchModes) Object.assign(userSlotModes, S.session.clipLaunchModes);
    if (saved.clipLegato && typeof saved.clipLegato === 'object') Object.assign(slotLegato, saved.clipLegato);
    if (S.session && S.session.clipLegato) Object.assign(slotLegato, S.session.clipLegato);
  }

  L._getExplicitSlotMode = function (trackId, slot) {
    const k = I.slotKey(trackId, slot);
    return Object.prototype.hasOwnProperty.call(userSlotModes, k) && I.VALID_MODE.has(userSlotModes[k]) ? userSlotModes[k] : null;
  };

  /* User's stored mode ALWAYS takes priority over engine launchStyle (Repeat stays Repeat forever) */
  L.getSlotLaunchMode = function (trackId, slot) {
    const k = I.slotKey(trackId, slot);
    if (Object.prototype.hasOwnProperty.call(userSlotModes, k) && I.VALID_MODE.has(userSlotModes[k])) return userSlotModes[k];
    const dc = I.findDemoClip(trackId, slot);
    if (dc && dc.launch && I.VALID_MODE.has(dc.launch.mode)) return dc.launch.mode;
    if (HX.cues && typeof HX.cues.slot === 'function') {
      const cs = HX.cues.slot(trackId, slot);
      const raw = cs && !cs.empty ? (cs.launchStyle || cs.launch_style) : null;
      if (raw && I.FROM_ENGINE_STYLE[raw]) return I.FROM_ENGINE_STYLE[raw];
    }
    return 'trigger';
  };

  L.setSlotLaunchMode = async function (trackId, slot, mode) {
    const norm = I.FROM_ENGINE_STYLE[mode] || (I.VALID_MODE.has(mode) ? mode : null);
    if (!norm) return null;
    userSlotModes[I.slotKey(trackId, slot)] = norm;
    persistModeState();
    const engineStyle = I.ENGINE_STYLE_MAP[norm] || 'retrigger';
    const dc = I.findDemoClip(trackId, slot);
    if (dc) dc.launch = Object.assign(L.getClipConfig(dc), { mode: norm });
    if (HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function' && (!HX.mcp.has || HX.mcp.has('cue_set_props'))) {
      if (typeof HX.bumpGridEditGen === 'function') HX.bumpGridEditGen();
      try {
        const r = await HX.mcp.call('cue_set_props', { track_id: trackId, slot, launch_style: engineStyle }, { quiet: true });
        const cs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null;
        if (cs) cs.launchStyle = engineStyle;
        if (typeof HX.bumpGridEditGen === 'function') HX.bumpGridEditGen();
        if (HX.cues && typeof HX.cues.kick === 'function') HX.cues.kick();
        if (HX.emit) HX.emit('cues-structure');
        return r;
      } catch (_) { return null; }
    }
    return { mode: norm, launchStyle: engineStyle };
  };

  L.getSlotLegato = function (trackId, slot) {
    const k = I.slotKey(trackId, slot);
    if (Object.prototype.hasOwnProperty.call(slotLegato, k)) return !!slotLegato[k];
    const cs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null;
    if (cs && typeof cs.legato === 'boolean') return cs.legato;
    const dc = I.findDemoClip(trackId, slot);
    return !!(dc && dc.launch && dc.launch.legato);
  };

  L.setSlotLegato = async function (trackId, slot, on) {
    const val = !!on;
    slotLegato[I.slotKey(trackId, slot)] = val;
    persistModeState();
    const cs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null;
    if (cs) cs.legato = val;
    const dc = I.findDemoClip(trackId, slot);
    if (dc) dc.launch = Object.assign(L.getClipConfig(dc), { legato: val });
    if (HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function' && (!HX.mcp.has || HX.mcp.has('cue_set_props')) && I.state.engineSupportsLegato !== false) {
      try {
        await HX.mcp.call('cue_set_props', { track_id: trackId, slot, legato: val }, { quiet: true });
        I.state.engineSupportsLegato = true;
      } catch (e) {
        if (/Nothing to set|legato/i.test(String((e && e.message) || ''))) I.state.engineSupportsLegato = false;
      }
    }
    if (HX.emit) HX.emit('slot-legato', { trackId, slot, legato: val });
    return val;
  };

  function repeatIntervalMs(trackId, slot) {
    const effQ = L.getEffectiveQuantize(trackId, slot);
    const meter = (S.session && (S.session.meter || S.session.timeSig)) || [4, 4];
    const num = Number(meter[0]), den = Number(meter[1]);
    // A malformed meter (string "6/8", 0, NaN) made bpb NaN and the repeat interval fall back silently;
    // non-4/4 meters are in quarter-note beats (6/8 → 3, 7/8 → 3.5).
    const bpb = Math.max(1, (Number.isFinite(num) && num > 0 ? num : 4) * (4 / (Number.isFinite(den) && den > 0 ? den : 4)));
    const bpm = (S.session && Number.isFinite(Number(S.session.tempo)) && S.session.tempo > 0) ? Number((HX.grid && HX.grid.playedTempo ? HX.grid.playedTempo() : S.session.tempo)) : 120;
    return Math.max(60, Math.round((L.quantizeToBeats(effQ === 'none' ? 'sixteenth' : effQ, bpb) * 60000) / bpm));
  }

  function isSlotActiveOnEngine(trackId, slot) {
    const cs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null;
    return !!(cs && !cs.empty && (cs.queued || cs.state === 'running' || cs.state === 'waiting_to_start' || cs.state === 'waiting_for_retrigger'));
  }

  function isSlotDeactivated(trackId, slot, slotEl) {
    if (typeof HX.isSlotDeactivated === 'function' && HX.isSlotDeactivated(trackId, slot)) return true;
    if (slotEl && slotEl.classList && slotEl.classList.contains('deactivated')) return true;
    if (typeof document !== 'undefined' && document && typeof document.querySelector === 'function') {
      const el = document.querySelector('#viewSession .slot.clip[data-key="' + I.slotKey(trackId, slot) + '"]');
      if (el && el.classList && el.classList.contains('deactivated')) return true;
    }
    const cs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null;
    return !!(cs && (cs.deactivated || cs.cueIsolated || cs.cue_isolated));
  }

  async function ensureTransportRolling() {
    if ((HX.cues && HX.cues.rolling) || (HX.T && HX.T.playing)) return;
    if (typeof HX.play === 'function') HX.play(undefined, { fromSession: true });
    else if (HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function' && (!HX.mcp.has || HX.mcp.has('transport_play'))) {
      try { await HX.mcp.call('transport_play', {}, { quiet: true }); } catch (_) {}
    }
  }

  async function sendCueUnbangOrStop(trackId, slot) {
    const eng = !!(HX.cues && typeof HX.cues.available === 'function' ? HX.cues.available() : (HX.mcp && HX.mcp.connected));
    if (!eng) {
      if (typeof HX.stopTrackClip === 'function') HX.stopTrackClip(trackId);
      return { stopped: true, mode: 'demo' };
    }
    const unbangTool = I.hasAdvertisedTool('cue_unbang') ? 'cue_unbang' : I.hasAdvertisedTool('cue_release') ? 'cue_release' : null;
    if (unbangTool) {
      try {
        const r = await HX.mcp.call(unbangTool, { track_id: trackId, slot }, { quiet: true });
        if (HX.cues && typeof HX.cues.kick === 'function') HX.cues.kick();
        return r;
      } catch (_) {}
    }
    const stopNow = L.getEffectiveQuantize(trackId, slot) === 'none';
    if (typeof HX.stopTrackClip === 'function') {
      const r = await HX.stopTrackClip(trackId, stopNow ? { now: true } : undefined);
      if (HX.cues && typeof HX.cues.kick === 'function') HX.cues.kick();
      return r;
    }
    const r = await HX.mcp.call('cue_stop', { track_id: trackId, now: stopNow }, { quiet: true });
    if (HX.cues && typeof HX.cues.kick === 'function') HX.cues.kick();
    return r;
  }

  async function fireEngineLaunch(trackId, slot, opts) {
    const o = opts || {}, extra = {};
    if (typeof o.velocity === 'number' && Number.isFinite(o.velocity)) extra.velocity = Math.max(0, Math.min(1, o.velocity));
    if (o.legato && I.state.engineSupportsLegato === true) extra.legato = true;
    /* Route through cues.js HX.launch so Arrangement Record capture, Back to Arrangement & fromSession play all fire (M-01) */
    if (typeof HX.launch === 'function' && !HX.launch._hxLaunchStub) {
      const r = await HX.launch(trackId, slot, Object.keys(extra).length ? extra : undefined);
      if (HX.cues && typeof HX.cues.kick === 'function') HX.cues.kick();
      return r;
    }
    const args = Object.assign({ track_id: trackId, slot }, extra);
    const r = await HX.mcp.call('cue_launch', args, { quiet: true });
    if (HX.cues && typeof HX.cues.kick === 'function') HX.cues.kick();
    await ensureTransportRolling();
    return r;
  }

  function fireDemoLaunchWithLegato(trackId, slot, legato) {
    const prev = S.launched && S.launched[trackId] ? Object.assign({}, S.launched[trackId]) : null;
    const beat = typeof HX.pos === 'function' ? HX.pos() : 0;
    const res = typeof HX.launch === 'function' ? HX.launch(trackId, slot) : null;
    if (legato && prev && prev.scene !== slot && S.launched && S.launched[trackId]) {
      const cur = S.launched[trackId];
      const prevLen = prev.len > 0 ? prev.len : 4, newLen = cur.len > 0 ? cur.len : 4;
      cur.startBeat = beat - ((Math.max(0, beat - (prev.startBeat || 0)) % prevLen) % newLen);
      cur.legatoFrom = prev.scene;
      if (HX.emit) HX.emit('launch');
    }
    return res;
  }

  function stillHeld(holdKey, entry) { return !entry.released && heldSlots.get(holdKey) === entry; }

  /* Unified press entry point (Mouse, Keyboard, Key Map, MIDI).
     Registers Gate/Repeat held slots SYNCHRONOUSLY before any await (fixes F-05). */
  L.triggerSlotDown = async function (trackId, slot, opts) {
    const o = opts || {}, source = o.source || 'mouse';
    const eng = !!(HX.cues && typeof HX.cues.available === 'function' ? HX.cues.available() : false);
    const cs = eng && HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null;
    if (eng && (!cs || cs.empty)) return typeof HX.stopTrackClip === 'function' ? HX.stopTrackClip(trackId) : null;
    if (isSlotDeactivated(trackId, slot, o.el)) {
      if (typeof HX.toast === 'function') HX.toast('Clip is deactivated — press 0 to activate', 2000);
      return { blocked: true, reason: 'deactivated' };
    }

    const mode = L.getSlotLaunchMode(trackId, slot);
    const legato = L.getSlotLegato(trackId, slot);
    const holdKey = source + '|' + I.slotKey(trackId, slot);

    let holdEntry = null;
    if (mode === 'gate' || mode === 'repeat') {
      const prevHeld = heldSlots.get(holdKey);
      if (prevHeld && prevHeld.timer) clearInterval(prevHeld.timer);
      holdEntry = { trackId, slot, mode, source, timer: null, released: false, launched: false };
      heldSlots.set(holdKey, holdEntry);
    }

    if (eng) {
      await L.beforeSlotLaunch(trackId, slot);
      if (holdEntry && !stillHeld(holdKey, holdEntry)) return { cancelled: true, reason: 'released-before-launch' };
    }

    if (mode === 'toggle') {
      if (eng) {
        if (isSlotActiveOnEngine(trackId, slot)) return sendCueUnbangOrStop(trackId, slot);
        return fireEngineLaunch(trackId, slot, { velocity: o.velocity, legato });
      }
      if (S.launched && S.launched[trackId] && S.launched[trackId].scene === slot) {
        if (typeof HX.stopTrackClip === 'function') HX.stopTrackClip(trackId);
        return { toggled: 'off', trackId, slot };
      }
      return fireDemoLaunchWithLegato(trackId, slot, legato);
    }

    if (mode === 'trigger') {
      if (eng) {
        if (cs && cs.launchStyle !== 'retrigger' && (!HX.mcp.has || HX.mcp.has('cue_set_props'))) {
          try { await HX.mcp.call('cue_set_props', { track_id: trackId, slot, launch_style: 'retrigger' }, { quiet: true }); cs.launchStyle = 'retrigger'; } catch (_) {}
        }
        return fireEngineLaunch(trackId, slot, { velocity: o.velocity, legato });
      }
      return fireDemoLaunchWithLegato(trackId, slot, legato);
    }

    if (mode === 'gate') {
      if (!stillHeld(holdKey, holdEntry)) return { cancelled: true };
      holdEntry.launched = true;
      const res = eng ? await fireEngineLaunch(trackId, slot, { velocity: o.velocity, legato }) : fireDemoLaunchWithLegato(trackId, slot, legato);
      if (!stillHeld(holdKey, holdEntry)) { await sendCueUnbangOrStop(trackId, slot); return { stoppedAfterLateRelease: true }; }
      return res;
    }

    if (mode === 'repeat') {
      const hasNativeUnbang = eng && (I.hasAdvertisedTool('cue_unbang') || I.hasAdvertisedTool('cue_release'));
      if (eng) {
        /* Derive engine style without touching userSlotModes (Repeat stays Repeat forever!) */
        const wantStyle = hasNativeUnbang ? 'repeat' : 'retrigger';
        if (cs && cs.launchStyle !== wantStyle && (!HX.mcp.has || HX.mcp.has('cue_set_props'))) {
          try { await HX.mcp.call('cue_set_props', { track_id: trackId, slot, launch_style: wantStyle }, { quiet: true }); cs.launchStyle = wantStyle; } catch (_) {}
        }
        if (!stillHeld(holdKey, holdEntry)) return { cancelled: true };
        holdEntry.launched = true;
        const first = await fireEngineLaunch(trackId, slot, { velocity: o.velocity, legato });
        if (!stillHeld(holdKey, holdEntry)) { await sendCueUnbangOrStop(trackId, slot); return { stoppedAfterLateRelease: true }; }
        if (!hasNativeUnbang) {
          holdEntry.timer = setInterval(() => {
            if (!stillHeld(holdKey, holdEntry)) { clearInterval(holdEntry.timer); holdEntry.timer = null; return; }
            fireEngineLaunch(trackId, slot, { velocity: o.velocity, legato }).catch(() => {});
          }, repeatIntervalMs(trackId, slot));
        }
        return first;
      }
      holdEntry.launched = true;
      const first = fireDemoLaunchWithLegato(trackId, slot, legato);
      holdEntry.timer = setInterval(() => {
        if (!stillHeld(holdKey, holdEntry)) { clearInterval(holdEntry.timer); holdEntry.timer = null; return; }
        fireDemoLaunchWithLegato(trackId, slot, legato);
      }, repeatIntervalMs(trackId, slot));
      return first;
    }

    return eng ? fireEngineLaunch(trackId, slot, { velocity: o.velocity, legato }) : fireDemoLaunchWithLegato(trackId, slot, legato);
  };

  L.triggerSlotUp = async function (trackId, slot, opts) {
    const source = (opts && opts.source) || 'mouse';
    const holdKey = source + '|' + I.slotKey(trackId, slot);
    const entry = heldSlots.get(holdKey);
    if (!entry) return null;
    entry.released = true;
    if (entry.timer) { clearInterval(entry.timer); entry.timer = null; }
    heldSlots.delete(holdKey);
    for (const other of heldSlots.values()) {
      if (other.trackId === trackId && other.slot === slot && !other.released) return null;
    }
    if ((entry.mode === 'gate' || entry.mode === 'repeat') && entry.launched) return sendCueUnbangOrStop(trackId, slot);
    return null;
  };

  L.releaseAllHeldSlots = function () {
    const entries = Array.from(heldSlots.values());
    for (let i = 0; i < entries.length; i++) L.triggerSlotUp(entries[i].trackId, entries[i].slot, { source: entries[i].source });
  };

  /* Pointer-only release: a pointercancel / lostpointercapture anywhere (e.g. finishing a fader drag) used to
     release EVERY held slot, cutting off Gate/Repeat clips held from the keyboard, Key Map or MIDI. */
  L.releaseHeldPointerSlots = function () {
    const entries = Array.from(heldSlots.values());
    for (let i = 0; i < entries.length; i++) {
      if (entries[i].source === 'mouse') L.triggerSlotUp(entries[i].trackId, entries[i].slot, { source: entries[i].source });
    }
  };

  /* ── Pointer-identity click suppression (no 1.5 s timer — fixes F-04) ── */
  let pendingClickSuppress = null;

  function armClickSuppress(key, pointerId) {
    if (pendingClickSuppress && pendingClickSuppress.clearTimer) clearTimeout(pendingClickSuppress.clearTimer);
    pendingClickSuppress = { key, pointerId: pointerId != null ? pointerId : null, clearTimer: null };
  }

  function scheduleClickSuppressCleanup(entry) {
    if (!entry) return;
    if (entry.clearTimer) clearTimeout(entry.clearTimer);
    entry.clearTimer = setTimeout(() => { if (pendingClickSuppress === entry) pendingClickSuppress = null; }, 0);
  }

  function attachWindowMouseRelease(trackId, slot, suppressEntry) {
    if (typeof window === 'undefined' || !window.addEventListener) return;
    const done = () => {
      window.removeEventListener('pointerup', done, true);
      window.removeEventListener('mouseup', done, true);
      window.removeEventListener('pointercancel', done, true);
      window.removeEventListener('blur', done, true);
      L.triggerSlotUp(trackId, slot, { source: 'mouse' });
      scheduleClickSuppressCleanup(suppressEntry);
    };
    window.addEventListener('pointerup', done, true);
    window.addEventListener('mouseup', done, true);
    window.addEventListener('pointercancel', done, true);
    window.addEventListener('blur', done, true);
  }

  function shouldSelectOnLaunch() {
    return !(HX.settings && typeof HX.settings.get === 'function' && HX.settings.get('record_warp_launch', 'select_on_launch', true) === false);
  }

  L.bindSlotPointerEvents = function (el, trackId, slot) {
    if (!el || el._hxLaunchPointerBound) return;
    el._hxLaunchPointerBound = true;
    if (el.dataset) el.dataset.hxLaunchBound = '1';
    el.addEventListener('pointerdown', (e) => {
      if (e.button != null && e.button !== 0) return;
      if ((HX.midiMap && HX.midiMap.isMapMode && HX.midiMap.isMapMode()) || (HX.keyMap && HX.keyMap.isMode && HX.keyMap.isMode())) return;
      if (isSlotDeactivated(trackId, slot, el)) {
        armClickSuppress(I.slotKey(trackId, slot), e.pointerId);
        scheduleClickSuppressCleanup(pendingClickSuppress);
        L.triggerSlotDown(trackId, slot, { source: 'mouse', el });
        return;
      }
      if (shouldSelectOnLaunch() && typeof HX.select === 'function') {
        HX.select(trackId, 'cue:' + trackId + ':' + slot);
        if (typeof L.setSelectedScene === 'function') L.setSelectedScene(Number(slot));
        else if (typeof HX.emit === 'function') HX.emit('selected-scene', Number(slot));
      }
      armClickSuppress(I.slotKey(trackId, slot), e.pointerId);
      const token = pendingClickSuppress;
      L.triggerSlotDown(trackId, slot, { source: 'mouse', el });
      attachWindowMouseRelease(trackId, slot, token);
    });
  };

  function handleSessionPointerDown(e) {
    if (!e || (e.button != null && e.button !== 0)) return;
    if ((HX.midiMap && HX.midiMap.isMapMode && HX.midiMap.isMapMode()) || (HX.keyMap && HX.keyMap.isMode && HX.keyMap.isMode())) return;
    const tgt = e.target;
    if (!tgt || typeof tgt.closest !== 'function' || tgt.closest('.cue-x, .cue-rec-btn, .scene-fa-btn')) return;
    const slotEl = tgt.closest('#viewSession .slot.clip:not(.group-slot)');
    if (!slotEl || (slotEl.dataset && slotEl.dataset.hxLaunchBound === '1')) return;
    const parsed = I.parseSlotKey(slotEl.dataset && slotEl.dataset.key);
    if (!parsed) return;
    const hasSplitLaunchBtn = !!(slotEl.querySelector && slotEl.querySelector('.slot-launch'));
    if ((hasSplitLaunchBtn || (slotEl.dataset && slotEl.dataset.hxNameSelectOnly === '1')) && !tgt.closest('.slot-launch, .tri')) return;
    if (isSlotDeactivated(parsed.trackId, parsed.slot, slotEl)) {
      armClickSuppress(I.slotKey(parsed.trackId, parsed.slot), e.pointerId);
      scheduleClickSuppressCleanup(pendingClickSuppress);
      L.triggerSlotDown(parsed.trackId, parsed.slot, { source: 'mouse', el: slotEl });
      return;
    }
    if (shouldSelectOnLaunch() && typeof HX.select === 'function') {
      HX.select(parsed.trackId, 'cue:' + parsed.trackId + ':' + parsed.slot);
      if (typeof L.setSelectedScene === 'function') L.setSelectedScene(Number(parsed.slot));
      else if (typeof HX.emit === 'function') HX.emit('selected-scene', Number(parsed.slot));
    }
    armClickSuppress(I.slotKey(parsed.trackId, parsed.slot), e.pointerId);
    const token = pendingClickSuppress;
    L.triggerSlotDown(parsed.trackId, parsed.slot, { source: 'mouse', el: slotEl });
    attachWindowMouseRelease(parsed.trackId, parsed.slot, token);
  }

  function handleSessionClickSuppress(e) {
    if (!pendingClickSuppress) return;
    const tgt = e && e.target;
    if (!tgt || typeof tgt.closest !== 'function' || tgt.closest('.cue-x, .cue-rec-btn, .scene-fa-btn')) return;
    const slotEl = tgt.closest('#viewSession .slot.clip:not(.group-slot)');
    if (!slotEl || !slotEl.dataset || slotEl.dataset.key !== pendingClickSuppress.key) return;
    const hasSplitLaunchBtn = !!(slotEl.querySelector && slotEl.querySelector('.slot-launch'));
    if (hasSplitLaunchBtn && !tgt.closest('.slot-launch, .tri')) return;
    if (pendingClickSuppress.clearTimer) clearTimeout(pendingClickSuppress.clearTimer);
    pendingClickSuppress = null;
    if (typeof e.stopPropagation === 'function') e.stopPropagation();
    if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
  }

  /* ── Non-clashing Session-focused keyboard shortcuts ── */
  function isTypingTarget(el) {
    return !!(el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT' || el.isContentEditable));
  }

  function sessionHasFocus() {
    if (!S.ui || S.ui.view !== 'session') return false;
    const doc = typeof document !== 'undefined' ? document : null;
    if (!doc) return true;
    const act = doc.activeElement;
    return !act || act === doc.body || act === doc.documentElement || !!(typeof act.closest === 'function' && act.closest('#viewSession, .topbar, .transport'));
  }

  L.handleGlobalKeyDown = function (e) {
    if (!e || (HX.noEngineScreen && HX.noEngineScreen()) || (HX.modalOpen && HX.modalOpen()) || isTypingTarget(e.target)) return false;
    /* Never intercept Enter/Space/Shift+Enter/Alt+Shift+6..0 while Key Map or MIDI Map mode is active (R2-10) */
    if ((HX.keyMap && HX.keyMap.isMode && HX.keyMap.isMode()) || (HX.midiMap && HX.midiMap.isMapMode && HX.midiMap.isMapMode())) return false;
    const mod = !!(e.metaKey || e.ctrlKey);

    /* Never hijack Cmd+digit; use Alt+Shift+6..0 strictly while Session view has focus (fixes F-06) */
    if (!mod && e.altKey && e.shiftKey && sessionHasFocus()) {
      const digit = CODE_TO_DIGIT[e.code] || (Object.prototype.hasOwnProperty.call(L.QUANT_SHORTCUTS, e.key) ? e.key : null);
      if (digit && L.QUANT_SHORTCUTS[digit]) {
        const targetQ = L.QUANT_SHORTCUTS[digit];
        if (typeof e.preventDefault === 'function') e.preventDefault();
        if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
        L.setGlobalQuantize(targetQ);
        const lbl = L.quantLabel(targetQ);
        if (typeof HX.toast === 'function') HX.toast('Global Launch Quantization: ' + lbl, 1400);
        if (typeof HX.info === 'function') HX.info('Global Launch Quantization: ' + lbl);
        return true;
      }
    }

    /* Shift+Enter toggles Follow Actions ONLY in Session view when active keymap does not bind Shift+Enter to rename */
    if (!mod && !e.altKey && e.shiftKey && e.key === 'Enter' && !e.repeat && S.ui && S.ui.view === 'session') {
      if (!(HX.matchAction && HX.matchAction(e, 'rename')) && typeof L.toggleSelectedClipFollowAction === 'function') {
        if (L.toggleSelectedClipFollowAction()) {
          if (typeof e.preventDefault === 'function') e.preventDefault();
          if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
          return true;
        }
      }
    }

    /* Space ONLY launches focused clip when HX.keyboardFocus() is true — never hijacks Transport Play/Stop (fixes F-10) */
    if (!mod && !e.altKey && !e.shiftKey && (e.key === 'Enter' || e.key === ' ') && !e.repeat) {
      if (e.key === ' ' && typeof HX.keyboardFocus === 'function' && !HX.keyboardFocus()) return false;
      const act = typeof document !== 'undefined' && document ? document.activeElement : null;
      if (act && act.classList && act.classList.contains('slot') && act.classList.contains('clip') && !act.classList.contains('group-slot')) {
        const parsed = I.parseSlotKey(act.dataset && act.dataset.key);
        if (parsed) {
          if (typeof e.preventDefault === 'function') e.preventDefault();
          if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
          L.triggerSlotDown(parsed.trackId, parsed.slot, { source: 'kbd:' + e.key, el: act });
          return true;
        }
      }
    }
    return false;
  };

  L.handleGlobalKeyUp = function (e) {
    if (!e || (e.key !== 'Enter' && e.key !== ' ')) return false;
    const prefix = 'kbd:' + e.key + '|';
    for (const [k, entry] of Array.from(heldSlots.entries())) {
      if (k.startsWith(prefix)) L.triggerSlotUp(entry.trackId, entry.slot, { source: entry.source });
    }
    return false;
  };

  /* Enhance .cue-props with Global quantize (honest 1/32), user Launch Mode & Legato */
  L.enhanceCueProps = function (propsEl) {
    const doc = typeof document !== 'undefined' ? document : null;
    const root = propsEl || (doc && doc.querySelector ? doc.querySelector('.cue-props') : null);
    if (!root || !root.querySelector) return;
    const cid = S.ui && S.ui.clipId ? String(S.ui.clipId) : '';
    if (!cid.startsWith('cue:')) return;
    const rest = cid.slice(4), idx = rest.lastIndexOf(':');
    if (idx < 0) return;
    const tid = rest.slice(0, idx), n = Number(rest.slice(idx + 1));
    if (!Number.isFinite(n)) return;

    const sel = root.querySelector('#cuePropQuant');
    if (sel && !sel._hxGlobalQuantBound) {
      if (doc && typeof doc.createElement === 'function') {
        if (!sel.querySelector('option[value="global"]')) {
          const gOpt = doc.createElement('option');
          gOpt.value = 'global'; gOpt.textContent = 'Global (' + L.quantLabel(L.getGlobalQuantize()) + ')';
          sel.insertBefore(gOpt, sel.firstChild);
        }
        if (typeof I.syncQuantOptionElement === 'function') I.syncQuantOptionElement(sel, false);
      }
      sel.value = L.getSlotQuantize(tid, n);
      sel._hxGlobalQuantBound = true;
      sel.addEventListener('change', (ev) => {
        if (typeof ev.stopImmediatePropagation === 'function') ev.stopImmediatePropagation();
        L.setSlotQuantize(tid, n, sel.value);
      }, true);
    }

    const styleSel = root.querySelector('#cuePropStyle');
    if (styleSel && !styleSel._hxStyleBound) {
      const retrigOpt = styleSel.querySelector('option[value="retrigger"]');
      if (retrigOpt) retrigOpt.textContent = 'Trigger (retrigger)';
      const dispVal = I.ENGINE_STYLE_MAP[L.getSlotLaunchMode(tid, n)] || 'retrigger';
      if (styleSel.querySelector('option[value="' + dispVal + '"]')) styleSel.value = dispVal;
      styleSel._hxStyleBound = true;
      styleSel.addEventListener('change', (ev) => {
        if (typeof ev.stopImmediatePropagation === 'function') ev.stopImmediatePropagation();
        L.setSlotLaunchMode(tid, n, styleSel.value);
      }, true);
    }

    const gridEl = root.querySelector('.cue-props-grid');
    if (gridEl && doc && typeof doc.createElement === 'function' && !root.querySelector('#cuePropLegato')) {
      const box = doc.createElement('div');
      box.className = 'cue-prop';
      box.setAttribute('data-info', 'Legato: new clip takes over the previous clip\'s play position on this track');
      const lbl = doc.createElement('label'); lbl.setAttribute('for', 'cuePropLegato'); lbl.textContent = 'Legato';
      const cb = doc.createElement('input'); cb.id = 'cuePropLegato'; cb.type = 'checkbox'; cb.setAttribute('data-prop', 'legato'); cb.checked = L.getSlotLegato(tid, n);
      cb.addEventListener('change', () => L.setSlotLegato(tid, n, cb.checked));
      box.appendChild(lbl); box.appendChild(cb); gridEl.appendChild(box);
    }

    if (typeof L._enhanceCuePropsFollow === 'function') L._enhanceCuePropsFollow(root, tid, n);
  };
  L.enhanceCuePropsQuant = L.enhanceCueProps;

  I.ensureTransportRolling = ensureTransportRolling;
  I.remapModeMaps = function (mapRow, copyFromTo) {
    if (typeof I.remapSlotKeyMap === 'function') { I.remapSlotKeyMap(userSlotModes, mapRow, copyFromTo); I.remapSlotKeyMap(slotLegato, mapRow, copyFromTo); persistModeState(); }
  };
  I.batchMoveModeSlots = function (moves, copy) {
    if (typeof I.batchMoveSlotKeyMap === 'function') { I.batchMoveSlotKeyMap(userSlotModes, moves, copy); I.batchMoveSlotKeyMap(slotLegato, moves, copy); persistModeState(); }
  };
  I.captureModeMaps = () => ({ modes: Object.assign({}, userSlotModes), legato: Object.assign({}, slotLegato) });
  I.restoreModeMaps = (m) => {
    for (const k of Object.keys(userSlotModes)) delete userSlotModes[k];
    for (const k of Object.keys(slotLegato)) delete slotLegato[k];
    if (m && m.modes) Object.assign(userSlotModes, m.modes);
    if (m && m.legato) Object.assign(slotLegato, m.legato);
    persistModeState();
  };
  hydrateModeState();

  /* Global release listeners (fixes F-03: Mouse, Keyboard, Key Map & MIDI all release on focus/visibility loss) */
  if (typeof window !== 'undefined' && window && typeof window.addEventListener === 'function') {
    window.addEventListener('blur', L.releaseAllHeldSlots, true);
    window.addEventListener('pointercancel', L.releaseHeldPointerSlots, true);
  }
  if (typeof document !== 'undefined' && document && typeof document.addEventListener === 'function') {
    document.addEventListener('visibilitychange', () => { if (document.hidden) L.releaseAllHeldSlots(); });
    document.addEventListener('lostpointercapture', L.releaseHeldPointerSlots, true);
    document.addEventListener('keydown', L.handleGlobalKeyDown, true);
    document.addEventListener('keyup', L.handleGlobalKeyUp, true);
    document.addEventListener('pointerdown', handleSessionPointerDown, true);
    document.addEventListener('click', handleSessionClickSuppress, true);
  }
  if (typeof HX.on === 'function') {
    HX.on('session', () => { L.releaseAllHeldSlots(); hydrateModeState(); });
    HX.on('live', hydrateModeState);
    /* Transport stopped (playing → stopped): a held Repeat clip's interval kept re-firing launches, and each
       engine launch calls ensureTransportRolling, so pressing Stop while holding a pad restarted playback. */
    let wasPlaying = !!(HX.T && HX.T.playing);
    HX.on('transport', () => {
      const playing = !!(HX.T && HX.T.playing) || !!(HX.cues && HX.cues.rolling);
      if (wasPlaying && !playing && heldSlots.size) L.releaseAllHeldSlots();
      wasPlaying = playing;
    });
    HX.on('cues-structure', () => { if (typeof queueMicrotask === 'function') queueMicrotask(() => L.enhanceCueProps()); else L.enhanceCueProps(); });
    HX.on('select', () => { if (typeof queueMicrotask === 'function') queueMicrotask(() => L.enhanceCueProps()); else L.enhanceCueProps(); });
  }
})();
