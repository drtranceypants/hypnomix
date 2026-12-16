/* HypnoMix · Streaming output: a separate stereo "Stream" bus fed post-fader from Master,
   routed to a chosen hardware output pair, with its own loudness readout, -1 dBTP safety limiter,
   and target picker (-14 / -16 / -23 LUFS, no automatic gain riding). */
(function () {
  'use strict';
  const HX = window.HX || (window.HX = {});
  const BUS_NAME = 'Stream';
  const TARGETS = [-14, -16, -23];
  const LIMITER_CEILING_DB = -1;
  const DEFAULT_PAIRS = [
    { id: 'out:1-2', label: 'Outputs 1–2', ports: ['system:playback_1', 'system:playback_2'] },
    { id: 'out:3-4', label: 'Outputs 3–4', ports: ['system:playback_3', 'system:playback_4'] },
  ];

  let targetLufs = -14;
  try {
    const saved = Number(localStorage.getItem('hx.streamTarget'));
    if (TARGETS.includes(saved)) targetLufs = saved;
  } catch (e) {}

  let hwPairs = DEFAULT_PAIRS.slice();
  let busy = false;

  function isStreamBus(t) {
    /* a bus only: never a track someone named "Stream" */
    return !!(t && !t.isMaster && (t.isStream || ((t.isReturn || t.kind === 'bus') && /^Stream( \d+)?$/i.test(String(t.name || '').trim()))));
  }

  function findBus() {
    const sess = HX.S && HX.S.session;
    if (!sess) return null;
    return (sess.returns || []).find(isStreamBus) || (sess.tracks || []).find(isStreamBus) || null;
  }

  function parseHardwarePairs(res) {
    const raw = Array.isArray(res) ? res
      : (res && (res.outputs || res.playback || res.ports || res.hardwareOutputs)) || [];
    if (!raw.length) return DEFAULT_PAIRS.slice();
    if (raw[0] && Array.isArray(raw[0].ports)) {
      /* an entry with no ports list (or a null one) in an otherwise paired answer is skipped, never a throw */
      const paired = raw.map((p, i) => (p && Array.isArray(p.ports) && p.ports.length ? {
        id: p.id || ('out:' + (i * 2 + 1) + '-' + (i * 2 + 2)),
        label: p.label || p.name || ('Outputs ' + (i * 2 + 1) + '–' + (i * 2 + 2)),
        ports: p.ports.slice(0, 2),
      } : null)).filter(Boolean);
      return paired.length ? paired : DEFAULT_PAIRS.slice();
    }
    const names = raw.map((p) => (typeof p === 'string' ? p : ((p && (p.port || p.name || p.id)) || ''))).filter(Boolean);
    const pairs = [];
    for (let i = 0; i < names.length; i += 2) {
      const l = names[i], r = names[i + 1] || names[i];
      const n1 = i + 1, n2 = i + 2;
      pairs.push({ id: 'out:' + n1 + '-' + n2, label: 'Outputs ' + n1 + '–' + n2, ports: [l, r] });
    }
    return pairs.length ? pairs : DEFAULT_PAIRS.slice();
  }

  function pickLimiter(plugins) {
    const list = (plugins || []).filter((p) => p && p.isEffect !== false && !p.isInstrument);
    return list.find((p) => /hypnomix/i.test(p.name || p.creator || '') && /limit/i.test(p.name || ''))
      || list.find((p) => /\blimiter\b|true\s*peak\s*limit/i.test(p.name || ''))
      || list.find((p) => /limit/i.test((p.name || '') + ' ' + (p.category || '')))
      || null;
  }

  function pickProbe(plugins) {
    const list = plugins || [];
    return list.find((p) => /hypnomix/i.test((p.name || '') + ' ' + (p.creator || '')) && /probe/i.test(p.name || ''))
      || list.find((p) => /\bprobe\b/i.test(p.name || ''))
      || null;
  }

  function findCeilingParam(desc) {
    const ps = ((desc && desc.parameters) || []).filter((p) => p.isControl !== false && p.isInput !== false && !p.isHidden);
    return ps.find((p) => /ceiling|true\s*peak|out.*limit|max\s*level/i.test(p.label || p.name || ''))
      || ps.find((p) => /limit|threshold/i.test(p.label || p.name || ''))
      || null;
  }

  function readLoudness(t) {
    const out = { shortTerm: null, integrated: null, peakDb: null, corr: null, lufsAvailable: false, source: 'meter' };
    if (!t) return out;
    /* the meter stream first: it measures the bus after its limiter and fader, what actually goes out; the Probe
       sits before both, so it is only the fallback */
    if (t._loud) {
      if (isFinite(t._loud.s)) out.shortTerm = t._loud.s;
      if (isFinite(t._loud.i)) out.integrated = t._loud.i;
      if (out.shortTerm != null || out.integrated != null) { out.lufsAvailable = true; out.source = 'stream'; }
    }
    const probe = (t.devices || []).find((d) => /probe/i.test(d.name || '') && d.outs && d.outs.length);
    if (!out.lufsAvailable && probe) {
      /* live.js names a device reading n (its label) */
      const lbl = (o) => o.n || o.name || o.label || '';
      const s = probe.outs.find((o) => /short/i.test(lbl(o)) && /lufs/i.test(lbl(o) + ' ' + (o.unit || '')));
      const ig = probe.outs.find((o) => /integ/i.test(lbl(o)) && /lufs/i.test(lbl(o) + ' ' + (o.unit || '')));
      if (s && isFinite(s.v)) out.shortTerm = s.v;
      if (ig && isFinite(ig.v)) out.integrated = ig.v;
      if (out.shortTerm != null || out.integrated != null) { out.lufsAvailable = true; out.source = 'probe'; }
    }
    if (t._loud && isFinite(t._loud.corr)) out.corr = t._loud.corr;
    const pk = (t._mt && isFinite(t._mt.max)) ? t._mt.max : (t.meter && isFinite(t.meter.pk) ? t.meter.pk : -120);
    out.peakDb = pk;
    return out;
  }

  function fmtVal(v) {
    return (v == null || !isFinite(v) || v <= -70) ? '-∞' : v.toFixed(1);
  }

  function formatMeterText(reading) {
    if (!reading) return 'LUFS not available';
    if (reading.lufsAvailable) {
      let s = 'S ' + fmtVal(reading.shortTerm) + ' · I ' + fmtVal(reading.integrated) + ' LUFS';
      if (reading.corr != null && isFinite(reading.corr)) s += ' · C ' + (reading.corr >= 0 ? '+' : '') + reading.corr.toFixed(2);
      return s;
    }
    return 'Level ' + fmtVal(reading.peakDb) + ' dBFS · LUFS not available';
  }

  function targetDelta(reading, target) {
    const tgt = TARGETS.includes(target) ? target : targetLufs;
    if (!reading || !reading.lufsAvailable) {
      return { ok: false, state: 'none', delta: null, text: 'Target ' + tgt + ' LUFS · LUFS not available' };
    }
    const val = (reading.shortTerm != null && isFinite(reading.shortTerm) && reading.shortTerm > -70)
      ? reading.shortTerm
      : ((reading.integrated != null && isFinite(reading.integrated) && reading.integrated > -70) ? reading.integrated : null);
    if (val == null) {
      return { ok: false, state: 'none', delta: null, text: 'Target ' + tgt + ' LUFS · waiting for audio' };
    }
    const delta = Math.round((val - tgt) * 10) / 10;
    if (Math.abs(delta) <= 0.5) return { ok: true, state: 'on', delta, text: 'On target (' + tgt + ' LUFS)' };
    if (delta > 0.5) return { ok: true, state: 'over', delta, text: '+' + delta.toFixed(1) + ' dB over ' + tgt + ' LUFS' };
    return { ok: true, state: 'under', delta, text: delta.toFixed(1) + ' dB under ' + tgt + ' LUFS' };
  }

  async function listHardwareOutputs() {
    if (HX.mcp && HX.mcp.connected && HX.mcp.has('io_list_hardware')) {
      try {
        const res = await HX.mcp.call('io_list_hardware', { direction: 'output' }, { quiet: true });
        hwPairs = parseHardwarePairs(res);
        return hwPairs;
      } catch (e) { HX.log && HX.log('err', 'io_list_hardware · ' + ((e && e.message) || e)); }
    }
    hwPairs = DEFAULT_PAIRS.slice();
    return hwPairs;
  }

  /* the hardware ports Master plays to now, so the Stream pair is a different one (never Master's own, doubled) */
  async function masterHardware(master) {
    if (!master || !/^[0-9]+$/.test(String(master.id)) || !HX.mcp.has('track_get_io')) return [];
    const io = await HX.mcp.call('track_get_io', { track_id: String(master.id) }, { quiet: true }).catch(() => null);
    return [].concat(...((io && io.outputs) || []).map((c) => (Array.isArray(c) ? c : [])));
  }

  /* one call per channel: route_id, channel, port; exclusive so the bus no longer also feeds Master */
  async function connectPair(busId, ports, exclusive) {
    const res = [];
    for (let ch = 0; ch < 2; ch++) {
      res.push(await HX.mcp.call('route_connect_output', {
        route_id: busId,
        channel: ch,
        port: ports[ch] || ports[0],
        exclusive: exclusive !== false,
      }));
    }
    return res;
  }

  /* the engine names a bus's input ports with its client prefix ("<client>:<bus>/audio_in 1"); the prefix is read
     from a connection the engine just reported (a bus's output starts on Master's input), else the app's own */
  const CLIENT_PREFIX = 'hypnomix:';
  function clientPrefix(results) {
    for (const r of results || []) {
      for (const p of (r && r.previous) || []) {
        const m = /^([^:/]+:)[^/]+\/audio_in \d+$/.exec(String(p));
        if (m) return m[1];
      }
    }
    return CLIENT_PREFIX;
  }
  function busInputPorts(prefix, name) {
    return [prefix + name + '/audio_in 1', prefix + name + '/audio_in 2'];
  }

  function extractInputPorts(io, busName) {
    const name = busName || (io && io.name) || BUS_NAME;
    const fromList = (list) => (list || []).map((x) => {
      if (typeof x === 'string') return x;
      if (x && typeof x === 'object' && !Array.isArray(x)) return x.port || x.name || '';
      if (Array.isArray(x) && typeof x[0] === 'string' && /audio_in/i.test(x[0])) return x[0];
      return '';
    }).filter(Boolean);
    const found = fromList(io && (io.inputPorts || io.input_ports || io.inputs));
    if (found.length >= 2) return found.slice(0, 2);
    return busInputPorts(CLIENT_PREFIX, name);
  }

  async function routeBusOutput(bus, pair) {
    if (!bus || !pair) return;
    bus.streamPair = pair.id;
    if (HX.mcp && HX.mcp.connected && HX.mcp.has('route_connect_output')) {
      await connectPair(bus.id, pair.ports, true);
    } else if (HX.log) {
      HX.log('mock', 'route_connect_output ' + JSON.stringify({ route_id: bus.id, ports: pair.ports }));
    }
    HX.emit && HX.emit('stream-out');
  }

  async function add(pair) {
    if (busy) return findBus();
    const existing = findBus();
    if (existing) return existing;
    busy = true;
    try {
      const pairs = await listHardwareOutputs();
      let chosen = pair || pairs[1] || pairs[0];
      const master = HX.S && HX.S.session && HX.S.session.master;
      if (HX.mcp && HX.mcp.connected) {
        const used = pair ? [] : await masterHardware(master);
        if (used.length) {
          chosen = pairs.find((p) => !p.ports.some((x) => used.includes(x)));
          if (!chosen) throw new Error('every hardware output pair already plays Master: a streaming output needs a pair of its own');
        }
        const added = await HX.mcp.call('buses_add', { type: 'audio', name: BUS_NAME, count: 1, inputChannels: 2, outputChannels: 2 });
        const made = added && added.created && added.created.routes && added.created.routes[0];
        let busId = added && (added.id || (added.ids && added.ids[0]) || (added.bus && added.bus.id) || (made && made.id));
        /* the engine adds a number if the name is taken */
        const busName = (made && made.name) || BUS_NAME;
        if (!busId) {
          const tl = await HX.mcp.call('tracks_list', { includeHidden: false }, { quiet: true });
          const found = ((tl && tl.tracks) || []).find((r) => r.name === BUS_NAME);
          busId = found && found.id;
        }
        if (!busId) throw new Error('the engine did not return the Stream bus');
        let streamInPorts = null;
        let prefix = CLIENT_PREFIX;
        let masterConnected = false;
        try {
          // Order matters: move Stream's output off Master first (exclusive: true) to avoid a feedback loop,
          // then read Stream's input ports and connect Master's output to them (exclusive: false) so Master's
          // own hardware output stays connected.
          if (chosen && HX.mcp.has('route_connect_output')) {
            prefix = clientPrefix(await connectPair(busId, chosen.ports, true));
          }
          if (master && HX.mcp.has('route_connect_output')) {
            streamInPorts = busInputPorts(prefix, busName);
            await connectPair(master.id, streamInPorts, false);
            masterConnected = true;
          }
        } catch (e) {
          // no half-built Stream bus: undo Master's port connections if any, then remove the bus
          if (masterConnected && master && streamInPorts && HX.mcp.has('route_disconnect_output')) {
            for (let ch = 0; ch < 2; ch++) {
              await HX.mcp.call('route_disconnect_output', { route_id: master.id, channel: ch, port: streamInPorts[ch] }).catch(() => {});
            }
          }
          await HX.mcp.call('track_remove', { track_id: busId, confirm: true }).catch(() => {});
          if (HX.liveEngine && HX.liveEngine.refresh) await HX.liveEngine.refresh().catch(() => {});
          throw e;
        }
        let plugins = (HX.liveEngine && HX.liveEngine.plugins) || [];
        if (!plugins.length && HX.mcp.has('plugin_list_available')) {
          const pl = await HX.mcp.call('plugin_list_available', {}, { quiet: true });
          plugins = (pl && pl.plugins) || [];
        }
        const probe = pickProbe(plugins);
        if (probe) {
          await HX.mcp.call('plugin_add_by_plugin_id', { id: busId, pluginId: probe.pluginId }).catch(() => {});
        }
        // Note: plugin_add_by_plugin_id inserts at the engine's default (pre-fader) position;
        // keep the Stream fader at 0 dB or below so the -1 dBTP ceiling holds.
        const lim = pickLimiter(plugins);
        if (lim) {
          const lr = await HX.mcp.call('plugin_add_by_plugin_id', { id: busId, pluginId: lim.pluginId });
          const pix = lr && typeof lr.pluginIndex === 'number' ? lr.pluginIndex : null;
          if (pix != null) {
            const desc = await HX.mcp.call('plugin_get_description', { id: busId, pluginIndex: pix }, { quiet: true }).catch(() => null);
            const cp = findCeilingParam(desc);
            if (cp) {
              await HX.mcp.call('plugin_set_parameter_by_index_value', { id: busId, pluginIndex: pix, parameterIndex: cp.index, value: LIMITER_CEILING_DB }).catch(() => {});
            }
          }
        }
        if (HX.liveEngine && HX.liveEngine.refresh) await HX.liveEngine.refresh();
        const bus = findBus();
        if (bus) {
          if (chosen) bus.streamPair = chosen.id;
          if (streamInPorts) bus.streamInputPorts = streamInPorts;
        }
        HX.toast && HX.toast('Added streaming output (' + chosen.label + ')');
        return bus;
      }
      // Mock session
      const sess = HX.S && HX.S.session;
      if (!sess) throw new Error('no session is open');   /* closed while the outputs were listed */
      if (!Array.isArray(sess.returns)) sess.returns = [];
      const bus = HX.makeMockStreamBus ? HX.makeMockStreamBus(chosen.id) : {
        id: 'stream', name: BUS_NAME, kind: 'bus', isReturn: true, isStream: true,
        color: '#5ba8a0', faderDb: 0, pan: 0, mute: false, solo: false, arm: false,
        streamPair: chosen.id,
        devices: [
          { name: 'Limiter', kind: 'limiter', on: true, params: [{ n: 'Ceiling', v: LIMITER_CEILING_DB, min: -6, max: 0, unit: 'dBTP' }] },
        ],
        sends: [], clips: [],
        meter: { l: -120, r: -120, pk: -120, pkT: 0, clip: false },
      };
      sess.returns.push(bus);
      if (master) {
        if (!Array.isArray(master.sends)) master.sends = [];
        const idxs = master.sends.map((s) => Number(s && s.index)).filter(Number.isFinite);
        const nextIdx = idxs.length ? Math.max(...idxs) + 1 : 0;   /* a send with no index made this NaN */
        master.sends.push({ index: nextIdx, name: BUS_NAME, targetId: bus.id, db: 0, postFader: true });
      }
      HX.log && HX.log('mock', 'buses_add ' + JSON.stringify({ name: BUS_NAME, pair: chosen.ports }));
      HX.emit && HX.emit('session');
      HX.toast && HX.toast('Added streaming output (' + chosen.label + ')');
      return bus;
    } finally {
      busy = false;
    }
  }

  async function remove() {
    if (busy) return false;
    const bus = findBus();
    if (!bus) return false;
    const real = !!(HX.mcp && HX.mcp.connected && bus.real);
    if (HX.confirm && !(await HX.confirm('Remove the Stream bus?', real
      ? 'The engine cannot undo this. The Stream bus, its limiter and its feed from Master go; Master’s own output stays as it is.'
      : 'This is the mock session: nothing leaves this page.', 'Remove stream'))) return false;
    /* while the question was open: a second Remove went ahead, or the bus or session went away */
    if (busy || findBus() !== bus) return false;
    busy = true;
    try {
      const master = HX.S && HX.S.session && HX.S.session.master;
      if (real) {
        if (master && HX.mcp.has('route_disconnect_output')) {
          const ports = bus.streamInputPorts || busInputPorts(CLIENT_PREFIX, bus.name);
          for (let ch = 0; ch < 2; ch++) {
            await HX.mcp.call('route_disconnect_output', { route_id: master.id, channel: ch, port: ports[ch] }).catch(() => {});
          }
        }
        await HX.mcp.call('track_remove', { track_id: bus.id, confirm: true });
        if (HX.liveEngine && HX.liveEngine.refresh) await HX.liveEngine.refresh();
      } else {
        const sess = HX.S && HX.S.session;
        if (!sess) return false;
        sess.returns = (sess.returns || []).filter((t) => t !== bus);
        if (master) master.sends = (master.sends || []).filter((s) => s.targetId !== bus.id && s.name !== BUS_NAME);
        HX.log && HX.log('mock', 'track_remove ' + JSON.stringify({ track_id: bus.id, confirm: true }));
        HX.emit && HX.emit('session');
      }
      HX.toast && HX.toast('Removed streaming output');
      return true;
    } finally {
      busy = false;
    }
  }

  function setTarget(lufs) {
    if (!TARGETS.includes(Number(lufs))) return;
    targetLufs = Number(lufs);
    try { localStorage.setItem('hx.streamTarget', String(targetLufs)); } catch (e) {}
    HX.emit && HX.emit('stream-out');
  }

  /* a connected engine without the io-routing tools gets no Stream button (offline the mock shows it) */
  const NEEDS = ['io_list_hardware', 'buses_add', 'route_connect_output', 'route_disconnect_output'];
  function available() {
    return !(HX.mcp && HX.mcp.connected) || NEEDS.every((n) => HX.mcp.has(n));
  }

  function renderAddButton() {
    /* Live streaming output is disabled in the UI by default unless explicitly enabled in S.ui.enableStreamOut */
    if (!(HX.S && HX.S.ui && HX.S.ui.enableStreamOut)) return null;
    const h = HX.h;
    return h('div.mx-stream-add', null,
      h('button.btn.sm', {
        'data-info': 'Add a separate stereo Stream bus fed post-fader from Master, with loudness meter and -1 dBTP limiter',
        onclick: () => add().catch((e) => HX.toast && HX.toast('Streaming output: ' + ((e && e.message) || e), 4000)),
      }, 'Add streaming output'));
  }

  function mountStrip(t, el, r) {
    const h = HX.h;
    el.classList.add('stream');
    const outSel = h('select.stream-sel', {
      'aria-label': 'Stream hardware output pair',
      'data-info': 'Hardware stereo output pair for the Stream bus (Master output stays unchanged)',
      onchange: (e) => {
        const p = hwPairs.find((x) => x.id === e.target.value);
        if (p) routeBusOutput(t, p).catch((err) => HX.toast && HX.toast('Output routing: ' + err.message, 3600));
      },
    });
    hwPairs.forEach((p) => outSel.append(h('option', { value: p.id, selected: p.id === t.streamPair ? 'selected' : null }, p.label)));

    const tgtSel = h('select.stream-sel', {
      'aria-label': 'Stream loudness target',
      'data-info': 'Loudness target in LUFS (shows how far off you are; no automatic gain riding)',
      onchange: (e) => setTarget(Number(e.target.value)),
    });
    TARGETS.forEach((v) => tgtSel.append(h('option', { value: String(v), selected: v === targetLufs ? 'selected' : null }, v + ' LUFS')));

    const meterTxt = h('div.stream-readout.mono');
    const deltaTxt = h('div.stream-delta.mono');
    const remBtn = h('button.btn.sm.stream-rem', {
      'data-info': 'Disconnect Master’s feed and remove the Stream bus in one click (asks first: not one engine undo step, and removing a bus cannot be undone)',
      onclick: (e) => { e.stopPropagation(); remove().catch((err) => HX.toast && HX.toast('Remove stream: ' + err.message, 3600)); },
    }, 'Remove stream');

    const panel = h('div.s-sec.stream-panel', null, outSel, tgtSel, meterTxt, deltaTxt, remBtn);
    el.append(panel);

    r.streamUpdate = (trk) => {
      const rd = readLoudness(trk);
      const mt = formatMeterText(rd);
      if (meterTxt.textContent !== mt) meterTxt.textContent = mt;
      const td = targetDelta(rd, targetLufs);
      if (deltaTxt.textContent !== td.text) deltaTxt.textContent = td.text;
      deltaTxt.className = 'stream-delta mono ' + td.state;
    };
    r.streamUpdate(t);
  }

  HX.streamOut = {
    BUS_NAME, TARGETS, LIMITER_CEILING_DB, DEFAULT_PAIRS,
    isStreamBus, findBus, parseHardwarePairs, extractInputPorts, pickLimiter, pickProbe, findCeilingParam,
    readLoudness, formatMeterText, targetDelta,
    listHardwareOutputs, routeBusOutput, add, remove, setTarget,
    getTarget: () => targetLufs,
    renderAddButton, mountStrip, available,
  };
})();
