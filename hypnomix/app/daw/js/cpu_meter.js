/* Hypnomix · Live CPU & Disk Overload Meter (Ableton Live 12 style) in the top bar.
   Displays live DSP CPU % (0%–100%) with color thresholds:
     - normal: < 60%
     - warn (warm amber): 60% – 84%
     - high (red): >= 85%
   Plus a `D` disk-overload / xrun indicator badge that latches on xruns or disk overload and clears on click.
   Reads `dspLoad` / `xruns` / `diskOverload` from the meter stream (`meter-frame`), polls `engine_get_latency`,
   `session_get_info`, or `/api/daw/state` when connected to a live engine, and shows a realistic low simulated
   CPU % in Demo mode. */
(function () {
  'use strict';

  const HX = window.HX;
  const POLL_MS = 1500;
  const DEMO_MS = 500;
  const STREAM_FRESH_MS = 2500;

  let rootEl = null;
  let barEl = null;
  let pctEl = null;
  let diskEl = null;

  let initialized = false;
  let pollTimer = null;
  let polling = false;

  let currentPct = 0;
  let currentLevel = 'normal';
  let currentSource = 'demo';
  let overloadLatched = false;
  let overloadReason = '';
  let lastXruns = null;
  let baselineXruns = 0;
  let lastStreamAt = 0;
  let demoPct = 4;
  let lastDemoAt = 0;

  function clampPct(v) {
    const n = Number(v);
    if (!Number.isFinite(n)) return 0;
    return Math.max(0, Math.min(100, n));
  }

  /* Settings, CPU & Engine, High CPU Warning Threshold: red from there on, amber 25 % below it */
  let highPct = 85;
  function setHigh(pct) {
    const n = Number(pct);
    if (!(n >= 50 && n <= 100) || n === highPct) return;
    highPct = n;
    setCpu(currentPct);
  }

  function levelFor(pct) {
    const p = clampPct(pct);
    if (p >= highPct) return 'high';
    if (p >= highPct - 25) return 'warn';
    return 'normal';
  }

  function extractPct(obj) {
    if (!obj || typeof obj !== 'object') return null;
    if (obj.cpuPct != null && Number.isFinite(Number(obj.cpuPct))) return clampPct(obj.cpuPct);
    if (obj.cpu_pct != null && Number.isFinite(Number(obj.cpu_pct))) return clampPct(obj.cpu_pct);
    /* the engine's dsp_load is always a percent (0-100, maybe fractional): 0.4 means 0.4 %, never 40 % */
    const dsp = obj.dspLoad != null ? obj.dspLoad : obj.dsp_load;
    if (dsp != null && Number.isFinite(Number(dsp))) return clampPct(dsp);
    const raw =
      obj.cpuLoad != null ? obj.cpuLoad :
      obj.cpu_load != null ? obj.cpu_load :
      obj.cpu != null ? obj.cpu : null;
    if (raw == null || !Number.isFinite(Number(raw))) return null;
    const n = Number(raw);
    if (n > 0 && n <= 1 && !Number.isInteger(n)) return clampPct(n * 100);
    return clampPct(n);
  }

  function extractXruns(obj) {
    if (!obj || typeof obj !== 'object') return null;
    const raw =
      obj.xruns != null ? obj.xruns :
      obj.xrunCount != null ? obj.xrunCount :
      obj.xrun_count != null ? obj.xrun_count : null;
    if (raw == null || !Number.isFinite(Number(raw))) return null;
    return Math.max(0, Math.floor(Number(raw)));
  }

  function extractDiskOverload(obj) {
    if (!obj || typeof obj !== 'object') return false;
    return !!(obj.diskOverload || obj.disk_overload || obj.overload);
  }

  function updateInfo() {
    if (!rootEl) return;
    const rounded = Math.round(currentPct);
    const modeLabel = currentSource === 'demo' ? 'Demo mode' :
      currentSource === 'none' ? 'live engine (no DSP telemetry)' : 'live engine';
    let info = 'DSP CPU ' + rounded + '% (' + modeLabel + ')';
    if (overloadLatched) {
      info += ' · Disk / xrun overload' + (overloadReason ? ' (' + overloadReason + ')' : '') + ' — click D to clear';
    }
    rootEl.dataset.info = info;
  }

  /* the top bar is written only when what it shows changed (the demo step and every stream frame used to rewrite it) */
  let lastRenderKey = '';
  function render() {
    const rounded = Math.round(currentPct);
    const key = rounded + '|' + currentLevel + '|' + currentSource + '|' + (overloadLatched ? 1 : 0) + '|' + overloadReason;
    if (rootEl && key === lastRenderKey) return;
    if (rootEl) lastRenderKey = key;
    if (rootEl) {
      rootEl.dataset.level = currentLevel;
      rootEl.classList.toggle('is-warn', currentLevel === 'warn');
      rootEl.classList.toggle('is-high', currentLevel === 'high');
    }
    if (barEl) {
      barEl.style.width = rounded + '%';
    }
    if (pctEl) {
      pctEl.textContent = rounded + '%';
    }
    if (diskEl) {
      diskEl.classList.toggle('overload', overloadLatched);
      diskEl.setAttribute('aria-pressed', overloadLatched ? 'true' : 'false');
      diskEl.title = overloadLatched
        ? 'Disk / xrun overload' + (overloadReason ? ' (' + overloadReason + ')' : '') + ' — click to clear'
        : 'Disk / xrun overload indicator (normal)';
    }
    updateInfo();
  }

  function setCpu(pct, source) {
    currentPct = clampPct(pct);
    currentLevel = levelFor(currentPct);
    if (source) currentSource = source;
    render();
  }

  function latchOverload(reason) {
    overloadLatched = true;
    overloadReason = reason ? String(reason) : 'overload';
    render();
  }

  function clearOverload() {
    overloadLatched = false;
    overloadReason = '';
    if (lastXruns !== null) baselineXruns = lastXruns;
    render();
  }

  function ingest(payload, source) {
    if (!payload || typeof payload !== 'object') return false;
    let found = false;
    const pct = extractPct(payload);
    if (pct !== null) {
      setCpu(pct, source || 'live');
      found = true;
    }
    const xruns = extractXruns(payload);
    if (xruns !== null) {
      const prev = lastXruns === null ? baselineXruns : lastXruns;
      lastXruns = xruns;
      render();
      if (xruns > prev) {
        const delta = xruns - prev;
        latchOverload(delta + ' xrun' + (delta === 1 ? '' : 's'));
      }
      found = true;
    }
    if (extractDiskOverload(payload)) {
      latchOverload('disk overload');
      found = true;
    }
    return found;
  }

  async function poll() {
    if (polling) return false;
    if (HX.reopening) return false;
    if (!HX.mcp || !HX.mcp.connected) return false;
    if (performance.now() - lastStreamAt < STREAM_FRESH_MS) return true;
    polling = true;
    try {
      if (HX.mcp.has && HX.mcp.has('engine_get_latency')) {
        try {
          const lat = await HX.mcp.call('engine_get_latency', {}, { quiet: true });
          if (ingest(lat, 'engine_get_latency')) return true;
        } catch (e) {}
      }
      if (HX.mcp.has && HX.mcp.has('session_get_info')) {
        try {
          const info = await HX.mcp.call('session_get_info', {}, { quiet: true });
          if (ingest(info, 'session_get_info')) return true;
        } catch (e) {}
      }
      if (HX.api && HX.api.inApp && typeof HX.api.get === 'function') {
        try {
          const st = await HX.api.get('/api/daw/state');
          if (ingest(st, 'state')) return true;
        } catch (e) {}
      }
      if (currentSource === 'demo') setCpu(0, 'none');
      return false;
    } finally {
      polling = false;
    }
  }

  function stepDemo(now) {
    if (now - lastDemoAt < DEMO_MS) return;
    lastDemoAt = now;
    const playing = !!(HX.T && HX.T.playing);
    /* stopped, the demo shows a steady idle load: the frame loop sleeps then, and a number left mid-wobble would stay */
    if (!playing) { demoPct = 3; setCpu(demoPct, 'demo'); return; }
    const target = 12;
    const jitter = (Math.random() - 0.5) * 3.5;
    demoPct = clampPct(demoPct + jitter + (target - demoPct) * 0.3);
    if (demoPct < 1) demoPct = 1;
    if (demoPct > 35) demoPct = 35;
    setCpu(demoPct, 'demo');
  }

  /* the engine poll runs only while it can tell something: connected, the window shown, the Start screen gone.
     (It used to tick every 1.5 s for ever, also with no engine and behind a hidden window.) */
  function pollWanted() {
    if (!HX.mcp || !HX.mcp.connected) return false;
    if (typeof document !== 'undefined' && document.hidden) return false;
    return HX.mode !== 'noengine';
  }

  function stopPoll() {
    if (pollTimer != null && typeof clearInterval === 'function') clearInterval(pollTimer);
    pollTimer = null;
  }

  function startPoll() {
    if (!pollWanted()) { stopPoll(); return; }
    if (pollTimer != null || typeof setInterval !== 'function') return;
    pollTimer = setInterval(() => {
      if (!pollWanted()) { stopPoll(); return; }
      poll();
    }, POLL_MS);
  }

  function init() {
    if (initialized) return;
    rootEl = HX.$('#cpuMeter');
    barEl = HX.$('#cpuBar');
    pctEl = HX.$('#cpuPct');
    diskEl = HX.$('#cpuDisk');
    if (!rootEl) return;
    initialized = true;

    if (diskEl) {
      diskEl.addEventListener('click', (e) => {
        e.stopPropagation();
        clearOverload();
      });
    }

    if (typeof HX.on === 'function') {
      HX.on('meter-frame', (m) => {
        if (!m || typeof m !== 'object') return;
        if (ingest(m, 'stream')) {
          lastStreamAt = performance.now();
        }
      });
      HX.on('live', () => {
        if (HX.mcp && HX.mcp.connected) {
          poll();
          startPoll();
        } else {
          stopPoll();
          lastStreamAt = 0;
          lastXruns = null;
          baselineXruns = 0;
        }
      });
      HX.on('mode', () => startPoll());
    }
    if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
      document.addEventListener('visibilitychange', () => startPoll());
    }

    if (typeof HX.onFrame === 'function') {
      HX.onFrame((beat, dt, now) => {
        if (typeof document !== 'undefined' && document.hidden) return;
        if ((HX.mcp && HX.mcp.connected) || HX.mode === 'noengine') return;
        stepDemo(now);
      });
    }

    render();
    startPoll();
  }

  HX.cpuMeter = {
    init,
    setCpu,
    latchOverload,
    clearOverload,
    ingest,
    poll,
    polling: () => pollTimer != null,
    levelFor,
    setHigh,
    state: () => ({
      pct: Math.round(currentPct),
      level: currentLevel,
      overload: overloadLatched,
      reason: overloadReason,
      xruns: lastXruns,
      source: currentSource,
      mode: HX.mcp && HX.mcp.connected ? 'live' : 'demo',
    }),
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init, { once: true });
  } else {
    init();
  }
})();
