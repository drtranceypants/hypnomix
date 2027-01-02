/* HypnoDAW · Synth Patch Lab: AI-adjustable HypnoBass / built-in synth patches as clean JSON.
 *
 * A Studio drawer over the synth patch routes (hypnomix/app/daw_synth_ipc.py):
 *  - preset selector (the curated built-in bank + the person's saved patches)
 *  - live Oscillator / Filter / Envelope / LFO / 4-Macro controls, clamped to the patch schema
 *  - Before / After A/B: "Before" is the patch as loaded (or as it was before the last agent tweak)
 *  - Save Reusable Patch (HOME/patches/<slug>.json on the app side)
 *  - the JSON of the patch and its changes, to copy into the Assistant or hand to an agent
 *
 * Nothing here plays sound, and the page is built with createElement / textContent only.
 *
 * API:
 *   HX.synthPatchAgent.open() / close() / toggle()
 *   HX.synthPatchAgent.loadBank()               -> Promise<{presets, saved}> (the built-in bank when offline)
 *   HX.synthPatchAgent.applyPatch(deltaOrPatch, { replace })
 *                                               -> { patch, before, changes }  a partial delta by default
 *   HX.synthPatchAgent.toggleAB(force?)         -> 'before' | 'after'
 *   HX.synthPatchAgent.savePatch(name?)         -> Promise<{ ok, id, ... }>
 *   HX.synthPatchAgent.selectPreset(id)         -> Promise<patch>
 *   HX.synthPatchAgent.getState()               -> a copy of what the drawer shows
 * Every change fires `hx:synth-patch-change` on window with getState() as its detail.
 */
