/* HypnoMix Studio · Clean-Room Eurorack Modular Rack UI (window.HX.modularRack)
   10 Eurorack modules in a 2-row walnut & brushed-aluminum case, CNC knurled knobs,
   color-coded 3.5mm patch jacks, 22-node Verlet cable overlay, 50-step undo/redo,
   P31 phosphor CRT monitor (Split / Scope / FFT / VU), and playable 2-octave mini-keyboard.
   Strict CSP safe: builds every DOM and SVG node with createElement / createElementNS and addEventListener. */
(function () {
  'use strict';

  const HX = (window.HX = window.HX || {});

  const MODULE_ORDER = ['seq', 'vco', 'lfo', 'adsr', 'vcf', 'drums', 'delay', 'reverb', 'mixer', 'crt'];
  const NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  const DEFAULT_SIGNAL_COLORS = { audio: '#f5a623', cv: '#38bdf8', gate: '#4ade80' };
  const KEYBOARD_MIN_MIDI = 48; // C3
  const KEYBOARD_MAX_MIDI = 72; // C5
  const QWERTY_NOTE_OFFSETS = {
    KeyA: 0, KeyW: 1, KeyS: 2, KeyE: 3, KeyD: 4, KeyF: 5,
    KeyT: 6, KeyG: 7, KeyY: 8, KeyH: 9, KeyU: 10, KeyJ: 11, KeyK: 12,
  };

  /* ── Safe DOM & SVG builders (CSP compliant) ── */
  function el(sel, attrs, ...kids) {
    const m = String(sel || 'div').match(/^([a-z0-9-]+)?((?:[.#][\w-]+)*)$/i);
    const node = document.createElement((m && m[1]) || 'div');
    if (m && m[2]) {
      m[2].replace(/([.#])([\w-]+)/g, (_, kind, name) => {
        if (kind === '.') node.classList.add(name);
        else node.id = name;
      });
    }
    if (attrs) {
      for (const k in attrs) {
        const v = attrs[k];
        if (v == null || v === false || k === 'html') continue;
        if (k === 'style' && typeof v === 'object') {
          for (const sk in v) {
            if (v[sk] == null) continue;
            if (sk.startsWith('--')) node.style.setProperty(sk, String(v[sk]));
            else node.style[sk] = String(v[sk]);
          }
        } else if (k.startsWith('on') && typeof v === 'function') {
          node.addEventListener(k.slice(2).toLowerCase(), v);
        } else if (k === 'text') {
          node.textContent = String(v);
        } else if (k === 'className' || k === 'class') {
          String(v).split(/\s+/).filter(Boolean).forEach((c) => node.classList.add(c));
        } else if (k === 'value') {
          node.value = String(v);
          node.setAttribute('value', String(v));
        } else if (k === 'disabled') {
          node.disabled = !!v;
        } else if (k === 'checked') {
          node.checked = !!v;
        } else if (k === 'hidden') {
          node.hidden = !!v;
          if (v) node.setAttribute('hidden', '');
          else if (typeof node.removeAttribute === 'function') node.removeAttribute('hidden');
        } else {
          node.setAttribute(k, v === true ? '' : String(v));
        }
      }
    }
    for (const k of kids.flat()) {
      if (k != null && k !== false) {
        node.append(k.nodeType ? k : document.createTextNode(String(k)));
      }
    }
    return node;
  }

  function svgEl(tag, attrs, ...kids) {
    const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
    if (attrs) {
      for (const k in attrs) {
        const v = attrs[k];
        if (v != null && v !== false) node.setAttribute(k, String(v));
      }
    }
    for (const k of kids.flat()) {
      if (k != null && k !== false) node.append(k);
    }
    return node;
  }

  function clamp(v, min, max) {
    const n = Number(v);
    if (!Number.isFinite(n)) return min;
    return n < min ? min : n > max ? max : n;
  }

  function deepClone(obj) {
    if (obj == null) return obj;
    try { return JSON.parse(JSON.stringify(obj)); } catch (_) { return obj; }
  }

  function midiToName(midi) {
    const m = clamp(Math.round(midi), 0, 127);
    const name = NOTE_NAMES[m % 12];
    const oct = Math.floor(m / 12) - 1;
    return name + oct;
  }

  /* ── Canonical 10-Module Eurorack Specification (merged dynamically with modularAudio.MODULES) ── */
  const FALLBACK_MODULES = {
    seq: {
      id: 'seq',
      code: 'SEQ-16',
      title: 'Step Sequencer',
      finish: 'dark',
      knobFinish: 'dark',
      params: [
        { id: 'bpm', label: 'Tempo', min: 40, max: 240, step: 1, def: 120, unit: 'BPM' },
        { id: 'swing', label: 'Swing', min: 0, max: 75, step: 1, def: 0, unit: '%' },
        { id: 'gateLen', label: 'Gate', min: 10, max: 95, step: 1, def: 65, unit: '%' },
        { id: 'octave', label: 'Octave', min: -2, max: 2, step: 1, def: 0, unit: 'oct' },
      ],
      switches: [],
      jacks: [
        { id: 'clockIn', label: 'CLK', dir: 'in', sig: 'gate' },
        { id: 'resetIn', label: 'RST', dir: 'in', sig: 'gate' },
        { id: 'clockOut', label: 'CLK', dir: 'out', sig: 'gate' },
        { id: 'gateOut', label: 'GATE', dir: 'out', sig: 'gate' },
        { id: 'pitchOut', label: 'V/OCT', dir: 'out', sig: 'cv' },
        { id: 'accentOut', label: 'ACC', dir: 'out', sig: 'cv' },
      ],
    },
    vco: {
      id: 'vco',
      code: 'VCO-2',
      title: 'Analog VCO',
      finish: 'dark',
      knobFinish: 'dark',
      params: [
        { id: 'coarse', label: 'Coarse', min: -24, max: 24, step: 1, def: 0, unit: 'st' },
        { id: 'fine', label: 'Fine', min: -100, max: 100, step: 1, def: 0, unit: 'ct' },
        { id: 'pw', label: 'PW', min: 5, max: 95, step: 1, def: 50, unit: '%' },
        { id: 'sub', label: 'Sub', min: 0, max: 100, step: 1, def: 35, unit: '%' },
        { id: 'detune', label: 'Detune', min: 0, max: 100, step: 1, def: 15, unit: '%' },
        { id: 'fmAmt', label: 'FM', min: 0, max: 100, step: 1, def: 0, unit: '%' },
      ],
      switches: [
        { id: 'waveform', label: 'Wave', options: ['saw', 'square', 'tri', 'sine'], def: 'saw' },
      ],
      jacks: [
        { id: 'voctIn', label: 'V/OCT', dir: 'in', sig: 'cv' },
        { id: 'fmIn', label: 'FM', dir: 'in', sig: 'cv' },
        { id: 'pwmIn', label: 'PWM', dir: 'in', sig: 'cv' },
        { id: 'syncIn', label: 'SYNC', dir: 'in', sig: 'gate' },
        { id: 'out', label: 'OUT', dir: 'out', sig: 'audio' },
        { id: 'subOut', label: 'SUB', dir: 'out', sig: 'audio' },
      ],
    },
    lfo: {
      id: 'lfo',
      code: 'LFO-1',
      title: 'Multi LFO',
      finish: 'silver',
      knobFinish: 'silver',
      params: [
        { id: 'rate', label: 'Rate', min: 0.05, max: 30, step: 0.01, def: 2.2, unit: 'Hz', scale: 'log' },
        { id: 'depth', label: 'Depth', min: 0, max: 100, step: 1, def: 65, unit: '%' },
        { id: 'phase', label: 'Phase', min: 0, max: 360, step: 1, def: 0, unit: '°' },
      ],
      switches: [
        { id: 'shape', label: 'Shape', options: ['sine', 'tri', 'saw', 'square', 'sh'], def: 'sine' },
      ],
      jacks: [
        { id: 'rateIn', label: 'RATE', dir: 'in', sig: 'cv' },
        { id: 'resetIn', label: 'RST', dir: 'in', sig: 'gate' },
        { id: 'out', label: 'OUT', dir: 'out', sig: 'cv' },
        { id: 'invOut', label: 'INV', dir: 'out', sig: 'cv' },
      ],
    },
    adsr: {
      id: 'adsr',
      code: 'ENV-1',
      title: 'ADSR Envelope',
      finish: 'dark',
      knobFinish: 'dark',
      params: [
        { id: 'attack', label: 'Attack', min: 0.002, max: 4.0, step: 0.001, def: 0.015, unit: 's', scale: 'log' },
        { id: 'decay', label: 'Decay', min: 0.005, max: 5.0, step: 0.001, def: 0.32, unit: 's', scale: 'log' },
        { id: 'sustain', label: 'Sustain', min: 0, max: 100, step: 1, def: 65, unit: '%' },
        { id: 'release', label: 'Release', min: 0.005, max: 6.0, step: 0.001, def: 0.45, unit: 's', scale: 'log' },
      ],
      switches: [],
      jacks: [
        { id: 'gateIn', label: 'GATE', dir: 'in', sig: 'gate' },
        { id: 'retrigIn', label: 'RTRG', dir: 'in', sig: 'gate' },
        { id: 'out', label: 'ENV', dir: 'out', sig: 'cv' },
        { id: 'invOut', label: 'INV', dir: 'out', sig: 'cv' },
      ],
    },
    vcf: {
      id: 'vcf',
      code: 'VCF-24',
      title: '24/12dB Filter',
      finish: 'silver',
      knobFinish: 'silver',
      params: [
        { id: 'cutoff', label: 'Cutoff', min: 20, max: 18000, step: 1, def: 1800, unit: 'Hz', scale: 'log' },
        { id: 'resonance', label: 'Res', min: 0, max: 100, step: 1, def: 32, unit: '%' },
        { id: 'drive', label: 'Drive', min: 0, max: 100, step: 1, def: 15, unit: '%' },
        { id: 'envAmt', label: 'Env', min: -100, max: 100, step: 1, def: 35, unit: '%' },
      ],
      switches: [
        { id: 'slope', label: 'Slope', options: ['24dB', '12dB'], def: '24dB' },
        { id: 'mode', label: 'Mode', options: ['LP', 'HP', 'BP'], def: 'LP' },
      ],
      jacks: [
        { id: 'in', label: 'IN', dir: 'in', sig: 'audio' },
        { id: 'cutoffIn', label: 'CUT', dir: 'in', sig: 'cv' },
        { id: 'resIn', label: 'RES', dir: 'in', sig: 'cv' },
        { id: 'out', label: 'OUT', dir: 'out', sig: 'audio' },
      ],
    },
    drums: {
      id: 'drums',
      code: 'DRM-3',
      title: 'Analog Drums',
      finish: 'dark',
      knobFinish: 'dark',
      params: [
        { id: 'kickPitch', label: 'K Pitch', min: 35, max: 110, step: 1, def: 52, unit: 'Hz' },
        { id: 'kickDecay', label: 'K Decay', min: 0.05, max: 1.5, step: 0.01, def: 0.4, unit: 's' },
        { id: 'snareTone', label: 'S Tone', min: 100, max: 400, step: 1, def: 185, unit: 'Hz' },
        { id: 'snareSnappy', label: 'S Snap', min: 0, max: 100, step: 1, def: 60, unit: '%' },
        { id: 'hatDecay', label: 'H Decay', min: 0.02, max: 0.6, step: 0.01, def: 0.12, unit: 's' },
        { id: 'level', label: 'Level', min: 0, max: 100, step: 1, def: 80, unit: '%' },
      ],
      switches: [],
      jacks: [
        { id: 'kickTrigIn', label: 'KICK', dir: 'in', sig: 'gate' },
        { id: 'snareTrigIn', label: 'SNR', dir: 'in', sig: 'gate' },
        { id: 'hatTrigIn', label: 'HAT', dir: 'in', sig: 'gate' },
        { id: 'out', label: 'OUT', dir: 'out', sig: 'audio' },
      ],
    },
    delay: {
      id: 'delay',
      code: 'DLY-2',
      title: 'Stereo Delay',
      finish: 'silver',
      knobFinish: 'silver',
      params: [
        { id: 'time', label: 'Time', min: 10, max: 1200, step: 1, def: 320, unit: 'ms', scale: 'log' },
        { id: 'feedback', label: 'Fdbk', min: 0, max: 95, step: 1, def: 42, unit: '%' },
        { id: 'tone', label: 'Tone', min: 200, max: 14000, step: 10, def: 4800, unit: 'Hz', scale: 'log' },
        { id: 'mod', label: 'Mod', min: 0, max: 100, step: 1, def: 20, unit: '%' },
        { id: 'mix', label: 'Mix', min: 0, max: 100, step: 1, def: 28, unit: '%' },
      ],
      switches: [
        { id: 'pingPong', label: 'Ping-Pong', options: ['Off', 'On'], def: 'On', boolValues: [false, true] },
      ],
      jacks: [
        { id: 'in', label: 'IN', dir: 'in', sig: 'audio' },
        { id: 'timeIn', label: 'TIME', dir: 'in', sig: 'cv' },
        { id: 'fbIn', label: 'FDBK', dir: 'in', sig: 'cv' },
        { id: 'out', label: 'OUT', dir: 'out', sig: 'audio' },
      ],
    },
    reverb: {
      id: 'reverb',
      code: 'REV-1',
      title: 'Hall Reverb',
      finish: 'silver',
      knobFinish: 'silver',
      params: [
        { id: 'size', label: 'Size', min: 10, max: 100, step: 1, def: 62, unit: '%' },
        { id: 'decay', label: 'Decay', min: 0.2, max: 12, step: 0.05, def: 2.6, unit: 's', scale: 'log' },
        { id: 'damp', label: 'Damp', min: 500, max: 16000, step: 10, def: 6200, unit: 'Hz', scale: 'log' },
        { id: 'preDelay', label: 'Pre-Dly', min: 0, max: 120, step: 1, def: 18, unit: 'ms' },
        { id: 'mix', label: 'Mix', min: 0, max: 100, step: 1, def: 25, unit: '%' },
      ],
      switches: [],
      jacks: [
        { id: 'in', label: 'IN', dir: 'in', sig: 'audio' },
        { id: 'mixIn', label: 'MIX', dir: 'in', sig: 'cv' },
        { id: 'out', label: 'OUT', dir: 'out', sig: 'audio' },
      ],
    },
    mixer: {
      id: 'mixer',
      code: 'MIX-4',
      title: '4-Ch Mixer',
      finish: 'dark',
      knobFinish: 'dark',
      params: [
        { id: 'drive', label: 'Drive', min: 0, max: 100, step: 1, def: 15, unit: '%' },
        { id: 'level', label: 'Master', min: 0, max: 100, step: 1, def: 82, unit: '%' },
      ],
      channelParams: [
        { ch: 1, levelId: 'ch1', muteId: 'mute1', label: 'CH1' },
        { ch: 2, levelId: 'ch2', muteId: 'mute2', label: 'CH2' },
        { ch: 3, levelId: 'ch3', muteId: 'mute3', label: 'CH3' },
        { ch: 4, levelId: 'ch4', muteId: 'mute4', label: 'CH4' },
      ],
      switches: [],
      jacks: [
        { id: 'ch1In', label: 'CH1', dir: 'in', sig: 'audio' },
        { id: 'ch2In', label: 'CH2', dir: 'in', sig: 'audio' },
        { id: 'ch3In', label: 'CH3', dir: 'in', sig: 'audio' },
        { id: 'ch4In', label: 'CH4', dir: 'in', sig: 'audio' },
        { id: 'out', label: 'MAIN', dir: 'out', sig: 'audio' },
      ],
    },
    crt: {
      id: 'crt',
      code: 'CRT-P31',
      title: 'P31 CRT Monitor',
      finish: 'dark',
      knobFinish: 'dark',
      params: [
        { id: 'gain', label: 'Gain', min: 0.2, max: 4.0, step: 0.05, def: 1.0, unit: 'x' },
        { id: 'persistence', label: 'Bloom', min: 0, max: 95, step: 1, def: 45, unit: '%' },
      ],
      switches: [],
      jacks: [
        { id: 'in', label: 'IN', dir: 'in', sig: 'audio' },
        { id: 'xIn', label: 'X', dir: 'in', sig: 'audio' },
        { id: 'yIn', label: 'Y', dir: 'in', sig: 'audio' },
      ],
    },
  };

  function normalizeParamSpec(id, raw) {
    if (!raw || typeof raw !== 'object') return null;
    if (Array.isArray(raw.options) && raw.options.length) {
      return {
        kind: 'switch',
        id: raw.id || id,
        label: raw.label || raw.name || id,
        options: raw.options.slice(),
        def: raw.def != null ? raw.def : (raw.default != null ? raw.default : raw.options[0]),
      };
    }
    const min = Number.isFinite(Number(raw.min)) ? Number(raw.min) : 0;
    const max = Number.isFinite(Number(raw.max)) ? Number(raw.max) : 100;
    const def = Number.isFinite(Number(raw.def)) ? Number(raw.def)
      : (Number.isFinite(Number(raw.default)) ? Number(raw.default) : (min + max) / 2);
    const step = Number.isFinite(Number(raw.step)) && Number(raw.step) > 0
      ? Number(raw.step)
      : (max - min <= 2 ? 0.01 : max - min <= 20 ? 0.1 : 1);
    return {
      kind: 'knob',
      id: raw.id || id,
      label: raw.label || raw.name || id,
      min,
      max,
      step,
      def,
      unit: raw.unit || '',
      scale: raw.scale || (min > 0 && max / min >= 25 ? 'log' : 'linear'),
    };
  }

  function normalizeJackSpec(raw) {
    if (!raw) return null;
    if (typeof raw === 'string') {
      const lower = raw.toLowerCase();
      return {
        id: raw,
        label: raw.replace(/(In|Out)$/i, '').toUpperCase() || raw.toUpperCase(),
        dir: lower.endsWith('out') ? 'out' : 'in',
        sig: /gate|clk|clock|trig|rst|reset|sync/.test(lower) ? 'gate' : /cv|oct|fm|pwm|cut|res|rate|mix|fb|time|env|acc/.test(lower) ? 'cv' : 'audio',
      };
    }
    const id = raw.id || raw.name || raw.jack;
    if (!id) return null;
    return {
      id,
      label: raw.label || raw.title || id.replace(/(In|Out)$/i, '').toUpperCase(),
      dir: raw.dir === 'out' || raw.direction === 'out' ? 'out' : 'in',
      sig: raw.sig || raw.signal || 'audio',
    };
  }

  function resolveModuleSpecs(audio) {
    const rawMods = audio && audio.MODULES;
    const rawMap = Object.create(null);
    if (Array.isArray(rawMods)) {
      rawMods.forEach((m) => {
        if (typeof m === 'string') rawMap[m] = { id: m };
        else if (m && m.id) rawMap[m.id] = m;
      });
    } else if (rawMods && typeof rawMods === 'object') {
      Object.keys(rawMods).forEach((k) => {
        const v = rawMods[k];
        if (v && typeof v === 'object') rawMap[v.id || k] = Object.assign({ id: k }, v);
      });
    }

    const order = MODULE_ORDER.slice();
    Object.keys(rawMap).forEach((id) => {
      if (!order.includes(id)) order.push(id);
    });

    return order.map((id) => {
      const fb = FALLBACK_MODULES[id] || {
        id,
        code: id.toUpperCase(),
        title: id.toUpperCase(),
        finish: 'dark',
        knobFinish: 'dark',
        params: [],
        switches: [],
        jacks: [],
      };
      const ext = rawMap[id];
      if (!ext) return deepClone(fb);

      const spec = deepClone(fb);
      if (ext.title || ext.name) spec.title = ext.title || ext.name;
      if (ext.code) spec.code = ext.code;
      if (ext.finish === 'dark' || ext.finish === 'silver') {
        spec.finish = ext.finish;
        spec.knobFinish = ext.knobFinish || ext.finish;
      }

      if (ext.params) {
        const extKnobs = [];
        const extSwitches = [];
        const entries = Array.isArray(ext.params)
          ? ext.params.map((p) => [p.id || p.name, p])
          : Object.keys(ext.params).map((k) => [k, ext.params[k]]);
        entries.forEach(([pid, pObj]) => {
          const norm = normalizeParamSpec(pid, pObj);
          if (!norm) return;
          if (norm.kind === 'switch') extSwitches.push(norm);
          else extKnobs.push(norm);
        });
        if (id !== 'mixer') {
          if (extKnobs.length) spec.params = extKnobs;
          if (extSwitches.length) spec.switches = extSwitches;
        }
      }

      if (Array.isArray(ext.switches) && ext.switches.length) {
        spec.switches = ext.switches.map((s) => normalizeParamSpec(s.id, s)).filter(Boolean);
      }

      if (Array.isArray(ext.jacks) && ext.jacks.length) {
        const jacks = ext.jacks.map(normalizeJackSpec).filter(Boolean);
        if (jacks.length) spec.jacks = jacks;
      }
      return spec;
    });
  }

  /* ── Parameter Value Mapping & Formatting ── */
  function paramToNorm(p, val) {
    const min = p.min, max = p.max;
    if (max <= min) return 0;
    const v = clamp(val, min, max);
    if (p.scale === 'log' && min > 0 && max > min) {
      return clamp(Math.log(v / min) / Math.log(max / min), 0, 1);
    }
    return clamp((v - min) / (max - min), 0, 1);
  }

  function normToParam(p, norm) {
    const n = clamp(norm, 0, 1);
    const min = p.min, max = p.max;
    let raw;
    if (p.scale === 'log' && min > 0 && max > min) {
      raw = min * Math.pow(max / min, n);
    } else {
      raw = min + (max - min) * n;
    }
    if (p.step) {
      raw = Math.round(raw / p.step) * p.step;
    }
    return clamp(Number(raw.toFixed(4)), min, max);
  }

  function formatParamValue(p, val) {
    const v = Number(val);
    if (!Number.isFinite(v)) return '--';
    const u = p.unit || '';
    if (u === 'Hz') {
      if (v >= 1000) return (v / 1000).toFixed(v >= 10000 ? 1 : 2) + 'k';
      return (v < 10 ? v.toFixed(2) : Math.round(v)) + 'Hz';
    }
    if (u === 's') {
      if (v < 0.1) return Math.round(v * 1000) + 'ms';
      return v.toFixed(2) + 's';
    }
    if (u === 'ms') return Math.round(v) + 'ms';
    if (u === '%') return Math.round(v) + '%';
    if (u === 'st' || u === 'oct') return (v > 0 ? '+' : '') + Math.round(v) + u;
    if (u === 'ct') return (v > 0 ? '+' : '') + Math.round(v) + 'c';
    if (u === 'x') return v.toFixed(2) + 'x';
    if (u === 'BPM') return String(Math.round(v));
    if (Math.abs(v) < 10 && p.step && p.step < 1) return v.toFixed(2) + u;
    return Math.round(v) + u;
  }

  /* ── Fallback 50-Step Undo/Redo History (adapted to HX.modularCables.createHistory) ── */
  function createFallbackHistory(maxSteps) {
    const cap = Math.max(2, Number(maxSteps) || 50);
    let stack = [];
    let cursor = -1;
    return {
      push(state) {
        const snap = deepClone(state);
        if (cursor < stack.length - 1) stack = stack.slice(0, cursor + 1);
        stack.push(snap);
        if (stack.length > cap) {
          stack.shift();
        }
        cursor = stack.length - 1;
      },
      canUndo() { return cursor > 0; },
      canRedo() { return cursor >= 0 && cursor < stack.length - 1; },
      undo() {
        if (cursor <= 0) return null;
        cursor -= 1;
        return deepClone(stack[cursor]);
      },
      redo() {
        if (cursor < 0 || cursor >= stack.length - 1) return null;
        cursor += 1;
        return deepClone(stack[cursor]);
      },
      clear() { stack = []; cursor = -1; },
      size() { return stack.length; },
      index() { return cursor; },
    };
  }

  function createHistoryAdapter(cablesApi, initialSnapshot) {
    const maxSteps = (cablesApi && cablesApi.MAX_HISTORY) || 50;
    const raw = cablesApi && typeof cablesApi.createHistory === 'function'
      ? cablesApi.createHistory(maxSteps)
      : null;

    if (!raw || typeof raw.push !== 'function' || typeof raw.undo !== 'function' || typeof raw.redo !== 'function') {
      const fb = createFallbackHistory(maxSteps);
      if (initialSnapshot != null) fb.push(initialSnapshot);
      return fb;
    }

    // Probe whether raw.push(initialSnapshot) leaves canUndo() false (cursor stack) or true (prior-state stack)
    let priorStateMode = false;
    let count = 0;
    let idx = 0;
    if (initialSnapshot != null) {
      try {
        raw.push(deepClone(initialSnapshot));
        if (typeof raw.canUndo === 'function' && raw.canUndo()) {
          priorStateMode = true;
          if (typeof raw.clear === 'function') raw.clear();
        } else {
          count = 1;
          idx = 0;
        }
      } catch (_) {}
    }

    let lastState = deepClone(initialSnapshot);
    return {
      push(state) {
        const snap = deepClone(state);
        if (priorStateMode) {
          if (lastState != null) raw.push(lastState);
          lastState = snap;
        } else {
          raw.push(snap);
        }
        count = Math.min(maxSteps, idx + 2);
        idx = count - 1;
      },
      canUndo() {
        if (typeof raw.canUndo === 'function') return !!raw.canUndo();
        return idx > 0;
      },
      canRedo() {
        if (typeof raw.canRedo === 'function') return !!raw.canRedo();
        return idx < count - 1;
      },
      undo() {
        if (typeof raw.canUndo === 'function' && !raw.canUndo()) return null;
        const out = raw.undo();
        if (out == null) return null;
        idx = Math.max(0, idx - 1);
        const snap = (out && typeof out === 'object' && 'state' in out && !out.params && !out.modules) ? out.state : out;
        lastState = deepClone(snap);
        return deepClone(snap);
      },
      redo() {
        if (typeof raw.canRedo === 'function' && !raw.canRedo()) return null;
        const out = raw.redo();
        if (out == null) return null;
        idx = Math.min(count - 1, idx + 1);
        const snap = (out && typeof out === 'object' && 'state' in out && !out.params && !out.modules) ? out.state : out;
        lastState = deepClone(snap);
        return deepClone(snap);
      },
      clear() {
        if (typeof raw.clear === 'function') raw.clear();
        count = 0;
        idx = -1;
        lastState = null;
      },
      size() { return typeof raw.size === 'function' ? raw.size() : count; },
      index() { return typeof raw.index === 'function' ? raw.index() : idx; },
      raw,
    };
  }

  /* ── Safe Canvas Helpers ── */
  function fitCanvasHiDpi(cv, fallbackW, fallbackH) {
    if (!cv) return null;
    const rect = typeof cv.getBoundingClientRect === 'function' ? cv.getBoundingClientRect() : null;
    const w = Math.max(1, Math.round((rect && rect.width) || cv.clientWidth || fallbackW || 240));
    const h = Math.max(1, Math.round((rect && rect.height) || cv.clientHeight || fallbackH || 110));
    if (typeof HX.fitCanvas === 'function') {
      try {
        const ctx = HX.fitCanvas(cv, w, h);
        return { ctx, w, h };
      } catch (_) {}
    }
    const dpr = Math.min((typeof window !== 'undefined' && window.devicePixelRatio) || 1, 2);
    if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) {
      cv.width = Math.round(w * dpr);
      cv.height = Math.round(h * dpr);
    }
    const ctx = typeof cv.getContext === 'function' ? cv.getContext('2d') : null;
    if (ctx && typeof ctx.setTransform === 'function') ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return ctx ? { ctx, w, h } : null;
  }

  /* ── Filter Curve Fallback (if modularAudio.getFilterResponse returns empty) ── */
  function computeFallbackFilterResponse(cutoff, resonance, slope, mode, bins) {
    const n = bins || 96;
    const out = new Array(n);
    const fc = clamp(cutoff || 1800, 20, 18000);
    const res = clamp(resonance || 0, 0, 100) / 100;
    const q = 0.707 + res * 9.5;
    const stages = slope === '12dB' ? 1 : 2;
    const fMin = Math.log10(20);
    const fMax = Math.log10(20000);
    for (let i = 0; i < n; i++) {
      const f = Math.pow(10, fMin + ((fMax - fMin) * i) / (n - 1));
      const w = f / fc;
      const w2 = w * w;
      const denom = Math.sqrt(Math.pow(1 - w2, 2) + Math.pow(w / q, 2));
      let mag;
      if (mode === 'HP') mag = w2 / Math.max(1e-5, denom);
      else if (mode === 'BP') mag = (w / q) / Math.max(1e-5, denom);
      else mag = 1 / Math.max(1e-5, denom);
      if (stages === 2) mag *= mag;
      out[i] = 20 * Math.log10(Math.max(1e-4, mag));
    }
    return out;
  }

  /* ── Module Controller State ── */
  let mounted = false;
  let hostEl = null;
  let rootEl = null;
  let historyCtrl = null;
  let cableOverlay = null;
  let resizeObs = null;
  let rafId = 0;
  let isApplyingHistory = false;
  let studioSync = false;
  let crtMode = 'split';
  let qwertyOctaveOffset = 0;
  let wheelTimer = null;
  let midiFlashUntil = 0;
  let statusMsgTimer = null;

  const activeMidiNotes = new Set();
  const drumHitUntil = { kick: 0, snare: 0, hat: 0 };
  const vuState = { l: 0, r: 0, peakL: 0, peakR: 0, holdL: 0, holdR: 0 };
  const fftPeak = new Float32Array(32);

  let uiRefs = null;
  let cleanups = [];

  function getAudio() {
    return HX.modularAudio || null;
  }

  function getCablesApi() {
    return HX.modularCables || null;
  }

  /* The panel shows musician units (%, ms, short names) while the sound engine stores 0..1 amounts, seconds and its
     own names. Every read and write goes through this table, so a 28 % Mix is 0.28 in the engine (not 1.0, fully
     wet) and a 320 ms delay is 0.32 s (not the 1.2 s maximum). A control with no engine twin keeps its value here.
     SAME marks a control the engine takes under the same name and in the same unit: the sequencer's Octave (whole
     octaves), the reverb's Decay (seconds) and the delay's Ping-Pong (on / off). */
  const PCT = { k: 0.01 };
  const SAME = {};
  const ENGINE_PARAMS = {
    seq: { swing: PCT, gateLen: PCT, octave: SAME },
    vco: {
      pw: PCT, sub: { id: 'subLevel', k: 0.01 }, detune: { k: 0.6 }, fmAmt: { id: 'fmDepth', k: 0.01 },
      waveform: { id: 'wave', map: { saw: 'sawtooth', square: 'square', tri: 'triangle', sine: 'sine' } },
    },
    lfo: {
      depth: PCT,
      shape: { id: 'wave', map: { sine: 'sine', tri: 'triangle', saw: 'sawtooth', square: 'square', sh: 'sh' } },
    },
    adsr: { sustain: PCT },
    vcf: { resonance: { id: 'res', k: 0.01 }, drive: PCT, envAmt: { id: 'cvAmt', k: 0.01 } },
    drums: { kickPitch: { id: 'kickTune' }, snareSnappy: { id: 'snareSnap', k: 0.01 }, level: PCT },
    delay: { time: { k: 0.001 }, feedback: PCT, tone: { id: 'damp' }, mod: { id: 'wow', k: 0.01 }, mix: PCT, pingPong: SAME },
    reverb: { size: { lin: [10, 100, 0.2, 4.5] }, decay: SAME, preDelay: { id: 'predelay', k: 0.001 }, mix: PCT },
    mixer: { drive: PCT, level: { id: 'master', k: 0.01 } },
    crt: { persistence: PCT },
  };
  const panelOnlyValues = new Map();

  function engineParamFor(modId, paramId) {
    const m = ENGINE_PARAMS[modId] && ENGINE_PARAMS[modId][paramId];
    return m || null;
  }

  function panelToEngine(m, v) {
    if (!m) return v;
    if (m.map) return Object.prototype.hasOwnProperty.call(m.map, v) ? m.map[v] : v;
    if (typeof v === 'boolean') return v;          /* an on / off switch is not a number to scale */
    const n = Number(v);
    if (!Number.isFinite(n)) return v;
    if (m.lin) { const [a, b, c, d] = m.lin; return c + (n - a) * (d - c) / (b - a); }
    if (m.k) return n * m.k;
    return n;
  }

  function engineToPanel(m, v) {
    if (!m) return v;
    if (m.map) {
      for (const key of Object.keys(m.map)) if (m.map[key] === v) return key;
      return v;
    }
    if (typeof v === 'boolean') return v;
    const n = Number(v);
    if (!Number.isFinite(n)) return v;
    if (m.lin) { const [a, b, c, d] = m.lin; return a + (n - c) * (b - a) / (d - c); }
    if (m.k) return Math.round((n / m.k) * 1e6) / 1e6;
    return n;
  }

  function safeGetParam(modId, paramId, fallback) {
    const audio = getAudio();
    const m = engineParamFor(modId, paramId);
    if (audio && typeof audio.getParam === 'function') {
      const v = audio.getParam(modId, (m && m.id) || paramId);
      if (v !== undefined && v !== null) return engineToPanel(m, v);
    }
    const key = modId + '.' + paramId;
    return panelOnlyValues.has(key) ? panelOnlyValues.get(key) : fallback;
  }

  function safeSetParam(modId, paramId, value, pushHist) {
    const audio = getAudio();
    const m = engineParamFor(modId, paramId);
    let stored;
    if (audio && typeof audio.setParam === 'function') {
      stored = audio.setParam(modId, (m && m.id) || paramId, panelToEngine(m, value));
    }
    if (stored === undefined) panelOnlyValues.set(modId + '.' + paramId, value);
    if (pushHist && !isApplyingHistory) pushHistorySnapshot();
  }

  function safeGetState() {
    const audio = getAudio();
    if (audio && typeof audio.getState === 'function') {
      return deepClone(audio.getState() || {});
    }
    return {};
  }

  function pushHistorySnapshot() {
    if (!historyCtrl || isApplyingHistory) return;
    historyCtrl.push(safeGetState());
    syncHistoryButtons();
  }

  function syncHistoryButtons() {
    if (!uiRefs || !historyCtrl) return;
    const canU = !!historyCtrl.canUndo();
    const canR = !!historyCtrl.canRedo();
    uiRefs.undoBtn.disabled = !canU;
    uiRefs.redoBtn.disabled = !canR;
    uiRefs.undoBtn.setAttribute('aria-disabled', canU ? 'false' : 'true');
    uiRefs.redoBtn.setAttribute('aria-disabled', canR ? 'false' : 'true');
    const size = typeof historyCtrl.size === 'function' ? historyCtrl.size() : 0;
    const idx = typeof historyCtrl.index === 'function' ? historyCtrl.index() : 0;
    uiRefs.histBadge.textContent = size > 0 ? (idx + 1) + '/' + size : '0';
  }

  function showStatusNotice(msg) {
    if (typeof HX.toast === 'function') HX.toast(msg, 2600);
    if (!uiRefs || !uiRefs.statusNotice) return;
    uiRefs.statusNotice.textContent = msg;
    uiRefs.statusNotice.hidden = false;
    if (statusMsgTimer) clearTimeout(statusMsgTimer);
    statusMsgTimer = setTimeout(() => {
      if (uiRefs && uiRefs.statusNotice) uiRefs.statusNotice.hidden = true;
    }, 2600);
  }

  function syncOverlayCables() {
    if (!cableOverlay || typeof cableOverlay.syncCables !== 'function') return;
    const audio = getAudio();
    const list = audio && typeof audio.getCables === 'function' ? audio.getCables() : [];
    cableOverlay.syncCables(Array.isArray(list) ? list : []);
  }

  function updateOverlayLayout() {
    if (!cableOverlay) return;
    if (typeof cableOverlay.updateJackPositions === 'function') cableOverlay.updateJackPositions();
    else if (typeof cableOverlay.updatePositions === 'function') cableOverlay.updatePositions();
    else if (typeof cableOverlay.resize === 'function') cableOverlay.resize();
    else if (typeof cableOverlay.render === 'function') cableOverlay.render();
  }

  /* ── Visual Refreshers ── */
  function refreshKnobDisplay(knobMeta, val) {
    const norm = paramToNorm(knobMeta.spec, val);
    const angle = -135 + norm * 270;
    knobMeta.capEl.style.setProperty('--angle', angle.toFixed(1) + 'deg');
    knobMeta.knobEl.setAttribute('aria-valuenow', String(val));
    knobMeta.knobEl.setAttribute('aria-valuetext', formatParamValue(knobMeta.spec, val));
    knobMeta.valEl.textContent = formatParamValue(knobMeta.spec, val);
  }

  function refreshAllControlsFromAudio() {
    if (!uiRefs) return;
    const audio = getAudio();

    uiRefs.knobs.forEach((km) => {
      const v = safeGetParam(km.modId, km.paramId, km.spec.def);
      refreshKnobDisplay(km, v);
    });

    uiRefs.switches.forEach((sw) => {
      const cur = safeGetParam(sw.modId, sw.paramId, sw.def);
      sw.buttons.forEach((btn, idx) => {
        const opt = sw.options[idx];
        const expected = sw.boolValues ? sw.boolValues[idx] : opt;
        const on = cur === expected || String(cur) === String(opt);
        btn.classList.toggle('on', on);
        btn.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
    });

    uiRefs.mixerChannels.forEach((ch) => {
      const rawLv = Number(safeGetParam('mixer', ch.levelId, 0.8));
      const lvPct = clamp(Number.isFinite(rawLv) ? (rawLv <= 1.0001 ? rawLv * 100 : rawLv) : 80, 0, 100);
      const muted = !!safeGetParam('mixer', ch.muteId, false);
      ch.faderInput.value = String(Math.round(lvPct));
      ch.fillEl.style.height = lvPct + '%';
      ch.valEl.textContent = Math.round(lvPct) + '%';
      ch.muteBtn.classList.toggle('is-muted', muted);
      ch.muteBtn.setAttribute('aria-pressed', muted ? 'true' : 'false');
    });

    refreshSequencerSteps();
    refreshTransportUI();
    renderAdsrCurve();
    renderFilterCurve();
    syncOverlayCables();
    updateOverlayLayout();
    syncHistoryButtons();

    if (audio && uiRefs.bpmVal) {
      const bpm = safeGetParam('seq', 'bpm', 120);
      uiRefs.bpmVal.textContent = String(Math.round(Number(bpm) || 120));
    }
  }

  function refreshTransportUI() {
    if (!uiRefs) return;
    const audio = getAudio();
    const running = !!(audio && typeof audio.isRunning === 'function' && audio.isRunning());
    const playing = !!(audio && typeof audio.isPlaying === 'function' && audio.isPlaying());
    uiRefs.powerBtn.classList.toggle('is-on', running);
    uiRefs.powerBtn.setAttribute('aria-pressed', running ? 'true' : 'false');
    uiRefs.pilotLamp.classList.toggle('is-on', running);
    uiRefs.powerStateEl.textContent = running ? 'ON' : 'OFF';

    uiRefs.playBtn.classList.toggle('is-playing', playing);
    uiRefs.playBtn.setAttribute('aria-pressed', playing ? 'true' : 'false');
    uiRefs.playBtnLabel.textContent = playing ? 'STOP' : 'PLAY';
  }

  function refreshPresetsDropdown() {
    if (!uiRefs) return;
    const audio = getAudio();
    const sel = uiRefs.presetSelect;
    const prevVal = sel.value;
    while (sel.firstChild) sel.removeChild(sel.firstChild);

    let list = [];
    if (audio && typeof audio.getAllPresets === 'function') {
      list = audio.getAllPresets() || [];
    } else if (audio && Array.isArray(audio.PRESETS)) {
      list = audio.PRESETS;
    } else if (audio && audio.PRESETS && typeof audio.PRESETS === 'object') {
      list = Object.keys(audio.PRESETS).map((k) => Object.assign({ id: k }, audio.PRESETS[k]));
    }

    if (!list.length) {
      list = [{ id: 'init', name: 'Init Patch', builtin: true }];
    }

    const userIds = new Set();
    list.forEach((item) => {
      const id = typeof item === 'string' ? item : (item.id || item.name);
      const name = typeof item === 'string' ? item : (item.name || item.title || item.id);
      const isUser = typeof item === 'object' && (item.user === true || item.isUser === true || item.builtin === false);
      if (isUser) userIds.add(id);
      sel.append(el('option', { value: id, text: isUser ? '★ ' + name : name }));
    });

    const opts = Array.from(sel.options || sel.children || []);
    if (prevVal && opts.some((o) => o.value === prevVal)) {
      sel.value = prevVal;
    } else if (opts.length && !sel.value) {
      sel.value = opts[0].value;
    }
    uiRefs.userPresetIds = userIds;
    uiRefs.delPresetBtn.disabled = !userIds.has(sel.value);
  }

  function refreshSequencerSteps(activeStepOverride) {
    if (!uiRefs || !uiRefs.seqCells.length) return;
    const audio = getAudio();
    const steps = (audio && typeof audio.getSteps === 'function' ? audio.getSteps() : null) || [];
    const activeIdx = activeStepOverride != null ? activeStepOverride : uiRefs.activeSeqStep;
    uiRefs.seqCells.forEach((cell, i) => {
      const st = steps[i] || { gate: i % 4 === 0, note: 48, accent: false, slide: false };
      const gateOn = !!(st.gate !== undefined ? st.gate : st.on);
      const accOn = !!st.accent;
      const slideOn = !!st.slide;
      const noteNum = Number.isFinite(Number(st.note)) ? Number(st.note) : 48;
      cell.wrap.classList.toggle('is-gate', gateOn);
      cell.wrap.classList.toggle('is-active', activeIdx === i);
      cell.gateBtn.setAttribute('aria-pressed', gateOn ? 'true' : 'false');
      cell.noteEl.textContent = midiToName(noteNum);
      cell.accBtn.classList.toggle('on', accOn);
      cell.accBtn.setAttribute('aria-pressed', accOn ? 'true' : 'false');
      cell.slideBtn.classList.toggle('on', slideOn);
      cell.slideBtn.setAttribute('aria-pressed', slideOn ? 'true' : 'false');
      cell.current = { gate: gateOn, note: noteNum, accent: accOn, slide: slideOn };
    });
  }

  /* ── ADSR Live SVG Renderer ── */
  function renderAdsrCurve() {
    if (!uiRefs || !uiRefs.adsrSvg) return;
    const svg = uiRefs.adsrSvg;
    while (svg.firstChild) svg.removeChild(svg.firstChild);

    const a = clamp(safeGetParam('adsr', 'attack', 0.015), 0.002, 4);
    const d = clamp(safeGetParam('adsr', 'decay', 0.32), 0.005, 5);
    const s = clamp(safeGetParam('adsr', 'sustain', 65), 0, 100) / 100;
    const r = clamp(safeGetParam('adsr', 'release', 0.45), 0.005, 6);

    const W = 200, H = 64, padX = 6, padY = 6;
    const iw = W - padX * 2, ih = H - padY * 2;
    const aNorm = Math.pow(a / 4, 0.45) * 0.28 + 0.04;
    const dNorm = Math.pow(d / 5, 0.45) * 0.28 + 0.05;
    const rNorm = Math.pow(r / 6, 0.45) * 0.28 + 0.05;
    const sustainSpan = Math.max(0.14, 1 - aNorm - dNorm - rNorm);
    const total = aNorm + dNorm + sustainSpan + rNorm;

    const x0 = padX;
    const y0 = padY + ih;
    const x1 = x0 + (aNorm / total) * iw;
    const y1 = padY;
    const x2 = x1 + (dNorm / total) * iw;
    const y2 = padY + (1 - s) * ih;
    const x3 = x2 + (sustainSpan / total) * iw;
    const y3 = y2;
    const x4 = padX + iw;
    const y4 = y0;

    // Subtle baseline & guide grid
    svg.append(
      svgEl('line', { x1: padX, y1: padY + ih * 0.5, x2: W - padX, y2: padY + ih * 0.5, class: 'mr-adsr-grid' }),
      svgEl('polygon', {
        points: `${x0},${y0} ${x1.toFixed(1)},${y1.toFixed(1)} ${x2.toFixed(1)},${y2.toFixed(1)} ${x3.toFixed(1)},${y3.toFixed(1)} ${x4},${y4}`,
        class: 'mr-adsr-fill',
      }),
      svgEl('polyline', {
        points: `${x0},${y0} ${x1.toFixed(1)},${y1.toFixed(1)} ${x2.toFixed(1)},${y2.toFixed(1)} ${x3.toFixed(1)},${y3.toFixed(1)} ${x4},${y4}`,
        class: 'mr-adsr-line',
      }),
      svgEl('circle', { cx: x1.toFixed(1), cy: y1.toFixed(1), r: '2.5', class: 'mr-adsr-node' }),
      svgEl('circle', { cx: x2.toFixed(1), cy: y2.toFixed(1), r: '2.5', class: 'mr-adsr-node' }),
      svgEl('circle', { cx: x3.toFixed(1), cy: y3.toFixed(1), r: '2.5', class: 'mr-adsr-node' })
    );
  }

  /* ── VCF Frequency Response Canvas Renderer ── */
  function renderFilterCurve() {
    if (!uiRefs || !uiRefs.vcfCanvas) return;
    const fit = fitCanvasHiDpi(uiRefs.vcfCanvas, 200, 84);
    if (!fit) return;
    const { ctx, w, h } = fit;

    const cutoff = Number(safeGetParam('vcf', 'cutoff', 1800)) || 1800;
    const resonance = Number(safeGetParam('vcf', 'resonance', 32)) || 0;
    const slope = String(safeGetParam('vcf', 'slope', '24dB'));
    const mode = String(safeGetParam('vcf', 'mode', 'LP'));

    const audio = getAudio();
    let pts = null;
    if (audio && typeof audio.getFilterResponse === 'function') {
      try {
        const res = audio.getFilterResponse(96);
        if (res && res.length >= 2) pts = res;
      } catch (_) {}
    }
    if (!pts || !pts.length) {
      pts = computeFallbackFilterResponse(cutoff, resonance, slope, mode, 96);
    }

    // Detect whether pts are linear magnitudes (mostly >= 0) or dB (mostly negative/range -48..+24)
    let hasNegative = false;
    let maxVal = -Infinity;
    for (let i = 0; i < pts.length; i++) {
      const v = Number(pts[i]);
      if (v < -0.5) hasNegative = true;
      if (v > maxVal) maxVal = v;
    }
    const isDb = hasNegative || maxVal > 6;

    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = '#070b0f';
    ctx.fillRect(0, 0, w, h);

    const padX = 6, padT = 8, padB = 14;
    const pw = w - padX * 2;
    const ph = h - padT - padB;
    const fMin = Math.log10(20);
    const fMax = Math.log10(20000);
    const freqToX = (f) => padX + ((Math.log10(clamp(f, 20, 20000)) - fMin) / (fMax - fMin)) * pw;
    const dbToY = (db) => padT + ((20 - clamp(db, -36, 20)) / 56) * ph;

    // Frequency gridlines (100Hz, 1kHz, 10kHz)
    ctx.strokeStyle = 'rgba(130, 175, 220, 0.16)';
    ctx.lineWidth = 1;
    ctx.font = '9px monospace';
    ctx.fillStyle = 'rgba(180, 205, 230, 0.58)';
    [
      [100, '100'],
      [1000, '1k'],
      [10000, '10k'],
    ].forEach(([f, lbl]) => {
      const x = Math.round(freqToX(f)) + 0.5;
      ctx.beginPath();
      ctx.moveTo(x, padT);
      ctx.lineTo(x, padT + ph);
      ctx.stroke();
      ctx.fillText(lbl, x - 7, h - 3);
    });

    // 0dB reference line
    const yZero = Math.round(dbToY(0)) + 0.5;
    ctx.strokeStyle = 'rgba(245, 166, 35, 0.22)';
    ctx.beginPath();
    ctx.moveTo(padX, yZero);
    ctx.lineTo(padX + pw, yZero);
    ctx.stroke();

    // Response curve
    ctx.beginPath();
    for (let i = 0; i < pts.length; i++) {
      const x = padX + (i / (pts.length - 1)) * pw;
      const raw = Number(pts[i]);
      const db = isDb ? raw : 20 * Math.log10(Math.max(1e-4, raw));
      const y = dbToY(db);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.strokeStyle = '#38bdf8';
    ctx.lineWidth = 2;
    ctx.stroke();

    ctx.lineTo(padX + pw, padT + ph);
    ctx.lineTo(padX, padT + ph);
    ctx.closePath();
    ctx.fillStyle = 'rgba(56, 189, 248, 0.14)';
    ctx.fill();

    // Cutoff / Resonance interactive handle
    const hx = freqToX(cutoff);
    const hy = padT + (1 - clamp(resonance, 0, 100) / 100) * ph * 0.85;
    ctx.beginPath();
    ctx.arc(hx, hy, 4.5, 0, Math.PI * 2);
    ctx.fillStyle = '#f5a623';
    ctx.fill();
    ctx.lineWidth = 1.5;
    ctx.strokeStyle = '#fff5df';
    ctx.stroke();
  }

  /* ── P31 Phosphor CRT Monitor Renderer ── */
  function drawGraticule(ctx, x, y, w, h, cols, rows) {
    ctx.strokeStyle = 'rgba(57, 255, 106, 0.14)';
    ctx.lineWidth = 1;
    for (let c = 0; c <= cols; c++) {
      const gx = Math.round(x + (w * c) / cols) + 0.5;
      ctx.beginPath();
      ctx.moveTo(gx, y);
      ctx.lineTo(gx, y + h);
      ctx.stroke();
    }
    for (let r = 0; r <= rows; r++) {
      const gy = Math.round(y + (h * r) / rows) + 0.5;
      ctx.beginPath();
      ctx.moveTo(x, gy);
      ctx.lineTo(x + w, gy);
      ctx.stroke();
    }
  }

  function findRisingZeroTrigger(samples) {
    if (!samples || samples.length < 4) return 0;
    const limit = Math.floor(samples.length * 0.5);
    for (let i = 1; i < limit; i++) {
      if (samples[i - 1] < 0 && samples[i] >= 0) return i;
    }
    return 0;
  }

  function drawCrtScope(ctx, x, y, w, h, samples, gain) {
    drawGraticule(ctx, x, y, w, h, 8, 4);
    const midY = y + h * 0.5;
    const amp = h * 0.42 * clamp(gain || 1, 0.2, 4);

    const src = samples && samples.length >= 2 ? samples : null;
    const trig = src ? findRisingZeroTrigger(src) : 0;
    const span = src ? Math.max(2, Math.min(src.length - trig, 256)) : 64;

    const tracePath = () => {
      ctx.beginPath();
      for (let i = 0; i < span; i++) {
        const px = x + (i / (span - 1)) * w;
        const s = src ? clamp(Number(src[trig + i]) || 0, -1.5, 1.5) : 0;
        const py = clamp(midY - s * amp, y + 2, y + h - 2);
        if (i === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      }
    };

    ctx.save();
    ctx.strokeStyle = 'rgba(57, 255, 106, 0.26)';
    ctx.lineWidth = 4.5;
    tracePath();
    ctx.stroke();

    ctx.strokeStyle = '#52ff7d';
    ctx.lineWidth = 1.6;
    tracePath();
    ctx.stroke();
    ctx.restore();
  }

  function drawCrtFft(ctx, x, y, w, h, bins, gain) {
    drawGraticule(ctx, x, y, w, h, 6, 4);
    const barCount = 28;
    const gap = 1.5;
    const bw = Math.max(2, (w - gap * (barCount + 1)) / barCount);
    const g = clamp(gain || 1, 0.2, 4);

    for (let i = 0; i < barCount; i++) {
      let val = 0;
      if (bins && bins.length) {
        const t = Math.pow(i / (barCount - 1), 1.45);
        const idx = clamp(Math.round(t * (bins.length - 1)), 0, bins.length - 1);
        const raw = Number(bins[idx]) || 0;
        val = raw < 0 ? clamp((raw + 80) / 80, 0, 1) : clamp(raw, 0, 1);
      }
      val = clamp(val * g, 0, 1);
      fftPeak[i] = Math.max(val, fftPeak[i] * 0.94);

      const bh = val * (h - 6);
      const bx = x + gap + i * (bw + gap);
      const by = y + h - 2 - bh;
      ctx.fillStyle = 'rgba(57, 255, 106, 0.38)';
      ctx.fillRect(bx, by, bw, bh);
      ctx.fillStyle = '#5cff88';
      ctx.fillRect(bx, by, bw, Math.min(2, bh));

      const py = y + h - 3 - fftPeak[i] * (h - 6);
      ctx.fillStyle = 'rgba(180, 255, 195, 0.85)';
      ctx.fillRect(bx, py, bw, 1.5);
    }

    ctx.fillStyle = 'rgba(120, 255, 155, 0.65)';
    ctx.font = '8px monospace';
    ctx.fillText('20', x + 2, y + h - 3);
    ctx.fillText('1k', x + w * 0.46, y + h - 3);
    ctx.fillText('20k', x + w - 18, y + h - 3);
  }

  function drawCrtVu(ctx, x, y, w, h, tel, gain) {
    drawGraticule(ctx, x, y, w, h, 4, 3);
    const g = clamp(gain || 1, 0.2, 4);
    const rawL = clamp((Number(tel.vuL ?? tel.levelL ?? tel.rmsL ?? (tel.levels && tel.levels.l)) || 0) * g, 0, 1.2);
    const rawR = clamp((Number(tel.vuR ?? tel.levelR ?? tel.rmsR ?? (tel.levels && tel.levels.r)) || 0) * g, 0, 1.2);

    vuState.l = rawL > vuState.l ? vuState.l * 0.45 + rawL * 0.55 : vuState.l * 0.86 + rawL * 0.14;
    vuState.r = rawR > vuState.r ? vuState.r * 0.45 + rawR * 0.55 : vuState.r * 0.86 + rawR * 0.14;
    if (vuState.l >= vuState.peakL) { vuState.peakL = vuState.l; vuState.holdL = 32; }
    else if (vuState.holdL > 0) vuState.holdL -= 1;
    else vuState.peakL *= 0.96;

    if (vuState.r >= vuState.peakR) { vuState.peakR = vuState.r; vuState.holdR = 32; }
    else if (vuState.holdR > 0) vuState.holdR -= 1;
    else vuState.peakR *= 0.96;

    const channels = [
      { lbl: 'L', val: vuState.l, peak: vuState.peakL, row: 0 },
      { lbl: 'R', val: vuState.r, peak: vuState.peakR, row: 1 },
    ];
    const barW = Math.max(12, w - 26);
    const barH = Math.max(8, Math.min(18, (h - 24) * 0.34));
    const startY = y + (h - barH * 2 - 14) * 0.5;

    ctx.font = '9px monospace';
    channels.forEach((ch) => {
      const cy = startY + ch.row * (barH + 10);
      const bx = x + 14;
      ctx.fillStyle = 'rgba(130, 255, 160, 0.8)';
      ctx.fillText(ch.lbl, x + 4, cy + barH - 2);

      ctx.fillStyle = 'rgba(20, 60, 30, 0.55)';
      ctx.fillRect(bx, cy, barW, barH);

      const fillW = clamp(ch.val, 0, 1) * barW;
      ctx.fillStyle = ch.val > 0.92 ? '#f5a623' : '#39ff6a';
      ctx.fillRect(bx, cy, fillW, barH);

      const px = bx + clamp(ch.peak, 0, 1) * (barW - 2);
      ctx.fillStyle = ch.peak > 0.96 ? '#ff5f52' : '#c6ffd2';
      ctx.fillRect(px, cy, 2, barH);

      // Overload LED
      ctx.beginPath();
      ctx.arc(x + w - 5, cy + barH * 0.5, 2.5, 0, Math.PI * 2);
      ctx.fillStyle = ch.peak > 0.96 ? '#ff4a3d' : 'rgba(57, 255, 106, 0.2)';
      ctx.fill();
    });

    ctx.fillStyle = 'rgba(120, 255, 155, 0.6)';
    ctx.font = '8px monospace';
    ctx.fillText('-24   -12    -6   0dB', x + 14, y + h - 3);
  }

  function renderCrtFrame() {
    if (!uiRefs || !uiRefs.crtCanvas) return;
    let fit = uiRefs._crtFit;
    if (!fit || fit.cv !== uiRefs.crtCanvas) {
      fit = fitCanvasHiDpi(uiRefs.crtCanvas, 220, 128);
      if (!fit) return;
      fit.cv = uiRefs.crtCanvas;
      uiRefs._crtFit = fit;
    }
    const { ctx, w, h } = fit;

    const audio = getAudio();
    const tel = (audio && typeof audio.getTelemetryFast === 'function'
      ? audio.getTelemetryFast()
      : (audio && typeof audio.getTelemetry === 'function' ? audio.getTelemetry() : null)) || {};
    const gain = Number(safeGetParam('crt', 'gain', 1.0)) || 1.0;
    const persistRaw = Number(safeGetParam('crt', 'persistence', 45));
    const persistence = clamp(Number.isFinite(persistRaw) ? persistRaw : 45, 0, 95) / 100;
    const alpha = Math.max(0.28, 1 - persistence * 0.65);

    ctx.fillStyle = `rgba(4, 17, 9, ${alpha.toFixed(2)})`;
    ctx.fillRect(0, 0, w, h);

    const samples = tel.waveform || tel.scope || tel.samples || tel.buffer || null;
    const bins = tel.fft || tel.spectrum || tel.bins || tel.freqBins || null;

    const pad = 4;
    if (crtMode === 'scope') {
      drawCrtScope(ctx, pad, pad, w - pad * 2, h - pad * 2, samples, gain);
    } else if (crtMode === 'fft') {
      drawCrtFft(ctx, pad, pad, w - pad * 2, h - pad * 2, bins, gain);
    } else if (crtMode === 'vu') {
      drawCrtVu(ctx, pad, pad, w - pad * 2, h - pad * 2, tel, gain);
    } else {
      const topH = Math.floor((h - pad * 3) * 0.52);
      const botY = pad * 2 + topH;
      const botH = h - botY - pad;
      const leftW = Math.floor((w - pad * 3) * 0.56);
      const rightX = pad * 2 + leftW;
      const rightW = w - rightX - pad;
      drawCrtScope(ctx, pad, pad, w - pad * 2, topH, samples, gain);
      drawCrtFft(ctx, pad, botY, leftW, botH, bins, gain);
      drawCrtVu(ctx, rightX, botY, rightW, botH, tel, gain);
    }

    // Subtle scanlines
    ctx.fillStyle = 'rgba(0, 0, 0, 0.14)';
    for (let sy = 0; sy < h; sy += 3) {
      ctx.fillRect(0, sy, w, 1);
    }

    // Update sequencer step & LEDs from telemetry if provided
    const telStep = tel.step != null ? tel.step : tel.currentStep;
    if (telStep != null && telStep !== uiRefs.activeSeqStep) {
      uiRefs.activeSeqStep = Number(telStep);
      refreshSequencerSteps(uiRefs.activeSeqStep);
    }
    const now = typeof performance !== 'undefined' ? performance.now() : Date.now();
    if (uiRefs.midiLed) {
      uiRefs.midiLed.classList.toggle('is-active', now < midiFlashUntil);
    }
    if (uiRefs.drumPads) {
      let entries = uiRefs._drumPadList;
      if (!entries) {
        entries = Object.keys(uiRefs.drumPads).map((v) => [v, uiRefs.drumPads[v]]);
        uiRefs._drumPadList = entries;
      }
      for (let i = 0; i < entries.length; i++) {
        const pair = entries[i];
        pair[1].classList.toggle('is-hit', now < (drumHitUntil[pair[0]] || 0));
      }
    }
  }

  function isRackVisible() {
    if (!mounted) return false;
    if (typeof document !== 'undefined' && document.hidden) return false;
    return isModularViewActive();
  }

  /* ── Shared Animation Loop (pauses automatically when hidden or view inactive) ── */
  function startAnimLoop() {
    stopAnimLoop();
    if (!isRackVisible()) return;
    const raf = typeof requestAnimationFrame === 'function' ? requestAnimationFrame : null;
    if (!raf) return;
    const tick = () => {
      rafId = 0;
      if (!isRackVisible()) return;
      renderCrtFrame();
      rafId = raf(tick);
    };
    rafId = raf(tick);
  }

  function stopAnimLoop() {
    if (rafId && typeof cancelAnimationFrame === 'function') {
      cancelAnimationFrame(rafId);
    }
    rafId = 0;
  }

  /* ── Knob Widget Builder ── */
  function buildKnob(modId, spec, knobFinish) {
    const val = safeGetParam(modId, spec.id, spec.def);
    const capEl = el('div.mr-knob-cap', {
      class: knobFinish === 'silver' ? 'is-silver' : 'is-dark',
    }, el('span.mr-knob-pointer'));

    const knobEl = el('div.mr-knob', {
      role: 'slider',
      tabindex: '0',
      'aria-label': spec.label,
      'aria-valuemin': String(spec.min),
      'aria-valuemax': String(spec.max),
      'aria-valuenow': String(val),
      'aria-valuetext': formatParamValue(spec, val),
      'data-module': modId,
      'data-param': spec.id,
      title: spec.label + ' (drag vertically, Shift = fine, double-click = reset)',
    },
      el('div.mr-knob-ticks'),
      capEl
    );

    const valEl = el('span.mr-knob-val', { text: formatParamValue(spec, val) });
    const lblEl = el('span.mr-knob-lbl', { text: spec.label });
    const wrap = el('div.mr-knob-wrap', {}, lblEl, knobEl, valEl);

    const meta = { modId, paramId: spec.id, spec, knobEl, capEl, valEl };
    refreshKnobDisplay(meta, val);

    const applyNorm = (nextNorm, commit) => {
      const nextVal = normToParam(spec, nextNorm);
      safeSetParam(modId, spec.id, nextVal, commit);
      refreshKnobDisplay(meta, nextVal);
      if (modId === 'adsr') renderAdsrCurve();
      if (modId === 'vcf') renderFilterCurve();
      if (modId === 'seq' && spec.id === 'bpm' && uiRefs && uiRefs.bpmVal) {
        uiRefs.bpmVal.textContent = String(Math.round(nextVal));
      }
    };

    knobEl.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      if (typeof knobEl.setPointerCapture === 'function') {
        try { knobEl.setPointerCapture(e.pointerId); } catch (_) {}
      }
      if (typeof knobEl.focus === 'function') knobEl.focus();
      let startY = e.clientY;
      let startNorm = paramToNorm(spec, safeGetParam(modId, spec.id, spec.def));
      let moved = false;

      const onMove = (ev) => {
        const dy = startY - ev.clientY;
        if (Math.abs(dy) > 0.5) moved = true;
        const sens = ev.shiftKey ? 700 : 150;
        const nextNorm = clamp(startNorm + dy / sens, 0, 1);
        startNorm = nextNorm;
        startY = ev.clientY;
        applyNorm(nextNorm, false);
      };
      const onEnd = () => {
        knobEl.removeEventListener('pointermove', onMove);
        knobEl.removeEventListener('pointerup', onEnd);
        knobEl.removeEventListener('pointercancel', onEnd);
        if (moved && !isApplyingHistory) pushHistorySnapshot();
      };
      knobEl.addEventListener('pointermove', onMove);
      knobEl.addEventListener('pointerup', onEnd);
      knobEl.addEventListener('pointercancel', onEnd);
    });

    knobEl.addEventListener('dblclick', (e) => {
      e.preventDefault();
      safeSetParam(modId, spec.id, spec.def, true);
      refreshKnobDisplay(meta, spec.def);
      if (modId === 'adsr') renderAdsrCurve();
      if (modId === 'vcf') renderFilterCurve();
    });

    knobEl.addEventListener('wheel', (e) => {
      e.preventDefault();
      const curNorm = paramToNorm(spec, safeGetParam(modId, spec.id, spec.def));
      const delta = (-e.deltaY || e.deltaX) * (e.shiftKey ? 0.0005 : 0.0022);
      applyNorm(curNorm + delta, false);
      if (wheelTimer) clearTimeout(wheelTimer);
      wheelTimer = setTimeout(() => {
        if (!isApplyingHistory) pushHistorySnapshot();
      }, 220);
    }, { passive: false });

    knobEl.addEventListener('keydown', (e) => {
      const curNorm = paramToNorm(spec, safeGetParam(modId, spec.id, spec.def));
      const inc = e.shiftKey ? 0.01 : 0.05;
      if (e.key === 'ArrowUp' || e.key === 'ArrowRight') {
        e.preventDefault();
        applyNorm(curNorm + inc, true);
      } else if (e.key === 'ArrowDown' || e.key === 'ArrowLeft') {
        e.preventDefault();
        applyNorm(curNorm - inc, true);
      } else if (e.key === 'Home') {
        e.preventDefault();
        applyNorm(0, true);
      } else if (e.key === 'End') {
        e.preventDefault();
        applyNorm(1, true);
      }
    });

    uiRefs.knobs.push(meta);
    return wrap;
  }

  /* ── Mode Switch Widget Builder ── */
  function buildSwitch(modId, swSpec) {
    const cur = safeGetParam(modId, swSpec.id, swSpec.def);
    const buttons = [];
    const seg = el('div.mr-sw-seg', { role: 'group', 'aria-label': swSpec.label });
    swSpec.options.forEach((opt, idx) => {
      const val = swSpec.boolValues ? swSpec.boolValues[idx] : opt;
      const isOn = cur === val || String(cur) === String(opt);
      const btn = el('button.mr-sw-btn', {
        type: 'button',
        className: 'mr-sw-btn' + (isOn ? ' on' : ''),
        'aria-pressed': isOn ? 'true' : 'false',
        text: String(opt).toUpperCase(),
        onclick: () => {
          safeSetParam(modId, swSpec.id, val, true);
          buttons.forEach((b, bi) => {
            const on = bi === idx;
            b.classList.toggle('on', on);
            b.setAttribute('aria-pressed', on ? 'true' : 'false');
          });
          if (modId === 'vcf') renderFilterCurve();
        },
      });
      buttons.push(btn);
      seg.append(btn);
    });

    uiRefs.switches.push({
      modId,
      paramId: swSpec.id,
      options: swSpec.options,
      boolValues: swSpec.boolValues || null,
      def: swSpec.def,
      buttons,
    });

    return el('div.mr-sw-row', {}, el('span.mr-sw-lbl', { text: swSpec.label }), seg);
  }

  /* ── Jack Bay Builder ── */
  function buildJackBay(modSpec) {
    const inputs = modSpec.jacks.filter((j) => j.dir === 'in');
    const outputs = modSpec.jacks.filter((j) => j.dir === 'out');

    const makeJackNode = (j) => {
      const addr = modSpec.id + '.' + j.id;
      const sig = (j.sig === 'cv' || j.sig === 'gate') ? j.sig : 'audio';
      const jackBtn = el('button.mr-jack', {
        type: 'button',
        'data-jack': addr,
        'data-dir': j.dir,
        'data-sig': sig,
        'aria-label': modSpec.title + ' ' + j.label + ' ' + j.dir + ' (' + sig + ')',
        title: addr + ' · ' + sig.toUpperCase() + ' ' + j.dir.toUpperCase() + ' (right-click to unpatch)',
        oncontextmenu: (e) => {
          e.preventDefault();
          const audio = getAudio();
          if (audio && typeof audio.removeCablesAtJack === 'function') {
            audio.removeCablesAtJack(addr);
            updateOverlayLayout();
            pushHistorySnapshot();
          }
        },
        onclick: (e) => {
          if (e.altKey) {
            const audio = getAudio();
            if (audio && typeof audio.removeCablesAtJack === 'function') {
              audio.removeCablesAtJack(addr);
              updateOverlayLayout();
              pushHistorySnapshot();
            }
          }
        },
      },
        el('span.mr-jack-ring', {}, el('span.mr-jack-sprite')),
        el('span.mr-jack-lbl', { text: j.label })
      );
      return jackBtn;
    };

    const bay = el('div.mr-jack-bay');
    if (inputs.length) {
      bay.append(el('div.mr-jack-group.is-in', {}, ...inputs.map(makeJackNode)));
    }
    if (outputs.length) {
      bay.append(el('div.mr-jack-group.is-out', {}, ...outputs.map(makeJackNode)));
    }
    return bay;
  }

  /* ── Special Module Body Builders ── */
  function buildSequencerPanel() {
    const grid = el('div.mr-seq-grid', { role: 'grid', 'aria-label': '16-step sequencer grid' });
    const audio = getAudio();
    const steps = (audio && typeof audio.getSteps === 'function' ? audio.getSteps() : null) || [];

    for (let i = 0; i < 16; i++) {
      const st = steps[i] || { gate: i % 4 === 0, note: 48, accent: false, slide: false };
      const gateOn = !!(st.gate !== undefined ? st.gate : st.on);
      const accOn = !!st.accent;
      const slideOn = !!st.slide;
      const noteNum = Number.isFinite(Number(st.note)) ? Number(st.note) : 48;

      const cellState = { gate: gateOn, note: noteNum, accent: accOn, slide: slideOn };

      const commitStep = (patch) => {
        Object.assign(cellState, patch);
        const a = getAudio();
        if (a && typeof a.setStep === 'function') {
          a.setStep(i, patch);
        }
        refreshSequencerSteps();
        pushHistorySnapshot();
      };

      const gateBtn = el('button.mr-seq-gate', {
        type: 'button',
        'aria-label': 'Step ' + (i + 1) + ' gate',
        'aria-pressed': gateOn ? 'true' : 'false',
        onclick: () => commitStep({ gate: !cellState.gate }),
      },
        el('span.mr-seq-num', { text: String(i + 1) }),
        el('span.mr-seq-led')
      );

      const noteEl = el('span.mr-seq-note', {
        title: 'Drag or scroll to change note',
        text: midiToName(noteNum),
      });

      const stepUpBtn = el('button.mr-seq-nudge', {
        type: 'button',
        'aria-label': 'Step ' + (i + 1) + ' pitch up',
        text: '+',
        onclick: () => commitStep({ note: clamp(cellState.note + 1, 24, 96) }),
      });
      const stepDnBtn = el('button.mr-seq-nudge', {
        type: 'button',
        'aria-label': 'Step ' + (i + 1) + ' pitch down',
        text: '-',
        onclick: () => commitStep({ note: clamp(cellState.note - 1, 24, 96) }),
      });

      noteEl.addEventListener('wheel', (e) => {
        e.preventDefault();
        const dir = e.deltaY < 0 ? 1 : -1;
        commitStep({ note: clamp(cellState.note + dir, 24, 96) });
      }, { passive: false });

      const accBtn = el('button.mr-seq-dot', {
        type: 'button',
        className: 'mr-seq-dot is-acc' + (accOn ? ' on' : ''),
        'aria-label': 'Step ' + (i + 1) + ' accent',
        'aria-pressed': accOn ? 'true' : 'false',
        title: 'Accent',
        text: 'A',
        onclick: () => commitStep({ accent: !cellState.accent }),
      });

      const slideBtn = el('button.mr-seq-dot', {
        type: 'button',
        className: 'mr-seq-dot is-slide' + (slideOn ? ' on' : ''),
        'aria-label': 'Step ' + (i + 1) + ' slide',
        'aria-pressed': slideOn ? 'true' : 'false',
        title: 'Slide',
        text: 'S',
        onclick: () => commitStep({ slide: !cellState.slide }),
      });

      const wrap = el('div.mr-seq-cell', {
        className: 'mr-seq-cell' + (gateOn ? ' is-gate' : ''),
        'data-step': String(i),
      },
        gateBtn,
        el('div.mr-seq-pitch', {}, stepDnBtn, noteEl, stepUpBtn),
        el('div.mr-seq-flags', {}, accBtn, slideBtn)
      );

      uiRefs.seqCells.push({ wrap, gateBtn, noteEl, accBtn, slideBtn, current: cellState });
      grid.append(wrap);
    }

    return grid;
  }

  function buildAdsrVisual() {
    const svg = svgEl('svg', {
      class: 'mr-adsr-svg',
      viewBox: '0 0 200 64',
      preserveAspectRatio: 'none',
      role: 'img',
      'aria-label': 'ADSR envelope curve',
    });
    uiRefs.adsrSvg = svg;
    return el('div.mr-adsr-vis', {}, svg);
  }

  function buildVcfVisual() {
    const cv = el('canvas.mr-vcf-canvas', {
      width: '200',
      height: '84',
      'aria-label': 'Filter frequency response curve',
    });
    uiRefs.vcfCanvas = cv;

    const updateFromPointer = (e, commit) => {
      const rect = typeof cv.getBoundingClientRect === 'function'
        ? cv.getBoundingClientRect()
        : { left: 0, top: 0, width: 200, height: 84 };
      const x = clamp((e.clientX - rect.left) / Math.max(1, rect.width), 0, 1);
      const y = clamp(1 - (e.clientY - rect.top) / Math.max(1, rect.height), 0, 1);
      const cutoff = Math.round(20 * Math.pow(18000 / 20, x));
      const res = Math.round(y * 100);
      safeSetParam('vcf', 'cutoff', cutoff, false);
      safeSetParam('vcf', 'resonance', res, commit);
      uiRefs.knobs.forEach((km) => {
        if (km.modId === 'vcf' && (km.paramId === 'cutoff' || km.paramId === 'resonance')) {
          refreshKnobDisplay(km, km.paramId === 'cutoff' ? cutoff : res);
        }
      });
      renderFilterCurve();
    };

    cv.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      if (typeof cv.setPointerCapture === 'function') {
        try { cv.setPointerCapture(e.pointerId); } catch (_) {}
      }
      updateFromPointer(e, false);
      const onMove = (ev) => updateFromPointer(ev, false);
      const onEnd = (ev) => {
        cv.removeEventListener('pointermove', onMove);
        cv.removeEventListener('pointerup', onEnd);
        cv.removeEventListener('pointercancel', onEnd);
        updateFromPointer(ev, true);
      };
      cv.addEventListener('pointermove', onMove);
      cv.addEventListener('pointerup', onEnd);
      cv.addEventListener('pointercancel', onEnd);
    });

    return el('div.mr-vcf-vis', {}, cv);
  }

  function buildDrumsPads() {
    const voices = [
      { id: 'kick', label: 'KICK' },
      { id: 'snare', label: 'SNARE' },
      { id: 'hat', label: 'HAT' },
    ];
    const row = el('div.mr-drum-pads');
    voices.forEach((v) => {
      const pad = el('button.mr-drum-pad', {
        type: 'button',
        'data-drum-voice': v.id,
        'aria-label': 'Trigger ' + v.label,
        onpointerdown: (e) => {
          e.preventDefault();
          const audio = getAudio();
          const now = typeof performance !== 'undefined' ? performance.now() : Date.now();
          drumHitUntil[v.id] = now + 130;
          pad.classList.add('is-hit');
          if (audio && typeof audio.triggerDrum === 'function') {
            audio.triggerDrum(v.id, e.shiftKey ? 1.0 : 0.85);
          }
        },
        onclick: (e) => {
          if (e.detail === 0) {
            const audio = getAudio();
            if (audio && typeof audio.triggerDrum === 'function') {
              audio.triggerDrum(v.id, 0.85);
            }
          }
        },
      },
        el('span.mr-drum-led'),
        el('span.mr-drum-lbl', { text: v.label })
      );
      uiRefs.drumPads[v.id] = pad;
      row.append(pad);
    });
    return row;
  }

  function buildMixerPanel(spec) {
    const stripsRow = el('div.mr-mix-strips');
    (spec.channelParams || []).forEach((ch) => {
      const rawLv = Number(safeGetParam('mixer', ch.levelId, 0.8));
      const lv = clamp(Number.isFinite(rawLv) ? (rawLv <= 1.0001 ? rawLv * 100 : rawLv) : 80, 0, 100);
      const muted = !!safeGetParam('mixer', ch.muteId, false);

      const fillEl = el('div.mr-fader-fill', { style: { height: lv + '%' } });
      const valEl = el('span.mr-mix-val', { text: Math.round(lv) + '%' });
      const faderInput = el('input.mr-fader-input', {
        type: 'range',
        min: '0',
        max: '100',
        step: '1',
        value: String(Math.round(lv)),
        'aria-label': ch.label + ' Level',
      });
      faderInput.addEventListener('input', () => {
        const nextPct = clamp(Number(faderInput.value), 0, 100);
        safeSetParam('mixer', ch.levelId, nextPct / 100, false);
        fillEl.style.height = nextPct + '%';
        valEl.textContent = Math.round(nextPct) + '%';
      });
      faderInput.addEventListener('change', () => {
        pushHistorySnapshot();
      });

      const muteBtn = el('button.mr-mute-btn', {
        type: 'button',
        className: 'mr-mute-btn' + (muted ? ' is-muted' : ''),
        'aria-label': 'Mute ' + ch.label,
        'aria-pressed': muted ? 'true' : 'false',
        text: 'M',
        onclick: () => {
          const curM = !!safeGetParam('mixer', ch.muteId, false);
          const nextM = !curM;
          safeSetParam('mixer', ch.muteId, nextM, true);
          muteBtn.classList.toggle('is-muted', nextM);
          muteBtn.setAttribute('aria-pressed', nextM ? 'true' : 'false');
        },
      });

      uiRefs.mixerChannels.push({
        ch: ch.ch,
        levelId: ch.levelId,
        muteId: ch.muteId,
        faderInput,
        fillEl,
        valEl,
        muteBtn,
      });

      stripsRow.append(
        el('div.mr-mix-ch', {},
          el('span.mr-mix-lbl', { text: ch.label }),
          el('div.mr-fader-track', {}, fillEl, faderInput),
          valEl,
          muteBtn
        )
      );
    });
    return stripsRow;
  }

  function buildCrtPanel() {
    const modeBar = el('div.mr-crt-modes', { role: 'group', 'aria-label': 'CRT display mode' });
    const modeButtons = [];
    ['split', 'scope', 'fft', 'vu'].forEach((m) => {
      const btn = el('button.mr-crt-mode-btn', {
        type: 'button',
        className: 'mr-crt-mode-btn' + (crtMode === m ? ' on' : ''),
        'data-crt-mode': m,
        'aria-pressed': crtMode === m ? 'true' : 'false',
        text: m.toUpperCase(),
        onclick: () => {
          crtMode = m;
          modeButtons.forEach((b) => {
            const on = b.getAttribute('data-crt-mode') === m;
            b.classList.toggle('on', on);
            b.setAttribute('aria-pressed', on ? 'true' : 'false');
          });
          renderCrtFrame();
        },
      });
      modeButtons.push(btn);
      modeBar.append(btn);
    });

    const cv = el('canvas.mr-crt-canvas', {
      width: '220',
      height: '128',
      'aria-label': 'P31 green phosphor CRT monitor',
    });
    uiRefs.crtCanvas = cv;
    uiRefs.crtModeButtons = modeButtons;

    return el('div.mr-crt-wrap', {},
      modeBar,
      el('div.mr-crt-bezel', {},
        el('div.mr-crt-screen', {}, cv, el('div.mr-crt-glass'))
      )
    );
  }

  /* ── Build Individual Module Faceplate ── */
  function buildModulePanel(spec) {
    const finishClass = spec.finish === 'silver' ? 'mr-finish-silver' : 'mr-finish-dark';
    const body = el('div.mr-mod-body');

    if (spec.id === 'seq') body.append(buildSequencerPanel());
    if (spec.id === 'adsr') body.append(buildAdsrVisual());
    if (spec.id === 'vcf') body.append(buildVcfVisual());
    if (spec.id === 'drums') body.append(buildDrumsPads());
    if (spec.id === 'mixer') body.append(buildMixerPanel(spec));
    if (spec.id === 'crt') body.append(buildCrtPanel());

    if (spec.switches && spec.switches.length) {
      const swBox = el('div.mr-switches');
      spec.switches.forEach((sw) => swBox.append(buildSwitch(spec.id, sw)));
      body.append(swBox);
    }

    if (spec.params && spec.params.length) {
      const knobGrid = el('div.mr-knob-grid', {
        className: 'mr-knob-grid' + (spec.params.length <= 2 ? ' is-compact' : ''),
      });
      spec.params.forEach((p) => knobGrid.append(buildKnob(spec.id, p, spec.knobFinish)));
      body.append(knobGrid);
    }

    const modEl = el('section.mr-mod', {
      className: 'mr-mod ' + finishClass + ' mr-mod-' + spec.id,
      'data-module': spec.id,
      'aria-label': spec.title,
    },
      el('span.mr-screw.tl', { 'aria-hidden': 'true' }),
      el('span.mr-screw.tr', { 'aria-hidden': 'true' }),
      el('span.mr-screw.bl', { 'aria-hidden': 'true' }),
      el('span.mr-screw.br', { 'aria-hidden': 'true' }),
      el('header.mr-mod-head', {},
        el('span.mr-mod-code', { text: spec.code || spec.id.toUpperCase() }),
        el('span.mr-mod-title', { text: spec.title })
      ),
      body,
      buildJackBay(spec)
    );

    return modEl;
  }

  /* ── Playable 2-Octave Mini-Keyboard Strip ── */
  function buildMiniKeyboard() {
    const blackOffsets = new Set([1, 3, 6, 8, 10]);
    const whiteCount = 15; // C3..C5 inclusive
    const whites = el('div.mr-kbd-whites');
    const blacks = el('div.mr-kbd-blacks');
    const keyEls = new Map();
    let pointerDown = false;
    let pointerHeldMidi = null;

    const triggerNoteOn = (midi, velocity) => {
      const keyEl = keyEls.get(midi);
      if (keyEl) keyEl.classList.add('is-active');
      if (!activeMidiNotes.has(midi)) {
        activeMidiNotes.add(midi);
        const audio = getAudio();
        if (audio && typeof audio.noteOn === 'function') {
          audio.noteOn(midi, velocity != null ? velocity : 0.85);
        }
        flashMidiLed();
      }
    };

    const triggerNoteOff = (midi) => {
      const keyEl = keyEls.get(midi);
      if (keyEl) keyEl.classList.remove('is-active');
      if (activeMidiNotes.has(midi)) {
        activeMidiNotes.delete(midi);
        const audio = getAudio();
        if (audio && typeof audio.noteOff === 'function') {
          audio.noteOff(midi);
        }
      }
    };

    const releaseAllNotes = () => {
      Array.from(activeMidiNotes).forEach((m) => triggerNoteOff(m));
    };

    let whiteIdx = 0;
    for (let midi = KEYBOARD_MIN_MIDI; midi <= KEYBOARD_MAX_MIDI; midi++) {
      const pc = midi % 12;
      const isBlack = blackOffsets.has(pc);
      const name = midiToName(midi);

      const bindKeyPointer = (btn) => {
        btn.addEventListener('pointerdown', (e) => {
          if (e.button !== 0) return;
          e.preventDefault();
          pointerDown = true;
          if (pointerHeldMidi !== null && pointerHeldMidi !== midi) {
            triggerNoteOff(pointerHeldMidi);
          }
          pointerHeldMidi = midi;
          triggerNoteOn(midi);
        });
        btn.addEventListener('pointerenter', () => {
          if (!pointerDown) return;
          if (pointerHeldMidi !== null && pointerHeldMidi !== midi) {
            triggerNoteOff(pointerHeldMidi);
          }
          pointerHeldMidi = midi;
          triggerNoteOn(midi);
        });
      };

      if (!isBlack) {
        const keyBtn = el('button.mr-kbd-key.is-white', {
          type: 'button',
          'data-midi': String(midi),
          'aria-label': 'Play ' + name,
        }, pc === 0 ? el('span.mr-kbd-lbl', { text: name }) : null);
        bindKeyPointer(keyBtn);
        keyEls.set(midi, keyBtn);
        whites.append(keyBtn);
        whiteIdx += 1;
      } else {
        const leftPct = ((whiteIdx - 0.34) / whiteCount) * 100;
        const widthPct = (0.68 / whiteCount) * 100;
        const keyBtn = el('button.mr-kbd-key.is-black', {
          type: 'button',
          'data-midi': String(midi),
          'aria-label': 'Play ' + name,
          style: { left: leftPct.toFixed(3) + '%', width: widthPct.toFixed(3) + '%' },
        });
        bindKeyPointer(keyBtn);
        keyEls.set(midi, keyBtn);
        blacks.append(keyBtn);
      }
    }

    const onGlobalUp = () => {
      if (!pointerDown) return;
      pointerDown = false;
      if (pointerHeldMidi !== null) {
        triggerNoteOff(pointerHeldMidi);
        pointerHeldMidi = null;
      }
    };
    if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
      window.addEventListener('pointerup', onGlobalUp);
      window.addEventListener('pointercancel', onGlobalUp);
      cleanups.push(() => {
        window.removeEventListener('pointerup', onGlobalUp);
        window.removeEventListener('pointercancel', onGlobalUp);
      });
    }

    const octLabel = el('span.mr-kbd-oct', { text: 'C3–C5' });
    const panicBtn = el('button.mr-kbd-panic', {
      type: 'button',
      'aria-label': 'All notes off',
      text: 'PANIC',
      onclick: () => {
        releaseAllNotes();
        showStatusNotice('All modular voices released');
      },
    });

    uiRefs.keyEls = keyEls;
    uiRefs.triggerNoteOn = triggerNoteOn;
    uiRefs.triggerNoteOff = triggerNoteOff;
    uiRefs.releaseAllNotes = releaseAllNotes;
    uiRefs.kbdOctLabel = octLabel;

    const kbdEl = el('div.mr-kbd', {
      role: 'region',
      'aria-label': 'Playable mini-keyboard C3 to C5',
      hidden: true,
    },
      el('div.mr-kbd-meta', {},
        el('span.mr-kbd-title', { text: 'AUDITION KBD' }),
        octLabel,
        el('span.mr-kbd-hint', { text: 'Click/drag or QWERTY A–K' }),
        panicBtn
      ),
      el('div.mr-kbd-bed', {}, whites, blacks)
    );
    uiRefs.kbdStrip = kbdEl;
    return kbdEl;
  }

  function flashMidiLed() {
    const now = typeof performance !== 'undefined' ? performance.now() : Date.now();
    midiFlashUntil = now + 150;
    if (uiRefs && uiRefs.midiLed) uiRefs.midiLed.classList.add('is-active');
  }

  /* ── Top Eurorack Toolbar & Inline Popovers ── */
  function buildToolbar() {
    const audio = getAudio();

    const pilotLamp = el('span.mr-pilot-lamp', { 'aria-hidden': 'true' });
    const powerStateEl = el('span.mr-power-state', { text: 'OFF' });
    const powerBtn = el('button.mr-tb-btn.mr-power-btn', {
      type: 'button',
      'aria-label': 'Audio Engine Power',
      'aria-pressed': 'false',
      onclick: () => {
        const a = getAudio();
        if (!a) return;
        const running = typeof a.isRunning === 'function' && a.isRunning();
        if (running) {
          if (typeof a.stopAudio === 'function') a.stopAudio();
        } else {
          if (typeof a.startAudio === 'function') a.startAudio();
        }
        refreshTransportUI();
      },
    }, pilotLamp, el('span.mr-tb-lbl', { text: 'POWER' }), powerStateEl);

    const playBtnLabel = el('span.mr-play-lbl', { text: 'PLAY' });
    const playBtn = el('button.mr-tb-btn.mr-play-btn', {
      type: 'button',
      'aria-label': 'Sequencer Play or Stop',
      'aria-pressed': 'false',
      onclick: () => {
        const a = getAudio();
        if (!a) return;
        const next = !(typeof a.isPlaying === 'function' && a.isPlaying());
        if (typeof a.setPlaying === 'function') a.setPlaying(next);
        refreshTransportUI();
      },
    }, el('span.mr-play-dot'), playBtnLabel);

    const bpmVal = el('span.mr-bpm-val', { text: String(Math.round(Number(safeGetParam('seq', 'bpm', 120)) || 120)) });
    const stepBpm = (delta) => {
      const cur = Number(safeGetParam('seq', 'bpm', 120)) || 120;
      const next = clamp(cur + delta, 40, 240);
      safeSetParam('seq', 'bpm', next, true);
      bpmVal.textContent = String(Math.round(next));
      uiRefs.knobs.forEach((km) => {
        if (km.modId === 'seq' && km.paramId === 'bpm') refreshKnobDisplay(km, next);
      });
    };

    const bpmWrap = el('div.mr-bpm-wrap', { 'aria-label': 'Sequencer Tempo' },
      el('button.mr-bpm-step', { type: 'button', 'aria-label': 'Decrease BPM', text: '−', onclick: () => stepBpm(-1) }),
      el('span.mr-bpm-readout', {}, bpmVal, el('span.mr-bpm-unit', { text: 'BPM' })),
      el('button.mr-bpm-step', { type: 'button', 'aria-label': 'Increase BPM', text: '+', onclick: () => stepBpm(1) })
    );

    const syncBtn = el('button.mr-tb-btn.mr-sync-btn', {
      type: 'button',
      'aria-label': 'Sync to HypnoMix Studio transport',
      'aria-pressed': studioSync ? 'true' : 'false',
      text: 'SYNC',
      onclick: () => {
        studioSync = !studioSync;
        syncBtn.classList.toggle('on', studioSync);
        syncBtn.setAttribute('aria-pressed', studioSync ? 'true' : 'false');
        if (studioSync) syncWithStudioTransport();
      },
    });

    const midiLed = el('span.mr-midi-led', { title: 'Live MIDI Input', 'aria-label': 'MIDI input indicator' },
      el('span.mr-midi-dot'),
      el('span.mr-midi-lbl', { text: 'MIDI' })
    );

    const kbdToggleBtn = el('button.mr-tb-btn.mr-kbd-toggle-btn', {
      type: 'button',
      'aria-label': 'Toggle audition keyboard',
      'aria-pressed': 'false',
      title: 'Show or hide the playable mini-keyboard (QWERTY A–K always works)',
      text: 'Keys',
      onclick: () => {
        setKeyboardVisible(!!(uiRefs && uiRefs.kbdStrip && uiRefs.kbdStrip.hidden));
      },
    });

    // Preset controls & non-blocking inline Save / Paste bars
    const presetSelect = el('select.mr-preset-select', { 'aria-label': 'Select patch preset' });
    presetSelect.addEventListener('change', () => {
      const a = getAudio();
      const id = presetSelect.value;
      if (a && typeof a.loadPreset === 'function') a.loadPreset(id);
      if (uiRefs && uiRefs.userPresetIds) {
        uiRefs.delPresetBtn.disabled = !uiRefs.userPresetIds.has(id);
      }
      refreshAllControlsFromAudio();
      pushHistorySnapshot();
    });

    const inlineBar = el('div.mr-inline-bar', { hidden: true });
    const presetNameInput = el('input.mr-inline-input', {
      type: 'text',
      placeholder: 'New preset name…',
      'aria-label': 'Preset name',
    });
    const importTextarea = el('textarea.mr-inline-textarea', {
      rows: '3',
      placeholder: 'Paste exported modular patch JSON…',
      'aria-label': 'Patch JSON input',
    });

    const closeInlineBar = () => {
      inlineBar.hidden = true;
      while (inlineBar.firstChild) inlineBar.removeChild(inlineBar.firstChild);
    };

    const openSavePresetBar = () => {
      closeInlineBar();
      presetNameInput.value = '';
      const commitSave = () => {
        const name = presetNameInput.value.trim();
        if (!name) return;
        const a = getAudio();
        if (a && typeof a.saveUserPreset === 'function') {
          const saved = a.saveUserPreset(name);
          refreshPresetsDropdown();
          const savedId = saved && typeof saved === 'object' ? (saved.id || name) : (saved || name);
          const opts = Array.from(presetSelect.options || presetSelect.children || []);
          if (opts.some((o) => o.value === savedId)) {
            presetSelect.value = savedId;
          }
          uiRefs.delPresetBtn.disabled = false;
        }
        closeInlineBar();
        showStatusNotice('Saved preset "' + name + '"');
      };
      presetNameInput.onkeydown = (e) => {
        if (e.key === 'Enter') { e.preventDefault(); commitSave(); }
        else if (e.key === 'Escape') { e.preventDefault(); closeInlineBar(); }
      };
      inlineBar.append(
        el('span.mr-inline-lbl', { text: 'Save Preset:' }),
        presetNameInput,
        el('button.mr-tb-btn.is-accent', { type: 'button', text: 'Confirm', onclick: commitSave }),
        el('button.mr-tb-btn', { type: 'button', text: 'Cancel', onclick: closeInlineBar })
      );
      inlineBar.hidden = false;
      if (typeof presetNameInput.focus === 'function') presetNameInput.focus();
    };

    const openImportBar = () => {
      closeInlineBar();
      importTextarea.value = '';
      const commitPaste = () => {
        const raw = importTextarea.value.trim();
        if (!raw) return;
        const a = getAudio();
        if (a && typeof a.importJSON === 'function') {
          try {
            a.importJSON(raw);
            refreshAllControlsFromAudio();
            pushHistorySnapshot();
            closeInlineBar();
            showStatusNotice('Imported modular patch JSON');
          } catch (err) {
            showStatusNotice('Invalid patch JSON: ' + (err && err.message ? err.message : 'parse error'));
          }
        }
      };
      inlineBar.append(
        el('span.mr-inline-lbl', { text: 'Import JSON:' }),
        importTextarea,
        el('button.mr-tb-btn.is-accent', { type: 'button', text: 'Load JSON', onclick: commitPaste }),
        el('button.mr-tb-btn', { type: 'button', text: 'Choose File…', onclick: () => fileInput.click() }),
        el('button.mr-tb-btn', { type: 'button', text: 'Cancel', onclick: closeInlineBar })
      );
      inlineBar.hidden = false;
      if (typeof importTextarea.focus === 'function') importTextarea.focus();
    };

    const savePresetBtn = el('button.mr-tb-btn.mr-save-preset-btn', {
      type: 'button',
      'aria-label': 'Save user preset',
      text: 'Save',
      onclick: openSavePresetBar,
    });

    const delPresetBtn = el('button.mr-tb-btn.mr-del-preset-btn', {
      type: 'button',
      'aria-label': 'Delete user preset',
      title: 'Delete selected user preset',
      disabled: true,
      text: 'Del',
      onclick: () => {
        const a = getAudio();
        const id = presetSelect.value;
        if (!id || !uiRefs.userPresetIds || !uiRefs.userPresetIds.has(id)) return;
        if (a && typeof a.deleteUserPreset === 'function') a.deleteUserPreset(id);
        refreshPresetsDropdown();
        showStatusNotice('Deleted preset');
      },
    });

    const exportBtn = el('button.mr-tb-btn.mr-export-btn', {
      type: 'button',
      'aria-label': 'Export patch JSON',
      text: 'Export',
      onclick: () => {
        const a = getAudio();
        const json = a && typeof a.exportJSON === 'function'
          ? a.exportJSON()
          : JSON.stringify(safeGetState(), null, 2);
        try {
          if (typeof navigator !== 'undefined' && navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
            Promise.resolve(navigator.clipboard.writeText(json)).catch(() => {});
          }
        } catch (_) {}
        try {
          if (typeof Blob !== 'undefined' && typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function') {
            const blob = new Blob([json], { type: 'application/json' });
            const url = URL.createObjectURL(blob);
            const link = el('a', { href: url, download: 'hypnomix-modular-patch.json', hidden: true });
            if (document.body) document.body.append(link);
            if (typeof link.click === 'function') link.click();
            link.remove();
            setTimeout(() => { try { URL.revokeObjectURL(url); } catch (_) {} }, 500);
          }
        } catch (_) {}
        showStatusNotice('Patch JSON exported & copied');
      },
    });

    const fileInput = el('input.mr-import-file', {
      type: 'file',
      accept: '.json,application/json',
      hidden: true,
      'aria-label': 'Import patch JSON file',
    });
    fileInput.addEventListener('change', () => {
      const f = fileInput.files && fileInput.files[0];
      if (!f) return;
      if (typeof f.text === 'function') {
        f.text().then((txt) => {
          const a = getAudio();
          if (a && typeof a.importJSON === 'function') {
            a.importJSON(txt);
            refreshAllControlsFromAudio();
            pushHistorySnapshot();
            closeInlineBar();
            showStatusNotice('Imported ' + (f.name || 'patch'));
          }
        }).catch(() => showStatusNotice('Could not read JSON file'));
      }
      fileInput.value = '';
    });

    const importBtn = el('button.mr-tb-btn.mr-import-btn', {
      type: 'button',
      'aria-label': 'Import patch JSON',
      text: 'Import',
      onclick: openImportBar,
    });

    // Undo / Redo
    const undoBtn = el('button.mr-tb-btn.mr-undo-btn', {
      type: 'button',
      'aria-label': 'Undo patch change',
      disabled: true,
      text: 'Undo',
      onclick: () => undo(),
    });
    const redoBtn = el('button.mr-tb-btn.mr-redo-btn', {
      type: 'button',
      'aria-label': 'Redo patch change',
      disabled: true,
      text: 'Redo',
      onclick: () => redo(),
    });
    const histBadge = el('span.mr-history-badge', { title: 'History position (50-step stack)', text: '1/1' });

    // Cable Controls
    const opacityInput = el('input.mr-cable-opacity', {
      type: 'range',
      min: '0.15',
      max: '1',
      step: '0.05',
      value: '0.88',
      'aria-label': 'Cable opacity',
    });
    opacityInput.addEventListener('input', () => {
      if (cableOverlay && typeof cableOverlay.setOpacity === 'function') {
        cableOverlay.setOpacity(Number(opacityInput.value));
      }
    });

    const slackInput = el('input.mr-cable-slack', {
      type: 'range',
      min: '0',
      max: '1',
      step: '0.05',
      value: '0.45',
      'aria-label': 'Cable slack',
    });
    slackInput.addEventListener('input', () => {
      if (cableOverlay && typeof cableOverlay.setSlack === 'function') {
        cableOverlay.setSlack(Number(slackInput.value));
      }
    });

    const clearCablesBtn = el('button.mr-tb-btn.mr-clear-cables-btn', {
      type: 'button',
      'aria-label': 'Clear all patch cables',
      text: 'Clear Cables',
      onclick: () => {
        const a = getAudio();
        if (a && typeof a.clearCables === 'function') a.clearCables();
        updateOverlayLayout();
        pushHistorySnapshot();
      },
    });

    const statusNotice = el('span.mr-status-notice', { role: 'status', 'aria-live': 'polite', hidden: true });

    const followMidiSelect = el('select.mr-tb-select.mr-follow-midi-select', {
      'aria-label': 'Follow Song MIDI Track',
      title: 'Feed notes from any MIDI track in your song into the Modular Rack while the song plays',
      onfocus: () => refreshSongMidiTracks(),
      onchange: (e) => {
        setFollowMidiTrack(e.target.value);
      },
    }, el('option', { value: '', text: 'Follow MIDI: Off' }));

    const recSongLabel = el('span.mr-rec-song-lbl', { text: 'Rec to Song' });
    const recSongBtn = el('button.mr-tb-btn.mr-rec-song-btn', {
      type: 'button',
      'aria-label': 'Record Modular Rack performance to a new Arrangement audio track',
      'aria-pressed': 'false',
      title: 'Capture your live Modular Rack knob & cable performance as a stereo WAV clip on a new Arrangement track',
      onclick: () => { toggleRecordToSong(); },
    }, el('span.mr-rec-dot', { 'aria-hidden': 'true' }), recSongLabel);

    async function loadNativeSynthOnTrack() {
      if (HX.mpeSynth && typeof HX.mpeSynth.loadNativeEngineOnTrack === 'function') {
        const ok = await HX.mpeSynth.loadNativeEngineOnTrack();
        if (ok) return true;
      }
      const sess = HX.S && HX.S.session;
      const tracks = (sess && sess.tracks) || [];
      let t = (HX.track && HX.S && HX.S.ui && HX.track(HX.S.ui.trackId)) || null;
      if (!t || t.kind !== 'midi' || t.isMaster || t.isReturn) {
        t = tracks.find((tr) => tr && tr.kind === 'midi' && !tr.isMaster && !tr.isReturn) || null;
      }
      if (!t && typeof HX.addTrack === 'function') {
        await Promise.resolve(HX.addTrack('midi')).catch(() => {});
        const updated = (HX.S && HX.S.session && HX.S.session.tracks) || [];
        t = updated.slice().reverse().find((tr) => tr && tr.kind === 'midi') || null;
      }
      if (!t) {
        if (HX.toast) HX.toast('Add or select a MIDI track first to load native hx-synth');
        return false;
      }
      const desc = { name: 'hx-synth', pluginId: 'hx-synth', uniqueId: 'hx-synth', type: 'CLAP', format: 'CLAP', isInstrument: true };
      if (typeof HX.insertPlugin === 'function') await HX.insertPlugin(t, desc);
      else if (HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function') {
        await HX.mcp.call('plugin_add', { id: t.id, pluginId: 'hx-synth', uniqueId: 'hx-synth', type: 'CLAP' });
      }
      if (HX.toast) HX.toast('Loaded Native Engine hx-synth on ' + t.name);
      return true;
    }

    const engineConnected = !!(HX.mcp && HX.mcp.connected);
    const audioModeBadge = el('span.hx-engine-badge' + (engineConnected ? '.is-bridge' : '.is-webaudio'), {
      title: engineConnected ? 'WebAudio Modular Rack — Engine connected for track bounce & native hx-synth' : 'WebAudio Modular Rack — standalone browser DSP synthesis',
      text: engineConnected ? 'WebAudio · Engine Ready' : 'WebAudio Synth',
    });
    const loadNativeBtn = el('button.mr-tb-btn.hx-load-native-btn', {
      type: 'button',
      'aria-label': 'Load Native Engine hx-synth on Track',
      title: 'Insert the native real-time engine synthesizer (hx-synth) onto the selected MIDI track',
      onclick: () => { loadNativeSynthOnTrack(); },
      text: '+ Load Native hx-synth',
    });

    const toolbar = el('header.mr-toolbar', { role: 'toolbar', 'aria-label': 'Modular Rack Controls' },
      el('div.mr-tb-group.is-power', {}, powerBtn, playBtn, bpmWrap, syncBtn, midiLed, kbdToggleBtn),
      el('div.mr-tb-group.is-song-io', {}, followMidiSelect, recSongBtn, audioModeBadge, loadNativeBtn),
      el('div.mr-tb-group.is-presets', {}, presetSelect, savePresetBtn, delPresetBtn, exportBtn, importBtn, fileInput),
      el('div.mr-tb-group.is-history', {}, undoBtn, redoBtn, histBadge),
      el('div.mr-tb-group.is-cables', {},
        el('label.mr-tb-slider', {}, el('span', { text: 'Opacity' }), opacityInput),
        el('label.mr-tb-slider', {}, el('span', { text: 'Slack' }), slackInput),
        clearCablesBtn
      ),
      statusNotice
    );

    uiRefs.powerBtn = powerBtn;
    uiRefs.pilotLamp = pilotLamp;
    uiRefs.powerStateEl = powerStateEl;
    uiRefs.playBtn = playBtn;
    uiRefs.playBtnLabel = playBtnLabel;
    uiRefs.bpmVal = bpmVal;
    uiRefs.syncBtn = syncBtn;
    uiRefs.midiLed = midiLed;
    uiRefs.kbdToggleBtn = kbdToggleBtn;
    uiRefs.followMidiSelect = followMidiSelect;
    uiRefs.recSongBtn = recSongBtn;
    uiRefs.recSongLabel = recSongLabel;
    uiRefs.presetSelect = presetSelect;
    uiRefs.delPresetBtn = delPresetBtn;
    uiRefs.undoBtn = undoBtn;
    uiRefs.redoBtn = redoBtn;
    uiRefs.histBadge = histBadge;
    uiRefs.opacityInput = opacityInput;
    uiRefs.slackInput = slackInput;
    uiRefs.statusNotice = statusNotice;
    uiRefs.inlineBar = inlineBar;

    return { toolbar, inlineBar, audio };
  }

  /* ── Follow Song MIDI Track & Record to Song Track ── */
  let followMidiTrackId = '';
  let followNotes = [];
  let followActiveNotes = new Set();
  let followLastBeat = null;
  let followTimer = null;
  let recToSongActive = false;
  let recToSongStartBeat = 0;
  let recToSongStartMs = 0;
  let recToSongTimer = null;
  let recToSongBusy = false;

  function currentSongBeat() {
    if (typeof HX.pos === 'function') {
      const b = Number(HX.pos());
      if (Number.isFinite(b) && b >= 0) return b;
    }
    if (HX.T) {
      if (HX.T.playing) {
        const bpm = Number(HX.S && HX.S.session && HX.S.session.tempo) || 120;
        const dt = Math.max(0, (performance.now() - (HX.T.anchorT || 0)) / 1000);
        return Math.max(0, (Number(HX.T.anchorBeat) || 0) + dt * (bpm / 60));
      }
      return Math.max(0, Number(HX.T.stopBeat || HX.T.anchorBeat || 0));
    }
    return 0;
  }

  function listSongMidiTracks() {
    const tracks = (HX.S && HX.S.session && Array.isArray(HX.S.session.tracks)) ? HX.S.session.tracks : [];
    return tracks.filter((tr) => {
      if (!tr || tr.isMaster || tr.isReturn) return false;
      const kind = String(tr.kind || tr.type || '').toLowerCase();
      if (kind === 'midi') return true;
      return Array.isArray(tr.clips) && tr.clips.some((c) => c && Array.isArray(c.notes) && c.notes.length > 0);
    });
  }

  function refreshSongMidiTracks() {
    if (!uiRefs || !uiRefs.followMidiSelect) return;
    const sel = uiRefs.followMidiSelect;
    const prev = followMidiTrackId || sel.value || '';
    const midiTracks = listSongMidiTracks();
    while (sel.firstChild) sel.removeChild(sel.firstChild);
    sel.append(el('option', { value: '', text: 'Follow MIDI: Off' }));
    let stillPresent = false;
    midiTracks.forEach((tr) => {
      const id = String(tr.id);
      if (id === prev) stillPresent = true;
      sel.append(el('option', { value: id, text: 'Follow: ' + (tr.name || ('MIDI ' + id)) }));
    });
    if (stillPresent) {
      sel.value = prev;
    } else if (followMidiTrackId) {
      followMidiTrackId = '';
      followNotes = [];
      releaseFollowedNotes();
      sel.value = '';
    }
  }

  function releaseFollowedNotes() {
    if (!followActiveNotes.size) return;
    const audio = getAudio();
    followActiveNotes.forEach((pitch) => {
      if (uiRefs && typeof uiRefs.triggerNoteOff === 'function') uiRefs.triggerNoteOff(pitch);
      else if (audio && typeof audio.noteOff === 'function') audio.noteOff(pitch);
    });
    followActiveNotes.clear();
  }

  function normalizeTrackNotes(rawNotes, clipStartBeat) {
    const offset = Number(clipStartBeat) || 0;
    const out = [];
    for (let i = 0; i < rawNotes.length; i++) {
      const n = rawNotes[i];
      if (!n || typeof n !== 'object') continue;
      const pitch = clamp(Math.round(Number(n.pitch != null ? n.pitch : (n.note != null ? n.note : 60))), 0, 127);
      const rawStart = n.startRegionBeats != null ? Number(n.startRegionBeats) : Number(n.start != null ? n.start : 0);
      const startBeat = Math.max(0, (n.absolute ? rawStart : (offset + rawStart)));
      const dur = Math.max(0.03, Number(n.lengthBeats != null ? n.lengthBeats : (n.dur != null ? n.dur : (n.len != null ? n.len : 0.25))));
      let vel = Number(n.velocity != null ? n.velocity : (n.vel != null ? n.vel : 0.85));
      if (vel > 1) vel = clamp(vel / 127, 0.05, 1);
      else vel = clamp(vel, 0.05, 1);
      out.push({ pitch, startBeat, endBeat: startBeat + dur, velocity: vel });
    }
    out.sort((a, b) => a.startBeat - b.startBeat);
    return out;
  }

  async function loadFollowedTrackNotes(trackId) {
    const midiTracks = listSongMidiTracks();
    const tr = midiTracks.find((t) => String(t.id) === String(trackId));
    if (!tr) return [];
    const clips = Array.isArray(tr.clips) ? tr.clips : [];
    const canQueryMidi = !!(HX.mcp && HX.mcp.connected && (!HX.mcp.tools || HX.mcp.tools.includes('midi_note_list')));
    const collected = [];
    for (let i = 0; i < clips.length; i++) {
      const clip = clips[i];
      if (!clip) continue;
      const clipStart = Number(clip.start || 0);
      if (Array.isArray(clip.notes) && clip.notes.length) {
        collected.push(...normalizeTrackNotes(clip.notes, clipStart));
      } else if (canQueryMidi && clip.id != null) {
        try {
          const r = await HX.mcp.call('midi_note_list', { regionId: String(clip.id) }, { quiet: true });
          const raw = (r && (r.notes || r.items)) || [];
          if (Array.isArray(raw) && raw.length) {
            collected.push(...normalizeTrackNotes(raw, clipStart));
          }
        } catch (_) {}
      }
    }
    collected.sort((a, b) => a.startBeat - b.startBeat);
    return collected;
  }

  function stepFollowMidi(explicitBeat) {
    if (!followMidiTrackId || !followNotes.length) return 0;
    const isPlaying = explicitBeat != null ? true : !!(HX.T && HX.T.playing);
    if (!isPlaying) {
      if (followActiveNotes.size) releaseFollowedNotes();
      followLastBeat = null;
      return 0;
    }
    const curBeat = explicitBeat != null ? Number(explicitBeat) : currentSongBeat();
    if (!Number.isFinite(curBeat)) return 0;

    // Handle initial start or loop wrap / seek backwards
    if (followLastBeat == null || curBeat < followLastBeat - 0.001) {
      releaseFollowedNotes();
      followLastBeat = Math.max(0, curBeat - 0.0001);
    }
    const prevBeat = followLastBeat;
    followLastBeat = curBeat;

    const audio = getAudio();
    let triggered = 0;

    // 1. Release notes whose endBeat fell in (prevBeat, curBeat]
    for (let i = 0; i < followNotes.length; i++) {
      const n = followNotes[i];
      if (n.endBeat > prevBeat && n.endBeat <= curBeat && followActiveNotes.has(n.pitch)) {
        followActiveNotes.delete(n.pitch);
        if (uiRefs && typeof uiRefs.triggerNoteOff === 'function') uiRefs.triggerNoteOff(n.pitch);
        else if (audio && typeof audio.noteOff === 'function') audio.noteOff(n.pitch);
      }
    }
    // 2. Trigger notes whose startBeat fell in (prevBeat, curBeat]
    for (let i = 0; i < followNotes.length; i++) {
      const n = followNotes[i];
      if (n.startBeat > prevBeat && n.startBeat <= curBeat && n.endBeat > curBeat) {
        followActiveNotes.add(n.pitch);
        if (uiRefs && typeof uiRefs.triggerNoteOn === 'function') uiRefs.triggerNoteOn(n.pitch, n.velocity);
        else if (audio && typeof audio.noteOn === 'function') audio.noteOn(n.pitch, n.velocity);
        triggered += 1;
      }
    }
    return triggered;
  }

  function startFollowLoop() {
    if (followTimer) return;
    followTimer = setInterval(() => {
      if (!followMidiTrackId) { stopFollowLoop(); return; }
      stepFollowMidi();
    }, 16);
    if (followTimer && typeof followTimer.unref === 'function') followTimer.unref();
  }

  function stopFollowLoop() {
    if (followTimer) { clearInterval(followTimer); followTimer = null; }
    followLastBeat = null;
    releaseFollowedNotes();
  }

  async function setFollowMidiTrack(trackId) {
    const nextId = String(trackId || '').trim();
    releaseFollowedNotes();
    followLastBeat = null;
    followMidiTrackId = nextId;
    if (uiRefs && uiRefs.followMidiSelect) uiRefs.followMidiSelect.value = nextId;
    if (!nextId) {
      followNotes = [];
      stopFollowLoop();
      showStatusNotice('Follow Song MIDI: Off');
      return { ok: true, trackId: '', noteCount: 0 };
    }
    const audio = getAudio();
    if (audio && typeof audio.startAudio === 'function' && (!audio.isRunning || !audio.isRunning())) {
      try { await audio.startAudio(); } catch (_) {}
      refreshTransportUI();
    }
    // Pause internal 16-step sequencer so the song's MIDI track drives the synth cleanly
    if (audio && typeof audio.setPlaying === 'function' && audio.isPlaying && audio.isPlaying()) {
      audio.setPlaying(false);
      refreshTransportUI();
    }
    followNotes = await loadFollowedTrackNotes(nextId);
    startFollowLoop();
    const tr = listSongMidiTracks().find((t) => String(t.id) === nextId);
    const label = (tr && tr.name) || ('Track ' + nextId);
    showStatusNotice('Following MIDI: ' + label + ' (' + followNotes.length + ' notes)');
    return { ok: true, trackId: nextId, noteCount: followNotes.length };
  }

  function formatRecTimer(ms) {
    const sec = Math.max(0, Math.floor(ms / 1000));
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return m + ':' + (s < 10 ? '0' : '') + s;
  }

  function refreshRecToSongUI() {
    if (!uiRefs || !uiRefs.recSongBtn) return;
    uiRefs.recSongBtn.classList.toggle('is-recording', recToSongActive);
    uiRefs.recSongBtn.setAttribute('aria-pressed', recToSongActive ? 'true' : 'false');
    uiRefs.recSongBtn.disabled = !!recToSongBusy;
    if (uiRefs.recSongLabel) {
      if (recToSongBusy) uiRefs.recSongLabel.textContent = 'Saving…';
      else if (recToSongActive) uiRefs.recSongLabel.textContent = 'Stop & Drop ' + formatRecTimer(Date.now() - recToSongStartMs);
      else uiRefs.recSongLabel.textContent = 'Rec to Song';
    }
  }

  async function startRecordToSong() {
    const audio = getAudio();
    if (!audio || typeof audio.startRecording !== 'function') {
      showStatusNotice('Modular recorder unavailable');
      return { ok: false, error: 'Recorder unavailable' };
    }
    recToSongStartBeat = currentSongBeat();
    recToSongStartMs = Date.now();
    const res = await audio.startRecording({ startBeat: recToSongStartBeat });
    if (!res || !res.ok) {
      showStatusNotice('Could not start Modular recording');
      return res || { ok: false };
    }
    recToSongActive = true;
    refreshTransportUI();
    refreshRecToSongUI();
    if (recToSongTimer) clearInterval(recToSongTimer);
    recToSongTimer = setInterval(refreshRecToSongUI, 250);
    if (recToSongTimer && typeof recToSongTimer.unref === 'function') recToSongTimer.unref();

    // Auto-start song playback when following a MIDI track or synced so the user can jam right away
    if ((followMidiTrackId || studioSync) && HX.T && !HX.T.playing && typeof HX.play === 'function') {
      try { HX.play(); } catch (_) {}
    }
    const barNum = Math.floor(recToSongStartBeat / 4) + 1;
    showStatusNotice('Recording Modular Rack from Bar ' + barNum + '…');
    return { ok: true, recording: true, startBeat: recToSongStartBeat };
  }

  async function stopRecordToSong() {
    const audio = getAudio();
    if (!recToSongActive || !audio || typeof audio.stopRecording !== 'function') {
      return { ok: false, error: 'Not recording' };
    }
    recToSongActive = false;
    if (recToSongTimer) { clearInterval(recToSongTimer); recToSongTimer = null; }
    recToSongBusy = true;
    refreshRecToSongUI();

    try {
      const cap = audio.stopRecording();
      if (!cap || !cap.ok) {
        showStatusNotice('Recording failed to capture audio');
        return { ok: false, error: (cap && cap.error) || 'capture failed' };
      }
      const bpm = Number(HX.S && HX.S.session && HX.S.session.tempo) || 120;
      const startBeat = Number.isFinite(Number(cap.startBeat)) ? Number(cap.startBeat) : recToSongStartBeat;
      const durationBeats = Math.max(0.25, (cap.durationSec || 0.25) * (bpm / 60));
      const barNum = Math.floor(startBeat / 4) + 1;
      const takeName = 'Modular_Take_Bar' + barNum;

      let savedPath = '';
      if (HX.api && typeof HX.api.post === 'function') {
        try {
          const saved = await HX.api.post('/api/daw/modular-recording', {
            wav_base64: cap.base64,
            name: takeName,
            start_beat: startBeat,
            bpm,
          });
          if (saved && saved.ok && saved.path) savedPath = saved.path;
        } catch (_) {}
      }

      if (savedPath && HX.mcp && HX.mcp.connected && typeof HX.importAudio === 'function') {
        await HX.importAudio([savedPath], { beat: startBeat });
        const msg = 'Recorded ' + cap.durationSec.toFixed(1) + 's Modular take → Arrangement at Bar ' + barNum;
        showStatusNotice(msg);
        if (typeof HX.toast === 'function') HX.toast(msg, 4000);
        return { ok: true, imported: 'engine', path: savedPath, startBeat, durationSec: cap.durationSec };
      }

      // Offline / mock Arrangement fallback: add local audio track + clip directly into HX.S.session.tracks
      if (HX.S && HX.S.session && Array.isArray(HX.S.session.tracks)) {
        let audioUrl = '';
        if (typeof Blob !== 'undefined' && typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function' && cap.wavBytes) {
          audioUrl = URL.createObjectURL(new Blob([cap.wavBytes], { type: 'audio/wav' }));
        }
        const trackId = 'modular-rec-' + Date.now();
        const clipId = 'clip-' + trackId;
        HX.S.session.tracks.push({
          id: trackId,
          name: 'Modular Rack Take',
          kind: 'audio',
          type: 'audio',
          color: '#f5a623',
          mute: false,
          solo: false,
          gain: 0,
          pan: 0,
          clips: [{
            id: clipId,
            name: takeName + '.wav',
            start: startBeat,
            len: durationBeats,
            path: savedPath || '',
            audioUrl,
            source: 'modular-rack',
          }],
        });
        if (typeof HX.emit === 'function') {
          HX.emit('tracks-change');
          HX.emit('session-change');
        }
        const msg = 'Recorded ' + cap.durationSec.toFixed(1) + 's Modular take → Arrangement track at Bar ' + barNum;
        showStatusNotice(msg);
        if (typeof HX.toast === 'function') HX.toast(msg, 4000);
        return { ok: true, imported: 'local', trackId, path: savedPath, startBeat, durationSec: cap.durationSec };
      }

      showStatusNotice('Recorded ' + cap.durationSec.toFixed(1) + 's WAV' + (savedPath ? ' (' + savedPath + ')' : ''));
      return { ok: true, imported: 'wav', path: savedPath, startBeat, durationSec: cap.durationSec };
    } finally {
      recToSongBusy = false;
      refreshRecToSongUI();
    }
  }

  async function toggleRecordToSong() {
    if (recToSongBusy) return { ok: false, busy: true };
    if (recToSongActive) return stopRecordToSong();
    return startRecordToSong();
  }

  /* ── Studio Transport & MIDI Event Wiring ── */
  function syncWithStudioTransport() {
    if (followMidiTrackId) {
      if (HX.T && HX.T.playing) startFollowLoop();
      else {
        releaseFollowedNotes();
        followLastBeat = null;
      }
    }
    if (!studioSync) return;
    const S = HX.S;
    const audio = getAudio();
    if (!audio) return;
    if (S && S.session && Number.isFinite(Number(S.session.tempo))) {
      const bpm = clamp(Number(S.session.tempo), 40, 240);
      safeSetParam('seq', 'bpm', bpm, false);
      if (uiRefs && uiRefs.bpmVal) uiRefs.bpmVal.textContent = String(Math.round(bpm));
    }
    // Don't start internal 16-step sequencer if we are following a Song MIDI track
    if (!followMidiTrackId && HX.T && typeof audio.setPlaying === 'function') {
      audio.setPlaying(!!HX.T.playing);
      refreshTransportUI();
    }
  }

  function isModularViewActive() {
    if (!mounted || !rootEl) return false;
    if (HX.modularPlugin && typeof HX.modularPlugin.isOpen === 'function') {
      return HX.modularPlugin.isOpen();
    }
    const app = typeof document.getElementById === 'function' ? document.getElementById('app') : null;
    if (app && app.dataset && app.dataset.view) {
      return app.dataset.view === 'modular';
    }
    return rootEl.isConnected !== false;
  }

  function attachGlobalListeners() {
    const audio = getAudio();
    if (audio && typeof audio.on === 'function') {
      const onStep = (payload) => {
        const s = typeof payload === 'number' ? payload : (payload && (payload.step ?? payload.index));
        if (s != null && uiRefs) {
          uiRefs.activeSeqStep = Number(s);
          refreshSequencerSteps(uiRefs.activeSeqStep);
        }
      };
      const onTransport = () => refreshTransportUI();
      const onState = () => {
        if (!isApplyingHistory) refreshAllControlsFromAudio();
      };
      const onCables = () => {
        updateOverlayLayout();
      };
      const onMidi = () => flashMidiLed();

      audio.on('step', onStep);
      audio.on('play', onTransport);
      audio.on('stop', onTransport);
      audio.on('audio', onTransport);
      audio.on('state', onState);
      audio.on('preset', onState);
      audio.on('cables', onCables);
      audio.on('midi', onMidi);

      cleanups.push(() => {
        if (typeof audio.off === 'function') {
          audio.off('step', onStep);
          audio.off('play', onTransport);
          audio.off('stop', onTransport);
          audio.off('audio', onTransport);
          audio.off('state', onState);
          audio.off('preset', onState);
          audio.off('cables', onCables);
          audio.off('midi', onMidi);
        }
      });
    }

    if (typeof HX.on === 'function') {
      cleanups.push(HX.on('transport', () => syncWithStudioTransport()));
      cleanups.push(HX.on('tempo-change', () => syncWithStudioTransport()));
      cleanups.push(HX.on('session-change', () => refreshSongMidiTracks()));
      cleanups.push(HX.on('tracks-change', () => refreshSongMidiTracks()));
      cleanups.push(HX.on('scale', () => { if (uiRefs) uiRefs._crtFit = null; updateOverlayLayout(); }));
      cleanups.push(HX.on('zoom', () => { if (uiRefs) uiRefs._crtFit = null; updateOverlayLayout(); }));
      cleanups.push(HX.on('view', () => {
        if (isRackVisible()) {
          if (uiRefs) uiRefs._crtFit = null;
          if (typeof requestAnimationFrame === 'function') {
            requestAnimationFrame(() => { if (isRackVisible()) { renderCrtFrame(); startAnimLoop(); } });
          } else {
            renderCrtFrame();
            startAnimLoop();
          }
        } else {
          stopAnimLoop();
        }
      }));
      cleanups.push(HX.on('midi-note', (ev) => {
        if (!ev || !isModularViewActive() || !uiRefs) return;
        flashMidiLed();
        const note = Number(ev.note);
        if (!Number.isFinite(note)) return;
        if (ev.on) uiRefs.triggerNoteOn(note);
        else uiRefs.triggerNoteOff(note);
      }));
    }

    const onVisChange = () => {
      if (isRackVisible()) {
        renderCrtFrame();
        startAnimLoop();
      } else {
        stopAnimLoop();
      }
    };
    if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
      document.addEventListener('visibilitychange', onVisChange);
      cleanups.push(() => {
        if (typeof document.removeEventListener === 'function') {
          document.removeEventListener('visibilitychange', onVisChange);
        }
      });
    }

    const onKeyDown = (e) => {
      if (!e || e.defaultPrevented) return;
      if (!isModularViewActive()) return;
      if (HX.modalOpen && HX.modalOpen()) return;
      const target = e.target;
      const tag = target && target.tagName ? String(target.tagName).toUpperCase() : '';
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (target && target.isContentEditable)) {
        return;
      }

      const mod = !!(e.metaKey || e.ctrlKey);
      const key = String(e.key || '').toLowerCase();
      if (mod && !e.altKey && key === 'z') {
        e.preventDefault();
        if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
        if (typeof e.stopPropagation === 'function') e.stopPropagation();
        if (e.shiftKey) redo();
        else undo();
        return;
      }
      if (mod && !e.altKey && key === 'y') {
        e.preventDefault();
        if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
        if (typeof e.stopPropagation === 'function') e.stopPropagation();
        redo();
        return;
      }

      if (!mod && !e.altKey && !e.shiftKey) {
        if (e.code === 'KeyZ' || e.code === 'KeyX' || (e.code in QWERTY_NOTE_OFFSETS && uiRefs && uiRefs.triggerNoteOn)) {
          e.preventDefault();
          if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          if (e.repeat) return;
          if (e.code === 'KeyZ') {
            qwertyOctaveOffset = clamp(qwertyOctaveOffset - 1, -2, 2);
            if (uiRefs && uiRefs.kbdOctLabel) {
              uiRefs.kbdOctLabel.textContent = midiToName(KEYBOARD_MIN_MIDI + qwertyOctaveOffset * 12) + '–' + midiToName(KEYBOARD_MAX_MIDI + qwertyOctaveOffset * 12);
            }
            return;
          }
          if (e.code === 'KeyX') {
            qwertyOctaveOffset = clamp(qwertyOctaveOffset + 1, -2, 2);
            if (uiRefs && uiRefs.kbdOctLabel) {
              uiRefs.kbdOctLabel.textContent = midiToName(KEYBOARD_MIN_MIDI + qwertyOctaveOffset * 12) + '–' + midiToName(KEYBOARD_MAX_MIDI + qwertyOctaveOffset * 12);
            }
            return;
          }
          const midi = clamp(KEYBOARD_MIN_MIDI + qwertyOctaveOffset * 12 + QWERTY_NOTE_OFFSETS[e.code], 24, 108);
          uiRefs.triggerNoteOn(midi);
        }
      }
    };

    const onKeyUp = (e) => {
      if (!uiRefs || !uiRefs.triggerNoteOff) return;
      if (e.code in QWERTY_NOTE_OFFSETS) {
        const midi = clamp(KEYBOARD_MIN_MIDI + qwertyOctaveOffset * 12 + QWERTY_NOTE_OFFSETS[e.code], 24, 108);
        uiRefs.triggerNoteOff(midi);
      }
    };

    document.addEventListener('keydown', onKeyDown);
    document.addEventListener('keyup', onKeyUp);
    cleanups.push(() => {
      document.removeEventListener('keydown', onKeyDown);
      document.removeEventListener('keyup', onKeyUp);
    });
  }

  /* ── Public Lifecycle API ── */
  function mount(containerEl) {
    if (!containerEl) throw new Error('HX.modularRack.mount requires a container element');
    if (mounted) unmount();

    hostEl = containerEl;
    mounted = true;
    uiRefs = {
      knobs: [],
      switches: [],
      mixerChannels: [],
      seqCells: [],
      drumPads: Object.create(null),
      activeSeqStep: -1,
      userPresetIds: new Set(),
    };

    const audio = getAudio();
    const cables = getCablesApi();
    if (audio && typeof audio.init === 'function') {
      audio.init();
    }

    const specs = resolveModuleSpecs(audio);
    const { toolbar, inlineBar } = buildToolbar();

    const rowsEl = el('div.mr-rows', { role: 'region', 'aria-label': 'Eurorack Modules' });
    specs.forEach((spec) => rowsEl.append(buildModulePanel(spec)));

    const cableCanvas = el('canvas.mr-cable-canvas', {
      'aria-hidden': 'true',
    });

    const rackStage = el('div.mr-rack-stage', {}, rowsEl, cableCanvas);
    const rackBody = el('div.mr-rack-body', {}, rackStage);

    const kbdStrip = buildMiniKeyboard();

    const chassis = el('div.mr-chassis', {},
      el('div.mr-rail.mr-rail-top', { 'aria-hidden': 'true' }),
      toolbar,
      inlineBar,
      rackBody,
      kbdStrip,
      el('div.mr-rail.mr-rail-bot', { 'aria-hidden': 'true' })
    );

    const rackCase = el('div.mr-case', {},
      el('div.mr-cheek.mr-cheek-l', { 'aria-hidden': 'true' }),
      chassis,
      el('div.mr-cheek.mr-cheek-r', { 'aria-hidden': 'true' })
    );

    rootEl = el('div.mr-root', {}, rackCase);
    while (containerEl.firstChild) containerEl.removeChild(containerEl.firstChild);
    containerEl.append(rootEl);

    // Initialize 50-step Undo/Redo History seeded with current audio state
    historyCtrl = createHistoryAdapter(cables, safeGetState());
    refreshPresetsDropdown();
    refreshAllControlsFromAudio();

    // Wire 22-Node Verlet Patch Cable Overlay
    if (cables && typeof cables.createOverlay === 'function') {
      cableOverlay = cables.createOverlay(cableCanvas, rackStage, {
        audio,
        signalColors: cables.SIGNAL_COLORS || DEFAULT_SIGNAL_COLORS,
        opacity: Number(uiRefs.opacityInput.value),
        slack: Number(uiRefs.slackInput.value),
        getSignalLevel: (cable) => {
          const sig = audio && typeof audio.getSignalLevels === 'function'
            ? audio.getSignalLevels()
            : (audio && typeof audio.getTelemetryFast === 'function'
              ? audio.getTelemetryFast()
              : (audio && typeof audio.getTelemetry === 'function' ? audio.getTelemetry() : null));
          const map = sig && sig.signalLevels;
          if (map && cable) {
            const v = map[cable.id] ?? map[cable.from] ?? map[cable.to];
            if (Number.isFinite(v)) return v;
          }
          if (sig && (sig.playing || sig.running)) return cable && cable.type === 'gate' ? 0.55 : 0.4;
          return 0.22;
        },
        onConnect: (fromAddr, toAddr) => {
          if (audio && typeof audio.addCable === 'function') {
            const added = audio.addCable(fromAddr, toAddr);
            if (added) {
              pushHistorySnapshot();
              syncOverlayCables();
            }
          }
        },
        onDisconnect: (info) => {
          if (!audio) return;
          let changed = false;
          if (info && info.cable && info.cable.id && typeof audio.removeCable === 'function') {
            changed = !!audio.removeCable(info.cable.id);
          } else if (info && info.jack && typeof audio.removeCablesAtJack === 'function') {
            changed = !!audio.removeCablesAtJack(info.jack);
          }
          if (changed) {
            pushHistorySnapshot();
            syncOverlayCables();
          }
        },
        onChange: () => pushHistorySnapshot(),
        onPatchChange: () => pushHistorySnapshot(),
      });
      syncOverlayCables();
      if (typeof requestAnimationFrame === 'function') {
        requestAnimationFrame(() => {
          if (!mounted || !cableOverlay) return;
          if (typeof cableOverlay.updateJackPositions === 'function') cableOverlay.updateJackPositions();
          syncOverlayCables();
        });
      }
    }

    // Keep cable jack positions synchronized on resize & scroll
    if (typeof ResizeObserver === 'function') {
      resizeObs = new ResizeObserver(() => {
        if (uiRefs) uiRefs._crtFit = null;
        updateOverlayLayout();
        renderFilterCurve();
        renderCrtFrame();
      });
      resizeObs.observe(rackStage);
    }

    const onScroll = () => updateOverlayLayout();
    rackBody.addEventListener('scroll', onScroll, { passive: true });
    cleanups.push(() => rackBody.removeEventListener('scroll', onScroll));

    if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
      const onWinResize = () => {
        if (uiRefs) uiRefs._crtFit = null;
        updateOverlayLayout();
        renderFilterCurve();
      };
      window.addEventListener('resize', onWinResize);
      cleanups.push(() => window.removeEventListener('resize', onWinResize));
    }

    attachGlobalListeners();
    refreshSongMidiTracks();
    renderAdsrCurve();
    renderFilterCurve();
    renderCrtFrame();
    startAnimLoop();

    return rootEl;
  }

  function unmount() {
    if (!mounted) return;
    mounted = false;
    stopAnimLoop();
    stopFollowLoop();
    if (recToSongTimer) { clearInterval(recToSongTimer); recToSongTimer = null; }
    if (recToSongActive) {
      recToSongActive = false;
      const audio = getAudio();
      if (audio && typeof audio.stopRecording === 'function') {
        try { audio.stopRecording(); } catch (_) {}
      }
    }
    if (wheelTimer) { clearTimeout(wheelTimer); wheelTimer = null; }
    if (statusMsgTimer) { clearTimeout(statusMsgTimer); statusMsgTimer = null; }

    if (uiRefs && typeof uiRefs.releaseAllNotes === 'function') {
      uiRefs.releaseAllNotes();
    }

    if (resizeObs) {
      try { resizeObs.disconnect(); } catch (_) {}
      resizeObs = null;
    }

    if (cableOverlay) {
      if (typeof cableOverlay.destroy === 'function') cableOverlay.destroy();
      else if (typeof cableOverlay.dispose === 'function') cableOverlay.dispose();
      cableOverlay = null;
    }

    cleanups.forEach((fn) => {
      try { if (typeof fn === 'function') fn(); } catch (_) {}
    });
    cleanups = [];

    if (hostEl) {
      while (hostEl.firstChild) hostEl.removeChild(hostEl.firstChild);
    }
    hostEl = null;
    rootEl = null;
    uiRefs = null;
    historyCtrl = null;
  }

  function isMounted() {
    return mounted;
  }

  function getHistory() {
    return historyCtrl;
  }

  function applyHistorySnapshot(snap) {
    if (!snap) return false;
    const audio = getAudio();
    isApplyingHistory = true;
    try {
      if (audio && typeof audio.loadState === 'function') {
        audio.loadState(deepClone(snap));
      }
      refreshAllControlsFromAudio();
    } finally {
      isApplyingHistory = false;
    }
    return true;
  }

  function undo() {
    if (!historyCtrl || !historyCtrl.canUndo()) return false;
    const snap = historyCtrl.undo();
    return applyHistorySnapshot(snap);
  }

  function redo() {
    if (!historyCtrl || !historyCtrl.canRedo()) return false;
    const snap = historyCtrl.redo();
    return applyHistorySnapshot(snap);
  }

  function setKeyboardVisible(visible) {
    if (!uiRefs || !uiRefs.kbdStrip) return false;
    const show = !!visible;
    uiRefs.kbdStrip.hidden = !show;
    if (show) {
      if (typeof uiRefs.kbdStrip.removeAttribute === 'function') uiRefs.kbdStrip.removeAttribute('hidden');
    } else if (typeof uiRefs.kbdStrip.setAttribute === 'function') {
      uiRefs.kbdStrip.setAttribute('hidden', '');
    }
    if (uiRefs.kbdToggleBtn) {
      uiRefs.kbdToggleBtn.classList.toggle('on', show);
      uiRefs.kbdToggleBtn.setAttribute('aria-pressed', show ? 'true' : 'false');
    }
    if (typeof requestAnimationFrame === 'function') {
      requestAnimationFrame(() => updateOverlayLayout());
    } else {
      updateOverlayLayout();
    }
    return show;
  }

  function isKeyboardVisible() {
    return !!(uiRefs && uiRefs.kbdStrip && !uiRefs.kbdStrip.hidden);
  }

  HX.modularRack = {
    mount,
    unmount,
    getParam: safeGetParam,
    setParam: (modId, paramId, value) => safeSetParam(modId, paramId, value, false),
    isMounted,
    getHistory,
    undo,
    redo,
    setFollowMidiTrack,
    getFollowMidiTrack: () => followMidiTrackId,
    getFollowedNotes: () => followNotes.slice(),
    stepFollowMidi,
    refreshSongMidiTracks,
    toggleRecordToSong,
    isRecordingToSong: () => recToSongActive,
    setKeyboardVisible,
    isKeyboardVisible,
    loadNativeSynthOnTrack: async () => {
      if (HX.mpeSynth && typeof HX.mpeSynth.loadNativeEngineOnTrack === 'function') {
        return HX.mpeSynth.loadNativeEngineOnTrack();
      }
      return false;
    },
  };
})();
