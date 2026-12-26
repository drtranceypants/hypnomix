/* A small in-memory engine for the page tests that run in node (tests/_pagejs.py starts them).

   The page talks to the audio engine with HX.mcp.call(tool, args, opts). This engine answers like the real one does and is
   STRICT: a tool that is not in tests/fixtures/engine_tools_0.6.2.json, an argument that tool does not list, a missing
   required argument, a word the fixture does not allow, and a note event that is not {bar, b, n, v, l, channel} are all
   refused (thrown), so a page that sends something the shipped engine would not know fails here too. Every call is recorded.

   It keeps tracks (with plug-ins, fader and regions), regions with notes, markers, and the engine's own undo list: notes,
   regions and markers are steps of it; tracks and plug-ins are not (as in the real engine). */
'use strict';
const fs = require('fs');
const vm = require('vm');
const path = require('path');

function create(fixturePath) {
  const FIX = JSON.parse(fs.readFileSync(fixturePath, 'utf8'));
  const E = {
    tools: Object.keys(FIX),
    calls: [],
    tracks: [],
    regions: {},
    markers: {},
    undo: [],
    redo: [],
    next: 100,
    sampleRate: 48000,
    tempo: 120,
    sig: [4, 4],
  };
  const newId = () => String(++E.next);
  const refuse = (m) => { throw new Error('fake engine: ' + m); };

  function check(spec, args, where) {
    const known = new Set(spec.args || []);
    for (const k of Object.keys(args || {})) if (!known.has(k)) refuse(where + ' has no argument "' + k + '"');
    for (const k of spec.required || []) {
      if (where === 'plugin_add_by_unique_id' && k === 'type') continue;   // the list says it is required; the engine works it out (tests/test_engine_tool_calls.py TYPE_GUESSED)
      if (!args || args[k] === undefined) refuse(where + ' needs "' + k + '"');
    }
    for (const [k, words] of Object.entries(spec.values || {})) {
      if (args && args[k] !== undefined && !words.includes(args[k])) refuse(where + ' "' + k + '" must be one of ' + words.join('/'));
    }
    for (const [k, sub] of Object.entries(spec.inside || {})) {
      const v = args && args[k];
      if (v === undefined) continue;
      const list = Array.isArray(v) ? v : [v];
      list.forEach((o) => { if (o && typeof o === 'object') check(sub, o, where + '.' + k); });
    }
  }

  /* what a note of an import must look like: bar counted from the clip's own start */
  function checkEvents(events, where) {
    if (!Array.isArray(events)) refuse(where + ': midi_events is not a list');
    events.forEach((e, i) => {
      const w = where + ' event ' + i;
      const keys = Object.keys(e).sort().join(',');
      if (keys !== 'b,bar,channel,l,n,v') refuse(w + ' must be {bar,b,n,v,l,channel}, got {' + keys + '}');
      if (!Number.isInteger(e.bar) || e.bar < 1) refuse(w + ' bar must be an integer >= 1: ' + e.bar);
      if (!(typeof e.b === 'number' && e.b >= 1)) refuse(w + ' b must be a number >= 1: ' + e.b);
      if (!Number.isInteger(e.n) || e.n < 0 || e.n > 127) refuse(w + ' n out of range: ' + e.n);
      if (!Number.isInteger(e.v) || e.v < 1 || e.v > 127) refuse(w + ' v out of range: ' + e.v);
      if (!(typeof e.l === 'number' && e.l > 0)) refuse(w + ' l must be > 0: ' + e.l);
      if (!Number.isInteger(e.channel) || e.channel < 1 || e.channel > 16) refuse(w + ' channel out of range: ' + e.channel);
    });
  }
  const beatsOf = (e) => (e.bar - 1) * E.sig[0] + (e.b - 1);   // beats from the clip's own start

  const track = (id) => {
    const t = E.tracks.find((x) => String(x.id) === String(id));
    if (!t) refuse('no track ' + id);
    return t;
  };
  const step = (name, undo, redo) => { E.undo.push({ name, undo, redo }); E.redo = []; };
  const depth = () => ({ undoDepth: E.undo.length, redoDepth: E.redo.length });

  function addRegion(trackId, name, extra, midi) {
    track(trackId);
    if (midi) checkEvents(midi.midi_events, 'midi');
    const id = newId();
    const r = Object.assign({ regionId: id, trackId: String(trackId), name: name || 'MIDI', notes: [] }, extra);
    if (midi) {
      r.drum = !!midi.is_drum_mode;
      r.notes = midi.midi_events.map((e) => ({ beat: beatsOf(e), bar: e.bar, b: e.b, n: e.n, v: e.v, l: e.l, channel: e.channel }));
    }
    E.regions[id] = r;
    step('add region', () => { delete E.regions[id]; }, () => { E.regions[id] = r; });
    return r;
  }

  const H = {
    tracks_list: () => ({ tracks: E.tracks.map((t) => ({ id: t.id, name: t.name })) }),
    track_get_info: (a) => { const t = track(a.id); return { id: t.id, name: t.name, plugins: t.plugins.map((p, i) => Object.assign({ index: i }, p)) }; },
    track_add_midi: (a) => {
      const t = { id: newId(), name: a.name || 'MIDI', type: 'midi', plugins: [], faderDb: 0, instrument: a.instrument };
      const processorId = newId();
      if (a.instrument !== undefined && typeof a.instrument !== 'string') refuse('track_add_midi: instrument is text');
      t.plugins.push({ name: String(a.instrument || ''), processorId });
      E.tracks.push(t);
      return { trackId: t.id, instrument: { processorId, pluginIndex: 0 } };
    },
    tracks_add: (a) => {
      const made = [];
      for (let i = 0; i < (a.count || 1); i++) {
        const t = { id: newId(), name: a.name || (a.type === 'audio' ? 'Audio' : 'MIDI'), type: a.type || 'audio', plugins: [], faderDb: 0 };
        E.tracks.push(t);
        made.push({ id: t.id });
      }
      return { created: { routes: made } };
    },
    track_rename: (a) => { track(a.id).name = a.newName; return {}; },
    track_remove: (a) => {
      if (a.confirm !== true) refuse('track_remove needs confirm:true');
      const t = track(a.track_id);
      E.tracks.splice(E.tracks.indexOf(t), 1);
      Object.values(E.regions).filter((r) => r.trackId === String(t.id)).forEach((r) => { delete E.regions[r.regionId]; });
      return { removed: true };
    },
    track_set_fader_db: (a) => { track(a.id).faderDb = a.db; return { db: a.db }; },
    track_get_fader: (a) => ({ db: track(a.id || a.trackId).faderDb }),
    plugin_add_by_plugin_id: (a) => { const t = track(a.id); t.plugins.splice(a.position == null ? t.plugins.length : a.position, 0, { pluginId: a.pluginId }); return { pluginIndex: a.position == null ? t.plugins.length - 1 : a.position }; },
    plugin_add_by_unique_id: (a) => { const t = track(a.id); t.plugins.splice(a.position == null ? t.plugins.length : a.position, 0, { uniqueId: a.uniqueId }); return { pluginIndex: a.position == null ? t.plugins.length - 1 : a.position }; },
    plugin_remove: (a) => { track(a.id).plugins.splice(a.pluginIndex, 1); return {}; },
    plugin_set_parameter_by_index_value: (a) => { const t = track(a.id); (t.params = t.params || {})[a.pluginIndex + ':' + a.parameterIndex] = a.value; return {}; },
    midi_note_import_json_to_new_region_samples: (a) => ({ region: { regionId: addRegion(a.trackId, a.name, { startSample: a.startSample, endSample: a.endSample }, a.midi).regionId } }),
    midi_note_import_json_to_new_region_bbt: (a) => ({ regionId: addRegion(a.trackId, a.name, { startBar: a.startBar, startBeat: a.startBeat, endBar: a.endBar, endBeat: a.endBeat }, a.midi).regionId }),
    midi_region_add_bbt: (a) => ({ created: { regionId: addRegion(a.trackId, a.name, { startBar: a.startBar, startBeat: a.startBeat, endBar: a.endBar, endBeat: a.endBeat }).regionId } }),
    midi_region_add_samples: (a) => ({ created: { regionId: addRegion(a.trackId, a.name, { startSample: a.startSample, endSample: a.endSample }).regionId } }),
    midi_note_import_json_into_region: (a) => {
      const r = E.regions[a.regionId] || refuse('no region ' + a.regionId);
      checkEvents(a.midi.midi_events, 'midi');
      const before = r.notes;
      r.notes = a.midi.midi_events.map((e) => ({ beat: beatsOf(e), bar: e.bar, b: e.b, n: e.n, v: e.v, l: e.l, channel: e.channel }));
      step('import notes', () => { r.notes = before; }, () => { /* the same notes again */ });
      return { regionId: r.regionId };
    },
    region_remove: (a) => {
      const r = E.regions[a.region_id] || refuse('no region ' + a.region_id);
      delete E.regions[r.regionId];
      step('remove region', () => { E.regions[r.regionId] = r; }, () => { delete E.regions[r.regionId]; });
      return {};
    },
    markers_add: (a) => {
      const id = newId();
      const m = { locationId: id, name: a.name, type: a.type, bar: a.bar, beat: a.beat };
      E.markers[id] = m;
      step('add marker', () => { delete E.markers[id]; }, () => { E.markers[id] = m; });
      return { locationId: id };
    },
    markers_list: () => ({ markers: Object.values(E.markers) }),
    /* the real engine takes an instrument as text; anything else makes a track without one */
    instrument_set: (a) => {
      const t = track(a.track_id), processorId = newId();
      if (typeof a.instrument !== 'string') refuse('instrument_set: instrument is text');
      t.plugins.unshift({ name: a.instrument, processorId });
      return { trackId: t.id, instrument: { processorId, pluginIndex: 0 } };
    },
    sf2_load: (a) => {
      const t = track(a.track_id);
      if (!t.plugins.some((p) => p.processorId === a.processor_id)) refuse('Processor not found on track');
      t.kit = a.path;
      return { loaded: true };
    },
    markers_delete_by_location_id: (a) => {
      const m = E.markers[a.locationId];
      if (!m) return { deleted: false };
      delete E.markers[a.locationId];
      step('remove marker', () => { E.markers[a.locationId] = m; }, () => { delete E.markers[a.locationId]; });
      return { deleted: true };
    },
    transport_loop_location_samples: (a) => {
      const was = E.loop || null, now = [a.startSample, a.endSample];
      E.loop = now;
      step('set auto loop range', () => { E.loop = was; }, () => { E.loop = now; });
      return {};
    },
    session_undo: (a) => moveSteps(E.undo, E.redo, 'undo', a && a.count),
    session_redo: (a) => moveSteps(E.redo, E.undo, 'redo', a && a.count),
  };

  function moveSteps(from, to, dir, count) {
    const before = { undoDepthBefore: E.undo.length, redoDepthBefore: E.redo.length };
    for (let i = 0; i < (count || 1) && from.length; i++) {
      const s = from.pop();
      (dir === 'undo' ? s.undo : s.redo)();
      to.push(s);
    }
    return Object.assign(before, { undoDepthAfter: E.undo.length, redoDepthAfter: E.redo.length,
      nextUndo: (E.undo[E.undo.length - 1] || {}).name, nextRedo: (E.redo[E.redo.length - 1] || {}).name });
  }

  E.call = async function (tool, args) {
    const spec = FIX[tool];
    E.calls.push({ tool, args: JSON.parse(JSON.stringify(args === undefined ? {} : args)) });
    if (!spec) refuse('"' + tool + '" is not a tool of the shipped engine');
    check(spec, args || {}, tool);
    const h = H[tool];
    const r = h ? h(args || {}) : {};
    return JSON.parse(JSON.stringify(r === undefined ? {} : r));
  };
  E.callsOf = (tool) => E.calls.filter((c) => c.tool === tool);
  E.depth = depth;
  /* the notes of the only region of a track */
  E.regionsOf = (trackId) => Object.values(E.regions).filter((r) => r.trackId === String(trackId));
  E.tracksNamed = (name) => E.tracks.filter((t) => t.name === name);
  return E;
}