(() => {
  'use strict';
  const HX = (window.HX = window.HX || {});

  const ROUTES = {
    list: '/api/daw/synth-patches',
    get: '/api/daw/synth-patches/get',
    tweak: '/api/daw/synth-patches/tweak',
    save: '/api/daw/synth-patches/save',
    delete: '/api/daw/synth-patches/delete',
  };
  const SECTIONS = ['osc', 'filter', 'env', 'lfo'];
  const SECTION_TITLES = { osc: 'Oscillator', filter: 'Filter', env: 'Envelope', lfo: 'LFO', macros: 'Macros' };
  const MACRO_IDS = ['macro1', 'macro2', 'macro3', 'macro4'];
  const SYNC_DIVS = ['1/1', '1/2', '1/4', '1/8', '1/8T', '1/16', '1/16T', '1/32'];

  /* The schema's sections as daw_synth_ipc.describe_schema() gives them (the app's copy wins once loaded). */
  const FALLBACK_SCHEMA = {
    osc: {
      waveform: { type: 'enum', values: ['sine', 'triangle', 'saw', 'square', 'pulse', 'supersaw', 'reese', 'fm', 'formant', 'wavetable'] },
      unison: { type: 'int', min: 1, max: 7 },
      detune_cents: { type: 'float', min: 0.0, max: 100.0 },
      sub_level: { type: 'float', min: 0.0, max: 1.0 },
      wt_pos: { type: 'float', min: 0.0, max: 1.0 },
      fm_amount: { type: 'float', min: 0.0, max: 1.0 },
    },
    filter: {
      type: { type: 'enum', values: ['lp', 'bp', 'hp', 'notch'] },
      cutoff_hz: { type: 'float', min: 20.0, max: 20000.0 },
      resonance: { type: 'float', min: 0.0, max: 1.0 },
      drive: { type: 'float', min: 0.0, max: 1.0 },
      env_amount: { type: 'float', min: -1.0, max: 1.0 },
    },
    env: {
      attack_ms: { type: 'float', min: 0.0, max: 10000.0 },
      decay_ms: { type: 'float', min: 0.0, max: 10000.0 },
      sustain: { type: 'float', min: 0.0, max: 1.0 },
      release_ms: { type: 'float', min: 0.0, max: 10000.0 },
    },
    lfo: {
      rate_hz: { type: 'float', min: 0.01, max: 40.0 },
      sync_div: { type: 'enum', values: SYNC_DIVS.slice(), nullable: true },
      depth: { type: 'float', min: 0.0, max: 1.0 },
      target: { type: 'enum', values: ['cutoff', 'pitch', 'wt_pos', 'amp'] },
      shape: { type: 'enum', values: ['sine', 'triangle', 'saw', 'square', 'random'] },
    },
  };

  function fbPatch(id, name, description, tags, osc, filter, env, lfo, macros) {
    return { schema: 1, id, name, engine: 'hypnobass', tags, description, osc, filter, env, lfo, macros };
  }
  function fbMacros(labels, values, targets) {
    const out = {};
    MACRO_IDS.forEach((mid, i) => {
      out[mid] = { value: values[i], label: labels[i], targets: [{ param: targets[i][0], amount: targets[i][1] }] };
    });
    return out;
  }
  /* The built-in bank, the same as daw_synth_ipc.BUILTIN_PATCHES (a test keeps the two equal). */
  const FALLBACK_PRESETS = [
    fbPatch('warm_sub', 'Warm Sub', 'Round, clean low end with a touch of drive: sits under any drop.', ['Bass', 'Sub'],
      { waveform: 'sine', unison: 1, detune_cents: 0, sub_level: 0.9, wt_pos: 0.05, fm_amount: 0 },
      { type: 'lp', cutoff_hz: 190, resonance: 0.18, drive: 0.15, env_amount: 0.25 },
      { attack_ms: 4, decay_ms: 350, sustain: 0.85, release_ms: 120 },
      { rate_hz: 2, sync_div: '1/4', depth: 0.1, target: 'cutoff', shape: 'sine' },
      fbMacros(['Body', 'Warmth', 'Tail', 'Drive'], [0.5, 0.4, 0.2, 0.15],
        [['osc.sub_level', 0.5], ['filter.cutoff_hz', 0.4], ['env.release_ms', 0.5], ['filter.drive', 0.6]])),
    fbPatch('acid_303', 'Acid Squelch Line', 'Resonant diode-style squelch with a snappy filter envelope.', ['Acid', 'Mono'],
      { waveform: 'saw', unison: 1, detune_cents: 0, sub_level: 0.2, wt_pos: 0.3, fm_amount: 0 },
      { type: 'lp', cutoff_hz: 340, resonance: 0.8, drive: 0.52, env_amount: 0.65 },
      { attack_ms: 2, decay_ms: 220, sustain: 0.3, release_ms: 90 },
      { rate_hz: 2, sync_div: '1/16', depth: 0.15, target: 'cutoff', shape: 'saw' },
      fbMacros(['Squelch', 'Accent', 'Decay', 'Grit'], [0.6, 0.5, 0.3, 0.5],
        [['filter.resonance', 0.6], ['filter.env_amount', 0.7], ['env.decay_ms', 0.6], ['filter.drive', 0.6]])),
    fbPatch('reese_neuro', 'Neuro Reese Wall', 'Wide detuned reese sweeping through a notch for dark, moving mids.', ['Bass', 'Reese', 'Neuro'],
      { waveform: 'reese', unison: 5, detune_cents: 28, sub_level: 0.72, wt_pos: 0.48, fm_amount: 0 },
      { type: 'notch', cutoff_hz: 480, resonance: 0.72, drive: 0.4, env_amount: 0.1 },
      { attack_ms: 8, decay_ms: 600, sustain: 0.9, release_ms: 180 },
      { rate_hz: 0.5, sync_div: '1/2', depth: 0.45, target: 'cutoff', shape: 'triangle' },
      fbMacros(['Width', 'Sweep', 'Sub', 'Bite'], [0.55, 0.45, 0.7, 0.4],
        [['osc.detune_cents', 0.6], ['lfo.depth', 0.7], ['osc.sub_level', 0.5], ['filter.resonance', 0.5]])),
    fbPatch('wobble_lfo', 'Wobble Bass', 'Classic tempo-locked wobble on the cutoff, 1/8 by default.', ['Bass', 'Wobble'],
      { waveform: 'square', unison: 3, detune_cents: 16, sub_level: 0.75, wt_pos: 0.3, fm_amount: 0.2 },
      { type: 'lp', cutoff_hz: 820, resonance: 0.5, drive: 0.45, env_amount: 0.2 },
      { attack_ms: 3, decay_ms: 400, sustain: 0.9, release_ms: 140 },
      { rate_hz: 4, sync_div: '1/8', depth: 0.75, target: 'cutoff', shape: 'sine' },
      fbMacros(['Wobble', 'Growl', 'Space', 'Grit'], [0.75, 0.5, 0.2, 0.4],
        [['lfo.depth', 0.8], ['osc.fm_amount', 0.6], ['env.release_ms', 0.4], ['filter.drive', 0.5]])),
    fbPatch('pluck_fm', 'FM Glass Pluck', 'Short bright FM pluck for arps and hooks.', ['Pluck', 'FM'],
      { waveform: 'fm', unison: 1, detune_cents: 6, sub_level: 0, wt_pos: 0.55, fm_amount: 0.55 },
      { type: 'bp', cutoff_hz: 2400, resonance: 0.35, drive: 0.1, env_amount: 0.5 },
      { attack_ms: 1, decay_ms: 180, sustain: 0, release_ms: 160 },
      { rate_hz: 5, sync_div: null, depth: 0.05, target: 'pitch', shape: 'sine' },
      fbMacros(['Tone', 'Snap', 'Tail', 'Shine'], [0.5, 0.6, 0.3, 0.4],
        [['osc.fm_amount', 0.6], ['env.decay_ms', -0.5], ['env.release_ms', 0.6], ['filter.cutoff_hz', 0.5]])),
    fbPatch('glass_pad', 'Glass Pad', 'Slow, airy supersaw pad that breathes with a gentle wavetable drift.', ['Pad', 'Atmos'],
      { waveform: 'supersaw', unison: 7, detune_cents: 34, sub_level: 0, wt_pos: 0.52, fm_amount: 0.1 },
      { type: 'lp', cutoff_hz: 3200, resonance: 0.2, drive: 0.05, env_amount: 0.15 },
      { attack_ms: 900, decay_ms: 1500, sustain: 0.8, release_ms: 2400 },
      { rate_hz: 0.2, sync_div: null, depth: 0.3, target: 'wt_pos', shape: 'triangle' },
      fbMacros(['Air', 'Drift', 'Bloom', 'Haze'], [0.5, 0.3, 0.4, 0.2],
        [['filter.cutoff_hz', 0.5], ['lfo.depth', 0.6], ['env.attack_ms', 0.5], ['osc.detune_cents', 0.4]])),
  ];

  const state = {
    open: false,
    loaded: false,
    offline: false,
    schema: clone(FALLBACK_SCHEMA),
    presets: FALLBACK_PRESETS.map(clone),
    saved: [],
    currentId: '',
    before: null,
    after: null,
    showing: 'after',
    changes: [],
    status: '',
  };
  const els = {};

  /* ---------------------------------------------------------------- data */
  function clone(o) { return o === undefined ? undefined : JSON.parse(JSON.stringify(o)); }
  function round4(v) { return Math.round(v * 10000) / 10000; }

  function clampField(section, key, value, fallback) {
    const spec = (state.schema[section] || {})[key];
    if (!spec) return fallback;
    if (spec.type === 'float' || spec.type === 'int') {
      if (typeof value === 'boolean' || value === null || value === '') return fallback;
      const n = Number(value);
      if (!Number.isFinite(n)) return fallback;
      const c = Math.min(spec.max, Math.max(spec.min, n));
      return spec.type === 'int' ? Math.round(c) : round4(c);
    }
    if (spec.nullable && (value === null || value === '')) return null;
    return spec.values.indexOf(value) >= 0 ? value : fallback;
  }

  function clampUnit(value, fallback, lo) {
    if (typeof value === 'boolean' || value === null || value === '') return fallback;
    const n = Number(value);
    return Number.isFinite(n) ? round4(Math.min(1, Math.max(lo === undefined ? 0 : lo, n))) : fallback;
  }

  /** `delta` (a partial patch) over a copy of `base`, each field clamped; the same rules as apply_patch_delta. */
  function mergeDelta(base, delta) {
    const out = clone(base);
    if (!delta || typeof delta !== 'object') return out;
    if (typeof delta.name === 'string' && delta.name.trim()) out.name = delta.name.trim().slice(0, 64);
    if (typeof delta.description === 'string') out.description = delta.description.slice(0, 200);
    SECTIONS.forEach((section) => {
      const body = delta[section];
      if (!body || typeof body !== 'object') return;
      Object.keys(body).forEach((key) => {
        if (Object.prototype.hasOwnProperty.call(out[section], key)) {
          out[section][key] = clampField(section, key, body[key], out[section][key]);
        }
      });
    });
    const macros = delta.macros;
    if (macros && typeof macros === 'object') {
      MACRO_IDS.forEach((mid) => {
        if (!(mid in macros)) return;
        const m = macros[mid];
        if (m && typeof m === 'object') {
          if ('value' in m) out.macros[mid].value = clampUnit(m.value, out.macros[mid].value);
          if (typeof m.label === 'string' && m.label.trim()) out.macros[mid].label = m.label.trim().slice(0, 24);
        } else {
          out.macros[mid].value = clampUnit(m, out.macros[mid].value);
        }
      });
    }
    return out;
  }

  function flatten(p) {
    const flat = { name: p.name };
    SECTIONS.forEach((s) => Object.keys(p[s] || {}).forEach((k) => { flat[s + '.' + k] = p[s][k]; }));
    MACRO_IDS.forEach((mid) => {
      flat['macros.' + mid + '.value'] = p.macros[mid].value;
      flat['macros.' + mid + '.label'] = p.macros[mid].label;
    });
    return flat;
  }

  function diff(before, after) {
    if (!before || !after) return [];
    const a = flatten(before), b = flatten(after);
    return Object.keys(a).filter((k) => a[k] !== b[k]).map((k) => ({ path: k, before: a[k], after: b[k] }));
  }

  function findPreset(id) {
    return state.presets.find((p) => p.id === id) || null;
  }

  /* ---------------------------------------------------------------- app requests (never the engine's MCP) */
  async function request(method, url, body) {
    if (HX.api && typeof HX.api.get === 'function' && typeof HX.api.post === 'function') {
      return method === 'GET' ? HX.api.get(url) : HX.api.post(url, body || {});
    }
    if (typeof fetch !== 'function') throw new Error('offline');
    const headers = { 'Content-Type': 'application/json' };
    if (window.HX_TOKEN && window.HX_TOKEN !== '__TOKEN__') headers['X-Hypnomix'] = window.HX_TOKEN;
    const init = { method, headers, cache: 'no-store' };
    if (method !== 'GET') init.body = JSON.stringify(body || {});
    const res = await fetch(url, init);
    const data = await res.json().catch(() => ({ ok: false, error: 'Invalid server response' }));
    if (!res.ok || data.ok === false) throw new Error(data.error || ('Request failed (' + res.status + ')'));
    return data;
  }

  async function loadBank() {
    try {
      const data = await request('GET', ROUTES.list);
      if (Array.isArray(data.presets) && data.presets.length) state.presets = data.presets.map(clone);
      state.saved = Array.isArray(data.saved) ? data.saved.map(clone) : [];
      if (data.schema && data.schema.sections) state.schema = clone(data.schema.sections);
      state.offline = false;
      setStatus('');
    } catch (err) {
      state.offline = true;
      setStatus('Offline: showing the built-in bank only.');
    }
    state.loaded = true;
    if (!state.after) {
      const first = state.presets[0];
      if (first) setCurrent(first.id, first);
    }
    render();
    return { presets: state.presets.map((p) => p.id), saved: state.saved.map((s) => s.id) };
  }

  function setCurrent(id, patch) {
    state.currentId = id;
    state.before = clone(patch);
    state.after = clone(patch);
    state.showing = 'after';
    state.changes = [];
  }

  async function selectPreset(id) {
    let patch = findPreset(id);
    if (!patch) {
      const data = await request('GET', ROUTES.get + '?id=' + encodeURIComponent(String(id)));
      patch = data.patch;
    }
    setCurrent(String(id), patch);
    render();
    emit();
    return clone(patch);
  }

  /** An agent's tweak: a partial delta (default) or a whole patch ({ replace: true }). "Before" becomes the patch as
   *  it was just before this call, so A/B compares exactly this change. */
  function applyPatch(input, opts) {
    if (!input || typeof input !== 'object') throw new Error('applyPatch needs a patch or a delta object');
    const replace = !!(opts && opts.replace);
    const base = clone(state.after || state.presets[0] || FALLBACK_PRESETS[0]);
    const next = replace ? mergeDelta(base, Object.assign({}, input, { name: input.name || base.name })) : mergeDelta(base, input);
    if (replace && typeof input.id === 'string') next.id = input.id;
    state.before = base;
    state.after = next;
    state.showing = 'after';
    state.changes = diff(base, next);
    render();
    emit();
    return { patch: clone(next), before: clone(base), changes: clone(state.changes) };
  }

  function toggleAB(force) {
    if (!state.before) return state.showing;
    state.showing = force === 'before' || force === 'after' ? force : (state.showing === 'after' ? 'before' : 'after');
    render();
    emit();
    return state.showing;
  }

  function shownPatch() {
    return state.showing === 'before' ? state.before : state.after;
  }

  async function savePatch(name) {
    if (!state.after) return { ok: false, error: 'nothing to save' };
    const label = typeof name === 'string' && name.trim() ? name.trim() : (els.nameInput && els.nameInput.value.trim()) || state.after.name;
    try {
      const res = await request('POST', ROUTES.save, { name: label, patch: state.after });
      state.after = clone(res.patch || state.after);
      state.currentId = res.id || state.currentId;
      await loadBank();
      setStatus('Saved as ' + (res.display_path || res.id));
      emit();
      return res;
    } catch (err) {
      setStatus('Could not save: ' + (err && err.message ? err.message : String(err)));
      return { ok: false, error: err && err.message ? err.message : String(err) };
    }
  }

  function payload() {
    return { schema: 1, patch: clone(shownPatch()), showing: state.showing, changes: clone(state.changes) };
  }

  function getState() {
    return {
      open: state.open,
      offline: state.offline,
      currentId: state.currentId,
      showing: state.showing,
      patch: clone(shownPatch()),
      before: clone(state.before),
      after: clone(state.after),
      changes: clone(state.changes),
      presets: state.presets.map((p) => p.id),
      saved: state.saved.map((s) => ({ id: s.id, name: s.name })),
      status: state.status,
    };
  }

  function emit() {
    if (typeof window.dispatchEvent !== 'function' || typeof CustomEvent !== 'function') return;
    try { window.dispatchEvent(new CustomEvent('hx:synth-patch-change', { detail: getState() })); } catch (_) { /* no listeners */ }
  }

  /* ---------------------------------------------------------------- DOM (createElement / textContent only) */
  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = String(text);
    return n;
  }

  function button(text, cls, onClick, title) {
    const b = el('button', 'hx-spatch-btn' + (cls ? ' ' + cls : ''), text);
    b.type = 'button';
    if (title) b.title = title;
    b.addEventListener('click', onClick);
    return b;
  }

  function setStatus(text) {
    state.status = text || '';
    if (els.status) els.status.textContent = state.status;
  }

  const LABELS = {
    waveform: 'Wave', unison: 'Unison', detune_cents: 'Detune', sub_level: 'Sub', wt_pos: 'WT Pos', fm_amount: 'FM',
    type: 'Type', cutoff_hz: 'Cutoff', resonance: 'Reso', drive: 'Drive', env_amount: 'Env Amt',
    attack_ms: 'Attack', decay_ms: 'Decay', sustain: 'Sustain', release_ms: 'Release',
    rate_hz: 'Rate', sync_div: 'Sync', depth: 'Depth', target: 'Target', shape: 'Shape',
  };

  function fmt(key, v) {
    if (v === null || v === undefined) return 'Free';
    if (typeof v !== 'number') return String(v);
    if (key.endsWith('_hz')) return v >= 1000 ? (v / 1000).toFixed(2) + ' kHz' : (v < 10 ? v.toFixed(2) : Math.round(v)) + ' Hz';
    if (key.endsWith('_ms')) return v >= 1000 ? (v / 1000).toFixed(2) + ' s' : Math.round(v) + ' ms';
    if (key === 'detune_cents') return Math.round(v) + ' ct';
    if (key === 'unison') return v + ' v';
    if (key === 'env_amount') return (v > 0 ? '+' : '') + Math.round(v * 100) + '%';
    return Math.round(v * 100) + '%';
  }

  /* cutoff and rate move on a log scale, times on a log(1 + ms) scale, the rest linear: 0..1000 on the slider */
  function toPos(key, spec, v) {
    if (spec.type === 'int') return v;
    let t;
    if (key.endsWith('_hz')) t = Math.log(v / spec.min) / Math.log(spec.max / spec.min);
    else if (key.endsWith('_ms')) t = Math.log1p(v) / Math.log1p(spec.max);
    else t = (v - spec.min) / (spec.max - spec.min);
    return Math.round(Math.min(1, Math.max(0, t)) * 1000);
  }
  function fromPos(key, spec, pos) {
    if (spec.type === 'int') return Number(pos);
    const t = Number(pos) / 1000;
    if (key.endsWith('_hz')) return spec.min * Math.pow(spec.max / spec.min, t);
    if (key.endsWith('_ms')) return Math.expm1(t * Math.log1p(spec.max));
    return spec.min + t * (spec.max - spec.min);
  }

  /** A control was moved. Editing while "Before" is shown starts the After copy from Before. */
  function edit(section, key, value) {
    if (!state.after) return;
    if (state.showing === 'before') {
      state.after = clone(state.before);
      state.showing = 'after';
      syncAB();
    }
    if (section === 'macros') state.after.macros[key].value = clampUnit(value, state.after.macros[key].value);
    else state.after[section][key] = clampField(section, key, value, state.after[section][key]);
    state.changes = diff(state.before, state.after);
    renderJson();
    emit();
  }

  function sliderRow(section, key, spec, value) {
    const row = el('div', 'hx-spatch-row');
    const id = 'hx-spatch-' + section + '-' + key;
    const label = el('label', 'hx-spatch-label', LABELS[key] || key);
    label.setAttribute('for', id);
    row.appendChild(label);
    if (spec.type === 'enum') {
      const sel = el('select', 'hx-spatch-select');
      sel.id = id;
      if (spec.nullable) {
        const free = el('option', '', 'Free (Hz)');
        free.value = '';
        sel.appendChild(free);
      }
      spec.values.forEach((v) => {
        const o = el('option', '', v);
        o.value = v;
        sel.appendChild(o);
      });
      sel.value = value === null ? '' : String(value);
      sel.addEventListener('change', () => edit(section, key, sel.value));
      row.appendChild(sel);
      row.appendChild(el('span', 'hx-spatch-val', ''));
      return row;
    }
    const input = el('input', 'hx-spatch-range');
    input.type = 'range';
    input.id = id;
    input.min = spec.type === 'int' ? String(spec.min) : '0';
    input.max = spec.type === 'int' ? String(spec.max) : '1000';
    input.step = '1';
    input.value = String(toPos(key, spec, value));
    const out = el('span', 'hx-spatch-val', fmt(key, value));
    input.addEventListener('input', () => {
      edit(section, key, fromPos(key, spec, input.value));
      out.textContent = fmt(key, state.after[section][key]);
    });
    row.appendChild(input);
    row.appendChild(out);
    return row;
  }

  function macroRow(mid, macro) {
    const row = el('div', 'hx-spatch-row hx-spatch-macro');
    const id = 'hx-spatch-macros-' + mid;
    const label = el('label', 'hx-spatch-label', macro.label || mid);
    label.setAttribute('for', id);
    label.title = (macro.targets || []).map((t) => t.param + ' ' + (t.amount > 0 ? '+' : '') + Math.round(t.amount * 100) + '%').join(', ');
    const input = el('input', 'hx-spatch-range');
    input.type = 'range';
    input.id = id;
    input.min = '0';
    input.max = '1000';
    input.step = '1';
    input.value = String(Math.round(macro.value * 1000));
    const out = el('span', 'hx-spatch-val', Math.round(macro.value * 100) + '%');
    input.addEventListener('input', () => {
      edit('macros', mid, Number(input.value) / 1000);
      out.textContent = Math.round(state.after.macros[mid].value * 100) + '%';
    });
    row.appendChild(label);
    row.appendChild(input);
    row.appendChild(out);
    return row;
  }

  function build() {
    if (els.root) return els.root;
    const root = el('section', 'hx-spatch-drawer');
    root.hidden = true;
    root.setAttribute('role', 'dialog');
    root.setAttribute('aria-label', 'Synth Patch Lab');

    const head = el('header', 'hx-spatch-head');
    head.appendChild(el('span', 'hx-spatch-title', 'Synth Patch Lab'));
    head.appendChild(el('span', 'hx-spatch-spacer'));
    els.abBtn = button('A/B: After', 'hx-spatch-ab', () => toggleAB(), 'Compare the patch before and after the last change');
    els.abBtn.setAttribute('aria-pressed', 'false');
    head.appendChild(els.abBtn);
    head.appendChild(button('\u00d7', 'hx-spatch-close', close, 'Close (Esc)'));
    root.appendChild(head);

    const bar = el('div', 'hx-spatch-bar');
    els.select = el('select', 'hx-spatch-select hx-spatch-preset');
    els.select.setAttribute('aria-label', 'Patch');
    els.select.addEventListener('change', () => {
      selectPreset(els.select.value).catch((err) => setStatus('Could not load: ' + (err && err.message ? err.message : err)));
    });
    bar.appendChild(els.select);
    els.nameInput = el('input', 'hx-spatch-name');
    els.nameInput.type = 'text';
    els.nameInput.maxLength = 64;
    els.nameInput.placeholder = 'Patch name';
    els.nameInput.setAttribute('aria-label', 'Name to save the patch under');
    bar.appendChild(els.nameInput);
    bar.appendChild(button('Save Reusable Patch', 'is-primary', () => { savePatch(); }, 'Save to your patch bank'));
    root.appendChild(bar);

    els.body = el('div', 'hx-spatch-body');
    root.appendChild(els.body);

    const jsonWrap = el('div', 'hx-spatch-json');
    const jsonHead = el('div', 'hx-spatch-json-head');
    jsonHead.appendChild(el('span', 'hx-spatch-json-title', 'Patch JSON (for the Assistant)'));
    jsonHead.appendChild(button('Copy', '', copyJson, 'Copy the patch JSON'));
    jsonWrap.appendChild(jsonHead);
    els.json = el('pre', 'hx-spatch-pre', '');
    jsonWrap.appendChild(els.json);
    root.appendChild(jsonWrap);

    els.status = el('div', 'hx-spatch-status', state.status);
    els.status.setAttribute('aria-live', 'polite');
    root.appendChild(els.status);

    (document.body || document.documentElement).appendChild(root);
    els.root = root;
    return root;
  }

  function renderSelect() {
    if (!els.select) return;
    const groups = [];
    const builtin = el('optgroup');
    builtin.setAttribute('label', 'Built-in');
    state.presets.forEach((p) => {
      const o = el('option', '', p.name);
      o.value = p.id;
      builtin.appendChild(o);
    });
    groups.push(builtin);
    if (state.saved.length) {
      const saved = el('optgroup');
      saved.setAttribute('label', 'Saved');
      state.saved.forEach((s) => {
        const o = el('option', '', s.name || s.id);
        o.value = s.id;
        saved.appendChild(o);
      });
      groups.push(saved);
    }
    els.select.replaceChildren(...groups);
    els.select.value = state.currentId;
  }

  function syncAB() {
    if (!els.abBtn) return;
    const before = state.showing === 'before';
    els.abBtn.textContent = before ? 'A/B: Before' : 'A/B: After';
    els.abBtn.setAttribute('aria-pressed', before ? 'true' : 'false');
    els.abBtn.classList.toggle('is-before', before);
    if (els.root) els.root.classList.toggle('is-before', before);
  }

  function renderJson() {
    if (els.json) els.json.textContent = JSON.stringify(payload(), null, 2);
  }

  function render() {
    if (!els.root) return;
    renderSelect();
    syncAB();
    const patch = shownPatch();
    const blocks = [];
    if (patch) {
      if (els.nameInput && !els.nameInput.value) els.nameInput.placeholder = patch.name || 'Patch name';
      SECTIONS.forEach((section) => {
        const box = el('fieldset', 'hx-spatch-section');
        box.appendChild(el('legend', 'hx-spatch-legend', SECTION_TITLES[section]));
        Object.keys(state.schema[section] || {}).forEach((key) => {
          if (key in patch[section]) box.appendChild(sliderRow(section, key, state.schema[section][key], patch[section][key]));
        });
        blocks.push(box);
      });
      const macros = el('fieldset', 'hx-spatch-section hx-spatch-macros');
      macros.appendChild(el('legend', 'hx-spatch-legend', SECTION_TITLES.macros));
      MACRO_IDS.forEach((mid) => macros.appendChild(macroRow(mid, patch.macros[mid])));
      blocks.push(macros);
    }
    els.body.replaceChildren(...blocks);
    renderJson();
    if (els.status) els.status.textContent = state.status;
  }

  function copyJson() {
    const text = JSON.stringify(payload(), null, 2);
    const clip = typeof navigator !== 'undefined' && navigator.clipboard;
    if (clip && typeof clip.writeText === 'function') {
      return clip.writeText(text).then(() => setStatus('Patch JSON copied.'), () => setStatus('Copy failed: select the JSON and copy it.'));
    }
    setStatus('Copy is not available here: select the JSON and copy it.');
    return Promise.resolve();
  }

  /* ---------------------------------------------------------------- open / close */
  function onKey(e) {
    if (state.open && (e.key === 'Escape' || e.code === 'Escape')) {
      if (typeof e.preventDefault === 'function') e.preventDefault();
      close();
    }
  }

  function open() {
    build();
    state.open = true;
    els.root.hidden = false;
    document.removeEventListener('keydown', onKey, true);
    document.addEventListener('keydown', onKey, true);
    if (!state.loaded) loadBank();
    else render();
    emit();
    return true;
  }

  function close() {
    state.open = false;
    if (els.root) els.root.hidden = true;
    document.removeEventListener('keydown', onKey, true);
    emit();
    return false;
  }

  function toggle() {
    return state.open ? close() : open();
  }

  HX.synthPatchAgent = {
    open,
    close,
    toggle,
    loadBank,
    applyPatch,
    toggleAB,
    savePatch,
    selectPreset,
    getState,
    ROUTES: Object.assign({}, ROUTES),
    FALLBACK_PRESETS: FALLBACK_PRESETS.map(clone),
    FALLBACK_SCHEMA: clone(FALLBACK_SCHEMA),
  };
})();
