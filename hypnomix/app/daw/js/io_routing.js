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

  IO.isVisible = () => visible;
  IO.setVisible = function (on) {
    const next = !!on;
    if (next === visible) return visible;
    visible = next;
    try { localStorage.setItem(STORE_KEY, visible ? '1' : '0'); } catch (e) {}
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
    return [
      { value: 'default', label: 'Track In' },
      { value: 'resampling', label: 'Resampling' },
    ];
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
      { value: 'none', label: 'No Input' },
    ];
    if (S.session) {
      (S.session.tracks || []).forEach((x) => {
        if (x && x.kind === 'midi' && x.id !== (t && t.id)) {
          opts.push({ value: 'track:' + x.id, label: x.name });
        }
      });
    }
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

    if (after && before && after.audioFrom !== before.audioFrom) {
      if (HX.log) {
        HX.log('mock', 'io_routing_source ' + JSON.stringify({ route_id: t.id, audioFrom: after.audioFrom }));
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
      const after = op.after || {};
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
  HX.on('live', hookLive);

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
      const audioFrom = makeSelect(
        'io-audio-from',
        t.name + ' Audio From',
        'Audio source for ' + t.name + ' (Track In or Resampling)',
        IO.listAudioFromOptions(t),
        st.audioFrom,
        (val) => IO.setRouting(t, { audioFrom: val }, t.name + ' From ' + (val === 'resampling' ? 'Resampling' : 'Track In'))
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
