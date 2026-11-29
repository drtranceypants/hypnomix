/* HypnoMix Studio — DJ Mode (The Entrancer live performance rack)
 * 3-Band DJ Isolator EQ (full kill), 8 live Entrancer macro knobs,
 * Master Trance/Dictator fader, Momentary/Latching Release FX pads, and Web MIDI Learn.
 */
(function () {
  'use strict';
  const HX = window.HX = window.HX || {};

  const PRESETS = {
    trance_drift: { filter_pos: 0.0, washout: 0.0, reverb_mix: 0.25, delay_mix: 0.20, phaser_mix: 0.18, width_mod: 0.28, pump_depth: 0.20, warmth: 0.10, trance: 0.6 },
    intro:        { filter_pos: -0.65, washout: 0.15, reverb_mix: 0.40, delay_mix: 0.15, phaser_mix: 0.08, width_mod: 0.12, pump_depth: 0.0, warmth: 0.05, trance: 0.7 },
    verse:        { filter_pos: -0.05, washout: 0.0, reverb_mix: 0.12, delay_mix: 0.10, phaser_mix: 0.12, width_mod: 0.18, pump_depth: 0.0, warmth: 0.05, trance: 0.45 },
    chorus:       { filter_pos: 0.0, washout: 0.0, reverb_mix: 0.20, delay_mix: 0.22, phaser_mix: 0.10, width_mod: 0.35, pump_depth: 0.25, warmth: 0.18, trance: 0.65 },
    bridge:       { filter_pos: 0.45, washout: 0.35, reverb_mix: 0.50, delay_mix: 0.32, phaser_mix: 0.22, width_mod: 0.30, pump_depth: 0.15, warmth: 0.05, trance: 0.8 },
    outro:        { filter_pos: -0.75, washout: 0.55, reverb_mix: 0.60, delay_mix: 0.30, phaser_mix: 0.15, width_mod: 0.20, pump_depth: 0.0, warmth: 0.10, trance: 0.85 },
  };

  const KNOBS = [
    { id: 'filter_pos', label: 'DJ Filter', min: -1, max: 1, step: 0.01, fmt: v => v === 0 ? 'BYPASS' : (v < 0 ? `LP ${Math.round(-v * 100)}%` : `HP ${Math.round(v * 100)}%`) },
    { id: 'washout',    label: 'Washout',   min: 0,  max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'reverb_mix', label: 'Reverb',    min: 0,  max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'delay_mix',  label: 'Delay',     min: 0,  max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%`, hasDelayOpts: true },
    { id: 'phaser_mix', label: 'Phaser',    min: 0,  max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'width_mod',  label: 'Width',     min: 0,  max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'pump_depth', label: 'Pump 1/4',  min: 0,  max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'warmth',     label: 'Warmth',    min: 0,  max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%` },
  ];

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

  const state = HX.djState = {
    bus: 'master',
    preset: 'trance_drift',
    trance: 0.5,
    iso_low: 1.0, iso_mid: 1.0, iso_high: 1.0,
    kill_low: false, kill_mid: false, kill_high: false,
    filter_pos: 0.0, washout: 0.0, reverb_mix: 0.2, delay_mix: 0.15,
    delay_mode: 'pingpong', delay_div: '3/16',
    phaser_mix: 0.1, width_mod: 0.15, pump_depth: 0.0, warmth: 0.0,
    latch: false,
    activePads: {},
    midiLearn: false,
    learningParam: null,
    midiMap: {}, // "ch:cc" -> paramId
  };

  let syncTimer = null;
  function pushState() {
    clearTimeout(syncTimer);
    syncTimer = setTimeout(() => {
      if (typeof fetch !== 'function') return;
      fetch('/api/daw/entrancer', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          bus: state.bus,
          trance: state.trance,
          iso_low: state.kill_low ? 0.0 : state.iso_low,
          iso_mid: state.kill_mid ? 0.0 : state.iso_mid,
          iso_high: state.kill_high ? 0.0 : state.iso_high,
          filter_pos: state.filter_pos,
          washout: state.washout,
          reverb_mix: state.reverb_mix,
          delay_mix: state.delay_mix,
          delay_mode: state.delay_mode,
          delay_div: state.delay_div,
          phaser_mix: state.phaser_mix,
          width_mod: state.width_mod,
          pump_depth: state.pump_depth,
          warmth: state.warmth,
          active_pads: Object.keys(state.activePads).filter(k => state.activePads[k]),
        }),
      }).catch(() => {});
    }, 30);
  }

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
              render();
              return;
            }
            const param = state.midiMap[key];
            if (!param) return;
            const norm = val / 127;
            if (param === 'filter_pos') state.filter_pos = +(norm * 2 - 1).toFixed(2);
            else if (param === 'trance') state.trance = +norm.toFixed(2);
            else if (param.startsWith('iso_')) state[param] = +(norm * 2).toFixed(2);
            else state[param] = +norm.toFixed(2);
            render();
            pushState();
          };
        }
      };
      bind();
      access.onstatechange = bind;
    }).catch(() => {});
  }

  function render() {
    const root = document.getElementById('viewDj');
    if (!root) return;
    root.innerHTML = `
      <div class="dj-bar">
        <span class="dj-title">The Entrancer · DJ Mode</span>
        <label>Bus:
          <select id="djBus">
            <option value="master"${state.bus === 'master' ? ' selected' : ''}>Master</option>
            <option value="drums"${state.bus === 'drums' ? ' selected' : ''}>Drums Group</option>
            <option value="music"${state.bus === 'music' ? ' selected' : ''}>Music Group</option>
            <option value="vocals"${state.bus === 'vocals' ? ' selected' : ''}>Vocals Group</option>
          </select>
        </label>
        <label>Preset:
          <select id="djPreset">
            ${Object.keys(PRESETS).map(k => `<option value="${k}"${state.preset === k ? ' selected' : ''}>${k.replace('_', ' ')}</option>`).join('')}
          </select>
        </label>
        <button id="djLatch" class="${state.latch ? 'active' : ''}" type="button">Latch Pads</button>
        <button id="djMidi" class="${state.midiLearn ? 'active' : ''}" type="button">${state.midiLearn ? (state.learningParam ? `Twist MIDI CC for ${state.learningParam}…` : 'MIDI Learn: click a knob') : 'MIDI Learn'}</button>
        <button id="djReset" type="button">Reset</button>
      </div>
      <div class="dj-grid">
        <div class="dj-panel">
          <h3>3-Band Isolator EQ</h3>
          <div class="dj-iso">
            ${['low', 'mid', 'high'].map(b => `
              <div class="dj-iso-band">
                <span style="font-size:11px;text-transform:uppercase">${b}</span>
                <input type="range" min="0" max="2" step="0.01" value="${state['iso_' + b]}" data-param="iso_${b}">
                <button class="dj-kill ${state['kill_' + b] ? 'killed' : ''}" data-kill="${b}" type="button">KILL</button>
              </div>
            `).join('')}
          </div>
        </div>
        <div class="dj-panel">
          <h3>Entrancer Performance Macros</h3>
          <div class="dj-knobs">
            ${KNOBS.map(k => `
              <div class="dj-knob ${state.learningParam === k.id ? 'learning' : ''}" data-learn="${k.id}">
                <div class="dj-knob-head"><span>${k.label}</span><span class="dj-knob-val" id="val_${k.id}">${k.fmt(state[k.id])}</span></div>
                <input type="range" min="${k.min}" max="${k.max}" step="${k.step}" value="${state[k.id]}" data-param="${k.id}">
                ${k.hasDelayOpts ? `<div class="dj-knob-sub">
                  ${['pingpong', 'tape', 'dub'].map(m => `<button type="button" class="${state.delay_mode === m ? 'on' : ''}" data-dmode="${m}">${m}</button>`).join('')}
                  ${['1/8', '3/16', '1/4'].map(d => `<button type="button" class="${state.delay_div === d ? 'on' : ''}" data-ddiv="${d}">${d}</button>`).join('')}
                </div>` : ''}
              </div>
            `).join('')}
          </div>
        </div>
        <div class="dj-panel dj-master">
          <h3>Trance Fader</h3>
          <input type="range" min="0" max="1" step="0.01" value="${state.trance}" data-param="trance">
          <span class="dj-knob-val" id="val_trance">${Math.round(state.trance * 100)}%</span>
        </div>
      </div>
      <div class="dj-panel">
        <h3>Release FX Pads (${state.latch ? 'Latch' : 'Hold to Engage'})</h3>
        <div class="dj-pads">
          ${PADS.map(p => `<button class="dj-pad ${state.activePads[p.id] ? 'held' : ''}" data-pad="${p.id}" type="button">${p.label}<small>Key ${p.key}</small></button>`).join('')}
        </div>
      </div>
    `;

    root.querySelector('#djBus').onchange = e => { state.bus = e.target.value; pushState(); };
    root.querySelector('#djPreset').onchange = e => {
      state.preset = e.target.value;
      Object.assign(state, PRESETS[state.preset]);
      render(); pushState();
    };
    root.querySelector('#djLatch').onclick = () => { state.latch = !state.latch; render(); };
    root.querySelector('#djMidi').onclick = () => {
      state.midiLearn = !state.midiLearn;
      state.learningParam = null;
      if (state.midiLearn) initMidi();
      render();
    };
    root.querySelector('#djReset').onclick = () => {
      Object.assign(state, PRESETS.trance_drift, {
        iso_low: 1, iso_mid: 1, iso_high: 1,
        kill_low: false, kill_mid: false, kill_high: false,
        filter_pos: 0, washout: 0, activePads: {},
      });
      render(); pushState();
    };

    root.querySelectorAll('input[data-param]').forEach(el => {
      const id = el.dataset.param;
      el.oninput = () => {
        state[id] = parseFloat(el.value);
        const k = KNOBS.find(x => x.id === id);
        const vEl = root.querySelector('#val_' + id);
        if (vEl) vEl.textContent = k ? k.fmt(state[id]) : `${Math.round(state[id] * 100)}%`;
        pushState();
      };
      el.ondblclick = () => {
        state[id] = id === 'filter_pos' ? 0.0 : (id.startsWith('iso_') ? 1.0 : 0.0);
        render(); pushState();
      };
    });

    root.querySelectorAll('[data-learn]').forEach(el => {
      el.onclick = () => {
        if (!state.midiLearn) return;
        state.learningParam = el.dataset.learn;
        render();
      };
    });

    root.querySelectorAll('[data-kill]').forEach(btn => {
      btn.onclick = () => {
        const k = 'kill_' + btn.dataset.kill;
        state[k] = !state[k];
        render(); pushState();
      };
    });

    root.querySelectorAll('[data-dmode]').forEach(btn => {
      btn.onclick = () => { state.delay_mode = btn.dataset.dmode; render(); pushState(); };
    });
    root.querySelectorAll('[data-ddiv]').forEach(btn => {
      btn.onclick = () => { state.delay_div = btn.dataset.ddiv; render(); pushState(); };
    });

    root.querySelectorAll('[data-pad]').forEach(btn => {
      const id = btn.dataset.pad;
      if (state.latch) {
        btn.onclick = () => { state.activePads[id] = !state.activePads[id]; render(); pushState(); };
      } else {
        const set = on => { state.activePads[id] = on; btn.classList.toggle('held', on); pushState(); };
        btn.onpointerdown = e => { e.preventDefault(); set(true); };
        btn.onpointerup = () => set(false);
        btn.onpointerleave = () => { if (state.activePads[id]) set(false); };
      }
    });
  }

  HX.renderDj = render;
  document.addEventListener('DOMContentLoaded', render);
})();
