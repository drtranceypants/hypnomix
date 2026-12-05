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
  ];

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
  ];

  L.DEFAULT_GLOBAL_QUANT = 'bar';

  L.DEFAULT_CLIP_CONFIG = function () {
    return {
      mode: 'trigger',
      quantize: 'global',
      legato: false,
      follow: {
        enabled: false,
        bars: 1,
        actionA: 'none',
        actionB: 'none',
        chanceA: 100,
      },
    };
  };

  const VALID_QUANT = new Set(L.QUANT_OPTIONS.map((o) => o[0]));
  const VALID_CLIP_QUANT = new Set(L.CLIP_QUANT_OPTIONS.map((o) => o[0]));
  const VALID_MODE = new Set(L.LAUNCH_MODES.map((o) => o[0]));
  const VALID_ACTION = new Set(L.FOLLOW_ACTIONS.map((o) => o[0]));

  const ENGINE_STYLE_MAP = {
    trigger: 'oneshot',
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
      default: return bpb;
    }
  };

  L.normalizeClipConfig = function (raw) {
    const def = L.DEFAULT_CLIP_CONFIG();
    if (!raw || typeof raw !== 'object') return def;
    const f = raw.follow && typeof raw.follow === 'object' ? raw.follow : {};
    const bars = Math.max(1, Math.min(64, Math.round(Number(f.bars) || 1)));
    const rawChance = f.chanceA !== undefined ? Number(f.chanceA) : 100;
    const chanceA = Number.isFinite(rawChance) ? Math.max(0, Math.min(100, Math.round(rawChance))) : 100;
    return {
      mode: VALID_MODE.has(raw.mode) ? raw.mode : def.mode,
      quantize: VALID_CLIP_QUANT.has(raw.quantize) ? raw.quantize : def.quantize,
      legato: !!raw.legato,
      follow: {
        enabled: !!f.enabled,
        bars,
        actionA: VALID_ACTION.has(f.actionA) ? f.actionA : def.follow.actionA,
        actionB: VALID_ACTION.has(f.actionB) ? f.actionB : def.follow.actionB,
        chanceA,
      },
    };
  };

  L.getGlobalQuantize = function () {
    const q = S.session && S.session.launchQuantize;
    return VALID_QUANT.has(q) ? q : L.DEFAULT_GLOBAL_QUANT;
  };

  /* The transport select (#globalQuant) and Settings use labels ('1 Bar', '1/4', '1/32');
     the store uses keys ('bar', 'beat'). Map either to a key so all three controls share one value. */
  L.toQuantKey = function (q) {
    if (VALID_QUANT.has(q)) return q;
    if (q === '1/32') return 'sixteenth';
    const opt = L.QUANT_OPTIONS.find((o) => o[1] === q);
    return opt ? opt[0] : null;
  };

  L.setGlobalQuantize = function (q) {
    q = L.toQuantKey(q);
    if (!q) return Promise.resolve();
    const before = L.getGlobalQuantize();
    if (before === q) return Promise.resolve();
    const labelOpt = L.QUANT_OPTIONS.find((o) => o[0] === q);
    const label = 'Global Launch Quantization: ' + (labelOpt ? labelOpt[1] : q);
    if (typeof HX.commit === 'function') {
      return HX.commit(label, [{ trackId: null, param: 'globalLaunchQuant', before, after: q }]);
    }
    if (S.session) S.session.launchQuantize = q;
    return Promise.resolve();
  };

  L.getClipConfig = function (clip) {
    return L.normalizeClipConfig(clip && clip.launch);
  };

  L.toEngineProps = function (cfg) {
    const c = L.normalizeClipConfig(cfg);
    const effQuant = c.quantize === 'global' ? L.getGlobalQuantize() : c.quantize;
    const props = {
      launch_style: ENGINE_STYLE_MAP[c.mode] || 'oneshot',
      quantize: effQuant,
      legato: !!c.legato,
      follow_action: c.follow.enabled ? (ENGINE_ACTION_MAP[c.follow.actionA] || 'none') : 'none',
      follow_action2: c.follow.enabled ? (ENGINE_ACTION_MAP[c.follow.actionB] || 'none') : 'none',
      follow_probability: c.follow.chanceA,
      follow_length_bars: c.follow.bars,
    };
    return props;
  };

  /* Follow Action resolver: pure, deterministic when rng is provided.
     Returns { action, targetSlot } where targetSlot is a 0-based slot index or null. */
  L.resolveFollowAction = function (slotIdx, totalSlots, cfg, rng) {
    const rand = typeof rng === 'function' ? rng : Math.random;
    const f = cfg && cfg.follow ? cfg.follow : cfg;
    if (!f || !f.enabled) return { action: 'none', targetSlot: null };

    const chanceA = Number.isFinite(Number(f.chanceA)) ? Math.max(0, Math.min(100, Number(f.chanceA))) : 100;
    const roll = rand() * 100;
    const chosen = roll < chanceA ? (VALID_ACTION.has(f.actionA) ? f.actionA : 'none') : (VALID_ACTION.has(f.actionB) ? f.actionB : 'none');

    const n = Math.max(0, Math.floor(Number(totalSlots) || 0));
    const cur = Math.floor(Number(slotIdx) || 0);

    switch (chosen) {
      case 'none':
      case 'stop':
        return { action: chosen, targetSlot: null };
      case 'again':
        return { action: 'again', targetSlot: n > 0 ? Math.max(0, Math.min(n - 1, cur)) : null };
      case 'prev':
        return { action: 'prev', targetSlot: n > 0 ? Math.max(0, cur - 1) : null };
      case 'next':
        return { action: 'next', targetSlot: n > 0 ? Math.min(n - 1, cur + 1) : null };
      case 'first':
        return { action: 'first', targetSlot: n > 0 ? 0 : null };
      case 'last':
        return { action: 'last', targetSlot: n > 0 ? n - 1 : null };
      case 'any': {
        if (n <= 0) return { action: 'any', targetSlot: null };
        const idx = Math.min(n - 1, Math.floor(rand() * n));
        return { action: 'any', targetSlot: idx };
      }
      case 'other': {
        if (n <= 1) return { action: 'other', targetSlot: null };
        let idx = Math.min(n - 2, Math.floor(rand() * (n - 1)));
        if (idx >= cur) idx += 1;
        return { action: 'other', targetSlot: idx };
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
    const merged = L.normalizeClipConfig({
      mode: patch.mode !== undefined ? patch.mode : before.mode,
      quantize: patch.quantize !== undefined ? patch.quantize : before.quantize,
      legato: patch.legato !== undefined ? patch.legato : before.legato,
      follow: Object.assign({}, before.follow, patch.follow || {}),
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
    if (globalSelEl) globalSelEl.value = q;
    /* keep the transport select in step (leave '1/32' alone: it already maps to this key) */
    const doc = typeof document !== 'undefined' ? document : null;
    const tq = doc && doc.getElementById ? doc.getElementById('globalQuant') : null;
    if (tq && L.toQuantKey(tq.value) !== q) {
      const opt = L.QUANT_OPTIONS.find((o) => o[0] === q);
      if (opt) tq.value = opt[1];
    }
  };

  H.globalLaunchQuant = {
    storeOwned: true,
    undo: 'global launch quantization',
    get: () => L.getGlobalQuantize(),
    apply(op, v) {
      if (S.session) S.session.launchQuantize = VALID_QUANT.has(v) ? v : L.DEFAULT_GLOBAL_QUANT;
      L.syncGlobalUI();
      if (HX.emit) HX.emit('launch-quant', L.getGlobalQuantize());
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
        args: Object.assign({ track_id: op.trackId, slot: op.slot }, L.toEngineProps(v)),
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
    return h('div.sg-qbar', { role: 'region', 'aria-label': 'Session Launch Quantization' },
      h('label.sg-qbar-lbl', { for: 'globalLaunchQuant', title: 'Launch Quantization' }, 'Q'),
      sel);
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
    clipEls.faBars.value = String(cfg.follow.bars);
    clipEls.faBars.disabled = !cfg.follow.enabled;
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

    const faBars = h('input#clipFollowBars.launch-num', {
      type: 'number', min: '1', max: '64', step: '1', value: String(cfg.follow.bars),
      'aria-label': 'Follow Action Bars',
      'data-info': 'Number of bars before the Follow Action triggers',
    });
    faBars.addEventListener('change', () => {
      const bars = Math.max(1, Math.min(64, Math.round(Number(faBars.value) || 1)));
      L.setClipConfig(t, c, { follow: { bars } }, 'Follow Action bars ' + bars + ': ' + c.name);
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

    clipEls = { c, mode, quant, legato, faEnabled, faBars, faA, faB, faChance, faChanceVal };
    L.syncClipUI(c);

    return [
      h('span', null, 'Launch Mode'), h('span', null, mode),
      h('span', null, 'Quantization'), h('span', null, quant),
      h('span', null, 'Legato'), h('span', null, legato),
      h('span', null, 'Follow Actions'), h('span', null, faEnabled),
      h('span', null, 'Follow Bars'), h('span', null, faBars),
      h('span', null, 'Action A'), h('span', null, faA),
      h('span', null, 'Action B'), h('span', null, faB),
      h('span', null, 'Chance A / B'), h('span.launch-chance-wrap', null, faChance, faChanceVal),
    ];
  };
})();
