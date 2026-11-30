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
    connected: false, // true only once a real HypnoMix Entrancer plug-in processes the bus (engine update pending)
  };

  function ccFor(paramId) {
    for (const [k, v] of Object.entries(state.midiMap)) {
      if (v === paramId) return 'CC' + k.split(':')[1];
    }
    return null;
  }

  let _pushTimer = null;
  function pushState(immediate) {
    const send = () => {
      _pushTimer = null;
      if (!HX.api || !HX.api.post) return;
      const bpm = (HX.state && HX.state.session && HX.state.session.tempo) || 124;
      const payload = {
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
      HX.api.post('/api/daw/entrancer', payload).then((r) => {
        if (r && r.connected !== undefined) state.connected = !!r.connected;
      }).catch(() => {});
    };
    if (immediate) {
      if (_pushTimer) clearTimeout(_pushTimer);
      send();
    } else {
      if (_pushTimer) clearTimeout(_pushTimer);
      _pushTimer = setTimeout(send, 50);
    }
  }

  let _dropTimer = null;
  function armDrop() {
    if (_dropTimer) { clearTimeout(_dropTimer); _dropTimer = null; }
    const playing = !!(HX.state && HX.state.transport && HX.state.transport.playing);
    if (!playing) {
      state.washout = 0;
      state.dropArmed = false;
      render();
      pushState(true);
      return;
    }
    state.dropArmed = true;
    render();
    pushState(true);
    const bpm = (HX.state && HX.state.session && HX.state.session.tempo) || 124;
    const beatsPerBar = (HX.state && HX.state.session && HX.state.session.meter && HX.state.session.meter[0]) || 4;
    const pos = typeof HX.pos === 'function' ? HX.pos() : 0;
    const remBeats = beatsPerBar - (pos % beatsPerBar);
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
          ? h('span.dj-live-badge', { 'data-info': 'DJ Mode drives the HypnoMix Entrancer plug-in on this bus' }, 'Audio engine connected')
          : h('span.dj-preview-badge', { 'data-info': 'DJ Mode UI preview: the HypnoMix Entrancer plug-in is not in the Studio engine yet, so the knobs do not change the sound' }, 'Preview only: audio not connected yet'),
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
          h('h3', null, '3-Band Isolator & Sub'),
          h('div.dj-fader-bank', null, ISO_FADERS.map(f =>
            h('div', { class: cls('dj-fader-col', state.learningParam === f.id && 'learning'), 'data-learn': f.id },
              h('span.dj-fader-lbl', null, f.label),
              ccBadge(f.id),
              range(f.min, f.max, f.step, state[f.id], f.id),
              h('span.dj-knob-val', { id: 'val_' + f.id }, f.fmt(state[f.id])),
              f.kill ? h('button', { class: cls('dj-kill', state['kill_' + f.kill] && 'killed'), 'data-kill': f.kill, type: 'button' }, 'KILL') : null)))),

        h('div.dj-panel', null,
          h('h3', null, h('span', null, 'Performance Macros (11)'), h('span.dj-hint', null, 'Double-click any control to reset')),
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
          h('h3', null, 'Master Faders'),
          h('div.dj-master-bank', null, MASTER_FADERS.map(f =>
            h('div', { class: cls('dj-fader-col', state.learningParam === f.id && 'learning'), 'data-learn': f.id },
              h('span.dj-fader-lbl', null, f.label),
              ccBadge(f.id),
              range(f.min, f.max, f.step, state[f.id], f.id),
              h('span.dj-knob-val', { id: 'val_' + f.id }, f.fmt(state[f.id]))))))),

      h('div.dj-panel', null,
        h('h3', null, `Release FX Pads (${state.latch ? 'Latch' : 'Hold to Engage'})`),
        h('div.dj-pads', null, PADS.map(p =>
          h('button', { class: cls('dj-pad', state.activePads[p.id] && 'held', state.learningParam === 'pad:' + p.id && 'learning'), 'data-pad': p.id, 'data-learn': 'pad:' + p.id, type: 'button' },
            p.label, ccBadge('pad:' + p.id), h('small', null, `Key ${p.key}`))))));

    root.querySelectorAll('[data-peek]').forEach(btn => {
      btn.onclick = () => setPeek(btn.dataset.peek);
    });
    const dropBtn = root.querySelector('#djDrop');
    if (dropBtn) dropBtn.onclick = () => armDrop();
    root.querySelector('#djBus').onchange = e => { state.bus = e.target.value; pushState(); };
    root.querySelector('#djPreset').onchange = e => {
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
      Object.assign(state, PRESETS.trance_drift, {
        preset: 'trance_drift',
        iso_low: 1, iso_mid: 1, iso_high: 1, keep_lows_hz: 120,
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
})();
