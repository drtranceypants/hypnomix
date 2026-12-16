/* HypnoMix Studio · Parallel Audio Effect Rack Chains + 1–16 Macro Knob Bank & Variations UI.
   Wired directly to Engine 0.6.0 parallel rack MCP tools:
     rack_add_chain, rack_remove_chain, rack_set_chain (Gain dB, Pan, Mute, Solo, Chain/Key/Vel zones),
     rack_set_chain_selector (0..127), rack_save_preset, rack_load_preset,
   and Ableton-Live-12-style 1–16 Macro Knob Bank + Macro Variations + Rand:
     macro_list, macro_set, macro_map, macro_unmap, macro_variation_save, macro_variation_recall,
     macro_variation_delete, macro_variation_list, macro_randomize.
   On older (<0.6.0) engines without rack_add_chain, shows an honest "Requires Engine 0.6.0+" notice
   in the Chains UI instead of firing broken empty rack_create calls. */
(function () {
  'use strict';
  const HX = window.HX;
  const h = HX.h;

  const GAIN_MIN = -60;
  const GAIN_MAX = 12;
  const MIN_MACROS = 1;
  const MAX_MACROS = 16;
  const DEFAULT_MACROS = 8;
  const CURVE_MODES = ['linear', 'log', 'exp'];
  const ENGINE_060_RACK_NOTICE = 'Requires Engine 0.6.0+ for true parallel chains, Chain Selector, zones & presets';

  function clamp(v, lo, hi) {
    const n = Number(v);
    if (!Number.isFinite(n)) return lo;
    return Math.max(lo, Math.min(hi, n));
  }

  function clampInt(v, lo, hi) {
    return Math.round(clamp(v, lo, hi));
  }

  /* typeof NaN === 'number': an emptied min/max box (parseFloat('') → NaN) slipped through every
     `typeof x === 'number'` check below and stored/sent NaN macro ranges. */
  function finiteOr(v, d) {
    return typeof v === 'number' && Number.isFinite(v) ? v : d;
  }

  function hasTool(name) {
    return !!(HX.mcp && HX.mcp.connected && HX.mcp.has && HX.mcp.has(name));
  }

  function hasEngineRackTools() {
    return !!(HX.mcp && HX.mcp.connected && HX.mcp.has && (
      HX.mcp.has('rack_create') ||
      HX.mcp.has('rack_list') ||
      HX.mcp.has('rack_set') ||
      HX.mcp.has('rack_delete')
    ));
  }

  function hasParallelRackTools() {
    return !!(HX.mcp && HX.mcp.connected && HX.mcp.has && HX.mcp.has('rack_add_chain'));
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

  function hasMacroTools() {
    return !!(HX.mcp && HX.mcp.connected && HX.mcp.has && HX.mcp.has('macro_list') && HX.mcp.has('macro_set'));
  }

  function hasMacroVariationTools() {
    return !!(HX.mcp && HX.mcp.connected && HX.mcp.has && (
      HX.mcp.has('macro_variation_save') || HX.mcp.has('macro_variation_recall')
    ));
  }

  function isSupported(t) {
    if (!t) return false;
    if (!HX.mcp || !HX.mcp.connected) return true; // Demo mode
    return hasNativeRackTools() || hasBusSendHelpers();
  }

  function makeChain(spec) {
    const s = spec || {};
    const chainLo = clampInt(s.chainLo != null ? s.chainLo : (s.chain_lo != null ? s.chain_lo : 0), 0, 127);
    const chainHi = clampInt(s.chainHi != null ? s.chainHi : (s.chain_hi != null ? s.chain_hi : 127), chainLo, 127);
    const keyLo = clampInt(s.keyLo != null ? s.keyLo : (s.key_lo != null ? s.key_lo : 0), 0, 127);
    const keyHi = clampInt(s.keyHi != null ? s.keyHi : (s.key_hi != null ? s.key_hi : 127), keyLo, 127);
    const velLo = clampInt(s.velLo != null ? s.velLo : (s.vel_lo != null ? s.vel_lo : 0), 0, 127);
    const velHi = clampInt(s.velHi != null ? s.velHi : (s.vel_hi != null ? s.vel_hi : 127), velLo, 127);
    return {
      id: String(s.id || 'chain_1'),
      rackId: s.rackId != null ? String(s.rackId) : null,
      name: String(s.name || 'Chain'),
      mute: !!s.mute,
      solo: !!s.solo,
      gainDb: Math.round(clamp(s.gainDb != null ? s.gainDb : 0, GAIN_MIN, GAIN_MAX) * 10) / 10,
      pan: Math.round(clamp(s.pan != null ? s.pan : 0, -1, 1) * 100) / 100,
      busId: s.busId != null ? String(s.busId) : null,
      pluginIndices: Array.isArray(s.pluginIndices) ? s.pluginIndices.slice() : [],
      collapsed: !!s.collapsed,
      chainLo,
      chainHi,
      chainFadeLo: clampInt(s.chainFadeLo != null ? s.chainFadeLo : (s.fadeLo != null ? s.fadeLo : (s.fade_lo != null ? s.fade_lo : (s.chain_fade_lo != null ? s.chain_fade_lo : 0))), 0, 127),
      chainFadeHi: clampInt(s.chainFadeHi != null ? s.chainFadeHi : (s.fadeHi != null ? s.fadeHi : (s.fade_hi != null ? s.fade_hi : (s.chain_fade_hi != null ? s.chain_fade_hi : 0))), 0, 127),
      keyLo,
      keyHi,
      velLo,
      velHi,
    };
  }

  function defaultChains() {
    return [
      makeChain({ id: 'dry', name: 'Dry', gainDb: 0, pan: 0 }),
      makeChain({ id: 'wet', name: 'Wet', gainDb: -6, pan: 0 }),
    ];
  }

  function ensure(t) {
    if (!t) return null;
    if (!t.rack || !Array.isArray(t.rack.chains) || !t.rack.chains.length) {
      t.rack = {
        open: !!(t.rack && t.rack.open),
        rackId: (t.rack && t.rack.rackId) || null,
        chains: defaultChains(),
        chainSelector: t.rack && typeof t.rack.chainSelector === 'number' ? clampInt(t.rack.chainSelector, 0, 127) : 0,
        zoneView: (t.rack && t.rack.zoneView) || 'none',
        presets: (t.rack && Array.isArray(t.rack.presets)) ? t.rack.presets.slice() : [],
        presetSnapshots: (t.rack && t.rack.presetSnapshots) || Object.create(null),
        presetPaths: (t.rack && t.rack.presetPaths) || Object.create(null),
      };
    } else {
      if (t.rack.rackId === undefined) t.rack.rackId = null;
      if (typeof t.rack.chainSelector !== 'number') t.rack.chainSelector = 0;
      if (!t.rack.zoneView) t.rack.zoneView = 'none';
      if (!Array.isArray(t.rack.presets)) t.rack.presets = [];
      if (!t.rack.presetSnapshots) t.rack.presetSnapshots = Object.create(null);
      if (!t.rack.presetPaths) t.rack.presetPaths = Object.create(null);
      t.rack.chains.forEach((c) => {
        if (typeof c.chainLo !== 'number') c.chainLo = 0;
        if (typeof c.chainHi !== 'number') c.chainHi = 127;
        if (typeof c.chainFadeLo !== 'number') c.chainFadeLo = 0;
        if (typeof c.chainFadeHi !== 'number') c.chainFadeHi = 0;
        if (typeof c.keyLo !== 'number') c.keyLo = 0;
        if (typeof c.keyHi !== 'number') c.keyHi = 127;
        if (typeof c.velLo !== 'number') c.velLo = 0;
        if (typeof c.velHi !== 'number') c.velHi = 127;
      });
    }
    return t.rack;
  }

  function resolveRackId(t, r, c) {
    if (c && c.rackId) return String(c.rackId);
    if (r && r.rackId) return String(r.rackId);
    if (r && Array.isArray(r.chains)) {
      const hit = r.chains.find((x) => x && x.rackId);
      if (hit && hit.rackId) return String(hit.rackId);
    }
    return 'rack_' + String((t && t.id) || 'track');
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

  function chainFromEngineRack(rk, idx, parentRackId) {
    const chainId = rk && rk.chainId != null ? String(rk.chainId)
      : (rk && rk.chain_id != null ? String(rk.chain_id)
        : (rk && rk.rackId != null ? String(rk.rackId)
          : (rk && rk.rack_id != null ? String(rk.rack_id)
            : (rk && rk.id != null ? String(rk.id) : ('rack_' + idx)))));
    const rackId = parentRackId != null ? String(parentRackId)
      : (rk && rk.rackId != null ? String(rk.rackId)
        : (rk && rk.rack_id != null ? String(rk.rack_id) : chainId));
    const enabled = rk && rk.enabled !== undefined ? !!rk.enabled
      : (rk && rk.mute !== undefined ? !rk.mute : !(rk && rk.muted));
    const gainDb = rk && typeof rk.gain_db === 'number' ? rk.gain_db
      : (rk && typeof rk.gainDb === 'number' ? rk.gainDb : 0);
    const pan = rk && typeof rk.pan === 'number' ? rk.pan : 0;
    const busId = rk && rk.bus_id != null ? String(rk.bus_id)
      : (rk && rk.busId != null ? String(rk.busId) : null);
    const pluginIndices = rk && Array.isArray(rk.plugin_indices) ? rk.plugin_indices.slice()
      : (rk && Array.isArray(rk.pluginIndices) ? rk.pluginIndices.slice()
        : (rk && Array.isArray(rk.memberPluginIndices) ? rk.memberPluginIndices.slice() : []));
    return makeChain({
      id: chainId,
      rackId,
      name: String((rk && rk.name) || ('Rack ' + (idx + 1))),
      mute: !enabled,
      solo: !!(rk && rk.solo),
      gainDb,
      pan,
      busId,
      pluginIndices,
      collapsed: !!(rk && rk.collapsed),
      chainLo: rk && (rk.chainLo != null ? rk.chainLo : rk.chain_lo),
      chainHi: rk && (rk.chainHi != null ? rk.chainHi : rk.chain_hi),
      chainFadeLo: rk && (rk.fadeLo != null ? rk.fadeLo : (rk.fade_lo != null ? rk.fade_lo : rk.chain_fade_lo)),
      chainFadeHi: rk && (rk.fadeHi != null ? rk.fadeHi : (rk.fade_hi != null ? rk.fade_hi : rk.chain_fade_hi)),
      keyLo: rk && (rk.keyLo != null ? rk.keyLo : rk.key_lo),
      keyHi: rk && (rk.keyHi != null ? rk.keyHi : rk.key_hi),
      velLo: rk && (rk.velLo != null ? rk.velLo : rk.vel_lo),
      velHi: rk && (rk.velHi != null ? rk.velHi : rk.vel_hi),
    });
  }

  function applyHydratedItems(r, items, res) {
    const parallelRack = items.find((rk) => rk && rk.parallel && Array.isArray(rk.chains));
    if (parallelRack) {
      const pid = String(parallelRack.rackId != null ? parallelRack.rackId : (parallelRack.rack_id != null ? parallelRack.rack_id : parallelRack.id));
      r.rackId = pid;
      if (typeof parallelRack.chainSelector === 'number') r.chainSelector = clampInt(parallelRack.chainSelector, 0, 127);
      else if (typeof parallelRack.chain_selector === 'number') r.chainSelector = clampInt(parallelRack.chain_selector, 0, 127);
      if (parallelRack.chains.length) {
        r.chains = parallelRack.chains.map((ch, i) => chainFromEngineRack(ch, i, pid));
      }
      return;
    }
    if (res && typeof res.chainSelector === 'number') {
      r.chainSelector = clampInt(res.chainSelector, 0, 127);
    } else if (res && typeof res.chain_selector === 'number') {
      r.chainSelector = clampInt(res.chain_selector, 0, 127);
    }
    if (items.length) {
      const firstRid = items[0] && (items[0].rackId != null ? items[0].rackId : items[0].rack_id);
      if (firstRid != null) r.rackId = String(firstRid);
      r.chains = items.map((rk, i) => chainFromEngineRack(rk, i));
    }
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
        if (items.length || (res && (typeof res.chain_selector === 'number' || typeof res.chainSelector === 'number'))) {
          applyHydratedItems(r, items, res);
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
            applyHydratedItems(r, mine, null);
            changed = true;
          } else if (t.rack) {
            t.rack._hydrated = true;
          }
        });
        if (changed && HX.renderDevices) HX.renderDevices();
      })
      .catch(() => {});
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

  function dispatchChainUpdate(t, c, r, fields, legacyTool, legacyArgs, busFallback) {
    if (HX.mcp && HX.mcp.connected && HX.mcp.call) {
      if (HX.mcp.has && HX.mcp.has('rack_set_chain')) {
        const sendSet = () => {
          const payload = Object.assign({
            rack_id: resolveRackId(t, r, c),
            chain_id: String(c.id),
          }, fields);
          return dispatchEngine('rack_set_chain', payload);
        };
        if (c._creatingPromise) return c._creatingPromise.then(sendSet, sendSet);
        return sendSet();
      }
      if (legacyTool && hasLegacyRackTools() && HX.mcp.has(legacyTool)) {
        return dispatchEngine(legacyTool, legacyArgs);
      }
      if (busFallback && c.busId && hasBusSendHelpers() && HX.mcp.has(busFallback.tool)) {
        return dispatchEngine(busFallback.tool, busFallback.args);
      }
      if (hasEngineRackTools()) {
        return dispatchEngineRackSet(t, c, r);
      }
      return Promise.resolve();
    }
    if (HX.log) HX.log('mock', (legacyTool || 'rack_set_chain') + ' ' + JSON.stringify(legacyArgs || Object.assign({ rack_id: resolveRackId(t, r, c), chain_id: c.id }, fields)));
    return Promise.resolve();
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
    /* Guard UI clicks on connected <0.6.0 engines lacking rack_add_chain: never fire broken empty rack_create */
    if (opts && opts.fromUi && HX.mcp && HX.mcp.connected && !hasParallelRackTools()) {
      if (HX.toast) HX.toast(ENGINE_060_RACK_NOTICE, 3600);
      return null;
    }
    const idx = r.chains.length + 1;
    const label = (name && String(name).trim()) || ('Chain ' + idx);
    let id = 'chain_' + idx;
    while (r.chains.some((c) => c.id === id)) id += '_x';
    const pluginIndices = (opts && Array.isArray(opts.pluginIndices)) ? opts.pluginIndices.slice() : [];
    const c = makeChain({ id, rackId: null, name: label, mute: false, solo: false, gainDb: 0, pan: 0, busId: null, pluginIndices });
    r.chains.push(c);
    if (HX.mcp && HX.mcp.connected && HX.mcp.call) {
      if (hasParallelRackTools()) {
        const sendAddChain = (rid) => HX.mcp.call('rack_add_chain', {
          rack_id: String(rid),
          name: c.name,
          gain_db: c.gainDb,
          pan: c.pan,
        }, { quiet: true });
        const startPromise = (!r.rackId && HX.mcp.has && HX.mcp.has('rack_create'))
          ? HX.mcp.call('rack_create', {
            track_id: String(t.id),
            name: (t.name || 'Track') + ' Rack',
            parallel: true,
          }, { quiet: true }).then((res) => {
            const rid = res && (res.rackId != null ? res.rackId : (res.rack_id != null ? res.rack_id : res.id));
            if (rid != null) r.rackId = String(rid);
            return sendAddChain(resolveRackId(t, r, c));
          }).catch(() => sendAddChain(resolveRackId(t, r, c)))
          : sendAddChain(resolveRackId(t, r, c));
        const cp = startPromise.then((res) => {
          const cid = res && (res.chainId != null ? res.chainId : (res.chain_id != null ? res.chain_id : (res.id != null ? res.id : null)));
          const rid = res && (res.rackId != null ? res.rackId : (res.rack_id != null ? res.rack_id : null));
          const bid = res && (res.busId != null ? res.busId : (res.bus_id != null ? res.bus_id : null));
          if (cid != null) c.id = String(cid);
          else if (res && Array.isArray(res.chains) && res.chains.length) {
            const last = res.chains[res.chains.length - 1];
            if (last && (last.chainId || last.chain_id)) c.id = String(last.chainId || last.chain_id);
            if (last && (last.busId || last.bus_id)) c.busId = String(last.busId || last.bus_id);
          }
          if (rid != null) { c.rackId = String(rid); r.rackId = String(rid); }
          if (bid != null) c.busId = String(bid);
        }).catch((err) => {
          HX.log && HX.log('err', 'rack_add_chain · ' + ((err && err.message) || err));
        }).finally(() => {
          c._creatingPromise = null;
        });
        c._creatingPromise = cp;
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
      if (HX.mcp.has && HX.mcp.has('rack_remove_chain')) {
        const sendRemove = () => dispatchEngine('rack_remove_chain', {
          rack_id: resolveRackId(t, r, removed),
          chain_id: String((removed && removed.id) || chainId),
        });
        if (removed && removed._creatingPromise) removed._creatingPromise.then(sendRemove, sendRemove);
        else sendRemove();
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
    dispatchChainUpdate(
      t, c, r,
      { mute: c.mute },
      'rack_set_chain_mute',
      { track_id: String(t.id), chain_id: c.id, mute: c.mute },
      { tool: 'track_set_mute', args: { id: String(c.busId || ''), value: c.mute } }
    );
    emitChange(t, 'mute', { chainId: c.id, mute: c.mute });
    return c;
  }

  function setSolo(t, chainId, solo) {
    const r = ensure(t);
    const c = findChain(t, chainId);
    if (!c) return null;
    c.solo = !!solo;
    if (HX.mcp && HX.mcp.connected && HX.mcp.call && !hasLegacyRackTools() && !c.busId && hasEngineRackTools()) {
      dispatchEngineRackSet(t, c, r);
      r.chains.forEach((ch) => {
        if (ch !== c && ch.rackId) dispatchEngineRackSet(t, ch, r);
      });
    } else {
      dispatchChainUpdate(
        t, c, r,
        { solo: c.solo },
        'rack_set_chain_solo',
        { track_id: String(t.id), chain_id: c.id, solo: c.solo },
        { tool: 'track_set_solo', args: { id: String(c.busId || ''), value: c.solo } }
      );
    }
    emitChange(t, 'solo', { chainId: c.id, solo: c.solo });
    return c;
  }

  function setGainDb(t, chainId, gainDb, skipRender) {
    const r = ensure(t);
    const c = findChain(t, chainId);
    if (!c) return null;
    c.gainDb = Math.round(clamp(gainDb, GAIN_MIN, GAIN_MAX) * 10) / 10;
    dispatchChainUpdate(
      t, c, r,
      { gain_db: c.gainDb },
      'rack_set_chain_gain',
      { track_id: String(t.id), chain_id: c.id, gain_db: c.gainDb },
      { tool: 'track_set_send_level_db', args: { id: String(t.id), sendIndex: resolveSendIndex(t, c), db: c.gainDb } }
    );
    emitChange(t, 'gain', { chainId: c.id, gainDb: c.gainDb }, skipRender);
    return c;
  }

  function setPan(t, chainId, pan, skipRender) {
    const r = ensure(t);
    const c = findChain(t, chainId);
    if (!c) return null;
    c.pan = Math.round(clamp(pan, -1, 1) * 100) / 100;
    dispatchChainUpdate(
      t, c, r,
      { pan: c.pan },
      'rack_set_chain_pan',
      { track_id: String(t.id), chain_id: c.id, pan: c.pan },
      { tool: 'track_set_pan', args: { id: String(c.busId || ''), position: clamp((1 - c.pan) / 2, 0, 1) } }
    );
    emitChange(t, 'pan', { chainId: c.id, pan: c.pan }, skipRender);
    return c;
  }

  function setChainZone(t, chainId, patch, skipRender) {
    const r = ensure(t);
    const c = findChain(t, chainId);
    if (!c || !patch) return null;
    /* An emptied Lo/Hi box sends parseInt('') = NaN: clamp() turned that into the lower bound, so clearing
       "Hi" silently collapsed the zone to a single value. Ignore non-numeric edits instead. */
    patch = Object.assign({}, patch);
    Object.keys(patch).forEach((key) => { if (patch[key] != null && !Number.isFinite(Number(patch[key]))) delete patch[key]; });
    const fields = {};
    if (patch.chainLo != null) { c.chainLo = clampInt(patch.chainLo, 0, 127); if (c.chainHi < c.chainLo) c.chainHi = c.chainLo; fields.chain_lo = c.chainLo; fields.chain_hi = c.chainHi; }
    if (patch.chainHi != null) { c.chainHi = clampInt(patch.chainHi, c.chainLo, 127); fields.chain_lo = c.chainLo; fields.chain_hi = c.chainHi; }
    if (patch.chainFadeLo != null) { c.chainFadeLo = clampInt(patch.chainFadeLo, 0, 127); fields.fade_lo = c.chainFadeLo; }
    if (patch.chainFadeHi != null) { c.chainFadeHi = clampInt(patch.chainFadeHi, 0, 127); fields.fade_hi = c.chainFadeHi; }
    if (patch.keyLo != null) { c.keyLo = clampInt(patch.keyLo, 0, 127); if (c.keyHi < c.keyLo) c.keyHi = c.keyLo; fields.key_lo = c.keyLo; fields.key_hi = c.keyHi; }
    if (patch.keyHi != null) { c.keyHi = clampInt(patch.keyHi, c.keyLo, 127); fields.key_lo = c.keyLo; fields.key_hi = c.keyHi; }
    if (patch.velLo != null) { c.velLo = clampInt(patch.velLo, 0, 127); if (c.velHi < c.velLo) c.velHi = c.velLo; fields.vel_lo = c.velLo; fields.vel_hi = c.velHi; }
    if (patch.velHi != null) { c.velHi = clampInt(patch.velHi, c.velLo, 127); fields.vel_lo = c.velLo; fields.vel_hi = c.velHi; }
    if (Object.keys(fields).length) {
      dispatchChainUpdate(t, c, r, fields, null, null, null);
      emitChange(t, 'zone', Object.assign({ chainId: c.id }, fields), skipRender);
    }
    return c;
  }

  function setChainSelector(t, value, skipRender) {
    if (!t) return 0;
    const r = ensure(t);
    const v = clampInt(value, 0, 127);
    r.chainSelector = v;
    const args = { rack_id: resolveRackId(t, r, null), selector: v };
    if (HX.mcp && HX.mcp.connected && HX.mcp.call) {
      if (HX.mcp.has && HX.mcp.has('rack_set_chain_selector')) {
        dispatchEngine('rack_set_chain_selector', args);
      }
    } else if (HX.log) {
      HX.log('mock', 'rack_set_chain_selector ' + JSON.stringify(args));
    }
    emitChange(t, 'chain-selector', { value: v }, skipRender);
    return v;
  }

  function chainSelectorWeight(c, sel) {
    if (!c) return 0;
    const v = clampInt(sel != null ? sel : 0, 0, 127);
    const lo = clampInt(c.chainLo != null ? c.chainLo : 0, 0, 127);
    const hi = clampInt(c.chainHi != null ? c.chainHi : 127, lo, 127);
    const fLo = clampInt(c.chainFadeLo || 0, 0, 127);
    const fHi = clampInt(c.chainFadeHi || 0, 0, 127);
    if (v < lo || v > hi) return 0;
    let w = 1;
    if (fLo > 0 && v < lo + fLo) w = Math.min(w, (v - lo + 1) / (fLo + 1));
    if (fHi > 0 && v > hi - fHi) w = Math.min(w, (hi - v + 1) / (fHi + 1));
    return clamp(w, 0, 1);
  }

  function savePreset(t, name, path) {
    if (!t) return Promise.resolve(null);
    const r = ensure(t);
    const label = String(name || '').trim() || ('Rack Preset ' + (r.presets.length + 1));
    if (!r.presets.includes(label)) r.presets.push(label);
    r.presetSnapshots[label] = {
      chainSelector: r.chainSelector,
      chains: r.chains.map((c) => makeChain(c)),
    };
    const saveArgs = { rack_id: resolveRackId(t, r, null), name: label };
    if (path && String(path).trim()) saveArgs.path = String(path).trim();
    if (HX.mcp && HX.mcp.connected && HX.mcp.call) {
      if (HX.mcp.has && HX.mcp.has('rack_save_preset')) {
        return HX.mcp.call('rack_save_preset', saveArgs).then((res) => {
          if (res && res.path) r.presetPaths[label] = String(res.path);
          if (HX.toast) HX.toast('Saved rack preset "' + label + '"', 2200);
          emitChange(t, 'preset-save', { name: label, path: (res && res.path) || saveArgs.path || null });
          return res || { ok: true, name: label };
        }).catch((err) => {
          HX.log && HX.log('err', 'rack_save_preset · ' + ((err && err.message) || err));
          if (HX.toast) HX.toast('Rack preset save failed: ' + ((err && err.message) || err), 3200);
          return null;
        });
      }
      if (HX.toast) HX.toast(ENGINE_060_RACK_NOTICE, 3200);
      return Promise.resolve(null);
    }
    if (HX.log) HX.log('mock', 'rack_save_preset ' + JSON.stringify(saveArgs));
    if (HX.toast) HX.toast('Saved rack preset "' + label + '"', 2000);
    emitChange(t, 'preset-save', { name: label });
    return Promise.resolve({ ok: true, name: label });
  }

  function loadPreset(t, nameOrPath) {
    if (!t) return Promise.resolve(null);
    const r = ensure(t);
    const label = String(nameOrPath || '').trim();
    if (!label) return Promise.resolve(null);
    const presetPath = (r.presetPaths && r.presetPaths[label]) || label;
    const loadArgs = { track_id: String(t.id), path: presetPath };
    if (HX.mcp && HX.mcp.connected && HX.mcp.call) {
      if (HX.mcp.has && HX.mcp.has('rack_load_preset')) {
        return HX.mcp.call('rack_load_preset', loadArgs).then((res) => {
          r._hydrated = false;
          return hydrateTrack(t).then(() => {
            if (HX.toast) HX.toast('Loaded rack preset "' + label + '"', 2200);
            emitChange(t, 'preset-load', { name: label, path: presetPath });
            return res || { ok: true, name: label, path: presetPath };
          });
        }).catch((err) => {
          HX.log && HX.log('err', 'rack_load_preset · ' + ((err && err.message) || err));
          if (HX.toast) HX.toast('Rack preset load failed: ' + ((err && err.message) || err), 3200);
          return null;
        });
      }
      if (HX.toast) HX.toast(ENGINE_060_RACK_NOTICE, 3200);
      return Promise.resolve(null);
    }
    const snap = r.presetSnapshots[label];
    if (snap) {
      r.chainSelector = snap.chainSelector;
      r.chains = snap.chains.map((c) => makeChain(c));
    }
    if (HX.log) HX.log('mock', 'rack_load_preset ' + JSON.stringify(loadArgs));
    emitChange(t, 'preset-load', { name: label, path: presetPath });
    return Promise.resolve({ ok: true, name: label, path: presetPath });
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

  /* ═══════════════════════════════════════════════════════════════════════════
     Ableton-Live-12-style 1–16 Macro Knob Bank + Macro Variations + Rand
     ═══════════════════════════════════════════════════════════════════════════ */
  let _varSeq = 0;

  function ensureMacros(t) {
    if (!t) return null;
    if (!t.macros || !Array.isArray(t.macros.knobs) || t.macros.knobs.length !== MAX_MACROS) {
      const prev = t.macros || {};
      const knobs = [];
      for (let i = 0; i < MAX_MACROS; i++) {
        const old = Array.isArray(prev.knobs) && prev.knobs[i] ? prev.knobs[i] : null;
        knobs.push({
          index: i,
          name: (old && old.name) || ('Macro ' + (i + 1)),
          value: old && typeof old.value === 'number' ? clamp(old.value, 0, 1) : 0.5,
          mappings: old && Array.isArray(old.mappings) ? old.mappings.slice() : [],
        });
      }
      t.macros = {
        open: !!prev.open,
        visibleCount: clampInt(prev.visibleCount != null ? prev.visibleCount : DEFAULT_MACROS, MIN_MACROS, MAX_MACROS),
        selected: clampInt(prev.selected || 0, 0, MAX_MACROS - 1),
        mappingMode: !!prev.mappingMode,
        knobs,
        variations: Array.isArray(prev.variations) ? prev.variations.slice() : [],
        activeVariation: prev.activeVariation || null,
        _hydrated: !!prev._hydrated,
      };
    }
    return t.macros;
  }

  function evalMacroCurve(norm, minVal, maxVal, curve) {
    const u = clamp(norm, 0, 1);
    let shaped = u;
    if (curve === 'log') shaped = Math.pow(u, 0.5);
    else if (curve === 'exp') shaped = u * u;
    return minVal + (maxVal - minVal) * shaped;
  }

  function applyLocalMacroMappings(t, knob) {
    if (!t || !knob || !Array.isArray(knob.mappings) || !knob.mappings.length) return;
    if (HX.mcp && HX.mcp.connected) return; /* Engine applies real-time mapping on audio thread */
    const devs = t.devices || [];
    knob.mappings.forEach((m) => {
      const dev = devs.find((d, idx) => (d.real ? d.index === m.pluginIndex : idx === m.pluginIndex)) || devs[m.pluginIndex];
      const par = dev && dev.params && dev.params[m.parameterIndex];
      if (!par) return;
      const lo = finiteOr(m.min, finiteOr(par.min, 0));
      const hi = finiteOr(m.max, finiteOr(par.max, 1));
      const v = evalMacroCurve(knob.value, m.invert ? hi : lo, m.invert ? lo : hi, m.curve || 'linear');
      const pMin = finiteOr(par.min, lo), pMax = finiteOr(par.max, hi);
      par.v = clamp(v, Math.min(pMin, pMax), Math.max(pMin, pMax));
    });
  }

  function emitMacroChange(t, action, detail, skipRender) {
    if (HX.emit) HX.emit('macro-change', Object.assign({ trackId: t.id, action }, detail || {}));
    if (!skipRender && HX.renderDevices) HX.renderDevices();
  }

  function hydrateMacros(t) {
    if (!t || !HX.mcp || !HX.mcp.connected || !HX.mcp.call) return Promise.resolve(ensureMacros(t));
    const m = ensureMacros(t);
    if (m._hydratingPromise) return m._hydratingPromise;
    const jobs = [];
    if (HX.mcp.has && HX.mcp.has('macro_list')) {
      jobs.push(HX.mcp.call('macro_list', { track_id: String(t.id) }, { quiet: true }).then((res) => {
        const list = Array.isArray(res) ? res : (res && (res.macros || res.items)) || [];
        if (Array.isArray(list)) {
          list.forEach((item, i) => {
            if (!item || typeof item !== 'object') return;
            const rawIdx = typeof item.macro_index === 'number' ? item.macro_index
              : (typeof item.index === 'number' ? item.index : i);
            const idx = Math.floor(rawIdx);
            if (!Number.isFinite(idx) || idx < 0 || idx >= MAX_MACROS) return;
            const k = m.knobs[idx];
            if (!k) return;
            if (item.name) k.name = String(item.name);
            if (typeof item.value === 'number') k.value = clamp(item.value, 0, 1);
            if (Array.isArray(item.mappings)) {
              k.mappings = item.mappings.filter((mp) => mp && typeof mp === 'object').map((mp) => ({
                mappingId: String(mp.mapping_id || mp.id || ('map_' + idx + '_' + mp.plugin_index + '_' + mp.parameter_index)),
                pluginIndex: Number(mp.plugin_index != null ? mp.plugin_index : mp.pluginIndex) || 0,
                parameterIndex: Number(mp.parameter_index != null ? mp.parameter_index : mp.parameterIndex) || 0,
                label: mp.label || mp.parameter_name || ('Dev ' + (mp.plugin_index != null ? mp.plugin_index : 0) + ' · P' + (mp.parameter_index != null ? mp.parameter_index : 0)),
                /* the engine stores an inverted range as min > max; locally min ≤ max + invert (as mapMacro does),
                   otherwise applyLocalMacroMappings flips it a second time and the knob runs the wrong way */
                min: Math.min(finiteOr(mp.min, 0), finiteOr(mp.max, 1)),
                max: Math.max(finiteOr(mp.min, 0), finiteOr(mp.max, 1)),
                curve: CURVE_MODES.includes(mp.curve) ? mp.curve : 'linear',
                invert: finiteOr(mp.min, 0) > finiteOr(mp.max, 1),
              }));
            }
          });
          if (list.length > m.visibleCount && list.length <= MAX_MACROS) {
            /* Keep user count unless engine explicitly reports visible_count */
          }
          if (res && typeof res.visible_count === 'number') {
            m.visibleCount = clampInt(res.visible_count, MIN_MACROS, MAX_MACROS);
          }
        }
      }).catch(() => {}));
    }
    if (HX.mcp.has && HX.mcp.has('macro_variation_list')) {
      jobs.push(HX.mcp.call('macro_variation_list', { track_id: String(t.id) }, { quiet: true }).then((res) => {
        const list = Array.isArray(res) ? res : (res && (res.variations || res.items)) || [];
        if (Array.isArray(list)) {
          m.variations = list.map((v, idx) => ({
            id: String(v.variation_id || v.id || ('var_' + idx)),
            name: String(v.name || ('Variation ' + (idx + 1))),
            values: Array.isArray(v.values) ? v.values.slice(0, MAX_MACROS) : m.knobs.map((k) => k.value),
          }));
        }
      }).catch(() => {}));
    }
    const p = Promise.all(jobs).then(() => {
      m._hydrated = true;
      emitMacroChange(t, 'hydrate', {}, false);
      return m;
    }).finally(() => {
      if (m._hydratingPromise === p) m._hydratingPromise = null;
    });
    m._hydratingPromise = p;
    return p;
  }

  function setMacroCount(t, count) {
    const m = ensureMacros(t);
    if (!m) return DEFAULT_MACROS;
    m.visibleCount = clampInt(count, MIN_MACROS, MAX_MACROS);
    if (m.selected >= m.visibleCount) m.selected = m.visibleCount - 1;
    emitMacroChange(t, 'count', { visibleCount: m.visibleCount });
    return m.visibleCount;
  }

  function toggleMacrosOpen(t) {
    const m = ensureMacros(t);
    if (!m) return false;
    m.open = !m.open;
    emitMacroChange(t, 'toggle', { open: m.open });
    return m.open;
  }

  function setMacroValue(t, index, value, skipRender) {
    const m = ensureMacros(t);
    if (!m) return null;
    const idx = clampInt(index, 0, MAX_MACROS - 1);
    const k = m.knobs[idx];
    k.value = Math.round(clamp(value, 0, 1) * 1000) / 1000;
    applyLocalMacroMappings(t, k);
    const args = { track_id: String(t.id), macro_index: idx, value: k.value };
    if (HX.mcp && HX.mcp.connected && HX.mcp.call) {
      if (HX.mcp.has && HX.mcp.has('macro_set')) {
        dispatchEngine('macro_set', args);
      }
    } else if (HX.log) {
      HX.log('mock', 'macro_set ' + JSON.stringify(args));
    }
    emitMacroChange(t, 'set', { macroIndex: idx, value: k.value }, skipRender);
    return k;
  }

  function renameMacro(t, index, name) {
    const m = ensureMacros(t);
    if (!m) return null;
    const idx = clampInt(index, 0, MAX_MACROS - 1);
    const k = m.knobs[idx];
    const clean = String(name || '').trim() || ('Macro ' + (idx + 1));
    k.name = clean;
    const args = { track_id: String(t.id), macro_index: idx, name: clean };
    if (HX.mcp && HX.mcp.connected && HX.mcp.call) {
      if (HX.mcp.has && HX.mcp.has('macro_set')) dispatchEngine('macro_set', args);
    } else if (HX.log) {
      HX.log('mock', 'macro_set ' + JSON.stringify(args));
    }
    emitMacroChange(t, 'rename', { macroIndex: idx, name: clean });
    return k;
  }

  function mapMacro(t, index, spec) {
    const m = ensureMacros(t);
    if (!m || !spec) return Promise.resolve(null);
    const idx = clampInt(index, 0, MAX_MACROS - 1);
    const k = m.knobs[idx];
    if (!k) return Promise.resolve(null);
    const pluginIndex = Math.max(0, Math.round(Number(spec.pluginIndex != null ? spec.pluginIndex : spec.plugin_index) || 0));
    const parameterIndex = Math.max(0, Math.round(Number(spec.parameterIndex != null ? spec.parameterIndex : spec.parameter_index) || 0));
    const invert = !!spec.invert;
    const rawMin = finiteOr(spec.min, 0);
    const rawMax = finiteOr(spec.max, 1);
    const sendMin = invert ? Math.max(rawMin, rawMax) : Math.min(rawMin, rawMax);
    const sendMax = invert ? Math.min(rawMin, rawMax) : Math.max(rawMin, rawMax);
    const curve = CURVE_MODES.includes(spec.curve) ? spec.curve : 'linear';
    const mappingId = String(spec.mappingId || ('map_' + idx + '_' + pluginIndex + '_' + parameterIndex + '_' + (++_varSeq)));
    const entry = {
      mappingId,
      pluginIndex,
      parameterIndex,
      label: spec.label || ('Device ' + (pluginIndex + 1) + ' · Param ' + (parameterIndex + 1)),
      min: Math.min(rawMin, rawMax),
      max: Math.max(rawMin, rawMax),
      curve,
      invert,
    };
    k.mappings = k.mappings.filter((x) => !(x.pluginIndex === pluginIndex && x.parameterIndex === parameterIndex));
    k.mappings.push(entry);
    applyLocalMacroMappings(t, k);

    const args = {
      track_id: String(t.id),
      macro_index: idx,
      plugin_index: pluginIndex,
      parameter_index: parameterIndex,
      min: sendMin,
      max: sendMax,
      curve,
    };
    if (HX.mcp && HX.mcp.connected && HX.mcp.call) {
      if (HX.mcp.has && HX.mcp.has('macro_map')) {
        return HX.mcp.call('macro_map', args, { quiet: true }).then((res) => {
          if (res && (res.mapping_id || res.id)) entry.mappingId = String(res.mapping_id || res.id);
          emitMacroChange(t, 'map', { macroIndex: idx, mapping: entry });
          return entry;
        }).catch((err) => {
          HX.log && HX.log('err', 'macro_map · ' + ((err && err.message) || err));
          if (HX.toast) HX.toast('Macro map: ' + ((err && err.message) || err), 3000);
          return null;
        });
      }
      return Promise.resolve(entry);
    }
    if (HX.log) HX.log('mock', 'macro_map ' + JSON.stringify(args));
    emitMacroChange(t, 'map', { macroIndex: idx, mapping: entry });
    return Promise.resolve(entry);
  }

  function unmapMacro(t, index, mappingId) {
    const m = ensureMacros(t);
    if (!m) return Promise.resolve(false);
    const idx = clampInt(index, 0, MAX_MACROS - 1);
    const k = m.knobs[idx];
    const before = k.mappings.length;
    k.mappings = k.mappings.filter((x) => x.mappingId !== String(mappingId));
    if (k.mappings.length === before) return Promise.resolve(false);
    const args = { track_id: String(t.id), macro_index: idx, mapping_id: String(mappingId) };
    if (HX.mcp && HX.mcp.connected && HX.mcp.call) {
      if (HX.mcp.has && HX.mcp.has('macro_unmap')) {
        return HX.mcp.call('macro_unmap', args, { quiet: true }).then(() => {
          emitMacroChange(t, 'unmap', { macroIndex: idx, mappingId: String(mappingId) });
          return true;
        }).catch((err) => {
          HX.log && HX.log('err', 'macro_unmap · ' + ((err && err.message) || err));
          return false;
        });
      }
    } else if (HX.log) {
      HX.log('mock', 'macro_unmap ' + JSON.stringify(args));
    }
    emitMacroChange(t, 'unmap', { macroIndex: idx, mappingId: String(mappingId) });
    return Promise.resolve(true);
  }

  function saveVariation(t, name, overwriteId) {
    const m = ensureMacros(t);
    if (!m) return Promise.resolve(null);
    const values = m.knobs.map((k) => k.value);
    let existing = overwriteId ? m.variations.find((v) => v.id === String(overwriteId)) : null;
    const label = String(name || '').trim() || (existing ? existing.name : ('Variation ' + (m.variations.length + 1)));
    let vObj;
    if (existing) {
      existing.name = label;
      existing.values = values;
      vObj = existing;
    } else {
      vObj = { id: 'var_' + (++_varSeq), name: label, values };
      m.variations.push(vObj);
    }
    m.activeVariation = vObj.id;
    const args = { track_id: String(t.id), name: vObj.name };
    if (HX.mcp && HX.mcp.connected && HX.mcp.call) {
      if (HX.mcp.has && HX.mcp.has('macro_variation_save')) {
        return HX.mcp.call('macro_variation_save', args, { quiet: true }).then((res) => {
          if (res && (res.variation_id || res.id)) {
            vObj.id = String(res.variation_id || res.id);
            m.activeVariation = vObj.id;
          }
          emitMacroChange(t, 'variation-save', { variation: vObj });
          return vObj;
        }).catch((err) => {
          HX.log && HX.log('err', 'macro_variation_save · ' + ((err && err.message) || err));
          return vObj;
        });
      }
    } else if (HX.log) {
      HX.log('mock', 'macro_variation_save ' + JSON.stringify(args));
    }
    emitMacroChange(t, 'variation-save', { variation: vObj });
    return Promise.resolve(vObj);
  }

  function recallVariation(t, variationId) {
    const m = ensureMacros(t);
    if (!m) return Promise.resolve(null);
    const vObj = m.variations.find((v) => v.id === String(variationId) || v.name === String(variationId));
    if (!vObj) return Promise.resolve(null);
    m.activeVariation = vObj.id;
    for (let i = 0; i < MAX_MACROS; i++) {
      if (typeof vObj.values[i] === 'number') {
        m.knobs[i].value = clamp(vObj.values[i], 0, 1);
        applyLocalMacroMappings(t, m.knobs[i]);
      }
    }
    const args = { track_id: String(t.id), name: vObj.name };
    if (HX.mcp && HX.mcp.connected && HX.mcp.call) {
      if (HX.mcp.has && HX.mcp.has('macro_variation_recall')) {
        return HX.mcp.call('macro_variation_recall', args, { quiet: true }).then((res) => {
          if (res && Array.isArray(res.values)) {
            res.values.forEach((val, i) => { if (i < MAX_MACROS && typeof val === 'number') m.knobs[i].value = clamp(val, 0, 1); });
          }
          emitMacroChange(t, 'variation-recall', { variation: vObj });
          return vObj;
        }).catch((err) => {
          HX.log && HX.log('err', 'macro_variation_recall · ' + ((err && err.message) || err));
          return vObj;
        });
      }
      if (HX.mcp.has && HX.mcp.has('macro_set')) {
        for (let i = 0; i < m.visibleCount; i++) {
          dispatchEngine('macro_set', { track_id: String(t.id), macro_index: i, value: m.knobs[i].value });
        }
      }
    } else if (HX.log) {
      HX.log('mock', 'macro_variation_recall ' + JSON.stringify(args));
    }
    emitMacroChange(t, 'variation-recall', { variation: vObj });
    return Promise.resolve(vObj);
  }

  function deleteVariation(t, variationId) {
    const m = ensureMacros(t);
    if (!m) return Promise.resolve(false);
    const idx = m.variations.findIndex((v) => v.id === String(variationId) || v.name === String(variationId));
    if (idx < 0) return Promise.resolve(false);
    const removed = m.variations.splice(idx, 1)[0];
    if (m.activeVariation === removed.id) m.activeVariation = null;
    const args = { track_id: String(t.id), name: removed.name };
    if (HX.mcp && HX.mcp.connected && HX.mcp.call) {
      if (HX.mcp.has && HX.mcp.has('macro_variation_delete')) {
        return HX.mcp.call('macro_variation_delete', args, { quiet: true }).then(() => {
          emitMacroChange(t, 'variation-delete', { variationId: removed.id });
          return true;
        }).catch((err) => {
          HX.log && HX.log('err', 'macro_variation_delete · ' + ((err && err.message) || err));
          return false;
        });
      }
    } else if (HX.log) {
      HX.log('mock', 'macro_variation_delete ' + JSON.stringify(args));
    }
    emitMacroChange(t, 'variation-delete', { variationId: removed.id });
    return Promise.resolve(true);
  }

  function randomizeMacros(t, opts) {
    const m = ensureMacros(t);
    if (!m) return Promise.resolve([]);
    const rng = (opts && typeof opts.rng === 'function') ? opts.rng : Math.random;
    const count = clampInt((opts && opts.count) || m.visibleCount, MIN_MACROS, MAX_MACROS);
    const nextVals = [];
    const macroIndices = [];
    for (let i = 0; i < count; i++) {
      if (m.knobs[i].excludeRandom) {
        nextVals.push(m.knobs[i].value);
        continue;
      }
      const v = Math.round(clamp(rng(), 0, 1) * 1000) / 1000;
      m.knobs[i].value = v;
      applyLocalMacroMappings(t, m.knobs[i]);
      nextVals.push(v);
      macroIndices.push(i);
    }
    const args = {
      track_id: String(t.id),
      macro_indices: macroIndices,
      only_mapped: !!(opts && opts.onlyMapped),
    };
    if (opts && typeof opts.seed === 'number' && Number.isFinite(opts.seed)) args.seed = opts.seed;
    if (HX.mcp && HX.mcp.connected && HX.mcp.call) {
      if (HX.mcp.has && HX.mcp.has('macro_randomize')) {
        return HX.mcp.call('macro_randomize', args, { quiet: true }).then((res) => {
          if (res && Array.isArray(res.values)) {
            res.values.forEach((v, i) => {
              if (i < MAX_MACROS && typeof v === 'number') m.knobs[i].value = clamp(v, 0, 1);
            });
          }
          emitMacroChange(t, 'randomize', { values: m.knobs.slice(0, count).map((k) => k.value) });
          return m.knobs.slice(0, count).map((k) => k.value);
        }).catch((err) => {
          HX.log && HX.log('err', 'macro_randomize · ' + ((err && err.message) || err));
          return nextVals;
        });
      }
      if (HX.mcp.has && HX.mcp.has('macro_set')) {
        for (let i = 0; i < count; i++) {
          dispatchEngine('macro_set', { track_id: String(t.id), macro_index: i, value: m.knobs[i].value });
        }
      }
    } else if (HX.log) {
      HX.log('mock', 'macro_randomize ' + JSON.stringify(args));
    }
    emitMacroChange(t, 'randomize', { values: nextVals });
    return Promise.resolve(nextVals);
  }

  function mappableDeviceTargets(t) {
    const out = [];
    if (!t || !Array.isArray(t.devices)) return out;
    t.devices.forEach((d, di) => {
      const pIdx = d && d.real && typeof d.index === 'number' ? d.index : di;
      (d && Array.isArray(d.params) ? d.params : []).forEach((p, pi) => {
        if (!p || typeof p !== 'object') return;
        const paramIdx = typeof p.realIndex === 'number' ? p.realIndex : (typeof p.index === 'number' ? p.index : pi);
        out.push({
          key: pIdx + ':' + paramIdx,
          pluginIndex: pIdx,
          parameterIndex: paramIdx,
          label: (d.name || ('Device ' + (di + 1))) + ' · ' + (p.n || p.name || ('Param ' + (pi + 1))),
          min: finiteOr(p.min, 0),
          max: finiteOr(p.max, 1),
        });
      });
    });
    return out;
  }

  function ensureRackMacroStyles() {
    if (typeof document === 'undefined' || !document.head || typeof document.createElement !== 'function') return;
    if (document.getElementById && document.getElementById('hxRackMacroStyles')) return;
    const stEl = document.createElement('style');
    stEl.id = 'hxRackMacroStyles';
    stEl.textContent = [
      '.rack-engine-notice{font-size:11px;padding:4px 8px;border-radius:4px;background:rgba(245,158,11,0.14);border:1px solid rgba(245,158,11,0.45);color:var(--warn,#f59e0b);margin-bottom:6px;}',
      '.rack-selector-bar,.rack-preset-bar{display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding:3px 0;font-size:11px;}',
      '.rack-zone-inputs{display:flex;align-items:center;gap:4px;font-size:10px;color:var(--tx2,#aeb8cc);}',
      '.rack-zone-inputs input{width:42px;padding:1px 3px;font-size:10px;background:var(--bg0,#12141a);color:var(--tx0,#f4f4f5);border:1px solid var(--line2,#3a3a44);border-radius:3px;}',
      '.rack-chain-row.zone-inactive{opacity:0.45;}',
      '.hx-macros-panel{display:flex;flex-direction:column;gap:6px;padding:6px 8px;border:1px solid var(--line2,#333845);border-radius:6px;background:var(--bg1,#181b22);min-width:260px;max-width:520px;flex-shrink:0;}',
      '.hx-macros-head{display:flex;align-items:center;gap:5px;flex-wrap:wrap;font-size:11px;}',
      '.hx-macros-grid{display:grid;grid-template-columns:repeat(4,minmax(56px,1fr));gap:5px;}',
      '.hx-macro-cell{display:flex;flex-direction:column;align-items:center;gap:2px;padding:4px;border-radius:4px;border:1px solid var(--line,#272b35);background:var(--bg2,#20242e);cursor:pointer;}',
      '.hx-macro-cell.sel{border-color:var(--acc,#e0895d);}',
      '.hx-macro-cell input[type=range]{width:100%;}',
      '.hx-macro-name{font-size:10px;color:var(--tx1,#d4d4d8);max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}',
      '.hx-macro-val{font-size:10px;font-family:var(--mono,monospace);color:var(--tx2,#9ca3af);}',
      '.hx-macro-map-box{display:flex;flex-wrap:wrap;align-items:center;gap:4px;padding:5px;border-top:1px solid var(--line,#272b35);font-size:10px;}',
      '.hx-macro-vars{display:flex;flex-direction:column;gap:3px;border-top:1px solid var(--line,#272b35);padding-top:5px;font-size:11px;}',
      '.hx-macro-var-row{display:flex;align-items:center;gap:4px;}',
      '.hx-macro-var-row.on{color:var(--acc,#e0895d);font-weight:600;}',
    ].join('\n');
    document.head.appendChild(stEl);
  }

  function renderMacroPanel(t) {
    ensureRackMacroStyles();
    const m = ensureMacros(t);
    if (HX.mcp && HX.mcp.connected && HX.mcp.has && HX.mcp.has('macro_list') && !m._hydrated && !m._hydratingPromise) {
      hydrateMacros(t);
    }

    const minusBtn = h('button.btn.sm.hx-macro-minus', {
      type: 'button',
      disabled: m.visibleCount <= MIN_MACROS,
      'aria-label': 'Show fewer macro knobs',
      'data-info': 'Remove macro knob slot (1 to 16)',
      onclick: () => setMacroCount(t, m.visibleCount - 1),
    }, '−');
    const plusBtn = h('button.btn.sm.hx-macro-plus', {
      type: 'button',
      disabled: m.visibleCount >= MAX_MACROS,
      'aria-label': 'Show more macro knobs',
      'data-info': 'Add macro knob slot (up to 16)',
      onclick: () => setMacroCount(t, m.visibleCount + 1),
    }, '+');
    const mapBtn = h('button.btn.sm.hx-macro-map-btn' + (m.mappingMode ? '.on' : ''), {
      type: 'button',
      'aria-pressed': String(!!m.mappingMode),
      'data-info': 'Map selected macro knob to any device parameter (Min / Max / Curve / Invert)',
      onclick: () => { m.mappingMode = !m.mappingMode; emitMacroChange(t, 'map-mode', { mappingMode: m.mappingMode }); },
    }, 'Map');
    const randBtn = h('button.btn.sm.hx-macro-rand-btn', {
      type: 'button',
      'aria-label': 'Randomize macro knobs',
      'data-info': 'Randomize visible macro knobs (macro_randomize)',
      onclick: () => randomizeMacros(t),
    }, 'Rand');

    const head = h('div.hx-macros-head', null,
      h('b', null, 'Macros (' + m.visibleCount + '/16)'),
      minusBtn,
      plusBtn,
      mapBtn,
      randBtn
    );

    const grid = h('div.hx-macros-grid');
    for (let i = 0; i < m.visibleCount; i++) {
      const k = m.knobs[i];
      const valEl = h('span.hx-macro-val', null, Math.round(k.value * 100) + '%');
      const rng = h('input.hx-macro-rng', {
        type: 'range',
        min: '0',
        max: '1',
        step: '0.005',
        value: String(k.value),
        'aria-label': k.name,
        'data-macro-index': String(i),
        oninput: (ev) => {
          const v = parseFloat(ev.target.value);
          valEl.textContent = Math.round(clamp(v, 0, 1) * 100) + '%';
          setMacroValue(t, i, v, true);
        },
        onchange: (ev) => {
          setMacroValue(t, i, parseFloat(ev.target.value), false);
        },
      });
      const nameEl = h('span.hx-macro-name', {
        title: k.name + (k.mappings.length ? (' · ' + k.mappings.length + ' mapped') : '') + ' · double-click to rename',
        ondblclick: async (ev) => {
          ev.stopPropagation();
          const nextName = typeof HX.promptDialog === 'function'
            ? await HX.promptDialog({ title: 'Rename Macro ' + (i + 1), label: 'Macro name:', value: k.name, confirmLabel: 'Rename' })
            : (typeof prompt === 'function' ? prompt('Rename Macro ' + (i + 1) + ':', k.name) : null);
          if (nextName && nextName.trim()) renameMacro(t, i, nextName.trim());
        },
      }, k.name + (k.mappings.length ? ' ●' : ''));
      const lockBtn = h('button.hx-macro-lock' + (k.excludeRandom ? '.on' : ''), {
        type: 'button',
        'aria-pressed': String(!!k.excludeRandom),
        title: k.excludeRandom ? 'Excluded from Randomize (click to unlock)' : 'Exclude this macro from Randomize',
        onclick: (ev) => {
          ev.stopPropagation();
          k.excludeRandom = !k.excludeRandom;
          emitMacroChange(t, 'lock', { macroIndex: i, excludeRandom: k.excludeRandom });
        },
      }, k.excludeRandom ? '🔒' : '○');
      const cell = h('div.hx-macro-cell' + (m.selected === i ? '.sel' : '') + (k.excludeRandom ? '.locked' : ''), {
        'data-macro-index': String(i),
        onclick: () => {
          if (m.selected !== i) {
            m.selected = i;
            emitMacroChange(t, 'select', { macroIndex: i });
          }
        },
      },
        h('div.hx-macro-cell-top', { style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '3px', width: '100%' } }, nameEl, lockBtn),
        rng,
        valEl
      );
      grid.append(cell);
    }

    let mapBox = null;
    if (m.mappingMode) {
      const selK = m.knobs[m.selected] || m.knobs[0];
      const targets = mappableDeviceTargets(t);
      const targetSel = h('select.hx-macro-target-sel', { 'aria-label': 'Macro target parameter' },
        targets.length
          ? targets.map((tg) => h('option', { value: tg.key }, tg.label))
          : [h('option', { value: '' }, 'Add a device to map')]);
      const minIn = h('input.hx-macro-min', { type: 'number', step: '0.01', value: targets[0] ? String(targets[0].min) : '0', 'aria-label': 'Macro min', style: { width: '52px' } });
      const maxIn = h('input.hx-macro-max', { type: 'number', step: '0.01', value: targets[0] ? String(targets[0].max) : '1', 'aria-label': 'Macro max', style: { width: '52px' } });
      const curveSel = h('select.hx-macro-curve', { 'aria-label': 'Macro curve' },
        CURVE_MODES.map((cv) => h('option', { value: cv }, cv)));
      const invChk = h('input.hx-macro-inv', { type: 'checkbox', 'aria-label': 'Invert macro mapping' });
      targetSel.addEventListener && targetSel.addEventListener('change', () => {
        const tg = targets.find((x) => x.key === targetSel.value);
        if (tg) { minIn.value = String(tg.min); maxIn.value = String(tg.max); }
      });
      const bindBtn = h('button.btn.sm.hx-macro-bind', {
        type: 'button',
        disabled: !targets.length,
        onclick: () => {
          const tg = targets.find((x) => x.key === targetSel.value) || targets[0];
          if (!tg) return;
          mapMacro(t, selK.index, {
            pluginIndex: tg.pluginIndex,
            parameterIndex: tg.parameterIndex,
            label: tg.label,
            min: parseFloat(minIn.value),
            max: parseFloat(maxIn.value),
            curve: curveSel.value || 'linear',
            invert: !!invChk.checked,
          });
        },
      }, 'Bind to ' + selK.name);

      const mappedRows = selK.mappings.map((mp) => h('div.hx-macro-mapped-item', { style: { display: 'flex', gap: '4px', alignItems: 'center', width: '100%' } },
        h('span', null, mp.label + ' [' + (mp.invert ? (mp.max + '→' + mp.min) : (mp.min + '→' + mp.max)) + ' · ' + mp.curve + ']'),
        h('button.btn.sm', {
          type: 'button',
          'aria-label': 'Unmap ' + mp.label,
          onclick: () => unmapMacro(t, selK.index, mp.mappingId),
        }, '×')
      ));

      mapBox = h('div.hx-macro-map-box', null,
        h('b', null, 'Map ' + selK.name + ':'),
        targetSel,
        h('label', null, 'Min ', minIn),
        h('label', null, 'Max ', maxIn),
        h('label', null, 'Curve ', curveSel),
        h('label', null, invChk, ' Invert'),
        bindBtn,
        ...mappedRows
      );
    }

    const newVarBtn = h('button.btn.sm.hx-macro-var-new', {
      type: 'button',
      'aria-label': 'Save new macro variation',
      onclick: () => saveVariation(t, 'Variation ' + (m.variations.length + 1)),
    }, 'New');
    const varRows = m.variations.map((v) => h('div.hx-macro-var-row' + (m.activeVariation === v.id ? '.on' : ''), { 'data-variation-id': v.id },
      h('span', {
        style: { flex: '1', cursor: 'text' },
        title: 'Double-click to rename variation',
        ondblclick: async () => {
          const nn = typeof HX.promptDialog === 'function'
            ? await HX.promptDialog({ title: 'Rename Macro Variation', label: 'Variation name:', value: v.name, confirmLabel: 'Rename' })
            : (typeof prompt === 'function' ? prompt('Rename Macro Variation:', v.name) : null);
          if (nn && nn.trim()) {
            v.name = nn.trim();
            emitMacroChange(t, 'variation-rename', { variationId: v.id, name: v.name });
          }
        },
      }, v.name),
      h('button.btn.sm.hx-macro-var-recall', { type: 'button', onclick: () => recallVariation(t, v.id) }, 'Recall'),
      h('button.btn.sm.hx-macro-var-overwrite', { type: 'button', onclick: () => saveVariation(t, v.name, v.id) }, 'Overwrite'),
      h('button.btn.sm.hx-macro-var-del', { type: 'button', 'aria-label': 'Delete ' + v.name, onclick: () => deleteVariation(t, v.id) }, 'Delete')
    ));
    const varsBox = h('div.hx-macro-vars', null,
      h('div', { style: { display: 'flex', alignItems: 'center', gap: '6px' } },
        h('b', null, 'Macro Variations'),
        newVarBtn
      ),
      ...varRows
    );

    return h('div.hx-macros-panel', { 'data-track-id': String(t.id) }, head, grid, mapBox, varsBox);
  }

  function renderPanel(t) {
    ensureRackMacroStyles();
    const r = ensure(t);
    if (HX.mcp && HX.mcp.connected && HX.mcp.call && HX.mcp.has && HX.mcp.has('rack_list') && !r._hydrated && !r._hydratingPromise) {
      hydrateTrack(t);
    }
    const connectedLegacy = !!(HX.mcp && HX.mcp.connected && !hasParallelRackTools());
    const noticeEl = connectedLegacy
      ? h('div.rack-engine-notice', { role: 'status', 'data-engine-backed': 'false' }, ENGINE_060_RACK_NOTICE)
      : null;

    const selValEl = h('span.rack-val.rack-sel-val', null, String(r.chainSelector));
    const selSlider = h('input.rack-slider.rack-chain-selector', {
      type: 'range',
      min: '0',
      max: '127',
      step: '1',
      value: String(r.chainSelector),
      disabled: connectedLegacy,
      title: connectedLegacy ? 'Requires Engine 0.6.0+' : 'Chain Selector (0..127)',
      'aria-label': 'Chain Selector',
      oninput: (ev) => {
        const val = clampInt(ev.target.value, 0, 127);
        selValEl.textContent = String(val);
        setChainSelector(t, val, true);
      },
      onchange: (ev) => {
        setChainSelector(t, clampInt(ev.target.value, 0, 127), false);
      },
    });
    const zoneTabs = ['none', 'chain', 'key', 'vel'].map((zv) => {
      const lbl = zv === 'none' ? 'Mix' : zv === 'chain' ? 'Chain' : zv === 'key' ? 'Key' : 'Vel';
      return h('button.btn.sm.rack-zone-tab' + (r.zoneView === zv ? '.on' : ''), {
        type: 'button',
        'aria-pressed': String(r.zoneView === zv),
        onclick: () => { r.zoneView = zv; emitChange(t, 'zone-view', { zoneView: zv }); },
      }, lbl);
    });
    function distributeZonesEqually(tr, mode) {
      const rk = ensure(tr);
      if (!rk || !rk.chains.length) return;
      const n = rk.chains.length;
      const step = 128 / n;
      rk.chains.forEach((ch, idx) => {
        const lo = Math.round(idx * step);
        const hi = idx === n - 1 ? 127 : Math.max(lo, Math.round((idx + 1) * step) - 1);
        if (mode === 'key') setChainZone(tr, ch.id, { keyLo: lo, keyHi: hi });
        else if (mode === 'vel') setChainZone(tr, ch.id, { velLo: lo, velHi: hi });
        else setChainZone(tr, ch.id, { chainLo: lo, chainHi: hi, chainFadeLo: 0, chainFadeHi: 0 });
      });
    }

    const distBtn = (r.zoneView !== 'none' && r.chains.length > 1)
      ? h('button.btn.sm.rack-zone-dist', {
          type: 'button',
          title: 'Distribute ' + r.zoneView + ' ranges equally across all chains (0–127)',
          onclick: () => distributeZonesEqually(t, r.zoneView),
        }, 'Distribute Equally')
      : null;
    const selectorBar = h('div.rack-selector-bar', null,
      h('span.rack-lbl', null, 'Chain Sel'),
      selSlider,
      selValEl,
      distBtn,
      h('span', { style: { marginLeft: 'auto', display: 'inline-flex', gap: '3px' } }, ...zoneTabs)
    );

    const list = h('div.rack-chain-list');
    r.chains.forEach((c) => {
      const audible = effectiveAudible(r.chains, c);
      const selWeight = chainSelectorWeight(c, r.chainSelector);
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

      const makeZoneBar = (loVal, hiVal, fadeLoVal, fadeHiVal, accentCol, onCommitRange) => {
        const loPct = (clampInt(loVal, 0, 127) / 127) * 100;
        const hiPct = (clampInt(hiVal, 0, 127) / 127) * 100;
        const wPct = Math.max(2, hiPct - loPct);
        const bar = h('div.rack-zone-bar', {
          style: {
            position: 'relative', flex: '1 1 96px', minWidth: '80px', height: '14px',
            background: 'rgba(255,255,255,0.06)', border: '1px solid rgba(255,255,255,0.14)',
            borderRadius: '3px', cursor: 'ew-resize', overflow: 'hidden',
          },
          title: 'Drag zone bar to move range (Shift+drag right half to resize Hi)',
        },
          h('div.rack-zone-fill', {
            style: {
              position: 'absolute', top: '1px', bottom: '1px',
              left: loPct.toFixed(1) + '%', width: wPct.toFixed(1) + '%',
              background: accentCol, borderRadius: '2px', opacity: '0.85',
            },
          })
        );
        bar.addEventListener('pointerdown', (ev) => {
          if (!bar.getBoundingClientRect) return;
          if (ev.button != null && ev.button !== 0) return;   // right-click / ctrl-click must not start a zone drag
          ev.preventDefault();
          const rect = bar.getBoundingClientRect();
          if (!rect.width) return;
          const startX = ev.clientX;
          const initLo = clampInt(loVal, 0, 127);
          const initHi = clampInt(hiVal, 0, 127);
          const clickVal = Math.round(((ev.clientX - rect.left) / rect.width) * 127);
          const mode = Math.abs(clickVal - initLo) <= 6 ? 'lo' : (Math.abs(clickVal - initHi) <= 6 || ev.shiftKey ? 'hi' : 'move');
          let lastLo = initLo, lastHi = initHi;
          const onMove = (me) => {
            const delta = Math.round(((me.clientX - startX) / rect.width) * 127);
            let nLo = initLo, nHi = initHi;
            if (mode === 'lo') nLo = clampInt(initLo + delta, 0, initHi);
            else if (mode === 'hi') nHi = clampInt(initHi + delta, initLo, 127);
            else {
              const span = initHi - initLo;
              nLo = clampInt(initLo + delta, 0, 127 - span);
              nHi = nLo + span;
            }
            if (nLo === lastLo && nHi === lastHi) return;   // every pixel of movement used to re-send the zone to the engine and re-render
            lastLo = nLo; lastHi = nHi;
            onCommitRange(nLo, nHi);
          };
          const onUp = () => {
            window.removeEventListener('pointermove', onMove);
            window.removeEventListener('pointerup', onUp);
            window.removeEventListener('pointercancel', onUp);
            window.removeEventListener('blur', onUp);
          };
          window.addEventListener('pointermove', onMove);
          window.addEventListener('pointerup', onUp);
          window.addEventListener('pointercancel', onUp);
          window.addEventListener('blur', onUp);   // releasing the button outside the window (⌘-Tab mid-drag) never sends pointerup
        });
        return bar;
      };

      let zoneRow = null;
      if (r.zoneView === 'chain') {
        zoneRow = h('div.rack-zone-inputs', null,
          makeZoneBar(c.chainLo, c.chainHi, c.chainFadeLo, c.chainFadeHi, '#38bdf8', (lo, hi) => setChainZone(t, c.id, { chainLo: lo, chainHi: hi })),
          'Lo', h('input', { type: 'number', min: '0', max: '127', value: String(c.chainLo), 'aria-label': c.name + ' chain lo', onchange: (e) => setChainZone(t, c.id, { chainLo: parseInt(e.target.value, 10) }) }),
          'Hi', h('input', { type: 'number', min: '0', max: '127', value: String(c.chainHi), 'aria-label': c.name + ' chain hi', onchange: (e) => setChainZone(t, c.id, { chainHi: parseInt(e.target.value, 10) }) }),
          'Fade', h('input', { type: 'number', min: '0', max: '127', value: String(c.chainFadeLo), 'aria-label': c.name + ' chain fade', onchange: (e) => setChainZone(t, c.id, { chainFadeLo: parseInt(e.target.value, 10), chainFadeHi: parseInt(e.target.value, 10) }) })
        );
      } else if (r.zoneView === 'key') {
        zoneRow = h('div.rack-zone-inputs', null,
          makeZoneBar(c.keyLo, c.keyHi, 0, 0, '#4ade80', (lo, hi) => setChainZone(t, c.id, { keyLo: lo, keyHi: hi })),
          'Key Lo', h('input', { type: 'number', min: '0', max: '127', value: String(c.keyLo), 'aria-label': c.name + ' key lo', onchange: (e) => setChainZone(t, c.id, { keyLo: parseInt(e.target.value, 10) }) }),
          'Hi', h('input', { type: 'number', min: '0', max: '127', value: String(c.keyHi), 'aria-label': c.name + ' key hi', onchange: (e) => setChainZone(t, c.id, { keyHi: parseInt(e.target.value, 10) }) })
        );
      } else if (r.zoneView === 'vel') {
        zoneRow = h('div.rack-zone-inputs', null,
          makeZoneBar(c.velLo, c.velHi, 0, 0, '#f59e0b', (lo, hi) => setChainZone(t, c.id, { velLo: lo, velHi: hi })),
          'Vel Lo', h('input', { type: 'number', min: '0', max: '127', value: String(c.velLo), 'aria-label': c.name + ' vel lo', onchange: (e) => setChainZone(t, c.id, { velLo: parseInt(e.target.value, 10) }) }),
          'Hi', h('input', { type: 'number', min: '0', max: '127', value: String(c.velHi), 'aria-label': c.name + ' vel hi', onchange: (e) => setChainZone(t, c.id, { velHi: parseInt(e.target.value, 10) }) })
        );
      }

      const delBtn = r.chains.length > 1
        ? h('button.rack-chain-del', {
            type: 'button',
            'aria-label': 'Remove chain ' + c.name,
            'data-info': 'Remove parallel chain ' + c.name,
            onclick: () => removeChain(t, c.id),
          }, '×')
        : null;
      const row = h('div.rack-chain-row' + (audible ? '' : '.muted') + (selWeight <= 0 ? '.zone-inactive' : ''), { 'data-chain-id': c.id },
        h('span.rack-chain-name', { title: c.name }, c.name),
        h('div.rack-chain-ms', null, muteBtn, soloBtn),
        h('label.rack-ctl', null, h('span.rack-lbl', null, 'Gain'), gainInput, gainVal),
        h('label.rack-ctl', null, h('span.rack-lbl', null, 'Pan'), panInput, panVal),
        zoneRow,
        delBtn
      );
      list.append(row);
    });

    const addBtn = h('button.rack-add-chain', {
      type: 'button',
      disabled: connectedLegacy,
      title: connectedLegacy ? 'Requires Engine 0.6.0+' : 'Add a new parallel effect chain',
      'aria-label': 'Add parallel chain',
      'data-info': connectedLegacy ? ENGINE_060_RACK_NOTICE : ('Add a new parallel effect chain to ' + t.name),
      onclick: () => addChain(t, null, { fromUi: true }),
    }, '+ Add Chain');

    const presetNameIn = h('input.rack-preset-name', {
      type: 'text',
      placeholder: 'Rack preset name',
      'aria-label': 'Rack preset name',
      disabled: connectedLegacy,
      style: { width: '112px', fontSize: '11px', padding: '1px 4px' },
    });
    const savePresetBtn = h('button.btn.sm.rack-save-preset', {
      type: 'button',
      disabled: connectedLegacy,
      title: connectedLegacy ? 'Requires Engine 0.6.0+' : 'Save current parallel rack preset',
      onclick: () => savePreset(t, presetNameIn.value || ('Preset ' + (r.presets.length + 1))),
    }, 'Save Preset');
    const loadPresetSel = r.presets.length
      ? h('select.rack-load-preset', {
          'aria-label': 'Load rack preset',
          disabled: connectedLegacy,
          onchange: (e) => { if (e.target.value) loadPreset(t, e.target.value); },
        },
          h('option', { value: '' }, 'Load Preset…'),
          ...r.presets.map((pn) => h('option', { value: pn }, pn)))
      : null;
    const presetBar = h('div.rack-preset-bar', null, presetNameIn, savePresetBtn, loadPresetSel);

    return h('div.rack-chains-panel', { 'data-track-id': String(t.id) },
      noticeEl,
      h('div.rack-chains-head', null,
        h('span.rack-chains-title', null, 'Parallel Chains'),
        h('span.rack-chains-count', null, r.chains.length + ' chain' + (r.chains.length === 1 ? '' : 's')),
        addBtn
      ),
      selectorBar,
      list,
      presetBar
    );
  }

  if (typeof HX.on === 'function') {
    HX.on('live', () => { hydrateAll(); });
    HX.on('session', () => { hydrateAll(); });
  }

  const macrosApi = {
    MIN_MACROS,
    MAX_MACROS,
    DEFAULT_MACROS,
    CURVE_MODES,
    hasMacroTools,
    hasMacroVariationTools,
    ensure: ensureMacros,
    isOpen: (t) => !!(t && t.macros && t.macros.open),
    toggleOpen: toggleMacrosOpen,
    setVisibleCount: setMacroCount,
    hydrateTrack: hydrateMacros,
    setValue: setMacroValue,
    rename: renameMacro,
    map: mapMacro,
    unmap: unmapMacro,
    saveVariation,
    recallVariation,
    deleteVariation,
    randomize: randomizeMacros,
    evalCurve: evalMacroCurve,
    mappableDeviceTargets,
    renderPanel: renderMacroPanel,
  };

  HX.macros = macrosApi;
  HX.racks = {
    GAIN_MIN,
    GAIN_MAX,
    ENGINE_060_RACK_NOTICE,
    hasEngineRackTools,
    hasParallelRackTools,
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
    setChainZone,
    setChainSelector,
    chainSelectorWeight,
    savePreset,
    loadPreset,
    effectiveAudible,
    formatGain,
    formatPan,
    renderPanel,
    macros: macrosApi,
  };
})();
