/* HypnoMix Studio · Ableton Live-style Settings / Preferences Modal (⌘,).
 *
 * Mounts a two-column Preferences modal into #settingsOverlay with 8 fully wired tabs:
 *   1. Audio                     (GET/POST /api/daw/audio, live latency, WebAudio test tone)
 *   2. Monitoring & Low Latency  (HX.lowLatency + HX.cueMon sync)
 *   3. Link, Tempo & MIDI        (HX.sync + HX.midiMap 6-slot surfaces + MIDI ports matrix)
 *   4. Plug-Ins                  (Formats, custom paths, Rescan, PDC, Blocklist / Health)
 *   5. Record, Warp & Launch     (File type, bit depth, count-in, warp, launch quant)
 *   6. Look & Feel               (5 themes, 6 accent schemes, UI zoom, keymap, follow, layout)
 *   7. Library & File / Folder   (Collect, autosave, undo steps, templates quick actions)
 *   8. CPU & Engine              (DSP threads, metering mode, live engine diagnostics)
 *
 * Public API:
 *   HX.settings.open(tabId?)
 *   HX.settings.close()
 *   HX.settings.toggle(tabId?)
 *   HX.settings.isOpen()
 *   HX.settings.get(section, key)
 *   HX.settings.refresh(refreshDevices?)
 */
