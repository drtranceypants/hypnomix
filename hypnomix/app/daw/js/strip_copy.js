/* What a channel sounds like, read from one track, bus or group and put on another: volume, pan, width, delay, mute, sends
   and the effects with their settings and the track that keys them. The engine has no tool for it and no undo for a removed channel, so Duplicate Track
   and the Undo of Ungroup (js/groups.js) are made of it.

     const strip = await HX.stripCopy.read(id);
     const notes = await HX.stripCopy.put(E, newId, strip);     // E: HX.mcp or a job of js/engine_job.js
     HX.stripCopy.words(notes)                                  // '' or what the person has to look at

   A plug-in is copied by its controls and its files. The pads of a HypnoMix Sampler come along too: the app knows them
   (js/sampler_ui.js, readZones). What a plug-in keeps to itself (a preset an AU or VST holds in its own memory) can't be read here: those plug-ins are named, so nobody finds out by ear. */
(function () {
  'use strict';
  const HX = window.HX = window.HX || {};
  const ask = (tool, args) => HX.mcp.call(tool, args, { quiet: true });
  const has = (tool) => !HX.mcp.has || HX.mcp.has(tool);
  const num = (x) => typeof x === 'number' && isFinite(x);
  const settable = (p) => p && p.isInput !== false && p.isControl !== false && num(p.currentValue);

  function formatOf(uid) {
    const p = ((HX.liveEngine && HX.liveEngine.plugins) || []).find((x) => x && x.uniqueId === uid);
    const t = String((p && (p.type || p.format)) || '').toLowerCase();
    return ['lv2', 'vst3', 'vst', 'au', 'clap', 'lua'].includes(t) ? t : (/^(urn|https?):/.test(uid) ? 'lv2' : '');
  }

  async function readPlugin(id, p) {
    const out = { name: p.displayName || p.name || 'plug-in', on: p.enabled !== false, uid: '', params: [], files: [], key: null, own: false };
    const d = await ask('plugin_get_description', { id, pluginIndex: p.index }).catch(() => null);
    if (!d || !d.plugin || !d.plugin.uniqueId) return out;
    out.uid = String(d.plugin.uniqueId);
    out.params = (d.parameters || []).filter(settable).map((q) => [q.index, q.currentValue]);
    const k = has('plugin_get_sidechain') ? await ask('plugin_get_sidechain', { track_id: id, plugin_index: p.index }).catch(() => null) : null;
    const src = (((k && k.sidechains && k.sidechains[0]) || {}).sources || []).find((x) => x && x.trackId != null);
    if (src) out.key = { from: String(src.trackId), tap: src.tap || 'pre_fader' };
    if (formatOf(out.uid) !== 'lv2') { out.own = true; return out; }
    if (out.uid === 'urn:hypnomix:sampler' && HX.samplerUI && HX.track) {
      const t = HX.track(id);
      const dev = ((t && t.devices) || []).find((x) => x && x.index === p.index);
      if (dev) out.zones = await HX.samplerUI.readZones(t, dev).then((z) => (z.length ? HX.samplerUI.serializeZones(z) : '')).catch(() => '');
    }
    if (!has('plugin_get_files')) return out;
    const f = await ask('plugin_get_files', { id, pluginIndex: p.index }).catch(() => null);
    for (const x of (f && f.files) || []) {
      if (!x || !x.writable) continue;
      if (x.value) out.files.push([x.uri, x.value]);
      else out.own = !out.zones;
    }
    return out;
  }

  async function read(id) {
    const i = await ask('track_get_info', { id: String(id) });
    const strip = {
      db: i.fader && num(i.fader.db) ? i.fader.db : null,
      pan: i.pan && num(i.pan.position) ? i.pan.position : null,          // the engine's own way round (0 is right)
      width: num(i.panWidth) ? i.panWidth : null,
      split: i.panMode === 'split_stereo',
      delay: num(i.delayMs) ? i.delayMs : 0,
      xfade: i.crossfadeAssign && i.crossfadeAssign !== 'none' ? i.crossfadeAssign : '',
      mute: !!i.mute,
      sends: (i.sends || []).filter((s) => s && s.targetRouteId != null && num(s.db))
        .map((s) => ({ to: String(s.targetRouteId), db: s.db, on: s.active !== false, post: s.postFader !== false })),
      plugins: [],
      lines: !!(i.automation && (['gain', 'trim', 'pan_azimuth', 'mute'].some((k) => i.automation[k] && i.automation[k].has_events)
        || [].concat(i.automation.sends || [], i.automation.plugins || []).some((x) => x && x.has_events))),
      moves: false,
    };
    const m = has('mod_list') ? await ask('mod_list', { track_id: String(id) }).catch(() => null) : null;
    const k = has('rack_list') ? await ask('rack_list', { track_id: String(id) }).catch(() => null) : null;
    strip.moves = !!((m && (m.modulators || []).length) || (k && (k.racks || []).length));
    for (const p of i.plugins || []) strip.plugins.push(await readPlugin(String(id), p));
    return strip;
  }

  /* what did not come along: { missing: [names], look: [names], lines: bool, moves: bool } */
  async function put(E, id, strip) {
    const notes = { missing: [], look: [], lines: false, moves: false };
    if (!strip) return notes;
    id = String(id);
    notes.lines = !!strip.lines;
    notes.moves = !!strip.moves;
    for (const p of strip.plugins) {
      try {
        if (!p.uid) throw new Error('no id');
        const args = { id, uniqueId: p.uid, enabled: p.on };
        if (formatOf(p.uid)) args.type = formatOf(p.uid);
        const r = await E.call('plugin_add_by_unique_id', args, { quiet: true });
        const at = r && r.pluginIndex;
        if (at == null) throw new Error('not added');
        const now = new Map((((await ask('plugin_get_description', { id, pluginIndex: at }).catch(() => null)) || {}).parameters || []).map((q) => [q.index, q.currentValue]));
        for (const [ix, v] of p.params) {
          if (now.get(ix) !== v) await E.call('plugin_set_parameter_by_index_value', { id, pluginIndex: at, parameterIndex: ix, value: v }, { quiet: true }).catch(() => {});
        }
        for (const [uri, path] of p.files) await E.call('plugin_set_file', { id, pluginIndex: at, property: uri, path }, { quiet: true });
        if (p.zones) await E.call('plugin_set_property', { id, pluginIndex: at, propertyUri: 'urn:hypnomix:sampler:zones', value: p.zones, valueType: 'string' }, { quiet: true });
        if (p.key && (!HX.track || HX.track(p.key.from))) await E.call('plugin_set_sidechain', { track_id: id, plugin_index: at, source_track_id: p.key.from, tap: p.key.tap });
        if (p.own) notes.look.push(p.name);
      } catch (e) {
        notes.missing.push(p.name);
        if (HX.log) HX.log('err', p.name + ' · ' + (e && e.message ? e.message : e));
      }
    }
    if (strip.db != null) await E.call('track_set_fader_db', { id, db: strip.db });
    if (strip.pan != null) await E.call('track_set_pan', { id, position: strip.pan }).catch(() => {});
    if (strip.split && strip.pan != null && strip.width != null && has('track_set_pan_mode')) {
      const c = 1 - 2 * strip.pan;                                       // -1 left .. 1 right, as this tool counts
      await E.call('track_set_pan_mode', { track_id: id, mode: 'split_stereo', pan_l: c - strip.width, pan_r: c + strip.width }).catch(() => {});
    } else if (strip.width != null && strip.width !== 1 && has('track_set_pan_width')) await E.call('track_set_pan_width', { track_id: id, width: strip.width }).catch(() => {});
    if (strip.delay && has('track/set_delay')) await E.call('track/set_delay', { track_id: id, ms: strip.delay }).catch(() => {});
    if (strip.xfade && has('track_set_crossfade_assign')) await E.call('track_set_crossfade_assign', { track_id: id, assign: strip.xfade }).catch(() => {});
    if (strip.mute) await E.call('track_set_mute', { id, value: true });
    for (const s of strip.sends) {
      if (s.to === id || !(HX.track ? HX.track(s.to) : true)) continue;   // that return is gone by now
      await E.call('track_add_send', { id, targetId: s.to, db: s.db, postFader: s.post, enabled: s.on });
    }
    return notes;
  }

  function words(n) {
    const out = [];
    const list = (a) => [...new Set(a)].join(', ');
    if (n && n.missing.length) out.push('Could not add: ' + list(n.missing) + '.');
    if (n && n.look.length) out.push('Check ' + list(n.look) + ': its own sounds or presets have to be loaded again.');
    if (n && n.lines) out.push('Its automation lines did not come along.');
    if (n && n.moves) out.push('Its racks, macros and modulators did not come along: the effects stand where they were.');
    return out.join(' ');
  }

  /* a colour somebody picked (the page keeps it, by the id of the track or clip) */
  function colour(from, to) {
    const L = HX.liveEngine, c = L && L.rememberedColour && L.rememberedColour(String(from));
    if (c && L.rememberColour) L.rememberColour(String(to), c);
  }

  /* a channel that was removed and made again has a new id: the steps of the undo list go on with the new one */
  function follow(was, now) {
    if (!was || !now || String(was) === String(now)) return;
    colour(was, now);
    const S = HX.S || {};
    for (const e of [...(S.history || []), ...(S.future || [])]) {
      for (const o of (e && e.ops) || []) if (o && String(o.trackId) === String(was)) o.trackId = String(now);
    }
  }

  /* ── Duplicate Track on a song of the engine's: one step to undo ── */
  let busy = false;
  async function duplicateTrack(t) {
    if (HX.editBlocked && HX.editBlocked()) { HX.toast(HX.editBlocked(), 3600); return false; }
    if (busy) return false;
    busy = true;
    const from = String(t.id), midi = t.kind === 'midi';
    const name = t.name + ' (Copy)';
    let notes = null, made = '';
    const copy = async (E) => {
      const io = midi || !has('track_get_io') ? null : await ask('track_get_io', { track_id: from }).catch(() => null);
      const args = { type: midi ? 'midi' : 'audio', count: 1, name, insert: 'after', relativeToId: from };
      const ins = (io && Array.isArray(io.inputs) && io.inputs.length) || 2;
      if (!midi) Object.assign(args, { inputChannels: Math.min(2, ins), outputChannels: 2 });
      const r = await E.call('tracks_add', args);
      const route = r && r.created && r.created.routes && r.created.routes[0];
      made = route && route.id != null ? String(route.id) : '';
      if (!made) throw new Error('the engine did not make the track');
      const clips = await ask('track_get_regions', { id: from });
      for (const c of (clips && clips.regions) || []) {
        if (c.hidden) continue;
        const k = await E.call('region_copy_to_sample', { regionId: String(c.regionId), trackId: made, sample: c.startSample });
        /* the job of js/engine_job.js knows the bar-and-beat copy only */
        if (!k || k.regionId == null) continue;
        if (Array.isArray(E.regions)) E.regions.push(String(k.regionId));
        /* the engine names a copy after its sound file ("Lead-4.1"): it gets the name you know, and its colour */
        if (c.name && has('region/rename')) await E.call('region/rename', { region_id: String(k.regionId), name: c.name }, { quiet: true }).catch(() => {});
        colour('clip:' + c.regionId, 'clip:' + k.regionId);
      }
      notes = await put(E, made, await read(from));
      const g = HX.groups && HX.groups.ofMember ? HX.groups.ofMember(t) : null;
      if (g && has('group_add')) await E.call('group_add', { group_id: g.groupId, track_ids: [made] }).catch(() => {});
    };
    try {
      if (HX.preserveHistoryWindow) HX.preserveHistoryWindow(6000);
      await (HX.serial || ((fn) => fn()))(async () => {
        const job = HX.engineJob ? await HX.engineJob.begin() : null;
        if (!job) { await copy(HX.mcp); if (HX.loadFromEngine) await HX.loadFromEngine(); return; }
        try { await copy(job); } catch (e) { await job.drop(); throw e; }
        await job.finish('Duplicate ' + t.name, { redo: copy });
      });
      if (made && HX.track && HX.track(made) && HX.select) HX.select(made);
      const more = words(notes);
      HX.toast('Duplicated ' + t.name + (more ? '. ' + more : ''), more ? 7000 : 2600);
      return true;
    } catch (e) {
      if (HX.log) HX.log('err', 'duplicate track · ' + (e && e.message ? e.message : e));
      HX.toast('Could not duplicate ' + t.name + ': ' + (e && e.message ? e.message : e), 4200);
      return false;
    } finally { busy = false; }
  }

  HX.stripCopy = { read, put, words, follow, duplicateTrack };
})();
