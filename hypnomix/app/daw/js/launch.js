/* HypnoMix · Ableton Live 12 Session View Follow Actions & Clip Launch Quantization.
   - Global Launch Quantization selector in Session view (default: 1 Bar)
   - Per-clip Launch settings in Clip Inspector (devices.js): Launch Mode, Quantization, Legato,
     and Follow Actions (Enabled, Bars, Action A, Action B, Chance A/B split)
   - Follow Action resolver: HX.launch.resolveFollowAction(slotIdx, totalSlots, cfg, rng)
   - Engine sync via cue_set_props when connected, mock state in Demo mode, as single undo steps via HX.commit. */
(function () {
  'use strict';
  const HX = window.HX || (window.HX = {});
  const S = HX.S || {};
  const h = HX.h;
  const H = (HX.opHandlers = HX.opHandlers || {});

  /* Preserve callable HX.launch(trackId, n) from transport.js / cues.js while attaching the HX.launch API */
  const L = typeof HX.launch === 'function' ? HX.launch : (HX.launch = function () {});

  L.QUANT_OPTIONS = [
    ['none', 'None'],
    ['8bars', '8 Bars'],
    ['4bars', '4 Bars'],
    ['2bars', '2 Bars'],
    ['bar', '1 Bar'],
    ['half', '1/2'],
    ['beat', '1/4'],
    ['eighth', '1/8'],
    ['sixteenth', '1/16'],
    ['thirtysecond', '1/32'],
  ];

  L.QUANT_SHORTCUTS = {
    '6': 'sixteenth',
    '7': 'eighth',
    '8': 'beat',
    '9': 'bar',
    '0': 'none',
  };

  L.CLIP_QUANT_OPTIONS = [['global', 'Global'], ...L.QUANT_OPTIONS];

  L.LAUNCH_MODES = [
    ['trigger', 'Trigger'],
    ['gate', 'Gate'],
    ['toggle', 'Toggle'],
    ['repeat', 'Repeat'],
  ];

  L.FOLLOW_ACTIONS = [
    ['none', 'None'],
    ['stop', 'Stop'],
    ['again', 'Again'],
    ['prev', 'Previous'],
    ['next', 'Next'],
    ['first', 'First'],
    ['last', 'Last'],
    ['any', 'Any'],
    ['other', 'Other'],
    ['jump', 'Jump'],
  ];

  L.DEFAULT_GLOBAL_QUANT = 'bar';

  L.DEFAULT_CLIP_CONFIG = function () {
    return {
      mode: 'trigger',
      quantize: 'global',
      legato: false,
      follow: {
        enabled: false,
        linked: true,
        multiplier: 1,
        bars: 1,
        beats: 0,
        sixteenths: 0,
        actionA: 'none',
        actionB: 'none',
        chanceA: 100,
        jumpTargetsA: [],
        jumpTargetsB: [],
      },
    };
  };

  L.DEFAULT_SCENE_FOLLOW = function () {
    return {
      enabled: false,
      bars: 4,
      beats: 0,
      sixteenths: 0,
      actionA: 'next',
      actionB: 'none',
      chanceA: 100,
      jumpTargetsA: [],
      jumpTargetsB: [],
    };
  };

  const VALID_QUANT = new Set(L.QUANT_OPTIONS.map((o) => o[0]));
  const VALID_CLIP_QUANT = new Set(L.CLIP_QUANT_OPTIONS.map((o) => o[0]));
  const VALID_MODE = new Set(L.LAUNCH_MODES.map((o) => o[0]));
  const VALID_ACTION = new Set(L.FOLLOW_ACTIONS.map((o) => o[0]));

  const ENGINE_STYLE_MAP = {
    trigger: 'retrigger',
    gate: 'gate',
    toggle: 'toggle',
    repeat: 'repeat',
  };

  const FROM_ENGINE_STYLE = {
    oneshot: 'trigger',
    retrigger: 'trigger',
    gate: 'gate',
    toggle: 'toggle',
    repeat: 'repeat',
  };

  const ENGINE_ACTION_MAP = {
    none: 'none',
    stop: 'stop',
    again: 'again',
    prev: 'prev',
    next: 'next',
    first: 'first',
    last: 'last',
    any: 'jump',
    other: 'jump',
    jump: 'jump',
  };

  L.quantizeToBeats = function (q, beatsPerBar) {
    const bpb = beatsPerBar > 0 ? beatsPerBar : 4;
    switch (q) {
      case 'none': return 0;
      case '8bars': return bpb * 8;
      case '4bars': return bpb * 4;
      case '2bars': return bpb * 2;
      case 'bar': return bpb;
      case 'half': return bpb / 2;
      case 'beat': return 1;
      case 'eighth': return 0.5;
      case 'sixteenth': return 0.25;
      case 'thirtysecond': return 0.125;
      default: return bpb;
    }
  };

  function normJumpTargets(arr) {
    if (!Array.isArray(arr)) return [];
    const seen = new Set();
    const out = [];
    for (let i = 0; i < arr.length; i++) {
      const v = Math.floor(Number(arr[i]));
      if (Number.isInteger(v) && v >= 0 && v <= 15 && !seen.has(v)) {
        seen.add(v);
        out.push(v);
      }
    }
    return out.sort((a, b) => a - b);
  }

  L.normalizeClipConfig = function (raw) {
    const def = L.DEFAULT_CLIP_CONFIG();
    if (!raw || typeof raw !== 'object') return def;
    const f = raw.follow && typeof raw.follow === 'object' ? raw.follow : {};
    const linked = f.linked !== undefined ? !!f.linked : (f.bars === undefined && f.beats === undefined && f.sixteenths === undefined);
    const multiplier = Math.max(1, Math.min(128, Math.round(Number(f.multiplier) || 1)));
    const bars = Math.max(0, Math.min(1024, Math.round(f.bars !== undefined ? Number(f.bars) : 1)));
    const beats = Math.max(0, Math.min(32, Math.round(Number(f.beats) || 0)));
    const sixteenths = Math.max(0, Math.min(15, Math.round(Number(f.sixteenths) || 0)));
    const safeBars = (bars === 0 && beats === 0 && sixteenths === 0) ? 1 : bars;
    const rawChance = f.chanceA !== undefined ? Number(f.chanceA) : 100;
    const chanceA = Number.isFinite(rawChance) ? Math.max(0, Math.min(100, Math.round(rawChance))) : 100;
    return {
      mode: VALID_MODE.has(raw.mode) ? raw.mode : def.mode,
      quantize: VALID_CLIP_QUANT.has(raw.quantize) ? raw.quantize : def.quantize,
      legato: !!raw.legato,
      follow: {
        enabled: !!f.enabled,
        linked,
        multiplier,
        bars: safeBars,
        beats,
        sixteenths,
        actionA: VALID_ACTION.has(f.actionA) ? f.actionA : def.follow.actionA,
        actionB: VALID_ACTION.has(f.actionB) ? f.actionB : def.follow.actionB,
        chanceA,
        jumpTargetsA: normJumpTargets(f.jumpTargetsA),
        jumpTargetsB: normJumpTargets(f.jumpTargetsB),
      },
    };
  };

  L.normalizeSceneFollow = function (raw) {
    const def = L.DEFAULT_SCENE_FOLLOW();
    if (!raw || typeof raw !== 'object') return def;
    const bars = Math.max(0, Math.min(1024, Math.round(raw.bars !== undefined ? Number(raw.bars) : def.bars)));
    const beats = Math.max(0, Math.min(32, Math.round(Number(raw.beats) || 0)));
    const sixteenths = Math.max(0, Math.min(15, Math.round(Number(raw.sixteenths) || 0)));
    const safeBars = (bars === 0 && beats === 0 && sixteenths === 0) ? 1 : bars;
    const rawChance = raw.chanceA !== undefined ? Number(raw.chanceA) : 100;
    const chanceA = Number.isFinite(rawChance) ? Math.max(0, Math.min(100, Math.round(rawChance))) : 100;
    return {
      enabled: !!raw.enabled,
      bars: safeBars,
      beats,
      sixteenths,
      actionA: VALID_ACTION.has(raw.actionA) ? raw.actionA : def.actionA,
      actionB: VALID_ACTION.has(raw.actionB) ? raw.actionB : def.actionB,
      chanceA,
      jumpTargetsA: normJumpTargets(raw.jumpTargetsA),
      jumpTargetsB: normJumpTargets(raw.jumpTargetsB),
    };
  };

  L.followDurationBeats = function (follow, clipBeats, beatsPerBar) {
    const bpb = beatsPerBar > 0 ? beatsPerBar : 4;
    if (!follow) return bpb;
    if (follow.linked) {
      const len = clipBeats > 0 ? clipBeats : bpb;
      const mult = Math.max(1, Math.round(Number(follow.multiplier) || 1));
      return Math.max(0.25, len * mult);
    }
    const bars = Math.max(0, Number(follow.bars) || 0);
    const beats = Math.max(0, Number(follow.beats) || 0);
    const sixteenths = Math.max(0, Number(follow.sixteenths) || 0);
    return Math.max(0.25, bars * bpb + beats + sixteenths * 0.25);
  };

  L.getGlobalQuantize = function () {
    const q = S.session && S.session.launchQuantize;
    return VALID_QUANT.has(q) ? q : L.DEFAULT_GLOBAL_QUANT;
  };

  /* The transport select (#globalQuant) and Settings use labels ('1 Bar', '1/4', '1/32');
     the store uses keys ('bar', 'beat', 'thirtysecond'). Map either to a key so all three controls share one value. */
  L.toQuantKey = function (q) {
    if (VALID_QUANT.has(q)) return q;
    const raw = String(q || '').trim();
    if (raw === '1/32' || raw.toLowerCase() === 'thirtysecond' || raw === '32nd') return 'thirtysecond';
    const low = raw.toLowerCase();
    const opt = L.QUANT_OPTIONS.find((o) => o[1] === raw || o[1].toLowerCase() === low);
    return opt ? opt[0] : null;
  };

  L.quantLabel = function (q) {
    if (q === 'global') return 'Global (' + L.quantLabel(L.getGlobalQuantize()) + ')';
    const opt = L.QUANT_OPTIONS.find((o) => o[0] === q);
    return opt ? opt[1] : String(q || '1 Bar');
  };

  /* Per-slot quantization override registry (default: 'global').
     Slots set to 'global' follow Global Launch Quantization; explicit values stay independent. */
  const slotQuantModes = Object.create(null);
  let engineSupports32nd = null;
  let engineSupportsGlobalQuant = null;
  let globalQuantDirty = false;

  function slotKey(trackId, slot) {
    return String(trackId) + ':' + String(slot);
  }

  function hasAdvertisedTool(name) {
    if (!(HX.mcp && HX.mcp.connected)) return false;
    const tools = HX.mcp.tools;
    if (Array.isArray(tools) && tools.length > 0) return tools.includes(name);
    return typeof HX.mcp.has === 'function' ? !!HX.mcp.has(name) : false;
  }

  L.toEngineQuantize = function (q) {
    const key = q === 'global' ? L.getGlobalQuantize() : (L.toQuantKey(q) || L.DEFAULT_GLOBAL_QUANT);
    if (key === 'thirtysecond' && engineSupports32nd === false) return 'sixteenth';
    return key;
  };

  L.getSlotQuantize = function (trackId, slot) {
    const k = slotKey(trackId, slot);
    if (Object.prototype.hasOwnProperty.call(slotQuantModes, k)) {
      return slotQuantModes[k];
    }
    const cs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null;
    if (cs && cs.quantize === 'global') return 'global';
    const dc = findDemoClip(trackId, slot);
    if (dc && dc.launch && VALID_CLIP_QUANT.has(dc.launch.quantize)) return dc.launch.quantize;
    return 'global';
  };

  L.getEffectiveQuantize = function (trackId, slot) {
    const q = L.getSlotQuantize(trackId, slot);
    return q === 'global' ? L.getGlobalQuantize() : q;
  };

  /* Spec 4.3: Follow Actions ignore Global quantization, but respect explicit per-clip quantization. */
  L.getEffectiveFollowQuantize = function (trackId, slot, cfg) {
    const explicit = cfg && VALID_CLIP_QUANT.has(cfg.quantize) ? cfg.quantize : L.getSlotQuantize(trackId, slot);
    return explicit === 'global' ? 'none' : explicit;
  };

  async function sendSlotQuantizeToEngine(trackId, slot, quantKey) {
    if (!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function')) return null;
    if (HX.mcp.has && !HX.mcp.has('cue_set_props')) return null;
    let wireQ = quantKey === 'global' && engineSupportsGlobalQuant === true
      ? 'global'
      : L.toEngineQuantize(quantKey);
    try {
      const r = await HX.mcp.call('cue_set_props', { track_id: trackId, slot, quantize: wireQ }, { quiet: true });
      if (wireQ === 'thirtysecond') engineSupports32nd = true;
      if (wireQ === 'global') engineSupportsGlobalQuant = true;
      const cs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null;
      if (cs) cs.quantize = wireQ;
      return r;
    } catch (e) {
      const msg = String((e && e.message) || '');
      if (wireQ === 'thirtysecond' && /quantize|thirtysecond/i.test(msg)) {
        engineSupports32nd = false;
        wireQ = 'sixteenth';
        try {
          const r2 = await HX.mcp.call('cue_set_props', { track_id: trackId, slot, quantize: wireQ }, { quiet: true });
          const cs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null;
          if (cs) cs.quantize = wireQ;
          return r2;
        } catch (_) { return null; }
      }
      if (wireQ === 'global' && /quantize|global/i.test(msg)) {
        engineSupportsGlobalQuant = false;
        return sendSlotQuantizeToEngine(trackId, slot, L.getGlobalQuantize());
      }
      return null;
    }
  }

  L.setSlotQuantize = async function (trackId, slot, quant) {
    const q = quant === 'global' ? 'global' : L.toQuantKey(quant);
    if (!q) return null;
    slotQuantModes[slotKey(trackId, slot)] = q;
    if (S.session) {
      S.session.clipQuantModes = Object.assign({}, S.session.clipQuantModes || {}, { [slotKey(trackId, slot)]: q });
    }
    const r = await sendSlotQuantizeToEngine(trackId, slot, q);
    if (HX.emit) HX.emit('slot-quant', { trackId, slot, quantize: q, effective: L.getEffectiveQuantize(trackId, slot) });
    return r;
  };

  /* Push Global Launch Quantization to the engine:
     1) If the engine advertises a dedicated global quantize MCP tool, call it.
     2) Also batch-update every filled cue slot whose per-clip quantize is 'global' (leaving explicit overrides untouched). */
  L.syncGlobalQuantizeToEngine = async function (q) {
    const key = L.toQuantKey(q) || L.getGlobalQuantize();
    if (!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function')) return { synced: 0 };
    let wireQ = L.toEngineQuantize(key);

    /* 1. Dedicated engine tool if sv-engine provides one */
    const globalTool = hasAdvertisedTool('cue_set_global_quantize')
      ? 'cue_set_global_quantize'
      : hasAdvertisedTool('session_set_launch_quantize')
        ? 'session_set_launch_quantize'
        : hasAdvertisedTool('session_set_global_quantize')
          ? 'session_set_global_quantize'
          : null;
    if (globalTool) {
      try {
        await HX.mcp.call(globalTool, { quantize: wireQ }, { quiet: true });
        if (wireQ === 'thirtysecond') engineSupports32nd = true;
      } catch (e) {
        if (wireQ === 'thirtysecond' && /quantize|thirtysecond/i.test(String((e && e.message) || ''))) {
          engineSupports32nd = false;
          wireQ = 'sixteenth';
          try { await HX.mcp.call(globalTool, { quantize: wireQ }, { quiet: true }); } catch (_) {}
        }
      }
    }

    /* 2. Sync all filled cue slots that are set to 'global' */
    const cues = HX.cues;
    if (!cues || !cues.tracks || (HX.mcp.has && !HX.mcp.has('cue_set_props'))) {
      return { synced: 0, quantize: wireQ };
    }
    const calls = [];
    const touched = [];
    for (const tid of Object.keys(cues.tracks)) {
      const tr = cues.tracks[tid];
      if (!tr || !tr.slots) continue;
      for (const sk of Object.keys(tr.slots)) {
        const s = tr.slots[sk];
        if (!s || s.empty) continue;
        const n = Number(s.slot != null ? s.slot : sk);
        if (L.getSlotQuantize(tid, n) !== 'global') continue;
        if (s.quantize === wireQ) continue;
        calls.push({ name: 'cue_set_props', args: { track_id: tid, slot: n, quantize: wireQ } });
        touched.push({ tid, n, s });
      }
    }
    if (!calls.length) return { synced: 0, quantize: wireQ };
    try {
      if (typeof HX.mcp.callBatch === 'function' && calls.length > 1) {
        await HX.mcp.callBatch(calls, { quiet: true });
      } else {
        for (let i = 0; i < calls.length; i++) {
          await HX.mcp.call(calls[i].name, calls[i].args, { quiet: true });
        }
      }
      if (wireQ === 'thirtysecond') engineSupports32nd = true;
      for (let i = 0; i < touched.length; i++) touched[i].s.quantize = wireQ;
      if (typeof cues.kick === 'function') cues.kick();
      return { synced: touched.length, quantize: wireQ };
    } catch (e) {
      if (wireQ === 'thirtysecond' && /quantize|thirtysecond/i.test(String((e && e.message) || ''))) {
        engineSupports32nd = false;
        return L.syncGlobalQuantizeToEngine('sixteenth');
      }
      return { synced: 0, error: String((e && e.message) || e) };
    }
  };

  /* Hook for cues.js / clips.js: call before launching a slot so any newly populated 'global' slot matches Global Quant */
  L.beforeSlotLaunch = async function (trackId, slot) {
    if (!(HX.mcp && HX.mcp.connected && HX.cues && typeof HX.cues.slot === 'function')) return;
    if (L.getSlotQuantize(trackId, slot) !== 'global') return;
    const cs = HX.cues.slot(trackId, slot);
    if (!cs || cs.empty) return;
    const want = L.toEngineQuantize(L.getGlobalQuantize());
    if (cs.quantize !== want) {
      await sendSlotQuantizeToEngine(trackId, slot, 'global');
    }
  };

  L.setGlobalQuantize = function (q) {
    q = L.toQuantKey(q);
    if (!q) return Promise.resolve();
    const before = L.getGlobalQuantize();
    globalQuantDirty = true;
    if (before === q) {
      L.syncGlobalUI();
      return L.syncGlobalQuantizeToEngine(q);
    }
    const labelOpt = L.QUANT_OPTIONS.find((o) => o[0] === q);
    const label = 'Global Launch Quantization: ' + (labelOpt ? labelOpt[1] : q);
    if (typeof HX.commit === 'function') {
      return HX.commit(label, [{ trackId: null, param: 'globalLaunchQuant', before, after: q }]);
    }
    if (S.session) S.session.launchQuantize = q;
    L.syncGlobalUI();
    return L.syncGlobalQuantizeToEngine(q);
  };

  L.getClipConfig = function (clip) {
    return L.normalizeClipConfig(clip && clip.launch);
  };

  /* ── Follow Action Groups (empty slots end a group), Engine Translation & Global Toggle ── */
  let globalFollowEnabled = true;
  let engineSupportsAnyOther = null;
  const suspendedEngineFollows = Object.create(null);

  L.isGlobalFollowEnabled = function () {
    return !!globalFollowEnabled;
  };

  function getTrackSlotOccupancy(source) {
    if (Array.isArray(source)) {
      return source.map((v) => !!(v && (typeof v !== 'object' || !v.empty)));
    }
    if (typeof source === 'string') {
      if (HX.cues && HX.cues.tracks && HX.cues.tracks[source] && HX.cues.tracks[source].slots) {
        const slMap = HX.cues.tracks[source].slots;
        const rows = Math.max(16, Number(HX.cues.rows) || 16);
        const mask = new Array(rows).fill(false);
        for (const k of Object.keys(slMap)) {
          const s = slMap[k];
          const idx = Number(s && s.slot != null ? s.slot : k);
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
      const maxIdx = keys.length ? Math.max(...keys) + 1 : 0;
      const mask = new Array(Math.max(16, maxIdx)).fill(false);
      for (const idx of keys) {
        const s = source[idx];
        mask[idx] = !!(s && (typeof s !== 'object' || !s.empty));
      }
      return mask;
    }
    return null;
  }

  /* Spec 7.1: Group = consecutive filled slots on a track (empty slot ends a group). */
  L.findFollowGroup = function (slotsOrCount, slotIdx) {
    const cur = Math.floor(Number(slotIdx) || 0);
    if (typeof slotsOrCount === 'number') {
      const n = Math.max(0, Math.floor(slotsOrCount));
      if (n <= 0 || cur < 0 || cur >= n) return { start: cur, end: cur, slots: [], isCountMode: true };
      const slots = [];
      for (let i = 0; i < n; i++) slots.push(i);
      return { start: 0, end: n - 1, slots, isCountMode: true };
    }
    const mask = getTrackSlotOccupancy(slotsOrCount);
    if (!mask || cur < 0 || cur >= mask.length || !mask[cur]) {
      return { start: cur, end: cur, slots: [], isCountMode: false };
    }
    let start = cur;
    while (start > 0 && mask[start - 1]) start -= 1;
    let end = cur;
    while (end + 1 < mask.length && mask[end + 1]) end += 1;
    const slots = [];
    for (let i = start; i <= end; i++) slots.push(i);
    return { start, end, slots, isCountMode: false };
  };

  function translateFollowActionForEngine(action, slotIdx, occupancy, explicitTargets) {
    if (!action || action === 'none') return { action: 'none' };
    if (action === 'stop' || action === 'again') return { action };
    if (action === 'jump') {
      const tg = normJumpTargets(explicitTargets);
      return { action: 'jump', targets: tg.length ? tg : [(Math.max(0, Number(slotIdx) || 0) + 1) % 16] };
    }
    const group = occupancy != null && slotIdx != null ? L.findFollowGroup(occupancy, slotIdx) : null;
    if (action === 'any') {
      if (engineSupportsAnyOther === true) return { action: 'any' };
      const tg = group && group.slots.length ? group.slots : (slotIdx != null ? [slotIdx] : [0]);
      return { action: 'jump', targets: tg };
    }
    if (action === 'other') {
      if (engineSupportsAnyOther === true) return { action: 'other' };
      const others = group ? group.slots.filter((i) => i !== slotIdx) : [];
      if (!others.length) return { action: 'none' };
      return { action: 'jump', targets: others };
    }
    /* Group-boundary safety on engine 0.5.0: keep next/prev/first/last strictly inside the contiguous group! */
    if (group && group.slots.length && !group.isCountMode) {
      if (action === 'first') return { action: 'jump', targets: [group.start] };
      if (action === 'last') return { action: 'jump', targets: [group.end] };
      if (action === 'next') {
        const nxt = slotIdx < group.end ? slotIdx + 1 : group.start;
        return { action: 'jump', targets: [nxt] };
      }
      if (action === 'prev') {
        const prv = slotIdx > group.start ? slotIdx - 1 : group.end;
        return { action: 'jump', targets: [prv] };
      }
    }
    return { action: ENGINE_ACTION_MAP[action] || 'none' };
  }

  L.toEngineProps = function (cfg, ctx) {
    const c = L.normalizeClipConfig(cfg);
    const effQuant = c.quantize === 'global' ? L.getGlobalQuantize() : c.quantize;
    const active = c.follow.enabled && globalFollowEnabled;
    const slotIdx = ctx && ctx.slot != null ? Number(ctx.slot) : null;
    const occ = ctx ? (ctx.occupancy || ctx.trackId || null) : null;
    const fa1 = active ? translateFollowActionForEngine(c.follow.actionA, slotIdx, occ, c.follow.jumpTargetsA) : { action: 'none' };
    const fa2 = active ? translateFollowActionForEngine(c.follow.actionB, slotIdx, occ, c.follow.jumpTargetsB) : { action: 'none' };
    const props = {
      launch_style: ENGINE_STYLE_MAP[c.mode] || 'retrigger',
      quantize: L.toEngineQuantize(effQuant),
      follow_action: fa1.action,
      follow_action2: fa2.action,
      /* Engine follow_probability is the % chance of follow_action2 (Ableton Chance B = 100 - chanceA) */
      follow_probability: Math.max(0, Math.min(100, 100 - c.follow.chanceA)),
      follow_count: c.follow.linked ? c.follow.multiplier : 1,
      follow_length_bars: c.follow.linked ? 0 : Math.max(1, c.follow.bars),
    };
    if (fa1.targets && fa1.targets.length) props.jump_targets = fa1.targets;
    if (fa2.targets && fa2.targets.length) props.jump_targets2 = fa2.targets;
    if (engineSupportsLegato !== false) props.legato = !!c.legato;
    return props;
  };

  /* Follow Action resolver: pure, deterministic when rng is provided, group-aware (empty slots end a group).
     Returns { action, targetSlot } where targetSlot is a 0-based slot index or null. */
  L.resolveFollowAction = function (slotIdx, totalSlotsOrOccupancy, cfg, rng) {
    const rand = typeof rng === 'function' ? rng : Math.random;
    const f = cfg && cfg.follow ? cfg.follow : cfg;
    if (!f || !f.enabled) return { action: 'none', targetSlot: null };
    if (f.respectGlobal !== false && !globalFollowEnabled) return { action: 'none', targetSlot: null };

    const chanceA = Number.isFinite(Number(f.chanceA)) ? Math.max(0, Math.min(100, Number(f.chanceA))) : 100;
    const roll = rand() * 100;
    const pickA = roll < chanceA;
    const chosen = pickA
      ? (VALID_ACTION.has(f.actionA) ? f.actionA : 'none')
      : (VALID_ACTION.has(f.actionB) ? f.actionB : 'none');

    const cur = Math.floor(Number(slotIdx) || 0);
    const group = L.findFollowGroup(totalSlotsOrOccupancy, cur);
    const slots = group.slots;
    const n = slots.length;

    switch (chosen) {
      case 'none':
      case 'stop':
        return { action: chosen, targetSlot: null };
      case 'again':
        return { action: 'again', targetSlot: n > 0 ? Math.max(group.start, Math.min(group.end, cur)) : null };
      case 'prev':
        if (n <= 0) return { action: 'prev', targetSlot: null };
        if (group.isCountMode) return { action: 'prev', targetSlot: Math.max(0, cur - 1) };
        return { action: 'prev', targetSlot: cur > group.start ? cur - 1 : group.end };
      case 'next':
        if (n <= 0) return { action: 'next', targetSlot: null };
        if (group.isCountMode) return { action: 'next', targetSlot: Math.min(n - 1, cur + 1) };
        return { action: 'next', targetSlot: cur < group.end ? cur + 1 : group.start };
      case 'first':
        return { action: 'first', targetSlot: n > 0 ? group.start : null };
      case 'last':
        return { action: 'last', targetSlot: n > 0 ? group.end : null };
      case 'any': {
        if (n <= 0) return { action: 'any', targetSlot: null };
        const idx = Math.min(n - 1, Math.floor(rand() * n));
        return { action: 'any', targetSlot: slots[idx] };
      }
      case 'other': {
        if (n <= 1) return { action: 'other', targetSlot: null };
        const others = slots.filter((s) => s !== cur);
        if (!others.length) return { action: 'other', targetSlot: null };
        const idx = Math.min(others.length - 1, Math.floor(rand() * others.length));
        return { action: 'other', targetSlot: others[idx] };
      }
      case 'jump': {
        const rawTargets = pickA
          ? (Array.isArray(f.jumpTargetsA) ? f.jumpTargetsA : (f.jumpTargetA != null ? [f.jumpTargetA] : []))
          : (Array.isArray(f.jumpTargetsB) ? f.jumpTargetsB : (f.jumpTargetB != null ? [f.jumpTargetB] : []));
        const tg = normJumpTargets(rawTargets);
        if (!tg.length) return { action: 'jump', targetSlot: null };
        const idx = Math.min(tg.length - 1, Math.floor(rand() * tg.length));
        return { action: 'jump', targetSlot: tg[idx] };
      }
      default:
        return { action: 'none', targetSlot: null };
    }
  };

  function clipOf(id) {
    const f = HX.findClip && HX.findClip(id);
    return f && f.clip;
  }

  L.setClipConfig = function (track, clip, patch, label) {
    if (!clip) return Promise.resolve();
    const before = L.getClipConfig(clip);
    const fPatch = patch.follow ? Object.assign({}, patch.follow) : {};
    if (fPatch.linked === undefined && (fPatch.bars !== undefined || fPatch.beats !== undefined || fPatch.sixteenths !== undefined)) {
      fPatch.linked = false;
    }
    const merged = L.normalizeClipConfig({
      mode: patch.mode !== undefined ? patch.mode : before.mode,
      quantize: patch.quantize !== undefined ? patch.quantize : before.quantize,
      legato: patch.legato !== undefined ? patch.legato : before.legato,
      follow: Object.assign({}, before.follow, fPatch),
    });
    if (JSON.stringify(before) === JSON.stringify(merged)) return Promise.resolve();
    const op = {
      trackId: track ? track.id : null,
      param: 'clipLaunch',
      key: clip.id,
      slot: clip.slotIdx != null ? clip.slotIdx : null,
      before,
      after: merged,
    };
    const desc = label || ('Launch settings: ' + (clip.name || 'clip'));
    if (typeof HX.commit === 'function') {
      return HX.commit(desc, [op]);
    }
    clip.launch = merged;
    return Promise.resolve();
  };

  /* ── Store opHandlers (single undo steps via HX.commit) ── */
  let globalSelEl = null;
  L.syncGlobalUI = function () {
    const q = L.getGlobalQuantize();
    const opt = L.QUANT_OPTIONS.find((o) => o[0] === q);
    const lbl = opt ? opt[1] : '1 Bar';
    if (globalSelEl) globalSelEl.value = q;
    const doc = typeof document !== 'undefined' ? document : null;
    const tq = doc && doc.getElementById ? doc.getElementById('globalQuant') : null;
    if (tq && L.toQuantKey(tq.value) !== q) {
      tq.value = lbl;
    }
    if (S.ui) S.ui.globalQuant = lbl;
    /* Update any open per-clip Global option label in .cue-props */
    if (doc && doc.getElementById) {
      const cpq = doc.getElementById('cuePropQuant');
      if (cpq && cpq.options && cpq.options.length && cpq.options[0].value === 'global') {
        cpq.options[0].textContent = 'Global (' + lbl + ')';
      }
    }
  };

  H.globalLaunchQuant = {
    storeOwned: true,
    undo: 'global launch quantization',
    get: () => L.getGlobalQuantize(),
    apply(op, v) {
      const next = VALID_QUANT.has(v) ? v : L.DEFAULT_GLOBAL_QUANT;
      if (S.session) S.session.launchQuantize = next;
      globalQuantDirty = true;
      L.syncGlobalUI();
      L.syncGlobalQuantizeToEngine(next);
      if (HX.emit) HX.emit('launch-quant', next);
    },
  };

  H.clipLaunch = {
    storeOwned: true,
    undo: 'clip launch settings',
    get: (op) => {
      const c = clipOf(op.key);
      return L.getClipConfig(c);
    },
    apply(op, v) {
      const c = clipOf(op.key);
      if (c) c.launch = L.normalizeClipConfig(v);
      L.syncClipUI(c);
      if (HX.emit) HX.emit('clip-launch', { clipId: op.key, config: c && c.launch });
    },
    call(op, v) {
      if (!(HX.mcp && HX.mcp.connected && HX.mcp.has && HX.mcp.has('cue_set_props'))) return null;
      if (op.trackId == null || op.slot == null) return null;
      return {
        tool: 'cue_set_props',
        args: Object.assign({ track_id: op.trackId, slot: op.slot }, L.toEngineProps(v, { trackId: op.trackId, slot: op.slot })),
      };
    },
  };

  /* ── Session View Global Launch Quantization control (embedded inline in Scenes column header) ── */
  L.mountGlobalBar = function () {
    if (!h) return null;
    const sel = h('select#globalLaunchQuant.launch-q-sel', {
      'aria-label': 'Global Launch Quantization',
      title: 'Launch Quantization',
      'data-info': 'Global Launch Quantization for Session View clips (default: 1 Bar)',
    }, L.QUANT_OPTIONS.map((o) => h('option', { value: o[0] }, o[1])));
    sel.value = L.getGlobalQuantize();
    sel.addEventListener('change', () => L.setGlobalQuantize(sel.value));
    sel.addEventListener('click', (e) => e.stopPropagation());
    globalSelEl = sel;
    const btnUp = h('button#btnSceneUp', {
      type: 'button',
      'aria-label': 'Scene Up',
      title: 'Select previous scene (mappable in Key/MIDI Map mode)',
      'data-midi-target': 'sceneNav:up',
      'data-label': 'Scene Up',
      'data-info': 'Select previous scene · mappable in Key/MIDI Map mode',
      onclick: (e) => { e.stopPropagation(); L.moveSelectedScene(-1); },
    }, '▲');
    const btnDown = h('button#btnSceneDown', {
      type: 'button',
      'aria-label': 'Scene Down',
      title: 'Select next scene (mappable in Key/MIDI Map mode)',
      'data-midi-target': 'sceneNav:down',
      'data-label': 'Scene Down',
      'data-info': 'Select next scene · mappable in Key/MIDI Map mode',
      onclick: (e) => { e.stopPropagation(); L.moveSelectedScene(1); },
    }, '▼');
    return h('div.sg-qbar', { role: 'region', 'aria-label': 'Session Launch Quantization' },
      h('label.sg-qbar-lbl', { for: 'globalLaunchQuant', title: 'Launch Quantization' }, 'Q'),
      sel,
      h('span.sg-scene-nav', { role: 'group', 'aria-label': 'Scene Navigation' }, btnUp, btnDown));
  };

  /* ── Clip Inspector Launch & Follow Actions rows (for devices.js renderClip) ── */
  let clipEls = null;
  L.syncClipUI = function (c) {
    if (!clipEls || !c || clipEls.c !== c) return;
    const cfg = L.getClipConfig(c);
    clipEls.mode.value = cfg.mode;
    clipEls.quant.value = cfg.quantize;
    clipEls.legato.textContent = cfg.legato ? 'On' : 'Off';
    clipEls.legato.setAttribute('aria-pressed', cfg.legato ? 'true' : 'false');
    clipEls.legato.classList.toggle('on', cfg.legato);
    clipEls.faEnabled.textContent = cfg.follow.enabled ? 'On' : 'Off';
    clipEls.faEnabled.setAttribute('aria-pressed', cfg.follow.enabled ? 'true' : 'false');
    clipEls.faEnabled.classList.toggle('on', cfg.follow.enabled);
    if (clipEls.faLinked) {
      clipEls.faLinked.textContent = cfg.follow.linked ? 'Linked' : 'Unlinked';
      clipEls.faLinked.setAttribute('aria-pressed', cfg.follow.linked ? 'true' : 'false');
      clipEls.faLinked.classList.toggle('on', cfg.follow.linked);
      clipEls.faLinked.disabled = !cfg.follow.enabled;
    }
    if (clipEls.faMult) {
      clipEls.faMult.value = String(cfg.follow.multiplier);
      clipEls.faMult.disabled = !cfg.follow.enabled || !cfg.follow.linked;
    }
    clipEls.faBars.value = String(cfg.follow.bars);
    clipEls.faBars.disabled = !cfg.follow.enabled || cfg.follow.linked;
    if (clipEls.faBeats) {
      clipEls.faBeats.value = String(cfg.follow.beats);
      clipEls.faBeats.disabled = !cfg.follow.enabled || cfg.follow.linked;
    }
    if (clipEls.fa16) {
      clipEls.fa16.value = String(cfg.follow.sixteenths);
      clipEls.fa16.disabled = !cfg.follow.enabled || cfg.follow.linked;
    }
    clipEls.faA.value = cfg.follow.actionA;
    clipEls.faA.disabled = !cfg.follow.enabled;
    clipEls.faB.value = cfg.follow.actionB;
    clipEls.faB.disabled = !cfg.follow.enabled;
    clipEls.faChance.value = String(cfg.follow.chanceA);
    clipEls.faChance.disabled = !cfg.follow.enabled;
    clipEls.faChanceVal.textContent = cfg.follow.chanceA + '% / ' + (100 - cfg.follow.chanceA) + '%';
  };

  L.clipRows = function (t, c) {
    clipEls = null;
    if (!h || !c) return [];
    const cfg = L.getClipConfig(c);

    const mode = h('select#clipLaunchMode.launch-sel', {
      'aria-label': 'Launch Mode',
      'data-info': 'Clip Launch Mode: Trigger, Gate, Toggle, or Repeat',
    }, L.LAUNCH_MODES.map((m) => h('option', { value: m[0] }, m[1])));
    mode.addEventListener('change', () => L.setClipConfig(t, c, { mode: mode.value }, 'Launch mode ' + mode.value + ': ' + c.name));

    const quant = h('select#clipLaunchQuant.launch-sel', {
      'aria-label': 'Clip Launch Quantization',
      'data-info': 'Clip Launch Quantization: Global or per-clip override',
    }, L.CLIP_QUANT_OPTIONS.map((q) => h('option', { value: q[0] }, q[1])));
    quant.addEventListener('change', () => L.setClipConfig(t, c, { quantize: quant.value }, 'Clip quantize ' + quant.value + ': ' + c.name));

    const legato = h('button#clipLaunchLegato.btn.ghost.sm', {
      type: 'button',
      'aria-label': 'Legato',
      'data-info': 'Legato: keep playback position when launching this clip from another clip on the same track',
    }, cfg.legato ? 'On' : 'Off');
    legato.addEventListener('click', () => {
      const cur = L.getClipConfig(c);
      L.setClipConfig(t, c, { legato: !cur.legato }, (cur.legato ? 'Legato off: ' : 'Legato on: ') + c.name);
    });

    const faEnabled = h('button#clipFollowEnabled.btn.ghost.sm', {
      type: 'button',
      'aria-label': 'Follow Actions',
      'data-info': 'Enable or disable Follow Actions for this clip',
    }, cfg.follow.enabled ? 'On' : 'Off');
    faEnabled.addEventListener('click', () => {
      const cur = L.getClipConfig(c);
      L.setClipConfig(t, c, { follow: { enabled: !cur.follow.enabled } }, (cur.follow.enabled ? 'Follow Actions off: ' : 'Follow Actions on: ') + c.name);
    });

    const faLinked = h('button#clipFollowLinked.btn.ghost.sm', {
      type: 'button',
      'aria-label': 'Follow Action Linked or Unlinked',
      'data-info': 'Linked: trigger at clip end × multiplier; Unlinked: trigger after Bars.Beats.16ths',
    }, cfg.follow.linked ? 'Linked' : 'Unlinked');
    faLinked.addEventListener('click', () => {
      const cur = L.getClipConfig(c);
      L.setClipConfig(t, c, { follow: { linked: !cur.follow.linked } }, (cur.follow.linked ? 'Follow Unlinked: ' : 'Follow Linked: ') + c.name);
    });

    const faMult = h('input#clipFollowMult.launch-num', {
      type: 'number', min: '1', max: '128', step: '1', value: String(cfg.follow.multiplier),
      'aria-label': 'Follow Action Multiplier (plays)',
      'data-info': 'Number of clip plays before Linked Follow Action triggers',
    });
    faMult.addEventListener('change', () => {
      const multiplier = Math.max(1, Math.min(128, Math.round(Number(faMult.value) || 1)));
      L.setClipConfig(t, c, { follow: { linked: true, multiplier } }, 'Follow Action multiplier ' + multiplier + ': ' + c.name);
    });

    const faBars = h('input#clipFollowBars.launch-num', {
      type: 'number', min: '0', max: '1024', step: '1', value: String(cfg.follow.bars),
      'aria-label': 'Follow Action Bars',
      'data-info': 'Unlinked Follow Action time: bars',
    });
    faBars.addEventListener('change', () => {
      const bars = Math.max(0, Math.min(1024, Math.round(Number(faBars.value) || 0)));
      L.setClipConfig(t, c, { follow: { linked: false, bars } }, 'Follow Action bars ' + bars + ': ' + c.name);
    });

    const faBeats = h('input#clipFollowBeats.launch-num', {
      type: 'number', min: '0', max: '32', step: '1', value: String(cfg.follow.beats),
      'aria-label': 'Follow Action Beats',
      'data-info': 'Unlinked Follow Action time: beats',
    });
    faBeats.addEventListener('change', () => {
      const beats = Math.max(0, Math.min(32, Math.round(Number(faBeats.value) || 0)));
      L.setClipConfig(t, c, { follow: { linked: false, beats } }, 'Follow Action beats ' + beats + ': ' + c.name);
    });

    const fa16 = h('input#clipFollow16ths.launch-num', {
      type: 'number', min: '0', max: '15', step: '1', value: String(cfg.follow.sixteenths),
      'aria-label': 'Follow Action Sixteenths',
      'data-info': 'Unlinked Follow Action time: sixteenths',
    });
    fa16.addEventListener('change', () => {
      const sixteenths = Math.max(0, Math.min(15, Math.round(Number(fa16.value) || 0)));
      L.setClipConfig(t, c, { follow: { linked: false, sixteenths } }, 'Follow Action 16ths ' + sixteenths + ': ' + c.name);
    });

    const faA = h('select#clipFollowActionA.launch-sel', {
      'aria-label': 'Follow Action A',
      'data-info': 'Primary Follow Action (triggered with Chance A%)',
    }, L.FOLLOW_ACTIONS.map((a) => h('option', { value: a[0] }, a[1])));
    faA.addEventListener('change', () => L.setClipConfig(t, c, { follow: { actionA: faA.value } }, 'Follow Action A ' + faA.value + ': ' + c.name));

    const faB = h('select#clipFollowActionB.launch-sel', {
      'aria-label': 'Follow Action B',
      'data-info': 'Secondary Follow Action (triggered with Chance B%)',
    }, L.FOLLOW_ACTIONS.map((a) => h('option', { value: a[0] }, a[1])));
    faB.addEventListener('change', () => L.setClipConfig(t, c, { follow: { actionB: faB.value } }, 'Follow Action B ' + faB.value + ': ' + c.name));

    const faChanceVal = h('span#clipFollowChanceVal.launch-chance-val', null, cfg.follow.chanceA + '% / ' + (100 - cfg.follow.chanceA) + '%');
    const faChance = h('input#clipFollowChance.launch-chance', {
      type: 'range', min: '0', max: '100', step: '1', value: String(cfg.follow.chanceA),
      'aria-label': 'Follow Action Chance A/B',
      'data-info': 'Probability split between Action A and Action B',
    });
    faChance.addEventListener('input', () => {
      const v = Math.max(0, Math.min(100, Math.round(Number(faChance.value) || 0)));
      faChanceVal.textContent = v + '% / ' + (100 - v) + '%';
    });
    faChance.addEventListener('change', () => {
      const v = Math.max(0, Math.min(100, Math.round(Number(faChance.value) || 0)));
      L.setClipConfig(t, c, { follow: { chanceA: v } }, 'Follow Action chance ' + v + '/' + (100 - v) + ': ' + c.name);
    });

    clipEls = { c, mode, quant, legato, faEnabled, faLinked, faMult, faBars, faBeats, fa16, faA, faB, faChance, faChanceVal };
    L.syncClipUI(c);

    return [
      h('span', null, 'Launch Mode'), h('span', null, mode),
      h('span', null, 'Quantization'), h('span', null, quant),
      h('span', null, 'Legato'), h('span', null, legato),
      h('span', null, 'Follow Actions'), h('span', null, faEnabled),
      h('span', null, 'Timing'), h('span.launch-time-wrap', null, faLinked, faMult),
      h('span', null, 'Follow Time'), h('span.launch-bbt-wrap', null, faBars, faBeats, fa16),
      h('span', null, 'Action A'), h('span', null, faA),
      h('span', null, 'Action B'), h('span', null, faB),
      h('span', null, 'Chance A / B'), h('span.launch-chance-wrap', null, faChance, faChanceVal),
    ];
  };
  /* ── Launch Modes (Trigger, Gate, Toggle, Repeat) & Legato — unified for Mouse, Keyboard & MIDI ── */
  const slotModeOverrides = Object.create(null);
  const slotLegato = Object.create(null);
  const heldSlots = new Map();
  let engineSupportsLegato = null;

  function findDemoClip(trackId, slot) {
    if (!S.scenes || !S.session || !Array.isArray(S.session.tracks)) return null;
    const sc = S.scenes[slot];
    if (!sc || !Array.isArray(sc.slots)) return null;
    const ti = S.session.tracks.findIndex((t) => t && t.id === trackId);
    if (ti < 0) return null;
    const sl = sc.slots[ti];
    if (!sl || !sl.clipId) return null;
    const found = HX.findClip && HX.findClip(sl.clipId);
    return found && found.clip ? found.clip : null;
  }

  L.getSlotLaunchMode = function (trackId, slot) {
    const k = slotKey(trackId, slot);
    if (HX.cues && typeof HX.cues.slot === 'function') {
      const cs = HX.cues.slot(trackId, slot);
      if (cs && !cs.empty) {
        const raw = cs.launchStyle || cs.launch_style;
        if (raw && FROM_ENGINE_STYLE[raw]) return FROM_ENGINE_STYLE[raw];
      }
    }
    if (Object.prototype.hasOwnProperty.call(slotModeOverrides, k)) return slotModeOverrides[k];
    const dc = findDemoClip(trackId, slot);
    if (dc && dc.launch && VALID_MODE.has(dc.launch.mode)) return dc.launch.mode;
    return 'trigger';
  };

  L.setSlotLaunchMode = async function (trackId, slot, mode) {
    const norm = FROM_ENGINE_STYLE[mode] || (VALID_MODE.has(mode) ? mode : null);
    if (!norm) return null;
    slotModeOverrides[slotKey(trackId, slot)] = norm;
    const engineStyle = ENGINE_STYLE_MAP[norm] || 'retrigger';
    if (HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function' && (!HX.mcp.has || HX.mcp.has('cue_set_props'))) {
      try {
        const r = await HX.mcp.call('cue_set_props', { track_id: trackId, slot, launch_style: engineStyle }, { quiet: true });
        const cs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null;
        if (cs) cs.launchStyle = engineStyle;
        if (HX.emit) HX.emit('cues-structure');
        return r;
      } catch (_) { return null; }
    }
    const dc = findDemoClip(trackId, slot);
    if (dc) {
      dc.launch = Object.assign(L.getClipConfig(dc), { mode: norm });
    }
    return { mode: norm, launchStyle: engineStyle };
  };

  L.getSlotLegato = function (trackId, slot) {
    const k = slotKey(trackId, slot);
    if (Object.prototype.hasOwnProperty.call(slotLegato, k)) return !!slotLegato[k];
    const cs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null;
    if (cs && typeof cs.legato === 'boolean') return cs.legato;
    const dc = findDemoClip(trackId, slot);
    if (dc && dc.launch) return !!dc.launch.legato;
    return false;
  };

  L.setSlotLegato = async function (trackId, slot, on) {
    const val = !!on;
    const k = slotKey(trackId, slot);
    slotLegato[k] = val;
    if (S.session) {
      S.session.clipLegato = Object.assign({}, S.session.clipLegato || {}, { [k]: val });
    }
    const cs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null;
    if (cs) cs.legato = val;
    const dc = findDemoClip(trackId, slot);
    if (dc) dc.launch = Object.assign(L.getClipConfig(dc), { legato: val });
    if (HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function' && (!HX.mcp.has || HX.mcp.has('cue_set_props')) && engineSupportsLegato !== false) {
      try {
        await HX.mcp.call('cue_set_props', { track_id: trackId, slot, legato: val }, { quiet: true });
        engineSupportsLegato = true;
      } catch (e) {
        if (/Nothing to set|legato/i.test(String((e && e.message) || ''))) {
          engineSupportsLegato = false;
        }
      }
    }
    if (HX.emit) HX.emit('slot-legato', { trackId, slot, legato: val });
    return val;
  };

  function repeatIntervalMs(trackId, slot) {
    const effQ = L.getEffectiveQuantize(trackId, slot);
    const q = effQ === 'none' ? 'sixteenth' : effQ;
    const bpb = (S.session && S.session.timeSig && S.session.timeSig[0]) || 4;
    const bpm = (S.session && S.session.tempo > 0) ? S.session.tempo : 120;
    const beats = L.quantizeToBeats(q, bpb);
    return Math.max(60, Math.round((beats * 60000) / bpm));
  }

  function isSlotActiveOnEngine(trackId, slot) {
    const cs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null;
    if (!cs || cs.empty) return false;
    return !!(cs.queued || cs.state === 'running' || cs.state === 'waiting_to_start' || cs.state === 'waiting_for_retrigger');
  }

  async function ensureTransportRolling() {
    const rolling = !!(HX.cues && HX.cues.rolling) || !!(HX.T && HX.T.playing);
    if (rolling) return;
    if (typeof HX.play === 'function') HX.play();
    else if (HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function' && (!HX.mcp.has || HX.mcp.has('transport_play'))) {
      try { await HX.mcp.call('transport_play', {}, { quiet: true }); } catch (_) {}
    }
  }

  async function sendCueUnbangOrStop(trackId, slot) {
    const eng = !!(HX.cues && typeof HX.cues.available === 'function' ? HX.cues.available() : (HX.mcp && HX.mcp.connected));
    if (!eng) {
      if (typeof HX.stopTrackClip === 'function') HX.stopTrackClip(trackId);
      return { stopped: true, mode: 'demo' };
    }
    const unbangTool = hasAdvertisedTool('cue_unbang')
      ? 'cue_unbang'
      : hasAdvertisedTool('cue_release')
        ? 'cue_release'
        : null;
    if (unbangTool) {
      try {
        const r = await HX.mcp.call(unbangTool, { track_id: trackId, slot }, { quiet: true });
        if (HX.cues && typeof HX.cues.kick === 'function') HX.cues.kick();
        return r;
      } catch (_) { /* fall through to cue_stop */ }
    }
    const effQ = L.getEffectiveQuantize(trackId, slot);
    const now = effQ === 'none';
    const r = await HX.mcp.call('cue_stop', { track_id: trackId, now }, { quiet: true });
    if (HX.cues && typeof HX.cues.kick === 'function') HX.cues.kick();
    return r;
  }

  async function fireEngineLaunch(trackId, slot, opts) {
    const o = opts || {};
    const args = { track_id: trackId, slot };
    if (typeof o.velocity === 'number' && Number.isFinite(o.velocity)) {
      args.velocity = Math.max(0, Math.min(1, o.velocity));
    }
    if (o.legato && engineSupportsLegato === true) args.legato = true;
    const r = await HX.mcp.call('cue_launch', args, { quiet: true });
    if (HX.cues && typeof HX.cues.kick === 'function') HX.cues.kick();
    await ensureTransportRolling();
    return r;
  }

  function fireDemoLaunchWithLegato(trackId, slot, legato) {
    const prev = S.launched && S.launched[trackId] ? Object.assign({}, S.launched[trackId]) : null;
    const beat = typeof HX.pos === 'function' ? HX.pos() : 0;
    const res = typeof HX.launch === 'function' ? HX.launch(trackId, slot) : null;
    if (legato && prev && prev.scene !== slot && S.launched && S.launched[trackId]) {
      const cur = S.launched[trackId];
      const prevLen = prev.len > 0 ? prev.len : 4;
      const newLen = cur.len > 0 ? cur.len : 4;
      const elapsed = Math.max(0, beat - (prev.startBeat || 0));
      const phase = elapsed % prevLen;
      cur.startBeat = beat - (phase % newLen);
      cur.legatoFrom = prev.scene;
      if (HX.emit) HX.emit('launch');
    }
    return res;
  }

  /* Unified press entry point for Mouse, Keyboard, and MIDI */
  L.triggerSlotDown = async function (trackId, slot, opts) {
    const o = opts || {};
    const source = o.source || 'mouse';
    const eng = !!(HX.cues && typeof HX.cues.available === 'function' ? HX.cues.available() : false);
    const cs = eng && HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null;
    if (eng && (!cs || cs.empty)) {
      if (typeof HX.stopTrackClip === 'function') return HX.stopTrackClip(trackId);
      return null;
    }

    const mode = L.getSlotLaunchMode(trackId, slot);
    const legato = L.getSlotLegato(trackId, slot);
    const holdKey = source + '|' + slotKey(trackId, slot);

    /* Ensure slot follows Global Launch Quantization if set to 'global' */
    if (eng) await L.beforeSlotLaunch(trackId, slot);

    if (mode === 'toggle') {
      if (eng) {
        /* If engine slot isn't set to 'toggle', stop manually when active; otherwise native toggle handles it */
        if (cs && cs.launchStyle !== 'toggle' && isSlotActiveOnEngine(trackId, slot)) {
          return sendCueUnbangOrStop(trackId, slot);
        }
        return fireEngineLaunch(trackId, slot, { velocity: o.velocity, legato });
      }
      if (S.launched && S.launched[trackId] && S.launched[trackId].scene === slot) {
        if (typeof HX.stopTrackClip === 'function') HX.stopTrackClip(trackId);
        return { toggled: 'off', trackId, slot };
      }
      return fireDemoLaunchWithLegato(trackId, slot, legato);
    }

    if (mode === 'trigger') {
      if (eng) {
        /* Spec 5.1: Trigger MUST re-trigger an already-playing clip from start, quantized.
           Upgrade Ardour's default 'oneshot' (which ignores re-clicks) to 'retrigger'. */
        if (cs && cs.launchStyle === 'oneshot' && (!HX.mcp.has || HX.mcp.has('cue_set_props'))) {
          try {
            await HX.mcp.call('cue_set_props', { track_id: trackId, slot, launch_style: 'retrigger' }, { quiet: true });
            cs.launchStyle = 'retrigger';
          } catch (_) {}
        }
        return fireEngineLaunch(trackId, slot, { velocity: o.velocity, legato });
      }
      return fireDemoLaunchWithLegato(trackId, slot, legato);
    }

    if (mode === 'gate') {
      heldSlots.set(holdKey, { trackId, slot, mode: 'gate', source, timer: null });
      if (eng) return fireEngineLaunch(trackId, slot, { velocity: o.velocity, legato });
      return fireDemoLaunchWithLegato(trackId, slot, legato);
    }

    if (mode === 'repeat') {
      const existing = heldSlots.get(holdKey);
      if (existing && existing.timer) clearInterval(existing.timer);
      const entry = { trackId, slot, mode: 'repeat', source, timer: null };
      heldSlots.set(holdKey, entry);

      const hasNativeUnbang = eng && (hasAdvertisedTool('cue_unbang') || hasAdvertisedTool('cue_release'));
      if (eng) {
        if (!hasNativeUnbang && cs && cs.launchStyle !== 'retrigger' && (!HX.mcp.has || HX.mcp.has('cue_set_props'))) {
          try {
            await HX.mcp.call('cue_set_props', { track_id: trackId, slot, launch_style: 'retrigger' }, { quiet: true });
            cs.launchStyle = 'retrigger';
          } catch (_) {}
        }
        const first = await fireEngineLaunch(trackId, slot, { velocity: o.velocity, legato });
        if (!hasNativeUnbang && heldSlots.get(holdKey) === entry) {
          const interval = repeatIntervalMs(trackId, slot);
          entry.timer = setInterval(() => {
            if (heldSlots.get(holdKey) !== entry) return;
            fireEngineLaunch(trackId, slot, { velocity: o.velocity, legato }).catch(() => {});
          }, interval);
        }
        return first;
      }
      const first = fireDemoLaunchWithLegato(trackId, slot, legato);
      const interval = repeatIntervalMs(trackId, slot);
      entry.timer = setInterval(() => {
        if (heldSlots.get(holdKey) !== entry) return;
        fireDemoLaunchWithLegato(trackId, slot, legato);
      }, interval);
      return first;
    }

    return eng ? fireEngineLaunch(trackId, slot, { velocity: o.velocity, legato }) : fireDemoLaunchWithLegato(trackId, slot, legato);
  };

  /* Unified release entry point for Mouse, Keyboard, and MIDI */
  L.triggerSlotUp = async function (trackId, slot, opts) {
    const o = opts || {};
    const source = o.source || 'mouse';
    const holdKey = source + '|' + slotKey(trackId, slot);
    const entry = heldSlots.get(holdKey);
    if (!entry) return null;
    if (entry.timer) clearInterval(entry.timer);
    heldSlots.delete(holdKey);

    /* Keep playing if another source (e.g. a second held MIDI note) is still holding the same slot */
    for (const other of heldSlots.values()) {
      if (other.trackId === trackId && other.slot === slot) return null;
    }
    if (entry.mode === 'gate' || entry.mode === 'repeat') {
      return sendCueUnbangOrStop(trackId, slot);
    }
    return null;
  };

  L.releaseAllHeldSlots = function () {
    const entries = Array.from(heldSlots.values());
    entries.forEach((e) => {
      L.triggerSlotUp(e.trackId, e.slot, { source: e.source });
    });
  };

  /* One-line hook for clips.js: bind mouse-down / mouse-up launch modes onto a clip slot or launch triangle */
  let suppressClickKey = null;
  let suppressClickAt = 0;

  function parseSlotKey(key) {
    if (!key || typeof key !== 'string') return null;
    if (key.startsWith('scene:') || key.startsWith('stop:')) return null;
    const i = key.lastIndexOf(':');
    if (i <= 0) return null;
    const tid = key.slice(0, i);
    const n = Number(key.slice(i + 1));
    if (!Number.isInteger(n) || n < 0) return null;
    return { trackId: tid, slot: n };
  }

  function attachWindowMouseRelease(trackId, slot) {
    if (typeof window === 'undefined' || !window.addEventListener) return;
    const done = () => {
      window.removeEventListener('pointerup', done, true);
      window.removeEventListener('mouseup', done, true);
      window.removeEventListener('pointercancel', done, true);
      window.removeEventListener('blur', done, true);
      L.triggerSlotUp(trackId, slot, { source: 'mouse' });
    };
    window.addEventListener('pointerup', done, true);
    window.addEventListener('mouseup', done, true);
    window.addEventListener('pointercancel', done, true);
    window.addEventListener('blur', done, true);
  }

  L.bindSlotPointerEvents = function (el, trackId, slot) {
    if (!el || el._hxLaunchPointerBound) return;
    el._hxLaunchPointerBound = true;
    if (el.dataset) el.dataset.hxLaunchBound = '1';
    const onDown = (e) => {
      if (e.button != null && e.button !== 0) return;
      if (HX.midiMap && HX.midiMap.isMapMode && HX.midiMap.isMapMode()) return;
      if (HX.keyMap && HX.keyMap.isMode && HX.keyMap.isMode()) return;
      if (typeof HX.select === 'function') HX.select(trackId, 'cue:' + trackId + ':' + slot);
      L.triggerSlotDown(trackId, slot, { source: 'mouse' });
      attachWindowMouseRelease(trackId, slot);
      suppressClickKey = slotKey(trackId, slot);
      suppressClickAt = Date.now();
    };
    el.addEventListener('pointerdown', onDown);
  };

  /* Fallback capture-phase pointerdown/click handler on #viewSession when clips.js hasn't called bindSlotPointerEvents */
  function handleSessionPointerDown(e) {
    if (!e || (e.button != null && e.button !== 0)) return;
    if (HX.midiMap && HX.midiMap.isMapMode && HX.midiMap.isMapMode()) return;
    if (HX.keyMap && HX.keyMap.isMode && HX.keyMap.isMode()) return;
    const tgt = e.target;
    if (!tgt || typeof tgt.closest !== 'function') return;
    if (tgt.closest('.cue-x, .cue-rec-btn')) return;
    const slotEl = tgt.closest('#viewSession .slot.clip:not(.group-slot)');
    if (!slotEl || (slotEl.dataset && slotEl.dataset.hxLaunchBound === '1')) return;
    const parsed = parseSlotKey(slotEl.dataset && slotEl.dataset.key);
    if (!parsed) return;
    /* When clips.js renders a split .slot-launch button (sv-grid), only launch from .slot-launch/.tri so clicking clip name selects only */
    const hasSplitLaunchBtn = !!(slotEl.querySelector && slotEl.querySelector('.slot-launch'));
    if ((hasSplitLaunchBtn || (slotEl.dataset && slotEl.dataset.hxNameSelectOnly === '1')) && !tgt.closest('.slot-launch, .tri')) return;
    if (typeof HX.select === 'function') HX.select(parsed.trackId, 'cue:' + parsed.trackId + ':' + parsed.slot);
    L.triggerSlotDown(parsed.trackId, parsed.slot, { source: 'mouse' });
    attachWindowMouseRelease(parsed.trackId, parsed.slot);
    suppressClickKey = slotKey(parsed.trackId, parsed.slot);
    suppressClickAt = Date.now();
  }

  function handleSessionClickSuppress(e) {
    if (!suppressClickKey) return;
    if (Date.now() - suppressClickAt > 1500) { suppressClickKey = null; return; }
    const tgt = e && e.target;
    if (!tgt || typeof tgt.closest !== 'function') return;
    if (tgt.closest('.cue-x, .cue-rec-btn')) return;
    const slotEl = tgt.closest('#viewSession .slot.clip:not(.group-slot)');
    if (!slotEl || !slotEl.dataset || slotEl.dataset.key !== suppressClickKey) return;
    const hasSplitLaunchBtn = !!(slotEl.querySelector && slotEl.querySelector('.slot-launch'));
    if (hasSplitLaunchBtn && !tgt.closest('.slot-launch, .tri')) return;
    suppressClickKey = null;
    if (typeof e.stopPropagation === 'function') e.stopPropagation();
    if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
  }

  /* ── Global Quantization shortcuts (⌘6/7/8/9/0 = 1/16, 1/8, 1/4, 1 Bar, None) & .cue-props enhancements ── */
  function isTypingTarget(el) {
    if (!el) return false;
    const tag = el.tagName;
    return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || !!el.isContentEditable;
  }

  L.handleGlobalKeyDown = function (e) {
    if (!e) return false;
    if (HX.noEngineScreen && HX.noEngineScreen()) return false;
    if (HX.modalOpen && HX.modalOpen()) return false;
    if (isTypingTarget(e.target)) return false;
    const mod = !!(e.metaKey || e.ctrlKey);
    if (mod && !e.altKey && !e.shiftKey && Object.prototype.hasOwnProperty.call(L.QUANT_SHORTCUTS, e.key)) {
      const targetQ = L.QUANT_SHORTCUTS[e.key];
      if (typeof e.preventDefault === 'function') e.preventDefault();
      if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
      L.setGlobalQuantize(targetQ);
      const lbl = L.quantLabel(targetQ);
      if (typeof HX.toast === 'function') HX.toast('Global Launch Quantization: ' + lbl, 1400);
      if (typeof HX.info === 'function') HX.info('Global Launch Quantization: ' + lbl);
      return true;
    }
    /* Shift+Enter toggles Follow Actions on the selected Session clip (spec 7.1) */
    if (!mod && !e.altKey && e.shiftKey && e.key === 'Enter' && !e.repeat) {
      const toggled = L.toggleSelectedClipFollowAction();
      if (toggled) {
        if (typeof e.preventDefault === 'function') e.preventDefault();
        if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
        return true;
      }
    }
    /* Enter / Space on a focused clip slot uses unified Trigger/Gate/Toggle/Repeat/Legato */
    if (!mod && !e.altKey && !e.shiftKey && (e.key === 'Enter' || e.key === ' ') && !e.repeat) {
      const act = typeof document !== 'undefined' && document ? document.activeElement : null;
      if (act && act.classList && act.classList.contains('slot') && act.classList.contains('clip') && !act.classList.contains('group-slot')) {
        const parsed = parseSlotKey(act.dataset && act.dataset.key);
        if (parsed) {
          if (typeof e.preventDefault === 'function') e.preventDefault();
          if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
          L.triggerSlotDown(parsed.trackId, parsed.slot, { source: 'kbd:' + e.key });
          return true;
        }
      }
    }
    return false;
  };

  L.handleGlobalKeyUp = function (e) {
    if (!e) return false;
    if (e.key === 'Enter' || e.key === ' ') {
      const prefix = 'kbd:' + e.key + '|';
      for (const [k, entry] of Array.from(heldSlots.entries())) {
        if (k.startsWith(prefix)) {
          L.triggerSlotUp(entry.trackId, entry.slot, { source: entry.source });
        }
      }
    }
    return false;
  };

  /* Enhance clips.js's .cue-props with Global quantize, 1/32, Trigger label, and Legato checkbox */
  L.enhanceCuePropsQuant = function (propsEl) {
    const doc = typeof document !== 'undefined' ? document : null;
    const root = propsEl || (doc && doc.querySelector ? doc.querySelector('.cue-props') : null);
    if (!root || !root.querySelector) return;
    const cid = S.ui && S.ui.clipId ? String(S.ui.clipId) : '';
    if (!cid.startsWith('cue:')) return;
    const rest = cid.slice(4), idx = rest.lastIndexOf(':');
    if (idx < 0) return;
    const tid = rest.slice(0, idx), n = Number(rest.slice(idx + 1));
    if (!Number.isFinite(n)) return;

    const sel = root.querySelector('#cuePropQuant');
    if (sel && !sel._hxGlobalQuantBound) {
      if (doc && typeof doc.createElement === 'function') {
        if (!sel.querySelector('option[value="global"]')) {
          const gOpt = doc.createElement('option');
          gOpt.value = 'global';
          gOpt.textContent = 'Global (' + L.quantLabel(L.getGlobalQuantize()) + ')';
          sel.insertBefore(gOpt, sel.firstChild);
        }
        if (!sel.querySelector('option[value="thirtysecond"]')) {
          const tOpt = doc.createElement('option');
          tOpt.value = 'thirtysecond';
          tOpt.textContent = '1/32';
          const sOpt = sel.querySelector('option[value="sixteenth"]');
          if (sOpt) sel.insertBefore(tOpt, sOpt);
          else sel.appendChild(tOpt);
        }
      }
      const curMode = L.getSlotQuantize(tid, n);
      sel.value = curMode === 'global' ? 'global' : curMode;
      sel._hxGlobalQuantBound = true;
      sel.addEventListener('change', (ev) => {
        if (typeof ev.stopImmediatePropagation === 'function') ev.stopImmediatePropagation();
        L.setSlotQuantize(tid, n, sel.value);
      }, true);
    }

    const styleSel = root.querySelector('#cuePropStyle');
    if (styleSel && !styleSel._hxStyleBound) {
      const retrigOpt = styleSel.querySelector('option[value="retrigger"]');
      if (retrigOpt) retrigOpt.textContent = 'Trigger (retrigger)';
      styleSel._hxStyleBound = true;
    }

    const gridEl = root.querySelector('.cue-props-grid');
    if (gridEl && doc && typeof doc.createElement === 'function' && !root.querySelector('#cuePropLegato')) {
      const box = doc.createElement('div');
      box.className = 'cue-prop';
      box.setAttribute('data-info', 'Legato: new clip takes over the previous clip\'s play position on this track');
      const lbl = doc.createElement('label');
      lbl.setAttribute('for', 'cuePropLegato');
      lbl.textContent = 'Legato';
      const cb = doc.createElement('input');
      cb.id = 'cuePropLegato';
      cb.type = 'checkbox';
      cb.setAttribute('data-prop', 'legato');
      cb.checked = L.getSlotLegato(tid, n);
      cb.addEventListener('change', () => L.setSlotLegato(tid, n, cb.checked));
      box.appendChild(lbl);
      box.appendChild(cb);
      gridEl.appendChild(box);
    }

    /* Enhance #cuePropFollow and #cuePropFollow2 with Any and Other (translated safely into group jump_targets on engine 0.5.0) */
    const wireFollowSelect = (selId, field, targetsField) => {
      const fSel = root.querySelector('#' + selId);
      if (!fSel || fSel._hxAnyOtherBound) return;
      if (doc && typeof doc.createElement === 'function') {
        const jumpOpt = fSel.querySelector('option[value="jump"]');
        if (!fSel.querySelector('option[value="any"]')) {
          const oAny = doc.createElement('option');
          oAny.value = 'any';
          oAny.textContent = 'Any (in group)';
          if (jumpOpt) fSel.insertBefore(oAny, jumpOpt); else fSel.appendChild(oAny);
        }
        if (!fSel.querySelector('option[value="other"]')) {
          const oOther = doc.createElement('option');
          oOther.value = 'other';
          oOther.textContent = 'Other (in group)';
          if (jumpOpt) fSel.insertBefore(oOther, jumpOpt); else fSel.appendChild(oOther);
        }
      }
      fSel._hxAnyOtherBound = true;
      fSel.addEventListener('change', (ev) => {
        const val = fSel.value;
        if (val === 'any' || val === 'other' || val === 'next' || val === 'prev' || val === 'first' || val === 'last') {
          const tr = translateFollowActionForEngine(val, n, tid);
          if (tr.action === 'jump' && tr.targets && tr.targets.length) {
            if (typeof ev.stopImmediatePropagation === 'function') ev.stopImmediatePropagation();
            if (typeof HX.cueSetProps === 'function') {
              HX.cueSetProps(tid, n, { [field]: 'jump', [targetsField]: tr.targets });
            }
          }
        }
      }, true);
    };
    wireFollowSelect('cuePropFollow', 'follow_action', 'jump_targets');
    wireFollowSelect('cuePropFollow2', 'follow_action2', 'jump_targets2');
  };
  L.enhanceCueProps = L.enhanceCuePropsQuant;

  /* ── Global Enable Follow Actions Toggle, Shift+Enter & Scene Follow Actions ── */
  const rememberedClipFollow = Object.create(null);
  let activeSceneFollow = null; /* { sceneIdx, startBeat, triggerBeat, cfg } */

  function syncGlobalFollowButton() {
    if (S.ui) S.ui.globalFollow = !!globalFollowEnabled;
    if (typeof document !== 'undefined' && document && typeof document.getElementById === 'function') {
      const btn = document.getElementById('btnGlobalFollow');
      if (btn && btn.classList) {
        btn.classList.toggle('on', !!globalFollowEnabled);
        btn.setAttribute('aria-pressed', String(!!globalFollowEnabled));
      }
    }
  }

  L.setGlobalFollowEnabled = async function (on) {
    const next = !!on;
    if (next === globalFollowEnabled) {
      syncGlobalFollowButton();
      return globalFollowEnabled;
    }
    globalFollowEnabled = next;
    if (!next) activeSceneFollow = null;
    syncGlobalFollowButton();

    const eng = !!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function');
    if (eng) {
      const gTool = hasAdvertisedTool('session_set_follow_actions_enabled')
        ? 'session_set_follow_actions_enabled'
        : hasAdvertisedTool('cue_set_follow_actions_enabled')
          ? 'cue_set_follow_actions_enabled'
          : null;
      if (gTool) {
        try { await HX.mcp.call(gTool, { enabled: next }, { quiet: true }); } catch (_) {}
      } else if (HX.cues && HX.cues.tracks && (!HX.mcp.has || HX.mcp.has('cue_set_props'))) {
        const calls = [];
        if (!next) {
          for (const tid of Object.keys(HX.cues.tracks)) {
            const tr = HX.cues.tracks[tid];
            if (!tr || !tr.slots) continue;
            for (const sk of Object.keys(tr.slots)) {
              const s = tr.slots[sk];
              if (!s || s.empty) continue;
              const fa1 = s.followAction || s.follow_action || 'none';
              const fa2 = s.followAction2 || s.follow_action2 || 'none';
              if (fa1 !== 'none' || fa2 !== 'none') {
                const n = Number(s.slot != null ? s.slot : sk);
                const k = slotKey(tid, n);
                suspendedEngineFollows[k] = {
                  trackId: tid,
                  slot: n,
                  follow_action: fa1,
                  follow_action2: fa2,
                  jump_targets: s.jumpTargets || s.jump_targets || [],
                  jump_targets2: s.jumpTargets2 || s.jump_targets2 || [],
                };
                calls.push({ name: 'cue_set_props', args: { track_id: tid, slot: n, follow_action: 'none', follow_action2: 'none' } });
                s.followAction = 'none';
                s.followAction2 = 'none';
              }
            }
          }
        } else {
          for (const k of Object.keys(suspendedEngineFollows)) {
            const saved = suspendedEngineFollows[k];
            delete suspendedEngineFollows[k];
            const args = {
              track_id: saved.trackId,
              slot: saved.slot,
              follow_action: saved.follow_action,
              follow_action2: saved.follow_action2,
            };
            if (saved.follow_action === 'jump' && saved.jump_targets && saved.jump_targets.length) args.jump_targets = saved.jump_targets;
            if (saved.follow_action2 === 'jump' && saved.jump_targets2 && saved.jump_targets2.length) args.jump_targets2 = saved.jump_targets2;
            calls.push({ name: 'cue_set_props', args });
            const cs = HX.cues.slot && HX.cues.slot(saved.trackId, saved.slot);
            if (cs) {
              cs.followAction = saved.follow_action;
              cs.followAction2 = saved.follow_action2;
            }
          }
        }
        if (calls.length) {
          try {
            if (typeof HX.mcp.callBatch === 'function' && calls.length > 1) await HX.mcp.callBatch(calls, { quiet: true });
            else for (let i = 0; i < calls.length; i++) await HX.mcp.call(calls[i].name, calls[i].args, { quiet: true });
          } catch (_) {}
          if (typeof HX.cues.kick === 'function') HX.cues.kick();
        }
      }
    }
    L.syncSlotDecorations();
    if (HX.emit) HX.emit('global-follow', globalFollowEnabled);
    if (typeof HX.toast === 'function') HX.toast('Follow Actions ' + (globalFollowEnabled ? 'Enabled' : 'Disabled'), 1500);
    if (typeof HX.info === 'function') HX.info('Global Follow Actions ' + (globalFollowEnabled ? 'ON' : 'OFF'));
    return globalFollowEnabled;
  };

  L.toggleGlobalFollowEnabled = function () {
    return L.setGlobalFollowEnabled(!globalFollowEnabled);
  };

  /* Spec 7.1: Shift+Enter toggles Follow Actions on the selected clip */
  L.toggleSelectedClipFollowAction = function () {
    let tid = null, n = null;
    const cid = S.ui && typeof S.ui.clipId === 'string' ? S.ui.clipId : '';
    if (cid.startsWith('cue:')) {
      const rest = cid.slice(4), idx = rest.lastIndexOf(':');
      if (idx > 0) { tid = rest.slice(0, idx); n = Number(rest.slice(idx + 1)); }
    }
    if (tid == null && typeof document !== 'undefined' && document && document.activeElement) {
      const act = document.activeElement;
      if (act.classList && act.classList.contains('slot') && act.classList.contains('clip')) {
        const parsed = parseSlotKey(act.dataset && act.dataset.key);
        if (parsed) { tid = parsed.trackId; n = parsed.slot; }
      }
    }
    if (tid != null && Number.isInteger(n)) {
      const eng = !!(HX.cues && typeof HX.cues.available === 'function' && HX.cues.available());
      const k = slotKey(tid, n);
      if (eng && HX.cues && typeof HX.cues.slot === 'function') {
        const cs = HX.cues.slot(tid, n);
        if (!cs || cs.empty) return false;
        const cur = cs.followAction || cs.follow_action || 'none';
        if (cur !== 'none') {
          rememberedClipFollow[k] = {
            follow_action: cur,
            jump_targets: cs.jumpTargets || cs.jump_targets || [],
          };
          if (typeof HX.cueSetProps === 'function') HX.cueSetProps(tid, n, { follow_action: 'none' });
          else if (HX.mcp && HX.mcp.call) HX.mcp.call('cue_set_props', { track_id: tid, slot: n, follow_action: 'none' }).catch(() => {});
          cs.followAction = 'none';
          if (typeof HX.toast === 'function') HX.toast('Follow Action OFF', 1400);
        } else {
          const prev = rememberedClipFollow[k];
          const nextAction = (prev && prev.follow_action && prev.follow_action !== 'none') ? prev.follow_action : 'next';
          const tr = translateFollowActionForEngine(nextAction, n, tid, prev && prev.jump_targets);
          const props = { follow_action: tr.action };
          if (tr.targets && tr.targets.length) props.jump_targets = tr.targets;
          if (typeof HX.cueSetProps === 'function') HX.cueSetProps(tid, n, props);
          else if (HX.mcp && HX.mcp.call) HX.mcp.call('cue_set_props', Object.assign({ track_id: tid, slot: n }, props)).catch(() => {});
          cs.followAction = tr.action;
          if (typeof HX.toast === 'function') HX.toast('Follow Action ON (' + nextAction + ')', 1400);
        }
        L.syncSlotDecorations();
        return true;
      }
      const dc = findDemoClip(tid, n);
      if (dc) {
        const cur = L.getClipConfig(dc);
        const nextEn = !cur.follow.enabled;
        const nextA = nextEn && cur.follow.actionA === 'none' ? 'next' : cur.follow.actionA;
        L.setClipConfig(HX.track ? HX.track(tid) : { id: tid }, dc, { follow: { enabled: nextEn, actionA: nextA } });
        L.syncSlotDecorations();
        return true;
      }
    }
    if (cid && !cid.startsWith('cue:')) {
      const found = HX.findClip && HX.findClip(cid);
      if (found && found.clip) {
        const cur = L.getClipConfig(found.clip);
        const nextEn = !cur.follow.enabled;
        const nextA = nextEn && cur.follow.actionA === 'none' ? 'next' : cur.follow.actionA;
        L.setClipConfig(found.track, found.clip, { follow: { enabled: nextEn, actionA: nextA } });
        L.syncSlotDecorations();
        return true;
      }
    }
    return false;
  };

  /* ── Scene Follow Actions (override clip Follow Actions) ── */
  L.getSceneFollowConfig = function (sceneIdx) {
    const idx = Math.max(0, Math.floor(Number(sceneIdx) || 0));
    const map = S.session && S.session.sceneFollowActions;
    return L.normalizeSceneFollow(map && map[idx]);
  };

  L.setSceneFollowConfig = function (sceneIdx, patch) {
    const idx = Math.max(0, Math.floor(Number(sceneIdx) || 0));
    const before = L.getSceneFollowConfig(idx);
    const merged = L.normalizeSceneFollow(Object.assign({}, before, patch || {}));
    if (S.session) {
      S.session.sceneFollowActions = Object.assign({}, S.session.sceneFollowActions || {}, { [idx]: merged });
    }
    if (HX.mcp && HX.mcp.connected && hasAdvertisedTool('scene_set_follow_action')) {
      HX.mcp.call('scene_set_follow_action', Object.assign({ scene: idx }, merged), { quiet: true }).catch(() => {});
    }
    L.syncSlotDecorations();
    if (HX.emit) HX.emit('scene-follow', { scene: idx, config: merged });
    return merged;
  };

  L.resolveSceneFollowAction = function (sceneIdx, totalScenesOrMask, cfg, rng) {
    const c = L.normalizeSceneFollow(cfg || L.getSceneFollowConfig(sceneIdx));
    return L.resolveFollowAction(sceneIdx, totalScenesOrMask, Object.assign({}, c, { linked: false }), rng);
  };

  L.onSceneLaunched = function (sceneIdx) {
    const idx = Math.max(0, Math.floor(Number(sceneIdx) || 0));
    L.setSelectedScene(idx);
    activeSceneFollow = null;
    if (!globalFollowEnabled) return null;
    const cfg = L.getSceneFollowConfig(idx);
    if (!cfg.enabled || (cfg.actionA === 'none' && cfg.actionB === 'none')) return null;
    const bpb = (S.session && S.session.timeSig && S.session.timeSig[0]) || 4;
    const startBeat = typeof HX.pos === 'function' ? HX.pos() : 0;
    const durBeats = L.followDurationBeats(Object.assign({}, cfg, { linked: false }), bpb, bpb);
    activeSceneFollow = {
      sceneIdx: idx,
      startBeat,
      triggerBeat: startBeat + durBeats,
      cfg,
    };
    return activeSceneFollow;
  };

  L.tickSceneFollow = function (beat) {
    if (!activeSceneFollow || !globalFollowEnabled) return null;
    if (HX.T && !HX.T.playing) return null;
    if (typeof beat !== 'number' || !Number.isFinite(beat) || beat < activeSceneFollow.triggerBeat) return null;
    const cur = activeSceneFollow;
    activeSceneFollow = null;
    const total = totalSceneRows();
    const res = L.resolveSceneFollowAction(cur.sceneIdx, total, cur.cfg);
    if (res.action === 'stop') {
      if (typeof HX.stopAllClips === 'function') HX.stopAllClips();
    } else if (res.targetSlot != null && typeof HX.launchScene === 'function') {
      HX.launchScene(res.targetSlot);
      L.onSceneLaunched(res.targetSlot);
    }
    if (HX.emit) HX.emit('scene-follow-fired', { from: cur.sceneIdx, result: res });
    return res;
  };

  if (typeof HX.onFrame === 'function') {
    HX.onFrame((beat) => { L.tickSceneFollow(beat); });
  }

  /* ── Session Record (#btnSessionRec), Armed Clip Record Buttons, Alt+Double-Click & Selected Scene ── */
  let sessionRecActive = false;
  const recordingSlots = new Map(); /* slotKey -> { trackId, slot, restoredArm } */
  const restoreTrackArm = Object.create(null);

  function totalSceneRows() {
    if (HX.cues && typeof HX.cues.available === 'function' && HX.cues.available()) {
      return Math.max(1, Number(HX.cues.rows) || 8);
    }
    if (Array.isArray(S.scenes) && S.scenes.length) return S.scenes.length;
    return 8;
  }

  L.getSelectedScene = function () {
    const maxIdx = Math.max(0, totalSceneRows() - 1);
    if (S.ui && Number.isInteger(S.ui.selectedScene)) {
      return Math.max(0, Math.min(maxIdx, S.ui.selectedScene));
    }
    if (S.ui && typeof S.ui.clipId === 'string' && S.ui.clipId.startsWith('cue:')) {
      const i = S.ui.clipId.lastIndexOf(':');
      const n = Number(S.ui.clipId.slice(i + 1));
      if (Number.isInteger(n) && n >= 0) return Math.min(maxIdx, n);
    }
    return 0;
  };

  L.setSelectedScene = function (idx) {
    const maxIdx = Math.max(0, totalSceneRows() - 1);
    const next = Math.max(0, Math.min(maxIdx, Math.floor(Number(idx) || 0)));
    if (S.ui) S.ui.selectedScene = next;
    if (typeof document !== 'undefined' && document && document.querySelectorAll) {
      document.querySelectorAll('#viewSession .scene').forEach((el) => {
        const k = el.dataset && el.dataset.key;
        const n = k && k.startsWith('scene:') ? Number(k.slice(6)) : NaN;
        if (el.classList) el.classList.toggle('sel-scene', n === next);
      });
    }
    if (HX.emit) HX.emit('scene-select', next);
    return next;
  };

  L.moveSelectedScene = function (delta) {
    return L.setSelectedScene(L.getSelectedScene() + (Number(delta) || 0));
  };

  L.launchSelectedScene = function () {
    const idx = L.getSelectedScene();
    if (typeof HX.launchScene === 'function') return HX.launchScene(idx);
    return null;
  };

  function ensureLaunchStyles() {
    if (typeof document === 'undefined' || !document || !document.head || typeof document.createElement !== 'function') return;
    if (typeof document.getElementById === 'function' && document.getElementById('hxSvLaunchStyles')) return;
    const style = document.createElement('style');
    style.id = 'hxSvLaunchStyles';
    style.textContent = [
      '#viewSession .slot.empty.armed-empty::before { display: none !important; }',
      '#viewSession .slot.empty.armed-empty { position: relative; }',
      '.cue-rec-btn { position: absolute; left: 6px; top: 50%; transform: translateY(-50%); width: 14px; height: 14px; padding: 0; border-radius: 50%; border: 1.5px solid #e5484d; background: rgba(229, 72, 77, 0.14); color: #e5484d; cursor: pointer; display: inline-flex; align-items: center; justify-content: center; font-size: 8px; line-height: 1; z-index: 3; }',
      '.cue-rec-btn:hover { background: rgba(229, 72, 77, 0.32); }',
      '.cue-rec-btn.recording, #viewSession .slot.recording .cue-rec-btn { background: #e5484d; color: #fff; box-shadow: 0 0 0 2px rgba(229, 72, 77, 0.35); }',
      '#viewSession .slot.recording { border-color: #e5484d !important; background: rgba(229, 72, 77, 0.18) !important; }',
      '#viewSession .slot.recording .tri { color: #ff3b30 !important; border-left-color: #ff3b30 !important; filter: drop-shadow(0 0 3px rgba(255, 59, 48, 0.7)); }',
      '#viewSession .slot.clip.has-follow .tri, #viewSession .scene.has-follow .tri { background-image: repeating-linear-gradient(-45deg, currentColor 0px, currentColor 2px, transparent 2px, transparent 4px); -webkit-mask-image: linear-gradient(#000, #000); mask-image: linear-gradient(#000, #000); clip-path: polygon(0 0, 100% 50%, 0 100%); width: 10px; height: 10px; border: none !important; display: inline-block; }',
      '#viewSession .scene.sel-scene { box-shadow: inset 0 0 0 1.5px var(--acc, #e0895d); }',
      '.sg-scene-nav { display: inline-flex; align-items: center; gap: 2px; margin-left: 4px; }',
      '.sg-scene-nav button { background: rgba(255,255,255,0.06); color: inherit; border: 1px solid var(--line, #2e3440); border-radius: 3px; padding: 0 4px; font-size: 10px; line-height: 16px; cursor: pointer; }',
      '.sg-scene-nav button:hover { background: rgba(255,255,255,0.14); }',
      '#btnGlobalFollow.on { color: var(--acc, #e0895d); }',
    ].join('\n');
    if (typeof document.head.appendChild === 'function') document.head.appendChild(style);
  }

  function syncSessionRecButton() {
    const active = sessionRecActive || recordingSlots.size > 0;
    if (S.ui) S.ui.sessionRec = active;
    if (typeof document !== 'undefined' && document && typeof document.getElementById === 'function') {
      const btn = document.getElementById('btnSessionRec');
      if (btn && btn.classList) {
        btn.classList.toggle('on', active);
        btn.setAttribute('aria-pressed', String(active));
      }
    }
  }

  function recordUndoableTake(trackId, slot, prevRegionId) {
    if (!S || !Array.isArray(S.history)) return;
    const t = typeof HX.track === 'function' ? HX.track(trackId) : null;
    S.history.push({
      label: 'Session record take: ' + (t ? t.name : trackId) + ' slot ' + (slot + 1),
      ops: [{ trackId, param: 'sessionRecordTake', key: slot, before: prevRegionId || null, after: 'recorded' }],
      source: 'you',
      t: Date.now(),
    });
    S.future = [];
    if (HX.emit) HX.emit('history');
  }

  H.sessionRecordTake = {
    storeOwned: true,
    undo: 'session record take',
    get: (op) => op.after,
    apply(op, val) {
      if (val == null) {
        /* Undo removes the last recorded take */
        if (HX.cues && typeof HX.cues.available === 'function' && HX.cues.available() && typeof HX.cueSetClip === 'function') {
          HX.cueSetClip(op.trackId, op.key, { clear: true }).catch(() => {});
        } else if (Array.isArray(S.scenes) && S.scenes[op.key] && S.session && Array.isArray(S.session.tracks)) {
          const ti = S.session.tracks.findIndex((t) => t && t.id === op.trackId);
          if (ti >= 0) S.scenes[op.key].slots[ti] = null;
          if (S.launched && S.launched[op.trackId] && S.launched[op.trackId].scene === op.key) delete S.launched[op.trackId];
          if (HX.emit) HX.emit('launch');
        }
      } else if (typeof val === 'string' && val !== 'recorded' && HX.cues && HX.cues.available && HX.cues.available() && typeof HX.cueSetClip === 'function') {
        HX.cueSetClip(op.trackId, op.key, { regionId: val }).catch(() => {});
      }
    },
  };

  L.isSessionRecording = function () {
    return sessionRecActive || recordingSlots.size > 0;
  };

  L.getRecordingSlots = function () {
    return Array.from(recordingSlots.values()).map((r) => ({ trackId: r.trackId, slot: r.slot }));
  };

  L.startSlotRecord = async function (trackId, slot, opts) {
    const o = opts || {};
    const k = slotKey(trackId, slot);
    const startTransport = o.startTransport !== false;
    const eng = !!(HX.cues && typeof HX.cues.available === 'function' ? HX.cues.available() : false);
    const prevSlot = eng && HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null;
    const prevRegionId = prevSlot && !prevSlot.empty ? (prevSlot.regionId || null) : null;

    if (eng && HX.mcp && HX.mcp.connected && (!HX.mcp.has || HX.mcp.has('cue_record_arm'))) {
      const armArgs = { track_id: trackId, slot, start_transport: startTransport };
      if (typeof o.bars === 'number' && o.bars >= 0) armArgs.bars = o.bars;
      let res = null;
      try {
        res = await HX.mcp.call('cue_record_arm', armArgs, { quiet: true });
      } catch (e) {
        const msg = String((e && e.message) || '');
        if (/record-enabled for the Arrangement|disable track record enable/i.test(msg) && (!HX.mcp.has || HX.mcp.has('track_set_rec_enable'))) {
          restoreTrackArm[trackId] = true;
          await HX.mcp.call('track_set_rec_enable', { id: trackId, value: false }, { quiet: true });
          res = await HX.mcp.call('cue_record_arm', armArgs, { quiet: true });
        } else {
          if (typeof HX.toast === 'function') HX.toast('Session Record: ' + msg, 3200);
          return null;
        }
      }
      recordingSlots.set(k, { trackId, slot, prevRegionId });
      if (startTransport && (!res || !res.transportRolling)) {
        await ensureTransportRolling();
      }
      if (HX.cues && typeof HX.cues.kick === 'function') HX.cues.kick();
      syncSessionRecButton();
      L.syncSlotDecorations();
      if (HX.emit) HX.emit('session-record', { active: true, trackId, slot });
      return res;
    }

    /* Demo mode recording */
    recordingSlots.set(k, { trackId, slot, prevRegionId });
    if (S.launched) {
      S.launched[trackId] = { scene: slot, recording: true, startBeat: typeof HX.pos === 'function' ? HX.pos() : 0, len: 4, queued: false };
    }
    if (startTransport) await ensureTransportRolling();
    syncSessionRecButton();
    L.syncSlotDecorations();
    if (HX.emit) {
      HX.emit('launch');
      HX.emit('session-record', { active: true, trackId, slot });
    }
    return { trackId, slot, recording: true, mode: 'demo' };
  };

  L.stopSlotRecord = async function (trackId, slot, opts) {
    const o = opts || {};
    const loopPlayback = o.loopPlayback !== false;
    const k = slotKey(trackId, slot);
    const rec = recordingSlots.get(k) || { trackId, slot, prevRegionId: null };
    recordingSlots.delete(k);
    if (recordingSlots.size === 0) sessionRecActive = false;

    const eng = !!(HX.cues && typeof HX.cues.available === 'function' ? HX.cues.available() : false);
    if (eng && HX.mcp && HX.mcp.connected && (!HX.mcp.has || HX.mcp.has('cue_record_stop'))) {
      let res = null;
      try {
        /* Never pass wait:true — engine cue_record_stop blocks the MCP thread for up to 15 s when wait:true */
        res = await HX.mcp.call('cue_record_stop', {
          track_id: trackId,
          slot,
          stop_transport: false,
          wait: false,
        }, { quiet: true });
      } catch (e) {
        if (typeof HX.toast === 'function') HX.toast('Stop Session Record: ' + String((e && e.message) || e), 3200);
      }
      if (restoreTrackArm[trackId]) {
        delete restoreTrackArm[trackId];
        if (!HX.mcp.has || HX.mcp.has('track_set_rec_enable')) {
          HX.mcp.call('track_set_rec_enable', { id: trackId, value: true }, { quiet: true }).catch(() => {});
        }
      }
      recordUndoableTake(trackId, slot, rec.prevRegionId);
      if (loopPlayback) {
        const launchRecordedLoop = async () => {
          try {
            if (!HX.mcp.has || HX.mcp.has('cue_set_props')) {
              await HX.mcp.call('cue_set_props', { track_id: trackId, slot, follow_action: 'again' }, { quiet: true });
            }
            await HX.mcp.call('cue_launch', { track_id: trackId, slot }, { quiet: true });
          } catch (_) {}
        };
        if (res && res.hasClip) {
          await launchRecordedLoop();
        } else if (typeof HX.on === 'function') {
          /* Wait asynchronously for the recorded clip to arrive in cue_list without blocking MCP */
          const deadline = Date.now() + 3000;
          const onStruct = () => {
            const s = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null;
            if ((s && !s.empty) || Date.now() > deadline) {
              if (typeof HX.off === 'function') HX.off('cues-structure', onStruct);
              if (s && !s.empty) launchRecordedLoop();
            }
          };
          HX.on('cues-structure', onStruct);
        }
      }
      if (HX.cues && typeof HX.cues.kick === 'function') HX.cues.kick();
      syncSessionRecButton();
      L.syncSlotDecorations();
      if (HX.emit) HX.emit('session-record', { active: L.isSessionRecording(), trackId, slot, looping: loopPlayback });
      return res;
    }

    /* Demo mode: commit recorded clip and continue in loop playback */
    if (Array.isArray(S.scenes) && S.scenes[slot] && S.session && Array.isArray(S.session.tracks)) {
      const ti = S.session.tracks.findIndex((t) => t && t.id === trackId);
      if (ti >= 0) {
        const t = S.session.tracks[ti];
        const cid = 'rec-' + trackId + '-' + slot + '-' + Date.now().toString(36);
        const newClip = { id: cid, name: (t.name || 'Clip') + ' Rec', start: 0, len: 4, slotIdx: slot };
        if (Array.isArray(t.clips)) t.clips.push(newClip);
        S.scenes[slot].slots[ti] = { clipId: cid, name: newClip.name };
      }
    }
    recordUndoableTake(trackId, slot, rec.prevRegionId);
    if (S.launched && S.launched[trackId] && S.launched[trackId].scene === slot) {
      if (loopPlayback) S.launched[trackId].recording = false;
      else delete S.launched[trackId];
    }
    syncSessionRecButton();
    L.syncSlotDecorations();
    if (HX.emit) {
      HX.emit('launch');
      HX.emit('session-record', { active: L.isSessionRecording(), trackId, slot, looping: loopPlayback });
    }
    return { trackId, slot, looping: loopPlayback, mode: 'demo' };
  };

  L.toggleSessionRecord = async function () {
    if (L.isSessionRecording()) {
      const active = L.getRecordingSlots();
      sessionRecActive = false;
      syncSessionRecButton();
      const results = [];
      for (let i = 0; i < active.length; i++) {
        results.push(await L.stopSlotRecord(active[i].trackId, active[i].slot, { loopPlayback: true }));
      }
      if (typeof HX.info === 'function') HX.info('Session Record OFF — playing recorded clips in loop');
      if (typeof HX.toast === 'function') HX.toast('Session Record → Loop playback', 1800);
      return { recording: false, results };
    }

    const armedTracks = ((S.session && S.session.tracks) || []).filter(
      (t) => t && t.arm && !t.isMaster && !t.isReturn && !t.isGroup
    );
    if (!armedTracks.length) {
      sessionRecActive = false;
      syncSessionRecButton();
      if (typeof HX.toast === 'function') HX.toast('Arm at least one track (R) before Session Record', 2400);
      if (typeof HX.info === 'function') HX.info('Session Record needs an armed track');
      return { recording: false, reason: 'no-armed-tracks' };
    }

    const sceneIdx = L.getSelectedScene();
    sessionRecActive = true;
    syncSessionRecButton();
    const results = [];
    for (let i = 0; i < armedTracks.length; i++) {
      results.push(await L.startSlotRecord(armedTracks[i].id, sceneIdx, { startTransport: i === armedTracks.length - 1 }));
    }
    if (typeof HX.info === 'function') HX.info('Session Record ON — recording into Scene ' + (sceneIdx + 1));
    return { recording: true, scene: sceneIdx, results };
  };

  /* Spec 11.2: Alt/Option double-click an empty slot: new clip, arm, launch */
  L.altDoubleClickEmptySlot = async function (trackId, slot) {
    const t = typeof HX.track === 'function'
      ? HX.track(trackId)
      : ((S.session && S.session.tracks) || []).find((x) => x && x.id === trackId);
    if (t && !t.arm) {
      t.arm = true;
      if (typeof HX.edit === 'function') {
        HX.edit({ trackId, param: 'arm' }, true, 'Arm ' + (t.name || trackId));
      }
    }
    L.setSelectedScene(slot);
    const res = await L.startSlotRecord(trackId, slot, { startTransport: true, createClip: true });
    if (typeof HX.toast === 'function') {
      HX.toast('Recording new clip into ' + (t ? t.name : trackId) + ' · Slot ' + (slot + 1), 2200);
    }
    return res;
  };

  /* Sync armed empty slot Clip Record buttons, .recording state, and Follow Action stripes onto the Session grid */
  L.syncSlotDecorations = function () {
    if (typeof document === 'undefined' || !document || typeof document.querySelectorAll !== 'function') return;
    ensureLaunchStyles();
    const view = document.getElementById ? document.getElementById('viewSession') : null;
    if (!view) return;

    const tracksById = Object.create(null);
    ((S.session && S.session.tracks) || []).forEach((t) => { if (t) tracksById[t.id] = t; });

    /* Empty slots: show Clip Record button when track is armed */
    const empties = view.querySelectorAll('.slot.empty');
    for (let i = 0; i < empties.length; i++) {
      const el = empties[i];
      const parsed = parseSlotKey(el.dataset && el.dataset.key);
      if (!parsed) continue;
      const t = tracksById[parsed.trackId];
      const armed = !!(t && t.arm && !t.isGroup);
      const isRec = recordingSlots.has(slotKey(parsed.trackId, parsed.slot));
      if (el.classList) {
        el.classList.toggle('armed-empty', armed);
        el.classList.toggle('recording', isRec);
      }
      let btn = el.querySelector ? el.querySelector('.cue-rec-btn') : null;
      if (armed) {
        if (!btn && typeof document.createElement === 'function') {
          btn = document.createElement('button');
          btn.type = 'button';
          btn.className = 'cue-rec-btn';
          btn.textContent = '●';
          btn.setAttribute('aria-label', 'Record into ' + (t.name || parsed.trackId) + ' slot ' + (parsed.slot + 1));
          btn.setAttribute('data-info', 'Clip Record: click to record into ' + (t.name || parsed.trackId) + ' slot ' + (parsed.slot + 1) + ' (click again for loop playback)');
          btn.addEventListener('click', (ev) => {
            ev.preventDefault();
            ev.stopPropagation();
            ev.stopImmediatePropagation();
            if (recordingSlots.has(slotKey(parsed.trackId, parsed.slot))) {
              L.stopSlotRecord(parsed.trackId, parsed.slot, { loopPlayback: true });
            } else {
              L.setSelectedScene(parsed.slot);
              L.startSlotRecord(parsed.trackId, parsed.slot, { startTransport: true });
            }
          });
          el.appendChild(btn);
        }
        if (btn && btn.classList) btn.classList.toggle('recording', isRec);
      } else if (btn && typeof btn.remove === 'function') {
        btn.remove();
      }
    }

    /* Filled clip slots: recording state + follow action stripe (spec 1.6) */
    const clips = view.querySelectorAll('.slot.clip:not(.group-slot)');
    for (let i = 0; i < clips.length; i++) {
      const el = clips[i];
      const parsed = parseSlotKey(el.dataset && el.dataset.key);
      if (!parsed) continue;
      const k = slotKey(parsed.trackId, parsed.slot);
      const cs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(parsed.trackId, parsed.slot) : null;
      const dc = !cs ? findDemoClip(parsed.trackId, parsed.slot) : null;
      const isRec = recordingSlots.has(k) || !!(cs && (cs.recording || cs.recordState === 'recording'));
      const engFa = cs && ((cs.followAction && cs.followAction !== 'none') || (cs.follow_action && cs.follow_action !== 'none'));
      const demoFa = dc && dc.launch && dc.launch.follow && dc.launch.follow.enabled && (dc.launch.follow.actionA !== 'none' || dc.launch.follow.actionB !== 'none');
      const hasFollow = globalFollowEnabled && !!(engFa || demoFa);
      if (el.classList) {
        el.classList.toggle('recording', isRec);
        el.classList.toggle('has-follow', hasFollow);
      }
    }

    /* Highlight selected scene + striped launch button for scenes with Follow Actions */
    const selSc = L.getSelectedScene();
    const scenes = view.querySelectorAll('.scene');
    for (let i = 0; i < scenes.length; i++) {
      const scEl = scenes[i];
      const sk = scEl.dataset && scEl.dataset.key;
      const idx = sk && sk.startsWith('scene:') ? Number(sk.slice(6)) : NaN;
      const scCfg = Number.isInteger(idx) ? L.getSceneFollowConfig(idx) : null;
      const scHasFollow = !!(globalFollowEnabled && scCfg && scCfg.enabled && (scCfg.actionA !== 'none' || scCfg.actionB !== 'none'));
      if (scEl.classList) {
        scEl.classList.toggle('sel-scene', idx === selSc);
        scEl.classList.toggle('has-follow', scHasFollow);
      }
    }
  };

  function handleGlobalFollowClick(e) {
    const tgt = e && e.target;
    if (!tgt || typeof tgt.closest !== 'function') return;
    const btn = tgt.closest('#btnGlobalFollow');
    if (!btn) return;
    if (HX.midiMap && HX.midiMap.isMapMode && HX.midiMap.isMapMode()) return;
    if (HX.keyMap && HX.keyMap.isMode && HX.keyMap.isMode()) return;
    if (typeof e.preventDefault === 'function') e.preventDefault();
    if (typeof e.stopPropagation === 'function') e.stopPropagation();
    if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
    L.toggleGlobalFollowEnabled();
  }

  function handleSessionRecClick(e) {
    const tgt = e && e.target;
    if (!tgt || typeof tgt.closest !== 'function') return;
    const btn = tgt.closest('#btnSessionRec');
    if (!btn) return;
    if (HX.midiMap && HX.midiMap.isMapMode && HX.midiMap.isMapMode()) return;
    if (HX.keyMap && HX.keyMap.isMode && HX.keyMap.isMode()) return;
    if (typeof e.preventDefault === 'function') e.preventDefault();
    if (typeof e.stopPropagation === 'function') e.stopPropagation();
    if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
    L.toggleSessionRecord();
  }

  function handleEmptySlotAltClick(e) {
    if (!e || !e.altKey) return;
    const tgt = e.target;
    if (!tgt || typeof tgt.closest !== 'function') return;
    const emptyEl = tgt.closest('#viewSession .slot.empty');
    if (!emptyEl) return;
    /* Prevent single-click stop firing during Alt+double-click */
    if (typeof e.preventDefault === 'function') e.preventDefault();
    if (typeof e.stopPropagation === 'function') e.stopPropagation();
    if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
  }

  function handleEmptySlotAltDblClick(e) {
    if (!e || !e.altKey) return;
    const tgt = e.target;
    if (!tgt || typeof tgt.closest !== 'function') return;
    const emptyEl = tgt.closest('#viewSession .slot.empty');
    if (!emptyEl) return;
    const parsed = parseSlotKey(emptyEl.dataset && emptyEl.dataset.key);
    if (!parsed) return;
    if (typeof e.preventDefault === 'function') e.preventDefault();
    if (typeof e.stopPropagation === 'function') e.stopPropagation();
    if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
    L.altDoubleClickEmptySlot(parsed.trackId, parsed.slot);
  }

  function trackSelectedSceneFromClick(e) {
    const tgt = e && e.target;
    if (!tgt || typeof tgt.closest !== 'function') return;
    const scEl = tgt.closest('#viewSession .scene');
    if (scEl && scEl.dataset && scEl.dataset.key && scEl.dataset.key.startsWith('scene:')) {
      const idx = Number(scEl.dataset.key.slice(6));
      if (Number.isInteger(idx) && idx >= 0) {
        L.setSelectedScene(idx);
        if (!(HX.midiMap && HX.midiMap.isMapMode && HX.midiMap.isMapMode()) && !(HX.keyMap && HX.keyMap.isMode && HX.keyMap.isMode())) {
          L.onSceneLaunched(idx);
        }
      }
      return;
    }
    const slEl = tgt.closest('#viewSession .slot');
    if (slEl && slEl.dataset && slEl.dataset.key) {
      const parsed = parseSlotKey(slEl.dataset.key);
      if (parsed) L.setSelectedScene(parsed.slot);
    }
  }

  if (typeof document !== 'undefined' && document && typeof document.addEventListener === 'function') {
    document.addEventListener('keydown', L.handleGlobalKeyDown, true);
    document.addEventListener('keyup', L.handleGlobalKeyUp, true);
    document.addEventListener('pointerdown', handleSessionPointerDown, true);
    document.addEventListener('click', handleSessionRecClick, true);
    document.addEventListener('click', handleGlobalFollowClick, true);
    document.addEventListener('click', handleEmptySlotAltClick, true);
    document.addEventListener('click', trackSelectedSceneFromClick, true);
    document.addEventListener('click', handleSessionClickSuppress, true);
    document.addEventListener('dblclick', handleEmptySlotAltDblClick, true);
  }
  const scheduleDecorate = () => {
    if (typeof queueMicrotask === 'function') queueMicrotask(() => L.syncSlotDecorations());
    else L.syncSlotDecorations();
  };
  if (typeof HX.on === 'function') {
    HX.on('cues-structure', () => {
      if (globalQuantDirty) L.syncGlobalQuantizeToEngine(L.getGlobalQuantize());
      if (typeof queueMicrotask === 'function') queueMicrotask(() => { L.enhanceCueProps(); L.syncSlotDecorations(); });
      else { L.enhanceCueProps(); L.syncSlotDecorations(); }
    });
    HX.on('cues', scheduleDecorate);
    HX.on('launch', scheduleDecorate);
    HX.on('view', scheduleDecorate);
    HX.on('param', (op) => { if (op && op.param === 'arm') scheduleDecorate(); });
    HX.on('select', () => {
      if (typeof queueMicrotask === 'function') queueMicrotask(() => { L.enhanceCueProps(); L.syncSlotDecorations(); });
      else { L.enhanceCueProps(); L.syncSlotDecorations(); }
    });
    HX.on('session', () => {
      for (const k of Object.keys(slotQuantModes)) delete slotQuantModes[k];
      for (const k of Object.keys(slotModeOverrides)) delete slotModeOverrides[k];
      for (const k of Object.keys(slotLegato)) delete slotLegato[k];
      recordingSlots.clear();
      sessionRecActive = false;
      syncSessionRecButton();
      L.releaseAllHeldSlots();
      if (S.session && S.session.clipQuantModes) Object.assign(slotQuantModes, S.session.clipQuantModes);
      if (S.session && S.session.clipLegato) Object.assign(slotLegato, S.session.clipLegato);
      globalQuantDirty = false;
      L.syncGlobalUI();
      scheduleDecorate();
    });
  }
})();
