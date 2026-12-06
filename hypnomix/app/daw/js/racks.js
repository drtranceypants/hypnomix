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

  function hasEngineRackTools() {
    return !!(HX.mcp && HX.mcp.connected && HX.mcp.has && (
      HX.mcp.has('rack_create') ||
      HX.mcp.has('rack_list') ||
      HX.mcp.has('rack_set') ||
      HX.mcp.has('rack_delete')
    ));
  }

  function hasLegacyRackTools() {
    return !!(HX.mcp && HX.mcp.connected && HX.mcp.has && (
      HX.mcp.has('rack_add_chain') ||
      HX.mcp.has('rack_set_chain_gain') ||
      HX.mcp.has('rack_set_chain')
    ));
  }

  function hasNativeRackTools() {
    return hasEngineRackTools() || hasLegacyRackTools();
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

  function chainFromEngineRack(rk, idx) {
    const rackId = rk && rk.rack_id != null ? String(rk.rack_id)
      : (rk && rk.id != null ? String(rk.id) : ('rack_' + idx));
    const enabled = rk && rk.enabled !== undefined ? !!rk.enabled
      : (rk && rk.mute !== undefined ? !rk.mute : !(rk && rk.muted));
    const gainDb = rk && typeof rk.gain_db === 'number' ? rk.gain_db
      : (rk && typeof rk.gainDb === 'number' ? rk.gainDb : 0);
    const pan = rk && typeof rk.pan === 'number' ? rk.pan : 0;
    const busId = rk && rk.bus_id != null ? String(rk.bus_id)
      : (rk && rk.busId != null ? String(rk.busId) : null);
    const pluginIndices = rk && Array.isArray(rk.plugin_indices) ? rk.plugin_indices.slice()
      : (rk && Array.isArray(rk.pluginIndices) ? rk.pluginIndices.slice() : []);
    return {
      id: rackId,
      rackId,
      name: String((rk && rk.name) || ('Rack ' + (idx + 1))),
      mute: !enabled,
      solo: !!(rk && rk.solo),
      gainDb: Math.round(clamp(gainDb, GAIN_MIN, GAIN_MAX) * 10) / 10,
      pan: Math.round(clamp(pan, -1, 1) * 100) / 100,
      busId,
      pluginIndices,
      collapsed: !!(rk && rk.collapsed),
    };
  }

  function parseRackList(res, trackId) {
    const raw = Array.isArray(res) ? res : (res && (res.racks || res.chains || res.items)) || [];
    if (!Array.isArray(raw)) return [];
    if (trackId == null) return raw;
    return raw.filter((rk) => {
      if (!rk) return false;
      const tid = rk.track_id != null ? rk.track_id : rk.trackId;
      return tid == null || String(tid) === String(trackId);
    });
  }

  function hydrateTrack(t) {
    if (!t || !HX.mcp || !HX.mcp.connected || !HX.mcp.call || !HX.mcp.has || !HX.mcp.has('rack_list')) {
      return Promise.resolve(t && t.rack ? t.rack.chains : []);
    }
    const r = ensure(t);
    if (r._hydratingPromise) return r._hydratingPromise;
    const p = HX.mcp.call('rack_list', { track_id: String(t.id) }, { quiet: true })
      .then((res) => {
        const items = parseRackList(res, t.id);
        r._hydrated = true;
        if (items.length) {
          r.chains = items.map(chainFromEngineRack);
          emitChange(t, 'hydrate', { chains: r.chains.slice() });
        }
        return r.chains;
      })
      .catch(() => r.chains)
      .finally(() => {
        if (r._hydratingPromise === p) r._hydratingPromise = null;
      });
    r._hydratingPromise = p;
    return p;
  }

  function hydrateAll() {
    if (!HX.mcp || !HX.mcp.connected || !HX.mcp.call || !HX.mcp.has || !HX.mcp.has('rack_list')) {
      return Promise.resolve();
    }
    const tracks = (HX.allTracks && HX.allTracks()) || (HX.S && HX.S.session && HX.S.session.tracks) || [];
    if (!tracks.length) return Promise.resolve();
    return HX.mcp.call('rack_list', {}, { quiet: true })
      .then((res) => {
        const allItems = parseRackList(res, null);
        let changed = false;
        tracks.forEach((t) => {
          if (!t || t.isMaster) return;
          const mine = allItems.filter((rk) => {
            const tid = rk && (rk.track_id != null ? rk.track_id : rk.trackId);
            return tid != null && String(tid) === String(t.id);
          });
          if (mine.length) {
            const r = ensure(t);
            r._hydrated = true;
            r.chains = mine.map(chainFromEngineRack);
            changed = true;
          } else if (t.rack) {
            t.rack._hydrated = true;
          }
        });
        if (changed && HX.renderDevices) HX.renderDevices();
      })
      .catch(() => {});
  }

  if (typeof HX.on === 'function') {
    HX.on('live', () => { hydrateAll(); });
    HX.on('session', () => { hydrateAll(); });
  }

  function dispatchEngine(tool, args, busFallback) {
    if (HX.mcp && HX.mcp.connected && HX.mcp.call) {
      if (HX.mcp.has && HX.mcp.has(tool)) {
        return HX.mcp.call(tool, args, { quiet: true }).catch((err) => {
          HX.log && HX.log('err', tool + ' · ' + ((err && err.message) || err));
        });
      }
      if (busFallback && busFallback.tool && HX.mcp.has && HX.mcp.has(busFallback.tool)) {
        return HX.mcp.call(busFallback.tool, busFallback.args, { quiet: true }).catch((err) => {
          HX.log && HX.log('err', busFallback.tool + ' · ' + ((err && err.message) || err));
        });
      }
      return Promise.resolve();
    }
    if (HX.log) HX.log('mock', tool + ' ' + JSON.stringify(args));
    return Promise.resolve();
  }

  function resolveSendIndex(t, c) {
    if (c && c.sendIndex != null) return c.sendIndex;
    if (t && Array.isArray(t.sends)) {
      const hit = t.sends.find((s) => s && (
        (c.busId && String(s.targetId || s.id || '') === String(c.busId)) ||
        (c.name && String(s.name || s.targetRouteName || '').toLowerCase() === String(c.name).toLowerCase())
      ));
      if (hit && hit.index != null) return hit.index;
    }
    return 0;
  }

  function dispatchEngineRackSet(t, c, r) {
    if (!HX.mcp || !HX.mcp.connected || !HX.mcp.call || !HX.mcp.has || !HX.mcp.has('rack_set')) {
      return Promise.resolve();
    }
    const sendIt = () => {
      const enabled = effectiveAudible(r.chains, c) && c.gainDb > GAIN_MIN;
      return HX.mcp.call('rack_set', {
        rack_id: String(c.rackId || c.id),
        enabled,
      }, { quiet: true }).catch((err) => {
        HX.log && HX.log('err', 'rack_set · ' + ((err && err.message) || err));
      });
    };
    if (c._creatingPromise) return c._creatingPromise.then(sendIt, sendIt);
    return sendIt();
  }

  function toggleOpen(t) {
    if (!t) return false;
    const r = ensure(t);
    r.open = !r.open;
    emitChange(t, 'toggle', { open: r.open });
    return r.open;
  }

  function addChain(t, name, opts) {
    if (!t) return null;
    const r = ensure(t);
    const idx = r.chains.length + 1;
    const label = (name && String(name).trim()) || ('Chain ' + idx);
    let id = 'chain_' + idx;
    while (r.chains.some((c) => c.id === id)) id += '_x';
    const pluginIndices = (opts && Array.isArray(opts.pluginIndices)) ? opts.pluginIndices.slice() : [];
    const c = { id, rackId: null, name: label, mute: false, solo: false, gainDb: 0, pan: 0, busId: null, pluginIndices };
    r.chains.push(c);
    if (HX.mcp && HX.mcp.connected && HX.mcp.call) {
      if (hasLegacyRackTools() && HX.mcp.has('rack_add_chain')) {
        dispatchEngine('rack_add_chain', { track_id: String(t.id), chain_id: c.id, name: c.name });
      } else if (hasEngineRackTools() && HX.mcp.has('rack_create')) {
        const cp = HX.mcp.call('rack_create', {
          track_id: String(t.id),
          name: c.name,
          plugin_indices: pluginIndices,
        }).then((res) => {
          const rid = res && (res.rack_id != null ? res.rack_id : (res.id != null ? res.id : (res.rack && (res.rack.rack_id != null ? res.rack.rack_id : res.rack.id))));
          if (rid != null) c.rackId = String(rid);
          if (res && res.bus_id != null) c.busId = String(res.bus_id);
          else if (res && res.rack && res.rack.bus_id != null) c.busId = String(res.rack.bus_id);
        }).catch((err) => {
          c._createFailed = true;
          const i = r.chains.indexOf(c);
          if (i >= 0) r.chains.splice(i, 1);
          HX.log && HX.log('err', 'rack_create · ' + ((err && err.message) || err));
          if (HX.toast) HX.toast('Rack: ' + ((err && err.message) || err), 3600);
          emitChange(t, 'rollback', { chainId: c.id });
        }).finally(() => {
          c._creatingPromise = null;
        });
        c._creatingPromise = cp;
      }
    } else if (HX.log) {
      HX.log('mock', 'rack_add_chain ' + JSON.stringify({ track_id: String(t.id), chain_id: c.id, name: c.name }));
    }
    emitChange(t, 'add', { chain: c });
    return c;
  }

  function removeChain(t, chainId) {
    if (!t) return false;
    const r = ensure(t);
    if (r.chains.length <= 1) return false;
    const idx = r.chains.findIndex((c) => c.id === chainId);
    if (idx < 0) return false;
    const removed = r.chains[idx];
    r.chains.splice(idx, 1);
    if (HX.mcp && HX.mcp.connected && HX.mcp.call) {
      if (hasLegacyRackTools() && HX.mcp.has('rack_remove_chain')) {
        dispatchEngine('rack_remove_chain', { track_id: String(t.id), chain_id: String(chainId) });
      } else if (hasEngineRackTools() && HX.mcp.has('rack_delete')) {
        const waitedForCreate = !!(removed && removed._creatingPromise);
        const delCall = () => {
          if (removed && (removed._createFailed || (waitedForCreate && !removed.rackId))) {
            return Promise.resolve();
          }
          return HX.mcp.call('rack_delete', {
            rack_id: String((removed && removed.rackId) || chainId),
            keep_plugins: true,
            confirm: true,
          }).catch((err) => {
            if (removed && !r.chains.includes(removed) && !r.chains.some((c) => c.id === removed.id)) {
              r.chains.splice(Math.min(idx, r.chains.length), 0, removed);
            }
            HX.log && HX.log('err', 'rack_delete · ' + ((err && err.message) || err));
            if (HX.toast) HX.toast('Rack delete: ' + ((err && err.message) || err), 3600);
            emitChange(t, 'rollback', { chain: removed });
          });
        };
        if (waitedForCreate) removed._creatingPromise.then(delCall, delCall);
        else delCall();
      }
    } else if (HX.log) {
      HX.log('mock', 'rack_remove_chain ' + JSON.stringify({ track_id: String(t.id), chain_id: String(chainId) }));
    }
    emitChange(t, 'remove', { chainId });
    return true;
  }

  function setMute(t, chainId, mute) {
    const r = ensure(t);
    const c = findChain(t, chainId);
    if (!c) return null;
    c.mute = !!mute;
    if (HX.mcp && HX.mcp.connected && HX.mcp.call) {
      if (hasLegacyRackTools() && HX.mcp.has('rack_set_chain_mute')) {
        dispatchEngine('rack_set_chain_mute', { track_id: String(t.id), chain_id: c.id, mute: c.mute });
      } else if (c.busId && hasBusSendHelpers() && HX.mcp.has('track_set_mute')) {
        dispatchEngine('track_set_mute', { id: String(c.busId), value: c.mute });
      } else if (hasEngineRackTools()) {
        dispatchEngineRackSet(t, c, r);
      }
    } else if (HX.log) {
      HX.log('mock', 'rack_set_chain_mute ' + JSON.stringify({ track_id: String(t.id), chain_id: c.id, mute: c.mute }));
    }
    emitChange(t, 'mute', { chainId: c.id, mute: c.mute });
    return c;
  }

  function setSolo(t, chainId, solo) {
    const r = ensure(t);
    const c = findChain(t, chainId);
    if (!c) return null;
    c.solo = !!solo;
    if (HX.mcp && HX.mcp.connected && HX.mcp.call) {
      if (hasLegacyRackTools() && HX.mcp.has('rack_set_chain_solo')) {
        dispatchEngine('rack_set_chain_solo', { track_id: String(t.id), chain_id: c.id, solo: c.solo });
      } else if (c.busId && hasBusSendHelpers() && HX.mcp.has('track_set_solo')) {
        dispatchEngine('track_set_solo', { id: String(c.busId), value: c.solo });
      } else if (hasEngineRackTools()) {
        dispatchEngineRackSet(t, c, r);
        r.chains.forEach((ch) => {
          if (ch !== c && ch.rackId) dispatchEngineRackSet(t, ch, r);
        });
      }
    } else if (HX.log) {
      HX.log('mock', 'rack_set_chain_solo ' + JSON.stringify({ track_id: String(t.id), chain_id: c.id, solo: c.solo }));
    }
    emitChange(t, 'solo', { chainId: c.id, solo: c.solo });
    return c;
  }

  function setGainDb(t, chainId, gainDb, skipRender) {
    const r = ensure(t);
    const c = findChain(t, chainId);
    if (!c) return null;
    c.gainDb = Math.round(clamp(gainDb, GAIN_MIN, GAIN_MAX) * 10) / 10;
    if (HX.mcp && HX.mcp.connected && HX.mcp.call) {
      if (hasLegacyRackTools() && HX.mcp.has('rack_set_chain_gain')) {
        dispatchEngine('rack_set_chain_gain', { track_id: String(t.id), chain_id: c.id, gain_db: c.gainDb });
      } else if (c.busId && hasBusSendHelpers() && HX.mcp.has('track_set_send_level_db')) {
        dispatchEngine('track_set_send_level_db', { id: String(t.id), sendIndex: resolveSendIndex(t, c), db: c.gainDb });
      } else if (hasEngineRackTools()) {
        dispatchEngineRackSet(t, c, r);
      }
    } else if (HX.log) {
      HX.log('mock', 'rack_set_chain_gain ' + JSON.stringify({ track_id: String(t.id), chain_id: c.id, gain_db: c.gainDb }));
    }
    emitChange(t, 'gain', { chainId: c.id, gainDb: c.gainDb }, skipRender);
    return c;
  }

  function setPan(t, chainId, pan, skipRender) {
    const r = ensure(t);
    const c = findChain(t, chainId);
    if (!c) return null;
    c.pan = Math.round(clamp(pan, -1, 1) * 100) / 100;
    if (HX.mcp && HX.mcp.connected && HX.mcp.call) {
      if (hasLegacyRackTools() && HX.mcp.has('rack_set_chain_pan')) {
        dispatchEngine('rack_set_chain_pan', { track_id: String(t.id), chain_id: c.id, pan: c.pan });
      } else if (c.busId && hasBusSendHelpers() && HX.mcp.has('track_set_pan')) {
        dispatchEngine('track_set_pan', { id: String(c.busId), position: clamp((1 - c.pan) / 2, 0, 1) });
      } else if (hasEngineRackTools()) {
        dispatchEngineRackSet(t, c, r);
      }
    } else if (HX.log) {
      HX.log('mock', 'rack_set_chain_pan ' + JSON.stringify({ track_id: String(t.id), chain_id: c.id, pan: c.pan }));
    }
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
    if (HX.mcp && HX.mcp.connected && HX.mcp.call && HX.mcp.has && HX.mcp.has('rack_list') && !r._hydrated && !r._hydratingPromise) {
      hydrateTrack(t);
    }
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
    hasEngineRackTools,
    hasLegacyRackTools,
    hasNativeRackTools,
    hasBusSendHelpers,
    isSupported,
    defaultChains,
    ensure,
    isOpen,
    hydrateTrack,
    hydrateAll,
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
