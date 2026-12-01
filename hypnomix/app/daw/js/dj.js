/* HypnoMix Studio — DJ Mode (The Entrancer live performance rack)
 * Full-screen performance surface: 3-Band DJ Isolator EQ + Sub Protect,
 * 11 Entrancer Performance Knobs/Faders, 3 Master Faders (Warmth, Dry/Wet, Trance),
 * 8 Momentary/Latching Release FX pads, narrow Arrange/Session peek strip, and Web MIDI Learn on every control.
 */
(function () {
  'use strict';
  const HX = window.HX = window.HX || {};

  const PRESETS = {
    trance_drift: { filter_pos: 0.0, filter_res: 0.25, filter_drift: 0.20, washout: 0.0, reverb_mix: 0.25, reverb_size: 0.70, delay_mix: 0.20, delay_fb: 0.45, phaser_mix: 0.18, width_mod: 0.28, pump_depth: 0.20, warmth: 0.10, mix: 1.0, trance: 0.6 },
    intro:        { filter_pos: -0.65, filter_res: 0.25, filter_drift: 0.15, washout: 0.15, reverb_mix: 0.40, reverb_size: 0.75, delay_mix: 0.15, delay_fb: 0.40, phaser_mix: 0.08, width_mod: 0.12, pump_depth: 0.0, warmth: 0.05, mix: 1.0, trance: 0.7 },
    verse:        { filter_pos: -0.05, filter_res: 0.20, filter_drift: 0.20, washout: 0.0, reverb_mix: 0.12, reverb_size: 0.60, delay_mix: 0.10, delay_fb: 0.35, phaser_mix: 0.12, width_mod: 0.18, pump_depth: 0.0, warmth: 0.05, mix: 1.0, trance: 0.45 },
    chorus:       { filter_pos: 0.0, filter_res: 0.25, filter_drift: 0.15, washout: 0.0, reverb_mix: 0.20, reverb_size: 0.70, delay_mix: 0.22, delay_fb: 0.45, phaser_mix: 0.10, width_mod: 0.35, pump_depth: 0.25, warmth: 0.18, mix: 1.0, trance: 0.65 },
    bridge:       { filter_pos: 0.45, filter_res: 0.35, filter_drift: 0.30, washout: 0.35, reverb_mix: 0.50, reverb_size: 0.85, delay_mix: 0.32, delay_fb: 0.55, phaser_mix: 0.22, width_mod: 0.30, pump_depth: 0.15, warmth: 0.05, mix: 1.0, trance: 0.8 },
    outro:        { filter_pos: -0.75, filter_res: 0.30, filter_drift: 0.25, washout: 0.55, reverb_mix: 0.60, reverb_size: 0.90, delay_mix: 0.30, delay_fb: 0.60, phaser_mix: 0.15, width_mod: 0.20, pump_depth: 0.0, warmth: 0.10, mix: 1.0, trance: 0.85 },
  };

  const KNOBS = [
    { id: 'filter_pos',   label: 'DJ Filter',  min: -1,  max: 1,   step: 0.01, def: 0.0,  fmt: v => v === 0 ? 'BYPASS' : (v < 0 ? `LP ${Math.round(-v * 100)}%` : `HP ${Math.round(v * 100)}%`) },
    { id: 'filter_res',   label: 'Resonance',  min: 0,   max: 0.85, step: 0.01, def: 0.25, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'filter_drift', label: 'LFO Drift',  min: 0,   max: 1,   step: 0.01, def: 0.20, fmt: v => `${Math.round(v * 100)}%`, hasDriftOpts: true },
    { id: 'washout',      label: 'Washout',    min: 0,   max: 1,   step: 0.01, def: 0.0,  fmt: v => `${Math.round(v * 100)}%` },
    { id: 'reverb_mix',   label: 'Reverb Mix', min: 0,   max: 1,   step: 0.01, def: 0.20, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'reverb_size',  label: 'Reverb Size', min: 0.1, max: 1,  step: 0.01, def: 0.70, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'delay_mix',    label: 'Delay Mix',  min: 0,   max: 1,   step: 0.01, def: 0.15, fmt: v => `${Math.round(v * 100)}%`, hasDelayOpts: true },
    { id: 'delay_fb',     label: 'Delay FB',   min: 0,   max: 0.85, step: 0.01, def: 0.45, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'phaser_mix',   label: 'Phaser',     min: 0,   max: 1,   step: 0.01, def: 0.10, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'width_mod',    label: 'Width',      min: 0,   max: 1,   step: 0.01, def: 0.15, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'pump_depth',   label: 'Pump 1/4',   min: 0,   max: 1,   step: 0.01, def: 0.0,  fmt: v => `${Math.round(v * 100)}%` },
  ];

  const MASTER_FADERS = [
    { id: 'warmth', label: 'Warmth',  min: 0, max: 1, step: 0.01, def: 0.0, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'mix',    label: 'Dry/Wet', min: 0, max: 1, step: 0.01, def: 1.0, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'trance', label: 'Trance',  min: 0, max: 1, step: 0.01, def: 0.5, fmt: v => `${Math.round(v * 100)}%` },
  ];

  const ISO_FADERS = [
    { id: 'iso_low',      label: 'Low',     min: 0,  max: 2,   step: 0.01, def: 1.0,   kill: 'low',  fmt: v => `${Math.round(v * 100)}%` },
    { id: 'iso_mid',      label: 'Mid',     min: 0,  max: 2,   step: 0.01, def: 1.0,   kill: 'mid',  fmt: v => `${Math.round(v * 100)}%` },
    { id: 'iso_high',     label: 'High',    min: 0,  max: 2,   step: 0.01, def: 1.0,   kill: 'high', fmt: v => `${Math.round(v * 100)}%` },
    { id: 'keep_lows_hz', label: 'Sub Hz',  min: 60, max: 300, step: 1,    def: 120,   kill: null,   fmt: v => `${Math.round(v)}Hz` },
  ];

  const ALL_PARAMS = [...KNOBS, ...MASTER_FADERS, ...ISO_FADERS];

  const PADS = [
    { id: 'roll_4',    label: 'Roll 1/4',    key: '1' },
    { id: 'roll_8',    label: 'Roll 1/8',    key: '2' },
    { id: 'roll_16',   label: 'Roll 1/16',   key: '3' },
    { id: 'roll_32',   label: 'Roll 1/32',   key: '4' },
    { id: 'brake',     label: 'Vinyl Brake', key: '5' },
    { id: 'backspin',  label: 'Backspin',    key: '6' },
    { id: 'echo_out',  label: 'Echo Out',    key: '7' },
    { id: 'riser',     label: 'Riser',       key: '8' },
  ];

  function loadMidiMap() {
    try { const raw = localStorage.getItem('hx_dj_midimap'); return raw ? JSON.parse(raw) : {}; } catch (e) { return {}; }
  }
  function saveMidiMap() {
    try { localStorage.setItem('hx_dj_midimap', JSON.stringify(state.midiMap)); } catch (e) {}
  }

  const state = HX.djState = {
    bus: 'master',
    preset: 'trance_drift',
    theme: 'studio', // 'studio' | 'club' | 'analog' | 'neon' | 'retro'
    peek: 'arrange', // 'arrange' | 'session' | 'off'
    trance: 0.5,
    mix: 1.0,
    iso_low: 1.0, iso_mid: 1.0, iso_high: 1.0,
    keep_lows_hz: 120,
    keep_lows: true, // the engine's fixed 120 Hz Keep Lows (Lua index 16); keep_lows_hz is the offline isolator's variable crossover
    kill_low: false, kill_mid: false, kill_high: false,
    filter_pos: 0.0, filter_res: 0.25, filter_drift: 0.20, drift_bars: 16,
    washout: 0.0, reverb_mix: 0.2, reverb_size: 0.7,
    delay_mix: 0.15, delay_fb: 0.45, delay_mode: 'pingpong', delay_div: '3/16',
    phaser_mix: 0.1, width_mod: 0.15, pump_depth: 0.0, warmth: 0.0,
    latch: false,
    activePads: {},
    midiLearn: false,
    learningParam: null,
    midiMap: loadMidiMap(), // "ch:cc" -> paramId (persisted in localStorage)
    dropArmed: false,
    connected: false, // true while a real HypnoMix Entrancer plug-in on the bus takes the knobs (see attach)
  };

  function ccFor(paramId) {
    for (const [k, v] of Object.entries(state.midiMap)) {
      if (v === paramId) return 'CC' + k.split(':')[1];
    }
    return null;
  }

  /* ── the engine link: DJ Mode drives the real HypnoMix Entrancer Lua plug-in (hypnomix/ardour/lua/hypnomix_entrancer.lua)
     on the chosen bus. The plug-in is found by name + type in plugin_list_available (its uniqueId is the SHA-1 of the
     script, so it changes with every script edit and is never hard-coded), inserted on the bus when missing, and then
     every knob goes to plugin_set_parameter_by_index_value. One owner: while linked, the engine plug-in holds the live
     values (they are read back from it on attach); /api/daw/entrancer only mirrors them for the offline render.
     The 3-band isolator, its kills, the variable Sub Hz and the Release FX pads are not in the Lua DSP: they stay on
     the app's offline isolator path (POST /api/daw/entrancer with samples) and the UI says so. */
  const ENTRANCER_NAME = 'HypnoMix Entrancer';
  const DELAY_MODES = ['pingpong', 'tape', 'dub'];
  const DELAY_DIVS = ['1/8', '3/16', '1/4'];
  /* djState key → [Lua parameter index, to engine value, from engine value] (the table in neon-studio-lua-dsp-report.md) */
  const ENGINE_MAP = [
    ['trance', 0], ['filter_pos', 1], ['filter_res', 2], ['filter_drift', 3],
    ['drift_bars', 4, (v) => Math.round(v), (v) => Math.round(v)],
    ['reverb_mix', 5], ['reverb_size', 6], ['delay_mix', 7],
    ['delay_mode', 8, (v) => Math.max(0, DELAY_MODES.indexOf(v)), (v) => DELAY_MODES[Math.round(v)] || 'pingpong'],
    ['delay_div', 9, (v) => Math.max(0, DELAY_DIVS.indexOf(v)), (v) => DELAY_DIVS[Math.round(v)] || '3/16'],
    ['delay_fb', 10], ['phaser_mix', 11], ['width_mod', 12], ['pump_depth', 13], ['warmth', 14], ['washout', 15],
    ['keep_lows', 16, (v) => (v ? 1 : 0), (v) => v >= 0.5],
    ['mix', 17],
  ];
  const BUS_NAMES = { master: 'Master', drums: 'Drums Group', music: 'Music Group', vocals: 'Vocals Group' };
  const BUS_MATCH = { drums: /drum|perc|beat|kit/i, music: /music|inst|band|keys|synth|guitar/i, vocals: /vox|vocal|voice/i };
  const link = HX.djEngine = { trackId: null, pluginIndex: null, pluginId: null, uniqueId: null, sent: {}, busy: null, reason: '' };

  const mcpOn = () => !!(HX.mcp && HX.mcp.connected);
  /* the app's real globals: HX.S (store.js: session, ui) and HX.T (transport.js: playing) */
  const sess = () => (HX.S && HX.S.session) || null;
  const tempo = () => (sess() && sess().tempo) || 124;
  /* HX.pos() counts quarter notes: one bar is num × 4/den of them (6/8 → 3) */
  const barBeats = () => { const g = sess() && sess().sig; return g && g[0] && g[1] ? g[0] * (4 / g[1]) : 4; };
  const mcpHas = (n) => mcpOn() && HX.mcp.has(n);
  const toEngine = (key) => { const m = ENGINE_MAP.find((x) => x[0] === key); return m && m[2] ? m[2](state[key]) : +state[key]; };

  /* the track a bus name means: the session's master, or a group track (its bus) whose name says drums / music / vocals */
  function busTrack(bus) {
    const s = sess();
    if (!s) return null;
    if (bus === 'master' || !BUS_MATCH[bus]) return s.master && s.master.real ? s.master : null;   // never the stand-in master before a load
    const all = (HX.allTracks ? HX.allTracks() : []).filter((t) => t && t.real && !t.isMaster && BUS_MATCH[bus].test(t.name || ''));
    /* a group's bus first; a plain bus of that name (made with + Bus, or before groups.js has read the groups) next */
    return all.find((t) => t.isGroup) || all.find((t) => t.kind === 'bus') || null;
  }
  HX.djBusTrack = busTrack;

  function unlink(reason) {
    link.trackId = null; link.pluginIndex = null; link.sent = {};
    link.reason = reason || '';
    link.noBus = false;
    state.connected = false;
  }

  /* find the plug-in, put it on the bus when it is not there yet, read its values back (the engine owns them) */
  async function attach() {
    if (!mcpHas('plugin_list_available') || !mcpHas('plugin_set_parameter_by_index_value')) { unlink('Start the Studio engine to hear DJ Mode'); return false; }
    const t = busTrack(state.bus);
    if (!t) { unlink('No ' + (BUS_NAMES[state.bus] || state.bus) + ' in this session: make a group named ' + state.bus); link.noBus = true; return false; }
    const r = await HX.mcp.call('plugin_list_available', {});
    const p = ((r && r.plugins) || []).find((x) => x.name === ENTRANCER_NAME && String(x.type).toLowerCase() === 'lua');
    if (!p) { unlink('The engine has no ' + ENTRANCER_NAME + ' plug-in: restart Studio so it copies the HypnoMix scripts'); return false; }
    link.pluginId = p.pluginId || ('lua:' + p.uniqueId); link.uniqueId = p.uniqueId;
    const info = await HX.mcp.call('track_get_info', { id: t.id });
    let here = ((info && info.plugins) || []).find((x) => (x.displayName || x.name) === ENTRANCER_NAME || x.name === ENTRANCER_NAME);
    let ix = here ? here.index : null;
    let fresh = false;
    if (ix == null) {
      if (HX.editBlocked && HX.editBlocked()) { unlink(HX.editBlocked()); return false; }
      let a;
      try { a = await HX.mcp.call('plugin_add_by_plugin_id', { id: t.id, pluginId: link.pluginId }); }
      catch (e) { a = await HX.mcp.call('plugin_add_by_unique_id', { id: t.id, uniqueId: p.uniqueId, type: 'lua' }); }
      ix = a && typeof a.pluginIndex === 'number' ? a.pluginIndex : null;
      if (ix == null) {
        const again = await HX.mcp.call('track_get_info', { id: t.id });
        here = ((again && again.plugins) || []).filter((x) => (x.displayName || x.name) === ENTRANCER_NAME).pop();
        ix = here ? here.index : null;
      }
      if (ix == null) { unlink('The engine did not add ' + ENTRANCER_NAME + ' to ' + t.name); return false; }
      fresh = true;
      if (HX.toast) HX.toast('DJ Mode: added ' + ENTRANCER_NAME + ' to ' + t.name, 2600);
      if (HX.liveEngine && HX.liveEngine.readBack) HX.liveEngine.readBack(t.id, 0);   // Device Chain shows it now, not on the next poll
      if (HX.emit) { HX.emit('devices', t.id); HX.emit('session-light'); }
    }
    link.trackId = t.id; link.pluginIndex = ix; link.sent = {}; link.reason = '';
    state.connected = true;
    if (!fresh && mcpHas('plugin_get_description')) {
      /* already on the bus (a saved session, or DJ Mode was open before): its values win, the knobs follow them */
      try {
        const desc = await HX.mcp.call('plugin_get_description', { id: t.id, pluginIndex: ix });
        const byIx = new Map(((desc && desc.parameters) || []).map((q) => [q.index, q.currentValue]));
        ENGINE_MAP.forEach(([key, pi, , from]) => {
          if (!byIx.has(pi) || byIx.get(pi) == null) return;
          const v = +byIx.get(pi);
          state[key] = from ? from(v) : v;
          link.sent[pi] = toEngine(key);   // what the knob now sends: a non-integer float on an enum index is not written back
        });
      } catch (e) {
        /* engine values win: without them the knobs would overwrite the plug-in with DJ Mode's defaults, so no link */
        if (HX.log) HX.log('err', 'DJ Mode read-back · ' + e.message);
        unlink('Could not read ' + ENTRANCER_NAME + ' on ' + t.name + ': ' + (e.message || e));
        return false;
      }
    }
    return true;
  }

  /* send every engine value that differs from what the engine last got (all of them on a fresh link) */
  async function sendEngine() {
    if (!state.connected || link.trackId == null) return;
    for (const [key, pi] of ENGINE_MAP) {
      const v = toEngine(key);
      if (link.sent[pi] !== undefined && Math.abs(link.sent[pi] - v) < 1e-6) continue;
      try {
        await HX.mcp.call('plugin_set_parameter_by_index_value', { id: link.trackId, pluginIndex: link.pluginIndex, parameterIndex: pi, value: v });
        link.sent[pi] = v;
      } catch (e) {
        /* the plug-in moved or went (removed, chain reordered): find it again once, then give up quietly */
        if (HX.log) HX.log('err', 'DJ Mode → ' + ENTRANCER_NAME + ' #' + pi + ' · ' + e.message);
        unlink('Lost ' + ENTRANCER_NAME + ' on the bus');
        render();
        return;
      }
    }
  }

  /* one queue: attach, then the sends, never two at once (a fast knob turn coalesces into the latest values) */
  let _engineQueued = false, lastTry = 0;   // a failed attach is tried again at most every 4 s, not on every knob move
  function syncEngine(reattach) {
    if (reattach) { unlink(''); lastTry = 0; }
    if (link.busy) { _engineQueued = true; return link.busy; }
    link.busy = (async () => {
      try {
        do {
          _engineQueued = false;
          if (!state.connected && Date.now() - lastTry > 4000) {
            lastTry = Date.now();
            const before = link.reason;
            await attach();
            if (state.connected || link.reason !== before) render();
          }
          await sendEngine();
        } while (_engineQueued);
      } catch (e) {
        unlink(e.message || String(e));
        if (HX.log) HX.log('err', 'DJ Mode engine · ' + (e.message || e));
        render();
      } finally { link.busy = null; }
    })();
    return link.busy;
  }
  HX.djSyncEngine = syncEngine;

  let _pushTimer = null;
  function pushState(immediate) {
    const send = () => {
      _pushTimer = null;
      const bpm = tempo();
      syncEngine();
      const payload = {
        /* one owner: 'engine' while the Lua plug-in takes the knobs, so the app's copy is a mirror for the offline render */
        owner: state.connected ? 'engine' : 'app',
        engine_track: state.connected ? link.trackId : null,
        engine_plugin_index: state.connected ? link.pluginIndex : null,
        keep_lows: state.keep_lows,
        bus: state.bus,
        bpm,
        preset: state.preset,
        trance: state.trance,
        mix: state.mix,
        iso_low: state.iso_low,
        iso_mid: state.iso_mid,
        iso_high: state.iso_high,
        keep_lows_hz: state.keep_lows_hz,
        kill_low: state.kill_low,
        kill_mid: state.kill_mid,
        kill_high: state.kill_high,
        filter_pos: state.filter_pos,
        filter_res: state.filter_res,
        filter_drift: state.filter_drift,
        drift_bars: state.drift_bars,
        washout: state.washout,
        reverb_mix: state.reverb_mix,
        reverb_size: state.reverb_size,
        delay_mix: state.delay_mix,
        delay_fb: state.delay_fb,
        delay_mode: state.delay_mode,
        delay_div: state.delay_div,
        phaser_mix: state.phaser_mix,
        width_mod: state.width_mod,
        pump_depth: state.pump_depth,
        warmth: state.warmth,
        drop_armed: state.dropArmed,
      };
      if (!HX.api || !HX.api.post) return;
      /* the app never decides whether the engine is connected (that would fight the link): it only mirrors */
      HX.api.post('/api/daw/entrancer', payload).catch(() => {});
    };
    if (immediate) {
      if (_pushTimer) clearTimeout(_pushTimer);
      send();
    } else {
      if (_pushTimer) clearTimeout(_pushTimer);
      _pushTimer = setTimeout(send, 50);
    }
  }

  /* Drop: Washout (engine index 15) jumps to full now and falls back to 0 on the next downbeat (stopped: back to 0 at once) */
  let _dropTimer = null;
  function cancelDrop() {
    if (_dropTimer) { clearTimeout(_dropTimer); _dropTimer = null; }
    state.dropArmed = false;
  }
  function armDrop() {
    if (_dropTimer) { clearTimeout(_dropTimer); _dropTimer = null; }
    const playing = !!(HX.T && HX.T.playing);
    if (!playing) {
      state.washout = 0;
      state.dropArmed = false;
      render();
      pushState(true);
      return;
    }
    state.washout = 1;
    state.dropArmed = true;
    render();
    pushState(true);
    const bpm = tempo();
    const beatsPerBar = barBeats();
    const pos = typeof HX.pos === 'function' ? HX.pos() : 0;
    let remBeats = beatsPerBar - (pos % beatsPerBar);
    if (remBeats < 0.05) remBeats += beatsPerBar;   // pressed right on a downbeat: the wash gets the next one, not 0 ms
    const ms = Math.max(20, Math.round((remBeats * 60 / bpm) * 1000));
    _dropTimer = setTimeout(() => {
      _dropTimer = null;
      state.washout = 0;
      state.dropArmed = false;
      render();
      pushState(true);
    }, ms);
  }
  HX.djArmDrop = armDrop;

  function initMidi() {
    if (!navigator.requestMIDIAccess) return;
    navigator.requestMIDIAccess().then(access => {
      const bind = () => {
        for (const input of access.inputs.values()) {
          input.onmidimessage = ev => {
            const [status, cc, val] = ev.data;
            if ((status & 0xf0) !== 0xb0) return;
            const key = `${status & 0x0f}:${cc}`;
            if (state.midiLearn && state.learningParam) {
              state.midiMap[key] = state.learningParam;
              state.learningParam = null;
              saveMidiMap();
              render();
              return;
            }
            const param = state.midiMap[key];
            if (!param) return;
            const norm = val / 127;
            if (param.startsWith('pad:')) {
              state.activePads[param.slice(4)] = val >= 64;
            } else {
              const spec = ALL_PARAMS.find(x => x.id === param);
              if (spec) state[param] = +(spec.min + norm * (spec.max - spec.min)).toFixed(spec.step >= 1 ? 0 : 2);
            }
            render();
            pushState();
          };
        }
      };
      bind();
      access.onstatechange = bind;
    }).catch(() => {});
  }

  function setPeek(mode) {
    state.peek = mode;
    const app = document.getElementById('app');
    if (app) app.dataset.djPeek = mode;
    if (HX.arrange) HX.arrange.dirty = true;
    render();
  }

  function render() {
    const root = document.getElementById('viewDj');
    if (!root) return;
    root.dataset.djTheme = state.theme;
    const app = document.getElementById('app');
    if (app && !app.dataset.djPeek) app.dataset.djPeek = state.peek;
    const h = HX.h;
    const opt = (v, label, cur) => h('option', { value: v, selected: cur === v }, label);
    const cls = (...c) => c.filter(Boolean).join(' ') || null;
    const range = (min, max, step, value, param) => h('input', { type: 'range', min, max, step, value, 'data-param': param });
    const ccBadge = id => {
      const c = ccFor(id);
      if (!c) return null;
      const busName = { master: 'Master', drums: 'Drums', music: 'Music', vocals: 'Vocals' }[state.bus] || 'Master';
      const spec = ALL_PARAMS.find(x => x.id === id);
      const pName = spec ? spec.label : id.replace(/^pad:/, '');
      return h('span.dj-cc', { title: `${c} → ${busName} · ${pName}` }, `${c} · ${busName}: ${pName}`);
    };
    const midiLabel = state.midiLearn
      ? (state.learningParam ? `Twist MIDI CC for ${state.learningParam}…` : 'MIDI Learn: click any fader/knob/pad')
      : 'MIDI Learn';
    const mappedCount = Object.keys(state.midiMap).length;

    root.replaceChildren(
      h('div.dj-bar', null,
        h('span.dj-title', null, 'DJ Mode'),
        state.connected
          ? h('span.dj-live-badge', { 'data-info': 'The 11 Performance Macros, the 3 Master Faders, Drift bars, Delay mode/division, Keep Lows and Drop drive the HypnoMix Entrancer plug-in on ' + (BUS_NAMES[state.bus] || state.bus) + '. The Isolator, its kills, Sub Hz and the Release FX pads are not in the plug-in yet' }, 'Engine: Entrancer on ' + (BUS_NAMES[state.bus] || state.bus))
          : h('span.dj-preview-badge', { 'data-info': 'Preview only: ' + (link.reason || 'the Studio engine is not running') + '. The knobs do not change the sound until the HypnoMix Entrancer plug-in is on the bus' }, 'Preview only: ' + (link.reason ? 'not connected' : 'engine not running')),
        h('div.dj-peek-seg', { role: 'group', 'aria-label': 'Top strip view' },
          ['arrange', 'session', 'off'].map(m => h('button', {
            type: 'button',
            class: cls(state.peek === m && 'active'),
            'data-peek': m,
          }, m === 'off' ? 'Hide Strip' : m[0].toUpperCase() + m.slice(1)))),
        h('label', null, 'Bus: ', h('select#djBus', null,
          opt('master', 'Master', state.bus), opt('drums', 'Drums Group', state.bus),
          opt('music', 'Music Group', state.bus), opt('vocals', 'Vocals Group', state.bus))),
        h('label', null, 'Preset: ', h('select#djPreset', null,
          Object.keys(PRESETS).map(k => opt(k, k.replace('_', ' '), state.preset)))),
        h('label', null, 'Gear Theme: ', h('select#djTheme', null,
          opt('analog', 'Classic Analog', state.theme), opt('retro', 'Retro Console', state.theme),
          opt('club', 'Modern Club', state.theme), opt('neon', 'Neon Rack', state.theme),
          opt('studio', 'System Default', state.theme))),
        h('button#djLatch', { class: cls(state.latch && 'active'), type: 'button' }, 'Latch Pads'),
        h('button#djChain', { class: cls(app && !app.classList.contains('bottom-min') && 'active'), type: 'button', title: 'Show or hide the skinny Device Chain bar below DJ Mode' }, 'Device Chain'),
        h('button#djMidi', { class: cls(state.midiLearn && 'active'), type: 'button' }, midiLabel),
        mappedCount ? h('button#djClearMidi', { type: 'button' }, `Clear MIDI (${mappedCount})`) : null,
        h('button#djReset', { type: 'button' }, 'Reset')),

      h('div.dj-grid', null,
        h('div.dj-panel', null,
          h('h3', { 'data-info': 'Isolator, kills and Sub Hz are not in the HypnoMix Entrancer engine plug-in: they shape the offline render (Bounce) only, not what you hear live' }, '3-Band Isolator & Sub', h('span.dj-hint', null, 'offline only')),
          h('div.dj-fader-bank', null, ISO_FADERS.map(f =>
            h('div', { class: cls('dj-fader-col', state.learningParam === f.id && 'learning'), 'data-learn': f.id },
              h('span.dj-fader-lbl', null, f.label),
              ccBadge(f.id),
              range(f.min, f.max, f.step, state[f.id], f.id),
              h('span.dj-knob-val', { id: 'val_' + f.id }, f.fmt(state[f.id])),
              f.kill ? h('button', { class: cls('dj-kill', state['kill_' + f.kill] && 'killed'), 'data-kill': f.kill, type: 'button' }, 'KILL') : null)))),

        h('div.dj-panel', null,
          h('h3', { 'data-info': state.connected ? 'These drive the HypnoMix Entrancer plug-in on the bus' : 'These drive the HypnoMix Entrancer plug-in once it is on the bus' }, h('span', null, 'Performance Macros (11)'), h('span.dj-hint', null, 'Double-click any control to reset')),
          h('div.dj-knobs', null, KNOBS.map(k => {
            const norm = (state[k.id] - k.min) / (k.max - k.min);
            return h('div', { class: cls('dj-knob', k.hasDelayOpts && 'wide', state.learningParam === k.id && 'learning'), 'data-learn': k.id },
              h('div.dj-knob-head', null,
                h('span', null, k.label),
                ccBadge(k.id),
                h('span.dj-knob-val', { id: 'val_' + k.id }, k.fmt(state[k.id]))),
              h('div.dj-rotary', { 'data-rotary': k.id, style: { '--norm': String(norm.toFixed(3)) }, title: 'Drag up/down to turn · Double-click to reset' }),
              k.id === 'washout' ? h('div.dj-knob-sub', null,
                h('button#djDrop', { type: 'button', class: cls(state.dropArmed && 'on'), 'data-action': 'drop', title: 'Return Washout to 0 on the next downbeat' }, state.dropArmed ? 'Drop Armed…' : 'Drop')) : null,
              k.hasDriftOpts ? h('div.dj-knob-sub', null,
                [4, 8, 16, 32].map(b => h('button', { type: 'button', class: cls(state.drift_bars === b && 'on'), 'data-dbars': String(b) }, `${b}b`))) : null,
              k.hasDelayOpts ? h('div.dj-knob-sub', null,
                ['pingpong', 'tape', 'dub'].map(m => h('button', { type: 'button', class: cls(state.delay_mode === m && 'on'), 'data-dmode': m }, m)),
                ['1/8', '3/16', '1/4'].map(d => h('button', { type: 'button', class: cls(state.delay_div === d && 'on'), 'data-ddiv': d }, d))) : null);
          }))),

        h('div.dj-panel', null,
          h('h3', { 'data-info': 'Warmth, Dry/Wet, Trance and Keep Lows drive the HypnoMix Entrancer plug-in' }, 'Master Faders',
            h('button#djKeepLows', { type: 'button', class: cls('dj-keeplows', state.keep_lows && 'on'), 'aria-pressed': String(!!state.keep_lows), 'data-info': 'Keep Lows: the engine plug-in keeps everything under 120 Hz dry (fixed crossover). Sub Hz in the Isolator only moves the offline render' }, 'Keep Lows')),
          h('div.dj-master-bank', null, MASTER_FADERS.map(f =>
            h('div', { class: cls('dj-fader-col', state.learningParam === f.id && 'learning'), 'data-learn': f.id },
              h('span.dj-fader-lbl', null, f.label),
              ccBadge(f.id),
              range(f.min, f.max, f.step, state[f.id], f.id),
              h('span.dj-knob-val', { id: 'val_' + f.id }, f.fmt(state[f.id]))))))),

      h('div.dj-panel', null,
        h('h3', { 'data-info': 'The Release FX pads are not in the HypnoMix Entrancer engine plug-in yet: they do not change the live sound' }, h('span', null, `Release FX Pads (${state.latch ? 'Latch' : 'Hold to Engage'})`, ' ', h('span.dj-hint', null, '· not in the engine yet')),
          h('button#djFill.dj-keeplows', { type: 'button', 'data-info': 'Fill Now: fire a HypnoMix Turnaround fill on the next beat (needs Turnaround on this bus; add it from Browser → HypnoMix)' }, 'Turnaround Fill')),
        h('div.dj-pads', null, PADS.map(p =>
          h('button', { class: cls('dj-pad', state.activePads[p.id] && 'held', state.learningParam === 'pad:' + p.id && 'learning'), 'data-pad': p.id, 'data-learn': 'pad:' + p.id, type: 'button' },
            p.label, ccBadge('pad:' + p.id), h('small', null, `Key ${p.key}`))))));

    root.querySelectorAll('[data-peek]').forEach(btn => {
      btn.onclick = () => setPeek(btn.dataset.peek);
    });
    const dropBtn = root.querySelector('#djDrop');
    if (dropBtn) dropBtn.onclick = () => armDrop();
    root.querySelector('#djBus').onchange = e => { state.bus = e.target.value; render(); syncEngine(true).then(() => { render(); pushState(true); }); };
    root.querySelector('#djFill').onclick = async e => {
      e.stopPropagation();
      const t = busTrack(state.bus);
      if (!t || !mcpOn() || !HX.turnaround) return HX.toast && HX.toast('Turnaround Fill needs the Studio engine and a bus', 3200);
      try { if (!(await HX.turnaround.fillNow(t))) HX.toast && HX.toast('No HypnoMix Turnaround on ' + t.name + ': add it from Browser → HypnoMix', 3600); }
      catch (err) { HX.toast && HX.toast('Fill not sent: ' + err.message, 3600); }
    };
    root.querySelector('#djKeepLows').onclick = e => { e.stopPropagation(); state.keep_lows = !state.keep_lows; render(); pushState(); };
    root.querySelector('#djPreset').onchange = e => {
      cancelDrop();
      state.preset = e.target.value;
      Object.assign(state, PRESETS[state.preset]);
      render(); pushState();
    };
    root.querySelector('#djTheme').onchange = e => {
      state.theme = e.target.value;
      root.dataset.djTheme = state.theme;
      if (HX.prefs) HX.prefs.set('djTheme', state.theme);
    };
    root.querySelector('#djLatch').onclick = () => { state.latch = !state.latch; render(); };
    root.querySelector('#djChain').onclick = () => { if (HX.toggleBottom) HX.toggleBottom(); render(); };
    root.querySelector('#djMidi').onclick = () => {
      state.midiLearn = !state.midiLearn;
      state.learningParam = null;
      if (state.midiLearn) initMidi();
      render();
    };
    const clearBtn = root.querySelector('#djClearMidi');
    if (clearBtn) clearBtn.onclick = () => { state.midiMap = {}; state.learningParam = null; saveMidiMap(); render(); };
    root.querySelector('#djReset').onclick = () => {
      cancelDrop();
      Object.assign(state, PRESETS.trance_drift, {
        preset: 'trance_drift',
        iso_low: 1, iso_mid: 1, iso_high: 1, keep_lows_hz: 120, keep_lows: true,
        kill_low: false, kill_mid: false, kill_high: false,
        delay_mode: 'pingpong', delay_div: '3/16', drift_bars: 16,
        activePads: {},
      });
      render(); pushState();
    };

    root.querySelectorAll('input[data-param]').forEach(el => {
      const id = el.dataset.param;
      const spec = ALL_PARAMS.find(x => x.id === id);
      el.oninput = () => {
        state[id] = parseFloat(el.value);
        const vEl = root.querySelector('#val_' + id);
        if (vEl) vEl.textContent = spec ? spec.fmt(state[id]) : `${Math.round(state[id] * 100)}%`;
        const rot = root.querySelector(`[data-rotary="${id}"]`);
        if (rot && spec) rot.style.setProperty('--norm', ((state[id] - spec.min) / (spec.max - spec.min)).toFixed(3));
        if (HX.recordAutomationPoint) HX.recordAutomationPoint(id, state[id]);
        pushState();
      };
      el.ondblclick = () => {
        state[id] = spec ? spec.def : 0.0;
        render(); pushState();
      };
    });

    root.querySelectorAll('[data-rotary]').forEach(rot => {
      const id = rot.dataset.rotary;
      const spec = ALL_PARAMS.find(x => x.id === id);
      if (!spec) return;
      rot.onpointerdown = e => {
        if (state.midiLearn) return;
        e.preventDefault();
        const startY = e.clientY;
        const startV = state[id];
        const span = spec.max - spec.min;
        const move = ev => {
          const dv = ((startY - ev.clientY) / 140) * span;
          const nv = Math.max(spec.min, Math.min(spec.max, +(startV + dv).toFixed(spec.step >= 1 ? 0 : 2)));
          state[id] = nv;
          rot.style.setProperty('--norm', ((nv - spec.min) / span).toFixed(3));
          const vEl = root.querySelector('#val_' + id);
          if (vEl) vEl.textContent = spec.fmt(nv);
          const inp = root.querySelector(`input[data-param="${id}"]`);
          if (inp) inp.value = String(nv);
          if (HX.recordAutomationPoint) HX.recordAutomationPoint(id, nv);
          pushState();
        };
        const up = () => { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); };
        window.addEventListener('pointermove', move);
        window.addEventListener('pointerup', up);
      };
      rot.ondblclick = () => { state[id] = spec.def; render(); pushState(); };
    });

    root.querySelectorAll('[data-learn]').forEach(el => {
      el.onclick = e => {
        if (!state.midiLearn) return;
        e.stopPropagation();
        state.learningParam = el.dataset.learn;
        render();
      };
    });

    root.querySelectorAll('[data-kill]').forEach(btn => {
      btn.onclick = e => {
        e.stopPropagation();
        const k = 'kill_' + btn.dataset.kill;
        state[k] = !state[k];
        render(); pushState();
      };
    });

    root.querySelectorAll('[data-dmode]').forEach(btn => {
      btn.onclick = e => { e.stopPropagation(); state.delay_mode = btn.dataset.dmode; render(); pushState(); };
    });
    root.querySelectorAll('[data-ddiv]').forEach(btn => {
      btn.onclick = e => { e.stopPropagation(); state.delay_div = btn.dataset.ddiv; render(); pushState(); };
    });
    root.querySelectorAll('[data-dbars]').forEach(btn => {
      btn.onclick = e => { e.stopPropagation(); state.drift_bars = parseInt(btn.dataset.dbars, 10); render(); pushState(); };
    });

    root.querySelectorAll('[data-pad]').forEach(btn => {
      const id = btn.dataset.pad;
      if (state.latch) {
        btn.onclick = e => {
          if (state.midiLearn) return;
          e.stopPropagation();
          state.activePads[id] = !state.activePads[id];
          render(); pushState();
        };
      } else {
        const set = on => { state.activePads[id] = on; btn.classList.toggle('held', on); pushState(); };
        btn.onpointerdown = e => {
          if (state.midiLearn) return;
          e.preventDefault();
          try { if (btn.setPointerCapture) btn.setPointerCapture(e.pointerId); } catch (_) {}
          set(true);
        };
        btn.onpointerup = () => { if (!state.midiLearn) set(false); };
        btn.onpointercancel = () => { if (!state.midiLearn) set(false); };
        btn.onlostpointercapture = () => { if (!state.midiLearn && state.activePads[id]) set(false); };
        btn.onpointerleave = () => { if (!state.midiLearn && state.activePads[id]) set(false); };
      }
    });
  }

  HX.renderDj = render;
  document.addEventListener('DOMContentLoaded', render);
  /* "on enable": opening DJ Mode links the bus (adding the plug-in when it is missing); a new session or engine re-links */
  const inDj = () => !!(HX.S && HX.S.ui && HX.S.ui.view === 'dj');
  if (HX.on) {
    HX.on('view', (v) => { if (v === 'dj') syncEngine(true).then(() => { render(); pushState(true); }); });
    /* 'session' also comes with refreshes: re-link only when the linked bus is gone or the bus name now means another track */
    HX.on('session', () => {
      if (!inDj()) { if (state.connected) unlink(''); return; }
      const t = busTrack(state.bus);
      if (state.connected && t && t.id === link.trackId) return;
      syncEngine(true).then(() => { render(); pushState(true); });
    });
    /* groups.js marks group buses a moment after a load ('session-light'): try the link again then */
    HX.on('session-light', () => {
      /* only after a "no such bus" miss: any other failure keeps the 4 s retry limit ('session-light' comes often) */
      if (!inDj() || state.connected || link.busy || state.bus === 'master' || !link.noBus || !busTrack(state.bus)) return;
      syncEngine(true).then(() => { render(); pushState(true); });
    });
    /* the engine stopped or went away: the badge and the server's owner go back to the app at once */
    HX.on('live', () => {
      if (mcpOn() || !state.connected) return;
      unlink('Start the Studio engine to hear DJ Mode');
      render(); pushState(true);
    });
  }
})();
