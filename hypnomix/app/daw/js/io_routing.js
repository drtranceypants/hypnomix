/* Hypnomix · Mixer I/O Routing Matrix (Ableton Live 12 style):
   Compact I-O toggle in Mixer view reveals per-strip routing controls on every non-master strip:
   - Audio To: Master, any Bus / Return / Group bus, or Sends Only
   - Audio From: Track In or Resampling (master-bus resampling source; does not touch hardware input picker/monitoring)
   - MIDI tracks: MIDI From, MIDI To, and MIDI Channel (All, 1–16)
   Wired to engine route_connect_output / route_disconnect_output when connected, and mock state via HX.commit in Demo mode. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;
  const IO = (HX.ioRouting = {});
  const STORE_KEY = 'hx.mixer.io';
  const CLIENT_PREFIX = 'hypnomix:';

  let visible = false;
  try { visible = localStorage.getItem(STORE_KEY) === '1'; } catch (e) { visible = false; }

  let hwAudioInputs = [];
  let hwAudioHydrated = false;
  let hwMidiInputs = [];
  let hwMidiHydrated = false;
  let refreshAudioPromise = null;
  let refreshMidiPromise = null;

  const isConnected = () => !!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function');
  const hasTool = (name) => isConnected() && (typeof HX.mcp.has !== 'function' || !!HX.mcp.has(name));

  function parseAudioInputs(res) {
    const raw = Array.isArray(res)
      ? res
      : (res && (res.ports || res.inputs || res.capture || res.hardwareInputs)) || [];
    if (!Array.isArray(raw)) return [];
    const out = [];
    const seen = new Set();
    raw.forEach((item, idx) => {
      const port = typeof item === 'string'
        ? item
        : (item && (item.port || item.name || item.id)) || '';
      if (!port || seen.has(port)) return;
      seen.add(port);
      const pretty = typeof item === 'object' && item
        ? (item.pretty_name || item.prettyName || item.label || '')
        : '';
      out.push({
        port: String(port),
        label: String(pretty || port || ('Input ' + (idx + 1))),
        channel: typeof item === 'object' && item && typeof item.channel === 'number' ? item.channel : idx,
      });
    });
    return out;
  }

  function parseMidiInputs(res) {
    const raw = Array.isArray(res)
      ? res
      : (res && (res.inputs || res.ports)) || [];
    if (!Array.isArray(raw)) return [];
    const out = [];
    const seen = new Set();
    raw.forEach((item) => {
      if (typeof item === 'object' && item && item.direction && String(item.direction).toLowerCase() === 'output') return;
      const port = typeof item === 'string'
        ? item
        : (item && (item.port || item.name || item.id)) || '';
      if (!port || seen.has(port)) return;
      seen.add(port);
      const pretty = typeof item === 'object' && item
        ? (item.prettyName || item.pretty_name || item.label || item.name || '')
        : '';
      out.push({
        id: String((typeof item === 'object' && item && item.id) || port),
        port: String(port),
        label: String(pretty || port),
      });
    });
    return out;
  }

  IO.getHardwareInputs = () => hwAudioInputs.map((p) => Object.assign({}, p));
  IO.getMidiInputs = () => hwMidiInputs.map((p) => Object.assign({}, p));

  IO.refreshHardwareInputs = function () {
    if (!isConnected()) {
      const had = hwAudioInputs.length > 0 || hwAudioHydrated;
      hwAudioInputs = [];
      hwAudioHydrated = false;
      if (had) HX.emit('io-routing');
      return Promise.resolve([]);
    }
    if (!hasTool('io_list_hardware')) {
      return Promise.resolve(hwAudioInputs.slice());
    }
    if (refreshAudioPromise) return refreshAudioPromise;
    const p = HX.mcp.call('io_list_hardware', { direction: 'input' }, { quiet: true })
      .then((res) => {
        const next = parseAudioInputs(res);
        const changed = !hwAudioHydrated || JSON.stringify(next) !== JSON.stringify(hwAudioInputs);
        hwAudioInputs = next;
        hwAudioHydrated = true;
        if (changed) HX.emit('io-routing');
        return next.slice();
      })
      .catch((e) => {
        HX.log && HX.log('err', 'io_routing io_list_hardware · ' + e.message);
        return hwAudioInputs.slice();
      })
      .finally(() => {
        if (refreshAudioPromise === p) refreshAudioPromise = null;
      });
    refreshAudioPromise = p;
    return p;
  };

  IO.refreshMidiInputs = function () {
    if (!isConnected()) {
      const had = hwMidiInputs.length > 0 || hwMidiHydrated;
      hwMidiInputs = [];
      hwMidiHydrated = false;
      if (had) HX.emit('io-routing');
      return Promise.resolve([]);
    }
    const tool = hasTool('midi_list_ports')
      ? 'midi_list_ports'
      : (hasTool('midi_ports_list') ? 'midi_ports_list' : null);
    if (!tool) {
      return Promise.resolve(hwMidiInputs.slice());
    }
    if (refreshMidiPromise) return refreshMidiPromise;
    const args = tool === 'midi_ports_list' ? { direction: 'input' } : {};
    const p = HX.mcp.call(tool, args, { quiet: true })
      .then((res) => {
        const next = parseMidiInputs(res);
        const changed = !hwMidiHydrated || JSON.stringify(next) !== JSON.stringify(hwMidiInputs);
        hwMidiInputs = next;
        hwMidiHydrated = true;
        if (changed) HX.emit('io-routing');
        return next.slice();
      })
      .catch((e) => {
        HX.log && HX.log('err', 'io_routing ' + tool + ' · ' + e.message);
        return hwMidiInputs.slice();
      })
      .finally(() => {
        if (refreshMidiPromise === p) refreshMidiPromise = null;
      });
    refreshMidiPromise = p;
    return p;
  };

  IO.refreshPorts = function () {
    return Promise.all([IO.refreshHardwareInputs(), IO.refreshMidiInputs()])
      .then(([audio, midi]) => ({ audio, midi }));
  };

  IO.isVisible = () => visible;
  IO.setVisible = function (on) {
    const next = !!on;
    if (next === visible) return visible;
    visible = next;
    try { localStorage.setItem(STORE_KEY, visible ? '1' : '0'); } catch (e) {}
    if (visible && isConnected() && (!hwAudioHydrated || !hwMidiHydrated)) {
      IO.refreshPorts();
    }
    HX.emit('io-routing-vis', visible);
    return visible;
  };
  IO.toggle = () => IO.setVisible(!visible);

  function defaultState(t) {
    return {
      audioFrom: 'default',
      audioTo: 'master',
      midiFrom: 'all',
      midiTo: 'none',
      midiChannel: 'all',
    };
  }

  IO.getState = function (t) {
    const base = defaultState(t);
    if (!t || !t.ioRouting) return base;
    return Object.assign(base, t.ioRouting);
  };

  IO.listAudioFromOptions = function (t) {
    const opts = [{ value: 'default', label: 'Ext. In' }];
    const seenPorts = new Set();
    hwAudioInputs.forEach((p) => {
      if (!p || !p.port || seenPorts.has(p.port)) return;
      seenPorts.add(p.port);
      opts.push({ value: 'port:' + p.port, label: p.label || p.port, port: p.port });
    });
    if (t && t.input && !seenPorts.has(t.input)) {
      seenPorts.add(t.input);
      opts.push({ value: 'port:' + t.input, label: t.input, port: t.input });
    }
    opts.push({ value: 'resampling', label: 'Resampling' });
    const includeNoInput = hwAudioHydrated ||
      hwAudioInputs.length > 0 ||
      isConnected() ||
      !!(HX.mockTools && typeof HX.mockTools.io_list_hardware === 'function') ||
      !!(t && t.ioRouting && t.ioRouting.audioFrom === 'none');
    if (includeNoInput) {
      opts.push({ value: 'none', label: 'No Input' });
    }
    return opts;
  };

  IO.listAudioToOptions = function (t) {
    const opts = [{ value: 'master', label: 'Master' }];
    const session = S.session;
    if (session) {
      const seen = new Set();
      const addBus = (b, prefix) => {
        if (!b || b.id === (t && t.id) || b.isMaster || seen.has(b.id)) return;
        seen.add(b.id);
        opts.push({ value: 'bus:' + b.id, label: (prefix ? prefix + ' ' : '') + b.name });
      };
      // Group buses (if HX.groups is present)
      if (HX.groups && typeof HX.groups.all === 'function') {
        try {
          (HX.groups.all() || []).forEach((g) => {
            const bus = g && g.busId && HX.track(g.busId);
            if (bus) addBus(bus, 'Grp:');
          });
        } catch (e) {}
      }
      // Return / Aux buses
      (session.returns || []).forEach((b) => addBus(b, 'Bus:'));
      // Any other bus-flagged tracks
      (session.tracks || []).forEach((x) => {
        if (x && (x.isBus || x.isGroup)) addBus(x, x.isGroup ? 'Grp:' : 'Bus:');
      });
    }
    opts.push({ value: 'sends-only', label: 'Sends Only' });
    return opts;
  };

  IO.listMidiFromOptions = function (t) {
    const opts = [
      { value: 'all', label: 'All Ins' },
      { value: 'computer-kbd', label: 'Computer MIDI Keyboard' },
    ];
    const seen = new Set();
    const addPort = (portVal, label) => {
      if (!portVal || seen.has(portVal)) return;
      seen.add(portVal);
      opts.push({ value: 'midi:' + portVal, label: label || portVal, port: portVal });
    };
    if (HX.midiMap && typeof HX.midiMap.getPorts === 'function') {
      try {
        const snap = HX.midiMap.getPorts();
        const ins = (snap && Array.isArray(snap.inputs)) ? snap.inputs : [];
        ins.forEach((p) => {
          const key = (p && (p.name || p.id)) || '';
          const lbl = (p && (p.prettyName || p.pretty_name || p.name || p.id)) || key;
          if (key) addPort(key, lbl);
        });
      } catch (e) {}
    }
    hwMidiInputs.forEach((p) => {
      if (p && p.port) addPort(p.port, p.label || p.port);
    });
    if (S.session) {
      (S.session.tracks || []).forEach((x) => {
        if (x && x.kind === 'midi' && x.id !== (t && t.id)) {
          opts.push({ value: 'track:' + x.id, label: x.name });
        }
      });
    }
    opts.push({ value: 'none', label: 'No Input' });
    return opts;
  };

  IO.listMidiToOptions = function (t) {
    const opts = [{ value: 'none', label: 'No Output' }];
    if (S.session) {
      (S.session.tracks || []).forEach((x) => {
        if (x && x.kind === 'midi' && x.id !== (t && t.id)) {
          opts.push({ value: 'track:' + x.id, label: x.name });
        }
      });
    }
    return opts;
  };

  IO.listMidiChannelOptions = function () {
    const opts = [{ value: 'all', label: 'All' }];
    for (let i = 1; i <= 16; i++) opts.push({ value: String(i), label: 'Ch ' + i });
    return opts;
  };

  function targetPortsFor(audioTo) {
    if (audioTo === 'master') {
      const m = S.session && S.session.master;
      const name = (m && m.name) || 'Master';
      return [CLIENT_PREFIX + name + '/audio_in 1', CLIENT_PREFIX + name + '/audio_in 2'];
    }
    if (audioTo && audioTo.startsWith('bus:')) {
      const id = audioTo.slice(4);
      const b = HX.track(id);
      const name = (b && b.name) || id;
      return [CLIENT_PREFIX + name + '/audio_in 1', CLIENT_PREFIX + name + '/audio_in 2'];
    }
    return null;
  }

  async function applyEngineRouting(t, before, after) {
    if (!t) return;
    const prevTo = (before && before.audioTo) || 'master';
    const nextTo = (after && after.audioTo) || 'master';
    const connected = !!(HX.mcp && HX.mcp.connected && t.real);

    if (nextTo !== prevTo) {
      if (nextTo === 'sends-only') {
        const oldPorts = targetPortsFor(prevTo) || targetPortsFor('master');
        if (connected && HX.mcp.has('route_disconnect_output')) {
          for (let ch = 0; ch < 2; ch++) {
            await HX.mcp.call('route_disconnect_output', {
              route_id: t.id,
              channel: ch,
              port: oldPorts[ch],
            }).catch(() => {});
          }
        } else if (HX.log) {
          HX.log('mock', 'route_disconnect_output ' + JSON.stringify({ route_id: t.id, target: 'sends-only' }));
        }
      } else {
        const ports = targetPortsFor(nextTo);
        if (ports && connected && HX.mcp.has('route_connect_output')) {
          for (let ch = 0; ch < 2; ch++) {
            await HX.mcp.call('route_connect_output', {
              route_id: t.id,
              channel: ch,
              port: ports[ch],
              exclusive: true,
            }).catch(() => {});
          }
        } else if (HX.log) {
          HX.log('mock', 'route_connect_output ' + JSON.stringify({ route_id: t.id, target: nextTo, ports }));
        }
      }
    }

    const prevFrom = (before && before.audioFrom) || 'default';
    const nextFrom = (after && after.audioFrom) || 'default';
    if (nextFrom !== prevFrom) {
      if (nextFrom.startsWith('port:')) {
        const port = nextFrom.slice(5);
        t.input = port;
        if (connected && (!HX.mcp.has || HX.mcp.has('track_connect_input'))) {
          await HX.mcp.call('track_connect_input', {
            track_id: String(t.id),
            port,
            exclusive: true,
          }).catch((e) => { HX.log && HX.log('err', 'track_connect_input · ' + e.message); });
        } else if (HX.log) {
          HX.log('mock', 'track_connect_input ' + JSON.stringify({ track_id: String(t.id), port, exclusive: true }));
        }
      } else if (nextFrom === 'none') {
        t.input = '';
        if (connected && (!HX.mcp.has || HX.mcp.has('track_disconnect_input'))) {
          await HX.mcp.call('track_disconnect_input', {
            track_id: String(t.id),
          }).catch((e) => { HX.log && HX.log('err', 'track_disconnect_input · ' + e.message); });
        } else if (HX.log) {
          HX.log('mock', 'track_disconnect_input ' + JSON.stringify({ track_id: String(t.id) }));
        }
      } else if (nextFrom === 'default') {
        const firstHw = hwAudioInputs[0] && hwAudioInputs[0].port;
        if (firstHw && connected && (!HX.mcp.has || HX.mcp.has('track_connect_input'))) {
          t.input = firstHw;
          await HX.mcp.call('track_connect_input', {
            track_id: String(t.id),
            port: firstHw,
            exclusive: true,
          }).catch((e) => { HX.log && HX.log('err', 'track_connect_input · ' + e.message); });
        } else if (HX.log) {
          HX.log('mock', 'io_routing_source ' + JSON.stringify({ route_id: t.id, audioFrom: nextFrom }));
        }
      } else {
        if (prevFrom.startsWith('port:') && connected && (!HX.mcp.has || HX.mcp.has('track_disconnect_input'))) {
          await HX.mcp.call('track_disconnect_input', {
            track_id: String(t.id),
            port: prevFrom.slice(5),
          }).catch(() => {});
        }
        if (HX.log) {
          HX.log('mock', 'io_routing_source ' + JSON.stringify({ route_id: t.id, audioFrom: nextFrom }));
        }
      }
    }

    const prevMidiFrom = (before && before.midiFrom) || 'all';
    const nextMidiFrom = (after && after.midiFrom) || 'all';
    if (nextMidiFrom !== prevMidiFrom) {
      if (nextMidiFrom.startsWith('midi:')) {
        const port = nextMidiFrom.slice(5);
        if (connected && (!HX.mcp.has || HX.mcp.has('midi_track_connect_input'))) {
          await HX.mcp.call('midi_track_connect_input', {
            track_id: String(t.id),
            port,
            exclusive: true,
          }).catch((e) => { HX.log && HX.log('err', 'midi_track_connect_input · ' + e.message); });
        } else if (HX.log) {
          HX.log('mock', 'midi_track_connect_input ' + JSON.stringify({ track_id: String(t.id), port, exclusive: true }));
        }
      } else if (nextMidiFrom === 'none') {
        if (connected && (!HX.mcp.has || HX.mcp.has('midi_track_disconnect_input'))) {
          await HX.mcp.call('midi_track_disconnect_input', {
            track_id: String(t.id),
          }).catch((e) => { HX.log && HX.log('err', 'midi_track_disconnect_input · ' + e.message); });
        } else if (HX.log) {
          HX.log('mock', 'midi_track_disconnect_input ' + JSON.stringify({ track_id: String(t.id) }));
        }
      } else if (nextMidiFrom === 'computer-kbd') {
        if (connected && (!HX.mcp.has || HX.mcp.has('midi_virtual_route'))) {
          await HX.mcp.call('midi_virtual_route', {
            track_id: String(t.id),
          }).catch((e) => { HX.log && HX.log('err', 'midi_virtual_route · ' + e.message); });
        } else if (HX.log) {
          HX.log('mock', 'midi_virtual_route ' + JSON.stringify({ track_id: String(t.id) }));
        }
      }
    }
  }

  /* ── HX.commit / opHandlers integration (undoable in Demo and Live) ── */
  HX.opHandlers = HX.opHandlers || {};
  HX.opHandlers.ioRouting = {
    storeOwned: true,
    get: (op) => IO.getState(HX.track(op.trackId)),
    apply: (op, v) => {
      const t = HX.track(op.trackId);
      if (!t) return;
      t.ioRouting = Object.assign(defaultState(t), v || {});
      HX.emit('io-routing', t);
    },
  };

  if (HX.describeOp) {
    const describe0 = HX.describeOp;
    HX.describeOp = function (op) {
      if (op.param !== 'ioRouting') return describe0(op);
      const before = op.before || {};
      const after = op.after || {};
      if (after.audioFrom && after.audioFrom !== before.audioFrom) {
        if (after.audioFrom.startsWith('port:')) {
          return { tool: 'track_connect_input', args: { track_id: String(op.trackId), port: after.audioFrom.slice(5), exclusive: true } };
        }
        if (after.audioFrom === 'none') {
          return { tool: 'track_disconnect_input', args: { track_id: String(op.trackId) } };
        }
      }
      if (after.midiFrom && after.midiFrom !== before.midiFrom) {
        if (after.midiFrom.startsWith('midi:')) {
          return { tool: 'midi_track_connect_input', args: { track_id: String(op.trackId), port: after.midiFrom.slice(5), exclusive: true } };
        }
        if (after.midiFrom === 'none') {
          return { tool: 'midi_track_disconnect_input', args: { track_id: String(op.trackId) } };
        }
      }
      if (after.audioTo === 'sends-only') {
        return { tool: 'route_disconnect_output', args: { route_id: op.trackId, target: 'sends-only' } };
      }
      return { tool: 'route_connect_output', args: { route_id: op.trackId, target: after.audioTo || 'master' } };
    };
  }

  function hookLive() {
    const L = HX.liveEngine;
    if (!L || L._ioRoutingHooked) return;
    const prev = L.send;
    L.send = function (op, value) {
      if (op.param !== 'ioRouting') return prev.apply(this, arguments);
      const t = HX.track(op.trackId);
      return applyEngineRouting(t, op.before, value);
    };
    L._ioRoutingHooked = true;
  }
  hookLive();
  HX.on('live', () => {
    hookLive();
    IO.refreshPorts();
  });
  HX.on('session', () => {
    if (isConnected() && (!hwAudioHydrated || !hwMidiHydrated)) {
      IO.refreshPorts();
    }
  });
  HX.on('midi-ports', () => { HX.emit('io-routing'); });

  IO.setRouting = function (t, patch, label) {
    if (!t || t.isMaster) return Promise.resolve();
    const before = IO.getState(t);
    const after = Object.assign({}, before, patch || {});
    if (JSON.stringify(before) === JSON.stringify(after)) return Promise.resolve();
    const desc = label || (t.name + ' I/O routing');
    return HX.commit(desc, [{ trackId: t.id, param: 'ioRouting', before, after }]);
  };

  /* ── UI helpers for Mixer view ── */
  IO.renderToggleButton = function () {
    const btn = h('button.mx-io-toggle' + (visible ? '.on' : ''), {
      type: 'button',
      id: 'btnMixerIO',
      'aria-pressed': String(visible),
      'aria-label': 'Toggle Mixer I-O routing section',
      'data-info': 'Show / hide Mixer I-O routing (Audio To, Resampling, MIDI To / Channel)',
      onclick: () => IO.toggle(),
    }, 'I-O');
    return btn;
  };

  function makeSelect(cls, ariaLabel, info, options, current, onChange) {
    const sel = h('select.io-sel' + (cls ? '.' + cls : ''), {
      'aria-label': ariaLabel,
      'data-info': info,
      onclick: (e) => e.stopPropagation(),
      onpointerdown: (e) => e.stopPropagation(),
    });
    options.forEach((opt) => {
      const o = h('option', { value: opt.value }, opt.label);
      if (opt.value === current) o.selected = true;
      sel.append(o);
    });
    sel.addEventListener('change', (e) => {
      e.stopPropagation();
      onChange(sel.value);
    });
    return sel;
  }

  IO.renderSection = function (t) {
    if (!visible || !t || t.isMaster) return null;
    const st = IO.getState(t);
    const sec = h('div.s-sec.s-io', { 'data-io-track': t.id });

    if (t.kind === 'midi') {
      const midiFrom = makeSelect(
        'io-midi-from',
        t.name + ' MIDI From',
        'MIDI input source for ' + t.name,
        IO.listMidiFromOptions(t),
        st.midiFrom,
        (val) => IO.setRouting(t, { midiFrom: val }, t.name + ' MIDI From')
      );
      const midiTo = makeSelect(
        'io-midi-to',
        t.name + ' MIDI To',
        'MIDI output destination for ' + t.name,
        IO.listMidiToOptions(t),
        st.midiTo,
        (val) => IO.setRouting(t, { midiTo: val }, t.name + ' MIDI To')
      );
      const midiCh = makeSelect(
        'io-midi-ch',
        t.name + ' MIDI Channel',
        'MIDI output channel for ' + t.name,
        IO.listMidiChannelOptions(),
        st.midiChannel,
        (val) => IO.setRouting(t, { midiChannel: val }, t.name + ' MIDI Ch ' + val)
      );
      sec.append(
        h('div.io-row', null, h('span.io-lbl', null, 'M-In'), midiFrom),
        h('div.io-row', null, h('span.io-lbl', null, 'M-To'), midiTo),
        h('div.io-row', null, h('span.io-lbl', null, 'Ch'), midiCh)
      );
    } else if (!t.isReturn) {
      const audioFromOpts = IO.listAudioFromOptions(t);
      const audioFrom = makeSelect(
        'io-audio-from',
        t.name + ' Audio From',
        'Audio input source for ' + t.name + ' (Ext. In, hardware input, Resampling, or No Input)',
        audioFromOpts,
        st.audioFrom,
        (val) => {
          const opt = IO.listAudioFromOptions(t).find((x) => x.value === val);
          IO.setRouting(t, { audioFrom: val }, t.name + ' From ' + (opt ? opt.label : val));
        }
      );
      sec.append(h('div.io-row', null, h('span.io-lbl', null, 'From'), audioFrom));
    }

    const audioTo = makeSelect(
      'io-audio-to',
      t.name + ' Audio To',
      'Audio output routing for ' + t.name + ' (Master, Bus/Group, or Sends Only)',
      IO.listAudioToOptions(t),
      st.audioTo,
      (val) => {
        const opt = IO.listAudioToOptions(t).find((x) => x.value === val);
        IO.setRouting(t, { audioTo: val }, t.name + ' → ' + (opt ? opt.label : val));
      }
    );
    sec.append(h('div.io-row', null, h('span.io-lbl', null, 'To'), audioTo));
    return sec;
  };
})();
