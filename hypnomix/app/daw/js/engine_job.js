/* A job of many engine steps that is ONE entry of the undo list: a remix copies the song's clips, makes tracks, writes
   notes and sets markers, and one Undo takes all of it back.

     const job = await HX.engineJob.begin();                 // null: this engine can't undo, so do the work without it
     await job.call('region_copy_to_bbt', { … });             // like HX.mcp.call; remembers the clip, marker or tracks it made
     job.tracks.push(id); job.takeBack(async () => { … });   // whatever else has to go again
     await job.finish('Remix #2', { undone() {}, redo: async (job) => {}, redone() {} });   // or job.drop(), when it went wrong

   The engine keeps its own list of steps, and the page's older entries stand on it by name, so the job is taken back with
   the engine's own undo, down to the step it had before. New tracks and plug-ins are no steps of the engine's: they are
   removed. The engine forgets its oldest steps after a while, and a long song has more clips than it keeps, so whatever
   the undo leaves on the timeline is removed by hand. Run the whole job inside HX.serial, so no undo comes in between. */
(function () {
  'use strict';
  const HX = window.HX = window.HX || {};
  const call = (tool, args, opts) => HX.mcp.call(tool, args || {}, Object.assign({ quiet: true }, opts || {}));

  function able() {
    const M = HX.mcp;
    if (!M || !M.connected || typeof M.call !== 'function') return false;
    const has = (n) => !Array.isArray(M.tools) || M.tools.includes(n);
    return ['session_undo', 'session_redo', 'markers_add', 'track_remove'].every(has);
  }

  /* Moving the loop or the punch range is a step of the engine's list, but not of the page's: an undo or redo of an edit
     made before it goes past it. `want`: the step that is looked for, by the engine's name. */
  const passes = HX.passesStep = (name, want) => /^set auto (loop|punch) range$/i.test(String(name || '')) && String(want || '').toLowerCase() !== String(name).toLowerCase();
  /* one step back; past the loop moves that came after step `end` */
  async function oneBack(end) {
    let r, n = 0;
    do { r = await call('session_undo', { count: 1 }); n++; } while (r.undoDepthAfter < r.undoDepthBefore && r.undoDepthBefore > end && passes(r.nextRedo));
    return { r, n };
  }

  /* how many steps the engine can take back now: no tool says it without one, so a marker is set and taken back at once.
     The engine could redo that marker: js/store.js knows it by its name and leaves it out. */
  const PROBE = 'HypnoDAW undo check';
  async function depth() {
    await call('markers_add', { name: PROBE, type: 'mark', bar: 1, beat: 1 });
    const r = await call('session_undo', { count: 1 });
    return Number(r && r.undoDepthAfter) || 0;
  }

  const routes = async () => {
    const r = await call('tracks_list');
    return ((r && r.tracks) || []).map((t) => String(t.id));
  };

  /* a plug-in put on a track that stays: removed again wherever it stands in the chain by now */
  async function takePlugin(id, added) {
    const name = (p) => (p && (p.displayName || p.name)) || '';
    const want = name((added.plugins || []).find((p) => p.index === added.pluginIndex)) || name(added.plugin);
    const info = await call('track_get_info', { id });
    const same = ((info && info.plugins) || []).filter((p) => name(p) === want);
    const hit = same.find((p) => p.index === added.pluginIndex) || same[same.length - 1];
    if (hit) await call('plugin_remove', { id, pluginIndex: hit.index });
  }

  /* the engine says a track could not be made and may leave an empty one behind all the same */
  async function noTrack(name, made) {
    const known = new Set([...made, ...((HX.S.session && HX.S.session.tracks) || []).map((t) => String(t.id))]);
    const r = await call('tracks_list');
    for (const t of (r && r.tracks) || []) {
      if (t.name === name && !known.has(String(t.id))) await call('track_remove', { track_id: String(t.id), confirm: true });
    }
  }

  function onTimeline(ids) {
    const want = new Set(ids);
    const out = [];
    const tracks = (HX.S && HX.S.session && HX.S.session.tracks) || [];
    tracks.forEach((t) => ((t && t.clips) || []).forEach((c) => { if (c && want.has(String(c.id))) out.push(String(c.id)); }));
    return out;
  }
  const reload = async () => {
    if (typeof HX.reloadKeepingHistory === 'function') await HX.reloadKeepingHistory();
    else if (typeof HX.loadFromEngine === 'function') await HX.loadFromEngine();
  };

  function makeJob(base) {
    const job = {
      base,
      end: null,
      tracks: [],
      regions: [],
      markers: [],
      others: [],
      takeBack(fn) { job.others.push(fn); },
      async call(tool, args, opts) {
        const had = tool === 'session_import_audio' ? await routes() : null;
        let r;
        try { r = await HX.mcp.call(tool, args || {}, opts); } catch (e) {
          if (tool === 'track_add_midi') await noTrack(args && args.name, job.tracks).catch(() => {});
          throw e;
        }
        const id = String((args && (args.id != null ? args.id : args.track_id)) || '');
        if (tool === 'region_copy_to_bbt' && r && r.regionId != null) job.regions.push(String(r.regionId));
        else if (tool === 'markers_add' && r && r.locationId != null) job.markers.push(String(r.locationId));
        else if (tool === 'tracks_add') ((r && r.created && r.created.routes) || []).forEach((x) => { if (x && x.id != null) job.tracks.push(String(x.id)); });
        else if (tool === 'track_add_midi') { const made = r && (r.trackId != null ? r.trackId : r.track_id != null ? r.track_id : r.id); if (made != null) job.tracks.push(String(made)); }
        else if (had) (await routes()).forEach((x) => { if (!had.includes(x)) job.tracks.push(x); });
        else if (/^plugin_add/.test(tool) && r && r.pluginIndex != null && !job.tracks.includes(id)) job.takeBack(() => takePlugin(id, r));
        else if (tool === 'group_create' && r && r.group && r.group.groupId != null) job.takeBack(() => call('group_delete', { group_id: String(r.group.groupId), confirm: true }));
        else if (tool === 'track_remove' && args) job.tracks = job.tracks.filter((id) => id !== String(args.track_id));
        return r;
      },
      /* the job is done: the song is read again and the undo list gets its one entry */
      async finish(label, hooks) {
        await job.close();
        const S = HX.S;
        if (!S || !Array.isArray(S.history)) return;
        const h = hooks || {};
        let now = job;
        S.history.push({
          label,
          ops: [],
          anew: true,
          t: Date.now(),
          undo: async () => { await now.drop(); if (h.undone) h.undone(); },
          redo: async () => {
            const again = await begin();
            if (!again) throw new Error('the engine is not running');
            try { await h.redo(again); } catch (e) { await again.drop(); throw e; }
            await again.close();
            now = again;
            if (h.redone) h.redone();
          },
        });
        S.future = [];
        if (HX.syncUndoRedo) HX.syncUndoRedo();
        if (HX.emit) HX.emit('history');
      },
      async close() {
        job.end = await depth();
        await reload();
      },
      /* everything the job did is taken back */
      async drop() {
        const drops = [];                                      // what could not be taken back
        const steady = async (fn) => { try { await fn(); } catch (e) { drops.push(e && e.message ? e.message : String(e)); } };
        await steady(async () => {
          if (job.end == null) job.end = await depth();        // it stopped half way
          if (job.end <= job.base) return;
          const { r, n } = await oneBack(job.end);
          if (!(r.undoDepthAfter < r.undoDepthBefore)) return;
          if (r.undoDepthBefore !== job.end) {                 // steps the page knows nothing of came after it: those stay
            await call('session_redo', { count: n });
            return;
          }
          if (r.undoDepthAfter > job.base) await call('session_undo', { count: r.undoDepthAfter - job.base });
        });
        for (const fn of job.others.slice().reverse()) await steady(fn);
        for (const id of job.tracks.slice().reverse()) await steady(() => call('track_remove', { track_id: id, confirm: true }));
        await steady(reload);
        /* the oldest steps of a long job were forgotten by the engine, and with them where it began */
        let left = onTimeline(job.regions);
        if (left.length) {
          await steady(() => call('session_undo', { count: left.length }));
          await steady(reload);
          left = onTimeline(job.regions);
          for (const id of left) await steady(() => call('region_remove', { region_id: id }));
        }
        const there = new Set(((HX.S.session && HX.S.session.locators) || []).map((m) => String((m && m.locationId) || '')));
        const marks = job.markers.filter((id) => there.has(id));
        for (const id of marks) await steady(() => call('markers_delete_by_location_id', { locationId: id }));
        if (left.length || marks.length) await steady(reload);
        if (drops.length && HX.log) HX.log('err', 'undo · ' + drops.join('; '));
      },
    };
    return job;
  }

  /* A new step empties the engine's own redo list, so what the page could redo with it is gone as well. Jobs are done
     anew, whatever the engine remembers: the ones that come next stay. */
  function pruneRedo() {
    const list = HX.S && HX.S.future;
    if (!Array.isArray(list)) return;
    /* a track made from slices or from a clip's notes is made anew by its redo as well */
    const anew = (e) => !!e && (e.anew || (Array.isArray(e.ops) && e.ops.length > 0 && e.ops.every((o) => o && o.param === 'sliceMidiTrack')));
    let from = list.length;
    while (from > 0 && anew(list[from - 1])) from--;
    list.splice(0, from);
  }

  async function begin() {
    if (!able()) return null;
    const base = await depth();
    pruneRedo();
    return makeJob(base);
  }

  /* For an edit that makes its track itself: takes the engine back from step `end` to step `base`, when `end` is still its
     last one. True when it did; steps that came after it stay. */
  async function backTo(base, end) {
    if (!able() || !(end > base)) return false;
    const { r, n } = await oneBack(end);
    if (!(r.undoDepthAfter < r.undoDepthBefore)) return false;
    if (r.undoDepthBefore !== end) { await call('session_redo', { count: n }); return false; }
    if (r.undoDepthAfter > base) await call('session_undo', { count: r.undoDepthAfter - base });
    return true;
  }

  /* One Undo for work the app itself does in the engine (a drum part, a built device, a pasted track): the page sees only
     what is there before and after it. `work` runs again for a redo and gives back what the app answered. o.tracks: tracks
     that stay and may get effects; o.done(answer) false: it did nothing worth keeping, so what is there is taken back. */
  const chain = async (id) => (((await call('track_get_info', { id }).catch(() => null)) || {}).plugins || []).map((p) => p.displayName || p.name || '');
  const racks = async () => {
    if (!(HX.mcp.tools || []).includes('rack_list')) return [];
    const r = await call('rack_list').catch(() => null);
    return ((r && r.racks) || []).map((x) => String(x.rack_id != null ? x.rack_id : x.rackId != null ? x.rackId : x.id));
  };
  function around(label, work, o) {
    const opt = o || {};
    const staying = (opt.tracks || []).filter(Boolean).map(String);
    const run = async () => {
      const job = await begin();
      if (!job) { const got = await work(); await reload(); return got; }
      const put = async (on) => {
        const had = await routes(), was = [], hadRacks = staying.length ? await racks() : [];
        for (const id of staying) was.push([id, await chain(id)]);
        try { return await work(); } finally {
          (await routes().catch(() => had)).forEach((id) => { if (!had.includes(id)) on.tracks.push(id); });
          for (const [id, before] of was) {
            const left = before.slice(), more = [];
            (await chain(id)).forEach((name, i) => { const at = left.indexOf(name); if (at >= 0) left.splice(at, 1); else more.push({ name, i }); });
            more.forEach((m) => on.takeBack(() => takePlugin(id, { pluginIndex: m.i, plugin: { name: m.name } })));
          }
          if (staying.length) (await racks()).filter((id) => !hadRacks.includes(id)).forEach((id) => on.takeBack(() => call('rack_delete', { rack_id: id, keep_plugins: true, confirm: true })));
        }
      };
      let got;
      try { got = await put(job); } catch (e) { await job.drop(); throw e; }
      if (opt.done && !opt.done(got)) { await job.drop(); return got; }
      await job.finish(label, { redo: put, undone: opt.undone, redone: opt.redone });
      return got;
    };
    return typeof HX.serial === 'function' ? HX.serial(run) : run();
  }

  HX.engineJob = { able, begin, around, pruneRedo, PROBE, depth: () => (able() ? depth() : Promise.resolve(null)), backTo };
})();
