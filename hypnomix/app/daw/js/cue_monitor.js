/* HypnoMix · Headphone / Cue Monitoring & Master Monitor Control (HX.cueMon):
   - Ableton-style Solo-in-Place (SIP) vs Headphone Cue / PFL preview toggle
   - Hardware stereo output pair discovery via io_list_hardware { direction: 'output' }
   - Safe, zero-feedback dedicated "Cue / Phones" stereo bus routing (buses_add +
     route_disconnect_output + route_connect_output exclusive) following streamout.js
   - Cue volume (-48..+6 dB), Cue mute, Cue/Main headphone mix (0..1), Dim (-12/-18/-24 dB),
     Metronome output routing (master / cue / both), and real Mono compatibility check
   - Unified per-track input monitoring helper (track_set_monitoring) + compact Mixer/Arrange UI
   - Compact Master strip Cue section (.cue-sec) safe at 145%–160% UI zoom */
(function () {
  'use strict';

  const HX = window.HX || (window.HX = {});
  const STORAGE_KEY = 'hx.cue_monitor';
  const CUE_BUS_NAME = 'Cue / Phones';
  const CLIENT_PREFIX = 'hypnomix:';

  const SOLO_MODES = ['sip', 'cue'];
  const METRO_OUTPUTS = ['master', 'cue', 'both'];
  const CLICK_SOUNDS = ['classic', 'wood', 'digital'];
  const CLICK_SUBDIVISIONS = ['quarter', 'eighth', 'sixteenth', 'triplet'];
  const DIM_OPTIONS = [-24, -18, -12];
  const MON_MODES = ['input', 'auto', 'disk'];
  const MON_CYCLE = ['auto', 'input', 'disk'];
  const MON_LABELS = { input: 'In', auto: 'Auto', disk: 'Off' };
  const METRO_LABELS = { master: 'Master', cue: 'Cue', both: 'Both' };

  const clamp = (v, a, b) => (v < a ? a : v > b ? b : v);
  const round1 = (v) => Math.round(v * 10) / 10;
  const round2 = (v) => Math.round(v * 100) / 100;
  const isConnected = () => !!(HX.mcp && HX.mcp.connected);
  const hasTool = (name) => isConnected() && (typeof HX.mcp.has !== 'function' || !!HX.mcp.has(name));

  function makeDefaultOutputs(liveTwoCh) {
    return [
      {
        id: '1-2',
        label: 'Out 1/2 (Master)',
        shortLabel: '1/2 Master',
        ports: ['system:playback_1', 'system:playback_2'],
        available: true,
      },
      {
        id: '3-4',
        label: liveTwoCh ? 'Out 3/4 (Headphones · 2-ch)' : 'Out 3/4 (Headphones)',
        shortLabel: liveTwoCh ? '3/4 (2-ch)' : '3/4 Cue',
        ports: ['system:playback_3', 'system:playback_4'],
        available: !liveTwoCh,
      },
    ];
  }

  function normalizePairId(raw) {
    if (raw == null) return '';
    let s = String(raw).trim();
    if (s.startsWith('out:')) s = s.slice(4);
    s = s.replace(/[–—/]/g, '-');
    return s;
  }

  function pairLabel(idx, n1, n2, customLabel) {
    if (customLabel) return customLabel;
    if (idx === 0) return 'Out ' + n1 + '/' + n2 + ' (Master)';
    if (idx === 1) return 'Out ' + n1 + '/' + n2 + ' (Headphones)';
    return 'Out ' + n1 + '/' + n2;
  }

  function pairShortLabel(idx, n1, n2) {
    if (idx === 0) return n1 + '/' + n2 + ' Master';
    if (idx === 1) return n1 + '/' + n2 + ' Cue';
    return n1 + '/' + n2;
  }

  function fmtCueDb(db) {
    if (db <= -48) return '-48.0 dB';
    const r = round1(db);
    return (r > 0 ? '+' : '') + r.toFixed(1) + ' dB';
  }

  /* ── State & localStorage persistence ── */
  const state = {
    soloMode: 'sip',
    cueOutPair: '1-2',
    cueVolumeDb: 0.0,
    cueMute: false,
    headphoneMix: 0.5,
    metronomeOutput: 'master',
    clickSound: 'classic',
    clickSubdivision: 'quarter',
    dimDb: -12,
    mono: false,
    defaultInputMonitoring: 'auto',
    hardwareOutputs: makeDefaultOutputs(false),
    hardwareChannelCount: 0,
    hasDedicatedCueOut: false,
    statusNote: '',
  };

  let cueBusId = null;
  let ensuringBusPromise = null;
  let prevDjWidth = null;
  let prevMasterMono = null; // { kind: 'plugin'|'pan', ... }
  const mountedMasterSections = new Set();

  function loadPersisted() {
    try {
      const raw = typeof localStorage !== 'undefined' && localStorage.getItem(STORAGE_KEY);
      if (!raw) return;
      const saved = JSON.parse(raw);
      if (!saved || typeof saved !== 'object') return;
      if (SOLO_MODES.includes(saved.soloMode)) state.soloMode = saved.soloMode;
      if (typeof saved.cueOutPair === 'string' && /^\d+-\d+$/.test(normalizePairId(saved.cueOutPair))) {
        state.cueOutPair = normalizePairId(saved.cueOutPair);
      }
      if (typeof saved.cueVolumeDb === 'number' && isFinite(saved.cueVolumeDb)) {
        state.cueVolumeDb = round1(clamp(saved.cueVolumeDb, -48, 6));
      }
      if (typeof saved.cueMute === 'boolean') state.cueMute = saved.cueMute;
      if (typeof saved.headphoneMix === 'number' && isFinite(saved.headphoneMix)) {
        state.headphoneMix = round2(clamp(saved.headphoneMix, 0, 1));
      }
      if (METRO_OUTPUTS.includes(saved.metronomeOutput)) state.metronomeOutput = saved.metronomeOutput;
      if (CLICK_SOUNDS.includes(saved.clickSound)) state.clickSound = saved.clickSound;
      if (CLICK_SUBDIVISIONS.includes(saved.clickSubdivision)) state.clickSubdivision = saved.clickSubdivision;
      if (DIM_OPTIONS.includes(Number(saved.dimDb))) state.dimDb = Number(saved.dimDb);
      if (typeof saved.mono === 'boolean') state.mono = saved.mono;
      if (saved.defaultInputMonitoring != null) {
        const normMon = normalizeMonitorMode(saved.defaultInputMonitoring);
        if (normMon) state.defaultInputMonitoring = normMon;
      }
    } catch (e) {}
  }

  function persist() {
    try {
      if (typeof localStorage === 'undefined') return;
      localStorage.setItem(STORAGE_KEY, JSON.stringify({
        soloMode: state.soloMode,
        cueOutPair: state.cueOutPair,
        cueVolumeDb: state.cueVolumeDb,
        cueMute: state.cueMute,
        headphoneMix: state.headphoneMix,
        metronomeOutput: state.metronomeOutput,
        clickSound: state.clickSound,
        clickSubdivision: state.clickSubdivision,
        dimDb: state.dimDb,
        mono: state.mono,
        defaultInputMonitoring: state.defaultInputMonitoring,
      }));
    } catch (e) {}
  }

  function getState() {
    return {
      soloMode: state.soloMode,
      cueOutPair: state.cueOutPair,
      cueVolumeDb: state.cueVolumeDb,
      cueMute: state.cueMute,
      headphoneMix: state.headphoneMix,
      metronomeOutput: state.metronomeOutput,
      clickSound: state.clickSound,
      clickSubdivision: state.clickSubdivision,
      dimDb: state.dimDb,
      mono: state.mono,
      defaultInputMonitoring: state.defaultInputMonitoring,
      hardwareOutputs: state.hardwareOutputs.map((p) => ({
        id: p.id,
        label: p.label,
        shortLabel: p.shortLabel || p.label,
        ports: (p.ports || []).slice(),
        available: p.available !== false,
      })),
      hardwareChannelCount: state.hardwareChannelCount,
      hasDedicatedCueOut: state.hasDedicatedCueOut,
      statusNote: state.statusNote,
      cueBusId: (findCueBus() && findCueBus().id) || cueBusId || null,
    };
  }

  function emitChange() {
    syncDomIndicators();
    if (HX.emit) HX.emit('cue-monitor', getState());
  }

  /* ── Hardware output discovery & stereo pair grouping ── */
  function parseHardwareOutputs(res, opts) {
    const isLive = !!(opts && opts.live);
    const raw = Array.isArray(res)
      ? res
      : (res && (res.outputs || res.playback || res.ports || res.hardwareOutputs)) || [];

    if (!raw.length) {
      const defaults = makeDefaultOutputs(false);
      return {
        pairs: defaults,
        channelCount: 0,
        hasDedicatedCueOut: false,
        statusNote: isLive ? 'No hardware outputs reported — using the Master’s 1/2' : '',
      };
    }

    let pairs = [];
    let channelCount = 0;

    if (raw[0] && Array.isArray(raw[0].ports)) {
      pairs = raw.map((p, idx) => {
        const n1 = idx * 2 + 1;
        const n2 = idx * 2 + 2;
        const id = normalizePairId(p.id) || (n1 + '-' + n2);
        const ports = p.ports.slice(0, 2);
        channelCount += ports.length;
        return {
          id,
          label: pairLabel(idx, n1, n2, p.label || p.name),
          shortLabel: p.shortLabel || pairShortLabel(idx, n1, n2),
          ports,
          available: p.available !== false,
        };
      });
    } else {
      const names = raw
        .map((p) => (typeof p === 'string' ? p : (p && (p.port || p.name || p.id)) || ''))
        .filter(Boolean);
      channelCount = names.length;
      for (let i = 0; i < names.length; i += 2) {
        const idx = Math.floor(i / 2);
        const l = names[i];
        const r = names[i + 1] || names[i];
        const n1 = i + 1;
        const n2 = i + 2;
        pairs.push({
          id: n1 + '-' + n2,
          label: pairLabel(idx, n1, n2),
          shortLabel: pairShortLabel(idx, n1, n2),
          ports: [l, r],
          available: true,
        });
      }
    }

    if (!pairs.length) {
      return {
        pairs: makeDefaultOutputs(false),
        channelCount: 0,
        hasDedicatedCueOut: false,
        statusNote: '',
      };
    }

    const hasDedicated = pairs.filter((p) => p.available !== false).length >= 2;
    let statusNote = '';

    // Ensure at least '1-2' and '3-4' options always appear, with clear note on 2-ch hardware
    if (!pairs.some((p) => p.id === '1-2')) {
      pairs.unshift(makeDefaultOutputs(false)[0]);
    }
    if (!pairs.some((p) => p.id === '3-4')) {
      pairs.push({
        id: '3-4',
        label: 'Out 3/4 (Headphones · 2-ch)',
        shortLabel: '3/4 (2-ch)',
        ports: ['system:playback_3', 'system:playback_4'],
        available: false,
      });
    }
    if (!hasDedicated && channelCount > 0 && channelCount <= 2) {
      statusNote = '2-ch hardware detected — Out 3/4 requires a 4+ ch interface (Cue shares the Master’s 1/2)';
    }

    return { pairs, channelCount, hasDedicatedCueOut: hasDedicated, statusNote };
  }

  async function refreshOutputs() {
    const connected = isConnected();
    if (hasTool('io_list_hardware')) {
      try {
        const res = await HX.mcp.call('io_list_hardware', { direction: 'output' }, { quiet: true });
        const parsed = parseHardwareOutputs(res, { live: true });
        state.hardwareOutputs = parsed.pairs;
        state.hardwareChannelCount = parsed.channelCount;
        state.hasDedicatedCueOut = parsed.hasDedicatedCueOut;
        state.statusNote = parsed.statusNote;
        emitChange();
        return state.hardwareOutputs;
      } catch (e) {
        if (HX.log) HX.log('err', 'cueMon io_list_hardware · ' + e.message);
      }
    }
    state.hardwareOutputs = makeDefaultOutputs(false);
    state.hardwareChannelCount = 0;
    state.hasDedicatedCueOut = false;
    state.statusNote = connected ? 'Hardware output list unavailable — using default outputs' : '';
    emitChange();
    return state.hardwareOutputs;
  }

  /* ── Safe Cue Bus discovery & zero-feedback routing (streamout.js pattern) ── */
  function isCueBus(t) {
    return !!(
      t &&
      !t.isMaster &&
      (t.isCueBus ||
        (cueBusId && String(t.id) === String(cueBusId)) ||
        (t.isReturn && /^Cue\s*\/\s*Phones( \d+)?$/i.test(t.name || '')))
    );
  }

  function findCueBus() {
    const sess = HX.S && HX.S.session;
    if (!sess) return null;
    return (
      (sess.returns || []).find(isCueBus) ||
      (sess.tracks || []).find(isCueBus) ||
      null
    );
  }

  async function readRouteOutputs(routeId) {
    if (!routeId || !hasTool('track_get_io')) return [];
    if (!/^[0-9]+$/.test(String(routeId))) return [];
    const io = await HX.mcp.call('track_get_io', { track_id: String(routeId) }, { quiet: true }).catch(() => null);
    if (!io || !Array.isArray(io.outputs)) return [];
    return io.outputs;
  }

  function flattenPorts(outputs) {
    return [].concat(...(outputs || []).map((c) => (Array.isArray(c) ? c : (c ? [c] : [])))).filter(Boolean);
  }

  async function disconnectMasterOutputs(busId) {
    if (!hasTool('route_disconnect_output')) return;
    const outs = await readRouteOutputs(busId);
    for (let ch = 0; ch < outs.length; ch++) {
      const chPorts = Array.isArray(outs[ch]) ? outs[ch] : (outs[ch] ? [outs[ch]] : []);
      for (const port of chPorts) {
        if (/\/audio_in\s+\d+$/i.test(String(port)) && /master/i.test(String(port))) {
          await HX.mcp.call('route_disconnect_output', {
            route_id: String(busId),
            channel: ch,
            port: String(port),
          }).catch(() => {});
        }
      }
    }
  }

  async function connectPairExclusive(busId, ports) {
    const res = [];
    for (let ch = 0; ch < 2; ch++) {
      res.push(await HX.mcp.call('route_connect_output', {
        route_id: String(busId),
        channel: ch,
        port: ports[ch] || ports[0],
        exclusive: true,
      }));
    }
    return res;
  }

  async function applyCueBusGain(busId, db) {
    if (!busId) return;
    const clamped = round1(clamp(db, -48, 6));
    const bus = findCueBus();
    if (bus && String(bus.id) === String(busId)) bus.faderDb = clamped;
    if (isConnected()) {
      if (hasTool('track_set_fader_db')) {
        await HX.mcp.call('track_set_fader_db', { id: String(busId), db: clamped });
      } else if (hasTool('track_set_gain')) {
        await HX.mcp.call('track_set_gain', { id: String(busId), db: clamped });
      }
    } else if (HX.log) {
      HX.log('mock', 'track_set_fader_db ' + JSON.stringify({ id: String(busId), db: clamped }));
    }
  }

  async function applyCueBusMute(busId, muted) {
    if (!busId) return;
    const bus = findCueBus();
    if (bus && String(bus.id) === String(busId)) bus.mute = !!muted;
    if (hasTool('track_set_mute')) {
      await HX.mcp.call('track_set_mute', { id: String(busId), value: !!muted });
    } else if (HX.log) {
      HX.log('mock', 'track_set_mute ' + JSON.stringify({ id: String(busId), value: !!muted }));
    }
  }

  async function _ensureCueBusInner(pairId) {
    const targetId = normalizePairId(pairId || state.cueOutPair) || '1-2';
    if (targetId === '1-2') {
      return findCueBus();
    }

    const connected = !!(HX.mcp && HX.mcp.connected);
    if (!connected) {
      return findCueBus();
    }

    // Refresh hardware outputs if we have not discovered them yet
    if (state.hardwareChannelCount === 0 && HX.mcp.has && HX.mcp.has('io_list_hardware')) {
      await refreshOutputs();
    }

    const chosen = state.hardwareOutputs.find((p) => p.id === targetId);
    if (!chosen || chosen.available === false || !chosen.ports || !chosen.ports.length) {
      state.statusNote = 'Out ' + targetId.replace('-', '/') + ' is not available on this audio interface (using the Master’s 1/2)';
      emitChange();
      return null;
    }

    // Never route the Cue bus to the exact same hardware ports Master plays to (prevents doubling/feedback)
    const master = HX.S && HX.S.session && HX.S.session.master;
    if (master && HX.mcp.has && HX.mcp.has('track_get_io')) {
      const masterPorts = flattenPorts(await readRouteOutputs(master.id));
      if (masterPorts.length && chosen.ports.some((p) => masterPorts.includes(p))) {
        state.statusNote = 'Out ' + targetId.replace('-', '/') + ' already feeds Master — choose a separate headphone pair';
        emitChange();
        return null;
      }
    }

    // Check existing Cue bus in session or engine tracks_list to avoid duplicates
    let existing = findCueBus();
    if (!existing && HX.mcp.has && HX.mcp.has('tracks_list')) {
      const tl = await HX.mcp.call('tracks_list', { includeHidden: false }, { quiet: true }).catch(() => null);
      const found = ((tl && tl.tracks) || []).find((r) => /^Cue\s*\/\s*Phones( \d+)?$/i.test(r.name || ''));
      if (found && found.id != null) {
        existing = { id: String(found.id), name: found.name, isReturn: true, isCueBus: true };
        cueBusId = existing.id;
      }
    }

    if (existing) {
      cueBusId = String(existing.id);
      existing.isCueBus = true;
      existing.cueOutPair = chosen.id;
      if (HX.mcp.has && HX.mcp.has('route_connect_output')) {
        await disconnectMasterOutputs(existing.id);
        await connectPairExclusive(existing.id, chosen.ports);
      }
      await applyCueBusGain(existing.id, state.cueVolumeDb).catch(() => {});
      await applyCueBusMute(existing.id, state.cueMute).catch(() => {});
      state.statusNote = '';
      emitChange();
      return existing;
    }

    if (!HX.mcp.has || !HX.mcp.has('buses_add')) {
      return null;
    }

    const added = await HX.mcp.call('buses_add', {
      type: 'audio',
      name: CUE_BUS_NAME,
      count: 1,
      inputChannels: 2,
      outputChannels: 2,
    });
    const made = added && added.created && added.created.routes && added.created.routes[0];
    let newBusId = added && (added.id || (added.ids && added.ids[0]) || (added.bus && added.bus.id) || (made && made.id));
    const busName = (made && made.name) || CUE_BUS_NAME;

    if (!newBusId && HX.mcp.has('tracks_list')) {
      const tl = await HX.mcp.call('tracks_list', { includeHidden: false }, { quiet: true }).catch(() => null);
      const found = ((tl && tl.tracks) || []).find((r) => r.name === busName || /^Cue\s*\/\s*Phones( \d+)?$/i.test(r.name || ''));
      newBusId = found && found.id;
    }
    if (!newBusId) throw new Error('the engine did not return the Cue / Phones bus');

    newBusId = String(newBusId);
    try {
      // Zero-feedback order: disconnect Cue bus from Master FIRST, then route exclusively to headphone pair
      await disconnectMasterOutputs(newBusId);
      if (HX.mcp.has('route_connect_output')) {
        await connectPairExclusive(newBusId, chosen.ports);
      }
    } catch (e) {
      // Rollback: never leave an unrouted or feedback-prone bus behind
      if (HX.mcp.has('track_remove')) {
        await HX.mcp.call('track_remove', { track_id: newBusId, confirm: true }).catch(() => {});
      }
      if (HX.liveEngine && HX.liveEngine.refresh) await HX.liveEngine.refresh().catch(() => {});
      throw e;
    }

    cueBusId = newBusId;
    await applyCueBusGain(newBusId, state.cueVolumeDb).catch(() => {});
    await applyCueBusMute(newBusId, state.cueMute).catch(() => {});

    if (HX.liveEngine && HX.liveEngine.refresh) {
      await HX.liveEngine.refresh().catch(() => {});
    }

    let bus = findCueBus();
    if (!bus) {
      bus = {
        id: newBusId,
        name: busName,
        kind: 'bus',
        isReturn: true,
        isCueBus: true,
        real: true,
        faderDb: state.cueVolumeDb,
        mute: state.cueMute,
        cueOutPair: chosen.id,
      };
      if (HX.S && HX.S.session && Array.isArray(HX.S.session.returns)) {
        HX.S.session.returns.push(bus);
      }
    } else {
      bus.isCueBus = true;
      bus.cueOutPair = chosen.id;
    }

    state.statusNote = '';
    emitChange();
    return bus;
  }

  function ensureCueBus(pairId) {
    if (ensuringBusPromise) return ensuringBusPromise;
    const p = _ensureCueBusInner(pairId).finally(() => {
      if (ensuringBusPromise === p) ensuringBusPromise = null;
    });
    ensuringBusPromise = p;
    return p;
  }

  /* ── Solo Mode (SIP vs Cue/PFL) ── */
  async function setSoloMode(mode) {
    if (!SOLO_MODES.includes(mode)) return state.soloMode;
    state.soloMode = mode;
    if (HX.S && HX.S.ui) HX.S.ui.soloMode = mode;
    persist();

    if (typeof document !== 'undefined' && document.body && document.body.classList) {
      document.body.classList.toggle('cue-solo-mode', mode === 'cue');
    }

    if (HX.mcp && HX.mcp.connected) {
      const engMode = mode === 'cue' ? 'pre_fader' : 'in_place';
      // Enable the Monitor Section BEFORE requesting pre_fader (PFL) solo mode so Ardour accepts it!
      if (mode === 'cue' && HX.mcp.has && HX.mcp.has('session_set_monitor_section')) {
        await HX.mcp.call('session_set_monitor_section', { on: true }).catch((e) => {
          if (HX.log) HX.log('err', 'session_set_monitor_section · ' + e.message);
        });
      }
      if (HX.mcp.has && HX.mcp.has('session_set_solo_mode')) {
        await HX.mcp.call('session_set_solo_mode', { mode: engMode }).catch((e) => {
          if (HX.log) HX.log('err', 'session_set_solo_mode · ' + e.message);
        });
      }
      if (mode === 'cue' && state.cueOutPair !== '1-2') {
        await ensureCueBus(state.cueOutPair).catch((e) => {
          if (HX.log) HX.log('err', 'ensureCueBus · ' + e.message);
        });
      }
    } else if (HX.log) {
      HX.log('mock', 'session_set_solo_mode ' + JSON.stringify({ mode: mode === 'cue' ? 'pre_fader' : 'in_place' }));
    }

    emitChange();
    return state.soloMode;
  }

  function toggleSoloMode() {
    return setSoloMode(state.soloMode === 'cue' ? 'sip' : 'cue');
  }

  /* ── Cue Volume, Mute, Output Pair, Headphone Mix, Metronome, Dim ── */
  /* a drag fires many volume changes: one engine call in flight, the latest value next (un-awaited parallel calls could
     land out of order and leave the bus at an earlier level); a refusal is shown, not only logged */
  let cueGainChain = null, cueGainNext = null, cueWarnAt = 0;
  function warnCue(what, e) {
    const msg = (e && e.message) || String(e || 'no reply');
    if (HX.log) HX.log('err', what + ' · ' + msg);
    if (HX.toast && Date.now() - cueWarnAt > 5000) { cueWarnAt = Date.now(); HX.toast('Headphone cue ' + what + ' not set: ' + msg, 3200); }
  }
  function sendCueGainLatest(busId, db) {
    cueGainNext = [busId, db];
    if (cueGainChain) return cueGainChain;
    cueGainChain = (async () => {
      while (cueGainNext) {
        const [id, v] = cueGainNext;
        cueGainNext = null;
        try { await applyCueBusGain(id, v); } catch (e) { warnCue('volume', e); }
      }
      cueGainChain = null;
    })();
    return cueGainChain;
  }

  async function setCueVolume(db) {
    const n = Number(db);
    if (!isFinite(n)) return state.cueVolumeDb;
    const clamped = round1(clamp(n, -48, 6));
    state.cueVolumeDb = clamped;
    persist();

    const bus = findCueBus();
    const targetId = (bus && bus.id) || cueBusId;
    if (targetId) {
      await sendCueGainLatest(targetId, clamped);
    } else if (HX.log && !(HX.mcp && HX.mcp.connected)) {
      HX.log('mock', 'cue_set_volume ' + JSON.stringify({ db: clamped }));
    }

    emitChange();
    return state.cueVolumeDb;
  }

  async function setCueMute(muted) {
    state.cueMute = !!muted;
    persist();
    const bus = findCueBus();
    const targetId = (bus && bus.id) || cueBusId;
    if (targetId) {
      await applyCueBusMute(targetId, state.cueMute).catch((e) => warnCue('mute', e));
    } else if (HX.log && !(HX.mcp && HX.mcp.connected)) {
      HX.log('mock', 'cue_set_mute ' + JSON.stringify({ mute: state.cueMute }));
    }
    emitChange();
    return state.cueMute;
  }

  function setHeadphoneMix(mix) {
    const n = Number(mix);
    if (!isFinite(n)) return state.headphoneMix;
    state.headphoneMix = round2(clamp(n, 0, 1));
    persist();
    emitChange();
    return state.headphoneMix;
  }

  async function setCueOutPair(pair) {
    const norm = normalizePairId(pair);
    if (!/^\d+-\d+$/.test(norm)) return state.cueOutPair;
    state.cueOutPair = norm;
    persist();

    const connected = !!(HX.mcp && HX.mcp.connected);
    if (connected) {
      if (norm !== '1-2') {
        await ensureCueBus(norm).catch((e) => {
          if (HX.log) HX.log('err', 'setCueOutPair · ' + e.message);
        });
      } else {
        const bus = findCueBus();
        const chosen = state.hardwareOutputs.find((p) => p.id === '1-2');
        if (bus && chosen && HX.mcp.has && HX.mcp.has('route_connect_output')) {
          bus.cueOutPair = '1-2';
          await connectPairExclusive(bus.id, chosen.ports).catch(() => {});
        }
        state.statusNote = '';
      }
    } else if (HX.log) {
      HX.log('mock', 'cue_set_out_pair ' + JSON.stringify({ pair: norm }));
    }

    emitChange();
    return state.cueOutPair;
  }

  function resolveClickOutputPorts(dest) {
    const mainPair = state.hardwareOutputs.find((p) => p.id === '1-2') || makeDefaultOutputs(false)[0];
    const cuePair = state.hardwareOutputs.find((p) => p.id === state.cueOutPair && p.available !== false) || mainPair;
    if (dest === 'cue') return (cuePair && cuePair.ports ? cuePair.ports.slice() : ['system:playback_1', 'system:playback_2']);
    if (dest === 'both') {
      const combined = [].concat(mainPair ? mainPair.ports : [], cuePair ? cuePair.ports : []);
      return Array.from(new Set(combined));
    }
    return (mainPair && mainPair.ports ? mainPair.ports.slice() : ['system:playback_1', 'system:playback_2']);
  }

  async function pushClickConfig() {
    const baseArgs = {
      enabled: !!(HX.T && HX.T.metro),
      gain_db: (HX.T && typeof HX.T.clickGainDb === 'number' && isFinite(HX.T.clickGainDb)) ? HX.T.clickGainDb : -12,
    };
    const extArgs = Object.assign({}, baseArgs, {
      output_ports: resolveClickOutputPorts(state.metronomeOutput),
      sound: state.clickSound,
      subdivision: state.clickSubdivision,
    });

    if (HX.mcp && HX.mcp.connected && HX.mcp.has && HX.mcp.has('transport_set_click')) {
      try {
        await HX.mcp.call('transport_set_click', extArgs);
      } catch (e) {
        // Older (<0.6.0) engines reject extended click args with -32602 "Unknown argument"; retry base args cleanly.
        if (e && (e.code === -32602 || /unknown argument/i.test(String(e.message || '')))) {
          await HX.mcp.call('transport_set_click', baseArgs).catch((err2) => {
            if (HX.log) HX.log('err', 'transport_set_click · ' + err2.message);
          });
        } else if (HX.log) {
          HX.log('err', 'transport_set_click · ' + e.message);
        }
      }
    } else if (HX.log) {
      HX.log('mock', 'transport_set_click ' + JSON.stringify(Object.assign({ output: state.metronomeOutput }, extArgs)));
    }
  }

  async function setMetronomeOutput(dest) {
    if (!METRO_OUTPUTS.includes(dest)) return state.metronomeOutput;
    state.metronomeOutput = dest;
    if (HX.T) HX.T.clickOutput = dest;
    persist();
    await pushClickConfig();
    emitChange();
    return state.metronomeOutput;
  }

  async function setMetronomeSound(sound) {
    const norm = String(sound || '').trim().toLowerCase();
    if (!CLICK_SOUNDS.includes(norm)) return state.clickSound;
    state.clickSound = norm;
    if (HX.T) HX.T.clickSound = norm;
    persist();
    await pushClickConfig();
    emitChange();
    return state.clickSound;
  }

  async function setMetronomeSubdivision(subdivision) {
    const norm = String(subdivision || '').trim().toLowerCase();
    if (!CLICK_SUBDIVISIONS.includes(norm)) return state.clickSubdivision;
    state.clickSubdivision = norm;
    if (HX.T) HX.T.clickSubdivision = norm;
    persist();
    await pushClickConfig();
    emitChange();
    return state.clickSubdivision;
  }

  function setDimDb(db) {
    const n = Number(db);
    if (!DIM_OPTIONS.includes(n)) return state.dimDb;
    state.dimDb = n;
    persist();

    // If Monitor DIM is currently engaged on Master, live-adjust the Master dim attenuation
    if (HX.S && HX.S.ui && HX.S.ui.monDim && HX.S.ui.monDimPrev != null && HX.S.session && HX.S.session.master && HX.live) {
      const m = HX.S.session.master;
      const dimmed = round1(clamp(HX.S.ui.monDimPrev + state.dimDb, -60, 6));
      HX.live({ trackId: m.id, param: 'fader' }, dimmed);
    }

    emitChange();
    return state.dimDb;
  }

  /* ── Real Mono Compatibility Check (with or without DJ Entrancer) ── */
  function findMasterWidthControl(master) {
    if (!master || !Array.isArray(master.devices)) return null;
    for (let di = 0; di < master.devices.length; di++) {
      const dev = master.devices[di];
      if (!dev) continue;
      const dName = (dev.name || '') + ' ' + (dev.kind || '') + ' ' + (dev.category || '');
      const isUtility = /stereo|utility|width|mono|imager|m\/s|mid.?side|entrancer/i.test(dName);
      const params = Array.isArray(dev.params) ? dev.params : [];
      for (let pi = 0; pi < params.length; pi++) {
        const p = params[pi];
        if (!p) continue;
        const pName = String(p.n || p.name || p.label || '');
        if (/\bmono\b/i.test(pName)) {
          return {
            deviceIndex: typeof dev.index === 'number' ? dev.index : di,
            paramIndex: typeof p.index === 'number' ? p.index : pi,
            param: p,
            kind: 'mono',
            monoVal: p.max != null ? p.max : 1,
            stereoVal: p.min != null ? p.min : 0,
          };
        }
        if (isUtility && /width|stereo/i.test(pName)) {
          return {
            deviceIndex: typeof dev.index === 'number' ? dev.index : di,
            paramIndex: typeof p.index === 'number' ? p.index : pi,
            param: p,
            kind: 'width',
            monoVal: p.min != null ? p.min : 0,
            stereoVal: p.v != null ? p.v : 1,
          };
        }
      }
    }
    return null;
  }

  async function setMono(on) {
    const next = typeof on === 'boolean' ? on : !state.mono;
    state.mono = next;
    if (HX.S && HX.S.ui) HX.S.ui.monMono = next;
    persist();

    if (typeof document !== 'undefined' && document.body && document.body.classList) {
      document.body.classList.toggle('mon-mono', next);
    }

    // 1. If DJ / Entrancer mode is active, drive width_mod
    let djHandled = false;
    if (HX.djState && typeof HX.djState === 'object') {
      if (next) {
        if (prevDjWidth == null) prevDjWidth = HX.djState.width_mod;
        HX.djState.width_mod = 0;
      } else if (prevDjWidth != null) {
        HX.djState.width_mod = prevDjWidth;
        prevDjWidth = null;
      }
      if (HX.djPushState) HX.djPushState();
      if (HX.renderDj) HX.renderDj();
      djHandled = !!(HX.S && HX.S.ui && HX.S.ui.view === 'dj');
    }

    // 2. Real engine mono check even when DJ Mode / Entrancer is NOT active
    if (HX.mcp && HX.mcp.connected && !djHandled) {
      const master = HX.S && HX.S.session && HX.S.session.master;
      if (master) {
        if (next) {
          const ctl = findMasterWidthControl(master);
          if (ctl && HX.mcp.has && HX.mcp.has('plugin_set_parameter_by_index_value')) {
            prevMasterMono = {
              kind: 'plugin',
              trackId: String(master.id),
              deviceIndex: ctl.deviceIndex,
              paramIndex: ctl.paramIndex,
              param: ctl.param,
              prevValue: ctl.param.v != null ? ctl.param.v : ctl.stereoVal,
            };
            ctl.param.v = ctl.monoVal;
            await HX.mcp.call('plugin_set_parameter_by_index_value', {
              id: String(master.id),
              pluginIndex: ctl.deviceIndex,
              parameterIndex: ctl.paramIndex,
              value: ctl.monoVal,
            }).catch((e) => { if (HX.log) HX.log('err', 'mono plugin · ' + e.message); });
          } else if (HX.mcp.has && HX.mcp.has('track_set_pan')) {
            const curPan = typeof master.pan === 'number' && isFinite(master.pan) ? master.pan : 0;
            prevMasterMono = { kind: 'pan', trackId: String(master.id), prevPan: curPan };
            master.pan = 0;
            await HX.mcp.call('track_set_pan', {
              id: String(master.id),
              position: 0.5,
            }).catch((e) => { if (HX.log) HX.log('err', 'mono pan · ' + e.message); });
          }
        } else if (prevMasterMono) {
          const saved = prevMasterMono;
          prevMasterMono = null;
          if (saved.kind === 'plugin' && HX.mcp.has && HX.mcp.has('plugin_set_parameter_by_index_value')) {
            if (saved.param) saved.param.v = saved.prevValue;
            await HX.mcp.call('plugin_set_parameter_by_index_value', {
              id: saved.trackId,
              pluginIndex: saved.deviceIndex,
              parameterIndex: saved.paramIndex,
              value: saved.prevValue,
            }).catch((e) => { if (HX.log) HX.log('err', 'stereo restore plugin · ' + e.message); });
          } else if (saved.kind === 'pan' && HX.mcp.has && HX.mcp.has('track_set_pan')) {
            master.pan = saved.prevPan;
            await HX.mcp.call('track_set_pan', {
              id: saved.trackId,
              position: clamp((1 - saved.prevPan) / 2, 0, 1),
            }).catch((e) => { if (HX.log) HX.log('err', 'stereo restore pan · ' + e.message); });
          }
        }
      }
    }

    emitChange();
    return state.mono;
  }

  /* ── Unified Track Input Monitoring (Mixer, Arrange, Record) ── */
  function normalizeMonitorMode(mode) {
    const m = String(mode || '').trim().toLowerCase();
    if (m === 'in' || m === 'input') return 'input';
    if (m === 'off' || m === 'disk') return 'disk';
    if (m === 'auto') return 'auto';
    return null;
  }

  async function setTrackMonitor(trackOrId, mode) {
    const norm = normalizeMonitorMode(mode);
    if (!norm) throw new Error('Invalid monitor mode: ' + mode + ' (expected input, auto, or disk)');
    const t = typeof trackOrId === 'object' && trackOrId
      ? trackOrId
      : (HX.track ? HX.track(trackOrId) : null);
    if (!t) throw new Error('Track not found for monitoring');

    t.monitor = norm;

    if (isConnected()) {
      if (hasTool('track_set_monitoring')) {
        await HX.mcp.call('track_set_monitoring', { track_id: String(t.id), mode: norm });
      }
    } else if (HX.log) {
      HX.log('mock', 'track_set_monitoring ' + JSON.stringify({ track_id: String(t.id), mode: norm }));
    }

    if (HX.emit) HX.emit('param', { trackId: t.id, param: 'monitor', value: norm });
    return { trackId: t.id, mode: norm };
  }

  /* ── Compact UI Styles (injected safely at top of <head> so app.css wins) ── */
  function ensureStyles() {
    if (typeof document === 'undefined' || !document.head || typeof document.createElement !== 'function') return;
    if (typeof document.getElementById === 'function' && document.getElementById('hx-cue-mon-style')) return;
    const st = document.createElement('style');
    st.id = 'hx-cue-mon-style';
    st.textContent = [
      '.cue-sec{padding:3px 5px;border-bottom:1px solid var(--line,#2c2e34);display:flex;flex-direction:column;gap:2px;min-width:0;box-sizing:border-box;font-size:10px;}',
      '.cue-sec *{box-sizing:border-box;min-width:0;}',
      '.cue-row{display:flex;align-items:center;gap:2px;width:100%;min-width:0;}',
      '.cue-mode-btn,.cue-click-btn,.cue-mute-btn{appearance:none;border:1px solid var(--line2,#3b3e46);background:var(--bg2,#1f2126);color:var(--tx1,#c7cbd4);border-radius:4px;cursor:pointer;font:inherit;line-height:1.1;min-height:18px;padding:1px 4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}',
      '.cue-mode-btn{flex:1 1 0;min-width:0;font-weight:600;text-align:center;}',
      '.cue-mode-btn.on{background:var(--bg3,#262930);background:color-mix(in srgb,var(--acc,#3b82f6) 22%,var(--bg3,#262930));color:var(--tx0,#f4f6fb);border-color:var(--acc,#3b82f6);}',
      '.cue-out-sel{width:100%;font:inherit;background:var(--bg1,#17191d);color:var(--tx0,#f4f6fb);border:1px solid var(--line2,#3b3e46);border-radius:4px;padding:1px 3px;min-width:0;overflow:hidden;text-overflow:ellipsis;}',
      '.cue-vol-row{display:flex;align-items:center;gap:2px;width:100%;}',
      '.cue-mute-btn{flex:none;padding:1px 4px;font-weight:600;}',
      '.cue-mute-btn.on{background:var(--bg3,#262930);background:color-mix(in srgb,var(--warn,#f59e0b) 24%,var(--bg3,#262930));color:var(--warn,#f59e0b);border-color:var(--warn,#f59e0b);}',
      '.cue-vol-val{flex:1 1 auto;text-align:center;padding:1px 3px;border-radius:4px;border:1px solid var(--line,#2c2e34);background:var(--bg1,#17191d);color:var(--tx0,#f4f6fb);cursor:ns-resize;-webkit-user-select:none;user-select:none;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}',
      '.cue-vol-val.muted{opacity:0.5;text-decoration:line-through;}',
      '.cue-click-btn{width:100%;text-align:center;font-size:9.5px;}',
      '.cue-click-btn.is-cue,.cue-click-btn.is-both{border-color:var(--acc,#3b82f6);border-color:color-mix(in srgb,var(--acc,#3b82f6) 55%,var(--line2,#3b3e46));color:var(--tx0,#f4f6fb);}',
      '.cue-mon-row{display:flex;align-items:center;gap:2px;width:100%;}',
      '.cue-mon-btn{flex:1 1 0;min-width:0;min-height:18px;appearance:none;border:1px solid var(--line2,#3b3e46);background:var(--bg2,#1f2126);color:var(--tx1,#c7cbd4);border-radius:4px;cursor:pointer;font:inherit;font-weight:600;line-height:1.1;padding:1px 3px;text-align:center;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}',
      '.cue-mon-btn.on{background:var(--bg3,#262930);background:color-mix(in srgb,var(--acc,#3b82f6) 24%,var(--bg3,#262930));color:var(--tx0,#f4f6fb);border-color:var(--acc,#3b82f6);}',
      '.cue-mon-btn.cue-dim-btn.on{background:var(--bg3,#262930);background:color-mix(in srgb,var(--warn,#f59e0b) 24%,var(--bg3,#262930));color:var(--warn,#f59e0b);border-color:var(--warn,#f59e0b);}',
      '.cue-note{font-size:9px;color:var(--tx2,#8e94a0);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}',
      '.mon-pills{display:inline-flex;width:100%;border:1px solid var(--line2,#3b3e46);border-radius:4px;overflow:hidden;min-width:0;}',
      '.mon-pill{flex:1 1 0;min-width:0;border:0;border-right:1px solid var(--line,#2c2e34);background:var(--bg1,#17191d);color:var(--tx2,#8e94a0);font-size:9.5px;line-height:1.15;padding:2px 2px;cursor:pointer;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}',
      '.mon-pill:last-child{border-right:0;}',
      '.mon-pill.on{background:var(--bg3,#262930);background:color-mix(in srgb,var(--acc,#3b82f6) 26%,var(--bg3,#262930));color:var(--tx0,#f4f6fb);font-weight:600;}',
      '.mon-pill.mon-in.on{background:var(--bg3,#262930);background:color-mix(in srgb,var(--ok,#22c55e) 26%,var(--bg3,#262930));}',
      '.mon-cycle{appearance:none;border:1px solid var(--line2,#3b3e46);background:var(--bg2,#1f2126);color:var(--tx1,#c7cbd4);border-radius:4px;font-size:10px;line-height:1.1;padding:1px 5px;cursor:pointer;white-space:nowrap;}',
      '.mon-cycle.is-input{border-color:var(--ok,#22c55e);color:var(--tx0,#f4f6fb);}',
      '.mon-cycle.is-auto{border-color:var(--acc,#3b82f6);color:var(--tx0,#f4f6fb);}',
      'body.cue-solo-mode .tog.s.on{box-shadow:0 0 0 1px var(--acc,#3b82f6) inset;}',
    ].join('\n');
    if (document.head.firstChild && typeof document.head.insertBefore === 'function') {
      document.head.insertBefore(st, document.head.firstChild);
    } else if (typeof document.head.append === 'function') {
      document.head.append(st);
    }
  }

  /* ── DOM Sync for global buttons + mounted Master sections ── */
  function syncSoloBtn(btn) {
    if (!btn) return;
    const isCue = state.soloMode === 'cue';
    btn.textContent = isCue ? '🎧 Cue' : 'Solo';
    if (btn.classList && btn.classList.toggle) btn.classList.toggle('on', isCue);
    if (btn.setAttribute) {
      btn.setAttribute('aria-pressed', String(isCue));
      btn.setAttribute('title', isCue ? 'Headphone Cue / PFL mode active — click for Solo-in-Place' : 'Solo-in-Place active — click for Headphone Cue (PFL)');
    }
  }

  function syncDomIndicators() {
    if (typeof document !== 'undefined') {
      if (document.body && document.body.classList && document.body.classList.toggle) {
        document.body.classList.toggle('cue-solo-mode', state.soloMode === 'cue');
        document.body.classList.toggle('mon-mono', state.mono);
      }
      const soloBtn = (HX.$ && HX.$('#btnSoloCueMode')) || (document.getElementById && document.getElementById('btnSoloCueMode'));
      syncSoloBtn(soloBtn);

      ['#btnMonMono', '#btnTopMono', '#btnMono', '#btnMasterMono'].forEach((sel) => {
        const monoBtn = (HX.$ && HX.$(sel)) || (document.querySelector && document.querySelector(sel));
        if (monoBtn) {
          if (monoBtn.classList && monoBtn.classList.toggle) monoBtn.classList.toggle('on', state.mono);
          if (monoBtn.setAttribute) monoBtn.setAttribute('aria-pressed', String(state.mono));
        }
      });
      const dimOn = !!(HX.S && HX.S.ui && HX.S.ui.monDim);
      ['#btnMonDim', '#btnMasterDim'].forEach((sel) => {
        const dimBtn = (HX.$ && HX.$(sel)) || (document.querySelector && document.querySelector(sel));
        if (dimBtn) {
          if (dimBtn.classList && dimBtn.classList.toggle) dimBtn.classList.toggle('on', dimOn);
          if (dimBtn.setAttribute) dimBtn.setAttribute('aria-pressed', String(dimOn));
        }
      });
    }

    for (const sec of mountedMasterSections) {
      if (sec && sec.isConnected === true) sec._wasConnected = true;
      if (sec && sec._wasConnected && sec.isConnected === false) {
        mountedMasterSections.delete(sec);
        continue;
      }
      if (sec && typeof sec._sync === 'function') {
        sec._sync();
      }
    }
  }

  /* ── Per-Track Monitor UI Controls ── */
  function renderMonitorPills(track) {
    ensureStyles();
    const h = HX.h;
    if (!h || !track || track.isMaster) return null;

    const grp = h('div.mon-pills', {
      role: 'group',
      'aria-label': 'Input monitoring for ' + (track.name || 'track'),
      'data-track-id': String(track.id),
      onclick: (e) => e && e.stopPropagation && e.stopPropagation(),
      onpointerdown: (e) => e && e.stopPropagation && e.stopPropagation(),
    });

    const btns = MON_MODES.map((m) => {
      const btn = h('button.mon-pill.mon-' + (m === 'disk' ? 'off' : m === 'input' ? 'in' : 'auto'), {
        type: 'button',
        'data-mon': m,
        'aria-label': (track.name || 'Track') + ' monitor ' + MON_LABELS[m],
        'data-info': 'Monitor ' + MON_LABELS[m] + (m === 'input' ? ' (always hear live input)' : m === 'auto' ? ' (hear input when armed & stopped/recording)' : ' (playback only)'),
        onclick: (e) => {
          if (e && e.stopPropagation) e.stopPropagation();
          setTrackMonitor(track, m).then(() => grp._sync(track)).catch((err) => {
            if (HX.toast) HX.toast('Monitor: ' + err.message, 3000);
          });
        },
      }, MON_LABELS[m]);
      grp.append(btn);
      return { mode: m, btn };
    });

    grp._sync = (trk) => {
      const t = trk || track;
      const cur = normalizeMonitorMode(t.monitor) || 'auto';
      btns.forEach(({ mode, btn }) => {
        const active = cur === mode;
        if (btn.classList && btn.classList.toggle) btn.classList.toggle('on', active);
        if (btn.setAttribute) btn.setAttribute('aria-pressed', String(active));
      });
    };

    grp._sync(track);
    return grp;
  }

  function renderMonitorCycleBtn(track) {
    ensureStyles();
    const h = HX.h;
    if (!h || !track || track.isMaster) return null;

    const btn = h('button.mon-cycle', {
      type: 'button',
      'data-track-id': String(track.id),
      'aria-label': 'Cycle input monitoring for ' + (track.name || 'track'),
      'data-info': 'Input monitoring (Auto / In / Off) · click to cycle',
      onpointerdown: (e) => e && e.stopPropagation && e.stopPropagation(),
      onclick: (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        const cur = normalizeMonitorMode(track.monitor) || 'auto';
        const next = MON_CYCLE[(MON_CYCLE.indexOf(cur) + 1) % MON_CYCLE.length];
        setTrackMonitor(track, next).then(() => btn._sync(track)).catch((err) => {
          if (HX.toast) HX.toast('Monitor: ' + err.message, 3000);
        });
      },
    });

    btn._sync = (trk) => {
      const t = trk || track;
      const cur = normalizeMonitorMode(t.monitor) || 'auto';
      btn.textContent = MON_LABELS[cur];
      if (btn.setAttribute) {
        btn.setAttribute('data-mon', cur);
        btn.setAttribute('title', 'Monitor: ' + MON_LABELS[cur] + ' · click to cycle');
      }
      if (btn.classList && btn.classList.toggle) {
        btn.classList.toggle('is-input', cur === 'input');
        btn.classList.toggle('is-auto', cur === 'auto');
        btn.classList.toggle('is-disk', cur === 'disk');
      }
    };

    btn._sync(track);
    return btn;
  }

  /* ── Master Strip Headphone / Cue Section (.cue-sec) ── */
  function renderMasterSection(masterTrack) {
    ensureStyles();
    const h = HX.h;
    if (!h) return null;

    const existingGlobalSoloBtn = typeof document !== 'undefined' && document.getElementById
      ? document.getElementById('btnSoloCueMode')
      : null;

    const modeBtn = h('button.cue-mode-btn' + (existingGlobalSoloBtn ? '' : '#btnSoloCueMode'), {
      type: 'button',
      'aria-label': 'Toggle Solo-in-Place vs Headphone Cue mode',
      'data-info': 'Switch between Solo-in-Place (Solo) and Ableton-style Headphone Cue / PFL preview (🎧 Cue)',
      onpointerdown: (e) => e && e.stopPropagation && e.stopPropagation(),
      onclick: (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        toggleSoloMode().catch((err) => { if (HX.toast) HX.toast('Cue mode: ' + err.message, 3000); });
      },
    });

    const outSel = h('select.cue-out-sel', {
      'aria-label': 'Cue / Headphone hardware output pair',
      'data-info': 'Hardware stereo output pair for Headphone / Cue monitoring',
      onpointerdown: (e) => e && e.stopPropagation && e.stopPropagation(),
      onclick: (e) => e && e.stopPropagation && e.stopPropagation(),
      onchange: (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        const val = (e && e.target && e.target.value) || outSel.value;
        setCueOutPair(val).catch((err) => { if (HX.toast) HX.toast('Cue output: ' + err.message, 3200); });
      },
    });

    const muteBtn = h('button.cue-mute-btn', {
      type: 'button',
      'aria-label': 'Mute headphone cue output',
      'data-info': 'Mute / unmute Headphone Cue output',
      onpointerdown: (e) => e && e.stopPropagation && e.stopPropagation(),
      onclick: (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        setCueMute(!state.cueMute).catch(() => {});
      },
    }, '🎧');

    const volVal = h('span.cue-vol-val.mono', {
      role: 'slider',
      tabindex: '0',
      'aria-label': 'Cue headphone volume (dB)',
      'aria-valuemin': '-48',
      'aria-valuemax': '6',
      'data-info': 'Cue volume (-48 to +6 dB) · drag vertically, Shift = fine, double-click = 0.0 dB',
      ondblclick: (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        setCueVolume(0).catch(() => {});
      },
      onkeydown: (e) => {
        if (!e) return;
        const step = e.shiftKey ? 0.5 : 1.0;
        if (e.key === 'ArrowUp' || e.key === 'ArrowRight') {
          e.preventDefault(); e.stopPropagation();
          setCueVolume(state.cueVolumeDb + step).catch(() => {});
        } else if (e.key === 'ArrowDown' || e.key === 'ArrowLeft') {
          e.preventDefault(); e.stopPropagation();
          setCueVolume(state.cueVolumeDb - step).catch(() => {});
        } else if (e.key === '0' || e.key === 'Home') {
          e.preventDefault(); e.stopPropagation();
          setCueVolume(0).catch(() => {});
        }
      },
    });

    if (HX.dragY && volVal && typeof volVal.addEventListener === 'function') {
      let dragStartDb = 0;
      let accDy = 0;
      HX.dragY(
        volVal,
        (e) => {
          if (e && e.stopPropagation) e.stopPropagation();
          dragStartDb = state.cueVolumeDb;
          accDy = 0;
        },
        (dy, fine) => {
          accDy += dy * (fine ? 0.05 : 0.25);
          setCueVolume(dragStartDb + accDy).catch(() => {});
        }
      );
    }

    const volRow = h('div.cue-vol-row', null, muteBtn, volVal);

    const clickBtn = h('button.cue-click-btn', {
      type: 'button',
      'aria-label': 'Metronome click output destination',
      'data-info': 'Route metronome click to the Master, the cue headphones or both · click to cycle',
      onpointerdown: (e) => e && e.stopPropagation && e.stopPropagation(),
      onclick: (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        const next = METRO_OUTPUTS[(METRO_OUTPUTS.indexOf(state.metronomeOutput) + 1) % METRO_OUTPUTS.length];
        setMetronomeOutput(next).catch(() => {});
      },
    });

    const monoBtn = h('button.cue-mon-btn.cue-mono-btn#btnMasterMono', {
      type: 'button',
      'aria-label': 'Toggle Master Mono compatibility check',
      'aria-pressed': String(!!state.mono),
      'data-info': 'Sum Master output to Mono to check phase & translation',
      onpointerdown: (e) => e && e.stopPropagation && e.stopPropagation(),
      onclick: (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        if (typeof HX.toggleMonitorMono === 'function') HX.toggleMonitorMono();
        else setMono(!state.mono).catch(() => {});
      },
    }, 'Mono');

    const dimBtn = h('button.cue-mon-btn.cue-dim-btn#btnMasterDim', {
      type: 'button',
      'aria-label': 'Toggle Master Monitor Dim',
      'aria-pressed': String(!!(HX.S && HX.S.ui && HX.S.ui.monDim)),
      'data-info': 'Temporarily dim Master monitoring level (never saved into session)',
      onpointerdown: (e) => e && e.stopPropagation && e.stopPropagation(),
      onclick: (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        if (typeof HX.toggleMonitorDim === 'function') HX.toggleMonitorDim();
      },
    }, 'Dim');

    const monCtrlRow = h('div.cue-mon-row', null, modeBtn, monoBtn, dimBtn);
    const noteEl = h('div.cue-note', { hidden: true });

    const sec = h(
      'div.s-sec.cue-sec',
      {
        role: 'region',
        'aria-label': 'Headphone Cue & Master Monitor',
        'data-master-id': masterTrack ? String(masterTrack.id) : 'master',
      },
      monCtrlRow,
      h('div.cue-row', null, outSel),
      volRow,
      h('div.cue-row', null, clickBtn),
      noteEl
    );

    function populateOutputs() {
      if (outSel.children && typeof outSel.innerHTML === 'string') {
        outSel.innerHTML = '';
      } else if (Array.isArray(outSel.children)) {
        outSel.children.length = 0;
      }
      state.hardwareOutputs.forEach((p) => {
        const opt = h('option', { value: p.id }, p.shortLabel || p.label);
        if (p.id === state.cueOutPair) opt.selected = true;
        if (p.available === false && opt.setAttribute) {
          opt.setAttribute('data-unavailable', 'true');
        }
        outSel.append(opt);
      });
      outSel.value = state.cueOutPair;
    }

    sec._refs = { modeBtn, monoBtn, dimBtn, outSel, muteBtn, volVal, clickBtn, noteEl };
    sec._sync = () => {
      syncSoloBtn(modeBtn);
      const dimOn = !!(HX.S && HX.S.ui && HX.S.ui.monDim);
      if (monoBtn.classList && monoBtn.classList.toggle) monoBtn.classList.toggle('on', state.mono);
      if (monoBtn.setAttribute) monoBtn.setAttribute('aria-pressed', String(state.mono));
      if (dimBtn.classList && dimBtn.classList.toggle) dimBtn.classList.toggle('on', dimOn);
      if (dimBtn.setAttribute) {
        dimBtn.setAttribute('aria-pressed', String(dimOn));
        dimBtn.setAttribute('title', 'Monitor Dim (' + state.dimDb + ' dB)');
      }
      populateOutputs();
      if (muteBtn.classList && muteBtn.classList.toggle) muteBtn.classList.toggle('on', state.cueMute);
      if (muteBtn.setAttribute) {
        muteBtn.setAttribute('aria-pressed', String(state.cueMute));
        muteBtn.setAttribute('title', state.cueMute ? 'Unmute Cue output' : 'Mute Cue output');
      }
      volVal.textContent = state.cueMute ? 'MUTED' : fmtCueDb(state.cueVolumeDb);
      if (volVal.classList && volVal.classList.toggle) volVal.classList.toggle('muted', state.cueMute);
      if (volVal.setAttribute) {
        volVal.setAttribute('aria-valuenow', String(state.cueVolumeDb));
        volVal.setAttribute('aria-valuetext', state.cueMute ? 'Muted' : fmtCueDb(state.cueVolumeDb));
      }
      clickBtn.textContent = 'Click → ' + (METRO_LABELS[state.metronomeOutput] || 'Master');
      if (clickBtn.setAttribute) clickBtn.setAttribute('data-metro-out', state.metronomeOutput);
      if (clickBtn.classList && clickBtn.classList.toggle) {
        clickBtn.classList.toggle('is-master', state.metronomeOutput === 'master');
        clickBtn.classList.toggle('is-cue', state.metronomeOutput === 'cue');
        clickBtn.classList.toggle('is-both', state.metronomeOutput === 'both');
      }
      if (state.statusNote) {
        noteEl.textContent = state.statusNote;
        noteEl.hidden = false;
        if (noteEl.setAttribute) noteEl.setAttribute('title', state.statusNote);
      } else {
        noteEl.textContent = '';
        noteEl.hidden = true;
      }
    };

    sec._sync();
    mountedMasterSections.add(sec);
    return sec;
  }

  function setDefaultInputMonitoring(mode) {
    const norm = normalizeMonitorMode(mode);
    if (!norm) return state.defaultInputMonitoring;
    state.defaultInputMonitoring = norm;
    persist();
    emitChange();
    return state.defaultInputMonitoring;
  }

  async function configure(opts) {
    if (!opts || typeof opts !== 'object') return getState();
    if (opts.soloMode !== undefined && SOLO_MODES.includes(opts.soloMode) && opts.soloMode !== state.soloMode) {
      await setSoloMode(opts.soloMode);
    }
    if (opts.cueOutPair !== undefined) {
      const normPair = normalizePairId(opts.cueOutPair);
      if (normPair && normPair !== state.cueOutPair) await setCueOutPair(normPair);
    }
    const volRaw = opts.cueVolume !== undefined ? opts.cueVolume : opts.cueVolumeDb;
    if (volRaw !== undefined && Number.isFinite(Number(volRaw))) {
      const v = round1(clamp(Number(volRaw), -48, 6));
      if (v !== state.cueVolumeDb) await setCueVolume(v);
    }
    if (opts.cueMute !== undefined && !!opts.cueMute !== state.cueMute) {
      await setCueMute(!!opts.cueMute);
    }
    if (opts.metronomeOutput !== undefined && METRO_OUTPUTS.includes(opts.metronomeOutput) && opts.metronomeOutput !== state.metronomeOutput) {
      await setMetronomeOutput(opts.metronomeOutput);
    }
    if (opts.clickSound !== undefined && CLICK_SOUNDS.includes(opts.clickSound) && opts.clickSound !== state.clickSound) {
      await setMetronomeSound(opts.clickSound);
    }
    if (opts.clickSubdivision !== undefined && CLICK_SUBDIVISIONS.includes(opts.clickSubdivision) && opts.clickSubdivision !== state.clickSubdivision) {
      await setMetronomeSubdivision(opts.clickSubdivision);
    }
    if (opts.dimDb !== undefined && DIM_OPTIONS.includes(Number(opts.dimDb)) && Number(opts.dimDb) !== state.dimDb) {
      setDimDb(Number(opts.dimDb));
    }
    if (opts.mono !== undefined && !!opts.mono !== state.mono) {
      await setMono(!!opts.mono);
    }
    const defMon = opts.inputMonitoringDefault !== undefined ? opts.inputMonitoringDefault : opts.defaultInputMonitoring;
    if (defMon !== undefined) {
      const normMon = normalizeMonitorMode(defMon);
      if (normMon && normMon !== state.defaultInputMonitoring) setDefaultInputMonitoring(normMon);
    }
    return getState();
  }

  function init() {
    loadPersisted();
    ensureStyles();
    syncDomIndicators();
    if (isConnected()) {
      refreshOutputs().catch(() => {});
    }
    return getState();
  }

  /* ── Init & Lifecycle Listeners ── */
  loadPersisted();
  syncDomIndicators();

  if (HX.on) {
    HX.on('cue-mon-dim', syncDomIndicators);
    HX.on('live', () => {
      if (HX.mcp && HX.mcp.connected) {
        refreshOutputs().catch(() => {});
      }
    });
  }

  HX.cueMon = {
    STORAGE_KEY,
    CUE_BUS_NAME,
    SOLO_MODES,
    METRO_OUTPUTS,
    CLICK_SOUNDS,
    CLICK_SUBDIVISIONS,
    DIM_OPTIONS,
    MON_MODES,
    MON_LABELS,
    init,
    configure,
    getState,
    parseHardwareOutputs,
    refreshOutputs,
    isCueBus,
    findCueBus,
    ensureCueBus,
    setSoloMode,
    toggleSoloMode,
    setCueVolume,
    setCueMute,
    setHeadphoneMix,
    setCueOutPair,
    setMetronomeOutput,
    setMetronomeSound,
    setMetronomeSubdivision,
    setDimDb,
    setMono,
    setDefaultInputMonitoring,
    setTrackMonitor,
    renderMonitorPills,
    renderMonitorCycleBtn,
    renderMasterSection,
    syncDomIndicators,
  };
})();
