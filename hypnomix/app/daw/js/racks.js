/* HypnoMix Studio · Parallel Audio Effect Rack Chains UI.
   Provides a Chains view toggle in the Device Rack panel for parallel chains
   (e.g. Dry + Wet), with Add Chain, per-chain Mute (M), Solo (S), Gain (dB),
   and Pan controls. Wired to native rack_* tools or bus-send helpers on a
   live engine when supported, and to local session state in Demo mode. */
(function () {
  'use strict';
  const HX = window.HX;
  const h = HX.h;

  const GAIN_MIN = -60;
  const GAIN_MAX = 12;

  function clamp(v, lo, hi) {
    const n = Number(v);
    if (!Number.isFinite(n)) return lo;
    return Math.max(lo, Math.min(hi, n));
  }

  function hasNativeRackTools() {
    return !!(HX.mcp && HX.mcp.connected && HX.mcp.has && (
      HX.mcp.has('rack_add_chain') ||
      HX.mcp.has('rack_set_chain_gain') ||
      HX.mcp.has('rack_set_chain')
    ));
  }

  function hasBusSendHelpers() {
    return !!(HX.mcp && HX.mcp.connected && HX.mcp.has && (
      HX.mcp.has('track_set_send_level_db') ||
      HX.mcp.has('track_set_mute') ||
      HX.mcp.has('track_set_pan')
    ));
  }

  function isSupported(t) {
    if (!t) return false;
    if (!HX.mcp || !HX.mcp.connected) return true; // Demo mode
    return hasNativeRackTools() || hasBusSendHelpers();
  }

  function defaultChains() {
    return [
      { id: 'dry', name: 'Dry', mute: false, solo: false, gainDb: 0, pan: 0, busId: null },
      { id: 'wet', name: 'Wet', mute: false, solo: false, gainDb: -6, pan: 0, busId: null },
    ];
  }

  function ensure(t) {
    if (!t) return null;
    if (!t.rack || !Array.isArray(t.rack.chains) || !t.rack.chains.length) {
      t.rack = {
        open: !!(t.rack && t.rack.open),
        chains: defaultChains(),
      };
    }
    return t.rack;
  }

  function isOpen(t) {
    return !!(t && t.rack && t.rack.open);
  }

  function findChain(t, chainId) {
    const r = ensure(t);
    return r ? r.chains.find((c) => c.id === chainId) || null : null;
  }

  function emitChange(t, action, detail, skipRender) {
    if (HX.emit) HX.emit('rack-change', Object.assign({ trackId: t.id, action }, detail || {}));
    if (!skipRender && HX.renderDevices) HX.renderDevices();
  }

  function dispatchEngine(tool, args, busFallback) {
    if (HX.mcp && HX.mcp.connected && HX.mcp.call) {
      if (HX.mcp.has && HX.mcp.has(tool)) {
        return HX.mcp.call(tool, args, { quiet: true }).catch(() => {});
      }
      if (busFallback && busFallback.tool && HX.mcp.has && HX.mcp.has(busFallback.tool)) {
        return HX.mcp.call(busFallback.tool, busFallback.args, { quiet: true }).catch(() => {});
      }
      return Promise.resolve();
    }
    if (HX.log) HX.log('mock', tool + ' ' + JSON.stringify(args));
    return Promise.resolve();
  }

  function toggleOpen(t) {
    if (!t) return false;
    const r = ensure(t);
    r.open = !r.open;
    emitChange(t, 'toggle', { open: r.open });
    return r.open;
  }

  function addChain(t, name) {
    if (!t) return null;
    const r = ensure(t);
    const idx = r.chains.length + 1;
    const label = (name && String(name).trim()) || ('Chain ' + idx);
    let id = 'chain_' + idx;
    while (r.chains.some((c) => c.id === id)) id += '_x';
    const c = { id, name: label, mute: false, solo: false, gainDb: 0, pan: 0, busId: null };
    r.chains.push(c);
    dispatchEngine('rack_add_chain', { track_id: String(t.id), chain_id: c.id, name: c.name });
    emitChange(t, 'add', { chain: c });
    return c;
  }

  function removeChain(t, chainId) {
    if (!t) return false;
    const r = ensure(t);
    if (r.chains.length <= 1) return false;
    const idx = r.chains.findIndex((c) => c.id === chainId);
    if (idx < 0) return false;
    r.chains.splice(idx, 1);
    dispatchEngine('rack_remove_chain', { track_id: String(t.id), chain_id: String(chainId) });
    emitChange(t, 'remove', { chainId });
    return true;
  }

  function setMute(t, chainId, mute) {
    const c = findChain(t, chainId);
    if (!c) return null;
    c.mute = !!mute;
    dispatchEngine(
      'rack_set_chain_mute',
      { track_id: String(t.id), chain_id: c.id, mute: c.mute },
      c.busId ? { tool: 'track_set_mute', args: { id: String(c.busId), value: c.mute } } : null
    );
    emitChange(t, 'mute', { chainId: c.id, mute: c.mute });
    return c;
  }

  function setSolo(t, chainId, solo) {
    const c = findChain(t, chainId);
    if (!c) return null;
    c.solo = !!solo;
    dispatchEngine(
      'rack_set_chain_solo',
      { track_id: String(t.id), chain_id: c.id, solo: c.solo },
      c.busId ? { tool: 'track_set_solo', args: { id: String(c.busId), value: c.solo } } : null
    );
    emitChange(t, 'solo', { chainId: c.id, solo: c.solo });
    return c;
  }

  function setGainDb(t, chainId, gainDb, skipRender) {
    const c = findChain(t, chainId);
    if (!c) return null;
    c.gainDb = Math.round(clamp(gainDb, GAIN_MIN, GAIN_MAX) * 10) / 10;
    dispatchEngine(
      'rack_set_chain_gain',
      { track_id: String(t.id), chain_id: c.id, gain_db: c.gainDb },
      c.busId ? { tool: 'track_set_send_level_db', args: { id: String(t.id), send_id: String(c.busId), db: c.gainDb } } : null
    );
    emitChange(t, 'gain', { chainId: c.id, gainDb: c.gainDb }, skipRender);
    return c;
  }

  function setPan(t, chainId, pan, skipRender) {
    const c = findChain(t, chainId);
    if (!c) return null;
    c.pan = Math.round(clamp(pan, -1, 1) * 100) / 100;
    dispatchEngine(
      'rack_set_chain_pan',
      { track_id: String(t.id), chain_id: c.id, pan: c.pan },
      c.busId ? { tool: 'track_set_pan', args: { id: String(c.busId), value: c.pan } } : null
    );
    emitChange(t, 'pan', { chainId: c.id, pan: c.pan }, skipRender);
    return c;
  }

  function effectiveAudible(chains, chain) {
    if (!chain || chain.mute) return false;
    const anySolo = Array.isArray(chains) && chains.some((c) => c.solo);
    return anySolo ? !!chain.solo : true;
  }

  function formatGain(db) {
    const v = clamp(db, GAIN_MIN, GAIN_MAX);
    if (v <= GAIN_MIN) return '-inf dB';
    return (v > 0 ? '+' : '') + v.toFixed(1) + ' dB';
  }

  function formatPan(pan) {
    const v = clamp(pan, -1, 1);
    const pct = Math.round(Math.abs(v) * 100);
    if (pct === 0) return 'C';
    return (v < 0 ? 'L' : 'R') + pct;
  }

  function renderPanel(t) {
    const r = ensure(t);
    const list = h('div.rack-chain-list');
    r.chains.forEach((c) => {
      const audible = effectiveAudible(r.chains, c);
      const gainVal = h('span.rack-val.rack-gain-val', null, formatGain(c.gainDb));
      const panVal = h('span.rack-val.rack-pan-val', null, formatPan(c.pan));
      const muteBtn = h('button.rack-btn.rack-mute' + (c.mute ? '.on' : ''), {
        type: 'button',
        'aria-label': 'Mute chain ' + c.name,
        'aria-pressed': String(!!c.mute),
        'data-info': 'Mute parallel chain ' + c.name,
        onclick: () => setMute(t, c.id, !c.mute),
      }, 'M');
      const soloBtn = h('button.rack-btn.rack-solo' + (c.solo ? '.on' : ''), {
        type: 'button',
        'aria-label': 'Solo chain ' + c.name,
        'aria-pressed': String(!!c.solo),
        'data-info': 'Solo parallel chain ' + c.name,
        onclick: () => setSolo(t, c.id, !c.solo),
      }, 'S');
      const gainInput = h('input.rack-slider.rack-gain', {
        type: 'range',
        min: String(GAIN_MIN),
        max: String(GAIN_MAX),
        step: '0.5',
        value: String(c.gainDb),
        'aria-label': 'Gain (dB) for chain ' + c.name,
        'data-info': 'Chain gain in dB (' + GAIN_MIN + ' to +' + GAIN_MAX + ' dB)',
        oninput: (ev) => {
          const val = parseFloat(ev.target.value);
          gainVal.textContent = formatGain(val);
          setGainDb(t, c.id, val, true);
        },
        onchange: (ev) => {
          const val = parseFloat(ev.target.value);
          const next = Math.round(clamp(val, GAIN_MIN, GAIN_MAX) * 10) / 10;
          gainVal.textContent = formatGain(next);
          if (c.gainDb !== next) setGainDb(t, c.id, val);
          else emitChange(t, 'gain', { chainId: c.id, gainDb: c.gainDb });
        },
      });
      const panInput = h('input.rack-slider.rack-pan', {
        type: 'range',
        min: '-1',
        max: '1',
        step: '0.05',
        value: String(c.pan),
        'aria-label': 'Pan for chain ' + c.name,
        'data-info': 'Chain pan (L100 to R100)',
        oninput: (ev) => {
          const val = parseFloat(ev.target.value);
          panVal.textContent = formatPan(val);
          setPan(t, c.id, val, true);
        },
        onchange: (ev) => {
          const val = parseFloat(ev.target.value);
          const next = Math.round(clamp(val, -1, 1) * 100) / 100;
          panVal.textContent = formatPan(next);
          if (c.pan !== next) setPan(t, c.id, val);
          else emitChange(t, 'pan', { chainId: c.id, pan: c.pan });
        },
      });
      const delBtn = r.chains.length > 1
        ? h('button.rack-chain-del', {
            type: 'button',
            'aria-label': 'Remove chain ' + c.name,
            'data-info': 'Remove parallel chain ' + c.name,
            onclick: () => removeChain(t, c.id),
          }, '×')
        : null;
      const row = h('div.rack-chain-row' + (audible ? '' : '.muted'), { 'data-chain-id': c.id },
        h('span.rack-chain-name', { title: c.name }, c.name),
        h('div.rack-chain-ms', null, muteBtn, soloBtn),
        h('label.rack-ctl', null, h('span.rack-lbl', null, 'Gain'), gainInput, gainVal),
        h('label.rack-ctl', null, h('span.rack-lbl', null, 'Pan'), panInput, panVal),
        delBtn
      );
      list.append(row);
    });
    const addBtn = h('button.rack-add-chain', {
      type: 'button',
      'aria-label': 'Add parallel chain',
      'data-info': 'Add a new parallel effect chain to ' + t.name,
      onclick: () => addChain(t),
    }, '+ Add Chain');
    return h('div.rack-chains-panel', { 'data-track-id': String(t.id) },
      h('div.rack-chains-head', null,
        h('span.rack-chains-title', null, 'Parallel Chains'),
        h('span.rack-chains-count', null, r.chains.length + ' chain' + (r.chains.length === 1 ? '' : 's')),
        addBtn
      ),
      list
    );
  }

  HX.racks = {
    GAIN_MIN,
    GAIN_MAX,
    hasNativeRackTools,
    hasBusSendHelpers,
    isSupported,
    defaultChains,
    ensure,
    isOpen,
    toggleOpen,
    addChain,
    removeChain,
    setMute,
    setSolo,
    setGainDb,
    setPan,
    effectiveAudible,
    formatGain,
    formatPan,
    renderPanel,
  };
})();