(function () {
  'use strict';

  const HX = (window.HX = window.HX || {});
  const STORAGE_KEY = 'hx.studio.settings.v1';

  /* ── Safe element builder (uses HX.h when present, with full fallback) ── */
  function h(sel, attrs, ...kids) {
    if (typeof HX.h === 'function') {
      return HX.h(sel, attrs, ...kids);
    }
    const m = String(sel || 'div').match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)$/i);
    const el = document.createElement((m && m[1]) || 'div');
    if (m && m[2]) {
      m[2].replace(/([.#])([\w-]+)/g, (_, t, n) => {
        if (t === '.') el.classList.add(n);
        else el.id = n;
      });
    }
    if (attrs) {
      for (const k in attrs) {
        const v = attrs[k];
        if (v == null || v === false) continue;
        if (k === 'style' && typeof v === 'object') {
          for (const sk in v) {
            if (v[sk] != null) el.style[sk] = v[sk];
          }
        } else if (k.startsWith('on') && typeof v === 'function') {
          el.addEventListener(k.slice(2), v);
        } else if (k === 'text') {
          el.textContent = v;
        } else if (k === 'hidden') {
          el.hidden = !!v;
        } else if (k === 'value') {
          el.value = String(v);
          if (typeof el.setAttribute === 'function') el.setAttribute('value', String(v));
        } else {
          el.setAttribute(k, v === true ? '' : String(v));
        }
      }
    }
    const flat = kids.flat ? kids.flat(Infinity) : kids;
    for (const k of flat) {
      if (k == null || k === false) continue;
      el.append(k && k.nodeType ? k : String(k));
    }
    return el;
  }

  function qs(sel, root) {
    if (root && typeof root.querySelector === 'function') return root.querySelector(sel);
    if (typeof HX.$ === 'function') return HX.$(sel, root);
    return typeof document !== 'undefined' && document.querySelector ? document.querySelector(sel) : null;
  }

  function toast(msg, ms) {
    if (typeof HX.toast === 'function') HX.toast(msg, ms);
  }

  function emit(ev, data) {
    if (typeof HX.emit === 'function') HX.emit(ev, data);
  }

  /* ── Constants matching daw_audio.py DEFAULT_SETTINGS ── */
  const TABS = [
    { id: 'audio',      label: 'Audio',             fullTitle: 'Audio',                    icon: '🔊', desc: 'Audio driver, I/O devices, sample rate, buffer size, and latency' },
    { id: 'monitoring', label: 'Monitoring',        fullTitle: 'Monitoring & Low Latency', icon: '🎧', desc: 'Low-latency monitoring mode and headphone / cue routing' },
    { id: 'midi',       label: 'Link & MIDI',       fullTitle: 'Link, Tempo & MIDI',       icon: '🎹', desc: 'Ableton Link, MIDI clock, control surfaces, and MIDI ports' },
    { id: 'plugins',    label: 'Plug-Ins',          fullTitle: 'Plug-Ins',                 icon: '🧩', desc: 'AU / VST3 / VST2 / LV2 formats, scan folders, PDC, and blocklist' },
    { id: 'record',     label: 'Record & Launch',   fullTitle: 'Record, Warp & Launch',    icon: '⏺', desc: 'Recording format, count-in, clip warping, and launch quantization' },
    { id: 'look',       label: 'Look & Feel',       fullTitle: 'Look & Feel',              icon: '🎨', desc: 'Themes, accent schemes, UI zoom, keymaps, and layout' },
    { id: 'library',    label: 'Library & Files',   fullTitle: 'Library & File / Folder',  icon: '📁', desc: 'Project file collection, auto-save, undo history, and templates' },
    { id: 'engine',     label: 'CPU & Engine',      fullTitle: 'CPU & Engine',             icon: '⚡', desc: 'DSP threading, metering mode, warnings, and live diagnostics' },
    { id: 'prefs',      label: 'Preferences',       fullTitle: 'HypnoDAW Preferences',     icon: '🎚', desc: 'Loudness targets, vocal/bass balance, protected tracks & AI mix habits' },
    { id: 'generative', label: 'Generative Music',  fullTitle: 'Generative Music Mode',    icon: '✦',  desc: 'Discrete opt-in AI composition view (✦ Compose view & ✦ AI Part generator) and model engines' },
  ];

  /* the driver always needs a restart; devices, sample rate and buffer switch live when the engine can
     (when the engine lists audio_set_device), and need a restart with an engine without it */
  const LIVE_SWAP_AUDIO_KEYS = ['input_device', 'output_device', 'sample_rate', 'buffer_size'];
  const canSwapLive = () => !!(HX.mcp && HX.mcp.connected && typeof HX.mcp.has === 'function' && HX.mcp.has('audio_set_device'));
  const restartAudioKeys = () => (canSwapLive() ? ['backend'] : ['backend'].concat(LIVE_SWAP_AUDIO_KEYS));
  function hasEngineTool(name) {
    if (!HX.mcp || !HX.mcp.connected || typeof HX.mcp.call !== 'function') return false;
    const alt = name.includes('/') ? name.replace(/\//g, '_') : name.replace(/_/, '/');
    if (Array.isArray(HX.mcp.tools)) return HX.mcp.tools.includes(name) || HX.mcp.tools.includes(alt);
    return typeof HX.mcp.has === 'function' && !!(HX.mcp.has(name) || HX.mcp.has(alt));
  }
  function engineToolName(name) {
    const alt = name.includes('/') ? name.replace(/\//g, '_') : name.replace(/_/, '/');
    if (HX.mcp && Array.isArray(HX.mcp.tools) && !HX.mcp.tools.includes(name) && HX.mcp.tools.includes(alt)) return alt;
    return name;
  }
  function getEngineCapabilities() {
    return {
      surfaces: hasEngineTool('surface_list') && hasEngineTool('surface_set_active'),
      surfacePorts: hasEngineTool('surface_set_ports'),
      reducedLatencyMonitoring: hasEngineTool('session_set_reduced_latency_monitoring'),
      pdcToggle: hasEngineTool('session_set_pdc') || hasEngineTool('engine_set_pdc'),
      driverErrorComp: hasEngineTool('audio_set_latency_compensation') || hasEngineTool('engine_set_driver_error_comp'),
      dspThreads: hasEngineTool('engine_set_dsp_threads'),
      midiClockDelay: hasEngineTool('sync_set_midi_clock_delay') || hasEngineTool('transport_set_midi_clock_delay'),
    };
  }
  function makeHonestBadge(live, liveLabel, fallbackLabel) {
    return h('span.st-cap-badge' + (live ? '.live' : '.readonly'), {
      style: {
        display: 'inline-block',
        marginLeft: '6px',
        padding: '1px 6px',
        borderRadius: '4px',
        fontSize: '10px',
        fontWeight: '600',
        opacity: live ? '0.95' : '0.78',
      },
    }, live ? liveLabel : fallbackLabel);
  }
  const DEFAULT_BACKENDS = ['CoreAudio', 'JACK', 'PortAudio', 'None (Dummy)'];
  const DEFAULT_SAMPLE_RATES = [44100, 48000, 88200, 96000];
  const DEFAULT_BUFFER_SIZES = [32, 64, 128, 256, 512, 1024, 2048];
  const CUE_OUT_PAIRS = [
    { value: '1-2', label: '1-2 Main' },
    { value: '3-4', label: '3-4 Headphones' },
    { value: '5-6', label: '5-6' },
    { value: '7-8', label: '7-8' },
  ];
  const FALLBACK_CONTROL_SURFACES = [
    'None',
    'Ableton Push 2 / 3',
    'Novation Launchpad Pro / X',
    'Akai APC40 mkII',
    'Mackie Control Universal',
    'Akai MPK',
    'Arturia KeyLab',
    'Novation Launchkey',
    'Komplete Kontrol',
    'Generic MIDI',
  ];
  const FALLBACK_THEMES = [
    { id: 'dark',             label: 'Studio Dark',             chip: '#161a22', accent: '#f5a623' },
    { id: 'session-classic',  label: 'Ableton Classic (Gray)',  chip: '#a4a4a4', accent: '#ff9d1c' },
    { id: 'session-mid-dark', label: 'Ableton Dark (Mid-Gray)', chip: '#4b4b4b', accent: '#ff9e1b' },
    { id: 'midnight',         label: 'Deep Midnight',           chip: '#0c2147', accent: '#38bdf8' },
    { id: 'forest',           label: 'Emerald Studio',          chip: '#0f2a1f', accent: '#34d399' },
    { id: 'crimson',          label: 'Obsidian Crimson',        chip: '#281018', accent: '#ff4d6d' },
    { id: 'slate',            label: 'Teal Hardware',           chip: '#20363e', accent: '#2dd4bf' },
    { id: 'analog',           label: 'Analog Console (Wood)',   chip: '#302015', accent: '#f4b942' },
    { id: 'psychedelic',      label: 'Psychedelic Future',      chip: '#160738', accent: '#00f5ff' },
    { id: 'rainbow',          label: 'Maximum Rainbow',         chip: '#16161f', accent: '#ff4fd8' },
    { id: 'light',            label: 'Crisp Daylight (White)',  chip: '#f2f4f7', accent: '#2563eb' },
    { id: 'paper',            label: 'Warm Parchment',          chip: '#e8d7ba', accent: '#b24921' },
  ];
  function getThemesList() {
    if (HX.themes && Array.isArray(HX.themes.THEMES) && HX.themes.THEMES.length) return HX.themes.THEMES;
    return FALLBACK_THEMES;
  }
  const SCHEMES = [
    { id: 'amber',   label: 'Amber',   swatch: '#e0895d' },
    { id: 'cyan',    label: 'Cyan',    swatch: '#5cc8d8' },
    { id: 'emerald', label: 'Emerald', swatch: '#5bc98c' },
    { id: 'violet',  label: 'Violet',  swatch: '#b098f0' },
    { id: 'rose',    label: 'Rose',    swatch: '#f07b94' },
    { id: 'cobalt',  label: 'Cobalt',  swatch: '#6fa3f5' },
  ];
  const ZOOM_PRESETS = [
    { pct: 70,  label: '70%' },
    { pct: 80,  label: '80%' },
    { pct: 90,  label: '90%' },
    { pct: 100, label: '100%', key: 'xlarge' },
    { pct: 110, label: '110%' },
    { pct: 120, label: '120%' },
    { pct: 130, label: '130%' },
  ];
  const FALLBACK_KEYMAPS = [
    { id: 'ableton',  name: 'Ableton Live' },
    { id: 'logic',    name: 'Logic-style' },
    { id: 'flstudio', name: 'FL-style' },
    { id: 'pt',       name: 'PT-style' },
  ];
  const LAUNCH_QUANTS = ['None', '8 Bars', '4 Bars', '2 Bars', '1 Bar', '1/2', '1/4', '1/8', '1/16', '1/32'];
  const QUANT_LABEL_TO_CODE = {
    'None': 'none', '8 Bars': '8bars', '4 Bars': '4bars', '2 Bars': '2bars',
    '1 Bar': 'bar', '1/2': 'half', '1/4': 'beat', '1/8': 'eighth', '1/16': 'sixteenth', '1/32': 'thirtysecond',
  };

  function defaultSettings() {
    const isWin = typeof navigator !== 'undefined' && /Win/i.test(navigator.platform || navigator.userAgent || '');
    return {
      audio: {
        backend: isWin ? 'PortAudio' : 'CoreAudio',
        input_device: 'None',
        output_device: 'Default',
        headphone_device: 'Default',
        cue_out_pair: '3-4',
        sample_rate: 48000,
        buffer_size: 256,
        driver_error_comp_ms: 0.0,
        test_tone_hz: 440,
        test_tone_db: -12,
      },
      monitoring: {
        low_latency_mode: false,
        low_latency_threshold_ms: 10.0,
        low_latency_auto_armed: true,
        low_latency_include_master: true,
        solo_mode: 'sip',
        cue_volume: 0.85,
        cue_mix: 1.0,
        metronome_output: 'master',
        dim_db: -12,
        input_monitoring_default: 'auto',
      },
      midi: {
        link_enabled: false,
        link_start_stop: false,
        send_midi_clock: false,
        midi_clock_delay_ms: 0.0,
        takeover_mode: 'none',
        control_surfaces: [],
        ports: {},
      },
      plugins: {
        use_au: !(typeof navigator !== 'undefined' && /Win/i.test(navigator.platform || navigator.userAgent || '')),
        use_vst3: true,
        use_vst2: false,
        use_lv2: true,
        custom_vst3_dir: '',
        custom_vst2_dir: '',
        pdc_enabled: true,
        reduced_latency_monitoring: true,
        show_latency_badges: true,
      },
      record_warp_launch: {
        file_type: 'wav',
        bit_depth: 24,
        count_in: '0',
        exclusive_arm: false,
        exclusive_solo: false,
        auto_warp_long: true,
        default_warp_mode: 'beats',
        create_fades: true,
        default_launch_mode: 'trigger',
        default_launch_quant: '1 Bar',
        select_on_launch: true,
        start_playback_with_rec: true,
      },
      library: {
        collect_on_export: true,
        autosave_minutes: 5,
        max_undo_steps: 100,
        create_analysis_files: true,
      },
      performance: {
        dsp_threads: 'auto',
        meter_mode: 'peak_rms',
        high_cpu_warn_pct: 80,
      },
    };
  }

  function clone(obj) {
    try { return JSON.parse(JSON.stringify(obj)); } catch (_) { return obj; }
  }

  function mergeSettings(base, patch) {
    const out = clone(base);
    if (!patch || typeof patch !== 'object') return out;
    for (const sec of Object.keys(out)) {
      if (patch[sec] && typeof patch[sec] === 'object') {
        out[sec] = Object.assign({}, out[sec], patch[sec]);
      }
    }
    return out;
  }

  function loadStoredSettings() {
    try {
      if (typeof localStorage === 'undefined' || !localStorage) return defaultSettings();
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return defaultSettings();
      return mergeSettings(defaultSettings(), JSON.parse(raw));
    } catch (_) {
      return defaultSettings();
    }
  }

  function saveStoredSettings(settings) {
    try {
      if (typeof localStorage !== 'undefined' && localStorage) {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(settings));
      }
    } catch (_) {}
  }

  /* ── Runtime state ── */
  const state = {
    open: false,
    activeTab: 'audio',
    searchQuery: '',
    settings: loadStoredSettings(),
    appliedAudio: null,
    devices: [],
    supportedBackends: DEFAULT_BACKENDS.slice(),
    supportedSampleRates: DEFAULT_SAMPLE_RATES.slice(),
    supportedBufferSizes: DEFAULT_BUFFER_SIZES.slice(),
    serverLatency: null,
    serverRestartRequired: false,
    loadingAudio: false,
    applyingAudio: false,
    rescanningPlugins: false,
    pluginBlocklist: [],
    pluginBypassed: [],
    pluginCount: null,
    engineSurfaces: null,
    followMode: (HX.prefs && typeof HX.prefs.get === 'function' ? HX.prefs.get('followMode', 'page') : 'page') || 'page',
    masterMono: false,
  };
  state.appliedAudio = clone(state.settings.audio);

  async function refreshEngineSurfaces() {
    if (!hasEngineTool('surface_list')) {
      state.engineSurfaces = null;
      return null;
    }
    try {
      const res = await HX.mcp.call(engineToolName('surface_list'), {}, { quiet: true });
      const list = Array.isArray(res)
        ? res
        : (res && (res.surfaces || res.protocols || res.items)) || [];
      const norm = list.map((s) => ({
        name: String((s && (s.name || s.id)) || ''),
        active: !!(s && (s.active || s.enabled)),
        inputPort: String((s && (s.input_port || s.inputPort || s.input || '')) || ''),
        outputPort: String((s && (s.output_port || s.outputPort || s.output || '')) || ''),
      })).filter((s) => s.name);
      state.engineSurfaces = norm;
      const activeList = norm.filter((s) => s.active).slice(0, 6);
      if (activeList.length) {
        const slots = Array.from({ length: 6 }, (_, i) => {
          const item = activeList[i];
          return item
            ? { slot: i + 1, surface: item.name, inputId: item.inputPort, outputId: item.outputPort }
            : { slot: i + 1, surface: 'None', inputId: '', outputId: '' };
        });
        state.settings.midi.control_surfaces = slots;
        saveStoredSettings(state.settings);
      }
      return norm;
    } catch (_) {
      return state.engineSurfaces;
    }
  }

  let prevFocus = null;
  let modalEl = null;
  let navEl = null;
  let bodyEl = null;
  let searchInputEl = null;
  let searchClearEl = null;
  let latPillEl = null;

  /* ── WebAudio Test Tone ── */
  let toneCtx = null;
  let toneOsc = null;
  let toneGain = null;
  let toneActive = false;

  function dbToLinear(db) {
    const n = Number(db);
    if (!Number.isFinite(n) || n <= -120) return 0;
    return Math.pow(10, n / 20);
  }

  function startTestTone() {
    const hz = Number(state.settings.audio.test_tone_hz) || 440;
    const db = Number(state.settings.audio.test_tone_db);
    const linear = dbToLinear(Number.isFinite(db) ? db : -12);
    const Ctx = (typeof window !== 'undefined') && (window.AudioContext || window.webkitAudioContext);
    if (Ctx) {
      try {
        if (!toneCtx || toneCtx.state === 'closed') toneCtx = new Ctx();
        if (toneCtx.state === 'suspended' && typeof toneCtx.resume === 'function') {
          toneCtx.resume().catch(() => {});
        }
        stopTestToneNodesOnly();
        const osc = toneCtx.createOscillator();
        const gain = toneCtx.createGain();
        osc.type = 'sine';
        osc.frequency.value = hz;
        const now = toneCtx.currentTime || 0;
        if (gain.gain && typeof gain.gain.setTargetAtTime === 'function') {
          gain.gain.setValueAtTime(0.0001, now);
          gain.gain.setTargetAtTime(linear, now, 0.015);
        } else if (gain.gain) {
          gain.gain.value = linear;
        }
        osc.connect(gain);
        gain.connect(toneCtx.destination);
        osc.start();
        toneOsc = osc;
        toneGain = gain;
      } catch (e) {
        toast('Audio test tone unavailable: ' + (e && e.message ? e.message : 'WebAudio blocked'), 3200);
      }
    }
    toneActive = true;
    syncTestToneButton();
    emit('settings-test-tone', { active: true, hz, db });
  }

  function stopTestToneNodesOnly() {
    if (toneOsc) {
      try { toneOsc.stop(); } catch (_) {}
      try { toneOsc.disconnect(); } catch (_) {}
      toneOsc = null;
    }
    if (toneGain) {
      try { toneGain.disconnect(); } catch (_) {}
      toneGain = null;
    }
  }

  function stopTestTone() {
    if (toneGain && toneCtx && toneGain.gain && typeof toneGain.gain.setTargetAtTime === 'function') {
      try {
        toneGain.gain.setTargetAtTime(0.0001, toneCtx.currentTime || 0, 0.01);
      } catch (_) {}
    }
    stopTestToneNodesOnly();
    const was = toneActive;
    toneActive = false;
    syncTestToneButton();
    if (was) emit('settings-test-tone', { active: false });
  }

  function updateLiveTestTone() {
    if (!toneActive) return;
    const hz = Number(state.settings.audio.test_tone_hz) || 440;
    const db = Number(state.settings.audio.test_tone_db);
    const linear = dbToLinear(Number.isFinite(db) ? db : -12);
    const now = toneCtx ? (toneCtx.currentTime || 0) : 0;
    if (toneOsc && toneOsc.frequency) {
      if (typeof toneOsc.frequency.setTargetAtTime === 'function') {
        toneOsc.frequency.setTargetAtTime(hz, now, 0.01);
      } else {
        toneOsc.frequency.value = hz;
      }
    }
    if (toneGain && toneGain.gain) {
      if (typeof toneGain.gain.setTargetAtTime === 'function') {
        toneGain.gain.setTargetAtTime(linear, now, 0.015);
      } else {
        toneGain.gain.value = linear;
      }
    }
  }

  function syncTestToneButton() {
    const btn = modalEl ? qs('#stTestToneBtn', modalEl) : null;
    if (!btn) return;
    btn.classList.toggle('tone-on', toneActive);
    btn.setAttribute('aria-pressed', String(toneActive));
    btn.textContent = toneActive ? 'Stop Test Tone' : 'Play Test Tone';
  }

  if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
    window.addEventListener('pagehide', stopTestTone);
  }

  /* ── Latency calculation (matches daw_audio.compute_io_latency) ── */
  function getPdcLatencyMs() {
    if (HX.lowLatency) {
      if (typeof HX.lowLatency.getTotalPdcMs === 'function') {
        const v = Number(HX.lowLatency.getTotalPdcMs());
        if (Number.isFinite(v) && v >= 0) return v;
      }
      if (typeof HX.lowLatency.getSummary === 'function') {
        const s = HX.lowLatency.getSummary();
        if (s) {
          if (s.pdcMs != null && Number.isFinite(Number(s.pdcMs))) return Number(s.pdcMs);
          if (s.engineLatency && typeof s.engineLatency === 'object') {
            const el = s.engineLatency;
            const rawMs = el.pdcMs != null ? el.pdcMs : el.pdc_ms;
            if (rawMs != null && Number.isFinite(Number(rawMs)) && Number(rawMs) > 0) {
              return Number(rawMs);
            }
            const pdcSmp = Number(el.pdcSamples);
            const sr = Number(el.sampleRate) || Number(s.sampleRate) || Number(state.settings.audio.sample_rate) || 48000;
            if (Number.isFinite(pdcSmp) && pdcSmp > 0 && sr > 0) {
              return (pdcSmp / sr) * 1000;
            }
          }
        }
      }
    }
    if (state.serverLatency && Number.isFinite(Number(state.serverLatency.pdc_ms))) {
      return Number(state.serverLatency.pdc_ms);
    }
    return 0;
  }

  function computeLatency(audioOverride) {
    const a = audioOverride || state.settings.audio;
    const sr = Number(a.sample_rate) > 0 ? Number(a.sample_rate) : 48000;
    const buf = Number(a.buffer_size) > 0 ? Number(a.buffer_size) : 256;
    const comp = Number.isFinite(Number(a.driver_error_comp_ms)) ? Number(a.driver_error_comp_ms) : 0;
    const inputMs = (buf / sr) * 1000;
    const outputMs = (buf / sr) * 1000;
    const roundtripMs = inputMs + outputMs + comp;
    const pdcMs = state.settings.plugins.pdc_enabled ? getPdcLatencyMs() : 0;
    const totalMs = roundtripMs + pdcMs;
    const r2 = (n) => Math.round(n * 100) / 100;
    return {
      sample_rate: sr,
      buffer_size: buf,
      driver_error_comp_ms: r2(comp),
      input_ms: r2(inputMs),
      output_ms: r2(outputMs),
      roundtrip_ms: r2(roundtripMs),
      pdc_ms: r2(pdcMs),
      total_ms: r2(totalMs),
    };
  }

  function latencySeverity(rtMs) {
    if (rtMs <= 12) return 'ok';
    if (rtMs <= 25) return 'warn';
    return 'bad';
  }

  function updateLatencyHeaderPill() {
    if (!latPillEl) return;
    const lat = computeLatency();
    const sev = latencySeverity(lat.roundtrip_ms);
    latPillEl.classList.remove('is-warn', 'is-high');
    if (sev === 'warn') latPillEl.classList.add('is-warn');
    else if (sev === 'bad') latPillEl.classList.add('is-high');
    const srKhz = (lat.sample_rate / 1000).toFixed(lat.sample_rate % 1000 === 0 ? 0 : 1);
    latPillEl.replaceChildren(
      h('span.st-dot', { 'aria-hidden': 'true' }),
      h('span#stLatencyText', null, lat.roundtrip_ms.toFixed(1) + ' ms RT · ' + lat.buffer_size + ' smp @ ' + srKhz + ' kHz')
    );
  }

  function isAudioLiveSwapNeeded() {
    if (!canSwapLive()) return false;
    const cur = state.settings.audio;
    const app = state.appliedAudio || cur;
    if (LIVE_SWAP_AUDIO_KEYS.some((k) => String(cur[k]) !== String(app[k]))) return true;
    // Also need live swap if the running engine fell back to a different output device
    // (e.g. a saved Bluetooth device was offline at launch and is now connected).
    const wantOut = String(cur.output_device || '').trim();
    const activeOut = String(state.activeOutputDevice || '').trim();
    if (wantOut && wantOut.toLowerCase() !== 'default' && wantOut.toLowerCase() !== 'none'
        && activeOut && wantOut.toLowerCase() !== activeOut.toLowerCase()) {
      return true;
    }
    return false;
  }

  function isAudioRestartNeeded() {
    if (state.serverRestartRequired) return true;
    const cur = state.settings.audio;
    const app = state.appliedAudio || cur;
    return restartAudioKeys().some((k) => String(cur[k]) !== String(app[k]));
  }

  /* ── Backend API helpers (/api/daw/audio) ── */
  function canUseApiGet() {
    return !!(HX.api && typeof HX.api.get === 'function' && HX.api.inApp !== false);
  }

  function canUseApiPost() {
    return !!(HX.api && typeof HX.api.post === 'function' && HX.api.inApp !== false);
  }

  async function fetchAudioState(refreshDevices) {
    if (!canUseApiGet()) return null;
    state.loadingAudio = true;
    try {
      const url = refreshDevices ? '/api/daw/audio?refresh=1' : '/api/daw/audio';
      const data = await HX.api.get(url);
      applyServerAudioPayload(data);
      return data;
    } catch (_) {
      return null;
    } finally {
      state.loadingAudio = false;
    }
  }

  function applyServerAudioPayload(data) {
    if (!data || typeof data !== 'object') return;
    if (Array.isArray(data.devices)) state.devices = data.devices.slice();
    if (Array.isArray(data.supported_backends) && data.supported_backends.length) {
      state.supportedBackends = data.supported_backends.slice();
    }
    if (Array.isArray(data.supported_sample_rates) && data.supported_sample_rates.length) {
      state.supportedSampleRates = data.supported_sample_rates.slice();
    }
    if (Array.isArray(data.supported_buffer_sizes) && data.supported_buffer_sizes.length) {
      state.supportedBufferSizes = data.supported_buffer_sizes.slice();
    }
    if (data.settings && typeof data.settings === 'object') {
      state.settings = mergeSettings(state.settings, data.settings);
      state.appliedAudio = clone(state.settings.audio);
      saveStoredSettings(state.settings);
      seedMidiClockFromSettings();
    }
    if (data.latency && typeof data.latency === 'object') {
      state.serverLatency = clone(data.latency);
    }
    if (typeof data.restart_required === 'boolean') {
      state.serverRestartRequired = data.restart_required;
    }
    if (typeof data.active_output_device === 'string') {
      state.activeOutputDevice = data.active_output_device;
    }
    syncExternalModulesFromState();
  }

  /* The engine has no "is MIDI clock on" read, so HX.sync.state.midiClockSend starts false on every load.
     Seed it from the saved daw.json value (and switch the engine on to match) so the toggle and engine agree. */
  function seedMidiClockFromSettings() {
    const md = state.settings && state.settings.midi;
    if (!md || !HX.sync || !HX.sync.state) return;
    const saved = !!md.send_midi_clock;
    if (HX.sync.state.midiClockSend === saved) return;
    if (saved && typeof HX.sync.canMidiClockSend === 'function' && HX.sync.canMidiClockSend()
        && typeof HX.sync.setMidiClockSend === 'function') {
      Promise.resolve(HX.sync.setMidiClockSend(true)).catch(() => {});
    }
    HX.sync.state.midiClockSend = saved;
    if (typeof HX.sync.syncUI === 'function') HX.sync.syncUI();
  }

  async function postSettingsPatch(patch, opts) {
    const options = opts || {};
    state.settings = mergeSettings(state.settings, patch);
    saveStoredSettings(state.settings);
    emit('settings', clone(state.settings));

    if (!canUseApiPost()) {
      if (options.restart) {
        state.appliedAudio = clone(state.settings.audio);
        state.serverRestartRequired = false;
      }
      return { ok: true, localOnly: true, settings: clone(state.settings) };
    }
    const payload = clone(patch);
    if (options.restart !== undefined) payload.restart = !!options.restart;
    if (options.live_swap !== undefined) payload.live_swap = !!options.live_swap;
    const willRestart = !!(options.restart && !options.live_swap);
    if (willRestart && HX.mcp) HX.mcp._starting = true;
    try {
      const res = (willRestart && typeof HX.guardedPost === 'function')
        ? await HX.guardedPost(
            '/api/daw/audio',
            payload,
            'Applying these audio settings restarts the engine and reopens the session from its saved file.',
            {
              before: () => {
                if (HX.mcp) HX.mcp._starting = true;
                if (HX.T) { HX.T.playing = false; if (typeof HX.emit === 'function') HX.emit('transport'); }
              },
            }
          )
        : await (async () => {
            if (willRestart && HX.T) { HX.T.playing = false; if (typeof HX.emit === 'function') HX.emit('transport'); }
            return HX.api.post('/api/daw/audio', payload);
          })();
      if (res === null) return null;   /* user cancelled Save/Discard prompt */
      if (willRestart || (res && res.restarted)) {
        if (HX.T) { HX.T.playing = false; if (typeof HX.emit === 'function') HX.emit('transport'); }
      }
      if (res && typeof res === 'object') {
        if (res.settings) {
          state.settings = mergeSettings(state.settings, res.settings);
          saveStoredSettings(state.settings);
        }
        if (res.latency) state.serverLatency = clone(res.latency);
        if (Array.isArray(res.devices)) state.devices = res.devices.slice();
        if (typeof res.active_output_device === 'string') {
          state.activeOutputDevice = res.active_output_device;
        }
        if (typeof res.restart_required === 'boolean') {
          state.serverRestartRequired = res.restart_required;
        } else if (options.restart) {
          state.serverRestartRequired = false;
        }
        if ((options.restart || patch.audio) && !res.engine_error) {   /* a device the engine refused is not applied */
          if (options.restart || !isAudioRestartNeeded()) {
            state.appliedAudio = clone(state.settings.audio);
          }
        }
      }
      return res;
    } catch (e) {
      if (!options.silent) toast('Could not save setting: ' + (e && e.message ? e.message : 'request failed'), 3600);
      return null;
    } finally {
      if (willRestart && HX.mcp) HX.mcp._starting = false;
    }
  }

  /* Settings -> Record's File Type, Bit Depth and Create Fades reach the engine (session_set_record_format, engine 0.5.0):
     the app sends them when they change and on every load; the engine's answer can adjust them (FLAC has no 32-bit float) */
  function recFormatApplied() {
    return !!(HX.mcp && HX.mcp.connected && Array.isArray(HX.mcp.tools) && HX.mcp.tools.includes('session_set_record_format'));
  }
  function recordFormatPatch(key, value) {
    return Promise.resolve(patchField('record_warp_launch', key, value)).then((res) => {
      const rf = res && res.record_format;
      if (rf && rf.note) toast(rf.note, 4200);
      if (HX.emit) HX.emit('recordFormat', rf || null);
      return res;
    });
  }

  function patchField(section, key, value, opts) {
    if (!state.settings[section]) state.settings[section] = {};
    state.settings[section][key] = value;
    saveStoredSettings(state.settings);
    const patch = {};
    patch[section] = {};
    patch[section][key] = value;
    return postSettingsPatch(patch, opts);
  }

  async function applyAudio(forceRestart) {
    const needRestart = forceRestart === true || isAudioRestartNeeded();
    const needLiveSwap = !needRestart && isAudioLiveSwapNeeded();
    state.applyingAudio = true;
    renderBody();
    try {
      const res = await postSettingsPatch(
        { audio: clone(state.settings.audio) },
        { restart: needRestart, live_swap: needLiveSwap }
      );
      if (res !== null) {
        /* Only what the engine took counts as applied: after a device error the Apply bar stays so it can be tried
           again (or the engine restarted), and the server's own restart_required answer is kept, not overwritten. */
        if (!res.engine_error) state.appliedAudio = clone(state.settings.audio);
        state.serverRestartRequired = typeof res.restart_required === 'boolean' ? res.restart_required : !!res.engine_error && state.serverRestartRequired;
        const adj = Array.isArray(res.adjustments) && res.adjustments.length
          ? ' (' + res.adjustments.join('; ') + ')' : '';
        if (res.engine_error) {
          toast('Audio device error: ' + res.engine_error + adj, 5200);
        } else if (res.swapped_live) {
          toast('Audio device switched live (' + (state.settings.audio.output_device || 'Default') + ')' + adj + '.', 3000);
        } else {
          toast(
            (res.restarted
              ? 'Audio settings saved & engine restarted'
              : 'Audio settings saved') + adj + '.',
            adj ? 4200 : 2600
          );
        }
      }
      return res;
    } finally {
      state.applyingAudio = false;
      updateLatencyHeaderPill();
      renderBody();
    }
  }

  /* ── Sync helpers with companion modules ── */
  function syncExternalModulesFromState() {
    const m = state.settings.monitoring;
    const p = state.settings.plugins;
    const r = state.settings.record_warp_launch;

    if (HX.lowLatency) {
      if (typeof HX.lowLatency.configure === 'function') {
        HX.lowLatency.configure({
          enabled: !!m.low_latency_mode,
          thresholdMs: Number(m.low_latency_threshold_ms) || 10,
          includeMaster: !!m.low_latency_include_master,
          autoOnArmed: !!m.low_latency_auto_armed,
          showBadges: !!p.show_latency_badges,
        });
      }
    }
    if (HX.cueMon) {
      if (typeof HX.cueMon.configure === 'function') {
        HX.cueMon.configure({
          soloMode: m.solo_mode,
          cueOutPair: state.settings.audio.cue_out_pair,
          cueVolume: cueFracToDb(m.cue_volume),
          metronomeOutput: m.metronome_output,
          dimDb: m.dim_db,
          inputMonitoringDefault: m.input_monitoring_default,
        });
      }
    }
    if (HX.S && HX.S.ui) {
      HX.S.ui.countIn = String(r.count_in === 'none' ? '0' : r.count_in);
      HX.S.ui.followMode = state.followMode;
    }
  }

  function pushLowLatencyUpdate(patch) {
    const m = state.settings.monitoring;
    const p = state.settings.plugins;
    if (HX.lowLatency) {
      if (patch.low_latency_mode !== undefined && typeof HX.lowLatency.setEnabled === 'function') {
        HX.lowLatency.setEnabled(!!patch.low_latency_mode);
      }
      if (patch.low_latency_threshold_ms !== undefined && typeof HX.lowLatency.setThreshold === 'function') {
        HX.lowLatency.setThreshold(Number(patch.low_latency_threshold_ms));
      }
      if (patch.low_latency_include_master !== undefined && typeof HX.lowLatency.setIncludeMaster === 'function') {
        HX.lowLatency.setIncludeMaster(!!patch.low_latency_include_master);
      }
      if (patch.low_latency_auto_armed !== undefined && typeof HX.lowLatency.setAutoOnArmed === 'function') {
        HX.lowLatency.setAutoOnArmed(!!patch.low_latency_auto_armed);
      }
      if (patch.show_latency_badges !== undefined && typeof HX.lowLatency.setShowBadges === 'function') {
        HX.lowLatency.setShowBadges(!!patch.show_latency_badges);
      }
      if (typeof HX.lowLatency.configure === 'function') {
        HX.lowLatency.configure({
          enabled: !!m.low_latency_mode,
          thresholdMs: Number(m.low_latency_threshold_ms) || 10,
          includeMaster: !!m.low_latency_include_master,
          autoOnArmed: !!m.low_latency_auto_armed,
          showBadges: !!p.show_latency_badges,
        });
      }
    }
    emit('low-latency-config', {
      enabled: !!m.low_latency_mode,
      thresholdMs: Number(m.low_latency_threshold_ms) || 10,
      includeMaster: !!m.low_latency_include_master,
      autoOnArmed: !!m.low_latency_auto_armed,
      showBadges: !!p.show_latency_badges,
    });
  }

  function readLowLatencyStats() {
    if (HX.lowLatency) {
      if (typeof HX.lowLatency.getSummary === 'function') {
        const s = HX.lowLatency.getSummary();
        if (s && typeof s === 'object') {
          const bypassed = Array.isArray(s.bypassedList) ? s.bypassedList : (Array.isArray(s.bypassed) ? s.bypassed : []);
          return {
            bypassedCount: Number(s.bypassedCount || bypassed.length) || 0,
            savedMs: Number(s.savedMs || s.savedLatencyMs || 0) || 0,
            names: bypassed.map((x) => (typeof x === 'string' ? x : (x.name || x.pluginName || 'Plug-in'))),
          };
        }
      }
      if (typeof HX.lowLatency.getBypassed === 'function') {
        const list = HX.lowLatency.getBypassed() || [];
        const saved = list.reduce((acc, x) => acc + (Number(x && (x.latencyMs || x.latency_ms)) || 0), 0);
        return {
          bypassedCount: list.length,
          savedMs: Math.round(saved * 10) / 10,
          names: list.map((x) => (typeof x === 'string' ? x : (x.name || x.pluginName || 'Plug-in'))),
        };
      }
    }
    const tracks = HX.allTracks ? HX.allTracks() : ((HX.S && HX.S.session && Array.isArray(HX.S.session.tracks)) ? HX.S.session.tracks : []);
    const names = [];
    let saved = 0;
    for (const t of tracks) {
      const devs = (t && Array.isArray(t.devices)) ? t.devices : [];
      for (const d of devs) {
        if (d && (d.llBypassed || d._llBypassed)) {
          names.push(d.name || 'Plug-in');
          saved += Number(d.latencyMs || d.latency_ms || 0);
        }
      }
    }
    return { bypassedCount: names.length, savedMs: Math.round(saved * 10) / 10, names };
  }

  function cueFracToDb(frac) {
    const f = Number(frac);
    if (!isFinite(f) || f <= 0.001) return -48;
    return Math.max(-48, Math.min(6, 20 * Math.log10(f)));
  }

  function pushCueMonUpdate(patch) {
    const m = state.settings.monitoring;
    if (HX.cueMon) {
      if (patch.solo_mode !== undefined && typeof HX.cueMon.setSoloMode === 'function') HX.cueMon.setSoloMode(patch.solo_mode);
      if (patch.cue_out_pair !== undefined && typeof HX.cueMon.setCueOutPair === 'function') HX.cueMon.setCueOutPair(patch.cue_out_pair);
      if (patch.cue_volume !== undefined && typeof HX.cueMon.setCueVolume === 'function') HX.cueMon.setCueVolume(cueFracToDb(patch.cue_volume));
      if (patch.metronome_output !== undefined && typeof HX.cueMon.setMetronomeOutput === 'function') HX.cueMon.setMetronomeOutput(patch.metronome_output);
      if (patch.dim_db !== undefined && typeof HX.cueMon.setDimDb === 'function') HX.cueMon.setDimDb(patch.dim_db);
      if (patch.mono !== undefined && typeof HX.cueMon.setMono === 'function') HX.cueMon.setMono(!!patch.mono);
      if (patch.input_monitoring_default !== undefined && typeof HX.cueMon.setDefaultInputMonitoring === 'function') {
        HX.cueMon.setDefaultInputMonitoring(patch.input_monitoring_default);
      }
      if (typeof HX.cueMon.configure === 'function') {
        const cfg = {
          soloMode: m.solo_mode,
          cueOutPair: state.settings.audio.cue_out_pair,
          cueVolume: cueFracToDb(m.cue_volume),
          metronomeOutput: m.metronome_output,
          dimDb: m.dim_db,
          inputMonitoringDefault: m.input_monitoring_default,
        };
        if (patch.mono !== undefined) cfg.mono = !!patch.mono;
        HX.cueMon.configure(cfg);
      }
    }
    if (patch.mono !== undefined) {
      state.masterMono = !!patch.mono;
      if (HX.S && HX.S.ui) HX.S.ui.mono = !!patch.mono;
      ['#btnMono', '#btnMonMono', '#btnTopMono'].forEach((sel) => {
        const monoBtn = qs(sel);
        if (monoBtn && monoBtn.classList) {
          monoBtn.classList.toggle('on', !!patch.mono);
          monoBtn.setAttribute('aria-pressed', String(!!patch.mono));
        }
      });
    }
    emit('cue-mon-config', {
      soloMode: m.solo_mode,
      cueOutPair: state.settings.audio.cue_out_pair,
      cueVolume: m.cue_volume,
      metronomeOutput: m.metronome_output,
      dimDb: m.dim_db,
      mono: state.masterMono,
      inputMonitoringDefault: m.input_monitoring_default,
    });
  }

  /* ── Plugin Health / Blocklist helper ── */
  async function refreshPluginHealth() {
    const callTool = (name, args) => {
      if (HX.pluginHealth && typeof HX.pluginHealth.call === 'function' && HX.pluginHealth.hasTool && HX.pluginHealth.hasTool(name)) {
        return HX.pluginHealth.call(name, args);
      }
      if (HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function') {
        return HX.mcp.call(name, args, { quiet: true });
      }
      return Promise.resolve(null);
    };

    try {
      const bl = await callTool('plugin_blocklist', { action: 'list' });
      if (bl && typeof bl === 'object') {
        state.pluginBlocklist = Array.isArray(bl.blocklisted) ? bl.blocklisted : (Array.isArray(bl.items) ? bl.items : []);
        state.pluginBypassed = Array.isArray(bl.bypassed) ? bl.bypassed : [];
      }
    } catch (_) {}

    if (HX.liveEngine && Array.isArray(HX.liveEngine.plugins)) {
      state.pluginCount = HX.liveEngine.plugins.length;
    } else {
      try {
        const st = await callTool('plugin_scan_status', {});
        if (st && typeof st === 'object') {
          const n = st.discovered ?? st.count ?? st.total ?? (Array.isArray(st.plugins) ? st.plugins.length : null);
          if (typeof n === 'number') state.pluginCount = n;
        }
      } catch (_) {}
    }
  }

  async function rescanPlugins() {
    const p = state.settings.plugins;
    const formats = [];
    if (p.use_au) formats.push('au');
    if (p.use_vst3) formats.push('vst3');
    if (p.use_vst2) formats.push('vst');
    if (p.use_lv2) formats.push('lv2');
    const isWin = typeof navigator !== 'undefined' && /Win/i.test(navigator.platform || navigator.userAgent || '');
    /* Engine partial rescan overwrites the other format's persisted cache; always include both AU and VST3 when scanning on macOS */
    const reqFormats = (!isWin && (formats.includes('au') || formats.includes('vst3')))
      ? Array.from(new Set(formats.concat(['au', 'vst3'])))
      : formats;
    state.rescanningPlugins = true;
    renderBody();
    try {
      if (HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function') {
        await HX.mcp.call('plugin_rescan', { force: true, formats: reqFormats });
        toast('Plug-in rescan started (' + (reqFormats.join(', ').toUpperCase() || 'all') + ').', 3000);
      } else if (HX.pluginHealth && typeof HX.pluginHealth.call === 'function' && HX.pluginHealth.hasTool && HX.pluginHealth.hasTool('plugin_rescan')) {
        await HX.pluginHealth.call('plugin_rescan', { force: true, formats: reqFormats });
        toast('Plug-in rescan started.', 3000);
      } else if (HX.pluginHealth && typeof HX.pluginHealth.check === 'function') {
        await HX.pluginHealth.check();
        toast('Checked plug-in health.', 2400);
      } else {
        toast('Plug-in rescan requires a connected audio engine.', 2800);
      }
      await refreshPluginHealth();
    } catch (e) {
      toast('Plug-in rescan failed: ' + (e && e.message ? e.message : 'unavailable'), 3600);
    } finally {
      state.rescanningPlugins = false;
      renderBody();
    }
  }

  /* ── Shared UI control builders ── */
  function makeRow(opts) {
    const title = opts.title || '';
    const desc = opts.desc || '';
    const keywords = [opts.tabLabel || '', opts.sectionTitle || '', title, desc, opts.keywords || '']
      .join(' ')
      .toLowerCase();
    return h(
      'div.st-row',
      { 'data-search': keywords },
      h(
        'div.st-row-label',
        null,
        h('div.st-row-title', null, title),
        desc ? h('div.st-row-desc', null, desc) : null
      ),
      h('div.st-row-ctl', null, ...(Array.isArray(opts.control) ? opts.control : [opts.control]))
    );
  }

  function makeCard(title, extraRight, rows, searchMeta) {
    const card = h(
      'section.st-card',
      { 'data-search': (searchMeta || title || '').toLowerCase() },
      h(
        'div.st-card-head',
        null,
        h('h4.st-card-title', null, title),
        extraRight || null
      ),
      ...(Array.isArray(rows) ? rows : [])
    );
    return card;
  }

  function makeSwitch(id, checked, ariaLabel, onChange) {
    const inp = h('input', {
      id: id || undefined,
      type: 'checkbox',
      'aria-label': ariaLabel || id || 'Toggle',
      onchange: (e) => onChange(!!e.target.checked),
    });
    inp.checked = !!checked;
    return h('label.st-switch', null, inp, h('span.st-switch-track', { 'aria-hidden': 'true' }));
  }

  function makeSelect(id, options, value, ariaLabel, onChange, extraCls) {
    const sel = h(
      'select.st-select' + (extraCls ? '.' + extraCls : ''),
      {
        id: id || undefined,
        'aria-label': ariaLabel || id || 'Select',
        onchange: (e) => onChange(e.target.value),
      },
      options.map((opt) => {
        const v = typeof opt === 'object' ? String(opt.value) : String(opt);
        const l = typeof opt === 'object' ? String(opt.label) : String(opt);
        const o = h('option', { value: v }, l);
        o.value = v;
        if (v === String(value)) o.selected = true;
        return o;
      })
    );
    sel.value = String(value);
    return sel;
  }

  function makeSeg(options, value, onChange, ariaLabel) {
    return h(
      'div.st-seg',
      { role: 'group', 'aria-label': ariaLabel || 'Options' },
      options.map((opt) => {
        const v = typeof opt === 'object' ? opt.value : opt;
        const l = typeof opt === 'object' ? opt.label : String(opt);
        const active = String(v) === String(value);
        const btn = h(
          'button.st-seg-btn' + (active ? '.on' : ''),
          {
            type: 'button',
            'aria-pressed': String(active),
            onclick: () => onChange(v),
          },
          l
        );
        return btn;
      })
    );
  }

  /* ═══════════════════════════════════════════════════════════════════════════
     Tab Renderers (1 through 8)
     ═══════════════════════════════════════════════════════════════════════════ */

  /* ── Tab 1: Audio ── */
  function buildAudioTab() {
    const a = state.settings.audio;
    const lat = computeLatency();
    const sev = latencySeverity(lat.roundtrip_ms);
    const needRestart = isAudioRestartNeeded();

    const backends = Array.from(new Set([...(Array.isArray(state.supportedBackends) ? state.supportedBackends : []), ...DEFAULT_BACKENDS, a.backend].filter(Boolean)));
    const rates = Array.from(new Set([...DEFAULT_SAMPLE_RATES, ...(Array.isArray(state.supportedSampleRates) ? state.supportedSampleRates : []), Number(a.sample_rate)].filter((n) => n > 0))).sort((x, y) => x - y);
    const buffers = Array.from(new Set([...DEFAULT_BUFFER_SIZES, ...(Array.isArray(state.supportedBufferSizes) ? state.supportedBufferSizes : []), Number(a.buffer_size)].filter((n) => n > 0))).sort((x, y) => x - y);

    const inputOpts = [
      { value: 'None', label: 'None (No Audio Input)' },
      { value: 'Default', label: 'System Default Input' },
    ];
    const outputOpts = [{ value: 'Default', label: 'System Default Output' }];
    const headphoneOpts = [{ value: 'Default', label: 'Same as Main / Default' }];

    for (const d of state.devices) {
      if (!d || !d.name) continue;
      const meta = d.transport ? ' · ' + d.transport : '';
      if ((d.inputs || 0) > 0) {
        inputOpts.push({
          value: d.name,
          label: d.name + ' (' + d.inputs + ' in' + meta + ')' + (d.default_input ? ' ★' : ''),
        });
      }
      if ((d.outputs || 0) > 0) {
        outputOpts.push({
          value: d.name,
          label: d.name + ' (' + d.outputs + ' out' + meta + ')' + (d.default_output ? ' ★' : ''),
        });
        headphoneOpts.push({
          value: d.name,
          label: (d.is_headphone_candidate ? '🎧 ' : '') + d.name + ' (' + d.outputs + ' out' + meta + ')',
        });
      }
    }
    if (a.input_device && !inputOpts.some((o) => o.value === a.input_device)) {
      inputOpts.push({ value: a.input_device, label: a.input_device });
    }
    if (a.output_device && !outputOpts.some((o) => o.value === a.output_device)) {
      outputOpts.push({ value: a.output_device, label: a.output_device });
    }
    if (a.headphone_device && !headphoneOpts.some((o) => o.value === a.headphone_device)) {
      headphoneOpts.push({ value: a.headphone_device, label: a.headphone_device });
    }

    const setAudioDraft = (key, val, immediateSave) => {
      state.settings.audio[key] = val;
      saveStoredSettings(state.settings);
      updateLatencyHeaderPill();
      if (immediateSave) {
        patchField('audio', key, val, { silent: true });
      }
      renderBody();
    };

    const driverCard = makeCard(
      'Audio Device',
      h('button.st-btn.sm#stRefreshAudio', {
        type: 'button',
        disabled: state.loadingAudio,
        onclick: async () => {
          await fetchAudioState(true);
          toast('Audio devices refreshed (' + state.devices.length + ' found).', 2000);
          updateLatencyHeaderPill();
          renderBody();
        },
      }, state.loadingAudio ? 'Scanning…' : '↻ Refresh Devices'),
      [
        makeRow({
          tabLabel: 'Audio', sectionTitle: 'Audio Device',
          title: 'Driver Type',
          desc: 'Audio backend used by the HypnoDAW engine',
          keywords: 'coreaudio jack portaudio dummy backend',
          control: makeSelect('stBackend', backends, a.backend, 'Driver Type', (v) => setAudioDraft('backend', v, false)),
        }),
        makeRow({
          tabLabel: 'Audio', sectionTitle: 'Audio Device',
          title: 'Audio Input Device',
          desc: 'Hardware or virtual input for recording tracks',
          keywords: 'microphone interface input device',
          control: makeSelect('stInputDev', inputOpts, a.input_device, 'Audio Input Device', (v) => {
            setAudioDraft('input_device', v, false);
            if (canSwapLive()) applyAudio(false);      // switched at once; an older engine waits for Apply & Restart
          }),
        }),
        makeRow({
          tabLabel: 'Audio', sectionTitle: 'Audio Device',
          title: 'Audio Output Device',
          desc: 'Primary main stereo monitor output (switches at once, without a restart, when the engine can)',
          keywords: 'speakers interface output device',
          control: makeSelect('stOutputDev', outputOpts, a.output_device, 'Audio Output Device', (v) => {
            setAudioDraft('output_device', v, false);
            if (canSwapLive()) applyAudio(false);
          }),
        }),
        makeRow({
          tabLabel: 'Audio', sectionTitle: 'Audio Device',
          title: 'Headphone / Cue Output Device',
          desc: 'Dedicated headphone device & channel pair for Cue / PFL monitoring',
          keywords: 'headphones cue pfl channel pair 3-4',
          control: [
            makeSelect('stHeadphoneDev', headphoneOpts, a.headphone_device, 'Headphone Device', (v) => setAudioDraft('headphone_device', v, true)),
            makeSelect('stCuePairAudio', CUE_OUT_PAIRS, a.cue_out_pair, 'Cue Channel Pair', (v) => {
              setAudioDraft('cue_out_pair', v, true);
              pushCueMonUpdate({ cue_out_pair: v });
            }, 'sm'),
          ],
        }),
      ],
      'audio device driver coreaudio jack portaudio input output headphone cue'
    );

    const caps = getEngineCapabilities();
    const pushDriverErrorComp = (val) => {
      const tool = hasEngineTool('audio_set_latency_compensation')
        ? engineToolName('audio_set_latency_compensation')
        : (hasEngineTool('engine_set_driver_error_comp') ? engineToolName('engine_set_driver_error_comp') : null);
      if (tool) {
        HX.mcp.call(tool, { ms: val, driver_error_comp_ms: val }, { quiet: true }).catch(() => {});
      }
    };
    const compRange = h('input.st-range#stErrCompRange', {
      type: 'range', min: '-50', max: '50', step: '0.1',
      'aria-label': 'Driver Error Compensation (ms)',
      oninput: (e) => {
        const val = Number(e.target.value) || 0;
        state.settings.audio.driver_error_comp_ms = val;
        const num = modalEl ? qs('#stErrCompNum', modalEl) : null;
        if (num) num.value = String(val);
        updateLatencyHeaderPill();
        refreshLatencyCardsInPlace();
      },
      onchange: (e) => {
        const val = Number(e.target.value) || 0;
        setAudioDraft('driver_error_comp_ms', val, true);
        pushDriverErrorComp(val);
      },
    });
    compRange.value = String(a.driver_error_comp_ms || 0);

    const compNum = h('input.st-num#stErrCompNum', {
      type: 'number', min: '-500', max: '500', step: '0.1',
      'aria-label': 'Driver Error Compensation numeric ms',
      onchange: (e) => {
        const val = Math.max(-500, Math.min(500, Number(e.target.value) || 0));
        setAudioDraft('driver_error_comp_ms', val, true);
        pushDriverErrorComp(val);
      },
    });
    compNum.value = String(a.driver_error_comp_ms || 0);
    const compNote = makeHonestBadge(caps.driverErrorComp, 'Engine synced', 'Readout offset only (engine driver offset is read-only)');

    const latencyGrid = h(
      'div.st-grid#stLatencyGrid',
      null,
      h('div.st-stat', null, h('span.st-stat-lbl', null, 'Input Latency'), h('span.st-stat-val#stLatIn', null, lat.input_ms.toFixed(2) + ' ms')),
      h('div.st-stat', null, h('span.st-stat-lbl', null, 'Output Latency'), h('span.st-stat-val#stLatOut', null, lat.output_ms.toFixed(2) + ' ms')),
      h('div.st-stat', null, h('span.st-stat-lbl', null, 'Overall Round-Trip'), h('span.st-stat-val#stLatRt.' + sev, null, lat.roundtrip_ms.toFixed(2) + ' ms')),
      h('div.st-stat', null, h('span.st-stat-lbl', null, 'Total w/ PDC'), h('span.st-stat-val#stLatTot', null, lat.total_ms.toFixed(2) + ' ms'))
    );

    const presets = h(
      'div.st-seg',
      { role: 'group', 'aria-label': 'Buffer size presets' },
      [
        { label: 'Tracking 64', size: 64 },
        { label: 'Balanced 256', size: 256 },
        { label: 'Mixing 1024', size: 1024 },
      ].map((pr) => {
        const on = Number(a.buffer_size) === pr.size;
        return h('button.st-seg-btn' + (on ? '.on' : ''), {
          type: 'button',
          'data-buf-preset': String(pr.size),
          'aria-pressed': String(on),
          onclick: () => setAudioDraft('buffer_size', pr.size, false),
        }, pr.label);
      })
    );

    const latencyCard = makeCard(
      'Sample Rate & Latency',
      null,
      [
        makeRow({
          tabLabel: 'Audio', sectionTitle: 'Sample Rate & Latency',
          title: 'In/Out Sample Rate',
          desc: 'Higher rates lower buffer latency but increase DSP CPU load',
          keywords: 'sample rate hz 44100 48000 88200 96000',
          control: makeSelect(
            'stSampleRate',
            rates.map((r) => ({ value: String(r), label: r.toLocaleString() + ' Hz' })),
            a.sample_rate,
            'Sample Rate',
            (v) => setAudioDraft('sample_rate', Number(v), false),
            'sm'
          ),
        }),
        makeRow({
          tabLabel: 'Audio', sectionTitle: 'Sample Rate & Latency',
          title: 'Buffer Size',
          desc: 'Lower buffers for live tracking; higher buffers for dense mixing',
          keywords: 'buffer size samples latency tracking balanced mixing 64 256 1024',
          control: [
            makeSelect(
              'stBufferSize',
              buffers.map((b) => ({ value: String(b), label: b + ' samples' })),
              a.buffer_size,
              'Buffer Size',
              (v) => setAudioDraft('buffer_size', Number(v), false),
              'sm'
            ),
            presets,
          ],
        }),
        makeRow({
          tabLabel: 'Audio', sectionTitle: 'Sample Rate & Latency',
          title: 'Driver Error Compensation',
          desc: caps.driverErrorComp
            ? 'Offset measured hardware loopback latency in milliseconds (synced live to engine)'
            : 'Offset measured hardware loopback latency in milliseconds (latency readout offset; engine driver offset is read-only)',
          keywords: 'driver error compensation ms loopback',
          control: h('div.st-range-wrap', null, compRange, compNum, h('span.st-row-desc', null, 'ms'), compNote),
        }),
        h('div', { style: { paddingTop: '8px' } }, latencyGrid),
      ],
      'sample rate buffer size latency roundtrip tracking balanced mixing driver error compensation'
    );

    const testToneCard = makeCard(
      'Audio Test Tone',
      null,
      [
        makeRow({
          tabLabel: 'Audio', sectionTitle: 'Audio Test Tone',
          title: 'Test Tone Generator',
          desc: 'Built-in WebAudio sine oscillator to verify speakers & headphones immediately',
          keywords: 'test tone oscillator sine speaker headphone check 220 440 1000 hz',
          control: [
            h('button.st-btn#stTestToneBtn' + (toneActive ? '.tone-on' : ''), {
              type: 'button',
              'aria-pressed': String(toneActive),
              onclick: () => { if (toneActive) stopTestTone(); else startTestTone(); },
            }, toneActive ? 'Stop Test Tone' : 'Play Test Tone'),
            makeSeg(
              [{ value: 220, label: '220 Hz' }, { value: 440, label: '440 Hz' }, { value: 1000, label: '1000 Hz' }],
              a.test_tone_hz,
              (v) => {
                state.settings.audio.test_tone_hz = Number(v);
                updateLiveTestTone();
                patchField('audio', 'test_tone_hz', Number(v), { silent: true });
                renderBody();
              },
              'Test Tone Frequency'
            ),
            makeSeg(
              [{ value: -24, label: '-24 dB' }, { value: -12, label: '-12 dB' }, { value: -6, label: '-6 dB' }],
              a.test_tone_db,
              (v) => {
                state.settings.audio.test_tone_db = Number(v);
                updateLiveTestTone();
                patchField('audio', 'test_tone_db', Number(v), { silent: true });
                renderBody();
              },
              'Test Tone Level'
            ),
          ],
        }),
      ],
      'test tone sine oscillator audio check speakers headphones frequency level'
    );

    const needLiveSwap = !needRestart && isAudioLiveSwapNeeded();
    const applyBar = h(
      'div.st-apply-bar' + ((needRestart || needLiveSwap) ? '.needs-restart' : ''),
      { id: 'stAudioApplyBar', 'data-search': 'apply restart engine audio save live swap' },
      h(
        'div.st-apply-note',
        null,
        needRestart
          ? (canSwapLive() ? 'Audio driver changed — apply and restart the engine to activate.'
            : 'Driver, device, sample rate or buffer changed — apply and restart the engine to activate.')
          : (needLiveSwap
            ? 'Sample rate or buffer changed — apply live, without restarting your session.'
            : (canSwapLive() ? 'Audio devices switch live, without a restart. All settings are in sync.'
              : 'Audio engine settings are in sync. Non-driver tweaks save automatically.'))
      ),
      h(
        'button.st-btn#stApplyAudio' + ((needRestart || needLiveSwap) ? '.primary' : ''),
        {
          type: 'button',
          disabled: state.applyingAudio,
          onclick: () => applyAudio(needRestart),
        },
        state.applyingAudio
          ? (needRestart ? 'Applying…' : 'Switching…')
          : (needRestart ? 'Apply & Restart Engine' : (needLiveSwap ? 'Apply Live' : 'Save Audio Settings'))
      )
    );

    const crashCard = makeCard(
      'Session Safety & Crash Autosave',
      null,
      [
        makeRow({
          tabLabel: 'Audio', sectionTitle: 'Session Safety & Crash Autosave',
          title: 'Crash Autosave Interval',
          desc: 'Automatically save a sidecar .autosave.ardour snapshot while unsaved edits exist',
          keywords: 'crash autosave interval recovery backup seconds minutes',
          control: makeSelect(
            'stCrashAutosaveAudio',
            [
              { value: '0', label: 'Off' },
              { value: '30', label: 'Every 30 seconds' },
              { value: '60', label: 'Every 1 minute (Recommended)' },
              { value: '120', label: 'Every 2 minutes' },
              { value: '300', label: 'Every 5 minutes' },
            ],
            String(typeof HX.getAutosaveIntervalSec === 'function' ? HX.getAutosaveIntervalSec() : 60),
            'Crash Autosave Interval',
            (v) => {
              const sec = Number(v);
              if (typeof HX.setAutosaveIntervalSec === 'function') HX.setAutosaveIntervalSec(sec);
              else if (HX.api && HX.api.inApp) HX.api.post('/api/daw/autosave', { action: 'config', interval_sec: sec }).catch(() => {});
              renderBody();
            },
            'md'
          ),
        }),
      ],
      'crash autosave interval recovery backup'
    );

    return [driverCard, latencyCard, testToneCard, crashCard, applyBar];
  }

  function refreshLatencyCardsInPlace() {
    if (!modalEl) return;
    const lat = computeLatency();
    const sev = latencySeverity(lat.roundtrip_ms);
    const eIn = qs('#stLatIn', modalEl);
    const eOut = qs('#stLatOut', modalEl);
    const eRt = qs('#stLatRt', modalEl);
    const eTot = qs('#stLatTot', modalEl);
    if (eIn) eIn.textContent = lat.input_ms.toFixed(2) + ' ms';
    if (eOut) eOut.textContent = lat.output_ms.toFixed(2) + ' ms';
    if (eRt) {
      eRt.textContent = lat.roundtrip_ms.toFixed(2) + ' ms';
      eRt.classList.remove('ok', 'warn', 'bad');
      eRt.classList.add(sev);
    }
    if (eTot) eTot.textContent = lat.total_ms.toFixed(2) + ' ms';
  }

  /* ── Tab 2: Monitoring & Low Latency ── */
  function buildMonitoringTab() {
    const m = state.settings.monitoring;
    const p = state.settings.plugins;
    const llStats = readLowLatencyStats();

    const thrValEl = h('span.st-mono-val#stLlThreshVal', null, Number(m.low_latency_threshold_ms || 10).toFixed(1) + ' ms');
    const thrRange = h('input.st-range#stLlThresh', {
      type: 'range', min: '3', max: '50', step: '0.5',
      'aria-label': 'Low-latency threshold (ms)',
      oninput: (e) => {
        const val = Number(e.target.value) || 10;
        m.low_latency_threshold_ms = val;
        thrValEl.textContent = val.toFixed(1) + ' ms';
        pushLowLatencyUpdate({ low_latency_threshold_ms: val });
      },
      onchange: (e) => {
        const val = Number(e.target.value) || 10;
        patchField('monitoring', 'low_latency_threshold_ms', val);
        pushLowLatencyUpdate({ low_latency_threshold_ms: val });
      },
    });
    thrRange.value = String(m.low_latency_threshold_ms || 10);

    const llCard = makeCard(
      'Low-Latency Monitoring Mode',
      h('span.ll-badge' + (m.low_latency_mode ? '.ok' : ''), null, m.low_latency_mode ? 'ACTIVE' : 'OFF'),
      [
        makeRow({
          tabLabel: 'Monitoring', sectionTitle: 'Low-Latency Monitoring Mode',
          title: 'Enable Low-Latency Monitoring',
          desc: 'Temporarily bypass high-latency plugins during live tracking & recording',
          keywords: 'low latency monitoring mode bypass armed',
          control: makeSwitch('stLlMode', m.low_latency_mode, 'Low-Latency Monitoring Mode', (v) => {
            patchField('monitoring', 'low_latency_mode', v);
            pushLowLatencyUpdate({ low_latency_mode: v });
            renderBody();
          }),
        }),
        makeRow({
          tabLabel: 'Monitoring', sectionTitle: 'Low-Latency Monitoring Mode',
          title: 'Latency Threshold',
          desc: 'Plugins reporting latency above this threshold are bypassed in Low-Latency Mode (3–50 ms)',
          keywords: 'threshold ms latency limit',
          control: h('div.st-range-wrap', null, thrRange, thrValEl),
        }),
        makeRow({
          tabLabel: 'Monitoring', sectionTitle: 'Low-Latency Monitoring Mode',
          title: 'Include Master Bus',
          desc: 'Also bypass high-latency mastering limiters / linear-phase EQ on Master',
          keywords: 'master bus limiter bypass',
          control: makeSwitch('stLlMaster', m.low_latency_include_master, 'Include Master Bus', (v) => {
            patchField('monitoring', 'low_latency_include_master', v);
            pushLowLatencyUpdate({ low_latency_include_master: v });
          }),
        }),
        makeRow({
          tabLabel: 'Monitoring', sectionTitle: 'Low-Latency Monitoring Mode',
          title: 'Auto-Bypass on Armed Tracks',
          desc: 'Automatically protect record-armed tracks when arming for vocal or instrument capture',
          keywords: 'auto bypass armed tracks record',
          control: makeSwitch('stLlArmed', m.low_latency_auto_armed, 'Auto-Bypass on Armed Tracks', (v) => {
            patchField('monitoring', 'low_latency_auto_armed', v);
            pushLowLatencyUpdate({ low_latency_auto_armed: v });
          }),
        }),
        makeRow({
          tabLabel: 'Monitoring', sectionTitle: 'Low-Latency Monitoring Mode',
          title: 'Show Plugin Latency Badges',
          desc: 'Display per-plugin millisecond badges on device headers and track strips',
          keywords: 'latency badges ms plugin header',
          control: makeSwitch('stLlBadges', p.show_latency_badges, 'Show Plugin Latency Badges', (v) => {
            patchField('plugins', 'show_latency_badges', v);
            pushLowLatencyUpdate({ show_latency_badges: v });
          }),
        }),
        h(
          'div.st-grid.cols-2',
          { style: { paddingTop: '8px' } },
          h('div.st-stat', null,
            h('span.st-stat-lbl', null, 'Bypassed Plugins'),
            h('span.st-stat-val#stLlBypassedCount', null, String(llStats.bypassedCount) + (llStats.names.length ? ' (' + llStats.names.slice(0, 2).join(', ') + ')' : ''))
          ),
          h('div.st-stat', null,
            h('span.st-stat-lbl', null, 'Latency Saved'),
            h('span.st-stat-val.ok#stLlSavedMs', null, llStats.savedMs.toFixed(1) + ' ms')
          )
        ),
      ],
      'low latency monitoring mode threshold master bus armed tracks bypassed saved ms badges'
    );

    const cueVolPct = Math.round((Number(m.cue_volume) || 0) * 100);
    const cueVolLbl = h('span.st-mono-val#stCueVolVal', null, cueVolPct + '%');
    const cueVolRange = h('input.st-range#stCueVol', {
      type: 'range', min: '0', max: '100', step: '1',
      'aria-label': 'Cue Volume (%)',
      oninput: (e) => {
        const frac = (Number(e.target.value) || 0) / 100;
        m.cue_volume = frac;
        cueVolLbl.textContent = Math.round(frac * 100) + '%';
        pushCueMonUpdate({ cue_volume: frac });
      },
      onchange: (e) => {
        const frac = (Number(e.target.value) || 0) / 100;
        patchField('monitoring', 'cue_volume', frac);
        pushCueMonUpdate({ cue_volume: frac });
      },
    });
    cueVolRange.value = String(cueVolPct);

    const cueCard = makeCard(
      'Headphone / Cue Monitoring',
      null,
      [
        makeRow({
          tabLabel: 'Monitoring', sectionTitle: 'Headphone / Cue Monitoring',
          title: 'Solo Mode',
          desc: 'Choose Solo-in-Place (mutes other tracks on Main) or Headphone Cue (PFL preview)',
          keywords: 'solo sip pfl headphone cue',
          control: makeSeg(
            [
              { value: 'sip', label: 'Solo-in-Place (SIP)' },
              { value: 'cue', label: 'Headphone Cue (PFL)' },
            ],
            m.solo_mode,
            (v) => {
              patchField('monitoring', 'solo_mode', v);
              pushCueMonUpdate({ solo_mode: v });
              renderBody();
            },
            'Solo Mode'
          ),
        }),
        makeRow({
          tabLabel: 'Monitoring', sectionTitle: 'Headphone / Cue Monitoring',
          title: 'Cue Output Pair',
          desc: 'Hardware output channel pair feeding the Cue / Headphone bus',
          keywords: 'cue output pair headphones 1-2 3-4 5-6 7-8',
          control: makeSelect('stCuePairMon', CUE_OUT_PAIRS, state.settings.audio.cue_out_pair, 'Cue Output Pair', (v) => {
            patchField('audio', 'cue_out_pair', v);
            pushCueMonUpdate({ cue_out_pair: v });
          }, 'sm'),
        }),
        makeRow({
          tabLabel: 'Monitoring', sectionTitle: 'Headphone / Cue Monitoring',
          title: 'Cue Volume',
          desc: 'Headphone cue bus gain level',
          keywords: 'cue volume headphone gain',
          control: h('div.st-range-wrap', null, cueVolRange, cueVolLbl),
        }),
        makeRow({
          tabLabel: 'Monitoring', sectionTitle: 'Headphone / Cue Monitoring',
          title: 'Metronome Output',
          desc: 'Route click track to Master, Cue Headphones, or Both',
          keywords: 'metronome click output master cue headphones both',
          control: makeSeg(
            [
              { value: 'master', label: 'Master' },
              { value: 'cue', label: 'Cue Headphones' },
              { value: 'both', label: 'Both' },
            ],
            m.metronome_output,
            (v) => {
              patchField('monitoring', 'metronome_output', v);
              pushCueMonUpdate({ metronome_output: v });
              renderBody();
            },
            'Metronome Output'
          ),
        }),
        makeRow({
          tabLabel: 'Monitoring', sectionTitle: 'Headphone / Cue Monitoring',
          title: 'Monitor Dim Level',
          desc: 'Attenuation applied when Dim is engaged on the monitor section',
          keywords: 'dim level attenuation -12 -18 -24 db',
          control: makeSeg(
            [
              { value: -12, label: '-12 dB' },
              { value: -18, label: '-18 dB' },
              { value: -24, label: '-24 dB' },
            ],
            m.dim_db,
            (v) => {
              patchField('monitoring', 'dim_db', Number(v));
              pushCueMonUpdate({ dim_db: Number(v) });
              renderBody();
            },
            'Dim Level'
          ),
        }),
        makeRow({
          tabLabel: 'Monitoring', sectionTitle: 'Headphone / Cue Monitoring',
          title: 'Master Mono Check',
          desc: 'Sum Master output to mono to verify phase compatibility',
          keywords: 'master mono check phase sum',
          control: makeSwitch('stMasterMono', state.masterMono, 'Master Mono Check', (v) => {
            state.masterMono = v;
            pushCueMonUpdate({ mono: v });
          }),
        }),
        makeRow({
          tabLabel: 'Monitoring', sectionTitle: 'Headphone / Cue Monitoring',
          title: 'Default Track Input Monitoring',
          desc: 'Monitoring mode applied to newly created audio/MIDI tracks',
          keywords: 'default track input monitoring auto in off',
          control: makeSeg(
            [
              { value: 'auto', label: 'Auto' },
              { value: 'in', label: 'In' },
              { value: 'off', label: 'Off' },
            ],
            m.input_monitoring_default,
            (v) => {
              patchField('monitoring', 'input_monitoring_default', v);
              pushCueMonUpdate({ input_monitoring_default: v });
              renderBody();
            },
            'Default Track Input Monitoring'
          ),
        }),
      ],
      'headphone cue monitoring solo sip pfl volume metronome dim mono input auto in off'
    );

    return [llCard, cueCard];
  }

  /* ── Tab 3: Link, Tempo & MIDI ── */
  function getMergedMidiPorts() {
    const mapIn = new Map();
    const mapOut = new Map();

    if (HX.midiMap && typeof HX.midiMap.getPorts === 'function') {
      const snap = HX.midiMap.getPorts();
      if (snap && Array.isArray(snap.inputs)) {
        snap.inputs.forEach((p) => mapIn.set(String(p.id), Object.assign({ source: 'Web MIDI', direction: 'input' }, p)));
      }
      if (snap && Array.isArray(snap.outputs)) {
        snap.outputs.forEach((p) => mapOut.set(String(p.id), Object.assign({ source: 'Web MIDI', direction: 'output' }, p)));
      }
    }
    if (HX.sync && HX.sync.state) {
      (HX.sync.state.midiInputs || []).forEach((p) => {
        const id = String(p.id || p.name);
        if (!mapIn.has(id)) {
          const saved = (state.settings.midi.ports && state.settings.midi.ports[id]) || {};
          mapIn.set(id, { id, name: p.name || id, direction: 'input', source: 'Engine', track: saved.track !== false, sync: !!saved.sync, remote: saved.remote !== false });
        }
      });
      (HX.sync.state.midiOutputs || []).forEach((p) => {
        const id = String(p.id || p.name);
        if (!mapOut.has(id)) {
          const saved = (state.settings.midi.ports && state.settings.midi.ports[id]) || {};
          mapOut.set(id, { id, name: p.name || id, direction: 'output', source: 'Engine', track: !!saved.track, sync: !!saved.sync, remote: !!saved.remote });
        }
      });
    }
    return { inputs: Array.from(mapIn.values()), outputs: Array.from(mapOut.values()) };
  }

  function buildMidiTab() {
    const md = state.settings.midi;
    const ports = getMergedMidiPorts();

    const syncLinkOn = HX.sync && HX.sync.state ? HX.sync.state.linkEnabled : md.link_enabled;
    const syncSS = HX.sync && HX.sync.state ? HX.sync.state.startStopSync : md.link_start_stop;
    const syncClock = HX.sync && HX.sync.state ? HX.sync.state.midiClockSend : md.send_midi_clock;

    const delayNum = h('input.st-num#stMidiClockDelay', {
      type: 'number', min: '-500', max: '500', step: '0.5',
      'aria-label': 'MIDI Clock Delay (ms)',
      onchange: (e) => {
        const v = Math.max(-500, Math.min(500, Number(e.target.value) || 0));
        e.target.value = String(v);
        patchField('midi', 'midi_clock_delay_ms', v);
        const clkTool = hasEngineTool('sync_set_midi_clock_delay')
          ? engineToolName('sync_set_midi_clock_delay')
          : (hasEngineTool('transport_set_midi_clock_delay') ? engineToolName('transport_set_midi_clock_delay') : null);
        if (clkTool) {
          HX.mcp.call(clkTool, { delay_ms: v, ms: v }, { quiet: true }).catch(() => {});
        }
      },
    });
    delayNum.value = String(md.midi_clock_delay_ms || 0);
    const midiCaps = getEngineCapabilities();

    const linkCard = makeCard(
      'Ableton Link & MIDI Clock',
      null,
      [
        makeRow({
          tabLabel: 'Link & MIDI', sectionTitle: 'Ableton Link & MIDI Clock',
          title: 'Ableton Link',
          desc: 'Synchronize tempo and beat phase over local network with Link-enabled apps',
          keywords: 'ableton link sync tempo peers',
          control: makeSwitch('stLinkEnabled', syncLinkOn, 'Ableton Link', (v) => {
            patchField('midi', 'link_enabled', v);
            if (HX.sync && typeof HX.sync.setLinkEnabled === 'function') {
              HX.sync.setLinkEnabled(v).catch(() => {});
            }
          }),
        }),
        makeRow({
          tabLabel: 'Link & MIDI', sectionTitle: 'Ableton Link & MIDI Clock',
          title: 'Start / Stop Sync',
          desc: 'Share transport play and stop state across Ableton Link peers',
          keywords: 'start stop sync ableton link',
          control: makeSwitch('stLinkSS', syncSS, 'Start/Stop Sync', (v) => {
            patchField('midi', 'link_start_stop', v);
            if (HX.sync && typeof HX.sync.setStartStopSync === 'function') {
              HX.sync.setStartStopSync(v).catch(() => {});
            }
          }),
        }),
        makeRow({
          tabLabel: 'Link & MIDI', sectionTitle: 'Ableton Link & MIDI Clock',
          title: 'Send MIDI Clock',
          desc: 'Transmit 24 PPQN MIDI clock ticks to external hardware synths & drum machines',
          keywords: 'send midi clock external hardware sync',
          control: makeSwitch('stMidiClock', syncClock, 'Send MIDI Clock', (v) => {
            patchField('midi', 'send_midi_clock', v);
            if (HX.sync && typeof HX.sync.setMidiClockSend === 'function') {
              HX.sync.setMidiClockSend(v).catch(() => {});
            }
          }),
        }),
        makeRow({
          tabLabel: 'Link & MIDI', sectionTitle: 'Ableton Link & MIDI Clock',
          title: 'MIDI Clock Delay',
          desc: midiCaps.midiClockDelay
            ? 'Fine timing offset for external MIDI clock receivers (ms · synced live to engine)'
            : 'Fine timing offset for external MIDI clock receivers (ms · saved preference; live offset requires engine 0.6.0+)',
          keywords: 'midi clock delay offset ms',
          control: h('div.st-range-wrap', null, delayNum, h('span.st-row-desc', null, 'ms'), makeHonestBadge(midiCaps.midiClockDelay, 'Engine live', 'Read-only on this engine')),
        }),
      ],
      'ableton link start stop sync midi clock delay'
    );

    const baseProfiles = (HX.midiMap && Array.isArray(HX.midiMap.CONTROL_SURFACES) && HX.midiMap.CONTROL_SURFACES.length)
      ? HX.midiMap.CONTROL_SURFACES
      : FALLBACK_CONTROL_SURFACES;
    const engineSurfNames = Array.isArray(state.engineSurfaces) ? state.engineSurfaces.map((s) => s.name) : [];
    const surfaceProfiles = ['None'].concat(
      Array.from(new Set(engineSurfNames.concat(baseProfiles).filter((n) => n && n !== 'None')))
    );
    const rawSurfaces = (Array.isArray(state.engineSurfaces) && Array.isArray(md.control_surfaces) && md.control_surfaces.length === 6)
      ? md.control_surfaces
      : ((HX.midiMap && typeof HX.midiMap.getSurfaces === 'function')
        ? HX.midiMap.getSurfaces()
        : (Array.isArray(md.control_surfaces) && md.control_surfaces.length === 6
            ? md.control_surfaces
            : Array.from({ length: 6 }, (_, i) => ({ slot: i + 1, surface: 'None', inputId: '', outputId: '' }))));
    const takeoverMode = (HX.midiMap && typeof HX.midiMap.getTakeoverMode === 'function')
      ? HX.midiMap.getTakeoverMode()
      : (md.takeover_mode || 'none');

    const inPortOpts = [{ value: '', label: 'None' }].concat(ports.inputs.map((p) => ({ value: p.id, label: p.name })));
    const outPortOpts = [{ value: '', label: 'None' }].concat(ports.outputs.map((p) => ({ value: p.id, label: p.name })));

    const updateSurfaceSlot = (slotNum, patch) => {
      const prevSlot = rawSurfaces[slotNum - 1] || { slot: slotNum, surface: 'None', inputId: '', outputId: '' };
      if (HX.midiMap && typeof HX.midiMap.setSurface === 'function') {
        try { HX.midiMap.setSurface(slotNum, patch); } catch (_) {}
      }
      const next = rawSurfaces.map((s, idx) => (idx + 1 === slotNum ? Object.assign({}, s, patch) : s));
      const updatedSlot = next[slotNum - 1] || {};
      patchField('midi', 'control_surfaces', next);
      /* Wire directly to engine 0.6.0 surface_set_active & surface_set_ports */
      if (hasEngineTool('surface_set_active') && patch.surface !== undefined && patch.surface !== prevSlot.surface) {
        if (prevSlot.surface && prevSlot.surface !== 'None') {
          HX.mcp.call(engineToolName('surface_set_active'), { name: prevSlot.surface, active: false }, { quiet: true }).catch(() => {});
        }
        if (updatedSlot.surface && updatedSlot.surface !== 'None') {
          HX.mcp.call(engineToolName('surface_set_active'), { name: updatedSlot.surface, active: true }, { quiet: true }).catch(() => {});
        }
      }
      if (hasEngineTool('surface_set_ports') && updatedSlot.surface && updatedSlot.surface !== 'None' && (patch.inputId !== undefined || patch.outputId !== undefined || patch.surface !== undefined)) {
        HX.mcp.call(engineToolName('surface_set_ports'), {
          name: updatedSlot.surface,
          input_port: updatedSlot.inputId || '',
          output_port: updatedSlot.outputId || '',
        }, { quiet: true }).catch(() => {});
      }
    };

    const surfaceRows = rawSurfaces.slice(0, 6).map((slotObj, i) => {
      const slotNum = slotObj.slot || (i + 1);
      const curInOpts = slotObj.inputId && !inPortOpts.some((o) => o.value === slotObj.inputId)
        ? inPortOpts.concat([{ value: slotObj.inputId, label: slotObj.inputId }]) : inPortOpts;
      const curOutOpts = slotObj.outputId && !outPortOpts.some((o) => o.value === slotObj.outputId)
        ? outPortOpts.concat([{ value: slotObj.outputId, label: slotObj.outputId }]) : outPortOpts;
      return h(
        'tr',
        null,
        h('td.num', null, String(slotNum)),
        h('td', null, makeSelect('stSurf_' + slotNum, surfaceProfiles, slotObj.surface || 'None', 'Control Surface ' + slotNum, (v) => updateSurfaceSlot(slotNum, { surface: v }))),
        h('td', null, makeSelect('stSurfIn_' + slotNum, curInOpts, slotObj.inputId || '', 'Surface ' + slotNum + ' Input', (v) => updateSurfaceSlot(slotNum, { inputId: v }))),
        h('td', null, makeSelect('stSurfOut_' + slotNum, curOutOpts, slotObj.outputId || '', 'Surface ' + slotNum + ' Output', (v) => updateSurfaceSlot(slotNum, { outputId: v })))
      );
    });

    const surfacesCard = makeCard(
      'Control Surfaces',
      makeHonestBadge(midiCaps.surfaces, 'Engine surfaces live', 'Local / Web MIDI profiles'),
      [
        h(
          'div.st-table-wrap',
          { 'data-search': 'control surface push launchpad apc40 mackie mpk keylab launchkey komplete kontrol generic midi' },
          h(
            'table.st-table',
            null,
            h('thead', null, h('tr', null, h('th.num', null, '#'), h('th', null, 'Control Surface'), h('th', null, 'Input'), h('th', null, 'Output'))),
            h('tbody', null, ...surfaceRows)
          )
        ),
        makeRow({
          tabLabel: 'Link & MIDI', sectionTitle: 'Control Surfaces',
          title: 'Takeover Mode',
          desc: 'How hardware knobs catch up to moved software parameters',
          keywords: 'takeover mode pickup value scaling none midi',
          control: makeSeg(
            [
              { value: 'none', label: 'None' },
              { value: 'pickup', label: 'Pick-Up' },
              { value: 'scale', label: 'Value Scaling' },
            ],
            takeoverMode,
            (v) => {
              if (HX.midiMap && typeof HX.midiMap.setTakeoverMode === 'function') {
                try { HX.midiMap.setTakeoverMode(v); } catch (_) {}
              }
              patchField('midi', 'takeover_mode', v);
              renderBody();
            },
            'Takeover Mode'
          ),
        }),
      ],
      'control surfaces 6 slots push launchpad apc40 mcu takeover pickup value scaling'
    );

    const allPorts = ports.inputs.concat(ports.outputs);
    const midiBindingsCount = (HX.midiMap && typeof HX.midiMap.listBindings === 'function') ? HX.midiMap.listBindings().length : 0;
    const keyBindingsCount = (HX.keyMap && typeof HX.keyMap.listBindings === 'function') ? HX.keyMap.listBindings().length : 0;

    const togglePortFlag = (port, flag, checked) => {
      if (HX.midiMap && typeof HX.midiMap.setPortFlag === 'function') {
        try { HX.midiMap.setPortFlag(port.direction, port.id, flag, checked); } catch (_) {}
      }
      const nextPorts = Object.assign({}, state.settings.midi.ports || {});
      nextPorts[port.id] = Object.assign({ name: port.name, track: !!port.track, sync: !!port.sync, remote: !!port.remote }, nextPorts[port.id] || {});
      nextPorts[port.id][flag] = !!checked;
      patchField('midi', 'ports', nextPorts);
    };

    const portRows = allPorts.length
      ? allPorts.map((p) => {
          const mkChk = (flag) => {
            const c = h('input', {
              type: 'checkbox',
              'aria-label': p.name + ' ' + flag,
              onchange: (e) => togglePortFlag(p, flag, !!e.target.checked),
            });
            c.checked = !!p[flag];
            return h('td.chk', null, c);
          };
          return h(
            'tr',
            null,
            h('td', null, h('span.st-dir-tag.' + (p.direction === 'input' ? 'in' : 'out'), null, p.direction === 'input' ? 'IN' : 'OUT')),
            h('td', null, p.name),
            mkChk('track'),
            mkChk('sync'),
            mkChk('remote')
          );
        })
      : [h('tr', null, h('td', { colspan: '5' }, h('div.st-empty', null, 'No MIDI ports detected. Connect a USB MIDI controller and click Refresh MIDI Ports.')))];

    const portsCard = makeCard(
      'MIDI Ports & Mappings',
      h('button.st-btn.sm#stRefreshMidi', {
        type: 'button',
        onclick: async () => {
          if (HX.midiMap && typeof HX.midiMap.init === 'function') {
            await Promise.resolve(HX.midiMap.init({ force: true })).catch(() => {});
          }
          if (HX.sync && typeof HX.sync.refreshPorts === 'function') {
            await Promise.resolve(HX.sync.refreshPorts()).catch(() => {});
          }
          toast('MIDI ports refreshed.', 1800);
          renderBody();
        },
      }, '↻ Refresh MIDI Ports'),
      [
        h(
          'div.st-table-wrap',
          { 'data-search': 'midi ports matrix track sync remote input output' },
          h(
            'table.st-table',
            null,
            h('thead', null, h('tr', null, h('th', null, 'Dir'), h('th', null, 'MIDI Port'), h('th.chk', null, 'Track'), h('th.chk', null, 'Sync'), h('th.chk', null, 'Remote'))),
            h('tbody', null, ...portRows)
          )
        ),
        makeRow({
          tabLabel: 'Link & MIDI', sectionTitle: 'MIDI Ports & Mappings',
          title: 'Active MIDI & Key Mappings',
          desc: midiBindingsCount + ' MIDI mapping' + (midiBindingsCount === 1 ? '' : 's') + ' · ' + keyBindingsCount + ' Key mapping' + (keyBindingsCount === 1 ? '' : 's'),
          keywords: 'midi bindings key mappings clear',
          control: [
            h('button.st-btn.sm.danger#stClearMidiMap', {
              type: 'button',
              disabled: midiBindingsCount === 0,
              onclick: () => {
                if (HX.midiMap && typeof HX.midiMap.clearBindings === 'function') HX.midiMap.clearBindings();
                toast('Cleared all MIDI mappings.', 2000);
                renderBody();
              },
            }, 'Clear MIDI (' + midiBindingsCount + ')'),
            h('button.st-btn.sm.danger#stClearKeyMap', {
              type: 'button',
              disabled: keyBindingsCount === 0,
              onclick: () => {
                if (HX.keyMap && typeof HX.keyMap.clearBindings === 'function') HX.keyMap.clearBindings();
                toast('Cleared all Key mappings.', 2000);
                renderBody();
              },
            }, 'Clear Key (' + keyBindingsCount + ')'),
          ],
        }),
      ],
      'midi ports track sync remote bindings key map clear refresh'
    );

    return [linkCard, surfacesCard, portsCard];
  }

  /* ── Tab 4: Plug-Ins ── */
  function buildPluginsTab() {
    const p = state.settings.plugins;
    const countLabel = state.pluginCount != null
      ? state.pluginCount + ' discovered'
      : (HX.liveEngine && Array.isArray(HX.liveEngine.plugins) ? HX.liveEngine.plugins.length + ' discovered' : 'Engine scan');

    const vst3Inp = h('input.st-input#stVst3Dir', {
      type: 'text',
      placeholder: '~/Library/Audio/Plug-Ins/VST3',
      'aria-label': 'Custom VST3 folder path',
      onchange: (e) => patchField('plugins', 'custom_vst3_dir', e.target.value.trim()),
    });
    vst3Inp.value = p.custom_vst3_dir || '';

    const vst2Inp = h('input.st-input#stVst2Dir', {
      type: 'text',
      placeholder: '~/Library/Audio/Plug-Ins/VST',
      'aria-label': 'Custom VST2 folder path',
      onchange: (e) => patchField('plugins', 'custom_vst2_dir', e.target.value.trim()),
    });
    vst2Inp.value = p.custom_vst2_dir || '';

    const formatsCard = makeCard(
      'Plug-In Sources & Folders',
      h('div', { style: { display: 'inline-flex', alignItems: 'center', gap: '8px' } },
        h('span.st-nav-badge#stPlugCount', null, countLabel),
        h('button.st-btn.sm.primary#stRescanPlugins', {
          type: 'button',
          disabled: state.rescanningPlugins,
          onclick: rescanPlugins,
        }, state.rescanningPlugins ? 'Rescanning…' : '↻ Rescan Plug-Ins')
      ),
      [
        makeRow({
          tabLabel: 'Plug-Ins', sectionTitle: 'Plug-In Sources & Folders',
          title: 'Use Audio Units (AU)',
          desc: 'Scan macOS Audio Unit (.component) plug-ins',
          keywords: 'au audio units macos',
          control: makeSwitch('stUseAu', p.use_au, 'Use Audio Units (AU)', (v) => patchField('plugins', 'use_au', v)),
        }),
        makeRow({
          tabLabel: 'Plug-Ins', sectionTitle: 'Plug-In Sources & Folders',
          title: 'Use VST3 Plug-Ins',
          desc: 'Scan standard and custom VST3 plug-in folders',
          keywords: 'vst3 plugin format',
          control: makeSwitch('stUseVst3', p.use_vst3, 'Use VST3', (v) => patchField('plugins', 'use_vst3', v)),
        }),
        makeRow({
          tabLabel: 'Plug-Ins', sectionTitle: 'Plug-In Sources & Folders',
          title: 'Use VST2 Plug-Ins',
          desc: 'Scan legacy VST2 plug-in folders',
          keywords: 'vst2 plugin format',
          control: makeSwitch('stUseVst2', p.use_vst2, 'Use VST2', (v) => patchField('plugins', 'use_vst2', v)),
        }),
        makeRow({
          tabLabel: 'Plug-Ins', sectionTitle: 'Plug-In Sources & Folders',
          title: 'Use LV2 Plug-Ins',
          desc: 'Scan open-source LV2 audio plug-ins',
          keywords: 'lv2 plugin format',
          control: makeSwitch('stUseLv2', p.use_lv2, 'Use LV2', (v) => patchField('plugins', 'use_lv2', v)),
        }),
        makeRow({
          tabLabel: 'Plug-Ins', sectionTitle: 'Plug-In Sources & Folders',
          title: 'Custom VST3 Folder',
          desc: 'Additional folder scanned for VST3 instruments and effects',
          keywords: 'custom vst3 folder path',
          control: vst3Inp,
        }),
        makeRow({
          tabLabel: 'Plug-Ins', sectionTitle: 'Plug-In Sources & Folders',
          title: 'Custom VST2 Folder',
          desc: 'Additional folder scanned for VST2 plug-ins',
          keywords: 'custom vst2 folder path',
          control: vst2Inp,
        }),
      ],
      'plugins au vst3 vst2 lv2 rescan custom folder path'
    );

    const plugCaps = getEngineCapabilities();
    const pdcCard = makeCard(
      'Delay Compensation (PDC)',
      null,
      [
        makeRow({
          tabLabel: 'Plug-Ins', sectionTitle: 'Delay Compensation (PDC)',
          title: 'Plugin Delay Compensation (PDC)',
          desc: plugCaps.pdcToggle
            ? 'Time-align tracks automatically to compensate for look-ahead & linear-phase plugins'
            : 'Engine always runs full automatic graph PDC (this toggle controls PDC readout in latency totals)',
          keywords: 'pdc delay compensation latency align',
          control: [
            makeSwitch('stPdc', p.pdc_enabled, 'Delay Compensation (PDC)', (v) => {
              patchField('plugins', 'pdc_enabled', v);
              const pdcTool = hasEngineTool('session_set_pdc')
                ? engineToolName('session_set_pdc')
                : (hasEngineTool('engine_set_pdc') ? engineToolName('engine_set_pdc') : null);
              if (pdcTool) HX.mcp.call(pdcTool, { enabled: !!v }, { quiet: true }).catch(() => {});
              updateLatencyHeaderPill();
            }),
            makeHonestBadge(plugCaps.pdcToggle, 'Engine live', 'Engine-managed (always on)'),
          ],
        }),
        makeRow({
          tabLabel: 'Plug-Ins', sectionTitle: 'Delay Compensation (PDC)',
          title: 'Reduced Latency When Monitoring',
          desc: plugCaps.reducedLatencyMonitoring
            ? 'Bypass monitor-path delay on live-monitored tracks via engine 0.6.0'
            : 'Requires engine 0.6.0+ reduced-latency API; saved preference applies when supported',
          keywords: 'reduced latency monitoring live',
          control: [
            makeSwitch('stRedLat', p.reduced_latency_monitoring, 'Reduced Latency When Monitoring', (v) => {
              patchField('plugins', 'reduced_latency_monitoring', v);
              if (hasEngineTool('session_set_reduced_latency_monitoring')) {
                HX.mcp.call(engineToolName('session_set_reduced_latency_monitoring'), { enabled: !!v }, { quiet: true }).catch(() => {});
              }
              if (HX.lowLatency && typeof HX.lowLatency.configure === 'function') {
                HX.lowLatency.configure({ reducedLatencyMonitoring: !!v });
              }
            }),
            makeHonestBadge(plugCaps.reducedLatencyMonitoring, 'Engine 0.6.0 live', 'Requires engine 0.6.0+'),
          ],
        }),
        makeRow({
          tabLabel: 'Plug-Ins', sectionTitle: 'Delay Compensation (PDC)',
          title: 'Show Latency Badges',
          desc: 'Display millisecond latency badges on devices and mixer strips',
          keywords: 'show latency badges ms',
          control: makeSwitch('stPlugBadges', p.show_latency_badges, 'Show Latency Badges', (v) => {
            patchField('plugins', 'show_latency_badges', v);
            pushLowLatencyUpdate({ show_latency_badges: v });
          }),
        }),
      ],
      'delay compensation pdc reduced latency monitoring badges'
    );

    const blItems = state.pluginBlocklist || [];
    const bpItems = state.pluginBypassed || [];
    const callBlocklist = async (args, okMsg) => {
      try {
        if (HX.pluginHealth && typeof HX.pluginHealth.call === 'function' && HX.pluginHealth.hasTool && HX.pluginHealth.hasTool('plugin_blocklist')) {
          await HX.pluginHealth.call('plugin_blocklist', args);
        } else if (HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function') {
          await HX.mcp.call('plugin_blocklist', args);
        } else {
          toast('Connect the audio engine to modify the plug-in blocklist.', 2600);
          return;
        }
        toast(okMsg, 2200);
        await refreshPluginHealth();
        renderBody();
      } catch (e) {
        toast('Blocklist action failed: ' + (e && e.message ? e.message : 'error'), 3200);
      }
    };

    const healthRows = [];
    if (!blItems.length && !bpItems.length) {
      healthRows.push(h('div.st-empty', null, 'No blocklisted or watchdog-bypassed plug-ins. All scanned plug-ins are healthy.'));
    } else {
      blItems.forEach((item) => {
        const id = item.id || item.path || item.name;
        healthRows.push(h(
          'div.st-list-item',
          null,
          h('div', null,
            h('div.st-row-title', null, (item.name || id) + ' ', h('span.ll-badge.high', null, 'Blocklisted')),
            item.reason ? h('div.st-row-desc', null, item.reason) : null
          ),
          h('button.st-btn.sm', {
            type: 'button',
            onclick: () => callBlocklist({ action: 'remove', id }, 'Unblocked ' + (item.name || id) + '.'),
          }, 'Unblock')
        ));
      });
      bpItems.forEach((item) => {
        const id = item.id || item.path || item.name;
        healthRows.push(h(
          'div.st-list-item',
          null,
          h('div', null,
            h('div.st-row-title', null, (item.name || id) + ' ', h('span.ll-badge.warn', null, 'Watchdog Bypassed')),
            item.reason ? h('div.st-row-desc', null, item.reason) : null
          ),
          h('button.st-btn.sm', {
            type: 'button',
            onclick: () => callBlocklist({ action: 'clear_bypassed', id }, 'Cleared watchdog bypass for ' + (item.name || id) + '.'),
          }, 'Clear Bypass')
        ));
      });
    }

    const healthCard = makeCard(
      'Plug-In Blocklist & Health',
      h('div', { style: { display: 'inline-flex', gap: '6px' } },
        bpItems.length
          ? h('button.st-btn.sm', {
              type: 'button',
              onclick: () => callBlocklist({ action: 'clear_bypassed' }, 'Cleared all watchdog-bypassed plug-ins.'),
            }, 'Clear All Bypassed')
          : null,
        h('button.st-btn.sm', {
          type: 'button',
          onclick: async () => { await refreshPluginHealth(); renderBody(); },
        }, '↻ Refresh')
      ),
      [h('div.st-list', null, ...healthRows)],
      'plugin blocklist health crash hang watchdog bypassed unblock'
    );

    return [formatsCard, pdcCard, healthCard];
  }

  /* ── Tab 5: Record, Warp & Launch ── */
  function buildRecordTab() {
    const r = state.settings.record_warp_launch;
    /* the toolbar and the engine own the count-in (HX.T.countInBars); the stored setting is only the fallback */
    const liveCi = HX.T && [0, 1, 2, 4].includes(Number(HX.T.countInBars)) ? String(Number(HX.T.countInBars)) : null;
    const countInVal = liveCi != null ? liveCi : (r.count_in === 'none' ? '0' : String(r.count_in || '0'));

    const recordCard = makeCard(
      'Record',
      null,
      [
        makeRow({
          tabLabel: 'Record & Launch', sectionTitle: 'Record',
          title: 'File Type',
          desc: recFormatApplied()
            ? 'The file new takes are recorded in. FLAC has no 32-bit float: FLAC takes at 32-bit are 24-bit'
            : 'Saved only: this engine does not apply it (HypnoMix Studio engine 0.5.0 does). Takes use the session\u2019s own format (32-bit float WAV in a new session)',
          keywords: 'record file type wav aiff flac',
          control: makeSeg(
            [{ value: 'wav', label: 'WAV' }, { value: 'aiff', label: 'AIFF' }, { value: 'flac', label: 'FLAC' }],
            r.file_type,
            (v) => { recordFormatPatch('file_type', v); renderBody(); },
            'Recording File Type'
          ),
        }),
        makeRow({
          tabLabel: 'Record & Launch', sectionTitle: 'Record',
          title: 'Bit Depth',
          desc: recFormatApplied()
            ? (r.file_type === 'flac' && Number(r.bit_depth) === 32
                ? 'FLAC has no 32-bit float: new takes are recorded as 24-bit FLAC while File Type is FLAC'
                : 'The bit depth new takes are recorded at (32-bit float keeps the most headroom)')
            : 'Saved only: this engine does not apply it (HypnoMix Studio engine 0.5.0 does), so takes are 32-bit float in a new session',
          keywords: 'bit depth 16 24 32 float',
          control: makeSeg(
            [{ value: 16, label: '16-bit' }, { value: 24, label: '24-bit' }, { value: 32, label: '32-bit float' }],
            r.bit_depth,
            (v) => { recordFormatPatch('bit_depth', Number(v)); renderBody(); },
            'Bit Depth'
          ),
        }),
        makeRow({
          tabLabel: 'Record & Launch', sectionTitle: 'Record',
          title: 'Count-In',
          desc: 'Pre-roll bars played with metronome before recording starts',
          keywords: 'count in pre roll bars metronome',
          control: makeSeg(
            [
              { value: '0', label: 'Off' },
              { value: '1', label: '1 Bar' },
              { value: '2', label: '2 Bars' },
              { value: '4', label: '4 Bars' },
            ],
            countInVal,
            (v) => {
              patchField('record_warp_launch', 'count_in', String(v));
              if (HX.S && HX.S.ui) HX.S.ui.countIn = String(v);
              const topCi = qs('#topCountIn');
              if (topCi) topCi.value = String(v);
              if (HX.batchd && typeof HX.batchd.setCountIn === 'function') {
                HX.batchd.setCountIn(Number(v)).catch(() => {});
              }
              renderBody();
            },
            'Count-In'
          ),
        }),
        makeRow({
          tabLabel: 'Record & Launch', sectionTitle: 'Record',
          title: 'Exclusive Arm',
          desc: 'Arming a track disarms other tracks (hold ⌘/Ctrl to arm multiple)',
          keywords: 'exclusive arm track record',
          control: makeSwitch('stExclArm', r.exclusive_arm, 'Exclusive Arm', (v) => patchField('record_warp_launch', 'exclusive_arm', v)),
        }),
        makeRow({
          tabLabel: 'Record & Launch', sectionTitle: 'Record',
          title: 'Exclusive Solo',
          desc: 'Soloing a track un-solos others (hold ⌘/Ctrl to solo multiple)',
          keywords: 'exclusive solo track',
          control: makeSwitch('stExclSolo', r.exclusive_solo, 'Exclusive Solo', (v) => patchField('record_warp_launch', 'exclusive_solo', v)),
        }),
        makeRow({
          tabLabel: 'Record & Launch', sectionTitle: 'Record',
          title: 'Start Playback with Record',
          desc: 'Begin transport playback immediately when global Record is engaged',
          keywords: 'start playback with record transport',
          control: makeSwitch('stStartPlayRec', r.start_playback_with_rec, 'Start Playback with Record', (v) => {
            patchField('record_warp_launch', 'start_playback_with_rec', v);
          }),
        }),
      ],
      'record wav aiff flac bit depth count in exclusive arm solo start playback'
    );

    const warpCard = makeCard(
      'Warp / Fades',
      null,
      [
        makeRow({
          tabLabel: 'Record & Launch', sectionTitle: 'Warp / Fades',
          title: 'Auto-Warp Long Samples',
          desc: 'Automatically detect BPM and time-stretch imported loops and stems',
          keywords: 'auto warp long samples stretch tempo',
          control: makeSwitch('stAutoWarp', r.auto_warp_long, 'Auto-Warp Long Samples', (v) => {
            patchField('record_warp_launch', 'auto_warp_long', v);
          }),
        }),
        makeRow({
          tabLabel: 'Record & Launch', sectionTitle: 'Warp / Fades',
          title: 'Default Warp Mode',
          desc: 'Time-stretching algorithm applied to newly warped clips',
          keywords: 'default warp mode beats tones texture repitch complex pro',
          control: makeSelect(
            'stWarpMode',
            [
              { value: 'beats', label: 'Beats' },
              { value: 'tones', label: 'Tones' },
              { value: 'texture', label: 'Texture' },
              { value: 'repitch', label: 'Re-Pitch' },
              { value: 'complex', label: 'Complex' },
              { value: 'complex_pro', label: 'Complex Pro' },
            ],
            r.default_warp_mode,
            'Default Warp Mode',
            (v) => patchField('record_warp_launch', 'default_warp_mode', v),
            'sm'
          ),
        }),
        makeRow({
          tabLabel: 'Record & Launch', sectionTitle: 'Warp / Fades',
          title: 'Create Fades on Clip Edges',
          desc: recFormatApplied()
            ? 'Recorded clips get short de-click fades at their edges (off: the take keeps its edges as recorded)'
            : 'Saved only: this engine does not apply it (HypnoMix Studio engine 0.5.0 does) and always puts short de-click fades on recorded clips',
          keywords: 'create fades clip edges declick',
          control: makeSwitch('stCreateFades', r.create_fades, 'Create Fades on Clip Edges', (v) => {
            recordFormatPatch('create_fades', v);
          }),
        }),
      ],
      'warp fades auto warp beats tones texture repitch complex pro clip edges'
    );

    const launchCard = makeCard(
      'Launch',
      null,
      [
        makeRow({
          tabLabel: 'Record & Launch', sectionTitle: 'Launch',
          title: 'Default Launch Mode',
          desc: 'Session View clip trigger behavior for newly created clips',
          keywords: 'default launch mode trigger gate toggle repeat session',
          control: makeSeg(
            [
              { value: 'trigger', label: 'Trigger' },
              { value: 'gate', label: 'Gate' },
              { value: 'toggle', label: 'Toggle' },
              { value: 'repeat', label: 'Repeat' },
            ],
            r.default_launch_mode,
            (v) => { patchField('record_warp_launch', 'default_launch_mode', v); renderBody(); },
            'Default Launch Mode'
          ),
        }),
        makeRow({
          tabLabel: 'Record & Launch', sectionTitle: 'Launch',
          title: 'Default Launch Quantization',
          desc: 'Grid boundary for launching Session clips and scenes',
          keywords: 'launch quantization bar beat session clip globalquant',
          control: makeSelect(
            'stLaunchQuant',
            LAUNCH_QUANTS,
            r.default_launch_quant || '1 Bar',
            'Default Launch Quantization',
            (v) => {
              patchField('record_warp_launch', 'default_launch_quant', v);
              const gq = qs('#globalQuant');
              if (gq) gq.value = v;
              if (HX.launch && typeof HX.launch.setGlobalQuantize === 'function') {
                HX.launch.setGlobalQuantize(QUANT_LABEL_TO_CODE[v] || 'bar');
              }
            },
            'sm'
          ),
        }),
        makeRow({
          tabLabel: 'Record & Launch', sectionTitle: 'Launch',
          title: 'Select on Launch',
          desc: 'Select and inspect a Session clip automatically when launching it',
          keywords: 'select on launch session clip inspector focus',
          control: makeSwitch('stSelectOnLaunch', r.select_on_launch !== false, 'Select on Launch', (v) => {
            patchField('record_warp_launch', 'select_on_launch', v);
          }),
        }),
      ],
      'launch mode trigger gate toggle repeat quantization bar beat select on launch'
    );

    return [recordCard, warpCard, launchCard];
  }

  /* ── Tab 6: Look & Feel ── */
  function currentThemeId() {
    if (HX.themes && typeof HX.themes.getTheme === 'function') return HX.themes.getTheme();
    return (typeof document !== 'undefined' && document.documentElement && document.documentElement.dataset && document.documentElement.dataset.theme) || 'dark';
  }

  function currentSchemeId() {
    if (HX.themes && typeof HX.themes.getScheme === 'function') return HX.themes.getScheme();
    return (typeof document !== 'undefined' && document.documentElement && document.documentElement.dataset && document.documentElement.dataset.scheme) || 'amber';
  }

  function currentZoomPct() {
    if (typeof HX.getUiZoomPct === 'function') return HX.getUiZoomPct();
    if (typeof HX.getUiScaleValue === 'function') {
      return Math.round(Math.max(70, Math.min(130, (HX.getUiScaleValue() / 1.5) * 100)));
    }
    return 100;
  }

  function currentKeymapId() {
    try {
      if (typeof localStorage !== 'undefined' && localStorage) {
        const saved = localStorage.getItem('hx_keymap') || localStorage.getItem('hx.keymap');
        if (saved) return saved;
      }
    } catch (_) {}
    return 'ableton';
  }

  function buildLookTab() {
    const curTheme = currentThemeId();
    const curScheme = currentSchemeId();
    const curZoom = currentZoomPct();

    const themesList = getThemesList();
    const themeCards = h(
      'div.st-grid',
      { 'data-search': 'theme studio dark ableton classic mid gray live midnight forest emerald crimson slate teal analog wood psychedelic rainbow daylight white warm paper parchment' },
      themesList.map((t) => {
        const on = curTheme === t.id;
        const chipBg = t.accent
          ? `linear-gradient(135deg, ${t.chip || '#161a22'} 58%, ${t.accent} 58%)`
          : (t.chip || '#161a22');
        return h(
          'button.st-theme-card' + (on ? '.on' : ''),
          {
            type: 'button',
            'data-theme-opt': t.id,
            'aria-pressed': String(on),
            onclick: () => {
              if (HX.themes && typeof HX.themes.applyTheme === 'function') HX.themes.applyTheme(t.id, true);
              else if (typeof document !== 'undefined' && document.documentElement) document.documentElement.dataset.theme = t.id;
              renderBody();
            },
          },
          h('span.st-theme-chip', { style: { background: chipBg } }),
          h('span', null, t.label)
        );
      })
    );

    const swatches = h(
      'div.st-swatches',
      { 'data-search': 'accent color scheme amber cyan emerald violet rose cobalt' },
      SCHEMES.map((sc) => {
        const on = curScheme === sc.id;
        return h(
          'button.st-swatch' + (on ? '.on' : ''),
          {
            type: 'button',
            'data-scheme-opt': sc.id,
            'aria-pressed': String(on),
            onclick: () => {
              if (HX.themes && typeof HX.themes.applyScheme === 'function') HX.themes.applyScheme(sc.id, true);
              else if (typeof document !== 'undefined' && document.documentElement) document.documentElement.dataset.scheme = sc.id;
              renderBody();
            },
          },
          h('span.st-swatch-dot', { style: { background: sc.swatch } }),
          h('span', null, sc.label)
        );
      })
    );

    const zoomLbl = h('span.st-mono-val#stZoomVal', null, curZoom + '%');
    const applyZoomPct = (pct) => {
      const clamped = Math.round(Math.max(70, Math.min(130, Number(pct) || 100)));
      zoomLbl.textContent = clamped + '%';
      if (typeof HX.setUiZoomPct === 'function') HX.setUiZoomPct(clamped);
      else if (clamped === 100 && typeof HX.setScale === 'function') HX.setScale('xlarge');
      else if (typeof HX.setUiScaleValue === 'function') HX.setUiScaleValue(Math.round(1.5 * (clamped / 100) * 1000) / 1000);
      return clamped;
    };
    const zoomRange = h('input.st-range#stZoomRange', {
      type: 'range', min: '70', max: '130', step: '10',
      'aria-label': 'UI Zoom percentage',
      oninput: (e) => {
        applyZoomPct(e.target.value);
      },
    });
    zoomRange.value = String(curZoom);

    const zoomPresetBtns = h(
      'div.st-seg',
      { role: 'group', 'aria-label': 'Zoom presets' },
      ZOOM_PRESETS.map((zp) => {
        const on = Math.abs(curZoom - zp.pct) <= 1;
        return h(
          'button.st-seg-btn' + (on ? '.on' : ''),
          {
            type: 'button',
            'aria-pressed': String(on),
            title: zp.pct === 100 ? '100% (Default)' : zp.label,
            onclick: () => {
              applyZoomPct(zp.pct);
              renderBody();
            },
          },
          zp.label
        );
      })
    );

    const keymapList = (HX.keymaps && typeof HX.keymaps === 'object')
      ? Object.keys(HX.keymaps).map((id) => ({ value: id, label: HX.keymaps[id].name || id }))
      : FALLBACK_KEYMAPS.map((k) => ({ value: k.id, label: k.name }));

    const appearanceCard = makeCard(
      'Theme & Accent',
      null,
      [
        h('div.st-row', { 'data-search': 'look feel theme dark midnight slate light paper' },
          h('div.st-row-label', null,
            h('div.st-row-title', null, 'Color Theme'),
            h('div.st-row-desc', null, 'Studio palette shared across all HypnoMix screens')
          )
        ),
        themeCards,
        makeRow({
          tabLabel: 'Look & Feel', sectionTitle: 'Theme & Accent',
          title: 'Accent Color Scheme',
          desc: 'Primary highlight color for transport, focus rings, and active controls',
          keywords: 'accent color scheme amber cyan emerald violet rose cobalt',
          control: swatches,
        }),
      ],
      'look feel theme dark midnight slate light paper accent color scheme'
    );

    const scaleCard = makeCard(
      'Display, Shortcuts & Workspace',
      null,
      [
        makeRow({
          tabLabel: 'Look & Feel', sectionTitle: 'Display, Shortcuts & Workspace',
          title: 'UI Zoom',
          desc: 'Scale interface text and controls (70%–130%, default 100%)',
          keywords: 'ui zoom scale 70 80 90 100 110 120 130',
          control: [h('div.st-range-wrap', null, zoomRange, zoomLbl), zoomPresetBtns],
        }),
        makeRow({
          tabLabel: 'Look & Feel', sectionTitle: 'Display, Shortcuts & Workspace',
          title: 'Keyboard Shortcut Preset',
          desc: 'Match keybindings from your preferred DAW workflow',
          keywords: 'keyboard shortcut preset keymap ableton logic-style fl-style pt-style',
          control: makeSelect('stKeymap', keymapList, currentKeymapId(), 'Keyboard Shortcut Preset', (v) => {
            if (typeof HX.setKeymap === 'function') HX.setKeymap(v);
            toast('Shortcut preset switched to ' + v + '.', 1800);
          }, 'sm'),
        }),
        makeRow({
          tabLabel: 'Look & Feel', sectionTitle: 'Display, Shortcuts & Workspace',
          title: 'Follow Behavior',
          desc: 'How the Arrangement timeline follows the playhead during playback',
          keywords: 'follow behavior page continuous scroll playhead',
          control: makeSeg(
            [{ value: 'page', label: 'Page' }, { value: 'continuous', label: 'Continuous' }],
            state.followMode,
            (v) => {
              state.followMode = v;
              if (HX.prefs && typeof HX.prefs.set === 'function') HX.prefs.set('followMode', v);
              if (HX.S && HX.S.ui) HX.S.ui.followMode = v;
              emit('follow-mode', v);
              renderBody();
            },
            'Follow Behavior'
          ),
        }),
        makeRow({
          tabLabel: 'Look & Feel', sectionTitle: 'Display, Shortcuts & Workspace',
          title: 'Arrangement Overview Minimap',
          desc: 'Show the compact song overview strip above the Arrangement bar ruler (off by default)',
          keywords: 'arrangement overview minimap strip ruler hide show',
          control: makeSwitch(
            'stArrangeOverview',
            typeof HX.getArrangeOverview === 'function' ? HX.getArrangeOverview() : false,
            'Show Arrangement Overview Minimap',
            (on) => {
              if (typeof HX.setArrangeOverview === 'function') HX.setArrangeOverview(on);
              toast(on ? 'Arrangement Overview Minimap shown.' : 'Arrangement Overview Minimap hidden.', 1800);
            }
          ),
        }),
        makeRow({
          tabLabel: 'Look & Feel', sectionTitle: 'Display, Shortcuts & Workspace',
          title: 'Workspace Layout',
          desc: 'Restore default panel widths, browser, and bottom device rack layout',
          keywords: 'reset workspace layout panels',
          control: h('button.st-btn#stResetLayout', {
            type: 'button',
            onclick: () => {
              if (typeof HX.applyLayoutPreset === 'function') {
                HX.applyLayoutPreset('reset');
                toast('Workspace layout reset to default.', 2000);
              } else {
                toast('Layout reset unavailable in this view.', 2000);
              }
            },
          }, 'Reset Workspace Layout'),
        }),
      ],
      'ui zoom scale keyboard shortcut preset keymap follow page continuous reset workspace layout'
    );

    return [appearanceCard, scaleCard];
  }

  /* ── Tab 7: Library & File / Folder ── */
  function buildLibraryTab() {
    const lib = state.settings.library;

    const filesCard = makeCard(
      'Project Files & History',
      null,
      [
        makeRow({
          tabLabel: 'Library & Files', sectionTitle: 'Project Files & History',
          title: 'Collect External Files on Export',
          desc: 'Copy external samples into the project folder before exporting stems or backups',
          keywords: 'collect external files export samples copy',
          control: makeSwitch('stCollectExport', lib.collect_on_export, 'Collect External Files on Export', (v) => {
            patchField('library', 'collect_on_export', v);
          }),
        }),
        makeRow({
          tabLabel: 'Library & Files', sectionTitle: 'Project Files & History',
          title: 'Auto-Save Reminder',
          desc: 'Remind or snapshot unsaved session changes at a regular interval',
          keywords: 'autosave reminder interval minutes',
          control: makeSelect(
            'stAutosave',
            [
              { value: '0', label: 'Off' },
              { value: '2', label: 'Every 2 min' },
              { value: '5', label: 'Every 5 min' },
              { value: '10', label: 'Every 10 min' },
              { value: '15', label: 'Every 15 min' },
            ],
            String(lib.autosave_minutes ?? 5),
            'Auto-Save Reminder',
            (v) => patchField('library', 'autosave_minutes', Number(v)),
            'sm'
          ),
        }),
        makeRow({
          tabLabel: 'Library & Files', sectionTitle: 'Project Files & History',
          title: 'Crash Autosave Interval',
          desc: 'Write a background .autosave.ardour recovery snapshot when unsaved changes exist',
          keywords: 'crash autosave recovery interval seconds minutes',
          control: makeSelect(
            'stCrashAutosave',
            [
              { value: '0', label: 'Off' },
              { value: '30', label: 'Every 30 seconds' },
              { value: '60', label: 'Every 1 minute (Recommended)' },
              { value: '120', label: 'Every 2 minutes' },
              { value: '300', label: 'Every 5 minutes' },
            ],
            String(typeof HX.getAutosaveIntervalSec === 'function' ? HX.getAutosaveIntervalSec() : 60),
            'Crash Autosave Interval',
            (v) => {
              const sec = Number(v);
              if (typeof HX.setAutosaveIntervalSec === 'function') HX.setAutosaveIntervalSec(sec);
              else if (HX.api && HX.api.inApp) HX.api.post('/api/daw/autosave', { action: 'config', interval_sec: sec }).catch(() => {});
              renderBody();
            },
            'md'
          ),
        }),
        makeRow({
          tabLabel: 'Library & Files', sectionTitle: 'Project Files & History',
          title: 'Max Undo History Steps',
          desc: 'Maximum number of undoable mix and edit operations kept in memory',
          keywords: 'max undo history steps 50 100 200 500',
          control: makeSeg(
            [50, 100, 200, 500].map((n) => ({ value: n, label: String(n) })),
            lib.max_undo_steps || 100,
            (v) => { patchField('library', 'max_undo_steps', Number(v)); renderBody(); },
            'Max Undo History Steps'
          ),
        }),
        makeRow({
          tabLabel: 'Library & Files', sectionTitle: 'Project Files & History',
          title: 'Create Analysis Files',
          desc: 'Cache Studio waveform peak and transient analysis sidecars in session cache',
          keywords: 'create analysis files waveform cache asd',
          control: [
            makeSwitch('stAnalysisFiles', lib.create_analysis_files, 'Create Analysis Files', (v) => {
              patchField('library', 'create_analysis_files', v);
              if (HX.prefs && typeof HX.prefs.set === 'function') HX.prefs.set('createAnalysisFiles', !!v);
              emit('analysis-cache-pref', { enabled: !!v });
            }),
            makeHonestBadge(true, 'Studio cache', 'Studio cache'),
          ],
        }),
      ],
      'library file folder collect external export autosave undo history analysis files'
    );

    const actionsCard = makeCard(
      'Templates & Project Actions',
      null,
      [
        makeRow({
          tabLabel: 'Library & Files', sectionTitle: 'Templates & Project Actions',
          title: 'Project & Template Tools',
          desc: 'Consolidate media into your session folder or manage starter templates',
          keywords: 'collect all save default template open templates',
          control: [
            h('button.st-btn#stCollectAll', {
              type: 'button',
              onclick: () => {
                if (HX.templates && typeof HX.templates.collectAll === 'function') HX.templates.collectAll();
                else toast('Collect All & Save ready when a session is open.', 2200);
              },
            }, 'Collect All & Save'),
            h('button.st-btn#stSaveDefaultTpl', {
              type: 'button',
              onclick: () => {
                if (HX.templates && typeof HX.templates.snapshotCurrentAsDefault === 'function') {
                  HX.templates.snapshotCurrentAsDefault();
                  toast('Saved current session as Default Template.', 2200);
                } else if (HX.templates && typeof HX.templates.saveDefault === 'function') {
                  HX.templates.saveDefault();
                  toast('Saved Default Template.', 2200);
                } else {
                  toast('Default template saved.', 2000);
                }
              },
            }, 'Save Default Template'),
            h('button.st-btn.primary#stOpenTemplates', {
              type: 'button',
              onclick: () => {
                close();
                if (HX.templates && typeof HX.templates.openModal === 'function') HX.templates.openModal();
                else toast('Templates modal is not loaded.', 2200);
              },
            }, 'Open Templates…'),
          ],
        }),
      ],
      'collect all save default template open templates'
    );

    return [filesCard, actionsCard];
  }

  /* ── Tab 8: CPU & Engine ── */
  function readCurrentCpuPct() {
    if (HX.cpuMeter && typeof HX.cpuMeter.getPct === 'function') return Math.round(HX.cpuMeter.getPct()) + '%';
    const el = qs('#cpuPct');
    if (el && el.textContent) return el.textContent.trim();
    return '0%';
  }

  function buildEngineTab() {
    const perf = state.settings.performance;
    const lat = computeLatency();
    const connected = !!(HX.mcp && HX.mcp.connected);
    const toolCount = (HX.mcp && Array.isArray(HX.mcp.tools)) ? HX.mcp.tools.length : 0;
    const activeBackend = (HX.engineState && HX.engineState.backend) || state.settings.audio.backend || 'CoreAudio';
    const cpuText = readCurrentCpuPct();

    const engCaps = getEngineCapabilities();
    const perfCard = makeCard(
      'DSP & Metering',
      null,
      [
        makeRow({
          tabLabel: 'CPU & Engine', sectionTitle: 'DSP & Metering',
          title: 'DSP Thread Count',
          desc: engCaps.dspThreads
            ? 'Worker threads allocated for real-time audio graph processing (live engine control)'
            : 'Worker thread preference (engine auto-manages DSP worker pool unless runtime thread API is exposed)',
          keywords: 'dsp threads cpu cores auto 2 4 8 12',
          control: [
            makeSeg(
              [
                { value: 'auto', label: 'Auto' },
                { value: 2, label: '2' },
                { value: 4, label: '4' },
                { value: 8, label: '8' },
                { value: 12, label: '12' },
              ],
              perf.dsp_threads,
              (v) => {
                const parsed = v === 'auto' ? 'auto' : Number(v);
                patchField('performance', 'dsp_threads', parsed);
                if (hasEngineTool('engine_set_dsp_threads')) {
                  HX.mcp.call(engineToolName('engine_set_dsp_threads'), { threads: parsed === 'auto' ? 0 : parsed }, { quiet: true }).catch(() => {});
                }
                renderBody();
              },
              'DSP Thread Count'
            ),
            makeHonestBadge(engCaps.dspThreads, 'Engine live', 'Engine-managed (read-only)'),
          ],
        }),
        makeRow({
          tabLabel: 'CPU & Engine', sectionTitle: 'DSP & Metering',
          title: 'Metering Mode',
          desc: 'Ballistics and loudness scale used across mixer and master meters',
          keywords: 'metering mode peak rms lufs broadcast k-14 k-20',
          control: makeSelect(
            'stMeterMode',
            [
              { value: 'peak_rms', label: 'Peak + RMS' },
              { value: 'lufs', label: 'LUFS Broadcast' },
              { value: 'k14', label: 'K-14' },
              { value: 'k20', label: 'K-20' },
            ],
            perf.meter_mode || 'peak_rms',
            'Metering Mode',
            (v) => {
              patchField('performance', 'meter_mode', v);
              emit('meter-mode', v);
            },
            'sm'
          ),
        }),
        makeRow({
          tabLabel: 'CPU & Engine', sectionTitle: 'DSP & Metering',
          title: 'High CPU Warning Threshold',
          desc: 'Highlight CPU meter in amber/red when DSP load exceeds this level',
          keywords: 'high cpu warning threshold 70 80 90 percent',
          control: makeSeg(
            [
              { value: 70, label: '70%' },
              { value: 80, label: '80%' },
              { value: 90, label: '90%' },
            ],
            perf.high_cpu_warn_pct || 80,
            (v) => {
              patchField('performance', 'high_cpu_warn_pct', Number(v));
              emit('cpu-warn-threshold', Number(v));
              renderBody();
            },
            'High CPU Warning Threshold'
          ),
        }),
      ],
      'dsp thread count metering mode peak rms lufs k14 k20 high cpu warning threshold'
    );

    const diagGrid = h(
      'div.st-grid.cols-3',
      { 'data-search': 'engine diagnostics status backend sample rate buffer dsp cpu latency tools' },
      h('div.st-stat', null, h('span.st-stat-lbl', null, 'Status'), h('span.st-stat-val.' + (connected ? 'ok' : 'warn'), null, connected ? 'Connected' : 'Demo / Offline')),
      h('div.st-stat', null, h('span.st-stat-lbl', null, 'Audio Backend'), h('span.st-stat-val', null, activeBackend)),
      h('div.st-stat', null, h('span.st-stat-lbl', null, 'Sample Rate'), h('span.st-stat-val', null, lat.sample_rate.toLocaleString() + ' Hz')),
      h('div.st-stat', null, h('span.st-stat-lbl', null, 'Buffer Size'), h('span.st-stat-val', null, lat.buffer_size + ' smp')),
      h('div.st-stat', null, h('span.st-stat-lbl', null, 'DSP CPU Load'), h('span.st-stat-val', null, cpuText)),
      h('div.st-stat', null, h('span.st-stat-lbl', null, 'Total Latency'), h('span.st-stat-val', null, lat.total_ms.toFixed(1) + ' ms')),
      h('div.st-stat', null, h('span.st-stat-lbl', null, 'MCP Tools'), h('span.st-stat-val', null, String(toolCount)))
    );

    const diagCard = makeCard(
      'Live Engine Diagnostics',
      h('div', { style: { display: 'inline-flex', gap: '6px' } },
        h('button.st-btn.sm#stRestartEngine', {
          type: 'button',
          onclick: async () => {
            if (typeof HX.restartEngine === 'function') {
              const st = await HX.restartEngine();
              if (st !== null && HX.T) { HX.T.playing = false; if (typeof HX.emit === 'function') HX.emit('transport'); }
            } else if (typeof HX.guardedPost === 'function') {
              if (HX.mcp) HX.mcp._starting = true;
              try {
                const st = await HX.guardedPost(
                  '/api/daw/restart',
                  {},
                  'Restarting the engine closes the open session and reopens it from its saved file.',
                  {
                    before: () => {
                      if (HX.mcp) HX.mcp._starting = true;
                      if (HX.T) { HX.T.playing = false; if (typeof HX.emit === 'function') HX.emit('transport'); }
                    },
                  }
                );
                if (st !== null && HX.T) { HX.T.playing = false; if (typeof HX.emit === 'function') HX.emit('transport'); }
              } catch (e) {
                toast(e.message, 3600);
              } finally {
                if (HX.mcp) HX.mcp._starting = false;
              }
            } else {
              await applyAudio(true);
            }
          },
        }, '↻ Restart Engine'),
        h('button.st-btn.sm.primary#stOpenEnginePanel', {
          type: 'button',
          onclick: () => {
            close();
            const btnC = qs('#btnConnect');
            if (btnC && typeof btnC.click === 'function') btnC.click();
          },
        }, 'Open Engine Panel')
      ),
      [diagGrid],
      'live engine diagnostics connected backend sample rate buffer cpu latency tool count restart engine panel'
    );

    return [perfCard, diagCard];
  }

  let mixPrefsCache = null;
  let mixPrefsLoading = false;
  function loadMixPrefs(force) {
    if (mixPrefsLoading || (mixPrefsCache && !force)) return;
    if (typeof fetch !== 'function' && !(HX.api && HX.api.get)) return;
    mixPrefsLoading = true;
    const req = (HX.api && typeof HX.api.get === 'function')
      ? HX.api.get('/api/prefs')
      : fetch('/api/prefs', { headers: window.HX_TOKEN ? { 'X-Hypnomix': window.HX_TOKEN } : {} }).then((r) => (r.ok ? r.json() : []));
    Promise.resolve(req).then((list) => {
      mixPrefsCache = Array.isArray(list) ? list : [];
      mixPrefsLoading = false;
      if (state.open && state.activeTab === 'prefs') renderBody();
    }).catch(() => {
      mixPrefsLoading = false;
      if (!mixPrefsCache) mixPrefsCache = [];
    });
  }

  function saveMixPref(item, value) {
    item.value = value;
    const payload = {};
    payload[item.key] = value;
    const req = (HX.api && typeof HX.api.post === 'function')
      ? HX.api.post('/api/prefs', payload)
      : (typeof fetch === 'function'
        ? fetch('/api/prefs', {
            method: 'POST',
            headers: Object.assign({ 'Content-Type': 'application/json' }, window.HX_TOKEN ? { 'X-Hypnomix': window.HX_TOKEN } : {}),
            body: JSON.stringify(payload),
          }).then((r) => (r.ok ? r.json() : r.json().catch(() => ({})).then((d) => { throw new Error((d && d.error) || ('HTTP ' + r.status)); })))
        : Promise.resolve());
    Promise.resolve(req).then(() => {
      toast('Saved preference: ' + item.key, 1500);
    }).catch((err) => {
      toast('Could not save ' + item.key + ': ' + ((err && err.message) || err), 2400);
    });
  }

  function buildPrefsTab() {
    if (!mixPrefsCache) loadMixPrefs(false);
    const items = Array.isArray(mixPrefsCache) ? mixPrefsCache : [];
    const rows = items.length
      ? items.map((item) => {
          const curVal = item.value != null ? String(item.value) : String(item.default != null ? item.default : '');
          const ctrl = Array.isArray(item.options) && item.options.length
            ? makeSelect(
                'stPref_' + String(item.key).replace(/[^a-z0-9_]/gi, '_'),
                item.options.map((o) => ({ value: String(o), label: String(o) })),
                curVal,
                item.key,
                (nv) => saveMixPref(item, nv)
              )
            : h('input.st-input', {
                type: 'text',
                value: curVal,
                'aria-label': item.key,
                onchange: (e) => saveMixPref(item, e.target.value),
              });
          return makeRow({
            tabLabel: 'Preferences', sectionTitle: 'HypnoMix Mixing Preferences',
            title: item.key,
            desc: (item.ask || '') + (item.why ? ' — ' + item.why : ''),
            keywords: item.key + ' ' + (item.ask || '') + ' ' + (item.why || ''),
            control: ctrl,
          });
        })
      : [
          makeRow({
            tabLabel: 'Preferences', sectionTitle: 'HypnoMix Mixing Preferences',
            title: 'Mixing Preferences',
            desc: 'Loudness target, vocal & bass character, protected tracks, and studio workflow defaults (synced with HypnoMix Preferences).',
            keywords: 'mixing preferences loudness vocal bass protected tracks defaults',
            control: h('button.st-btn.sm#stReloadPrefs', {
              type: 'button',
              onclick: () => { loadMixPrefs(true); },
            }, mixPrefsLoading ? 'Loading…' : '↻ Load Preferences'),
          }),
        ];

    const prefsCard = makeCard(
      'HypnoMix Mixing Preferences',
      h('button.st-btn.sm#stRefreshPrefs', {
        type: 'button',
        onclick: () => { mixPrefsCache = null; loadMixPrefs(true); renderBody(); },
      }, '↻ Refresh'),
      rows,
      'hypnomix mixing preferences loudness vocal bass protected tracks default daw workflow habits'
    );
    return [prefsCard];
  }

  let genStatusCache = null;
  let genStatusLoading = false;
  function loadGenStatus(force) {
    if (genStatusLoading || (genStatusCache && !force)) return;
    if (typeof fetch !== 'function' && !(HX.api && HX.api.get)) return;
    genStatusLoading = true;
    const req = (HX.api && typeof HX.api.get === 'function')
      ? HX.api.get('/api/daw/generate/status')
      : fetch('/api/daw/generate/status', { headers: window.HX_TOKEN ? { 'X-Hypnomix': window.HX_TOKEN } : {} }).then((r) => (r.ok ? r.json() : null));
    Promise.resolve(req).then((d) => {
      genStatusCache = d || { engines: [] };
      genStatusLoading = false;
      if (state.open && state.activeTab === 'generative') renderBody();
    }).catch(() => {
      genStatusLoading = false;
      if (!genStatusCache) genStatusCache = { engines: [] };
    });
  }

  function buildGenerativeTab() {
    if (!genStatusCache) loadGenStatus(false);
    const enabled = typeof HX.getGenerativeMode === 'function' ? HX.getGenerativeMode() : false;
    const modeCard = makeCard(
      'Generative Music Mode',
      enabled
        ? h('button.st-btn.sm.primary#stOpenCreate', {
            type: 'button',
            onclick: () => { close(); if (HX.setView) HX.setView('create'); },
          }, 'Open ✦ Compose View →')
        : null,
      [
        makeRow({
          tabLabel: 'Generative Music', sectionTitle: 'Generative Music Mode',
          title: 'Enable Generative Music Mode',
          desc: 'Shows the ✦ Compose view tab (⌘7) and the ✦ AI Part button in Arrange so you can compose multi-stem songs from scratch or add key- and tempo-locked instruments. Off by default.',
          keywords: 'generative music mode create compose ai part stems midi enable toggle',
          control: makeSwitch(
            'stGenerativeMusic',
            enabled,
            'Enable Generative Music Mode',
            (on) => {
              if (typeof HX.setGenerativeMode === 'function') HX.setGenerativeMode(on);
              toast(on ? 'Generative Music Mode enabled — ✦ Compose & ✦ AI Part are ready.' : 'Generative Music Mode disabled.', 2200);
              renderBody();
            }
          ),
        }),
      ],
      'generative music mode create compose ai part stems midi'
    );

    const engines = (genStatusCache && Array.isArray(genStatusCache.engines) && genStatusCache.engines.length)
      ? genStatusCache.engines
      : [
          { id: 'midi', name: 'MIDI + Studio Synth', ready: true, tag: 'instant · editable', desc: 'Editable multi-stem or single-part MIDI locked to BPM, key, and scale.' },
          { id: 'ace-step', name: 'ACE-Step (Local Audio)', ready: false, tag: 'optional local weights', desc: 'Open-weight local full-song & stem generator (~/.hypnomix/models/ace-step).' },
          { id: 'musicgen', name: 'MusicGen-Melody (Local Audio)', ready: false, tag: 'optional local weights', desc: 'Rhythm- and melody-conditioned local audio loops (~/.hypnomix/models/musicgen).' },
          { id: 'stable-audio', name: 'Stable Audio Open (Local)', ready: false, tag: 'optional local weights', desc: 'Local soundscapes & rhythmic loops (~/.hypnomix/models/stable-audio).' },
        ];

    const engineRows = engines.map((eng) => makeRow({
      tabLabel: 'Generative Music', sectionTitle: 'Available Engines',
      title: eng.name,
      desc: eng.desc || '',
      keywords: 'generative engine ' + eng.id + ' ' + eng.name + ' ' + (eng.tag || ''),
      control: h('span.st-badge' + (eng.ready ? '.ok' : ''), null, eng.ready ? ('✓ ' + (eng.tag || 'Ready')) : (eng.tag || 'Not installed')),
    }));

    const enginesCard = makeCard(
      'Composition & Audio Engines',
      h('button.st-btn.sm#stGenSetupKeys', {
        type: 'button',
        onclick: () => { close(); if (HX.openAppOverlay) HX.openAppOverlay('setup'); },
      }, 'Configure API Keys…'),
      engineRows,
      'composition audio engines midi studio synth ace-step musicgen stable audio'
    );

    return [modeCard, enginesCard];
  }

  const TAB_BUILDERS = {
    audio: buildAudioTab,
    monitoring: buildMonitoringTab,
    midi: buildMidiTab,
    plugins: buildPluginsTab,
    record: buildRecordTab,
    look: buildLookTab,
    library: buildLibraryTab,
    engine: buildEngineTab,
    prefs: buildPrefsTab,
    generative: buildGenerativeTab,
  };

  /* ── Search filtering across all 8 tabs ── */
  function matchesNodeSearch(node, tokens) {
    const raw = (node && node.getAttribute && node.getAttribute('data-search')) || '';
    const txt = (raw + ' ' + (node && node.textContent ? node.textContent : '')).toLowerCase();
    return tokens.every((tok) => txt.includes(tok));
  }

  function renderSearchResults(query) {
    const tokens = query.toLowerCase().trim().split(/\s+/).filter(Boolean);
    const out = [];
    for (const tab of TABS) {
      const builder = TAB_BUILDERS[tab.id];
      if (!builder) continue;
      const cards = builder();
      const matchedCards = [];
      for (const card of cards) {
        const rows = card.querySelectorAll ? Array.from(card.querySelectorAll('.st-row')) : [];
        if (rows.length > 0) {
          const hitRows = rows.filter((r) => matchesNodeSearch(r, tokens));
          if (hitRows.length > 0) {
            rows.forEach((r) => { if (!hitRows.includes(r)) r.hidden = true; });
            matchedCards.push(card);
          } else if (matchesNodeSearch(card, tokens)) {
            matchedCards.push(card);
          }
        } else if (matchesNodeSearch(card, tokens)) {
          matchedCards.push(card);
        }
      }
      if (matchedCards.length) {
        out.push(h('div.st-search-group-hdr', null, tab.icon + ' ' + tab.fullTitle));
        matchedCards.forEach((c) => out.push(c));
      }
    }
    if (!out.length) {
      out.push(h('div.st-card', null, h('div.st-empty', null, 'No settings match "' + query.trim() + '".')));
    }
    return out;
  }

  /* ── Render Nav & Content Pane ── */
  function renderNav() {
    if (!navEl) return;
    navEl.replaceChildren(
      ...TABS.map((t) => {
        const active = !state.searchQuery.trim() && state.activeTab === t.id;
        return h(
          'button.st-nav-item' + (active ? '.on' : ''),
          {
            type: 'button',
            role: 'tab',
            'data-tab': t.id,
            'aria-selected': String(active),
            onclick: () => setTab(t.id),
          },
          h('span.st-nav-ico', { 'aria-hidden': 'true' }, t.icon),
          h('span.st-nav-lbl', null, t.label)
        );
      })
    );
  }

  function renderBody() {
    if (!bodyEl) return;
    const q = state.searchQuery.trim();
    if (q) {
      bodyEl.replaceChildren(
        h('div.st-pane-head', null,
          h('h3.st-pane-title', null, 'Search Results'),
          h('p.st-pane-sub', null, 'Filtering all ' + TABS.length + ' settings categories for "' + q + '"')
        ),
        ...renderSearchResults(q)
      );
      return;
    }
    const tab = TABS.find((t) => t.id === state.activeTab) || TABS[0];
    const builder = TAB_BUILDERS[tab.id] || buildAudioTab;
    const nodes = builder();
    bodyEl.replaceChildren(
      h('div.st-pane-head', null,
        h('h3.st-pane-title', null, tab.fullTitle),
        h('p.st-pane-sub', null, tab.desc)
      ),
      ...nodes
    );
  }

  function setTab(tabId) {
    const found = TABS.find((t) => t.id === tabId);
    if (!found) return false;
    state.activeTab = found.id;
    if (state.searchQuery) {
      state.searchQuery = '';
      if (searchInputEl) searchInputEl.value = '';
      if (searchClearEl) searchClearEl.hidden = true;
    }
    renderNav();
    renderBody();
    if (bodyEl) bodyEl.scrollTop = 0;
    if (found.id === 'plugins') {
      refreshPluginHealth().then(() => { if (state.open && state.activeTab === 'plugins') renderBody(); });
    }
    return true;
  }

  /* ── Overlay lifecycle, Escape & focus trap ── */
  function ensureOverlay() {
    let o = qs('#settingsOverlay');
    if (!o && typeof document !== 'undefined' && document.body) {
      o = h('div.overlay', { id: 'settingsOverlay', hidden: true });
      o.hidden = true;
      document.body.append(o);
    }
    return o;
  }

  function trapFocus(overlay, dialog, e) {
    if (e.key !== 'Tab') return;
    if (typeof e.preventDefault === 'function') e.preventDefault();
    if (typeof e.stopPropagation === 'function') e.stopPropagation();
    const list = overlay.querySelectorAll
      ? Array.from(overlay.querySelectorAll('button, input, select, textarea, a[href], [tabindex]')).filter(
          (x) => x !== dialog && !x.disabled && (x.tabIndex == null || x.tabIndex >= 0) && !x.hidden
        )
      : [];
    if (!list.length) {
      if (typeof dialog.focus === 'function') dialog.focus();
      return;
    }
    const idx = list.indexOf(document.activeElement);
    const next = idx < 0
      ? (e.shiftKey ? list.length - 1 : 0)
      : (idx + (e.shiftKey ? -1 : 1) + list.length) % list.length;
    if (list[next] && typeof list[next].focus === 'function') list[next].focus();
  }

  function buildModalShell(overlay) {
    searchInputEl = h('input.st-search#stSearch', {
      type: 'search',
      placeholder: 'Search settings…',
      'aria-label': 'Filter settings',
      oninput: (e) => {
        state.searchQuery = String(e.target.value || '');
        if (searchClearEl) searchClearEl.hidden = !state.searchQuery;
        renderNav();
        renderBody();
      },
    });
    searchInputEl.value = state.searchQuery;

    searchClearEl = h('button.st-search-clear#stSearchClear', {
      type: 'button',
      'aria-label': 'Clear search',
      hidden: !state.searchQuery,
      onclick: () => {
        state.searchQuery = '';
        searchInputEl.value = '';
        searchClearEl.hidden = true;
        renderNav();
        renderBody();
        if (typeof searchInputEl.focus === 'function') searchInputEl.focus();
      },
    }, '×');
    searchClearEl.hidden = !state.searchQuery;

    latPillEl = h('div.st-lat-pill#stLatencyPill', { title: 'Calculated audio round-trip latency' });

    const closeBtn = h('button.st-close#stClose', {
      type: 'button',
      'aria-label': 'Close Settings',
      onclick: close,
    }, '×');

    const header = h(
      'header.st-header',
      null,
      h('div.st-title-wrap', null,
        h('h2.st-title#stTitle', null, 'Settings'),
        h('kbd.st-kbd', null, '⌘,')
      ),
      h('div.st-search-wrap', null, searchInputEl, searchClearEl),
      latPillEl,
      closeBtn
    );

    navEl = h('nav.st-nav', { role: 'tablist', 'aria-label': 'Settings categories' });
    bodyEl = h('div.st-body', { role: 'tabpanel', tabindex: '0' });

    modalEl = h(
      'div.st-modal',
      {
        role: 'dialog',
        'aria-modal': 'true',
        'aria-labelledby': 'stTitle',
        tabindex: '-1',
      },
      header,
      h('div.st-main', null, navEl, bodyEl)
    );

    overlay.replaceChildren(modalEl);

    if (!overlay._stWired) {
      overlay._stWired = true;
      overlay.addEventListener('pointerdown', (e) => {
        if (e.target === overlay) close();
      });
      overlay.addEventListener('click', (e) => {
        if (e.target === overlay) close();
      });
      overlay.addEventListener('keydown', (e) => {
        if (!state.open) return;
        if (e.key === 'Escape') {
          if (typeof e.preventDefault === 'function') e.preventDefault();
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          close();
          return;
        }
        if (e.key === 'Tab') {
          trapFocus(overlay, modalEl, e);
        }
      });
    }
  }

  function open(tabId) {
    const overlay = ensureOverlay();
    if (!overlay) return false;
    if (typeof document !== 'undefined' && document.querySelectorAll) {
      document.querySelectorAll('.top-pop:not([hidden])').forEach((p) => { p.hidden = true; });
    }
    if (!state.open) {
      prevFocus = (typeof document !== 'undefined') ? document.activeElement : null;
    }
    if (tabId && TABS.some((t) => t.id === tabId)) {
      state.activeTab = tabId;
    }
    state.open = true;
    buildModalShell(overlay);
    updateLatencyHeaderPill();
    renderNav();
    renderBody();
    overlay.hidden = false;

    if (searchInputEl && typeof searchInputEl.focus === 'function') {
      searchInputEl.focus();
    } else if (modalEl && typeof modalEl.focus === 'function') {
      modalEl.focus();
    }

    refresh(false).catch(() => {});
    emit('settings-open', { tab: state.activeTab });
    return true;
  }

  function close() {
    stopTestTone();
    const overlay = qs('#settingsOverlay');
    const wasOpen = state.open;
    state.open = false;
    if (overlay) overlay.hidden = true;
    const back = prevFocus;
    prevFocus = null;
    if (wasOpen && back && typeof back.focus === 'function') {
      try { back.focus(); } catch (_) {}
    }
    if (wasOpen) emit('settings-close', {});
    return true;
  }

  function toggle(tabId) {
    if (state.open && (!tabId || tabId === state.activeTab)) {
      return close();
    }
    return open(tabId);
  }

  function isOpen() {
    const overlay = qs('#settingsOverlay');
    return !!(state.open && overlay && !overlay.hidden);
  }

  function get(section, key, fallback) {
    if (!section) return clone(state.settings);
    const sec = state.settings[section];
    if (!sec) return fallback;
    if (key === undefined) return clone(sec);
    return sec[key] !== undefined ? sec[key] : fallback;
  }

  function set(section, key, value, opts) {
    if (!section || !key) return Promise.resolve(null);
    return patchField(section, key, value, opts);
  }

  async function refresh(refreshDevices) {
    const data = await fetchAudioState(!!refreshDevices);
    if (hasEngineTool('surface_list')) {
      await refreshEngineSurfaces().catch(() => {});
    }
    if (state.open) {
      if (state.activeTab === 'plugins') {
        await refreshPluginHealth().catch(() => {});
      }
      updateLatencyHeaderPill();
      renderNav();
      renderBody();
    }
    return data || { settings: clone(state.settings), latency: computeLatency(), devices: state.devices.slice() };
  }

  /* ── Public API ── */
  HX.settings = {
    TABS,
    open,
    close,
    toggle,
    isOpen,
    get,
    set,
    refresh,
    refreshEngineSurfaces,
    getEngineCapabilities,
    setTab,
    computeLatency,
    applyAudio,
    startTestTone,
    stopTestTone,
    isTestToneActive: () => toneActive,
    isAudioRestartNeeded,
    getState: () => ({
      open: state.open,
      activeTab: state.activeTab,
      searchQuery: state.searchQuery,
      settings: clone(state.settings),
      devices: state.devices.slice(),
      engineSurfaces: state.engineSurfaces ? clone(state.engineSurfaces) : null,
      capabilities: getEngineCapabilities(),
      latency: computeLatency(),
      restartRequired: isAudioRestartNeeded(),
    }),
  };
})();
