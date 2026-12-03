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
  let dropsEl = null;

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

  function levelFor(pct) {
    const p = clampPct(pct);
    if (p >= 85) return 'high';
    if (p >= 60) return 'warn';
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

  function render() {
    const rounded = Math.round(currentPct);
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
    if (dropsEl) {
      const n = lastXruns || 0;
      dropsEl.hidden = !(n > 0);
      dropsEl.textContent = n > 0 ? n + (n === 1 ? ' drop' : ' drops') : '';
      dropsEl.title = n > 0 ? n + (n === 1 ? ' dropout' : ' dropouts') + ' since the engine started' : '';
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
    const target = playing ? 12 : 3;
    const jitter = (Math.random() - 0.5) * 3.5;
    demoPct = clampPct(demoPct + jitter + (target - demoPct) * 0.3);
    if (demoPct < 1) demoPct = 1;
    if (demoPct > 35) demoPct = 35;
    setCpu(demoPct, 'demo');
  }

  function startPoll() {
    if (pollTimer) clearInterval(pollTimer);
    pollTimer = setInterval(() => {
      if (HX.mcp && HX.mcp.connected) poll();
    }, POLL_MS);
  }

  function init() {
    if (initialized) return;
    rootEl = HX.$('#cpuMeter');
    barEl = HX.$('#cpuBar');
    pctEl = HX.$('#cpuPct');
    diskEl = HX.$('#cpuDisk');
    dropsEl = HX.$('#cpuDrops');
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
        } else {
          lastStreamAt = 0;
          lastXruns = null;
          baselineXruns = 0;
        }
      });
    }

    if (typeof HX.onFrame === 'function') {
      HX.onFrame((beat, dt, now) => {
        if (HX.mcp && HX.mcp.connected) return;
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
    levelFor,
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
