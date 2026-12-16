/* HypnoMix · Session View Core Launch State, Quantization, Persistence & Follow Action Resolver.
   Companion modules (loaded right after launch.js):
   - launch_ui.js        : Styles, Global Q Bar, Clip Inspector rows & incremental decorations
   - launch_scene_pop.js : Scene Follow Action popover (open/close/keyboard/focus)
   - launch_modes.js  : Trigger / Gate / Toggle / Repeat / Legato, held-slot lifecycle & Session shortcuts
   - follow_actions.js: Global Follow Actions runtime gate, group target refresh & drift-free Scene Follow Actions
   - session_record.js: Selected scene tracking, Session Record (#btnSessionRec), armed Clip Record buttons & Undo/Redo */
(function () {
  'use strict';
  const HX = window.HX || (window.HX = {});
  const S = HX.S || {};
  const H = (HX.opHandlers = HX.opHandlers || {});

  /* Preserve callable HX.launch(trackId, n) from transport.js / cues.js while attaching the HX.launch API */
  const L = typeof HX.launch === 'function' ? HX.launch : (HX.launch = Object.assign(function () {}, { _hxLaunchStub: true }));

  L.QUANT_OPTIONS = [
    ['none', 'None'], ['8bars', '8 Bars'], ['4bars', '4 Bars'], ['2bars', '2 Bars'],
    ['bar', '1 Bar'], ['half', '1/2'], ['beat', '1/4'], ['eighth', '1/8'],
    ['sixteenth', '1/16'], ['thirtysecond', '1/32'],
  ];
  L.CLIP_QUANT_OPTIONS = [['global', 'Global'], ...L.QUANT_OPTIONS];
  L.LAUNCH_MODES = [['trigger', 'Trigger'], ['gate', 'Gate'], ['toggle', 'Toggle'], ['repeat', 'Repeat']];
  L.FOLLOW_ACTIONS = [
    ['none', 'None'], ['stop', 'Stop'], ['again', 'Again'], ['prev', 'Previous'], ['next', 'Next'],
    ['first', 'First'], ['last', 'Last'], ['any', 'Any'], ['other', 'Other'], ['jump', 'Jump'],
  ];
  L.DEFAULT_GLOBAL_QUANT = 'bar';

  L.DEFAULT_CLIP_CONFIG = function () {
    return {
      mode: 'trigger', quantize: 'global', legato: false,
      follow: { enabled: false, linked: true, multiplier: 1, bars: 1, beats: 0, sixteenths: 0, actionA: 'none', actionB: 'none', chanceA: 100, jumpTargetsA: [], jumpTargetsB: [] },
    };
  };

  L.DEFAULT_SCENE_FOLLOW = function () {
    return { enabled: false, linked: false, bars: 4, beats: 0, sixteenths: 0, actionA: 'next', actionB: 'none', chanceA: 100, jumpTargetsA: [], jumpTargetsB: [] };
  };

  const VALID_QUANT = new Set(L.QUANT_OPTIONS.map((o) => o[0]));
  const VALID_CLIP_QUANT = new Set(L.CLIP_QUANT_OPTIONS.map((o) => o[0]));
  const VALID_MODE = new Set(L.LAUNCH_MODES.map((o) => o[0]));
  const VALID_ACTION = new Set(L.FOLLOW_ACTIONS.map((o) => o[0]));
  const ENGINE_STYLE_MAP = { trigger: 'retrigger', gate: 'gate', toggle: 'toggle', repeat: 'repeat' };
  const FROM_ENGINE_STYLE = { oneshot: 'trigger', retrigger: 'trigger', gate: 'gate', toggle: 'toggle', repeat: 'repeat' };
  const ENGINE_ACTION_MAP = { none: 'none', stop: 'stop', again: 'again', prev: 'prev', next: 'next', first: 'first', last: 'last', any: 'jump', other: 'jump', jump: 'jump' };

  /* ── Shared internal helpers & per-session persistence (localStorage + S.session) ── */
  function slotKey(trackId, slot) { return String(trackId) + ':' + String(slot); }

  function parseSlotKey(key) {
    if (!key || typeof key !== 'string' || key.startsWith('scene:') || key.startsWith('stop:')) return null;
    const i = key.lastIndexOf(':');
    if (i <= 0) return null;
    const n = Number(key.slice(i + 1));
    return Number.isInteger(n) && n >= 0 ? { trackId: key.slice(0, i), slot: n } : null;
  }

  function hasAdvertisedTool(name) {
    if (!(HX.mcp && HX.mcp.connected)) return false;
    const tools = HX.mcp.tools;
    if (Array.isArray(tools) && tools.length > 0) return tools.includes(name);
    return typeof HX.mcp.has === 'function' ? !!HX.mcp.has(name) : false;
  }

  function sessionStorageKey() {
    const id = (HX.engineState && HX.engineState.session) || (S.session && (S.session.path || S.session.file || S.session.name)) || 'default';
    return 'hx.launch:' + String(id);
  }

  function readPersistedSession() {
    try {
      if (typeof localStorage === 'undefined' || !localStorage) return {};
      const parsed = JSON.parse(localStorage.getItem(sessionStorageKey()) || 'null');
      return parsed && typeof parsed === 'object' ? parsed : {};
    } catch (_) { return {}; }
  }

  function writePersistedSession(patch) {
    try {
      if (typeof localStorage === 'undefined' || !localStorage) return;
      localStorage.setItem(sessionStorageKey(), JSON.stringify(Object.assign({}, readPersistedSession(), patch || {})));
    } catch (_) {}
  }

  function normJumpTargets(arr) {
    if (!Array.isArray(arr)) return [];
    const seen = new Set(), out = [];
    for (let i = 0; i < arr.length; i++) {
      const v = Math.floor(Number(arr[i]));
      if (Number.isInteger(v) && v >= 0 && v <= 63 && !seen.has(v)) { seen.add(v); out.push(v); }
    }
    return out.sort((a, b) => a - b);
  }

  function findDemoClip(trackId, slot) {
    if (!S.scenes || !S.session || !Array.isArray(S.session.tracks)) return null;
    const sc = S.scenes[slot];
    const ti = sc && Array.isArray(sc.slots) ? S.session.tracks.findIndex((t) => t && t.id === trackId) : -1;
    const sl = ti >= 0 ? sc.slots[ti] : null;
    const found = sl && sl.clipId && HX.findClip ? HX.findClip(sl.clipId) : null;
    return found && found.clip ? found.clip : null;
  }

  function totalSceneRows() {
    if (HX.cues && typeof HX.cues.available === 'function' && HX.cues.available()) return Math.max(1, Number(HX.cues.rows) || 8);
    return Array.isArray(S.scenes) && S.scenes.length ? S.scenes.length : 8;
  }

  /* ── Quantization & Normalizers ── */
  L.quantizeToBeats = function (q, beatsPerBar) {
    const bpb = Number.isFinite(beatsPerBar) && beatsPerBar > 0 ? beatsPerBar : 4;   // Infinity/NaN meters fall back to 4/4
    const map = { none: 0, '8bars': bpb * 8, '4bars': bpb * 4, '2bars': bpb * 2, bar: bpb, half: bpb / 2, beat: 1, eighth: 0.5, sixteenth: 0.25, thirtysecond: 0.125 };
    return Object.prototype.hasOwnProperty.call(map, q) ? map[q] : bpb;
  };

  function normFollowFields(f, def, defaultLinked) {
    const bars = Math.max(0, Math.min(1024, Math.round(f.bars !== undefined ? Number(f.bars) : def.bars)));
    const beats = Math.max(0, Math.min(32, Math.round(Number(f.beats) || 0)));
    const sixteenths = Math.max(0, Math.min(15, Math.round(Number(f.sixteenths) || 0)));
    const rawChance = f.chanceA !== undefined ? Number(f.chanceA) : 100;
    return {
      enabled: !!f.enabled,
      linked: defaultLinked,
      bars: (bars === 0 && beats === 0 && sixteenths === 0) ? 1 : bars,
      beats, sixteenths,
      actionA: VALID_ACTION.has(f.actionA) ? f.actionA : def.actionA,
      actionB: VALID_ACTION.has(f.actionB) ? f.actionB : def.actionB,
      chanceA: Number.isFinite(rawChance) ? Math.max(0, Math.min(100, Math.round(rawChance))) : 100,
      jumpTargetsA: normJumpTargets(f.jumpTargetsA),
      jumpTargetsB: normJumpTargets(f.jumpTargetsB),
    };
  }

  L.normalizeClipConfig = function (raw) {
    const def = L.DEFAULT_CLIP_CONFIG();
    if (!raw || typeof raw !== 'object') return def;
    const f = raw.follow && typeof raw.follow === 'object' ? raw.follow : {};
    const linked = f.linked !== undefined ? !!f.linked : (f.bars === undefined && f.beats === undefined && f.sixteenths === undefined);
    const follow = Object.assign(normFollowFields(f, def.follow, linked), { multiplier: Math.max(1, Math.min(128, Math.round(Number(f.multiplier) || 1))) });
    return { mode: VALID_MODE.has(raw.mode) ? raw.mode : def.mode, quantize: VALID_CLIP_QUANT.has(raw.quantize) ? raw.quantize : def.quantize, legato: !!raw.legato, follow };
  };

  L.normalizeSceneFollow = function (raw) {
    const def = L.DEFAULT_SCENE_FOLLOW();
    if (!raw || typeof raw !== 'object') return def;
    return normFollowFields(raw, def, !!raw.linked);
  };

  L.followDurationBeats = function (follow, clipBeats, beatsPerBar) {
    const bpb = Number.isFinite(beatsPerBar) && beatsPerBar > 0 ? beatsPerBar : 4;
    if (!follow) return bpb;
    if (follow.linked) return Math.max(0.25, (Number.isFinite(clipBeats) && clipBeats > 0 ? clipBeats : bpb) * Math.max(1, Math.round(Number(follow.multiplier) || 1)));
    return Math.max(0.25, (Math.max(0, Number(follow.bars) || 0) * bpb) + Math.max(0, Number(follow.beats) || 0) + Math.max(0, Number(follow.sixteenths) || 0) * 0.25);
  };

  /* ── Quantization state, honest 1/32 capability detection & per-session persistence ── */
  const slotQuantModes = Object.create(null);
  let engineSupports32nd = null, engineSupportsGlobalQuant = null, engineSupportsLegato = null, engineSupportsAnyOther = null;
  let globalQuantDirty = false, lastGlobalSyncPromise = Promise.resolve({ synced: 0 }), globalSelEl = null, globalSyncSeq = 0, globalSyncInFlight = 0;

  function notify32ndUnsupported(removed) {
    engineSupports32nd = false;
    if (typeof L.syncQuantOptionsUI === 'function') L.syncQuantOptionsUI();
    else L.syncGlobalUI();
    if (typeof HX.toast === 'function') {
      HX.toast(removed ? 'This engine supports launch quantization down to 1/16; 1/32 was removed from the menu.' : 'This engine supports launch quantization down to 1/16; 1/32 is unavailable.', 3000);
    }
  }

  L.engineSupports32nd = function () {
    if (!(HX.mcp && HX.mcp.connected)) return true;
    if (engineSupports32nd !== null) return engineSupports32nd;
    if (hasAdvertisedTool('cue_set_global_quantize') || hasAdvertisedTool('session_set_launch_quantize')) return true;
    if (/^0\.[0-5]\b/.test(String((HX.mcp.serverInfo && HX.mcp.serverInfo.version) || ''))) { engineSupports32nd = false; return false; }
    return true;
  };

  L.availableQuantOptions = function () {
    return L.engineSupports32nd() ? L.QUANT_OPTIONS.slice() : L.QUANT_OPTIONS.filter((o) => o[0] !== 'thirtysecond');
  };

  L.getGlobalQuantize = function () {
    const q = S.session && S.session.launchQuantize;
    if (q === 'thirtysecond' && !L.engineSupports32nd()) return 'sixteenth';
    return VALID_QUANT.has(q) ? q : L.DEFAULT_GLOBAL_QUANT;
  };

  L.toQuantKey = function (q) {
    if (VALID_QUANT.has(q)) return q;
    const raw = String(q || '').trim(), low = raw.toLowerCase();
    if (raw === '1/32' || low === 'thirtysecond' || raw === '32nd') return 'thirtysecond';
    const opt = L.QUANT_OPTIONS.find((o) => o[1] === raw || o[1].toLowerCase() === low);
    return opt ? opt[0] : null;
  };

  L.quantLabel = function (q) {
    if (q === 'global') return 'Global (' + L.quantLabel(L.getGlobalQuantize()) + ')';
    const opt = L.QUANT_OPTIONS.find((o) => o[0] === q);
    return opt ? opt[1] : String(q || '1 Bar');
  };

  L.toEngineQuantize = function (q) {
    const key = q === 'global' ? L.getGlobalQuantize() : (L.toQuantKey(q) || L.DEFAULT_GLOBAL_QUANT);
    return (key === 'thirtysecond' && !L.engineSupports32nd()) ? null : key;
  };

  function persistQuantState() {
    const copy = Object.assign({}, slotQuantModes);
    if (S.session) S.session.clipQuantModes = copy;
    writePersistedSession({ launchQuantize: L.getGlobalQuantize(), clipQuantModes: copy });
  }

  L.getSlotQuantize = function (trackId, slot) {
    const k = slotKey(trackId, slot);
    if (Object.prototype.hasOwnProperty.call(slotQuantModes, k)) return slotQuantModes[k];
    const dc = findDemoClip(trackId, slot);
    return dc && dc.launch && VALID_CLIP_QUANT.has(dc.launch.quantize) ? dc.launch.quantize : 'global';
  };

  L.getEffectiveQuantize = function (trackId, slot) {
    const q = L.getSlotQuantize(trackId, slot);
    if (q !== 'global') return q;
    if (!globalQuantDirty) {
      const cs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null;
      if (cs && !cs.empty && cs.quantize && cs.quantize !== 'global') {
        const engKey = L.toQuantKey(cs.quantize);
        if (engKey) return engKey;
      }
    }
    return L.getGlobalQuantize();
  };

  L.syncGlobalUI = function () {
    const q = L.getGlobalQuantize();
    const opt = L.QUANT_OPTIONS.find((o) => o[0] === q);
    const lbl = opt ? opt[1] : '1 Bar';
    if (globalSelEl) globalSelEl.value = q;
    const doc = typeof document !== 'undefined' ? document : null;
    const tq = doc && doc.getElementById ? doc.getElementById('globalQuant') : null;
    if (tq && L.toQuantKey(tq.value) !== q) tq.value = lbl;
    if (S.ui) S.ui.globalQuant = lbl;
    const cpq = doc && doc.getElementById ? doc.getElementById('cuePropQuant') : null;
    if (cpq && cpq.options && cpq.options.length && cpq.options[0].value === 'global') cpq.options[0].textContent = 'Global (' + lbl + ')';
  };

  async function sendSlotQuantizeToEngine(trackId, slot, quantKey) {
    if (!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function') || (HX.mcp.has && !HX.mcp.has('cue_set_props'))) return null;
    const wireQ = quantKey === 'global' && engineSupportsGlobalQuant === true ? 'global' : L.toEngineQuantize(quantKey);
    if (!wireQ) { notify32ndUnsupported(false); return { supported: false, reason: 'thirtysecond-unsupported' }; }
    if (typeof HX.bumpGridEditGen === 'function') HX.bumpGridEditGen();
    try {
      const r = await HX.mcp.call('cue_set_props', { track_id: trackId, slot, quantize: wireQ }, { quiet: true });
      if (wireQ === 'thirtysecond') engineSupports32nd = true;
      if (wireQ === 'global') engineSupportsGlobalQuant = true;
      const cs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null;
      if (cs) cs.quantize = wireQ;
      if (typeof HX.bumpGridEditGen === 'function') HX.bumpGridEditGen();
      if (HX.cues && typeof HX.cues.kick === 'function') HX.cues.kick();
      return r;
    } catch (e) {
      const msg = String((e && e.message) || '');
      if (wireQ === 'thirtysecond' && /quantize|thirtysecond/i.test(msg)) { notify32ndUnsupported(true); return { supported: false, reason: 'thirtysecond-unsupported' }; }
      if (wireQ === 'global' && /quantize|global/i.test(msg)) { engineSupportsGlobalQuant = false; return sendSlotQuantizeToEngine(trackId, slot, L.getGlobalQuantize()); }
      return null;
    }
  }

  L.setSlotQuantize = async function (trackId, slot, quant) {
    const q = quant === 'global' ? 'global' : L.toQuantKey(quant);
    if (!q) return null;
    if (q === 'thirtysecond' && !L.engineSupports32nd()) { notify32ndUnsupported(false); return { supported: false }; }
    const k = slotKey(trackId, slot), prev = slotQuantModes[k];
    slotQuantModes[k] = q;
    persistQuantState();
    const r = await sendSlotQuantizeToEngine(trackId, slot, q);
    if (r && r.supported === false) {
      if (prev !== undefined) slotQuantModes[k] = prev; else delete slotQuantModes[k];
      persistQuantState();
      return r;
    }
    if (HX.emit) HX.emit('slot-quant', { trackId, slot, quantize: q, effective: L.getEffectiveQuantize(trackId, slot) });
    return r;
  };

  L.syncGlobalQuantizeToEngine = async function (q) {
    const key = L.toQuantKey(q) || L.getGlobalQuantize();
    if (!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function')) return { synced: 0 };
    const wireQ = L.toEngineQuantize(key);
    if (!wireQ) { notify32ndUnsupported(false); return { synced: 0, supported: false }; }

    const globalTool = hasAdvertisedTool('cue_set_global_quantize') ? 'cue_set_global_quantize'
      : hasAdvertisedTool('session_set_launch_quantize') ? 'session_set_launch_quantize'
        : hasAdvertisedTool('session_set_global_quantize') ? 'session_set_global_quantize' : null;
    if (globalTool) {
      try {
        await HX.mcp.call(globalTool, { quantize: wireQ }, { quiet: true });
        if (wireQ === 'thirtysecond') engineSupports32nd = true;
      } catch (e) {
        if (wireQ === 'thirtysecond' && /quantize|thirtysecond/i.test(String((e && e.message) || ''))) { notify32ndUnsupported(true); return { synced: 0, supported: false }; }
      }
    }

    const cues = HX.cues;
    if (!cues || !cues.tracks || (HX.mcp.has && !HX.mcp.has('cue_set_props'))) return { synced: 0, quantize: wireQ };
    const seq = ++globalSyncSeq;
    const calls = [], touched = [];
    for (const tid of Object.keys(cues.tracks)) {
      const tr = cues.tracks[tid];
      if (!tr || !tr.slots) continue;
      for (const sk of Object.keys(tr.slots)) {
        const s = tr.slots[sk];
        if (!s || s.empty) continue;
        const n = Number(s.slot != null ? s.slot : sk);
        if (L.getSlotQuantize(tid, n) !== 'global') continue;
        if (globalSyncInFlight === 0 && s.quantize === wireQ) continue;
        calls.push({ name: 'cue_set_props', args: { track_id: tid, slot: n, quantize: wireQ } });
        touched.push(s);
      }
    }
    if (!calls.length) return { synced: 0, quantize: wireQ };
    globalSyncInFlight += 1;
    try {
      if (typeof HX.mcp.callBatch === 'function' && calls.length > 1) await HX.mcp.callBatch(calls, { quiet: true });
      else for (let i = 0; i < calls.length; i++) await HX.mcp.call(calls[i].name, calls[i].args, { quiet: true });
      if (wireQ === 'thirtysecond') engineSupports32nd = true;
      if (seq === globalSyncSeq) {
        for (let i = 0; i < touched.length; i++) touched[i].quantize = wireQ;
      }
      if (typeof cues.kick === 'function') cues.kick();
      return { synced: touched.length, quantize: wireQ };
    } catch (e) {
      if (wireQ === 'thirtysecond' && /quantize|thirtysecond/i.test(String((e && e.message) || ''))) {
        if (S.session) S.session.launchQuantize = 'sixteenth';
        persistQuantState(); notify32ndUnsupported(true);
        return { synced: 0, supported: false };
      }
      return { synced: 0, error: String((e && e.message) || e) };
    } finally {
      globalSyncInFlight = Math.max(0, globalSyncInFlight - 1);
    }
  };

  L.beforeSlotLaunch = async function (trackId, slot) {
    if (!globalQuantDirty || !(HX.mcp && HX.mcp.connected && HX.cues && typeof HX.cues.slot === 'function')) return;
    if (L.getSlotQuantize(trackId, slot) !== 'global') return;
    const cs = HX.cues.slot(trackId, slot);
    const want = cs && !cs.empty ? L.toEngineQuantize(L.getGlobalQuantize()) : null;
    if (want && cs.quantize !== want) await sendSlotQuantizeToEngine(trackId, slot, 'global');
  };

  L.setGlobalQuantize = async function (q) {
    q = L.toQuantKey(q);
    if (!q) return { synced: 0 };
    if (q === 'thirtysecond' && !L.engineSupports32nd()) { notify32ndUnsupported(false); return { synced: 0, supported: false }; }
    const before = L.getGlobalQuantize();
    globalQuantDirty = true;
    if (before === q) { L.syncGlobalUI(); persistQuantState(); return L.syncGlobalQuantizeToEngine(q); }
    const labelOpt = L.QUANT_OPTIONS.find((o) => o[0] === q);
    if (typeof HX.commit === 'function') {
      await HX.commit('Global Launch Quantization: ' + (labelOpt ? labelOpt[1] : q), [{ trackId: null, param: 'globalLaunchQuant', before, after: q }]);
      return lastGlobalSyncPromise;
    }
    if (S.session) S.session.launchQuantize = q;
    persistQuantState(); L.syncGlobalUI();
    return L.syncGlobalQuantizeToEngine(q);
  };

  L.getClipConfig = function (clip) { return L.normalizeClipConfig(clip && clip.launch); };

  /* ── Follow Action Groups & Pure Resolver ── */
  const state = {
    globalFollowEnabled: true,
    get engineSupportsLegato() { return engineSupportsLegato; }, set engineSupportsLegato(v) { engineSupportsLegato = v; },
    get engineSupportsAnyOther() { return engineSupportsAnyOther; }, set engineSupportsAnyOther(v) { engineSupportsAnyOther = v; },
    get globalQuantDirty() { return globalQuantDirty; }, set globalQuantDirty(v) { globalQuantDirty = v; },
    setGlobalSelEl(el) { globalSelEl = el; },
  };
  L.isGlobalFollowEnabled = function () { return !!state.globalFollowEnabled; };

  function getTrackSlotOccupancy(source) {
    if (Array.isArray(source)) return source.map((v) => !!(v && (typeof v !== 'object' || !v.empty)));
    if (typeof source === 'string') {
      if (HX.cues && HX.cues.tracks && HX.cues.tracks[source] && HX.cues.tracks[source].slots) {
        const slMap = HX.cues.tracks[source].slots, rows = Math.max(16, Number(HX.cues.rows) || 16), mask = new Array(rows).fill(false);
        for (const k of Object.keys(slMap)) {
          const s = slMap[k], idx = Number(s && s.slot != null ? s.slot : k);
          if (Number.isInteger(idx) && idx >= 0 && idx < rows && s && !s.empty) mask[idx] = true;
        }
        return mask;
      }
      if (Array.isArray(S.scenes) && S.session && Array.isArray(S.session.tracks)) {
        const ti = S.session.tracks.findIndex((t) => t && t.id === source);
        if (ti >= 0) return S.scenes.map((sc) => !!(sc && sc.slots && sc.slots[ti]));
      }
      return null;
    }
    if (source && typeof source === 'object') {
      if (Array.isArray(source.occupancy)) return getTrackSlotOccupancy(source.occupancy);
      const keys = Object.keys(source).map(Number).filter((x) => Number.isInteger(x) && x >= 0);
      const mask = new Array(Math.max(16, keys.length ? Math.max(...keys) + 1 : 0)).fill(false);
      for (const idx of keys) mask[idx] = !!(source[idx] && (typeof source[idx] !== 'object' || !source[idx].empty));
      return mask;
    }
    return null;
  }

  L.findFollowGroup = function (slotsOrCount, slotIdx) {
    const cur = Math.floor(Number(slotIdx) || 0);
    if (typeof slotsOrCount === 'number') {
      const n = Math.max(0, Math.floor(slotsOrCount));
      if (n <= 0 || cur < 0 || cur >= n) return { start: cur, end: cur, slots: [], isCountMode: true };
      return { start: 0, end: n - 1, slots: Array.from({ length: n }, (_, i) => i), isCountMode: true };
    }
    const mask = getTrackSlotOccupancy(slotsOrCount);
    if (!mask || cur < 0 || cur >= mask.length || !mask[cur]) return { start: cur, end: cur, slots: [], isCountMode: false };
    let start = cur, end = cur;
    while (start > 0 && mask[start - 1]) start -= 1;
    while (end + 1 < mask.length && mask[end + 1]) end += 1;
    return { start, end, slots: Array.from({ length: end - start + 1 }, (_, i) => start + i), isCountMode: false };
  };

  function translateFollowActionForEngine(action, slotIdx, occupancy, explicitTargets) {
    if (!action || action === 'none') return { action: 'none' };
    if (action === 'stop' || action === 'again') return { action };
    if (action === 'jump') {
      const tg = normJumpTargets(explicitTargets);
      return { action: 'jump', targets: tg.length ? tg : [(Math.max(0, Number(slotIdx) || 0) + 1) % Math.max(16, totalSceneRows())] };
    }
    const group = occupancy != null && slotIdx != null ? L.findFollowGroup(occupancy, slotIdx) : null;
    if (action === 'any') {
      if (engineSupportsAnyOther === true) return { action: 'any' };
      return { action: 'jump', targets: group && group.slots.length ? group.slots : [slotIdx != null ? slotIdx : 0] };
    }
    if (action === 'other') {
      if (engineSupportsAnyOther === true) return { action: 'other' };
      const others = group ? group.slots.filter((i) => i !== slotIdx) : [];
      return others.length ? { action: 'jump', targets: others } : { action: 'none', singleClipOther: true };
    }
    if (group && group.slots.length && !group.isCountMode) {
      if (action === 'first') return { action: 'jump', targets: [group.start] };
      if (action === 'last') return { action: 'jump', targets: [group.end] };
      if (action === 'next') return { action: 'jump', targets: [slotIdx < group.end ? slotIdx + 1 : group.start] };
      if (action === 'prev') return { action: 'jump', targets: [slotIdx > group.start ? slotIdx - 1 : group.end] };
    }
    return { action: ENGINE_ACTION_MAP[action] || 'none' };
  }

  L.toEngineProps = function (cfg, ctx) {
    const c = L.normalizeClipConfig(cfg), effQuant = c.quantize === 'global' ? L.getGlobalQuantize() : c.quantize;
    const active = c.follow.enabled && state.globalFollowEnabled;
    const slotIdx = ctx && ctx.slot != null ? Number(ctx.slot) : null, occ = ctx ? (ctx.occupancy || ctx.trackId || null) : null;
    const fa1 = active ? translateFollowActionForEngine(c.follow.actionA, slotIdx, occ, c.follow.jumpTargetsA) : { action: 'none' };
    const fa2 = active ? translateFollowActionForEngine(c.follow.actionB, slotIdx, occ, c.follow.jumpTargetsB) : { action: 'none' };
    const props = {
      launch_style: ENGINE_STYLE_MAP[c.mode] || 'retrigger', quantize: L.toEngineQuantize(effQuant) || 'sixteenth',
      follow_action: fa1.action, follow_action2: fa2.action,
      follow_probability: Math.max(0, Math.min(100, 100 - c.follow.chanceA)),
      follow_count: c.follow.linked ? c.follow.multiplier : 1,
      follow_length_bars: c.follow.linked ? 0 : ((c.follow.bars > 0 || (!c.follow.beats && !c.follow.sixteenths)) ? Math.max(1, c.follow.bars) : 0),
      follow_length_beats: c.follow.linked ? 0 : Math.max(0, Math.min(15, c.follow.beats || 0)),
      follow_length_sixteenths: c.follow.linked ? 0 : Math.max(0, Math.min(15, c.follow.sixteenths || 0)),
    };
    if (fa1.targets && fa1.targets.length) props.jump_targets = fa1.targets;
    if (fa2.targets && fa2.targets.length) props.jump_targets2 = fa2.targets;
    if (engineSupportsLegato !== false) props.legato = !!c.legato;
    return props;
  };

  L.resolveFollowAction = function (slotIdx, totalSlotsOrOccupancy, cfg, rng) {
    const rand = typeof rng === 'function' ? rng : Math.random, f = cfg && cfg.follow ? cfg.follow : cfg;
    if (!f || !f.enabled || (f.respectGlobal !== false && !state.globalFollowEnabled)) return { action: 'none', targetSlot: null };
    const chanceA = Number.isFinite(Number(f.chanceA)) ? Math.max(0, Math.min(100, Number(f.chanceA))) : 100;
    const pickA = rand() * 100 < chanceA;
    const chosen = pickA ? (VALID_ACTION.has(f.actionA) ? f.actionA : 'none') : (VALID_ACTION.has(f.actionB) ? f.actionB : 'none');
    const cur = Math.floor(Number(slotIdx) || 0), group = L.findFollowGroup(totalSlotsOrOccupancy, cur), slots = group.slots, n = slots.length;
    switch (chosen) {
      case 'none': case 'stop': return { action: chosen, targetSlot: null };
      case 'again': return { action: 'again', targetSlot: n > 0 ? Math.max(group.start, Math.min(group.end, cur)) : null };
      case 'prev': return { action: 'prev', targetSlot: n <= 0 ? null : (group.isCountMode ? Math.max(0, cur - 1) : (cur > group.start ? cur - 1 : group.end)) };
      case 'next': return { action: 'next', targetSlot: n <= 0 ? null : (group.isCountMode ? Math.min(n - 1, cur + 1) : (cur < group.end ? cur + 1 : group.start)) };
      case 'first': return { action: 'first', targetSlot: n > 0 ? group.start : null };
      case 'last': return { action: 'last', targetSlot: n > 0 ? group.end : null };
      case 'any': return { action: 'any', targetSlot: n > 0 ? slots[Math.min(n - 1, Math.floor(rand() * n))] : null };
      case 'other': {
        const others = n > 1 ? slots.filter((s) => s !== cur) : [];
        return { action: 'other', targetSlot: others.length ? others[Math.min(others.length - 1, Math.floor(rand() * others.length))] : null };
      }
      case 'jump': {
        const raw = pickA ? (Array.isArray(f.jumpTargetsA) ? f.jumpTargetsA : (f.jumpTargetA != null ? [f.jumpTargetA] : []))
          : (Array.isArray(f.jumpTargetsB) ? f.jumpTargetsB : (f.jumpTargetB != null ? [f.jumpTargetB] : []));
        const tg = normJumpTargets(raw);
        return { action: 'jump', targetSlot: tg.length ? tg[Math.min(tg.length - 1, Math.floor(rand() * tg.length))] : null };
      }
      default: return { action: 'none', targetSlot: null };
    }
  };

  function clipOf(id) { const f = HX.findClip && HX.findClip(id); return f && f.clip; }

  L.setClipConfig = function (track, clip, patch, label) {
    if (!clip) return Promise.resolve();
    const before = L.getClipConfig(clip), fPatch = patch.follow ? Object.assign({}, patch.follow) : {};
    if (fPatch.linked === undefined && (fPatch.bars !== undefined || fPatch.beats !== undefined || fPatch.sixteenths !== undefined)) fPatch.linked = false;
    const merged = L.normalizeClipConfig({
      mode: patch.mode !== undefined ? patch.mode : before.mode,
      quantize: patch.quantize !== undefined ? patch.quantize : before.quantize,
      legato: patch.legato !== undefined ? patch.legato : before.legato,
      follow: Object.assign({}, before.follow, fPatch),
    });
    if (JSON.stringify(before) === JSON.stringify(merged)) return Promise.resolve();
    const op = { trackId: track ? track.id : null, param: 'clipLaunch', key: clip.id, slot: clip.slotIdx != null ? clip.slotIdx : null, before, after: merged };
    if (typeof HX.commit === 'function') return HX.commit(label || ('Launch settings: ' + (clip.name || 'clip')), [op]);
    clip.launch = merged;
    return Promise.resolve();
  };

  H.globalLaunchQuant = {
    storeOwned: true, get: () => L.getGlobalQuantize(),
    apply(op, v) {
      const next = VALID_QUANT.has(v) ? v : L.DEFAULT_GLOBAL_QUANT;
      if (S.session) S.session.launchQuantize = next;
      globalQuantDirty = true;
      persistQuantState(); L.syncGlobalUI();
      lastGlobalSyncPromise = L.syncGlobalQuantizeToEngine(next);
      if (HX.emit) HX.emit('launch-quant', next);
    },
    send() { return Promise.resolve({ ok: true }); },
  };

  H.clipLaunch = {
    storeOwned: true, undo: 'clip launch settings', get: (op) => L.getClipConfig(clipOf(op.key)),
    apply(op, v) {
      const c = clipOf(op.key);
      if (c) c.launch = L.normalizeClipConfig(v);
      if (typeof L.syncClipUI === 'function') L.syncClipUI(c);
      if (HX.emit) HX.emit('clip-launch', { clipId: op.key, config: c && c.launch });
    },
    call(op, v) {
      if (!(HX.mcp && HX.mcp.connected && HX.mcp.has && HX.mcp.has('cue_set_props')) || op.trackId == null || op.slot == null) return null;
      return { tool: 'cue_set_props', args: Object.assign({ track_id: op.trackId, slot: op.slot }, L.toEngineProps(v, { trackId: op.trackId, slot: op.slot })) };
    },
  };

  function hydrateQuantState() {
    for (const k of Object.keys(slotQuantModes)) delete slotQuantModes[k];
    const saved = readPersistedSession();
    if (saved.clipQuantModes && typeof saved.clipQuantModes === 'object') Object.assign(slotQuantModes, saved.clipQuantModes);
    if (S.session && S.session.clipQuantModes) Object.assign(slotQuantModes, S.session.clipQuantModes);
    if (saved.launchQuantize && VALID_QUANT.has(saved.launchQuantize) && S.session && !S.session.launchQuantize) S.session.launchQuantize = saved.launchQuantize;
    globalQuantDirty = false;
    if (typeof L.syncQuantOptionsUI === 'function') L.syncQuantOptionsUI(); else L.syncGlobalUI();
  }

  function remapSlotKeyMap(map, mapRow, copyFromTo) {
    const next = Object.create(null);
    for (const k of Object.keys(map)) {
      const p = parseSlotKey(k);
      if (!p) continue;
      const nr = mapRow(p.slot), val = map[k];
      if (!Number.isInteger(nr) || nr < 0) continue;
      if (val && typeof val === 'object') {
        const c = Object.assign({}, val);
        if ('slot' in c) c.slot = nr;
        if (Array.isArray(c.jump_targets)) c.jump_targets = c.jump_targets.map(mapRow).filter((x) => Number.isInteger(x) && x >= 0);
        if (Array.isArray(c.jump_targets2)) c.jump_targets2 = c.jump_targets2.map(mapRow).filter((x) => Number.isInteger(x) && x >= 0);
        next[slotKey(p.trackId, nr)] = c;
      } else next[slotKey(p.trackId, nr)] = val;
    }
    if (copyFromTo) {
      for (const k of Object.keys(next)) {
        const p = parseSlotKey(k);
        if (!p || p.slot !== copyFromTo.from) continue;
        const v = next[k];
        next[slotKey(p.trackId, copyFromTo.to)] = (v && typeof v === 'object') ? Object.assign({}, v, 'slot' in v ? { slot: copyFromTo.to } : {}) : v;
      }
    }
    for (const k of Object.keys(map)) delete map[k];
    Object.assign(map, next);
  }
  function batchMoveSlotKeyMap(map, moves, copy) {
    const snaps = (moves || []).map((m) => { const sk = slotKey(m.srcTid, m.srcRow), dk = slotKey(m.dstTid, m.dstRow); return { sk, dk, has: Object.prototype.hasOwnProperty.call(map, sk), val: map[sk] }; });
    if (!copy) snaps.forEach((s) => { delete map[s.sk]; });
    snaps.forEach((s) => { if (s.has) map[s.dk] = (s.val && typeof s.val === 'object') ? Object.assign({}, s.val) : s.val; else delete map[s.dk]; });
  }
  function remapQuantMaps(mapRow, copyFromTo) { remapSlotKeyMap(slotQuantModes, mapRow, copyFromTo); persistQuantState(); }
  function batchMoveQuantSlots(moves, copy) { batchMoveSlotKeyMap(slotQuantModes, moves, copy); persistQuantState(); }
  const captureQuantMap = () => Object.assign({}, slotQuantModes);
  const restoreQuantMap = (m) => { for (const k of Object.keys(slotQuantModes)) delete slotQuantModes[k]; if (m) Object.assign(slotQuantModes, m); persistQuantState(); };
  L._internal = {
    S, VALID_QUANT, VALID_CLIP_QUANT, VALID_MODE, VALID_ACTION, ENGINE_STYLE_MAP, FROM_ENGINE_STYLE, ENGINE_ACTION_MAP,
    state, slotKey, parseSlotKey, hasAdvertisedTool, readPersistedSession, writePersistedSession, normJumpTargets,
    findDemoClip, totalSceneRows, translateFollowActionForEngine, getTrackSlotOccupancy,
    remapSlotKeyMap, batchMoveSlotKeyMap, remapQuantMaps, batchMoveQuantSlots, captureQuantMap, restoreQuantMap,
  };
  hydrateQuantState();
  if (typeof HX.on === 'function') { HX.on('session', hydrateQuantState); HX.on('live', () => { engineSupports32nd = null; hydrateQuantState(); }); HX.on('cues-structure', () => { if (globalQuantDirty) L.syncGlobalQuantizeToEngine(L.getGlobalQuantize()); }); }
})();
