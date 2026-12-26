/* What a channel sounds like, read from one track, bus or group and put on another: volume, pan, width, mute, sends and
   the effects with their settings. The engine has no tool for it and no undo for a removed channel, so Duplicate Track
   and the Undo of Ungroup (js/groups.js) are made of it.

     const strip = await HX.stripCopy.read(id);
     const notes = await HX.stripCopy.put(E, newId, strip);     // E: HX.mcp or a job of js/engine_job.js
     HX.stripCopy.words(notes)                                  // '' or what the person has to look at

   A plug-in is copied by its controls and its files. What it keeps to itself (the pads of a sampler, a preset an AU or VST
   holds in its own memory) can't be read here: those plug-ins are named, so nobody finds out by ear. */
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
    const out = { name: p.displayName || p.name || 'plug-in', on: p.enabled !== false, uid: '', params: [], files: [], own: false };
    const d = await ask('plugin_get_description', { id, pluginIndex: p.index }).catch(() => null);
    if (!d || !d.plugin || !d.plugin.uniqueId) return out;
    out.uid = String(d.plugin.uniqueId);
    out.params = (d.parameters || []).filter(settable).map((q) => [q.index, q.currentValue]);
    if (formatOf(out.uid) !== 'lv2') { out.own = true; return out; }
    if (!has('plugin_get_files')) return out;
    const f = await ask('plugin_get_files', { id, pluginIndex: p.index }).catch(() => null);
    for (const x of (f && f.files) || []) {
      if (!x || !x.writable) continue;
      if (x.value) out.files.push([x.uri, x.value]);
      else out.own = true;
    }
    return out;
  }

  async function read(id) {
    const i = await ask('track_get_info', { id: String(id) });
    const strip = {
      db: i.fader && num(i.fader.db) ? i.fader.db : null,
      pan: i.pan && num(i.pan.position) ? i.pan.position : null,          // the engine's own way round (0 is right)
      width: num(i.panWidth) ? i.panWidth : null,
      mute: !!i.mute,
      sends: (i.sends || []).filter((s) => s && s.targetRouteId != null && num(s.db))
        .map((s) => ({ to: String(s.targetRouteId), db: s.db, on: s.active !== false, post: s.postFader !== false })),
      plugins: [],
      lines: !!(i.automation && (['gain', 'trim', 'pan_azimuth', 'mute'].some((k) => i.automation[k] && i.automation[k].has_events)
        || [].concat(i.automation.sends || [], i.automation.plugins || []).some((x) => x && x.has_events))),
    };
    for (const p of i.plugins || []) strip.plugins.push(await readPlugin(String(id), p));
    return strip;
  }

  /* what did not come along: { missing: [names], look: [names], lines: bool } */
  async function put(E, id, strip) {
    const notes = { missing: [], look: [], lines: false };
    if (!strip) return notes;
    id = String(id);
    notes.lines = !!strip.lines;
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
        if (p.own) notes.look.push(p.name);
      } catch (e) {
        notes.missing.push(p.name);
        if (HX.log) HX.log('err', p.name + ' · ' + (e && e.message ? e.message : e));
      }
    }
    if (strip.db != null) await E.call('track_set_fader_db', { id, db: strip.db });
    if (strip.pan != null) await E.call('track_set_pan', { id, position: strip.pan }).catch(() => {});
    if (strip.width != null && strip.width !== 1 && has('track_set_pan_width')) await E.call('track_set_pan_width', { track_id: id, width: strip.width }).catch(() => {});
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
    return out.join(' ');
  }

  /* a channel that was removed and made again has a new id: the steps of the undo list go on with the new one */
  function follow(was, now) {
    if (!was || !now || String(was) === String(now)) return;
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
        if (k && k.regionId != null && Array.isArray(E.regions)) E.regions.push(String(k.regionId));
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