/* A page in node: window is the global object, a document that is just enough for the scripts to load, and HX.mcp that talks
   to the engine. `load(names)` runs the page's own script files, in that order. */
function page(fixturePath, jsDir) {
  const E = create(fixturePath);
  const g = globalThis;
  g.window = g;
  const store = {};
  g.localStorage = { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); }, removeItem: (k) => { delete store[k]; } };
  const el = () => ({ style: {}, classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } }, dataset: {}, children: [], appendChild() {}, setAttribute() {}, addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; } });
  g.document = { createElement: el, documentElement: el(), body: el(), querySelector() { return null; }, querySelectorAll() { return []; }, addEventListener() {}, getElementById() { return null; } };
  g.requestAnimationFrame = (f) => setTimeout(f, 0);
  const HX = g.HX = {};
  HX.mcp = {
    connected: true,
    tools: E.tools,
    has: (n) => E.tools.includes(n),
    call: (tool, args) => E.call(tool, args),
  };
  const logs = [], toasts = [];
  HX.log = (kind, text) => logs.push([kind, String(text)]);
  const P = { E, HX, logs, toasts, load(names) {
    for (const n of names) vm.runInThisContext(fs.readFileSync(path.join(jsDir, n), 'utf8'), { filename: n });
    return P;
  } };
  return P;
}

module.exports = { create, page };
