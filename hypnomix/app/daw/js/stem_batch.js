/* HypnoDAW · split the stems of many clips or files with one action.

   HX.stemBatch.open()        asks what to split (the selected audio clips, else files or a folder) and starts it
   HX.stemBatch.menuItems(f)  the entry for the menu of several selected clips; f: [{ track, clip }]

   The queue belongs to the app (hypnomix/app/daw_stem_batch.py), so it goes on through a reload. This page shows it in a
   small panel (#hxStemBatch) and, at the end, puts the stems into the song as ONE step of the undo list: each clip gets
   its own folded group of new tracks, under the clip's track and at the clip's place, and the clip itself is muted.
   What was done to the original is done to the stems (track_copy.js): the clip's gain, fades, line and warp to each stem's
   clip, the track's effects, sends, fader and pan to the group they play through. One split clip comes in the same way. */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});
  const URL_ = '/api/daw/separate-stems/batch';
  const h = (...a) => HX.h(...a);
  const toast = (msg, ms, opts) => { if (typeof HX.toast === 'function') HX.toast(msg, ms || 4500, opts); };
  const plural = (n, one, many) => n + ' ' + (n === 1 ? one : many);
  const errText = (e) => String((e && e.message) || e || 'it did not work');
  const post = (action, body) => HX.api.post(URL_ + (action ? '/' + action : ''), body);

  /* ---- the song that is open ---- */
  function songFolder() {
    const s = (HX.S && HX.S.session) || {};
    return String(s.dir || s.folder || s.path || HX.engineSessionPath || '').trim();
  }
  const sameFolder = (a, b) => {
    const plain = (p) => String(p || '').replace(/\\/g, '/').replace(/\/[^/]*\.ardour$/, '').replace(/\/+$/, '');
    return !!plain(a) && plain(a) === plain(b);
  };
  const engineOn = () => !!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function') && !HX.userMock;
  const blocked = () => (typeof HX.editBlocked === 'function' && HX.editBlocked()) || '';

  /* the selected audio clips, in the order they are heard */
  function chosenClips(found) {
    const list = found || (HX.selectedClipIds ? HX.selectedClipIds() : []).map((id) => HX.findClip(id));
    return list.filter((f) => f && f.clip && f.clip.kind === 'audio').sort((a, b) => (a.clip.start || 0) - (b.clip.start || 0));
  }

  /* clips with one name get the bar they start in, so the list and the groups can be told apart */
  function clipNames(found) {
    const plain = found.map((f) => String(f.clip.name || f.track.name || 'Clip').trim());
    const seen = {};
    return plain.map((n, i) => {
      if (plain.indexOf(n) === plain.lastIndexOf(n)) return n;
      let name = n + ' (bar ' + Math.floor(HX.barOf ? HX.barOf(found[i].clip.start || 0) : (found[i].clip.start || 0) / 4 + 1) + ')';
      seen[name] = (seen[name] || 0) + 1;
      if (seen[name] > 1) name += ' ' + seen[name];
      return name;
    });
  }

  async function clipItems(found) {
    const names = clipNames(found), out = [];
    let stretched = 0;
    for (let i = 0; i < found.length; i++) {
      const { track, clip } = found[i];
      const src = await HX.stemSeparate.clipSource(clip);
      const it = { path: src.path, name: names[i], clip_id: String(clip.id), track_id: String(track.id), start_beat: Number(clip.start) || 0 };
      const role = HX.stemSeparate.inferClipRole(track, clip);
      if (role) it.clip_role = role;
      if (src.paths.length > 1) it.paths = src.paths;
      if (src.warped) stretched++;                     // its file runs at another speed, so it is split whole
      else {
        if (src.offsetS != null) it.source_offset_s = src.offsetS;
        if (src.lengthS != null) it.length_s = src.lengthS;
      }
      out.push(it);
    }
    return { items: out, stretched };
  }

  /* ---- the question before it starts ---- */
  const AUDIO = 'audio/*,.wav,.wave,.aif,.aiff,.flac,.mp3,.m4a,.aac,.ogg,.opus,.wma,.caf';
  let asking = false;

  async function open(opts) {
    const o = opts || {};
    if (!HX.api || !HX.api.inApp) return toast('Splitting stems needs the HypnoDAW app. Open this song there and try again.');
    if (!engineOn() || !songFolder()) return toast('Open a song first. The stems go into it.');
    if (asking) return null;
    asking = true;
    try { return await ask(o); } catch (e) { toast('The splits did not start: ' + errText(e), 6000); return null; } finally { asking = false; }
  }

  async function ask(o) {
    const found = o.files ? [] : chosenClips(o.found);
    const modes = HX.stemSeparate.STEM_MODES;
    const st = { mode: '4stem', clips: found.length ? await clipItems(found) : null, files: [], folder: '', look: 0 };
    const beat = typeof HX.pos === 'function' ? Math.max(0, HX.pos()) : 0;
    const what = h('div.hx-sb-what');
    const pick = h('select', { 'aria-label': 'How to split', id: 'hxStemBatchMode' },
      Object.keys(modes).map((k) => h('option', { value: k }, modes[k].shortLabel)));
    const about = h('small.hx-sb-about');
    const room = h('p.hx-sb-room', { role: 'status' });
    const input = h('input', { type: 'file', multiple: true, accept: AUDIO, style: { display: 'none' } });
    const body = h('div.hx-sb-ask', null, what, h('label', null, 'Split each into ', pick), about, room, input);

    const okButton = () => { const d = body.closest('.hx-confirm'); return d && d.querySelector('.confirm > .row .btn.primary'); };
    const count = () => (st.clips ? st.clips.items.length : st.files.length);
    const allow = (yes) => {
      const b = okButton();
      if (!b) return;
      b.disabled = !yes;
      if (yes && (!document.activeElement || document.activeElement === document.body)) b.focus();   // a switched-off button loses it
    };

    /* what it needs on the disk, before anything starts */
    async function look() {
      const turn = ++st.look;
      about.textContent = modes[st.mode].description;
      const items = st.clips ? st.clips.items : (st.folder ? [{ path: st.folder }] : []);
      if (!items.length) {
        room.className = 'hx-sb-room';
        room.textContent = st.files.length ? 'The free space on the disk is checked before the first split.' : '';
        return allow(st.files.length > 0);
      }
      room.className = 'hx-sb-room';
      room.textContent = 'Checking the free space…';
      allow(false);
      let r;
      try { r = await post('', { items, mode: st.mode, session_dir: songFolder(), check: true }); } catch (e) { r = { error: errText(e) }; }
      if (turn !== st.look) return;
      const bad = r.error || r.missing || (r.enough === false && r.message) || '';
      room.className = 'hx-sb-room' + (bad ? ' bad' : '');
      const n = st.folder && r.count ? plural(r.count, 'file', 'files') + ' in this folder. ' : '';
      room.replaceChildren(bad || (n + 'Needs about ' + r.need_text + ' on the disk' + (r.free_text ? ' (' + r.free_text + ' free)' : '') + '.'));
      if (r.missing) room.append(' ', h('button.btn.sm', { type: 'button', onclick: () => { body.closest('.hx-confirm').querySelector('.confirm > .row .btn').click(); openExtras(); } }, 'Open Setup'));
      allow(!bad);
    }

    const setFiles = (list) => {
      st.files = list.filter((f) => f && !(HX.isMidiFile && HX.isMidiFile(f.name)) && !/^\./.test(f.name));
      st.folder = '';
      draw();
    };
    input.addEventListener('change', () => { const l = Array.from(input.files || []); input.value = ''; if (l.length) setFiles(l); });
    async function chooseFolder() {
      let r;
      try { r = await HX.api.post('/api/pick', { kind: 'folder' }); } catch (e) { return toast(errText(e), 5000); }
      if (r && r.path) { st.folder = String(r.path); st.files = []; draw(); }
    }

    function draw() {
      if (st.clips) {
        const names = st.clips.items.map((it) => it.name);
        what.replaceChildren(
          h('p', null, names.slice(0, 4).join(', ') + (names.length > 4 ? ' and ' + (names.length - 4) + ' more' : '')),
          h('p', null, 'Each clip gets its own folded group of new tracks, at the same place. The clips themselves are kept, muted. One Undo takes it all back.'));
        if (st.clips.stretched) {
          what.append(h('p', null, plural(st.clips.stretched, 'clip is', 'clips are') + ' stretched to the song’s tempo: the stems are stretched the same way.'));
        }
        what.append(h('button.btn.ghost.sm', { type: 'button', onclick: () => { st.clips = null; title(); draw(); } }, 'Choose files instead…'));
      } else {
        const got = st.folder ? st.folder.split(/[\\/]/).pop() : (st.files.length ? plural(st.files.length, 'file', 'files') + ': '
          + st.files.slice(0, 3).map((f) => f.name).join(', ') + (st.files.length > 3 ? '…' : '') : 'Drop audio files or a folder here');
        const zone = h('div.hx-sb-drop', null, h('span', null, got), h('div.row', null,
          h('button.btn.sm', { type: 'button', onclick: () => input.click() }, 'Choose files…'),
          h('button.btn.sm', { type: 'button', onclick: chooseFolder }, 'Choose a folder…')));
        zone.addEventListener('dragover', (e) => { e.preventDefault(); e.stopPropagation(); zone.classList.add('over'); });
        zone.addEventListener('dragleave', () => zone.classList.remove('over'));
        zone.addEventListener('drop', async (e) => {
          e.preventDefault(); e.stopPropagation(); zone.classList.remove('over');
          const l = HX.chatDrop && HX.chatDrop.extractDropped ? (await HX.chatDrop.extractDropped(e.dataTransfer)).files : Array.from(e.dataTransfer.files || []);
          if (l.length) setFiles(l); else toast('No audio files were found in there');
        });
        what.replaceChildren(zone, h('p', null, 'The stems come one file after another from the playhead, each file in its own folded group. Your files stay as they are.'));
      }
      look();
    }
    const heading = () => (st.clips ? 'Split stems for ' + plural(count(), 'clip', 'clips') : 'Split stems of audio files');
    const title = () => { const t = body.closest('.hx-confirm'); if (t) t.querySelector('h3').textContent = heading(); };
    pick.addEventListener('change', () => { st.mode = pick.value; look(); });
    const answer = HX.dialog({ title: heading(), body, cancel: false,
      buttons: [{ label: 'Cancel', value: false }, { label: 'Split stems', value: true, kind: 'primary', focus: true }] });
    draw();
    if (!(await answer)) return null;

    let items = st.clips ? st.clips.items : [];
    if (st.folder) items = [{ path: st.folder, start_beat: beat }];
    for (let i = 0; i < st.files.length && !st.clips && !st.folder; i++) {
      const f = st.files[i];
      try {
        const up = await HX.uploadForImport(f, (p) => toast('Reading ' + f.name + ' · ' + Math.round(p * 100) + '%' + (st.files.length > 1 ? ' (' + (i + 1) + ' of ' + st.files.length + ')' : ''), 4000));
        items.push({ path: up.path, name: f.name.replace(/\.[^.]+$/, ''), start_beat: beat });
      } catch (e) { toast(f.name + ' was left out: ' + errText(e), 6000); }
    }
    return items.length ? start(items, st.mode) : null;
  }

  function openExtras() {
    if (typeof window.openSetup === 'function') window.openSetup('extras');
    else if (HX.openAppOverlay) HX.openAppOverlay('setup');
  }

  async function start(items, mode) {
    const r = await post('', { items, mode, session_dir: songFolder() });
    if (!r.ok) {
      toast(r.error, 9000, r.missing_ml ? { action: { label: 'Open Setup', onClick: openExtras } } : undefined);
      return null;
    }
    toast('Splitting the stems of ' + plural(r.added, 'clip', 'clips') + '. You can keep working.', 4500);
    ui.shut = '';
    refresh();
    return r;
  }

  /* ---- putting the finished stems into the song ---- */
  /* What goes where. A file has no clip: the files follow each other from the playhead. A loop that is used many times on
     one track gives the same stems each time, so those share one group. */
  function plan(all) {
    const sr = Number(HX.S.session.sampleRate) || 48000;
    const spent = {}, groups = [], byKey = {}, names = {};
    all.forEach((it) => {
      let pos;
      const hit = it.clip_id && HX.findClip ? HX.findClip(it.clip_id) : null;
      if (it.clip_id) pos = HX.beatsToSamples(Number(hit ? hit.clip.start : it.start_beat) || 0);
      else {
        const from = Number(it.start_beat) || 0;
        pos = HX.beatsToSamples(from) + Math.round((spent[from] || 0) * sr);
        spent[from] = (spent[from] || 0) + (Number(it.seconds) || 0);
      }
      if (it.state !== 'done' || it.placed || !it.stems.length) return;
      const track = hit ? String(hit.track.id) : (it.track_id && HX.track(it.track_id) ? String(it.track_id) : '');
      const key = track && it.clip_id ? track + '|' + it.stems.map((s) => s.path).join('|') : '';
      let g = key && byKey[key];
      if (!g) {
        g = { name: it.name, after: track, stems: it.stems, at: [], from: [], items: [], clips: [] };
        groups.push(g);
        if (key) byKey[key] = g;
      }
      g.at.push(pos);
      g.from.push(hit ? String(it.clip_id) : '');
      g.items.push(it.id);
      if (it.clip_id) g.clips.push(String(it.clip_id));
    });
    groups.forEach((g) => {                            // "Loop (bar 5)" for a group that holds all the places of the loop
      if (g.at.length > 1) g.name = g.name.replace(/ \(bar \d+\)( \d+)?$/, '');
      names[g.name] = (names[g.name] || 0) + 1;
      if (names[g.name] > 1) g.name += ' ' + names[g.name];
    });
    return groups;
  }

  async function addGroup(job, g, last, left) {
    const had = job.tracks.length, muted = [], copy = HX.trackCopy;
    let gid = null;
    try {
      const ids = [], faders = [];
      for (const s of g.stems) {
        const args = { type: 'audio', count: 1, name: s.name || g.name + ' · ' + s.label };
        const anchor = ids[ids.length - 1] || last[g.after] || g.after;
        if (anchor) Object.assign(args, { insert: 'after', relativeToId: anchor });
        await job.call('tracks_add', args, { quiet: true });
        const id = job.tracks[job.tracks.length - 1];
        if (job.tracks.length !== had + ids.length + 1) throw new Error('the engine made no track');
        ids.push(id);
        if (s.color) await job.call('track_set_color', { track_id: id, color: s.color }, { quiet: true }).catch(() => {});
        for (let n = 0; n < g.at.length; n++) {
          const pos = g.at[n], clip = copy && g.from && g.from[n];
          /* not through the job: it would list the tracks before and after each file, and there is no new one. The page asks
             the engine nothing else while it reads a file (mcp.js) */
          let r;
          HX.mcp._importing = (HX.mcp._importing || 0) + 1;
          try { r = await HX.mcp.call('session_import_audio', { paths: [s.path], mode: 'to_track', track_id: id, position_samples: pos }, { timeoutMs: 600000, quiet: true }); }
          finally { HX.mcp._importing = Math.max(0, HX.mcp._importing - 1); }
          const no = ((r && r.failed) || [])[0];
          if (no) throw new Error(no.error || no.reason || 'a stem could not be read');
          const made = ((r && r.imported) || [])[0];
          if (clip && made && made.regionId != null) left.push(...await copy.clip(job.call, clip, String(made.regionId)));
        }
        /* a stem with one side is played 3 dB down in the middle, one with two sides is not */
        const low = copy && g.after ? await copy.monoDb(job.call, id) : 0;
        faders.push({ id, db: low });
        if (low) await job.call('track_set_fader_db', { id, db: low }, { quiet: true });
      }
      for (const id of g.clips) {
        const hit = HX.findClip(id);
        if (!hit || hit.clip.muted) continue;
        await job.call('region_mute', { region_id: id, muted: true }, { quiet: true });
        muted.push(id);
      }
      let made = null;
      for (let n = 1; !made; n++) {                    // a second split of the same clip is a group of its own
        try { made = await job.call('group_create', { name: g.name + ' · stems' + (n > 1 ? ' ' + n : ''), track_ids: ids }, { quiet: true }); }
        catch (e) { if (n >= 20 || !/exists already/.test(errText(e))) throw e; }
      }
      gid = made && made.group && made.group.groupId;
      if (copy && g.after && made.group && made.group.busId != null) left.push(...await copy.strip(HX.mcp.call.bind(HX.mcp), g.after, String(made.group.busId), faders));   // it goes with its group
      if (gid != null) await job.call('group_set', { group_id: String(gid), folded: true }, { quiet: true }).catch(() => {});
      if (g.after) last[g.after] = ids[ids.length - 1];
      return ids;
    } catch (e) {                                      // half a split is no split
      for (const id of muted) await job.call('region_mute', { region_id: id, muted: false }, { quiet: true }).catch(() => {});
      if (gid != null) await job.call('group_delete', { group_id: String(gid), confirm: true }, { quiet: true }).catch(() => {});
      for (const id of job.tracks.slice(had).reverse()) {
        await job.call('track_remove', { track_id: id, confirm: true }, { quiet: true }).catch(() => {});
      }
      throw e;
    }
  }

  /* after the song is read again the page's tracks are new objects: which part of a song each one is */
  function tag(done) {
    done.forEach(({ g, ids }) => ids.forEach((id, i) => {
      const t = HX.track(id);
      if (!t) return;
      const more = { stemRole: g.stems[i].role, isSeparatedStem: true, sourceKind: 'separated_stem' };
      Object.assign(t, more, { stemPath: g.stems[i].path });
      (t.clips || []).forEach((c) => Object.assign(c, more));
    }));
  }

  /* one step of the undo list; resolves to { items: [ids that are in the song], failed: [words], left: [what the stems
     do not have of the original], ids: [the new tracks] } */
  function putIn(groups, onEach, label) {
    const run = async () => {
      const job = await HX.engineJob.begin();
      if (!job) throw new Error('the engine is not ready');
      const fill = async (j, list, each) => {
        const done = [], failed = [], left = [], last = {}, song = songFolder();
        for (const g of list) {
          if (each) await each(null, done.length + failed.length + 1);
          let ids = null;
          try { const lost = []; ids = await addGroup(j, g, last, lost); left.push(...lost); done.push({ g, ids }); } catch (e) { failed.push(g.name + ': ' + errText(e)); }
          /* tracks of this song have no meaning in another one: nothing more is touched, not even taken back */
          if (!sameFolder(song, songFolder())) throw Object.assign(new Error('another song was opened'), { left: true });
          if (each && ids) await each(g, 0);
        }
        return { done, failed, left };
      };
      let got;
      try { got = await fill(job, groups, onEach); } catch (e) { if (!e.left) await job.drop(); throw e; }
      if (!got.done.length) { await job.drop(); return { items: [], failed: got.failed, left: [], ids: [] }; }
      const kept = got.done.map((d) => d.g);
      const n = kept.reduce((sum, g) => sum + g.items.length, 0);
      let now = got.done;
      await job.finish(label || 'Split stems of ' + plural(n, 'clip', 'clips'), {
        redo: async (again) => {
          const r = await fill(again, kept, null);
          if (r.failed.length) throw new Error(r.failed[0]);
          now = r.done;
        },
        redone: () => tag(now),
      });
      tag(now);
      return { items: kept.reduce((all, g) => all.concat(g.items), []), failed: got.failed, left: got.left, ids: now.reduce((all, d) => all.concat(d.ids), []) };
    };
    return typeof HX.serial === 'function' ? HX.serial(run) : run();
  }

  const notSame = (left) => (left && left.length ? '. Not carried over from the original: ' + HX.trackCopy.words(left) : '');

  /* this page, also after a reload: it may go on with what it had begun to put in */
  const pageId = (() => {
    const fresh = Math.random().toString(36).slice(2, 12);
    try { const k = sessionStorage.getItem('hx.stemBatchPage') || fresh; sessionStorage.setItem('hx.stemBatchPage', k); return k; } catch (_) { return fresh; }
  })();
  const tried = new Set();                             // a batch the engine refused is tried again only when asked

  async function place(b) {
    if (ui.placing) return false;
    ui.placing = b.id;
    draw();
    let said = '';
    try {
      const mine = await post('claim', { id: b.id, page: pageId });
      if (!mine.mine) return false;
      const groups = plan(mine.items);
      const r = await putIn(groups, async (g, n) => {
        if (g) return post('placed', { id: b.id, items: g.items, more: true }).catch(() => {});   // a reload in the middle adds nothing twice
        ui.note = 'Adding them to the song · ' + n + ' of ' + groups.length;
        return draw();
      });
      await post('placed', { id: b.id, items: r.items }).catch(() => {});
      if (r.failed.length) { tried.add(b.id); said = 'Some stems could not be added: ' + r.failed[0]; } else if (r.items.length) {
        toast('The stems of ' + plural(r.items.length, 'clip are', 'clips are') + ' in the song, ' + (r.items.length === 1 ? 'in a folded group' : 'each in a folded group') + notSame(r.left), 9000,
          { action: { label: 'Undo', onClick: () => HX.undo && HX.undo() } });
      }
      if (r.items.length && HX.timeTravel && typeof HX.timeTravel.autoSnapshot === 'function') {
        HX.timeTravel.autoSnapshot('stem_separate', 'Split stems of ' + plural(r.items.length, 'clip', 'clips'), { mode: b.mode, stemCount: r.items.length });
      }
      return !r.failed.length;
    } catch (e) {
      tried.add(b.id);
      said = 'The stems could not be added yet: ' + errText(e);
      return false;
    } finally {
      ui.placing = '';
      ui.note = '';
      if (said) { toast(said, 7000); if (HX.log) HX.log('err', 'stem batch · ' + said); }
      refresh();
    }
  }

  /* ---- the small panel ---- */
  const ui = { el: null, batch: null, placing: '', note: '', details: false, shut: '', timer: 0, asked: 0, parts: null, key: '', rows: '' };
  const going = (b) => b.state === 'run' || b.state === 'paused';
  const here = (b) => sameFolder(b.session_dir, songFolder());

  async function refresh() {
    clearTimeout(ui.timer);
    if (!HX.api || !HX.api.inApp) return;
    const turn = ++ui.asked;
    let list = null;
    try { list = (await HX.api.get(URL_)).batches || []; } catch (_) { /* asked again below */ }
    if (turn !== ui.asked) return;
    if (list) {
      ui.batch = list.find(going) || list.slice().reverse().find((b) => here(b)) || null;
      draw();
      const ready = !ui.placing && engineOn() && !blocked() && !HX.mcp._importing
        && list.find((b) => !going(b) && b.to_place && here(b) && !b.earlier && !tried.has(b.id));
      if (ready) place(ready);
    }
    const b = ui.batch;
    if (!list || (b && (going(b) || (b.to_place && !b.earlier && !tried.has(b.id))))) ui.timer = setTimeout(refresh, list && b.state === 'run' ? 1000 : 3000);
  }

  async function press(action, more) {
    const b = ui.batch;
    if (!b) return;
    try {
      const r = await post(action, Object.assign({ id: b.id }, more || {}));
      if (r && r.missing_ml) toast(r.error, 9000, { action: { label: 'Open Setup', onClick: openExtras } });
    } catch (e) { toast(errText(e), 5000); }
    refresh();
  }

  function minutes(s) {
    if (!(s > 0)) return '';
    return s < 50 ? 'less than a minute left' : 'about ' + plural(Math.max(1, Math.round(s / 60)), 'minute', 'minutes') + ' left';
  }

  function words(b) {
    if (ui.placing === b.id) return { head: 'Stems are ready', line: ui.note || 'Adding them to the song…' };
    const at = b.total - b.waiting;
    const song = here(b) ? '' : ' · for ' + String(b.session_dir).split(/[\\/]/).pop();
    if (b.stopping) return { head: 'Stopping…', line: 'What is finished is kept' };
    if (b.state === 'run') return { head: 'Splitting stems · ' + Math.max(1, at) + ' of ' + b.total + song, line: Math.round(b.pct) + '%' + (minutes(b.left) ? ' · ' + minutes(b.left) : '') };
    if (b.state === 'paused') return { head: 'Stem splits paused' + song, line: b.items.some((it) => it.state === 'running') ? 'This clip is finished first' : at + ' of ' + b.total + ' done' };
    if (b.error) return { head: 'Stem splits stopped', line: b.error };
    if (b.state === 'stopped') return { head: 'Stem splits were interrupted', line: b.done + ' of ' + b.total + ' are ready' };
    if (b.to_place) return { head: 'Stems are ready', line: plural(b.to_place, 'clip is', 'clips are') + ' not in the song yet' };
    return { head: plural(b.failed, 'clip', 'clips') + ' could not be split', line: b.done ? 'The other ' + (b.done === 1 ? 'one is' : b.done + ' are') + ' in the song' : '' };
  }

  function buttons(b) {
    if (ui.placing === b.id || b.stopping) return [];
    const out = [];
    const add = (label, fn, kind) => out.push([label, fn, kind || '']);
    if (b.state === 'run') add('Pause', () => press('pause'));
    if (b.state === 'paused') add('Go on', () => press('resume'), 'primary');
    if (going(b)) { add('Cancel', () => press('cancel')); return out; }
    if (b.missing_ml) add('Open Setup', openExtras);
    if (b.waiting) add('Go on', () => press('resume'), 'primary');
    if (b.to_place && here(b)) add('Add to the song', () => { const why = blocked(); if (why) toast(why); else { tried.delete(b.id); place(b); } }, b.waiting ? '' : 'primary');
    if (b.failed) add('Try again', () => press('retry'), b.waiting || b.to_place ? '' : 'primary');
    add('Close', () => press('dismiss'));
    return out;
  }

  const STATE = { waiting: 'Waiting', done: 'Ready', cancelled: 'Cancelled' };
  function rowText(it) {
    if (it.state === 'running') return Math.round(it.pct) + '%';
    if (it.state === 'failed') return it.error || 'It did not work';
    return it.placed ? 'In the song' : STATE[it.state] || '';
  }

  function build() {
    const p = { head: h('strong'), line: h('small'), fill: h('i'), row: h('div.row'), list: h('ul', { hidden: true }) };
    p.more = h('button.btn.ghost.sm', { type: 'button', 'aria-expanded': 'false', onclick: () => { ui.details = !ui.details; draw(); } }, 'Details');
    p.bar = h('div.hx-sb-bar', { role: 'progressbar', 'aria-label': 'Stem splits', 'aria-valuemin': '0', 'aria-valuemax': '100' }, p.fill);
    ui.parts = p;
    ui.key = ui.rows = '';
    ui.el = h('div#hxStemBatch.hx-stem-batch', { role: 'region', 'aria-label': 'Stem splits' },
      h('div.hx-sb-head', null, p.head, p.more), p.line, p.bar, p.list, p.row);
    document.body.append(ui.el);
  }

  /* clear of the Assistant and of the first offer of a tour, wherever they are now */
  function settle() {
    const box = (sel) => { const e = document.querySelector(sel), r = e && e.getBoundingClientRect(); return r && r.width && r.height ? r : null; };
    const vw = window.innerWidth, vh = window.innerHeight, chat = box('#assistant'), offer = box('.tour-offer'), status = box('.status');
    let right = 16, bottom = status ? Math.ceil(vh - status.top) + 10 : 44;
    if (chat && chat.width > vw * 0.6) { if (chat.top > 260) bottom = Math.max(bottom, Math.ceil(vh - chat.top) + 10); }
    else if (chat && chat.right > vw - 60 && chat.left > 360) right = Math.ceil(vw - chat.left) + 12;
    if (offer && offer.left > 360) right = Math.max(right, Math.ceil(vw - offer.left) + 12);
    ui.el.style.right = right + 'px';
    ui.el.style.bottom = bottom + 'px';
  }

  function draw() {
    const b = ui.batch;
    if (typeof document === 'undefined') return;
    /* all finished and on its way into the song: the panel stays until it is there */
    const show = b && (going(b) || ui.placing === b.id || b.to_place || b.failed || b.waiting || b.error);
    if (!show) {
      if (ui.el) { ui.el.remove(); ui.el = null; }
      return;
    }
    if (!ui.el) build();
    const p = ui.parts, w = words(b), acts = buttons(b);
    p.head.textContent = w.head;
    p.line.textContent = w.line;
    p.bar.hidden = !(going(b) || ui.placing === b.id);
    p.bar.setAttribute('aria-valuenow', String(Math.round(b.pct)));
    p.fill.style.width = Math.max(0, Math.min(100, b.pct)) + '%';
    const key = b.id + '|' + acts.map((a) => a[0] + a[2]).join();
    if (key !== ui.key) {                              // the buttons stay the same elements while they mean the same
      ui.key = key;
      p.row.replaceChildren(...acts.map(([label, fn, kind]) => h('button.btn.sm' + (kind ? '.' + kind : ''), { type: 'button', onclick: fn }, label)));
    }
    p.more.setAttribute('aria-expanded', String(ui.details));
    p.list.hidden = !ui.details;
    const rows = JSON.stringify([ui.details, going(b), b.items.map((it) => [it.id, it.state, it.pct, it.placed, it.error])]);
    if (rows !== ui.rows) {
      ui.rows = rows;
      const had = document.activeElement && document.activeElement.getAttribute('data-item');
      p.list.replaceChildren(...(ui.details ? b.items : []).map((it) => h('li' + (it.state === 'failed' ? '.bad' : ''), null,
        h('span.hx-sb-name', { title: it.name }, it.name), h('span', null, rowText(it)),
        it.state === 'failed' ? h('button.btn.sm', { type: 'button', 'data-item': it.id, 'aria-label': 'Try ' + it.name + ' again', onclick: () => press('retry', { item: it.id }) }, 'Try again') : null)));
      const again = had && p.list.querySelector('[data-item="' + had + '"]');
      if (again) again.focus();
    }
    settle();
  }

  function menuItems(found) {
    const clips = chosenClips(found);
    if (clips.length < 2) return [];
    return [{ sep: true }, { label: 'Split Stems for ' + clips.length + ' Clips…', run: () => open({ found: clips }) }];
  }

  HX.stemBatch = { open, menuItems, refresh, plan, putIn, notSame, clipNames, count: () => chosenClips().length };
  if (typeof HX.on === 'function') {
    let soon = 0;
    HX.on('session', () => { clearTimeout(soon); soon = setTimeout(() => { if (!ui.placing) refresh(); }, 600); });
  }
})();
