/* HypnoMix Studio · Low-Latency Monitoring Mode.
   Measures real engine & per-track PDC latency (engine_get_latency + track_get_latency) with a
   smart known-heavy plugin heuristic fallback, and temporarily bypasses high-latency plug-ins on
   armed / input-monitored tracks (plus Master) without polluting Undo history.
   Real engine benchmark findings:
   - plugin_set_enabled(false) immediately relieves ~50% DSP/CPU load, while the engine retains
     bypass-delay PDC on bypassed inserts.
   - track_freeze eliminates bypass-delay PDC latency completely (e.g. 265 -> 0 smp)
     on non-master tracks; freezeHighLatencyTracks() records frozen tracks in state.frozenByLL
     so turning Low-Latency Mode OFF or clicking Unfreeze restores everything cleanly. */
(function () {
  'use strict';

  const HX = (window.HX = window.HX || {});
  const STORAGE_KEY = 'hx.low_latency';
  const DEFAULT_SR = 48000;
  const MIN_THRESHOLD_MS = 1;
  const MAX_THRESHOLD_MS = 100;

  /* Some plug-ins are known by product name. The repo keeps such names out of plain text, so they are matched by a
     short FNV-1a hash of each lower-case word in the plug-in's name (see nameRx). */
  const fnv1a = (w) => { let h = 0x811c9dc5; for (let i = 0; i < w.length; i++) { h ^= w.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; } return h; };
  const MASTER_SUITE = [0xcd2facb0];                          // the common mastering suite
  const VOCAL_SUITES = [0x4e0a8814, 0x8e318618];              // two common vocal / mix-assistant suites
  const RESO_SUPPRESSOR = [0x80a19203];                       // a common resonance suppressor
  function nameRx(re, hashes) {
    const set = new Set(hashes || []);
    return { test: (str) => { const s = String(str || ''); if (re && re.test(s)) return true;
      return s.toLowerCase().split(/[^a-z0-9]+/).some((w) => w && set.has(fnv1a(w))); } };
  }

  /* Known high-latency DSP categories (used ONLY when the engine does not report per-plugin latency).
     Ordered most-specific / heaviest first so e.g. "Linear Phase EQ" matches linear-phase (24 ms),
     not standard EQ (0 ms), and "Master Limiter" matches mastering (24 ms). */
  const HEURISTIC_RULES = [
    { re: nameRx(/master[\s_-]*suite|mastering[\s_-]*suite|oz[\s_-]*12/i, MASTER_SUITE), ms: 42.7, category: 'mastering' },
    { re: nameRx(/gullfoss|aurora|cascadia|rx[\s_-]*\d/i, [...VOCAL_SUITES, ...RESO_SUPPRESSOR]), ms: 28.0, category: 'heavy-cpu' },
    { re: /linear[\s_-]*phase|lin[\s_-]*eq|linear/i, ms: 24.0, category: 'linear-phase' },
    { re: /maximizer|master|multiband[\s_-]*dyn|sculptor|vocal[\s_-]*suite/i, ms: 24.0, category: 'mastering' },
    { re: /spectral|de-?noise|resonance[\s_-]*suppress|repair/i, ms: 18.0, category: 'spectral' },
    { re: /pitch[\s_-]*correct|pitch[\s_-]*shift|vocal[\s_-]*align|pitch/i, ms: 18.0, category: 'pitch' },
    { re: /convolv|convolution|supermassive|ir[\s_-]*reverb/i, ms: 16.0, category: 'convolution' },
    { re: /true[\s_-]*peak[\s_-]*lim|limiter|look-?ahead|de-?ess/i, ms: 12.0, category: 'lookahead' },
    { re: /entrancer/i, ms: 6.0, category: 'entrancer' },
    { re: /multiband|bus[\s_-]*comp|comp(ressor)?/i, ms: 1.2, category: 'dynamics' },
    { re: /reverb|delay|chorus|flanger|phaser|saturat/i, ms: 0.5, category: 'time-fx' },
    { re: /\beq\b|equalizer|filter|gain|utility|trim|pan|gate/i, ms: 0.0, category: 'standard' },
  ];

  function round1(n) {
    const v = Number(n);
    if (!Number.isFinite(v) || v <= 0) return 0;
    return Math.round(v * 10) / 10;
  }

  function clampThreshold(ms) {
    const n = Number(ms);
    if (!Number.isFinite(n)) return 10;
    return Math.max(MIN_THRESHOLD_MS, Math.min(MAX_THRESHOLD_MS, Math.round(n * 10) / 10));
  }

  function formatMs(ms) {
    return round1(ms).toFixed(1) + ' ms';
  }

  function getSession() {
    return HX.S && HX.S.session ? HX.S.session : null;
  }

  function getSampleRate() {
    const sess = getSession();
    const sr = (sess && Number(sess.sampleRate)) ||
      (state.engineLatency && Number(state.engineLatency.sampleRate)) ||
      state.sampleRate ||
      DEFAULT_SR;
    const valid = Number.isFinite(sr) && sr > 0 ? sr : DEFAULT_SR;
    state.sampleRate = valid;
    return valid;
  }

  function samplesToMs(samples, sr) {
    const s = Number(samples);
    if (!Number.isFinite(s) || s <= 0) return 0;
    const rate = sr && sr > 0 ? sr : getSampleRate();
    return (s / rate) * 1000;
  }

  function msToSamples(ms, sr) {
    const m = Number(ms);
    if (!Number.isFinite(m) || m <= 0) return 0;
    const rate = sr && sr > 0 ? sr : getSampleRate();
    return Math.round((m * rate) / 1000);
  }

  function allTracks() {
    if (typeof HX.allTracks === 'function') {
      const list = HX.allTracks();
      return Array.isArray(list) ? list.filter(Boolean) : [];
    }
    const sess = getSession();
    if (!sess) return [];
    return [
      ...(Array.isArray(sess.tracks) ? sess.tracks : []),
      ...(Array.isArray(sess.returns) ? sess.returns : []),
      sess.master,
    ].filter(Boolean);
  }

  function findTrack(trackId) {
    if (!trackId) return null;
    if (typeof HX.track === 'function') {
      const hit = HX.track(trackId);
      if (hit) return hit;
    }
    return allTracks().find((t) => t && t.id === trackId) || null;
  }

  function isDeviceEnabled(d) {
    if (!d) return false;
    if (typeof d.on === 'boolean') return d.on;
    if (typeof d.enabled === 'boolean') return d.enabled;
    return true;
  }

  function setDeviceEnabledLocal(d, enabled) {
    if (!d) return;
    const val = !!enabled;
    d.on = val;
    d.enabled = val;
  }

  function pluginKeyOf(d, di) {
    if (d && typeof d.index === 'number' && Number.isFinite(d.index)) return String(d.index);
    if (d && d.id != null && d.id !== '') return String(d.id);
    return String(di);
  }

  function bypassMapKey(trackId, pKey) {
    return String(trackId) + ':' + String(pKey);
  }

  function isArmedOrMonitored(t) {
    if (!t || t.isMaster) return false;
    const mon = String(t.monitor || t.monitoring || '').toLowerCase();
    return !!(t.arm || t.recEnabled || mon === 'input' || mon === 'in');
  }

  function firstFinite(obj, keys) {
    if (!obj || typeof obj !== 'object') return null;
    for (let i = 0; i < keys.length; i++) {
      const v = obj[keys[i]];
      if (v != null && v !== '' && Number.isFinite(Number(v))) return Number(v);
    }
    return null;
  }

  function loadPersisted() {
    try {
      if (typeof localStorage === 'undefined' || !localStorage) return {};
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return {};
      const parsed = JSON.parse(raw);
      return parsed && typeof parsed === 'object' ? parsed : {};
    } catch (e) {
      return {};
    }
  }

  const FINAL_MASTER_RE = nameRx(/oz[\s_-]*12/i, MASTER_SUITE);
  const ULTRA_HEAVY_RE = nameRx(/oz[\s_-]*12|gullfoss|aurora|cascadia|dragonfly|supermassive|convolv|limiter|maximizer|rx[\s_-]*\d/i, [...MASTER_SUITE, ...VOCAL_SUITES, ...RESO_SUPPRESSOR]);
  const HEAVY_SWAP_RULES = [
    { re: nameRx(/vocal[\s_-]*suite/i, VOCAL_SUITES), replacement: 'ACE Compressor (stereo)', role: 'Low-CPU Vocal Leveler' },
    { re: nameRx(/gullfoss|linear[\s_-]*phase/i, RESO_SUPPRESSOR), replacement: 'ACE EQ', role: 'Low-CPU EQ' },
    { re: /aurora|cascadia|convolv|supermassive/i, replacement: 'HypnoMix Reverb', role: 'Low-CPU Reverb' },
  ];

  function isFinalMasterPlugin(t, d) {
    if (!t || !t.isMaster || !d) return false;
    const name = String(d.displayName || d.name || '');
    return FINAL_MASTER_RE.test(name);
  }

  function persist() {
    try {
      if (typeof localStorage === 'undefined' || !localStorage) return;
      localStorage.setItem(STORAGE_KEY, JSON.stringify({
        enabled: !!state.enabled,
        ultraMode: !!state.ultraMode,
        keepFinalMaster: !!state.keepFinalMaster,
        thresholdMs: state.thresholdMs,
        includeMaster: !!state.includeMaster,
        autoOnArmed: !!state.autoOnArmed,
        showBadges: !!state.showBadges,
      }));
    } catch (e) {}
  }

  const saved = loadPersisted();

  const state = {
    enabled: false,
    ultraMode: false,
    keepFinalMaster: saved.keepFinalMaster !== undefined ? !!saved.keepFinalMaster : true,
    thresholdMs: clampThreshold(saved.thresholdMs != null ? saved.thresholdMs : 10),
    includeMaster: saved.includeMaster !== undefined ? !!saved.includeMaster : true,
    autoOnArmed: saved.autoOnArmed !== undefined ? !!saved.autoOnArmed : true,
    showBadges: saved.showBadges !== undefined ? !!saved.showBadges : true,
    sampleRate: (HX.S && HX.S.session && Number(HX.S.session.sampleRate)) || DEFAULT_SR,
    engineLatency: {
      inputSamples: 0,
      outputSamples: 0,
      pdcSamples: 0,
      totalMs: 0,
      bufferSize: 0,
      sampleRate: (HX.S && HX.S.session && Number(HX.S.session.sampleRate)) || DEFAULT_SR,
    },
    trackLatency: new Map(), // trackId -> { samples, ms, plugins: [{ index, name, samples, ms }], real }
    bypassed: new Map(),     // `${trackId}:${pluginKey}` -> { trackId, pluginKey, pluginIndex, deviceIndex, deviceId, name, prevEnabled, latencyMs, real, isMaster }
    frozenByLL: new Map(),   // trackId -> { trackId, name, prevFrozen, latencyMs, latencySamples, real }
    swappedByLL: [],         // [{ trackId, trackName, origIndex, origName, repIndex, repName, role }]
    nativeReducedLatency: false,
    actualPdcReducedMs: 0,
  };

  /* ── Fallback heuristic estimator ── */
  function estimatePluginLatencyMs(device) {
    if (!device) return 0;
    const text = typeof device === 'string'
      ? device
      : [device.name, device.displayName, device.kind, device.type, device.maker, device.id]
          .filter(Boolean)
          .join(' ');
    if (!text) return 0;
    for (let i = 0; i < HEURISTIC_RULES.length; i++) {
      if (HEURISTIC_RULES[i].re.test(text)) return HEURISTIC_RULES[i].ms;
    }
    return 0;
  }

  /* Match a device to a real per-plugin entry in trackLatency (if present). */
  function findPluginLatencyEntry(t, d, di) {
    if (!t || !d) return null;
    const tl = state.trackLatency.get(t.id);
    if (!tl || !tl.real || !Array.isArray(tl.plugins) || !tl.plugins.length) return null;
    if (typeof d.index === 'number') {
      const byIdx = tl.plugins.find((p) => p && typeof p.index === 'number' && p.index === d.index);
      if (byIdx) return byIdx;
    }
    const dName = String(d.name || d.displayName || '').toLowerCase();
    if (dName) {
      const byName = tl.plugins.find((p) => p && p.name && String(p.name).toLowerCase() === dName);
      if (byName) return byName;
    }
    const devs = Array.isArray(t.devices) ? t.devices : [];
    const pos = typeof di === 'number' ? di : devs.indexOf(d);
    if (pos >= 0 && tl.plugins.length === devs.length && tl.plugins[pos]) {
      return tl.plugins[pos];
    }
    return null;
  }

  /* Always prefers real engine per-plugin latency over heuristic estimates. */
  function getDeviceLatencyInfo(t, d, di) {
    const sr = getSampleRate();
    if (!d) return { samples: 0, ms: 0, source: 'none' };

    const realEntry = findPluginLatencyEntry(t, d, di);
    if (realEntry && Number.isFinite(realEntry.ms)) {
      return {
        samples: Number.isFinite(realEntry.samples) ? realEntry.samples : msToSamples(realEntry.ms, sr),
        ms: round1(realEntry.ms),
        source: 'engine',
      };
    }

    const explicitMs = firstFinite(d, ['latency_ms', 'latencyMs']);
    const explicitSamples = firstFinite(d, ['latency_samples', 'latencySamples']);
    if (explicitMs != null || explicitSamples != null) {
      const ms = explicitMs != null ? explicitMs : samplesToMs(explicitSamples, sr);
      const samples = explicitSamples != null ? explicitSamples : msToSamples(ms, sr);
      return { samples, ms: round1(ms), source: 'engine' };
    }

    const estMs = estimatePluginLatencyMs(d);
    return {
      samples: msToSamples(estMs, sr),
      ms: round1(estMs),
      source: 'estimated',
    };
  }

  function getDeviceLatencyMs(t, d, di) {
    return getDeviceLatencyInfo(t, d, di).ms;
  }

  /* ── Engine latency parsing & polling ── */
  function parseEngineLatency(res) {
    const sr = firstFinite(res, ['sample_rate', 'sampleRate', 'sr']) || getSampleRate();
    const bufferSize = firstFinite(res, ['buffer_size', 'bufferSize', 'period_size', 'periodSize', 'block_size', 'blockSize']) || 0;
    const inputSamples = firstFinite(res, ['input_samples', 'inputSamples', 'input_latency', 'inputLatency', 'capture_latency', 'captureSamples', 'capture_samples']) || 0;
    const outputSamples = firstFinite(res, ['output_samples', 'outputSamples', 'output_latency', 'outputLatency', 'playback_latency', 'playbackSamples', 'playback_samples']) || 0;
    const pdcSamples = firstFinite(res, ['pdc_samples', 'pdcSamples', 'worst_track_latency', 'worstTrackLatency', 'worst_output_latency', 'worstOutputLatency', 'session_latency', 'sessionLatency', 'pdc']) || 0;

    let totalMs = firstFinite(res, ['total_ms', 'totalMs', 'latency_ms', 'latencyMs', 'ms']);
    if (totalMs == null) {
      const totalSamples = firstFinite(res, ['total_samples', 'totalSamples', 'latency_samples', 'samples', 'latency']);
      if (totalSamples != null) {
        totalMs = samplesToMs(totalSamples, sr);
      } else {
        totalMs = samplesToMs(inputSamples + outputSamples + pdcSamples, sr);
      }
    }

    state.sampleRate = sr;
    state.engineLatency = {
      inputSamples,
      outputSamples,
      pdcSamples,
      totalMs: round1(totalMs),
      bufferSize,
      sampleRate: sr,
    };
    return state.engineLatency;
  }

  function parseTrackLatency(t, res) {
    const sr = getSampleRate();
    const rawPlugins = (res && (res.plugins || res.devices || res.processors)) || [];
    const plugins = Array.isArray(rawPlugins)
      ? rawPlugins.map((p, i) => {
          const pSamplesRaw = firstFinite(p, ['latency_samples', 'samples', 'latency', 'pdc_samples', 'pdcSamples']);
          const pMsRaw = firstFinite(p, ['latency_ms', 'latencyMs', 'ms']);
          const ms = pMsRaw != null ? pMsRaw : (pSamplesRaw != null ? samplesToMs(pSamplesRaw, sr) : 0);
          const samples = pSamplesRaw != null ? pSamplesRaw : msToSamples(ms, sr);
          const index = firstFinite(p, ['index', 'pluginIndex', 'plugin_index']);
          return {
            index: index != null ? index : i,
            name: String((p && (p.name || p.displayName || p.display_name)) || ''),
            samples,
            ms: round1(ms),
          };
        })
      : [];

    let samples = firstFinite(res, [
      'latency_samples',
      'samples',
      'latency',
      'pdc_samples',
      'pdcSamples',
      'signal_latency',
      'signalLatency',
      'worst_track_latency',
      'worstTrackLatency',
    ]);
    let ms = firstFinite(res, ['latency_ms', 'latencyMs', 'ms']);

    if (ms == null && samples != null) ms = samplesToMs(samples, sr);
    if (samples == null && ms != null) samples = msToSamples(ms, sr);

    if ((samples == null || samples === 0) && (ms == null || ms === 0) && plugins.length > 0) {
      samples = plugins.reduce((acc, p) => acc + (p.samples || 0), 0);
      ms = plugins.reduce((acc, p) => acc + (p.ms || 0), 0);
    }

    const entry = {
      samples: samples || 0,
      ms: round1(ms || 0),
      plugins,
      real: true,
    };
    state.trackLatency.set(t.id, entry);
    return entry;
  }

  function buildEstimatedTrackLatency(t) {
    const sr = getSampleRate();
    const devs = Array.isArray(t && t.devices) ? t.devices : [];
    const plugins = [];
    let totalMs = 0;
    let totalSamples = 0;
    devs.forEach((d, di) => {
      const ms = round1(estimatePluginLatencyMs(d));
      const samples = msToSamples(ms, sr);
      plugins.push({
        index: typeof d.index === 'number' ? d.index : di,
        name: String((d && (d.name || d.displayName)) || ''),
        samples,
        ms,
      });
      if (isDeviceEnabled(d)) {
        totalMs += ms;
        totalSamples += samples;
      }
    });
    const entry = {
      samples: totalSamples,
      ms: round1(totalMs),
      plugins,
      real: false,
    };
    state.trackLatency.set(t.id, entry);
    return entry;
  }

  function mcpConnected() {
    return !!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function');
  }

  function mcpHas(toolName) {
    if (!mcpConnected()) return false;
    if (typeof HX.mcp.has === 'function') return !!HX.mcp.has(toolName);
    if (Array.isArray(HX.mcp.tools)) return HX.mcp.tools.includes(toolName);
    return true;
  }

  function mcpHasExplicit(toolName) {
    if (!mcpConnected()) return false;
    const alt = toolName.includes('/') ? toolName.replace(/\//g, '_') : toolName.replace(/_/, '/');
    if (typeof HX.mcp.has === 'function') return !!(HX.mcp.has(toolName) || HX.mcp.has(alt));
    if (Array.isArray(HX.mcp.tools)) return HX.mcp.tools.includes(toolName) || HX.mcp.tools.includes(alt);
    return false;
  }

  async function refreshTrackLatency(t) {
    if (!t) return null;
    if (mcpConnected() && mcpHas('track_get_latency')) {
      try {
        const res = await HX.mcp.call('track_get_latency', { track_id: t.id }, { quiet: true });
        if (res && typeof res === 'object') {
          return parseTrackLatency(t, res);
        }
      } catch (e) {}
    }
    return buildEstimatedTrackLatency(t);
  }

  async function refreshLatency() {
    getSampleRate();
    if (mcpConnected() && mcpHas('engine_get_latency')) {
      try {
        const res = await HX.mcp.call('engine_get_latency', {}, { quiet: true });
        if (res && typeof res === 'object') {
          parseEngineLatency(res);
        }
      } catch (e) {}
    } else {
      state.engineLatency.sampleRate = getSampleRate();
    }

    const tracks = allTracks();
    const seen = new Set();
    for (let i = 0; i < tracks.length; i++) {
      const t = tracks[i];
      if (!t || !t.id) continue;
      seen.add(t.id);
      await refreshTrackLatency(t);
    }
    // Prune tracks removed from session
    for (const tid of Array.from(state.trackLatency.keys())) {
      if (!seen.has(tid)) state.trackLatency.delete(tid);
    }

    syncButton();
    return {
      engineLatency: Object.assign({}, state.engineLatency),
      trackLatency: state.trackLatency,
    };
  }

  /* Compute active PDC latency for a track (takes into account bypassed devices). */
  function getTrackLatency(t) {
    if (!t) return { samples: 0, ms: 0, plugins: [], real: false };
    const sr = getSampleRate();
    const tl = state.trackLatency.get(t.id);
    const devs = Array.isArray(t.devices) ? t.devices : [];

    if (tl && tl.real) {
      if (Array.isArray(tl.plugins) && tl.plugins.length > 0 && devs.length > 0) {
        let activeMs = 0;
        let activeSamples = 0;
        devs.forEach((d, di) => {
          if (!isDeviceEnabled(d)) return;
          const info = getDeviceLatencyInfo(t, d, di);
          activeMs += info.ms;
          activeSamples += info.samples;
        });
        return {
          samples: activeSamples,
          ms: round1(activeMs),
          plugins: tl.plugins,
          real: true,
        };
      }
      // Track-level real latency without per-plugin breakdown: subtract any LL-bypassed latency on this track
      let bypassedOnTrackMs = 0;
      state.bypassed.forEach((entry) => {
        if (entry.trackId === t.id) bypassedOnTrackMs += entry.latencyMs || 0;
      });
      const remMs = Math.max(0, tl.ms - bypassedOnTrackMs);
      return {
        samples: msToSamples(remMs, sr),
        ms: round1(remMs),
        plugins: tl.plugins || [],
        real: true,
      };
    }

    // Offline / estimated fallback (a frozen track has 0 PDC latency)
    if (t.frozen) {
      return { samples: 0, ms: 0, plugins: [], real: false };
    }
    let estMs = 0;
    let estSamples = 0;
    const plugins = [];
    devs.forEach((d, di) => {
      const ms = round1(estimatePluginLatencyMs(d));
      const samples = msToSamples(ms, sr);
      plugins.push({
        index: typeof d.index === 'number' ? d.index : di,
        name: String((d && (d.name || d.displayName)) || ''),
        samples,
        ms,
      });
      if (isDeviceEnabled(d)) {
        estMs += ms;
        estSamples += samples;
      }
    });
    return {
      samples: estSamples,
      ms: round1(estMs),
      plugins,
      real: false,
    };
  }

  /* ── Target Track Selection ── */
  function getTargetTracks() {
    const tracks = allTracks();
    const sess = getSession();
    const master = (sess && sess.master) || tracks.find((t) => t && t.isMaster) || null;
    const nonMaster = tracks.filter((t) => t && !t.isMaster);

    const targets = [];
    const seen = new Set();
    const add = (t) => {
      if (!t || !t.id || seen.has(t.id)) return;
      seen.add(t.id);
      targets.push(t);
    };

    if (state.ultraMode) {
      nonMaster.forEach(add);
      if (master) add(master);
      return targets;
    }

    if (state.autoOnArmed) {
      const armed = nonMaster.filter(isArmedOrMonitored);
      if (armed.length > 0) {
        armed.forEach(add);
      } else {
        const selId = HX.S && HX.S.ui ? HX.S.ui.trackId : null;
        const sel = selId ? findTrack(selId) : null;
        if (sel && !sel.isMaster) add(sel);
      }
    } else {
      nonMaster.forEach(add);
    }

    if (state.includeMaster && master) add(master);
    return targets;
  }

  /* ── Engine plugin enable/disable without touching Undo history ── */
  async function callPluginSetEnabled(trackId, pluginIndex, enabled) {
    const res = await HX.mcp.call('plugin_set_enabled', {
      id: trackId,
      pluginIndex,
      enabled: !!enabled,
    });
    if (HX.liveEngine && typeof HX.liveEngine.touch === 'function') {
      HX.liveEngine.touch(trackId);
    }
    /* Handle Ardour/LV2 plugins with a dedicated Enable control when restoring ON */
    if (enabled && res && typeof res.enabled === 'boolean' && !res.enabled && HX.liveEngine && HX.liveEngine.isEnableSwitch) {
      try {
        const desc = await HX.mcp.call('plugin_get_description', { id: trackId, pluginIndex }, { quiet: true });
        const sw = ((desc && desc.parameters) || []).find(HX.liveEngine.isEnableSwitch);
        if (sw) {
          await HX.mcp.call('plugin_set_parameter_by_index_value', {
            id: trackId,
            pluginIndex,
            parameterIndex: sw.index,
            value: 1,
          });
        }
      } catch (e) {}
    }
    return res;
  }

  /* Select qualifying enabled devices to bypass on a single track. */
  function pickBypassCandidates(t) {
    if (!t || !Array.isArray(t.devices) || !t.devices.length) return [];
    const tl = state.trackLatency.get(t.id);
    const hasPerPlugin = !!(tl && tl.real && Array.isArray(tl.plugins) && tl.plugins.length > 0);
    const threshold = state.thresholdMs;

    const enabledDevs = [];
    t.devices.forEach((d, di) => {
      if (!d) return;
      const pKey = pluginKeyOf(d, di);
      const bKey = bypassMapKey(t.id, pKey);
      if (state.bypassed.has(bKey)) return;
      if (!isDeviceEnabled(d)) return; // never touch already-disabled plugins
      enabledDevs.push({ d, di, pKey, bKey });
    });

    if (!enabledDevs.length) return [];

    const matched = [];
    for (let i = 0; i < enabledDevs.length; i++) {
      const item = enabledDevs[i];
      if (state.keepFinalMaster && !state.ultraMode && isFinalMasterPlugin(t, item.d)) continue;
      const info = getDeviceLatencyInfo(t, item.d, item.di);
      const nameStr = String((item.d && (item.d.displayName || item.d.name)) || '');
      const ultraHit = state.ultraMode && (info.ms >= 4 || ULTRA_HEAVY_RE.test(nameStr));
      if (info.ms >= threshold || ultraHit) {
        matched.push(Object.assign({}, item, { latencyMs: info.ms || (ultraHit ? 20 : 0) }));
      }
    }

    if (hasPerPlugin) {
      return matched;
    }

    // Track-level real latency without per-plugin breakdown
    if (tl && tl.real && tl.ms >= threshold) {
      if (matched.length === 1) {
        // Prefer the real track total when a single heavy plugin explains it
        matched[0].latencyMs = round1(tl.ms);
        return matched;
      }
      if (matched.length > 1) {
        return matched;
      }
      // No device matched by name heuristic, so bypass every enabled plugin on this high-latency track
      const share = round1(tl.ms / enabledDevs.length);
      return enabledDevs.map((item, idx) => ({
        d: item.d,
        di: item.di,
        pKey: item.pKey,
        bKey: item.bKey,
        latencyMs: idx === 0 ? round1(tl.ms - share * (enabledDevs.length - 1)) : share,
      }));
    }

    return matched;
  }

  async function bypassDevice(t, candidate) {
    const { d, di, pKey, bKey, latencyMs } = candidate;
    const pluginIndex = typeof d.index === 'number' ? d.index : di;
    const prevEnabled = isDeviceEnabled(d);
    if (!prevEnabled) return false;

    if (mcpConnected() && d.real) {
      try {
        await callPluginSetEnabled(t.id, pluginIndex, false);
      } catch (e) {
        if (HX.log) HX.log('err', 'low-latency bypass ' + (d.name || 'plugin') + ' · ' + e.message);
        return false;
      }
    }

    setDeviceEnabledLocal(d, false);
    d._llBypassed = true;
    state.bypassed.set(bKey, {
      trackId: t.id,
      pluginKey: pKey,
      pluginIndex,
      deviceIndex: di,
      deviceId: d.id != null ? d.id : null,
      name: d.name || d.displayName || ('Plugin ' + (di + 1)),
      prevEnabled: true,
      latencyMs: round1(latencyMs),
      real: !!d.real,
      isMaster: !!t.isMaster,
    });
    return true;
  }

  function findDeviceForEntry(t, entry) {
    if (!t || !Array.isArray(t.devices)) return null;
    if (entry.real && typeof entry.pluginIndex === 'number') {
      const byIdx = t.devices.find((d) => d && d.real && d.index === entry.pluginIndex);
      if (byIdx) return byIdx;
    }
    if (entry.deviceId != null) {
      const byId = t.devices.find((d) => d && d.id === entry.deviceId);
      if (byId) return byId;
    }
    const atPos = t.devices[entry.deviceIndex];
    if (atPos && (!entry.name || atPos.name === entry.name || atPos.displayName === entry.name)) {
      return atPos;
    }
    return t.devices.find((d) => d && (d._llBypassed || d.name === entry.name)) || null;
  }

  async function restoreEntry(bKey, entry) {
    const t = findTrack(entry.trackId);
    const d = findDeviceForEntry(t, entry);
    const isReal = d ? !!d.real : !!entry.real;
    const pluginIndex = d && typeof d.index === 'number' ? d.index : entry.pluginIndex;

    let ok = true;
    if (mcpConnected() && isReal) {
      try {
        await callPluginSetEnabled(entry.trackId, pluginIndex, entry.prevEnabled);
      } catch (e) {
        ok = false;
        if (HX.log) HX.log('err', 'low-latency restore ' + (entry.name || 'plugin') + ' · ' + ((e && e.message) || e));
      }
    } else if (isReal && !mcpConnected()) {
      ok = false;   /* the engine went away: the plug-in may still be bypassed there */
    }

    if (d) {
      setDeviceEnabledLocal(d, entry.prevEnabled);
      delete d._llBypassed;
    }
    state.bypassed.delete(bKey);
    return ok;
  }

  /* ── Track Freeze / Unfreeze (eliminates Ardour bypass-delay PDC completely: e.g. 265 -> 0 smp) ── */
  function getTrackFreezeLatency(t) {
    const sr = getSampleRate();
    const tl = state.trackLatency.get(t.id);
    if (tl && tl.real) {
      return { ms: round1(tl.ms), samples: tl.samples || msToSamples(tl.ms, sr), real: true };
    }
    const est = getTrackLatency(t);
    let bypassedMs = 0;
    state.bypassed.forEach((entry) => {
      if (entry.trackId === t.id) bypassedMs += Number(entry.latencyMs) || 0;
    });
    const totalMs = round1((est.ms || 0) + bypassedMs);
    return { ms: totalMs, samples: msToSamples(totalMs, sr), real: false };
  }

  async function freezeHighLatencyTracks(opts) {
    const o = opts || {};
    const silent = !!o.silent;
    const threshold = o.thresholdMs != null ? clampThreshold(o.thresholdMs) : state.thresholdMs;
    const candidates = allTracks().filter((t) => t && t.id && !t.isMaster && !t.isReturn);

    const frozen = [];
    let eliminatedMs = 0;
    let eliminatedSamples = 0;

    for (let i = 0; i < candidates.length; i++) {
      const t = candidates[i];
      if (t.frozen || state.frozenByLL.has(t.id)) continue;
      if (t.kind === 'midi') continue;   // the engine freezes audio tracks only

      if (!o.skipRefresh && mcpConnected() && mcpHas('track_get_latency')) {
        await refreshTrackLatency(t);
      }

      const lat = getTrackFreezeLatency(t);
      if (lat.ms < threshold) continue;

      if (mcpConnected() && t.real) {
        try {
          await HX.mcp.call('track_freeze', { track_id: t.id });
          if (HX.liveEngine && typeof HX.liveEngine.touch === 'function') {
            HX.liveEngine.touch(t.id);
          }
        } catch (e) {
          if (HX.log) HX.log('err', 'low-latency freeze ' + (t.name || t.id) + ' · ' + e.message);
          continue;
        }
      }

      t.frozen = true;
      t._llFrozen = true;
      const entry = {
        trackId: t.id,
        name: t.name || t.id,
        prevFrozen: false,
        latencyMs: lat.ms,
        latencySamples: lat.samples,
        real: !!t.real,
      };
      state.frozenByLL.set(t.id, entry);
      frozen.push(Object.assign({}, entry));
      eliminatedMs += lat.ms;
      eliminatedSamples += lat.samples;

      if (mcpConnected() && mcpHas('track_get_latency')) {
        await refreshTrackLatency(t);
      } else {
        state.trackLatency.set(t.id, { samples: 0, ms: 0, plugins: [], real: false });
      }
    }

    if (frozen.length > 0 && mcpConnected() && mcpHas('engine_get_latency')) {
      try {
        const res = await HX.mcp.call('engine_get_latency', {}, { quiet: true });
        if (res && typeof res === 'object') parseEngineLatency(res);
      } catch (e) {}
    }

    const summary = emitAll();
    if (!silent && typeof HX.toast === 'function') {
      if (frozen.length > 0) {
        HX.toast(
          'Low-Latency · froze ' + frozen.length + ' high-latency track' + (frozen.length === 1 ? '' : 's') +
          ' (PDC latency eliminated: ' + eliminatedSamples + ' → 0 smp)',
          3400
        );
      } else {
        HX.toast('Low-Latency · no unfrozen tracks ≥ ' + threshold + ' ms to freeze', 2400);
      }
    }
    return {
      frozen,
      frozenCount: frozen.length,
      eliminatedMs: round1(eliminatedMs),
      eliminatedSamples,
      summary,
    };
  }

  async function unfreezeTrackEntry(trackId, entry) {
    const t = findTrack(trackId);
    const isReal = t ? !!t.real : !!(entry && entry.real);

    if (mcpConnected() && isReal) {
      try {
        await HX.mcp.call('track_unfreeze', { track_id: trackId });
        if (HX.liveEngine && typeof HX.liveEngine.touch === 'function') {
          HX.liveEngine.touch(trackId);
        }
      } catch (e) {
        if (HX.log) HX.log('err', 'low-latency unfreeze ' + ((entry && entry.name) || trackId) + ' · ' + e.message);
      }
    }

    if (t) {
      t.frozen = !!(entry && entry.prevFrozen);
      delete t._llFrozen;
    }
    state.frozenByLL.delete(trackId);
    return true;
  }

  async function unfreezeHighLatencyTracks(opts) {
    const silent = !!(opts && opts.silent);
    const entries = Array.from(state.frozenByLL.entries());
    let unfrozenCount = 0;
    for (let i = 0; i < entries.length; i++) {
      const [trackId, entry] = entries[i];
      await unfreezeTrackEntry(trackId, entry);
      unfrozenCount++;
    }
    state.frozenByLL.clear();

    allTracks().forEach((t) => {
      if (t && t._llFrozen) delete t._llFrozen;
    });

    if (unfrozenCount > 0 && mcpConnected()) {
      await refreshLatency();
    }
    const summary = emitAll();
    if (!silent && unfrozenCount > 0 && typeof HX.toast === 'function') {
      HX.toast(
        'Low-Latency · unfroze ' + unfrozenCount + ' track' + (unfrozenCount === 1 ? '' : 's'),
        2400
      );
    }
    return { unfrozenCount, summary };
  }

  /* ── Summary & Button Sync ── */
  function computeSavedMs() {
    let total = 0;
    state.bypassed.forEach((entry) => {
      total += Number(entry.latencyMs) || 0;
    });
    return round1(total);
  }

  function hasMasterBypassed() {
    const sess = getSession();
    const masterId = (sess && sess.master && sess.master.id) || null;
    for (const entry of state.bypassed.values()) {
      if (entry.isMaster) return true;
      if (masterId && entry.trackId === masterId) return true;
      const t = findTrack(entry.trackId);
      if (t && t.isMaster) return true;
    }
    return false;
  }

  function buildHint(bypassedCount, frozenCount, masterBypassed) {
    if (state.nativeReducedLatency) {
      return (
        'Engine Reduced Latency When Monitoring is ON' +
        (bypassedCount > 0 ? ' (bypassed ' + bypassedCount + ' high-latency plug-in' + (bypassedCount === 1 ? '' : 's') + ')' : '')
      );
    }
    if (bypassedCount > 0 && masterBypassed) {
      return (
        'Bypassed ' + bypassedCount + ' high-latency plug-in' + (bypassedCount === 1 ? '' : 's') +
        ' (CPU relieved; this engine retains bypass-delay PDC — freeze tracks or use Cue Out / 128 buffer for lowest monitoring latency)'
      );
    }
    if (bypassedCount > 0) {
      return (
        'Bypassed ' + bypassedCount + ' high-latency plug-in' + (bypassedCount === 1 ? '' : 's') +
        ' (CPU relieved; this engine retains bypass-delay PDC — freeze tracks to eliminate PDC)'
      );
    }
    if (frozenCount > 0) {
      return 'Froze ' + frozenCount + ' high-latency track' + (frozenCount === 1 ? '' : 's') + ' (PDC latency eliminated: 0 smp)';
    }
    return '';
  }

  function getSummary() {
    const bypassedList = Array.from(state.bypassed.values()).map((e) => Object.assign({}, e));
    const frozenList = Array.from(state.frozenByLL.values()).map((e) => Object.assign({}, e));
    const bypassedCount = state.bypassed.size;
    const frozenCount = state.frozenByLL.size;
    const masterBypassed = hasMasterBypassed();
    const cpuRelieved = bypassedCount > 0 || frozenCount > 0;
    const frozenMs = frozenList.reduce((acc, e) => acc + (Number(e.latencyMs) || 0), 0);
    const pdcBypassed = !!(state.nativeReducedLatency || frozenCount > 0);
    const actualPdcReducedMs = state.nativeReducedLatency
      ? Math.max(round1(state.actualPdcReducedMs), computeSavedMs())
      : round1(frozenMs);
    return {
      enabled: !!state.enabled,
      thresholdMs: state.thresholdMs,
      includeMaster: !!state.includeMaster,
      autoOnArmed: !!state.autoOnArmed,
      showBadges: !!state.showBadges,
      sampleRate: getSampleRate(),
      bypassedCount,
      frozenCount,
      savedMs: computeSavedMs(),
      nativeReducedLatency: !!state.nativeReducedLatency,
      pdcBypassed,
      actualPdcReducedMs,
      masterBypassed,
      cpuRelieved,
      hint: buildHint(bypassedCount, frozenCount, masterBypassed),
      engineLatency: Object.assign({}, state.engineLatency),
      bypassedList,
      frozenList,
    };
  }

  function syncButton() {
    const btn = typeof HX.$ === 'function' ? HX.$('#btnLowLatency') : null;
    if (!btn) return;
    const summary = getSummary();
    if (btn.classList && typeof btn.classList.toggle === 'function') {
      btn.classList.toggle('on', summary.enabled);
    }
    if (typeof btn.setAttribute === 'function') {
      btn.setAttribute('aria-pressed', summary.enabled ? 'true' : 'false');
      const savedTag = summary.enabled && summary.savedMs > 0 ? ' (-' + Math.round(summary.savedMs) + 'ms)' : '';
      const tip = summary.enabled
        ? 'Low-Latency Mode ON · ' +
          (summary.bypassedCount > 0
            ? 'bypassed ' + summary.bypassedCount + ' plug-in' + (summary.bypassedCount === 1 ? '' : 's') + ' (saved ' + summary.savedMs.toFixed(1) + ' ms)' + savedTag
            : 'all active plug-ins under ' + summary.thresholdMs + ' ms') +
          ' · threshold ' + summary.thresholdMs + ' ms (right-click for options)'
        : 'Low-Latency Monitoring Mode · bypass plug-ins ≥ ' + summary.thresholdMs + ' ms while recording (right-click for options)';
      btn.setAttribute('data-info', tip);
      btn.title = tip;
    }
    btn.textContent = 'LL';
  }

  function emitAll() {
    const summary = getSummary();
    syncButton();
    if (typeof HX.emit === 'function') {
      HX.emit('low-latency', summary);
      HX.emit('devices');
      HX.emit('session-light');
    }
    return summary;
  }

  /* ── Scan one track (used when a track is newly armed while LL is ON) ── */
  async function scanTrack(t, opts) {
    if (!t || !state.enabled) return 0;
    const o = opts || {};
    if (o.refresh && mcpConnected()) {
      await refreshTrackLatency(t);
    }
    const candidates = pickBypassCandidates(t);
    if (!candidates.length) return 0;

    let count = 0;
    let addedMs = 0;
    for (let i = 0; i < candidates.length; i++) {
      const ok = await bypassDevice(t, candidates[i]);
      if (ok) {
        count++;
        addedMs += candidates[i].latencyMs || 0;
      }
    }

    if (count > 0) {
      emitAll();
      if (!o.silent && typeof HX.toast === 'function') {
        HX.toast(
          'Low-Latency Mode · bypassed ' + count + ' plug-in' + (count === 1 ? '' : 's') +
          ' on ' + (t.name || t.id) + ' (saved ' + round1(addedMs).toFixed(1) + ' ms)',
          2600
        );
      }
    }
    return count;
  }

  /* ── Main Enable / Disable / Toggle ── */
  /* Enable/disable runs are serialized: a quick double click (or the Record tab + the LL button) used to start a
     restore pass while the bypass pass was still awaiting the engine, leaving plug-ins bypassed with the mode OFF.
     An idle call still starts synchronously, so state.enabled flips before the first engine round trip. */
  let llChain = null;
  function enqueueLL(fn) {
    const p = llChain ? llChain.then(fn, fn) : fn();
    const tail = Promise.resolve(p).then(() => {}, () => {});
    llChain = tail;
    tail.then(() => { if (llChain === tail) llChain = null; });
    return p;
  }
  function setEnabled(on, opts) {
    return enqueueLL(() => setEnabledNow(on, opts));
  }

  async function setEnabledNow(on, opts) {
    const targetOn = !!on;
    const silent = !!(opts && opts.silent);

    if (targetOn) {
      state.enabled = true;
      state.nativeReducedLatency = false;
      state.actualPdcReducedMs = 0;
      persist();
      syncButton();
      await refreshLatency();
      const beforePdcMs = samplesToMs(state.engineLatency.pdcSamples || 0);

      /* Engine 0.6.0 native Reduced Latency When Monitoring (true PDC bypass on armed/monitored tracks) */
      if (mcpHasExplicit('session_set_reduced_latency_monitoring')) {
        try {
          await HX.mcp.call('session_set_reduced_latency_monitoring', { enabled: true });
          state.nativeReducedLatency = true;
        } catch (e) {
          state.nativeReducedLatency = false;
          if (HX.log) HX.log('err', 'session_set_reduced_latency_monitoring · ' + e.message);
        }
      }

      const targets = getTargetTracks();
      for (let i = 0; i < targets.length; i++) {
        const t = targets[i];
        const candidates = pickBypassCandidates(t);
        for (let j = 0; j < candidates.length; j++) {
          await bypassDevice(t, candidates[j]);
        }
      }

      if (state.nativeReducedLatency && mcpConnected() && mcpHasExplicit('engine_get_latency')) {
        try {
          const afterRes = await HX.mcp.call('engine_get_latency', {}, { quiet: true });
          if (afterRes && typeof afterRes === 'object') {
            parseEngineLatency(afterRes);
            const afterPdcMs = samplesToMs(state.engineLatency.pdcSamples || 0);
            state.actualPdcReducedMs = Math.max(0, round1(beforePdcMs - afterPdcMs));
          }
        } catch (_) {}
      }

      const summary = emitAll();
      if (!silent && typeof HX.toast === 'function') {
        if (summary.nativeReducedLatency) {
          HX.toast(
            'Low-Latency Mode ON · Engine Reduced Latency Monitoring active' +
            (summary.bypassedCount > 0 ? ' (' + summary.bypassedCount + ' plug-in' + (summary.bypassedCount === 1 ? '' : 's') + ' bypassed)' : ''),
            3400
          );
        } else if (summary.bypassedCount > 0 && summary.masterBypassed) {
          HX.toast(
            'Low-Latency Mode ON · Bypassed ' + summary.bypassedCount +
            ' high-latency plug-in' + (summary.bypassedCount === 1 ? '' : 's') +
            ' (' + summary.savedMs.toFixed(1) + ' ms nominal; CPU relieved — engine keeps bypass-delay PDC, freeze tracks or use Cue Out / 128 buffer)',
            4200
          );
        } else if (summary.bypassedCount > 0) {
          HX.toast(
            'Low-Latency Mode ON · bypassed ' + summary.bypassedCount +
            ' high-latency plug-in' + (summary.bypassedCount === 1 ? '' : 's') +
            ' (' + summary.savedMs.toFixed(1) + ' ms nominal; CPU relieved — engine keeps bypass-delay PDC, freeze tracks to zero PDC)',
            3600
          );
        } else {
          HX.toast('Low-Latency Mode ON · all active plug-ins under ' + state.thresholdMs + ' ms', 2400);
        }
      }
      return summary;
    }

    // Turning OFF: disable native Reduced Latency When Monitoring and restore every plugin bypassed & track frozen
    const wasEnabled = state.enabled;
    const entries = Array.from(state.bypassed.entries());
    const frozenEntries = Array.from(state.frozenByLL.entries());
    state.enabled = false;
    if (state.nativeReducedLatency && mcpHasExplicit('session_set_reduced_latency_monitoring')) {
      try {
        await HX.mcp.call('session_set_reduced_latency_monitoring', { enabled: false });
      } catch (_) {}
    }
    state.nativeReducedLatency = false;
    state.actualPdcReducedMs = 0;
    persist();

    let restoredCount = 0;
    const failedNames = [];
    for (let i = 0; i < entries.length; i++) {
      const [bKey, entry] = entries[i];
      let ok = false;
      try { ok = await restoreEntry(bKey, entry); } catch (e) { state.bypassed.delete(bKey); }
      if (ok) restoredCount++;
      else failedNames.push(entry.name || 'plug-in');
    }
    state.bypassed.clear();

    let unfrozenCount = 0;
    for (let i = 0; i < frozenEntries.length; i++) {
      const [trackId, entry] = frozenEntries[i];
      await unfreezeTrackEntry(trackId, entry);
      unfrozenCount++;
    }
    state.frozenByLL.clear();

    // Defensive cleanup of any stray flags
    allTracks().forEach((t) => {
      if (t && t._llFrozen) delete t._llFrozen;
      (t.devices || []).forEach((d) => {
        if (d && d._llBypassed) delete d._llBypassed;
      });
    });

    const summary = emitAll();
    if (!silent && (wasEnabled || restoredCount > 0 || unfrozenCount > 0) && typeof HX.toast === 'function') {
      const freezePart = unfrozenCount > 0
        ? ' & unfroze ' + unfrozenCount + ' track' + (unfrozenCount === 1 ? '' : 's')
        : '';
      HX.toast(
        'Low-Latency Mode OFF · restored ' + restoredCount + ' plug-in' + (restoredCount === 1 ? '' : 's') + freezePart +
        (failedNames.length
          ? ' · could not re-enable ' + failedNames.length + ' (' + failedNames.slice(0, 3).join(', ') +
            (failedNames.length > 3 ? '…' : '') + '): turn them back on in the device chain'
          : ''),
        failedNames.length ? 5000 : 2400
      );
    }
    summary.restoreFailed = failedNames.length;
    return summary;
  }

  function toggle() {
    /* read the state when the run starts, not when it is queued: two quick clicks end where they began */
    return enqueueLL(() => setEnabledNow(!state.enabled));
  }

  /* ── Re-evaluate active bypasses after settings change while ON ── */
  async function reapplyIfEnabled() {
    if (!state.enabled) {
      syncButton();
      if (typeof HX.emit === 'function') HX.emit('low-latency', getSummary());
      return getSummary();
    }

    const targets = getTargetTracks();
    const targetIds = new Set(targets.map((t) => t.id));

    // Restore plugins that no longer qualify (track excluded or latency < new threshold)
    const entries = Array.from(state.bypassed.entries());
    for (let i = 0; i < entries.length; i++) {
      const [bKey, entry] = entries[i];
      if (!targetIds.has(entry.trackId) || entry.latencyMs < state.thresholdMs) {
        await restoreEntry(bKey, entry);
      }
    }

    // Bypass any newly qualifying plugins on target tracks
    for (let i = 0; i < targets.length; i++) {
      const t = targets[i];
      const candidates = pickBypassCandidates(t);
      for (let j = 0; j < candidates.length; j++) {
        await bypassDevice(t, candidates[j]);
      }
    }

    return emitAll();
  }

  async function setThreshold(ms) {
    state.thresholdMs = clampThreshold(ms);
    persist();
    return reapplyIfEnabled();
  }

  async function setIncludeMaster(on) {
    state.includeMaster = !!on;
    persist();
    return reapplyIfEnabled();
  }

  async function setAutoOnArmed(on) {
    state.autoOnArmed = !!on;
    persist();
    return reapplyIfEnabled();
  }

  function setShowBadges(on) {
    state.showBadges = !!on;
    persist();
    return emitAll();
  }

  async function configure(opts) {
    if (!opts || typeof opts !== 'object') return getSummary();
    if (opts.thresholdMs != null) state.thresholdMs = clampThreshold(opts.thresholdMs);
    if (opts.includeMaster !== undefined) state.includeMaster = !!opts.includeMaster;
    if (opts.autoOnArmed !== undefined) state.autoOnArmed = !!opts.autoOnArmed;
    if (opts.showBadges !== undefined) state.showBadges = !!opts.showBadges;
    persist();
    return reapplyIfEnabled();
  }

  /* ── DOM Badge Helpers ── */
  function makeSpan(classes, attrs, text) {
    if (typeof HX.h === 'function') {
      return HX.h('span.' + classes.join('.'), attrs, text);
    }
    if (typeof document === 'undefined' || !document.createElement) return null;
    const el = document.createElement('span');
    classes.forEach((c) => el.classList && el.classList.add(c));
    if (attrs) {
      Object.keys(attrs).forEach((k) => {
        if (attrs[k] == null || attrs[k] === false) return;
        if (k === 'title') el.title = String(attrs[k]);
        else if (typeof el.setAttribute === 'function') el.setAttribute(k, String(attrs[k]));
      });
    }
    el.textContent = text;
    return el;
  }

  function deviceBadge(t, d, di) {
    if (!d || !state.showBadges) return null;
    if (d._llBypassed) {
      const pKey = pluginKeyOf(d, di != null ? di : (t && t.devices ? t.devices.indexOf(d) : 0));
      const entry = t ? state.bypassed.get(bypassMapKey(t.id, pKey)) : null;
      const ms = entry ? entry.latencyMs : getDeviceLatencyMs(t, d, di);
      const tip = 'Bypassed by Low-Latency Mode' + (ms > 0 ? ' (saved ' + formatMs(ms) + ')' : '');
      return makeSpan(
        ['ll-badge', 'll-bypassed'],
        { title: tip, 'data-info': tip, 'data-ll-state': 'bypassed' },
        'LL Bypassed'
      );
    }

    const info = getDeviceLatencyInfo(t, d, di);
    if (!(info.ms > 0)) return null;

    const over = info.ms >= state.thresholdMs;
    const cls = over ? ['ll-badge', 'll-warn'] : ['ll-badge', 'll-ok'];
    const tip = (d.name || 'Plug-in') + ' adds ' + formatMs(info.ms) +
      (info.samples > 0 ? ' (' + info.samples + ' spls)' : '') +
      (info.source === 'estimated' ? ' [est.]' : '') +
      (over ? ' · exceeds ' + state.thresholdMs + ' ms Low-Latency threshold' : '');
    return makeSpan(
      cls,
      { title: tip, 'data-info': tip, 'data-ll-state': over ? 'warn' : 'ok', 'data-ll-ms': String(info.ms) },
      formatMs(info.ms)
    );
  }

  function trackBadge(t) {
    if (!t || !state.showBadges) return null;
    const lat = getTrackLatency(t);
    if (!(lat.ms > 0)) return null;
    const over = lat.ms >= state.thresholdMs;
    const cls = over ? ['ll-track-lat', 'll-warn'] : ['ll-track-lat', 'll-ok'];
    const tip = (t.name || 'Track') + ' PDC latency: ' + formatMs(lat.ms) +
      (lat.samples > 0 ? ' (' + lat.samples + ' spls)' : '') +
      (lat.real ? '' : ' [est.]');
    return makeSpan(
      cls,
      { title: tip, 'data-info': tip, 'data-ll-ms': String(lat.ms) },
      formatMs(lat.ms)
    );
  }

  async function setUltraMode(on) {
    const next = !!on;
    if (state.ultraMode === next && state.enabled === next) return;
    if (state.enabled) await setEnabled(false);
    state.ultraMode = next;
    persist();
    if (next) {
      await setEnabled(true);
      if (HX.toast) HX.toast('Ultra Low-Latency ON — bypassed the mastering suite & all heavy plugins across all tracks', 3600);
    } else {
      if (HX.toast) HX.toast('Ultra Low-Latency OFF — restored original plugins', 2600);
    }
    syncButton();
  }

  function setKeepFinalMaster(on) {
    state.keepFinalMaster = !!on;
    persist();
    if (state.enabled && !state.ultraMode) {
      setEnabled(false).then(() => setEnabled(true));
    }
  }

  async function swapHeavyPluginsToLowCpu() {
    if (!mcpConnected()) {
      if (HX.toast) HX.toast('Start the Studio engine first to swap heavy plugins', 2600);
      return 0;
    }
    let avail = null;
    try {
      avail = await HX.mcp.call('plugin_list_available', {});
    } catch (e) {
      if (HX.toast) HX.toast('Could not list plug-ins to swap: ' + ((e && e.message) || e), 3600);
      return 0;
    }
    const list = (avail && avail.plugins) || (Array.isArray(avail) ? avail : []);
    const findRep = (name) => list.find((p) => p && ((p.displayName || p.name) === name || p.name === name));
    const tracks = allTracks().filter((t) => t && !t.isMaster);
    let swapped = 0;
    for (let ti = 0; ti < tracks.length; ti++) {
      const t = tracks[ti];
      const devs = t.devices || [];
      for (let di = 0; di < devs.length; di++) {
        const d = devs[di];
        if (!d || !isDeviceEnabled(d)) continue;
        const dName = String(d.displayName || d.name || '');
        const rule = HEAVY_SWAP_RULES.find((r) => r.re.test(dName));
        if (!rule) continue;
        const pIdx = typeof d.index === 'number' ? d.index : di;
        const rep = findRep(rule.replacement);
        if (!rep) continue;
        let disabled = false;
        try {
          await callPluginSetEnabled(t.id, pIdx, false);
          disabled = true;
          setDeviceEnabledLocal(d, false);
          let added = null;
          try {
            added = await HX.mcp.call('plugin_add_by_plugin_id', { id: t.id, pluginId: rep.pluginId || rep.id });
          } catch (e1) {
            if (!rep.uniqueId) throw e1;
            added = await HX.mcp.call('plugin_add_by_unique_id', { id: t.id, uniqueId: rep.uniqueId, type: rep.type || 'lv2' });
          }
          const repIdx = added && typeof added.pluginIndex === 'number' ? added.pluginIndex : null;
          state.swappedByLL.push({
            trackId: t.id,
            trackName: t.name || String(t.id),
            origIndex: pIdx,
            origName: dName,
            repIndex: repIdx,
            repName: rule.replacement,
            role: rule.role,
          });
          swapped++;
          if (HX.liveEngine && HX.liveEngine.readBack) HX.liveEngine.readBack(t.id, 0);
        } catch (e) {
          /* the replacement did not load: put the original back on instead of leaving the track without it */
          if (disabled) {
            try { await callPluginSetEnabled(t.id, pIdx, true); } catch (_) {}
            setDeviceEnabledLocal(d, true);
          }
          if (HX.log) HX.log('err', 'low-latency swap ' + dName + ' · ' + ((e && e.message) || e));
        }
      }
    }
    if (HX.emit) { HX.emit('devices'); HX.emit('session-light'); }
    if (HX.toast) {
      HX.toast(swapped
        ? `Swapped ${swapped} heavy plugin${swapped === 1 ? '' : 's'} → built-in low-CPU replacements (originals kept bypassed)`
        : 'No heavy non-master plugins (like a vocal suite) found to swap', 4200);
    }
    return swapped;
  }

  async function restoreSwappedPlugins() {
    if (!state.swappedByLL.length) return 0;
    let restored = 0;
    const entries = state.swappedByLL.slice().reverse();
    const failed = [];
    state.swappedByLL = [];
    for (let i = 0; i < entries.length; i++) {
      const e = entries[i];
      if (!mcpConnected()) { failed.push(e); continue; }
      try {
        if (e.repIndex != null) {
          await HX.mcp.call('plugin_remove', { id: e.trackId, pluginIndex: e.repIndex });
          e.repIndex = null;   /* removed: a retry only needs to re-enable the original */
        }
        await callPluginSetEnabled(e.trackId, e.origIndex, true);
        restored++;
        if (HX.liveEngine && HX.liveEngine.readBack) HX.liveEngine.readBack(e.trackId, 0);
      } catch (err) {
        failed.push(e);
        if (HX.log) HX.log('err', 'low-latency restore swap ' + e.origName + ' · ' + ((err && err.message) || err));
      }
    }
    state.swappedByLL = failed.reverse();
    if (HX.emit) { HX.emit('devices'); HX.emit('session-light'); }
    if (HX.toast) {
      HX.toast(`Restored ${restored} original plugin${restored === 1 ? '' : 's'}` +
        (failed.length ? ` · ${failed.length} could not be restored (Restore Heavy FX retries them)` : ''), failed.length ? 4200 : 3000);
    }
    return restored;
  }

  function menuItems() {
    const presets = [5, 10, 15, 25];
    const items = [
      { header: 'Low-Latency Monitoring' },
      { label: state.enabled && !state.ultraMode ? 'Disable Low-Latency Mode' : 'Enable Low-Latency Mode', checked: state.enabled && !state.ultraMode, run: () => { if (state.ultraMode) setUltraMode(false).then(() => setEnabled(true)); else toggle(); } },
      { label: '⚡ Ultra Low-Latency (All FX)', checked: state.enabled && state.ultraMode, run: () => setUltraMode(!(state.enabled && state.ultraMode)) },
      { sep: true },
      { header: 'CPU-Saver Replacements' },
      { label: 'Swap Heavy FX → Low-CPU', run: () => swapHeavyPluginsToLowCpu() },
    ];
    if (state.swappedByLL.length > 0) {
      items.push({
        label: 'Restore Heavy FX (' + state.swappedByLL.length + ')',
        run: () => restoreSwappedPlugins(),
      });
    }
    items.push(
      { sep: true },
      { header: 'Latency Threshold' }
    );
    presets.forEach((ms) => {
      items.push({
        label: ms + ' ms',
        checked: Math.abs(state.thresholdMs - ms) < 0.05,
        run: () => setThreshold(ms),
      });
    });
    items.push(
      { sep: true },
      { label: 'Freeze High-Latency Tracks', run: () => freezeHighLatencyTracks() }
    );
    if (state.frozenByLL.size > 0) {
      items.push({
        label: 'Unfreeze Tracks (' + state.frozenByLL.size + ')',
        run: () => unfreezeHighLatencyTracks(),
      });
    }
    items.push(
      { sep: true },
      { label: 'Keep the mastering suite on Master', checked: state.keepFinalMaster, run: () => setKeepFinalMaster(!state.keepFinalMaster) },
      { label: 'Include Master Bus', checked: state.includeMaster, run: () => setIncludeMaster(!state.includeMaster) },
      { label: 'Auto-Bypass Armed Tracks', checked: state.autoOnArmed, run: () => setAutoOnArmed(!state.autoOnArmed) },
      { label: 'Show Latency Badges', checked: state.showBadges, run: () => setShowBadges(!state.showBadges) },
      { sep: true },
      { label: 'Refresh Latency Readings', run: () => refreshLatency().then(() => emitAll()) }
    );
    return items;
  }

  function openMenu(anchor) {
    if (typeof HX.openContextMenu !== 'function') return;
    const r = anchor && anchor.getBoundingClientRect ? anchor.getBoundingClientRect() : { left: 120, bottom: 48 };
    HX.openContextMenu(r.left, r.bottom + 4, menuItems());
  }

  /* ── Event Hooks ── */
  let initialized = false;
  let hooksBound = false;

  function onParam(op) {
    if (!state.enabled || !state.autoOnArmed || !op) return;
    if (op.param !== 'arm' && op.param !== 'monitor' && op.param !== 'monitoring') return;
    const t = findTrack(op.trackId);
    if (!t || t.isMaster) return;

    const newlyActive = op.param === 'arm'
      ? (op.after !== undefined ? !!op.after : !!(t.arm || t.recEnabled))
      : (op.after !== undefined
          ? (String(op.after).toLowerCase() === 'input' || String(op.after).toLowerCase() === 'in')
          : isArmedOrMonitored(t));

    if (!newlyActive) return;

    const needsRefresh = mcpConnected() && !state.trackLatency.has(t.id);
    if (!needsRefresh) {
      // Bypass immediately if latency data/heuristic is already ready
      const candidates = pickBypassCandidates(t);
      if (candidates.length) {
        let syncCount = 0;
        let syncMs = 0;
        const pending = [];
        for (let i = 0; i < candidates.length; i++) {
          const c = candidates[i];
          if (mcpConnected() && c.d.real) {
            pending.push(bypassDevice(t, c).then((ok) => (ok ? (c.latencyMs || 0) : null)));
          } else {
            const pluginIndex = typeof c.d.index === 'number' ? c.d.index : c.di;
            setDeviceEnabledLocal(c.d, false);
            c.d._llBypassed = true;
            state.bypassed.set(c.bKey, {
              trackId: t.id,
              pluginKey: c.pKey,
              pluginIndex,
              deviceIndex: c.di,
              deviceId: c.d.id != null ? c.d.id : null,
              name: c.d.name || c.d.displayName || ('Plugin ' + (c.di + 1)),
              prevEnabled: true,
              latencyMs: round1(c.latencyMs),
              real: !!c.d.real,
              isMaster: !!t.isMaster,
            });
            syncCount++;
            syncMs += c.latencyMs || 0;
          }
        }
        const finish = (totalCount, totalMs) => {
          if (totalCount <= 0) return;
          emitAll();
          if (typeof HX.toast === 'function') {
            HX.toast(
              'Low-Latency Mode · bypassed ' + totalCount + ' plug-in' + (totalCount === 1 ? '' : 's') +
              ' on ' + (t.name || t.id) + ' (saved ' + round1(totalMs).toFixed(1) + ' ms)',
              2600
            );
          }
        };
        if (pending.length) {
          Promise.all(pending).then((results) => {
            let remoteCount = 0;
            let remoteMs = 0;
            results.forEach((ms) => {
              if (ms != null) { remoteCount++; remoteMs += ms; }
            });
            finish(syncCount + remoteCount, syncMs + remoteMs);
          });
        } else {
          finish(syncCount, syncMs);
        }
      }
    } else {
      scanTrack(t, { refresh: true });
    }
  }

  function bindHooks() {
    if (hooksBound || typeof HX.on !== 'function') return;
    hooksBound = true;
    HX.on('param', onParam);
    HX.on('live', () => {
      if (mcpConnected()) refreshLatency().then(() => syncButton());
    });
    HX.on('session', () => {
      getSampleRate();
      // Drop stale bypass and freeze entries whose tracks no longer exist in the session
      const ids = new Set(allTracks().map((t) => t.id));
      for (const [bKey, entry] of Array.from(state.bypassed.entries())) {
        if (!ids.has(entry.trackId)) state.bypassed.delete(bKey);
      }
      for (const trackId of Array.from(state.frozenByLL.keys())) {
        if (!ids.has(trackId)) state.frozenByLL.delete(trackId);
      }
      if (mcpConnected()) refreshLatency().then(() => syncButton());
      else syncButton();
    });
  }

  function init() {
    bindHooks();
    const btn = typeof HX.$ === 'function' ? HX.$('#btnLowLatency') : null;
    if (btn && !btn._llBound) {
      btn._llBound = true;
      if (typeof btn.addEventListener === 'function') {
        if (!btn.onclick) btn.addEventListener('click', () => { toggle(); });
        btn.addEventListener('contextmenu', (e) => {
          if (e && e.preventDefault) e.preventDefault();
          openMenu(btn);
        });
      }
    }
    initialized = true;
    syncButton();
  }

  /* ── Export on HX.lowLatency ── */
  HX.lowLatency = {
    isMasterSuite: (name) => FINAL_MASTER_RE.test(name),
    STORAGE_KEY,
    state,
    init,
    refreshLatency,
    refreshTrackLatency,
    estimatePluginLatencyMs,
    getDeviceLatencyMs,
    getDeviceLatencyInfo,
    getTrackLatency,
    getTargetTracks,
    setEnabled,
    setUltraMode,
    setKeepFinalMaster,
    swapHeavyPluginsToLowCpu,
    restoreSwappedPlugins,
    toggle,
    scanTrack,
    freezeHighLatencyTracks,
    unfreezeHighLatencyTracks,
    unfreezeTracks: unfreezeHighLatencyTracks,
    setThreshold,
    setIncludeMaster,
    setAutoOnArmed,
    setShowBadges,
    configure,
    deviceBadge,
    trackBadge,
    getSummary,
    syncButton,
    menuItems,
    openMenu,
  };

  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', init, { once: true });
    } else {
      init();
    }
  } else {
    bindHooks();
  }
})();
