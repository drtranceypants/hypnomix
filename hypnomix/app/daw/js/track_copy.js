/* HypnoDAW · carries what the engine does to one track or clip over to another one, so the new one sounds the same.

   HX.trackCopy.strip(call, from, to)            effects with their settings, sends, fader, pan, delay, outputs, automation
   HX.trackCopy.clip(call, from, to, opts)       gain, fades, gain line, warp and effects of a clip
   HX.trackCopy.duplicate(track)                 a second track with the same clips
   HX.trackCopy.monoDb(call, id)                 what a one-sided track loses in its pan at the centre (stems make up for it)

   `call` is HX.mcp.call or the call of an engine job (engine_job.js): the job's one Undo takes everything back. The first
   two answer the names of what could not be carried over. Used by the stem splits, Duplicate Track and printed clips. */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});
  const Q = { quiet: true };
  const has = (n) => !Array.isArray(HX.mcp.tools) || !HX.mcp.tools.length || HX.mcp.tools.includes(n);
  const near = (a, b) => Math.abs(Number(a) - Number(b)) <= 1e-6 * Math.max(1, Math.abs(Number(b)));
  const toDb = (x) => 20 * Math.log10(Math.max(1e-10, x));

  /* ---- the pan of a track with one side ----
     the engine plays it 3 dB down in the middle (its pan law); a track with two sides plays untouched there.
     position: 0 is right, 1 is left */
  const LAW = 2 - 4 * Math.pow(10, -3 / 20);
  const law = (x) => x * (LAW * x + 1 - LAW);
  const monoSides = (position) => ({ l: law(position), r: law(1 - position) });
  /* the same two levels on a track with two sides: where its balance stands, and by how much its fader goes down */
  function asBalance(position) {
    const { l, r } = monoSides(position), top = Math.max(l, r, 1e-10);
    return { position: l >= r ? 1 - r / top / 2 : l / top / 2, db: toDb(top) };
  }
  const routeInfo = (call, id) => call('track_get_info', { id: String(id) }, Q);
  async function monoDb(call, id) {
    const io = await call('track_get_io', { track_id: String(id) }, Q).catch(() => null);
    return io && (io.inputs || []).length === 1 ? -toDb(law(0.5)) : 0;
  }

  /* effects, sends and the fader in the order the sound goes through them, and how many sides reach the pan */
  async function chainOf(call, id, info) {
    const r = HX.api && HX.api.inApp ? await HX.api.post('/api/daw/track-chain', { track_id: id }).catch(() => null) : null;
    if (r && Array.isArray(r.chain) && r.chain.length) return r;
    const pick = (list, kind, post) => (list || []).map((x, i) => [kind, x.index != null ? x.index : i, !!x.postFader]).filter((x) => x[2] === post).map((x) => x.slice(0, 2));
    return { chain: [].concat(pick(info.plugins, 'plugin', false), pick(info.sends, 'send', false), [['fader', 0]], pick(info.plugins, 'plugin', true), pick(info.sends, 'send', true)),
      sides: (await monoDb(call, id)) ? 1 : 2 };
  }

  /* ---- effects ---- */
  let kinds = null;                                    // uniqueId -> the plug-in's type
  async function typeOf(call, uid) {
    if (!kinds || !kinds[uid]) {
      const r = await call('plugin_list_available', { includeHidden: true, includeInternal: true }, Q);
      kinds = {};
      ((r && r.plugins) || []).forEach((p) => { kinds[p.uniqueId] = { type: p.type, id: p.pluginId }; });
    }
    return kinds[uid] || null;
  }

  /* the pads and zones of a HypnoMix Sampler: the app knows them (sampler_ui.js) */
  const SAMPLER = 'urn:hypnomix:sampler';
  async function pads(call, from, to, index, at) {
    const U = HX.samplerUI, t = HX.track && HX.track(from), d = ((t && t.devices) || []).find((x) => x && x.index === index);
    if (!U || !U.readZones || !d) throw new Error('the pads are not known');
    const zones = await U.readZones(t, d);
    if (zones.length) await call('plugin_set_property', { id: to, pluginIndex: at, propertyUri: SAMPLER + ':zones', value: U.serializeZones(zones), valueType: 'string' }, Q);
  }

  async function plugin(call, from, to, p, left) {
    const name = p.displayName || p.name || 'an effect';
    let made;
    try {
      const d = await call('plugin_get_description', { id: from, pluginIndex: p.index }, Q);
      const uid = String((d.plugin && d.plugin.uniqueId) || ''), kind = await typeOf(call, uid);
      if (!kind) throw new Error('not installed');
      made = await call('plugin_add_by_unique_id', { id: to, type: kind.type, uniqueId: uid, enabled: true }, Q);
      const at = made.pluginIndex;
      const now = await call('plugin_get_description', { id: to, pluginIndex: at }, Q), is = {};
      (now.parameters || []).forEach((x) => { is[x.index] = x.currentValue; });
      if (has('plugin_get_files')) {
        const f = await call('plugin_get_files', { id: from, pluginIndex: p.index }, Q).catch(() => null);
        for (const x of (f && f.files) || []) {
          if (x.value && x.uri && x.writable !== false) await call('plugin_set_file', { id: to, pluginIndex: at, property: x.uri, path: x.value }, Q).catch(() => left.push('the file in ' + name));
        }
      }
      for (const x of d.parameters || []) {
        if (!x.isInput || x.currentValue == null || (is[x.index] != null && near(is[x.index], x.currentValue))) continue;
        await call('plugin_set_parameter_by_index_value', { id: to, pluginIndex: at, parameterIndex: x.index, value: x.currentValue }, Q);
      }
      if (uid === SAMPLER) await pads(call, from, to, p.index, at).catch(() => left.push('the pads of ' + name));
      else if (!/^lv2$/i.test(kind.type)) left.push('what was loaded inside ' + name + ' (presets, sounds)');      // no tool reads what a VST or AU keeps to itself
      return { from: p.index, to: at, name, off: p.enabled === false };
    } catch (e) {
      left.push(name);
      if (made) await call('plugin_remove', { id: to, pluginIndex: made.pluginIndex }, Q).catch(() => {});
      return null;
    }
  }

  async function sidechain(call, from, to, one, left) {
    if (!has('plugin_get_sidechain') || !has('plugin_set_sidechain')) return;
    const r = await call('plugin_get_sidechain', { track_id: from, plugin_index: one.from }, Q).catch(() => null);
    const sc = ((r && r.sidechains) || [])[0];
    for (const s of (sc && sc.sources) || []) {
      const args = { track_id: to, plugin_index: one.to, source_track_id: String(s.trackId), set_switch: !!(sc.switch && sc.switch.on) };
      if (s.tap) args.tap = s.tap;
      await call('plugin_set_sidechain', args, Q).catch(() => left.push('the sidechain of ' + one.name));
    }
  }

  /* ---- automation: the same lines, as far as the rules for smooth automation let them be written ---- */
  /* a level line goes out as it was drawn, by the points it turns at: the engine draws the S-curves between them again */
  function turns(points) {
    const way = (i) => Math.sign(Math.round((points[i + 1].value - points[i].value) * 1000));
    return points.filter((p, i) => i === 0 || i === points.length - 1 || way(i - 1) !== way(i));
  }
  const valueAt = (points, t) => {
    const i = points.findIndex((p) => p.time >= t);
    if (i < 0) return points[points.length - 1].value;
    if (!i) return points[0].value;
    const a = points[i - 1], b = points[i];
    return a.value + (b.value - a.value) * (t - a.time) / Math.max(1e-9, b.time - a.time);
  };
  async function writeLine(call, id, control, points, level) {
    const write = (list, curve) => call('automation_write', { track_id: id, control, points: list, mode: 'replace-all', curve, state: 'play' }, Q);
    if (!level) return write(points, 'linear');
    await write(turns(points), 's_curve');
    const is = (await call('automation_get', { track_id: id, control }, Q)).pointList || [];
    if (!is.length || points.some((p) => Math.abs(valueAt(is, p.time) - p.value) > 0.06)) {      // another line than the one that was heard
      await call('automation_clear', { track_id: id, control }, Q);
      throw new Error('the line has another shape than the rules for smooth automation allow');
    }
    return null;
  }

  async function lanes(call, from, to, lines, plugins, shift, mono, spread, left) {
    const dst = ((await call('automation_list', { track_id: to }, Q)) || {}).controls || [];
    for (const c of lines) {
      const own = c.kind === 'plugin' || /^plugin:/.test(c.control), volume = c.control === 'gain';
      const pl = own && plugins.find((p) => p.from === c.pluginIndex);
      const hit = own ? pl && dst.find((d) => d.pluginIndex === pl.to && d.parameterIndex === c.parameterIndex) : dst.find((d) => d.control === c.control);
      const what = 'the automation of ' + (own ? c.name : volume ? 'the volume' : /^pan/.test(c.control) ? 'the pan' : String(c.name || c.control).toLowerCase());
      try {
        if (!hit || (mono && /^pan/.test(c.control))) throw new Error('no such line there');
        const g = await call('automation_get', { track_id: from, control: c.control }, Q);
        for (const t of volume && spread ? spread : [{ id: to, db: volume ? shift : 0 }]) {
          const points = (g.pointList || []).map((p) => ({ time: p.time, value: p.value == null ? p.value : p.value + t.db }));
          await writeLine(call, t.id, hit.control, points, volume);
        }
      } catch (e) { left.push(what); if (HX.log) HX.log('warn', what + ' · ' + ((e && e.message) || e)); }
    }
  }

  /* ---- the whole channel strip ----
     stems: [{ id, db }] when `to` is the group these tracks play through, each at its own fader
     o.rendered: what `to` plays has the effects before the fader in it already */
  async function strip(call, from, to, stems, o) {
    const rendered = !!(o && o.rendered);
    from = String(from); to = String(to);
    const left = [], done = [];
    const a = await routeInfo(call, from), b = await routeInfo(call, to);
    const { chain, sides } = await chainOf(call, from, a);
    const at = (a.pan && a.pan.position != null) ? a.pan.position : 0.5;
    /* one side goes on to a strip with two */
    const twin = /midi/.test(b.type || ''), low = twin ? 0 : await monoDb(call, to), narrow = sides === 1 && !low && !twin;
    const bal = narrow ? asBalance(at) : { position: at, db: sides === 1 ? 0 : low };
    let behind = false, pure = true;                   // behind the fader; nothing before the fader but level
    const inIt = rendered ? chain.findIndex((x) => x[0] === 'fader') : 0;
    const early = (n) => !behind && rendered && chain.slice(n + 1, inIt).some((x) => x[0] === 'plugin');
    for (let n = 0; n < chain.length; n++) {
      const [kind, index] = chain[n];
      if (kind === 'fader') { behind = true; continue; }
      if (rendered && !behind && kind === 'plugin') continue;
      if (!behind) pure = false;
      if (kind === 'plugin') {
        const p = (a.plugins || []).find((x) => x.index === index);
        const one = p && await plugin(call, from, to, p, left);
        if (!one) continue;
        done.push(one);
        if (behind && has('plugin_set_position')) {    // it goes to the end of the chain
          await call('plugin_set_position', { id: to, pluginIndex: one.to, postFader: true }, Q).then(() => { one.to = done.length - 1; }, () => left.push('the place of ' + one.name));
        }
        continue;
      }
      const s = (a.sends || [])[index];
      if (!s || s.targetRouteId == null) continue;     // the feed of a sidechain: it stays with the original
      const db = s.db == null ? -193 : s.db + (behind ? 0 : bal.db);
      if (early(n)) left.push('the place of the send to ' + (s.targetRouteName || s.name) + ' (it has all effects now)');
      await call('track_add_send', { id: to, targetId: String(s.targetRouteId), db, postFader: behind, enabled: s.active !== false }, Q)
        .catch(() => left.push('the send to ' + (s.targetRouteName || s.name)));
    }
    for (const one of done) {
      await sidechain(call, from, to, one, left);
      if (one.off) await call('plugin_set_enabled', { id: to, pluginIndex: one.to, enabled: false }, Q).catch(() => left.push('that ' + one.name + ' is off'));
    }
    const src = has('automation_list') ? await call('automation_list', { track_id: from, only_automated: true }, Q).catch(() => null) : null;
    const lines = ((src && src.controls) || []).filter((c) => c.points > 0
      && !(rendered && (c.kind === 'plugin' || /^plugin:/.test(c.control)) && !done.some((d) => d.from === c.pluginIndex)));
    /* the fader of a group is never automated (automation_rules.py): with nothing before the fader the line does the same
       on each stem */
    const spread = stems && pure && lines.some((c) => c.control === 'gain') ? stems : null;
    const fader = a.fader && a.fader.db != null ? a.fader.db : -193, own = spread ? 0 : fader;
    if (spread) for (const t of spread) await call('track_set_fader_db', { id: t.id, db: Math.max(-193, fader + t.db) }, Q);
    if (!near(own + bal.db, b.fader && b.fader.db)) await call('track_set_fader_db', { id: to, db: Math.max(-193, own + bal.db) }, Q);
    if (a.panMode === 'split_stereo' && a.panWidth != null && has('track_set_pan_mode')) {
      const side = (x) => Math.max(-1, Math.min(1, 1 - 2 * x));
      await call('track_set_pan_mode', { track_id: to, mode: 'split_stereo', pan_l: side(at + a.panWidth / 2), pan_r: side(at - a.panWidth / 2) }, Q).catch(() => left.push('the pan'));
    } else if (!near(bal.position, b.pan && b.pan.position)) await call('track_set_pan', { id: to, position: bal.position }, Q).catch(() => left.push('the pan'));
    if (a.delayMs) await call('track/set_delay', { track_id: to, delay_ms: a.delayMs }, Q).catch(() => left.push('the track delay'));
    if (a.crossfadeAssign && a.crossfadeAssign !== 'none') await call('track_set_crossfade_assign', { track_id: to, assign: a.crossfadeAssign }, Q).catch(() => left.push('the crossfader side'));
    if (has('vca_list')) {
      const v = await call('vca_list', {}, Q).catch(() => null);
      for (const x of (v && v.vcas) || []) {
        if ((x.assignedTrackIds || []).map(String).includes(from)) await call('vca_assign', { vca_id: String(x.id), track_ids: [to] }, Q).catch(() => left.push('the VCA ' + x.name));
      }
    }
    await outputs(call, from, to, left);
    if (has('rack_list')) {
      const r = await call('rack_list', { track_id: from }, Q).catch(() => null);
      ((r && r.racks) || []).forEach((x) => left.push('the rack ' + (x.name || '')));
    }
    if (lines.length && has('automation_get') && has('automation_write')) await lanes(call, from, to, lines, done, bal.db, narrow, spread, left);
    return left;
  }

  /* where the original plays to: the group it is in, or an output of its own */
  async function outputs(call, from, to, left) {
    if (!has('track_get_io') || !has('route_connect_output')) return;
    const a = await call('track_get_io', { track_id: from }, Q).catch(() => null), b = await call('track_get_io', { track_id: to }, Q).catch(() => null);
    const want = (a && a.outputs) || [], is = (b && b.outputs) || [];
    for (let ch = 0; ch < want.length && ch < is.length; ch++) {
      const w = want[ch] || [], i = is[ch] || [];
      if (!w.length || (w.length === i.length && w.every((x) => i.includes(x)))) continue;
      for (let n = 0; n < w.length; n++) {
        await call('route_connect_output', { route_id: to, port: w[n], channel: ch, exclusive: n === 0 }, Q).catch(() => left.push('the output to ' + w[n]));
      }
    }
  }

  /* ---- one clip ---- */
  /* opts.gainIn: the new sound has the clip's gain in it already; opts.part: its file holds only what the clip plays, at
     the speed of the recording */
  async function clip(call, from, to, opts) {
    from = String(from); to = String(to);
    const o = opts || {}, left = [];
    const a = await call('region_get_info', { regionId: from }, Q);
    if (has('region_get_warp') && has('region_set_warp')) {
      const w = await call('region_get_warp', { region_id: from }, Q);
      if (w && w.warped && o.part) left.push('the warp of the clip');
      else if (w && w.warped) {
        const args = { region_id: to, anchors: (w.anchors || []).map((x) => ({ source_sample: x.source_sample != null ? x.source_sample : x.sourceSample, timeline_sample: x.timeline_sample != null ? x.timeline_sample : x.timelineSample })) };
        [['engine', 'engine'], ['mode', 'mode'], ['semitones', 'semitones'], ['cents', 'cents'], ['formants', 'formants'], ['preserve', 'preserve'],
          ['transientEnvelope', 'transient_envelope'], ['transientLoop', 'transient_loop']].forEach(([k, n]) => { if (w[k] != null) args[n] = w[k]; });
        /* the new clip plays its whole file from its start: first the part before the clip goes, then it is stretched */
        const now = await call('region_get_info', { regionId: to }, Q), skip = a.sourceStartSamples || 0;
        if (skip) await call('region_resize_samples', { regionId: to, startSample: now.startSample + skip, endSample: now.endSample }, Q);
        if (now.startSample + skip !== a.startSample) await call('region_move_to_sample', { regionId: to, sample: a.startSample }, Q);
        await call('region_set_warp', args, Q);
        await call('region_resize_samples', { regionId: to, startSample: a.startSample, endSample: a.endSample }, Q);
      }
    }
    const b = await call('region_get_info', { regionId: to }, Q);
    const ga = a.audio || {}, gb = b.audio || {}, turn = !!ga.polarityInverted !== !!gb.polarityInverted;
    const gain = o.gainIn ? 0 : ga.gainDb == null ? -193 : ga.gainDb;
    if (turn || !near(gain, gb.gainDb)) {
      await call('region_set_gain_db', Object.assign({ regionId: to, db: gain }, turn ? { invertPolarity: true } : {}), Q);
    }
    const fades = ['fadeInSamples', 'fadeOutSamples'].some((k) => a[k] != null && a[k] !== b[k] || a[k] > 64);
    let line = null;
    if ((fades || a.envelopeActive) && HX.api && HX.api.inApp) line = await HX.api.post('/api/daw/clip-line', { region_id: from }).catch(() => null);
    if (fades) {
      const args = { region_id: to, fade_in_samples: a.fadeInSamples || 0, fade_out_samples: a.fadeOutSamples || 0 };
      if (line && line.fade_in) args.shape_in = line.fade_in;
      if (line && line.fade_out) args.shape_out = line.fade_out;
      await call('region_set_fades', args, Q);
    }
    if (a.envelopeActive) {
      if (line && line.points && line.points.length) await call('region_set_envelope', { region_id: to, points: line.points }, Q);
      else left.push('the gain line of the clip');
    }
    if (a.fx_count > 0 && has('region_fx_list')) {
      const list = (await call('region_fx_list', { region_id: from }, Q)).fx || [];
      for (const f of list) {
        try {
          const d = await call('region_fx_get_description', { region_id: from, index: f.index }, Q);
          const made = await call('region_fx_add', { region_id: to, plugin_id: f.plugin_id }, Q);
          const is = await call('region_fx_get_description', { region_id: to, index: made.index }, Q);
          for (const x of d.parameters || []) {
            const now = (is.parameters || []).find((y) => y.index === x.index);
            if (!x.isInput || x.currentValue == null || (now && near(now.currentValue, x.currentValue))) continue;
            await call('region_fx_set_parameter', { region_id: to, index: made.index, control: x.controlId, value: x.currentValue }, Q);
          }
          if (f.enabled === false) await call('region_fx_set_enabled', { region_id: to, index: made.index, enabled: false }, Q);
        } catch (_) { left.push((f.name || 'an effect') + ' on the clip'); }
      }
    }
    return left;
  }

  /* "the send to Reverb and the automation of the pan", each once */
  function words(left) {
    const l = Array.from(new Set(left));
    if (l.length > 3) return l.slice(0, 3).join(', ') + ' and ' + (l.length - 3) + ' more';
    return l.length > 1 ? l.slice(0, -1).join(', ') + ' and ' + l[l.length - 1] : l[0] || '';
  }

  /* ---- a whole track: a second one under it with the same clips, sounding the same; one Undo ---- */
  function duplicate(track) {
    const from = String(track.id), M = HX.mcp, raw = M.call.bind(M);
    const run = async () => {
      let id = '', left = [];
      const fill = async (job) => {
        const info = await routeInfo(raw, from), midi = /midi/.test(info.type || '');
        const args = { type: midi ? 'midi' : 'audio', count: 1, name: info.name + ' (Copy)', insert: 'after', relativeToId: from };
        if (!midi) {
          const io = await raw('track_get_io', { track_id: from }, Q).catch(() => null);
          if (io && io.inputs && io.inputs.length) args.inputChannels = io.inputs.length;
        }
        const r = await job.call('tracks_add', args, Q), made = ((r && r.created && r.created.routes) || [])[0];
        if (!made) throw new Error('the engine made no track');
        id = String(made.id);
        if (track.color) await raw('track_set_color', { track_id: id, color: track.color }, Q).catch(() => {});
        const list = ((await raw('track_get_regions', { id: from }, Q)) || {}).regions || [];
        const L = HX.liveEngine;
        for (const c of list) {
          if (c.hidden) continue;
          const rid = String(c.regionId != null ? c.regionId : c.id);
          const at = c.startSample != null ? c.startSample : (await raw('region_get_info', { regionId: rid }, Q)).startSample;
          const k = await job.call('region_copy_to_sample', { regionId: rid, sample: at, trackId: id }, Q);
          if (c.name && k && k.name !== c.name && has('region/rename')) await job.call('region/rename', { region_id: String(k.regionId), name: c.name }, Q).catch(() => {});
          const seen = (track.clips || []).find((x) => String(x.id) === rid);
          if (k && seen && seen.color && L && L.rememberColour) L.rememberColour('clip:' + k.regionId, seen.color);
        }
        if (L && L.keepClipColours) L.keepClipColours();
        const g = HX.groups && HX.groups.ofMember ? HX.groups.ofMember(track) : null;
        if (g && has('group_add')) await raw('group_add', { group_id: String(g.groupId), track_ids: [id] }, Q).catch(() => left.push('its place in the group'));
        left = left.concat(await strip(raw, from, id));
        if (info.mute) await raw('track_set_mute', { id, value: true }, Q);
      };
      const job = await HX.engineJob.begin();
      if (!job) throw new Error('the engine is not ready');
      try { await fill(job); } catch (e) { await job.drop(); throw e; }
      const pick = () => { if (HX.track && HX.track(id) && HX.select) HX.select(id); };
      await job.finish('Duplicate ' + track.name, { redo: fill, redone: pick });
      pick();
      return { id, left };
    };
    return typeof HX.serial === 'function' ? HX.serial(run) : run();
  }

  /* ---- a frozen MIDI track ----
     The engine can't freeze one, so it is rendered (its instrument and the effects before the fader, with what still
     sounds after the last note) onto an audio track beside it that has its fader, pan, sends and output. The MIDI track is
     muted and its plug-ins are off. HX.liveEngine.meta.midiFreeze says how it was before; it is kept with the song, and
     counts for as long as the rendered track is there. */
  const TAIL = 20;                                     // seconds rendered after the last note; the silence is cut off again
  const frozenMap = () => ((HX.liveEngine && HX.liveEngine.meta && HX.liveEngine.meta.midiFreeze) || {});
  async function keepFrozen(id, entry) {
    const L = HX.liveEngine;
    if (!L) return;
    if (!L.meta) L.meta = {};
    const map = Object.assign({}, frozenMap());
    map[id] = entry;
    L.meta.midiFreeze = map;
    if (HX.api && HX.api.inApp) await HX.api.post('/api/daw/frozen-tracks', { session: (HX.engineState && HX.engineState.session) || '', frozen: map });
  }
  const there = async (id) => (((await HX.mcp.call('tracks_list', {}, Q)) || {}).tracks || []).some((t) => String(t.id) === String(id));

  async function render(track, name) {
    const raw = HX.mcp.call.bind(HX.mcp), id = String(track.id);
    const list = (((await raw('track_get_regions', { id }, Q)) || {}).regions || []).filter((c) => !c.muted);
    if (!list.length) throw new Error('there is no clip on it that is heard');
    const start = Math.min(...list.map((c) => c.startSample)), end = Math.max(...list.map((c) => c.endSample));
    /* from the start of the song, as an export plays it: an oscillator that runs on stands where it stands there */
    const path = await HX.resolveSessionExportPath(name.replace(/[^\p{L}\p{N}._-]+/gu, '_') + '_' + Date.now().toString(36));
    const cut = Math.max(path.lastIndexOf('/'), path.lastIndexOf('\\'));
    if (cut <= 0) throw new Error('the folder of the song is not known');
    let r = await raw('stems_export', { tracks: [id], tap: 'pre_fader', folder: path.slice(0, cut), name_pattern: path.slice(cut + 1), bit_depth: 32, start_samples: 0, end_samples: end, tail_seconds: TAIL, wait_ms: 60000 }, { timeoutMs: 120000 });
    while (r && r.jobId && /^(running|queued|pending)$/.test(r.state)) {
      await new Promise((ok) => setTimeout(ok, 500));
      r = await raw('export_status', { job_id: r.jobId }, Q);
    }
    const one = ((r && r.stems) || [])[0];
    if (!one || one.state !== 'done' || !one.path) throw new Error((one && one.error) || (r && r.error) || 'nothing was rendered');
    if (one.analysis && one.analysis.peakDb == null) throw new Error('it is silent (is another track soloed?)');
    return { path: one.path, start, end };
  }

  /* how much of a rendered clip is heard: everything after the last sound is silence */
  async function heardUntil(call, rid, from) {
    for (let tries = 0; tries < 40; tries++) {
      const p = await call('region_get_peaks', { region_id: rid, width_px: 8000 }, Q).catch(() => null);
      if (!p || !(p.channels || []).length) { await new Promise((ok) => setTimeout(ok, 250)); continue; }
      let last = -1;
      for (const c of p.channels) c.peaks.forEach((v, i) => { if (Math.max(Math.abs(v[0]), Math.abs(v[1])) > 1e-6) last = Math.max(last, i); });
      return Math.max(from, Math.ceil((last + 2) * p.samplesPerPixel));
    }
    return Infinity;
  }

  /* o.bounce: the rendered track is there to be worked with, so nothing says that the original is frozen */
  function freeze(track, o) {
    const bounce = !!(o && o.bounce), id = String(track.id), M = HX.mcp, raw = M.call.bind(M), name = track.name + (bounce ? ' (Bounced)' : ' (Frozen)');
    const run = async () => {
      let left = [], entry = null;
      const fill = async (job) => {
        const info = await routeInfo(raw, id), was = !!info.mute;
        if (was) await raw('track_set_mute', { id, value: false }, Q);            // a muted track renders silence
        const f = await render(track, name).finally(() => (was ? raw('track_set_mute', { id, value: true }, Q) : null));
        const { sides } = await chainOf(raw, id, info);
        const r = await job.call('tracks_add', { type: 'audio', count: 1, name, insert: 'after', relativeToId: id, inputChannels: sides === 1 ? 1 : 2 }, Q);
        const to = String((((r && r.created && r.created.routes) || [])[0] || {}).id || '');
        if (!to) throw new Error('the engine made no track');
        if (track.color) await raw('track_set_color', { track_id: to, color: track.color }, Q).catch(() => {});
        const got = await job.call('session_import_audio', { paths: [f.path], mode: 'to_track', track_id: to, position_samples: 0 }, { timeoutMs: 120000, quiet: true });
        const rid = String((((got && got.imported) || [])[0] || {}).regionId || '');
        if (!rid) throw new Error('the rendered sound could not be read');
        const is = await raw('region_get_info', { regionId: rid }, Q), until = Math.min(is.endSample, await heardUntil(raw, rid, f.end));
        if (f.start > 0 || until < is.endSample) await job.call('region_resize_samples', { regionId: rid, startSample: f.start, endSample: until }, Q);
        await job.call('region_set_fades', { region_id: rid, fade_in_samples: 0, fade_out_samples: 0 }, Q).catch(() => {});
        if (has('region/rename')) await job.call('region/rename', { region_id: rid, name }, Q).catch(() => {});
        left = await strip(raw, id, to, null, { rendered: true });
        const now = await routeInfo(raw, to);
        entry = { bounceTrackId: to, bouncePath: f.path, frozenName: name, prevMute: was, faderDb: now.fader && now.fader.db, pan: now.pan && now.pan.position,
          prevBypassed: (info.plugins || []).filter((p) => p.enabled !== false).map((p) => ({ index: p.index, name: p.displayName || p.name })) };
        job.takeBack(() => thawed(id, entry));
        if (was) await raw('track_set_mute', { id: to, value: true }, Q);
        await raw('track_set_mute', { id, value: true }, Q);
        for (const p of entry.prevBypassed) await raw('plugin_set_enabled', { id, pluginIndex: p.index, enabled: false }, Q);
        if (!bounce) await keepFrozen(id, entry);
      };
      const job = await HX.engineJob.begin();
      if (!job) throw new Error('the engine is not ready');
      try { await fill(job); } catch (e) { await job.drop(); throw e; }
      await job.finish((bounce ? 'Bounce ' : 'Freeze ') + track.name, { redo: fill });
      const top = HX.S.history[HX.S.history.length - 1];
      if (top && !bounce) top.freezes = id;
      return { id: entry.bounceTrackId, left };
    };
    return typeof HX.serial === 'function' ? HX.serial(run) : run();
  }

  /* the MIDI track plays by itself again; nothing to do when it does already */
  async function thawed(id, entry) {
    const raw = HX.mcp.call.bind(HX.mcp);
    if (!(await there(entry.bounceTrackId))) return;
    for (const p of entry.prevBypassed || []) await raw('plugin_set_enabled', { id, pluginIndex: p.index, enabled: true }, Q);
    await raw('track_set_mute', { id, value: !!entry.prevMute }, Q);
  }

  function unfreeze(track) {
    const id = String(track.id), entry = frozenMap()[id] || track._midiFreeze;
    if (!entry) return Promise.reject(new Error('it is not known what was frozen'));
    const top = HX.S.history[HX.S.history.length - 1];
    if (top && top.freezes === id && typeof HX.undo === 'function') return Promise.resolve(HX.undo());      // nothing came after it
    const raw = HX.mcp.call.bind(HX.mcp), to = String(entry.bounceTrackId);
    const run = async () => {
      if (await there(to)) {
        /* the frozen track was the one in the mixer: what was set there since goes to the MIDI track */
        const now = await routeInfo(raw, to), db = now.fader && now.fader.db, pan = now.pan && now.pan.position;
        if (db != null && entry.faderDb != null && !near(db, entry.faderDb)) await raw('track_set_fader_db', { id, db }, Q);
        if (pan != null && entry.pan != null && !near(pan, entry.pan)) await raw('track_set_pan', { id, position: pan }, Q);
        await thawed(id, Object.assign({}, entry, { prevMute: !!now.mute }));
        await raw('track_remove', { track_id: to, confirm: true }, Q);
      }
      if (HX.reloadKeepingHistory) await HX.reloadKeepingHistory();
    };
    return typeof HX.serial === 'function' ? HX.serial(run) : run();
  }

  HX.trackCopy = { strip, clip, duplicate, unfreeze,
    freeze: (track) => freeze(track), bounce: (track) => freeze(track, { bounce: true }),
    canRender: () => !!(HX.engineJob && HX.engineJob.able() && has('stems_export') && has('tracks_add')), monoDb, words, asBalance, monoSides };
})();
