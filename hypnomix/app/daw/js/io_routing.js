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
  let hwMidiOutputs = [];
  let hwMidiHydrated = false;
  let refreshAudioPromise = null;
  let refreshMidiPromise = null;

  IO.AUDIO_FROM_TAPS = [
    { value: 'pre_fx', label: 'Pre FX' },
    { value: 'post_fx', label: 'Post FX' },
    { value: 'post_mixer', label: 'Post Mixer' },
  ];

  const isConnected = () => !!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function');
  const hasTool = (name) => isConnected() && (typeof HX.mcp.has !== 'function' || !!HX.mcp.has(name));
  const hasDeclaredTool = (name) => {
    if (!isConnected()) return false;
    if (Array.isArray(HX.mcp.tools)) return HX.mcp.tools.includes(name);
    return typeof HX.mcp.has === 'function' && !!HX.mcp.has(name);
  };

  /* the practice song shows every menu; with an engine, only what it has a command for */
  const canDo = (...names) => !isConnected() || names.some(hasDeclaredTool);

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

  function parseMidiPorts(res, wantDir) {
    let raw = [];
    if (Array.isArray(res)) {
      raw = res;
    } else if (res && typeof res === 'object') {
      if (wantDir === 'output') {
        raw = Array.isArray(res.outputs) ? res.outputs : (Array.isArray(res.ports) ? res.ports : []);
      } else {
        raw = Array.isArray(res.inputs) ? res.inputs : (Array.isArray(res.ports) ? res.ports : []);
      }
    }
    if (!Array.isArray(raw)) return [];
    const out = [];
    const seen = new Set();
    raw.forEach((item) => {
      if (typeof item === 'object' && item && item.direction) {
        const dir = String(item.direction).toLowerCase();
        if (wantDir === 'input' && dir === 'output') return;
        if (wantDir === 'output' && dir === 'input') return;
      }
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
  IO.getMidiOutputs = () => hwMidiOutputs.map((p) => Object.assign({}, p));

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
      const had = hwMidiInputs.length > 0 || hwMidiOutputs.length > 0 || hwMidiHydrated;
      hwMidiInputs = [];
      hwMidiOutputs = [];
      hwMidiHydrated = false;
      if (had) HX.emit('io-routing');
      return Promise.resolve([]);
    }
    const tool = hasTool('midi_ports_list')
      ? 'midi_ports_list'
      : (hasTool('midi_list_ports') ? 'midi_list_ports' : null);
    if (!tool) {
      return Promise.resolve(hwMidiInputs.slice());
    }
    if (refreshMidiPromise) return refreshMidiPromise;
    const p = HX.mcp.call(tool, {}, { quiet: true })
      .then((res) => {
        const nextIn = parseMidiPorts(res, 'input');
        const nextOut = parseMidiPorts(res, 'output');
        const changed = !hwMidiHydrated
          || JSON.stringify(nextIn) !== JSON.stringify(hwMidiInputs)
          || JSON.stringify(nextOut) !== JSON.stringify(hwMidiOutputs);
        hwMidiInputs = nextIn;
        hwMidiOutputs = nextOut;
        hwMidiHydrated = true;
        if (changed) HX.emit('io-routing');
        return nextIn.slice();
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
      audioFromTap: 'post_fx',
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

  IO.listAudioFromTapOptions = function () {
    return IO.AUDIO_FROM_TAPS.map((x) => Object.assign({}, x));
  };

  IO.listTrackAudioFromOptions = function (t) {
    const opts = [];
    const sess = S.session;
    if (!sess) return opts;
    const selfId = t && t.id;
    const seen = new Set();
    const addSrc = (x, prefix) => {
      if (!x || x.id === selfId || x.isMaster || seen.has(x.id)) return;
      seen.add(x.id);
      opts.push({
        value: 'track:' + x.id,
        label: (prefix ? prefix + ' ' : '') + (x.name || x.id),
        trackId: x.id,
      });
    };
    (sess.tracks || []).forEach((x) => addSrc(x, x && x.isGroup ? 'Grp:' : ''));
    (sess.returns || []).forEach((b) => addSrc(b, 'Bus:'));
    return opts;
  };

  IO.listAudioFromOptions = function (t, optsArg) {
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
    const otherAudioCount = (S.session && Array.isArray(S.session.tracks))
      ? S.session.tracks.filter((x) => x && x.id !== (t && t.id) && !x.isMaster && x.kind !== 'midi').length
      : 0;
    const includeTrackSources = !!(
      (optsArg && optsArg.includeTracks) ||
      isConnected() ||
      hwAudioHydrated ||
      otherAudioCount > 0 ||
      (t && t.ioRouting && String(t.ioRouting.audioFrom || '').startsWith('track:'))
    );
    if (includeTrackSources) {
      IO.listTrackAudioFromOptions(t).forEach((o) => opts.push(o));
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
        opts.push({ value: 'bus:' + b.id, label: (prefix ? prefix + ' ' : '') + (b.name || b.id) });
      };
      // Group buses (if HX.groups is present)
      if (HX.groups) {
        try {
          const groupList = Array.isArray(HX.groups.list)
            ? HX.groups.list
            : (typeof HX.groups.all === 'function' ? (HX.groups.all() || []) : []);
          groupList.forEach((g) => {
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
    const seen = new Set();
    const addPort = (portVal, label) => {
      if (!portVal || seen.has(portVal)) return;
      seen.add(portVal);
      opts.push({ value: 'midi:' + portVal, label: label || portVal, port: portVal });
    };
    if (HX.midiMap && typeof HX.midiMap.getPorts === 'function') {
      try {
        const snap = HX.midiMap.getPorts();
        const outs = (snap && Array.isArray(snap.outputs)) ? snap.outputs : [];
        outs.forEach((p) => {
          const key = (p && (p.name || p.id)) || '';
          const lbl = (p && (p.prettyName || p.pretty_name || p.name || p.id)) || key;
          if (key) addPort(key, lbl);
        });
      } catch (e) {}
    }
    hwMidiOutputs.forEach((p) => {
      if (p && p.port) addPort(p.port, p.label || p.port);
    });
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

  async function getTrackIo(t) {
    if (!t || !isConnected() || !t.real || !hasDeclaredTool('track_get_io')) return null;
    try {
      return await HX.mcp.call('track_get_io', { track_id: String(t.id) }, { quiet: true });
    } catch (e) {
      return null;
    }
  }

  async function disconnectAllAudioInputs(t, ioSnap) {
    if (!isConnected() || !t || !t.real) return;
    if (!hasTool('track_disconnect_input')) {
      if (HX.toast) HX.toast('This engine can not switch the input of a track off', 3400);
      return;
    }
    const io = ioSnap || await getTrackIo(t);
    const inputs = io && Array.isArray(io.inputs) ? io.inputs : null;
    const chCount = inputs ? inputs.length : Math.max(2, Number(t.inputChannels) || 2);
    for (let ch = 0; ch < chCount; ch++) {
      if (inputs && (!Array.isArray(inputs[ch]) || inputs[ch].length === 0)) continue;
      await HX.mcp.call('track_disconnect_input', {
        track_id: String(t.id),
        channel: ch,
      }).catch((e) => { HX.log && HX.log('err', 'track_disconnect_input ch' + ch + ' · ' + e.message); });
    }
    if (hasDeclaredTool('track_get_io')) {
      const afterIo = await getTrackIo(t);
      const afterInputs = afterIo && Array.isArray(afterIo.inputs) ? afterIo.inputs : null;
      if (afterInputs) {
        for (let ch = 0; ch < afterInputs.length; ch++) {
          const ports = Array.isArray(afterInputs[ch]) ? afterInputs[ch] : [];
          for (const p of ports) {
            if (!p) continue;
            await HX.mcp.call('track_disconnect_input', {
              track_id: String(t.id),
              channel: ch,
              port: String(p),
            }).catch(() => {});
          }
        }
      }
    }
  }

  function detectClientPrefix(io) {
    const allPorts = []
      .concat(...((io && io.inputs) || []))
      .concat(...((io && io.outputs) || []));
    for (const p of allPorts) {
      const match = /^([^:/]+:)[^/]+\/(?:audio_in|audio_out) \d+$/.exec(String(p || ''));
      if (match) return match[1];
    }
    return CLIENT_PREFIX;
  }

  async function applyEngineRouting(t, before, after) {
    if (!t) return;
    const prevTo = (before && before.audioTo) || 'master';
    const nextTo = (after && after.audioTo) || 'master';
    const connected = !!(HX.mcp && HX.mcp.connected && t.real);

    if (nextTo !== prevTo) {
      /* a refused connect/disconnect used to be swallowed: the strip then showed a route the engine never made */
      let routeErr = null;
      const noteRouteErr = (tool) => (e) => {
        if (!routeErr) routeErr = (e && e.message) || String(e || tool + ' failed');
        if (HX.log) HX.log('err', 'io_routing ' + tool + ' · ' + ((e && e.message) || e));
      };
      if (nextTo === 'sends-only') {
        const oldPorts = targetPortsFor(prevTo) || targetPortsFor('master');
        if (connected && hasTool('route_disconnect_output')) {
          for (let ch = 0; ch < 2; ch++) {
            await HX.mcp.call('route_disconnect_output', {
              route_id: t.id,
              channel: ch,
              port: oldPorts[ch],
            }).catch(noteRouteErr('route_disconnect_output'));
          }
        } else if (connected && t.real) {
          routeErr = 'this engine has no route_disconnect_output';
        } else if (HX.log) {
          HX.log('mock', 'route_disconnect_output ' + JSON.stringify({ route_id: t.id, target: 'sends-only' }));
        }
      } else {
        const ports = targetPortsFor(nextTo);
        if (ports && connected && hasTool('route_connect_output')) {
          for (let ch = 0; ch < 2; ch++) {
            await HX.mcp.call('route_connect_output', {
              route_id: t.id,
              channel: ch,
              port: ports[ch],
              exclusive: true,
            }).catch(noteRouteErr('route_connect_output'));
          }
        } else if (ports && connected && t.real) {
          routeErr = 'this engine has no route_connect_output';
        } else if (HX.log) {
          HX.log('mock', 'route_connect_output ' + JSON.stringify({ route_id: t.id, target: nextTo, ports }));
        }
      }
      if (routeErr && HX.toast) HX.toast('Audio To routing failed for ' + (t.name || t.id) + ': ' + routeErr, 3600);
    }

    const prevFrom = (before && before.audioFrom) || 'default';
    const nextFrom = (after && after.audioFrom) || 'default';
    const prevTap = (before && before.audioFromTap) || 'post_fx';
    const nextTap = (after && after.audioFromTap) || 'post_fx';
    if (nextFrom !== prevFrom || (nextFrom.startsWith('track:') && nextTap !== prevTap)) {
      if (nextFrom.startsWith('track:')) {
        const srcId = nextFrom.slice(6);
        const srcTrack = HX.track && HX.track(srcId);
        if (connected) {
          if (hasDeclaredTool('track_set_audio_from')) {
            await HX.mcp.call('track_set_audio_from', {
              track_id: String(t.id),
              source_track_id: String(srcId),
              tap: nextTap,
            }).catch((e) => {
              HX.log && HX.log('err', 'track_set_audio_from · ' + e.message);
              if (HX.toast) HX.toast('Track-to-track audio routing failed: ' + e.message, 3600);
            });
          } else if (srcTrack && hasTool('track_connect_input')) {
            const io = await getTrackIo(t);
            await disconnectAllAudioInputs(t, io);
            const prefix = detectClientPrefix(io);
            const p0 = prefix + srcTrack.name + '/audio_out 1';
            const p1 = prefix + srcTrack.name + '/audio_out 2';
            try {
              await HX.mcp.call('track_connect_input', {
                track_id: String(t.id),
                channel: 0,
                port: p0,
                exclusive: true,
              });
              await HX.mcp.call('track_connect_input', {
                track_id: String(t.id),
                channel: 1,
                port: p1,
                exclusive: true,
              }).catch(() => {});
              t.input = p0;
            } catch (e) {
              HX.log && HX.log('err', 'track_connect_input (track-to-track) · ' + e.message);
              if (HX.toast) HX.toast('Track-to-track audio routing failed: ' + e.message, 3600);
            }
          } else if (HX.toast) {
            HX.toast('This engine can not change where a track gets its sound from', 3400);
          }
        } else if (HX.log) {
          HX.log('mock', 'track_set_audio_from ' + JSON.stringify({ track_id: String(t.id), source_track_id: String(srcId), tap: nextTap }));
        }
      } else if (nextFrom.startsWith('port:')) {
        const port = nextFrom.slice(5);
        t.input = port;
        if (connected) {
          if (hasTool('track_connect_input')) {
            const io = await getTrackIo(t);
            const inputs = io && Array.isArray(io.inputs) ? io.inputs : null;
            const chCount = inputs ? inputs.length : Math.max(2, Number(t.inputChannels) || 2);
            if (hasTool('track_disconnect_input')) {
              for (let ch = 1; ch < chCount; ch++) {
                if (inputs && (!Array.isArray(inputs[ch]) || inputs[ch].length === 0)) continue;
                await HX.mcp.call('track_disconnect_input', {
                  track_id: String(t.id),
                  channel: ch,
                }).catch(() => {});
              }
            }
            await HX.mcp.call('track_connect_input', {
              track_id: String(t.id),
              channel: 0,
              port,
              exclusive: true,
            }).catch((e) => {
              HX.log && HX.log('err', 'track_connect_input · ' + e.message);
              if (HX.toast) HX.toast('Input routing failed: ' + e.message, 3600);
            });
          } else if (HX.toast) {
            HX.toast('This engine can not change where a track gets its sound from', 3400);
          }
        } else if (HX.log) {
          HX.log('mock', 'track_connect_input ' + JSON.stringify({ track_id: String(t.id), channel: 0, port, exclusive: true }));
        }
      } else if (nextFrom === 'none') {
        t.input = '';
        if (connected) {
          await disconnectAllAudioInputs(t);
        } else if (HX.log) {
          HX.log('mock', 'track_disconnect_input ' + JSON.stringify({ track_id: String(t.id), channel: 'all' }));
        }
      } else if (nextFrom === 'default') {
        if (connected) {
          if (!hwAudioHydrated && hasDeclaredTool('io_list_hardware')) {
            await IO.refreshHardwareInputs();
          }
          const firstHw = hwAudioInputs[0] && hwAudioInputs[0].port;
          const secondHw = hwAudioInputs[1] && hwAudioInputs[1].port;
          if (firstHw && hasTool('track_connect_input')) {
            const io = await getTrackIo(t);
            const inputs = io && Array.isArray(io.inputs) ? io.inputs : null;
            const chCount = inputs ? inputs.length : Math.max(2, Number(t.inputChannels) || 2);
            t.input = firstHw;
            await HX.mcp.call('track_connect_input', {
              track_id: String(t.id),
              channel: 0,
              port: firstHw,
              exclusive: true,
            }).catch((e) => { HX.log && HX.log('err', 'track_connect_input · ' + e.message); });
            if (chCount >= 2 && secondHw) {
              await HX.mcp.call('track_connect_input', {
                track_id: String(t.id),
                channel: 1,
                port: secondHw,
                exclusive: true,
              }).catch(() => {});
            } else if (chCount >= 2 && hasTool('track_disconnect_input')) {
              await HX.mcp.call('track_disconnect_input', {
                track_id: String(t.id),
                channel: 1,
              }).catch(() => {});
            }
            if (chCount > 2 && hasTool('track_disconnect_input')) {
              for (let ch = 2; ch < chCount; ch++) {
                await HX.mcp.call('track_disconnect_input', { track_id: String(t.id), channel: ch }).catch(() => {});
              }
            }
          } else if (hasTool('track_connect_input')) {
            if (HX.toast) HX.toast('No hardware audio input ports detected', 3200);
          } else if (HX.toast) {
            HX.toast('This engine can not change where a track gets its sound from', 3400);
          }
        } else if (HX.log) {
          HX.log('mock', 'io_routing_source ' + JSON.stringify({ route_id: t.id, audioFrom: nextFrom }));
        }
      } else if (nextFrom === 'resampling') {
        if (connected) {
          const io = await getTrackIo(t);
          await disconnectAllAudioInputs(t, io);
          t.input = '';
          const loopbackPorts = hwAudioInputs
            .map((p) => p && p.port)
            .filter((p) => p && /(resample|loopback|master.*out)/i.test(p));
          let routed = false;
          let errMsg = '';
          if (hasTool('track_connect_input')) {
            let candPorts = loopbackPorts.slice(0, 2);
            if (!candPorts.length && S.session && S.session.master && nextTo !== 'master') {
              const m = S.session.master;
              const mName = m.name || 'Master';
              const prefix = detectClientPrefix(io);
              candPorts = [prefix + mName + '/audio_out 1', prefix + mName + '/audio_out 2'];
            }
            if (candPorts.length) {
              try {
                await HX.mcp.call('track_connect_input', {
                  track_id: String(t.id),
                  channel: 0,
                  port: candPorts[0],
                  exclusive: true,
                });
                if (candPorts[1]) {
                  await HX.mcp.call('track_connect_input', {
                    track_id: String(t.id),
                    channel: 1,
                    port: candPorts[1],
                    exclusive: true,
                  }).catch(() => {});
                }
                t.input = candPorts[0];
                routed = true;
              } catch (e) {
                errMsg = (e && e.message) || String(e);
                await disconnectAllAudioInputs(t);
              }
            }
          }
          if (!routed) {
            const reason = nextTo === 'master'
              ? 'Resampling requires Audio To set to Sends Only (or a non-master bus) or a hardware loopback port; inputs disconnected.'
              : (errMsg
                ? ('Resampling unavailable on this engine (' + errMsg + '); inputs disconnected.')
                : 'No resampling loopback port available on this engine; hardware inputs disconnected.');
            t.ioRouting = Object.assign(defaultState(t), after, { audioFrom: 'none' });
            HX.emit('io-routing', t);
            if (HX.log) HX.log('err', 'resampling · ' + reason);
            if (HX.toast) HX.toast(reason, 4200);
          }
        } else if (HX.log) {
          HX.log('mock', 'io_routing_source ' + JSON.stringify({ route_id: t.id, audioFrom: nextFrom }));
        }
      } else {
        if (connected) await disconnectAllAudioInputs(t);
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
          }).catch((e) => {
            HX.log && HX.log('err', 'midi_track_connect_input · ' + e.message);
            if (HX.toast) HX.toast('MIDI input routing failed: ' + e.message, 3600);
          });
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
        if (connected && prevMidiFrom === 'computer-kbd' && hasDeclaredTool('midi_virtual_route')) {
          await HX.mcp.call('midi_virtual_route', { track_id: '' }).catch(() => {});
        }
      } else if (nextMidiFrom === 'computer-kbd') {
        if (connected && (!HX.mcp.has || HX.mcp.has('midi_virtual_route'))) {
          await HX.mcp.call('midi_virtual_route', {
            track_id: String(t.id),
          }).catch((e) => { HX.log && HX.log('err', 'midi_virtual_route · ' + e.message); });
        } else if (HX.log) {
          HX.log('mock', 'midi_virtual_route ' + JSON.stringify({ track_id: String(t.id) }));
        }
      } else if (nextMidiFrom === 'all') {
        if (connected) {
          if (!hwMidiHydrated && (hasDeclaredTool('midi_ports_list') || hasDeclaredTool('midi_list_ports'))) {
            await IO.refreshMidiInputs();
          }
          if (hwMidiInputs.length && hasTool('midi_track_connect_input')) {
            for (let i = 0; i < hwMidiInputs.length; i++) {
              await HX.mcp.call('midi_track_connect_input', {
                track_id: String(t.id),
                port: hwMidiInputs[i].port,
                exclusive: i === 0,
              }).catch(() => {});
            }
          }
        } else if (HX.log) {
          HX.log('mock', 'midi_track_connect_input ' + JSON.stringify({ track_id: String(t.id), port: 'all' }));
        }
      } else if (nextMidiFrom.startsWith('track:')) {
        const srcTrack = HX.track && HX.track(nextMidiFrom.slice(6));
        if (connected && srcTrack && hasTool('midi_track_connect_input')) {
          const io = await getTrackIo(t);
          const port = detectClientPrefix(io) + srcTrack.name + '/midi_out 1';
          await HX.mcp.call('midi_track_connect_input', {
            track_id: String(t.id),
            port,
            exclusive: true,
          }).catch((e) => {
            HX.log && HX.log('err', 'midi_track_connect_input · ' + e.message);
            if (HX.toast) HX.toast('Track-to-track MIDI input is not available on this engine: ' + e.message, 3600);
          });
        } else if (HX.log) {
          HX.log('mock', 'midi_track_connect_input ' + JSON.stringify({ track_id: String(t.id), fromTrack: nextMidiFrom.slice(6) }));
        }
      }
    }

    const prevMidiTo = (before && before.midiTo) || 'none';
    const nextMidiTo = (after && after.midiTo) || 'none';
    if (nextMidiTo !== prevMidiTo) {
      if (connected) {
        if (nextMidiTo === 'none') {
          if (hasDeclaredTool('midi_track_disconnect_output')) {
            await HX.mcp.call('midi_track_disconnect_output', {
              track_id: String(t.id),
            }).catch((e) => {
              HX.log && HX.log('err', 'midi_track_disconnect_output · ' + e.message);
              if (HX.toast) HX.toast('MIDI output routing failed: ' + e.message, 3600);
            });
          } else {
            const msg = 'The notes of this track play its own instrument.';
            if (HX.log) HX.log('info', 'midi_to · ' + msg);
            if (HX.toast) HX.toast(msg, 3600);
          }
        } else if (hasDeclaredTool('midi_track_connect_output')) {
          const outArgs = nextMidiTo.startsWith('midi:')
            ? { track_id: String(t.id), port: nextMidiTo.slice(5), target: nextMidiTo, exclusive: true }
            : { track_id: String(t.id), target: nextMidiTo };
          await HX.mcp.call('midi_track_connect_output', outArgs).catch((e) => {
            HX.log && HX.log('err', 'midi_track_connect_output · ' + e.message);
            if (HX.toast) HX.toast('MIDI output routing failed: ' + e.message, 3600);
          });
        } else {
          const targetTrack = nextMidiTo.startsWith('track:') ? (HX.track && HX.track(nextMidiTo.slice(6))) : null;
          const targetName = targetTrack ? targetTrack.name : nextMidiTo;
          const msg = 'This engine can not send the notes on to ' + targetName + '. They play the instrument on this track.';
          if (HX.log) HX.log('info', 'midi_to · ' + msg);
          if (HX.toast) HX.toast(msg, 3600);
        }
      } else if (HX.log) {
        HX.log('mock', 'midi_track_set_output ' + JSON.stringify({ track_id: String(t.id), midiTo: nextMidiTo }));
      }
    }

    const prevMidiCh = (before && before.midiChannel) || 'all';
    const nextMidiCh = (after && after.midiChannel) || 'all';
    if (nextMidiCh !== prevMidiCh) {
      if (connected) {
        const chTool = hasDeclaredTool('midi_track_set_channel')
          ? 'midi_track_set_channel'
          : (hasDeclaredTool('midi_track_set_output_channel') ? 'midi_track_set_output_channel' : null);
        if (chTool) {
          await HX.mcp.call(chTool, {
            track_id: String(t.id),
            channel: nextMidiCh === 'all' ? 'all' : Number(nextMidiCh),
          }).catch((e) => {
            HX.log && HX.log('err', chTool + ' · ' + e.message);
            if (HX.toast) HX.toast('MIDI channel routing failed: ' + e.message, 3600);
          });
        } else {
          const chLbl = nextMidiCh === 'all' ? 'All' : ('Ch ' + nextMidiCh);
          const msg = 'This engine can not set one MIDI channel for the whole track (' + chLbl + ').';
          if (HX.log) HX.log('info', 'midi_channel · ' + msg);
          if (HX.toast) HX.toast(msg, 3600);
        }
      } else if (HX.log) {
        HX.log('mock', 'midi_track_set_channel ' + JSON.stringify({ track_id: String(t.id), channel: nextMidiCh }));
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
      if (after.audioFrom && (after.audioFrom !== before.audioFrom || after.audioFromTap !== before.audioFromTap)) {
        if (after.audioFrom.startsWith('track:')) {
          return { tool: 'track_set_audio_from', args: { track_id: String(op.trackId), source_track_id: after.audioFrom.slice(6), tap: after.audioFromTap || 'post_fx' } };
        }
        if (after.audioFrom.startsWith('port:')) {
          return { tool: 'track_connect_input', args: { track_id: String(op.trackId), channel: 0, port: after.audioFrom.slice(5), exclusive: true } };
        }
        if (after.audioFrom === 'none') {
          return { tool: 'track_disconnect_input', args: { track_id: String(op.trackId), channel: 0 } };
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
      if (after.midiTo && after.midiTo !== before.midiTo) {
        return { tool: 'midi_track_set_output', args: { track_id: String(op.trackId), midiTo: after.midiTo } };
      }
      if (after.midiChannel && after.midiChannel !== before.midiChannel) {
        return { tool: 'midi_track_set_channel', args: { track_id: String(op.trackId), channel: after.midiChannel } };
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
    const nextPatch = Object.assign({}, patch || {});
    /* Prevent Master feedback loop: selecting Resampling while routed to Master auto-switches Audio To → Sends Only */
    if (nextPatch.audioFrom === 'resampling' && nextPatch.audioTo === undefined && (before.audioTo || 'master') === 'master') {
      nextPatch.audioTo = 'sends-only';
    }
    const after = Object.assign({}, before, nextPatch);
    if (JSON.stringify(before) === JSON.stringify(after)) return Promise.resolve();
    const desc = label || (t.name + ' I/O routing');
    return Promise.resolve()
      .then(() => HX.commit(desc, [{ trackId: t.id, param: 'ioRouting', before, after }]))
      .catch((e) => {
        if (HX.log) HX.log('err', 'io_routing ' + desc + ' · ' + ((e && e.message) || e));
        if (HX.toast) HX.toast('Routing change failed: ' + ((e && e.message) || e), 3600);
        HX.emit('io-routing', t);   /* redraw so the selects show the routing the track really has */
        return false;
      });
  };

  /* ── tracks that play to nothing ──
     A song saved by an older version can hold tracks whose group lost its channel: their output goes nowhere, so they are
     silent. When a song opens they are named, and one click connects them to the Master (one Undo). Left alone: a track that
     feeds a sidechain or a return, one that plays to a hardware output, and one that records the Master itself. */
  const Q = { quiet: true };
  const silentOut = (io) => !!(io && Array.isArray(io.outputs) && io.outputs.length && io.outputs.every((x) => !(x || []).length));
  IO.lostTracks = async function () {
    const list = ((S.session && S.session.tracks) || []).filter((t) => t && t.real && !t.isMaster && !t.isReturn);
    const lost = [];
    if (!list.length || !['track_get_io', 'route_connect_output', 'route_disconnect_output'].every(hasDeclaredTool)) return lost;
    for (const t of list) {
      const io = await getTrackIo(t);
      if (silentOut(io) && !/\/audio_out \d/.test(JSON.stringify(io.inputs || []))) lost.push(t);
    }
    if (!lost.length) return lost;
    const keys = new Set(), noChannel = new Set();
    if (hasDeclaredTool('plugin_get_sidechain')) {
      const r = await HX.mcp.call('plugin_get_sidechain', {}, Q);
      ((r && r.sidechains) || []).forEach((x) => (x.sources || []).forEach((k) => keys.add(String(k.trackId))));
    }
    if (hasDeclaredTool('group_list')) {
      const r = await HX.mcp.call('group_list', {}, Q);
      ((r && r.groups) || []).forEach((g) => { if (g.busId == null) (g.members || []).forEach((m) => noChannel.add(String(m.trackId))); });
    }
    const out = [];
    for (const t of lost) {
      const id = String(t.id);
      if (keys.has(id) || ((t.ioRouting || {}).audioTo === 'sends-only')) continue;
      const info = noChannel.has(id) ? null : await HX.mcp.call('track_get_info', { id }, Q);
      if (!info || !(info.sends || []).length) out.push(t);
    }
    return out;
  };

  IO.connectToMain = function (tracks) {
    const ids = tracks.map((t) => String(t.id)), ports = targetPortsFor('master');
    const each = async (tool, call, extra) => {
      for (const id of ids) for (let ch = 0; ch < 2; ch++) await call(tool, Object.assign({ route_id: id, channel: ch, port: ports[ch] }, extra), Q);
    };
    const fill = async (job) => {
      job.takeBack(() => each('route_disconnect_output', HX.mcp.call.bind(HX.mcp)));
      await each('route_connect_output', job.call, { exclusive: true });
      for (const id of ids) if (silentOut(await HX.mcp.call('track_get_io', { track_id: id }, Q))) throw new Error('the engine did not connect it');
    };
    const run = async () => {
      const job = await HX.engineJob.begin();
      if (!job) throw new Error('the engine is not ready');
      try { await fill(job); } catch (e) { await job.drop(); throw e; }
      await job.finish(tracks.length > 1 ? 'Connect ' + tracks.length + ' tracks to the Master' : 'Connect ' + tracks[0].name + ' to the Master', { redo: fill });
    };
    return typeof HX.serial === 'function' ? HX.serial(run) : run();
  };

  let looked = '', lookTimer = 0, told = false;
  async function lookForLost() {
    const key = isConnected() && S.session ? String(S.session.path || S.session.name || '') : '';
    if (!key || key === looked || !HX.showEngineNotice || !HX.engineJob || !HX.engineJob.able()) return;
    if (told) { told = false; HX.showEngineNotice(''); }                               // it was about the song before
    const bar = document.getElementById('engineNotice');
    if (bar && !bar.hidden) { lookTimer = setTimeout(lookForLost, 3000); return; }      // another notice first
    looked = key;
    const lost = await IO.lostTracks().catch(() => []);
    if (!lost.length || String(S.session.path || S.session.name || '') !== key) return;
    const names = lost.map((t) => t.name), many = names.length > 1;
    const who = names.length > 4 ? names.slice(0, 3).join(', ') + ' and ' + (names.length - 3) + ' more tracks' : many ? names.slice(0, -1).join(', ') + ' and ' + names[names.length - 1] : names[0];
    const go = h('button.btn.primary', { type: 'button', onclick: async () => {
      go.disabled = true;
      try {
        await IO.connectToMain(lost);
        told = false;
        HX.showEngineNotice('');
        if (HX.toast) HX.toast((many ? names.length + ' tracks play' : names[0] + ' plays') + ' to the Master again. Undo takes it back.', 3600);
      } catch (e) {
        go.disabled = false;
        if (HX.toast) HX.toast('Could not connect to the Master: ' + ((e && e.message) || e), 4200);
      }
    } }, 'Connect to the Master');
    HX.showEngineNotice(who + ' can not be heard: the output of ' + (many ? 'these tracks' : 'this track') + ' is connected to nothing.', [go], { keep: true });
    told = true;
  }
  HX.on('session', () => { clearTimeout(lookTimer); lookTimer = setTimeout(lookForLost, 1500); });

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
      sec.append(h('div.io-row', null, h('span.io-lbl', null, 'M-In'), midiFrom));
      /* a menu this engine cannot carry out is not shown (one that was set earlier stays, so it can be put back) */
      if (canDo('midi_track_connect_output') || st.midiTo !== 'none') sec.append(h('div.io-row', null, h('span.io-lbl', null, 'M-To'), midiTo));
      if (canDo('midi_track_set_channel', 'midi_track_set_output_channel') || st.midiChannel !== 'all') sec.append(h('div.io-row', null, h('span.io-lbl', null, 'Ch'), midiCh));
    } else if (!t.isReturn) {
      const audioFromOpts = IO.listAudioFromOptions(t);
      const audioFrom = makeSelect(
        'io-audio-from',
        t.name + ' Audio From',
        'Audio input source for ' + t.name + ' (Ext. In, hardware input, track/bus, Resampling, or No Input)',
        audioFromOpts,
        st.audioFrom,
        (val) => {
          const opt = IO.listAudioFromOptions(t).find((x) => x.value === val);
          IO.setRouting(t, { audioFrom: val }, t.name + ' From ' + (opt ? opt.label : val));
        }
      );
      sec.append(h('div.io-row', null, h('span.io-lbl', null, 'From'), audioFrom));
      if (st.audioFrom && st.audioFrom.startsWith('track:') && canDo('track_set_audio_from')) {      // without it the sound is always taken after the effects
        const tapSel = makeSelect(
          'io-audio-tap',
          t.name + ' Audio From Tap',
          'Signal tap point for track-to-track audio input (Pre FX, Post FX, Post Mixer)',
          IO.listAudioFromTapOptions(),
          st.audioFromTap || 'post_fx',
          (val) => IO.setRouting(t, { audioFromTap: val }, t.name + ' Audio Tap ' + val)
        );
        sec.append(h('div.io-row.io-tap-row', null, h('span.io-lbl', null, 'Tap'), tapSel));
      }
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
