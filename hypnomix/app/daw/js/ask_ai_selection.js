/* Universal Right-Click "Ask AI About Selection" Modal
 * Lets producers right-click any clip, multi-clip selection, highlighted timeline section,
 * track header, or mixer channel and send a context-rich natural-language request directly
 * to the bottom AI Assistant (which executes the edit live and reports back).
 */
(() => {
  'use strict';
  const HX = (window.HX = window.HX || {});

  function h(tag, attrs, ...children) {
    if (typeof HX.h === 'function') return HX.h(tag, attrs, ...children);
    const parts = tag.split(/(?=[.#])/);
    const el = document.createElement(parts[0] || 'div');
    for (let i = 1; i < parts.length; i++) {
      if (parts[i][0] === '#') el.id = parts[i].slice(1);
      else if (parts[i][0] === '.') el.classList.add(parts[i].slice(1));
    }
    if (attrs) {
      Object.keys(attrs).forEach((k) => {
        const v = attrs[k];
        if (v == null || v === false) return;
        if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
        else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
        else el.setAttribute(k, v === true ? '' : String(v));
      });
    }
    children.flat(Infinity).forEach((c) => {
      if (c == null || c === false) return;
      el.append(typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c);
    });
    return el;
  }

  function beatsPerBar(bar) {
    /* a song that starts before its first whole bar has a short bar 1: a part is written in the bars after it */
    const from = HX.grid && HX.grid.pickup && HX.grid.pickup() ? 2 : 1;
    if (HX.grid && HX.grid.map && HX.grid.barLength) return HX.grid.barLength(Math.max(bar || 1, from));
    const sess = (HX.S && HX.S.session) || {};
    const m = Array.isArray(sess.meter) ? sess.meter : [4, 4];
    const num = Math.max(1, Number(m[0]) || 4);
    const den = Math.max(1, Number(m[1]) || 4);
    return (num * 4) / den;
  }

  /* bars as the ruler counts them (js/tempogrid.js): in a song that follows a player they are not all equally long */
  const barPos = (beat) => (typeof HX.barOf === 'function' ? HX.barOf(beat) : (Number(beat) || 0) / beatsPerBar() + 1);
  const beatToBar = (beat) => Math.max(1, Math.floor(barPos(beat) + 1e-6));
  /* the last bar something that ends at this beat reaches into */
  const beatToLastBar = (beat) => Math.ceil(barPos(beat) - 1 - 1e-6);

  function safeLabel(s) {
    return String(s || '').replace(/[\r\n\[\]]+/g, ' ').trim().slice(0, 80);
  }

  function buildContextSummary(ctx) {
    const sess = (HX.S && HX.S.session) || {};
    const bpm = Math.round(Number(sess.tempo) || 120);
    const key = sess.key && !sess._keyDefault ? safeLabel(sess.key) + (sess.scale ? (' ' + safeLabel(sess.scale)) : '') : '';
    const badges = [];
    const lines = [];
    let title = 'Ask AI About Selection';
    let scopeKind = (ctx && ctx.kind) || 'song';

    if (ctx && ctx.kind === 'scene') {
      const sName = safeLabel(ctx.sceneName || ('Scene ' + ((Number(ctx.sceneIndex) || 0) + 1)));
      title = ctx.track && ctx.track.name
        ? ('Ask AI · ' + safeLabel(ctx.track.name) + ' · ' + sName)
        : ('Ask AI · Session Scene "' + sName + '"');
      badges.push('Session View');
      badges.push(sName);
      if (ctx.track && ctx.track.name) {
        const tName = safeLabel(ctx.track.name);
        badges.push('Track: ' + tName);
        lines.push('Target: Session View clip slot on track "' + tName + '" (id ' + safeLabel(ctx.track.id) + ') in scene "' + sName + '" (row ' + ((Number(ctx.sceneIndex) || 0) + 1) + ').');
      } else {
        lines.push('Target: Session View scene "' + sName + '" (row ' + ((Number(ctx.sceneIndex) || 0) + 1) + ').');
      }
    } else if (ctx && ctx.kind === 'section' && Number.isFinite(ctx.startBeat) && Number.isFinite(ctx.endBeat)) {
      const sb = beatToBar(ctx.startBeat);
      const eb = Math.max(sb, beatToLastBar(ctx.endBeat));
      title = ctx.sectionName
        ? ('Ask AI · ' + safeLabel(ctx.sectionName) + ' (Bars ' + sb + '–' + eb + ')')
        : ('Ask AI · Bars ' + sb + '–' + eb);
      badges.push('Bars ' + sb + '–' + eb);
      if (ctx.track && ctx.track.name) {
        badges.push('Track: ' + safeLabel(ctx.track.name));
        lines.push('Target: Track "' + safeLabel(ctx.track.name) + '" (id ' + safeLabel(ctx.track.id) + ') during Bars ' + sb + '–' + eb + ' (beats ' + ctx.startBeat.toFixed(2) + '–' + ctx.endBeat.toFixed(2) + ').');
      } else {
        const tCount = Array.isArray(sess.tracks) ? sess.tracks.length : 0;
        badges.push(tCount > 0 ? ('All ' + tCount + ' tracks') : 'Full Song');
        lines.push('Target: Selected song section Bars ' + sb + '–' + eb + ' (beats ' + ctx.startBeat.toFixed(2) + '–' + ctx.endBeat.toFixed(2) + ') across the session.');
      }
    } else if (ctx && ctx.kind === 'clips' && Array.isArray(ctx.clips) && ctx.clips.length > 0) {
      const uniqueTracks = [];
      let minB = Infinity;
      let maxB = -Infinity;
      const items = ctx.clips.filter((x) => x && typeof x === 'object');   /* a stale selection can hold empty slots */
      items.forEach((item) => {
        if (item.track && item.track.name && !uniqueTracks.includes(item.track.name)) {
          uniqueTracks.push(item.track.name);
        }
        if (item.clip) {
          const st = Number(item.clip.start) || 0;
          const en = st + Math.max(0.25, Number(item.clip.len) || 4);
          if (st < minB) minB = st;
          if (en > maxB) maxB = en;
        }
      });
      const sb = Number.isFinite(minB) ? beatToBar(minB) : 1;
      const eb = Number.isFinite(maxB) ? Math.max(sb, beatToLastBar(maxB)) : sb;
      title = 'Ask AI · ' + ctx.clips.length + ' Selected Clips';
      badges.push(ctx.clips.length + ' clips');
      badges.push(uniqueTracks.length + ' track' + (uniqueTracks.length === 1 ? '' : 's'));
      badges.push('Bars ' + sb + '–' + eb);
      const clipNames = items.slice(0, 6).map((x) => '"' + safeLabel(x.clip && x.clip.name || 'Clip') + '" on ' + safeLabel(x.track && x.track.name || 'Track')).join(', ');
      lines.push('Target: ' + ctx.clips.length + ' selected clips (' + clipNames + (ctx.clips.length > 6 ? ', …' : '') + ') spanning Bars ' + sb + '–' + eb + '.');
    } else if (ctx && ctx.kind === 'clip' && ctx.clip) {
      const c = ctx.clip;
      const tr = ctx.track || {};
      const sb = beatToBar(c.start);
      const eb = Math.max(sb, beatToLastBar((Number(c.start) || 0) + Math.max(0.25, Number(c.len) || 4)));
      title = 'Ask AI · Clip "' + (c.name || 'Clip') + '"';
      badges.push(c.kind === 'midi' ? 'MIDI Clip' : 'Audio Clip');
      if (tr.name) badges.push(tr.name);
      badges.push('Bars ' + sb + '–' + eb);
      lines.push('Target: ' + (c.kind === 'midi' ? 'MIDI' : 'Audio') + ' clip "' + safeLabel(c.name || c.id) + '" (id ' + safeLabel(c.id) + ') on track "' + safeLabel(tr.name || tr.id || '') + '" at Bars ' + sb + '–' + eb + '.');
    } else if (ctx && ctx.kind === 'device' && ctx.device) {
      const d = ctx.device;
      const tr = ctx.track || {};
      title = 'Ask AI · ' + (d.name || 'Device') + (tr.name ? (' on ' + tr.name) : '');
      badges.push('Plug-in / Device');
      if (d.name) badges.push(d.name);
      if (tr.name) badges.push(tr.name);
      lines.push('Target: Device "' + safeLabel(d.name || 'Plug-in') + '" on track "' + safeLabel(tr.name || tr.id || '') + '".');
    } else if (ctx && ctx.kind === 'track' && ctx.track) {
      const tr = ctx.track;
      title = 'Ask AI · Track "' + (tr.name || 'Track') + '"';
      badges.push(tr.isMaster ? 'Master Bus' : tr.isReturn ? 'Return Bus' : (tr.kind === 'midi' ? 'MIDI Track' : 'Audio Track'));
      badges.push(tr.name || 'Track');
      lines.push('Target: Track "' + safeLabel(tr.name || tr.id) + '" (id ' + safeLabel(tr.id) + ', kind ' + safeLabel(tr.kind || 'audio') + ').');
    } else {
      title = 'Ask AI · Current Song';
      badges.push('Full Song');
      lines.push('Target: Current session.');
    }

    badges.push(bpm + ' BPM');
    if (key) badges.push(key);
    lines.push('Session context: ' + bpm + ' BPM' + (key ? (', Key ' + key) : '') + '.');

    return { title, badges, contextPrefix: lines.join(' '), scopeKind, startBar: resolvedStartBar(ctx), endBar: resolvedEndBar(ctx) };
  }

  function resolvedStartBar(ctx) {
    if (ctx && Number.isFinite(ctx.startBeat)) return beatToBar(ctx.startBeat);
    if (ctx && ctx.clip && Number.isFinite(Number(ctx.clip.start))) return beatToBar(Number(ctx.clip.start));
    if (ctx && Array.isArray(ctx.clips) && ctx.clips.length) {
      let minB = Infinity;
      ctx.clips.forEach((it) => {
        if (it && it.clip && Number.isFinite(Number(it.clip.start))) minB = Math.min(minB, Number(it.clip.start));
      });
      if (Number.isFinite(minB)) return beatToBar(minB);
    }
    return 1;
  }

  function resolvedEndBar(ctx) {
    const sb = resolvedStartBar(ctx);
    const bpb = beatsPerBar(sb);
    if (ctx && Number.isFinite(ctx.endBeat)) return Math.max(sb, beatToLastBar(ctx.endBeat));
    if (ctx && ctx.clip) {
      const en = (Number(ctx.clip.start) || 0) + Math.max(0.25, Number(ctx.clip.len) || bpb);
      return Math.max(sb, beatToLastBar(en));
    }
    if (ctx && Array.isArray(ctx.clips) && ctx.clips.length) {
      let maxB = -Infinity;
      ctx.clips.forEach((it) => {
        if (it && it.clip) {
          const en = (Number(it.clip.start) || 0) + Math.max(0.25, Number(it.clip.len) || bpb);
          if (en > maxB) maxB = en;
        }
      });
      if (Number.isFinite(maxB)) return Math.max(sb, beatToLastBar(maxB));
    }
    return sb + 3;
  }

  const SELECTION_ROLES = [
    { id: 'drums', label: 'Drums' },
    { id: 'bass', label: 'Bass' },
    { id: 'guitar', label: 'Guitar' },
    { id: 'keys', label: 'Keys' },
    { id: 'synth', label: 'Synth' },
    { id: 'percussion', label: 'Percussion' },
    { id: 'sample_loop', label: 'Loop Pattern (MIDI)' },
    { id: 'one_shot', label: 'One-Shot Pattern (MIDI)' },
  ];

  const SELECTION_GENRES = [
    { id: 'indie', label: 'Warm Indie Pop' },
    { id: 'lofi', label: 'Lo-Fi Chill' },
    { id: 'neosoul', label: 'Neo-Soul' },
    { id: 'house', label: 'Deep House' },
    { id: 'funk', label: 'Funk Groove' },
    { id: 'trap', label: 'Trap / 808' },
    { id: 'synthwave', label: 'Synthwave' },
    { id: 'ambient', label: 'Ambient / Film' },
    { id: 'dubstep', label: 'Melodic Dubstep' },
  ];

  function authHeaders() {
    const hdrs = { 'Content-Type': 'application/json', Accept: 'application/json' };
    if (typeof window !== 'undefined' && window.HX_TOKEN && window.HX_TOKEN !== '__TOKEN__') {
      hdrs['X-Hypnomix'] = window.HX_TOKEN;
    }
    return hdrs;
  }

  /* Whose Human Feel profile a request belongs to. human_feel.js owns the rule; the same ids are read
     from the song when that script is not on the page, so two songs never share one profile. */
  function contextIds() {
    if (HX.humanFeel && typeof HX.humanFeel.getContextIds === 'function') return HX.humanFeel.getContextIds();
    const sess = (HX.S && HX.S.session) || {};
    return {
      artist_id: String(sess.artist_id || 'default'),
      project_id: String(sess.path || sess.id || sess.name || 'default'),
    };
  }

  const ROOT_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];

  function songKey() {
    const k = typeof HX.getSongKey === 'function' ? HX.getSongKey() : null;
    if (k && typeof k.root === 'number') {
      return {
        root: ROOT_NAMES[((k.root % 12) + 12) % 12],
        scale: String(k.scaleId || 'minor').replace(/^pent_/, 'pentatonic_').replace(/_/g, ' '),
      };
    }
    const sess = (HX.S && HX.S.session) || {};
    return { root: sess.key || 'A', scale: sess.scale || 'Minor' };
  }

  /* The chords and the drum hits of the selected bars, so the takes are written to them. A drum part needs only the hits. */
  async function hearSelection(p) {
    if (!HX.songParts || typeof HX.songParts.hear !== 'function') return {};
    const got = (await HX.songParts.hear(p.start_bar, p.end_bar, { beatsPerBar: p.beats_per_bar, root: p.root, scale: p.scale })) || {};
    return { bar_chords: got.bar_chords, drum_groove: got.drum_groove };
  }
  function followedNote(data) {
    const f = (data && data.followed) || {};
    const what = [f.chords ? 'the chords of these bars' : '', f.groove ? 'the timing of your drums' : ''].filter(Boolean);
    return what.length ? ' They follow ' + what.join(' and ') + '.' : '';
  }

  let takeLaneSeq = 0;

  /* A generated take as a track of the same shape every other HypnoDAW track has, so the mixer, session
     view and piano roll need no special case. Clip notes count from the start of the clip. */
  function buildTakeLaneTrack(lane) {
    const tr = lane.track;
    const session = HX.S.session;
    takeLaneSeq += 1;
    const id = 'ai_take_' + Date.now() + '_' + takeLaneSeq;
    const clipId = 'clip_' + id;
    const name = tr.name || lane.lane_name || 'AI Take Lane';
    const role = tr.role || 'ai';
    const color = tr.color || '#7b8fd6';
    const start = Number(lane.start_beat) || 0;
    /* the take was written for bars of one length; in a song with a tempo map it goes where those bars are */
    const mapped = !!(HX.grid && HX.grid.map) && Number(lane.start_bar) >= 1 && Number(lane.end_bar) >= Number(lane.start_bar);
    const clipStart = mapped ? HX.barStart(Number(lane.start_bar)) : start;
    const clipLen = mapped ? HX.barStart(Number(lane.end_bar) + 1) - clipStart : (Number(lane.end_beat) || start + 4) - start;
    const drums = role === 'drums' || role === 'percussion';
    /* each bar of the take goes on its own bar of the song: after a change of meter they are not all equally long, and
       what a shorter bar has no room for is left out */
    const perBar = mapped ? ((Number(lane.end_beat) || start + 4) - start) / (Number(lane.end_bar) - Number(lane.start_bar) + 1) : 0;
    const onItsBar = (t) => {
      if (!(perBar > 0) || !HX.grid.barLength) return t;
      const tm = HX.grid.get(), first = Number(lane.start_bar);
      const bar = first + Math.floor(t / perBar + 1e-6), rest = Math.max(0, t - (bar - first) * perBar);
      return rest < HX.grid.barLength(bar) - 1e-6 ? tm.barToBeat(bar) - tm.barToBeat(first) + rest : null;
    };
    const notes = (Array.isArray(tr.notes) ? tr.notes : []).map((n, i) => {
      const t = onItsBar(Math.max(0, n.local_start != null ? Number(n.local_start) : (Number(n.start) || 0) - start));
      if (t == null) return null;
      const noteId = clipId + '_n' + i;
      return {
        noteId, id: noteId, pitch: n.pitch, t, len: n.dur, vel: n.vel,
        start: t, dur: n.dur, velocity: n.vel, channel: 1,
      };
    }).filter(Boolean);
    return {
      id,
      name,
      kind: 'midi',
      type: 'midi',
      role,
      drumRack: drums,
      color,
      faderDb: -3,
      pan: 0,
      mute: false,
      solo: false,
      arm: false,
      height: 68,
      meter: { l: -60, r: -60, pk: -60, clip: false },
      sends: (session.returns || []).map((r, ri) => ({ index: ri, name: r.name, db: ri === 0 ? -16 : -22 })),
      devices: tr.plugin
        ? [{ id: 'dev_' + id, name: tr.plugin, kind: drums ? 'drum_rack' : 'instrument', cat: drums ? 'Drums' : 'Instrument', on: true, params: [] }]
        : [],
      clips: [{
        id: clipId,
        name: lane.label || name,
        kind: 'midi',
        role,
        start: clipStart,
        len: Math.max(1, clipLen),
        gainDb: 0,
        color,
        notes,
        companionMidi: lane.companion_midi || null,
      }],
      slots: [],
      nonDestructiveTakeLane: true,
    };
  }

  /* ── a take lane in the running engine ──
     While the engine is connected the lane becomes a real MIDI track with an instrument and its notes, so it plays
     at once and is saved with the song. Without an engine it lives in this window only. */
  const engineHas = (name) => {
    const m = HX.mcp;
    if (!m || !m.connected || typeof m.call !== 'function') return false;
    return typeof m.has === 'function' ? !!m.has(name) : (!Array.isArray(m.tools) || m.tools.includes(name));
  };
  const engineTakesLanes = () => engineHas('track_add_midi') && engineHas('track_remove')
    && (engineHas('midi_note_import_json_to_new_region_samples') || engineHas('midi_note_import_json_to_new_region_bbt'));
  const sessionTracks = () => {
    const sess = (HX.S.session = HX.S.session || { tracks: [] });
    if (!Array.isArray(sess.tracks)) sess.tracks = [];
    return sess.tracks;
  };
  const errText = (e) => (e && e.message ? e.message : String(e));
  const logErr = (what, e) => { if (HX.log) HX.log('err', 'take lane · ' + what + ' · ' + errText(e)); };
  const firstId = (...ids) => { const id = ids.find((x) => x != null && x !== ''); return id == null ? null : String(id); };

  /* which of the song's own parts a take is set beside (hypnomix/session/part_levels.py) */
  const LEVEL_ROLE = { guitar: 'guitar', drums: 'drums', percussion: 'drums', bass: 'bass', synth: 'pad' };
  const LANE_SYNTHS = [/surge\s*xt/i, /vital/i, /ob-?xd/i, /dexed/i, /hypnomix\s*synth/i, /reasonable\s*synth/i, /fluid\s*synth/i];
  const LANE_DRUMS = [/roli\s*studio\s*drums/i, /fluid\s*synth/i, /bloom\s*drum/i];

  /* what the lane plays through: { instrument, kitPath } (instrument null when nothing suitable is installed) */
  async function pickLaneInstrument(lane, track) {
    if (track.drumRack && engineHas('sf2_load') && HX.api && typeof HX.api.post === 'function') {
      /* the kit of the style that was chosen, as every other part the app writes is played on (app/daw_drum_kits.py) */
      for (const name of [lane.track.drum_kit, 'played-studio']) {
        if (!name) continue;
        try {
          const kit = await HX.api.post('/api/daw/sounds/kit', { id: 'gen:drums:' + name });
          const inst = kit && kit.instrument && typeof kit.instrument === 'object'
            ? firstId(kit.instrument.uri, kit.instrument.pluginId, kit.instrument.name)
            : firstId(kit && kit.instrument);
          if (kit && kit.path && inst) return { instrument: inst, kitPath: String(kit.path) };
        } catch (e) { logErr('drum kit', e); }
      }
    }
    let list = [];
    if (engineHas('plugin_list_available')) {
      try {
        const r = await HX.mcp.call('plugin_list_available', {}, { quiet: true });
        const all = Array.isArray(r) ? r : (r && (r.plugins || r.items)) || [];
        list = all.filter((x) => x && x.isInstrument !== false);
      } catch (e) { logErr('instrument list', e); }
    }
    const want = String((lane.track && lane.track.plugin) || '').trim().toLowerCase();
    let hit = want ? list.find((x) => String(x.name || '').trim().toLowerCase() === want) : null;
    (track.drumRack ? LANE_DRUMS : LANE_SYNTHS).forEach((rx) => { hit = hit || list.find((x) => rx.test(String(x.name || ''))); });
    return { instrument: hit ? firstId(hit.pluginId, hit.uniqueId, hit.name) : null, kitPath: '' };
  }

  const songMeter = () => {
    const sess = HX.S.session || {};
    const m = sess.meter || sess.sig || [4, 4];
    return [Number(m[0]) > 0 ? Number(m[0]) : 4, Number(m[1]) > 0 ? Number(m[1]) : 4];
  };
  /* bar and beat (both from 1; the beat in the time signature's unit) of a position in quarter notes */
  function barBeat(quarters) {
    const [num, den] = songMeter();
    const unit = 4 / den, perBar = num * unit;
    const bar = Math.floor(quarters / perBar + 1e-9);
    return { bar: bar + 1, beat: 1 + Math.max(0, quarters - bar * perBar) / unit };
  }
  function laneMidiJson(clip, drums) {
    const notes = clip.notes.map((n) => Object.assign({}, n, { channel: drums ? 10 : (n.channel || 1) }));
    const json = HX.pianoRoll && typeof HX.pianoRoll.notesToImportJson === 'function'
      ? HX.pianoRoll.notesToImportJson(notes)
      : {
        ticks_per_quarter: 960,
        time_signature: songMeter().join('/'),
        channel_base: 'one',
        midi_events: notes.map((n) => {
          const at = barBeat(Math.max(0, n.t));
          return {
            bar: at.bar, b: at.beat, l: Math.max(1 / 64, Number(n.len) || 0.25), channel: n.channel,
            n: Math.max(0, Math.min(127, Math.round(n.pitch))), v: Math.max(1, Math.min(127, Math.round(n.vel != null ? n.vel : 100))),
          };
        }).sort((x, y) => x.bar - y.bar || x.b - y.b),
      };
    return drums ? Object.assign(json, { is_drum_mode: true }) : json;
  }

  async function removeEngineTrack(id) {
    if (HX.preserveHistoryWindow) HX.preserveHistoryWindow(4000);
    await HX.mcp.call('track_remove', { track_id: id, confirm: true });
  }

  /* Makes the track, its instrument and its notes. Resolves { id, regionId, startSample, endSample, audible };
     a track that could not get its notes is taken out again before this throws. */
  async function makeEngineLane(lane, track, clip) {
    const pick = await pickLaneInstrument(lane, track);
    if (HX.preserveHistoryWindow) HX.preserveHistoryWindow(4000);
    const args = { name: track.name };
    if (pick.instrument) args.instrument = pick.instrument;
    const r = (await HX.mcp.call('track_add_midi', args)) || {};
    const route = (r.created && (r.created.route || (r.created.routes && r.created.routes[0]))) || r.track || r.route || {};
    const id = firstId(r.track_id, r.trackId, r.route_id, r.routeId, r.id, route.id, route.routeId, r.ids && r.ids[0]);
    if (!id) throw new Error('the engine did not say which track it made');
    try {
      let audible = !!pick.instrument;
      if (pick.kitPath) {
        const inst = r.instrument || (r.created && r.created.instrument) || {};
        const pid = firstId(r.processor_id, r.processorId, inst.processor_id, inst.processorId);
        try {
          if (!pid) throw new Error('no instrument to load the kit into');
          await HX.mcp.call('sf2_load', { track_id: id, processor_id: pid, path: pick.kitPath });
        } catch (e) { audible = false; logErr('drum kit', e); }
      } else if (HX.synthSound && HX.synthSound.is(String(pick.instrument || ''))) {
        try { await HX.synthSound(HX.mcp, id, 0, [lane.track.role, track.name].filter(Boolean).join(' '), HX.S.session.tempo); } catch (e) { logErr('the synth’s sound', e); }
      }
      const drums = !!track.drumRack;
      const midi = laneMidiJson(clip, drums);
      const end = clip.start + clip.len;
      let reg, startSample = null, endSample = null;
      if (typeof HX.beatsToSamples === 'function' && engineHas('midi_note_import_json_to_new_region_samples')) {
        startSample = HX.beatsToSamples(clip.start);
        endSample = Math.max(startSample + 1, HX.beatsToSamples(end));
        reg = await HX.mcp.call('midi_note_import_json_to_new_region_samples', { trackId: id, name: clip.name, startSample, endSample, midi });
      } else {
        const from = barBeat(clip.start), to = barBeat(end);
        reg = await HX.mcp.call('midi_note_import_json_to_new_region_bbt', {
          trackId: id, name: clip.name, startBar: from.bar, startBeat: from.beat, endBar: to.bar, endBeat: to.beat, midi,
        });
      }
      const made = (reg && (reg.region || reg.created)) || {};
      const regionId = firstId(reg && reg.regionId, reg && reg.region_id, made.regionId, made.id, reg && reg.id);
      /* looks only: a lane in the wrong colour still plays */
      for (const [tool, a] of [['track_set_color', { track_id: id, color: track.color }], ['track_set_fader_db', { id, db: track.faderDb }]]) {
        if (!engineHas(tool)) continue;
        try { await HX.mcp.call(tool, a, { quiet: true }); } catch (e) { logErr(tool, e); }
      }
      return { id, regionId, startSample, endSample, audible };
    } catch (e) {
      try { await removeEngineTrack(id); } catch (e2) { logErr('removing the unfinished track', e2); }
      throw e;
    }
  }

  /* Adds the take as a new track (never touches an existing one) and makes it one undo step.
     Shared with the Generative AI sidebar as HX.addAiTakeLane. The lane shows at once; with the engine
     connected it is then made there too, in the same queue as every other edit, so an undo waits for it. */
  function addTakeLaneNonDestructive(lane) {
    if (!lane || !lane.track) return false;
    HX.S = HX.S || {};
    const S = HX.S;
    const why = HX.mcp && HX.mcp.connected && typeof HX.editBlocked === 'function' ? HX.editBlocked() : '';
    if (why) {
      if (HX.toast) HX.toast(why, 3600);
      return false;
    }
    sessionTracks();

    const track = buildTakeLaneTrack(lane);
    const clip = track.clips[0];
    const localId = track.id, localClipId = clip.id;
    const prevLen = S.session.lengthBeats;
    const songPath = S.session.path;
    const sameSong = () => S.session.path === songPath;
    let engineId = null;        /* the engine's track, while it has one */
    let making = null;          /* settles when the engine has the lane, or has refused it */

    const find = () => sessionTracks().find((t) => t === track || t.id === track.id);
    const redraw = (sel) => {
      if (HX.select) HX.select(sel ? track.id : null, sel ? clip.id : null);
      if (HX.renderArrangeHeaders) HX.renderArrangeHeaders();
      if (HX.mountMixer) HX.mountMixer();
      if (HX.mountSession) HX.mountSession();
      if (HX.arrange) HX.arrange.dirty = true;
      if (HX.emit) {
        HX.emit('session-light');
        HX.emit('select');
      }
    };
    const show = () => {
      if (!find()) sessionTracks().push(track);
      if (!(S.session.lengthBeats >= clip.start + clip.len)) S.session.lengthBeats = clip.start + clip.len;
      redraw(true);
    };
    const hide = () => {
      const list = sessionTracks();
      const i = list.indexOf(find());
      if (i >= 0) list.splice(i, 1);
      S.session.lengthBeats = prevLen;
      redraw(false);
    };

    let measured = false;       /* the fader is set beside the song's own parts once, not again by Redo */
    const setLevel = async (id) => {
      const P = HX.songParts;
      if (measured || !P || typeof P.levels !== 'function' || !engineHas('track_set_fader_db') || typeof HX.beatsToSec !== 'function') return;
      const sess = S.session, others = sessionTracks().filter((t) => t !== track && String(t.id) !== String(id));
      const host_mix = await P.clips(others, { sr: Number(sess.sampleRate) || 48000, bpm: Number(sess.tempo) || 120 });
      if (!host_mix.length) return;
      const secOf = (b) => HX.beatsToSec(clip.start + (HX.noteToView ? HX.noteToView(clip.start, b) : b));
      const part = { id, role: LEVEL_ROLE[track.role] || 'keys', notes: clip.notes.map((n) => ({ start: n.t })) };
      const got = await P.levels(HX.mcp, [part], { secOf, bars: Math.ceil(HX.noteToView && HX.viewToNote ? HX.viewToNote(clip.start, clip.len) / 4 : clip.len / 4), host_mix });
      const db = got && got[id] && Number(got[id].fader_db);
      if (!Number.isFinite(db)) return;
      measured = true;
      track.faderDb = db;
      await HX.mcp.call('track_set_fader_db', { id, db }, { quiet: true });
    };
    const make = async () => {
      if (!sameSong()) return;   /* another song was opened while this waited its turn */
      try {
        const got = await makeEngineLane(lane, track, clip);
        if (!sameSong()) return;
        engineId = got.id;
        try { await setLevel(got.id); } catch (e) { logErr('its level', e); }
        track.id = got.id;
        track.real = true;
        if (got.regionId) { clip.id = got.regionId; clip.real = true; }
        if (got.startSample != null) { clip.pos = got.startSample; clip.lenS = got.endSample - got.startSample; }
        if (HX.reloadKeepingHistory) {
          try { await HX.reloadKeepingHistory(); } catch (e) { logErr('reading the new track', e); }
        }
        show();
        if (HX.toast) {
          HX.toast(got.audible
            ? 'Added take lane: ' + track.name
            : 'Added take lane: ' + track.name + '. It has no sound yet: add an instrument in Devices.', got.audible ? 2200 : 5200);
        }
      } catch (e) {
        logErr('not made in the engine', e);
        if (!sameSong()) return;
        show();   /* a re-read of the song may have dropped it */
        if (HX.toast) HX.toast(track.name + ' is only in this window: it makes no sound and is not saved. ' + errText(e), 6000);
      }
    };
    /* queued: from a click. Undo and redo already run inside the queue, so they call make() directly. */
    const startMaking = (queued) => {
      if (!engineTakesLanes()) return null;
      making = queued && typeof HX.serial === 'function' ? HX.serial(make) : make();
      return making;
    };

    const undoEngine = async () => {
      await making;
      if (engineId) {
        const now = find();
        if (now && now.clips && now.clips.length > 1) throw new Error(now.name + ' has other clips on it now, so it was kept');
        await removeEngineTrack(engineId);
        engineId = null;
      }
      hide();
      track.id = localId; clip.id = localClipId;
      delete track.real; delete clip.real; delete clip.pos; delete clip.lenS;
    };
    const undo = () => (making ? undoEngine() : hide());
    const redo = () => { making = null; show(); return startMaking(false) || undefined; };

    show();
    if (Array.isArray(S.history)) {
      S.history.push({ label: 'Add take lane: ' + track.name, undo, redo });
      S.future = [];
      if (HX.syncUndoRedo) HX.syncUndoRedo();
      if (HX.emit) HX.emit('history');
    }
    if (!startMaking(true) && HX.toast) HX.toast('Added non-destructive take lane: ' + track.name, 2200);
    return true;
  }

  function renderInlineFeedback(tool, actionId, context) {
    if (HX.humanFeel && typeof HX.humanFeel.renderFeedbackBar === 'function') {
      return HX.humanFeel.renderFeedbackBar(tool, actionId, { context });
    }
    const status = h('span.hx-aai-fb-status', { role: 'status', 'aria-live': 'polite' });
    const btns = [];
    const send = async (rating, tags, lbl) => {
      btns.forEach((b) => { b.disabled = true; });
      status.classList.remove('is-error');
      status.textContent = 'Saving…';
      let saved = false;
      try {
        const res = await fetch('/api/daw/human-feel/feedback', {
          method: 'POST',
          headers: authHeaders(),
          body: JSON.stringify({ ...contextIds(), tool, action_id: actionId, rating, tags, context }),
        });
        const data = await res.json();
        saved = !!(res.ok && data && data.ok);
      } catch (_) { /* no answer, or not JSON: not saved */ }
      btns.forEach((b) => { b.disabled = false; });
      status.classList.toggle('is-error', !saved);
      status.textContent = saved ? 'Saved (' + lbl + ')' : 'Could not save feedback — retry';
    };
    const btn = (text, rating, tags, lbl) => {
      const b = h('button.hx-aai-fb-btn', { type: 'button', onclick: () => send(rating, tags, lbl) }, text);
      btns.push(b);
      return b;
    };
    return h('div.hx-aai-fb-bar', null,
      h('span.hx-aai-fb-lbl', null, 'Feel feedback:'),
      btn('♥ Love', 1, ['loved_groove'], 'Love'),
      btn('✎ Tweak', 0, ['more_space'], 'Tweak'),
      btn('Too Robotic', -1, ['too_robotic', 'keep_my_timing'], 'Too Robotic'),
      btn('Too Busy', -1, ['too_busy', 'more_space'], 'Too Busy'),
      status);
  }

  function quickPromptsFor(scopeKind) {
    if (scopeKind === 'clip' || scopeKind === 'clips') {
      return [
        'Chop & sample-flip this clip into a rhythmic variation',
        'Build a smooth reverb automation swell across this clip',
        'Add warm saturation & gentle sidechain pumping here',
        'Tighten timing, clean silence & polish levels on this clip',
      ];
    }
    if (scopeKind === 'device') {
      return [
        'Dial in a warm, balanced studio preset on this plug-in',
        'Automate a smooth intensity sweep on this effect into the chorus',
        'Subtly tighten tone & dynamics without losing natural feel',
        'Compare an alternate creative sound-design setting on this device',
      ];
    }
    if (scopeKind === 'track') {
      return [
        'Saturate & thicken this track with a smooth automation curve',
        'Add subtle lush vocal harmonies & hall reverb space',
        'Carve muddy low-mids and add studio presence EQ + compression',
        'Automate a gentle filter sweep into each chorus',
      ];
    }
    return [
      'Add gentle sidechain pumping to the song during this section',
      'Add a drum riser and pre-drop breakdown to just this section',
      'Layer a rhythmic shaker & subtle percussion in this section',
      'Build a lush indie-folk harmony & warm tape reverb swell here',
    ];
  }

  /* ---- Mood / Groove quick tags, shared with the Compose tab in gen_sidebar.js ----
     `text` is what goes into the prompt. The built-in note maker reacts to warm, soft, loose, driving, sparse, and raw live room. */
  const MOOD_TAGS = [
    { label: 'Warm Tape', text: 'Warm Tape' },
    { label: 'Loose Pocket', text: 'Loose Pocket' },
    { label: 'Intimate Acoustic', text: 'Soft Intimate Acoustic' },
    { label: 'Driving Pulse', text: 'Driving Pulse' },
    { label: 'Sparse & Breathing', text: 'Sparse & Breathing' },
    { label: 'Raw Live Room', text: 'Raw Live Room', note: 'Shapes raw live-room feel with wider natural velocity and looser timing.' },
  ];

  /* A tag counts only as a phrase of its own, so words typed in a sentence are never cut out of it */
  function moodTagRe(tag) {
    return new RegExp('(^|[,.;:!?\\n])[ \\t]*' + tag.text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '[ \\t]*(?=[,.;:!?\\n]|$)', 'i');
  }

  function toggleMoodTag(value, tag) {
    const text = String(value || '');
    const m = moodTagRe(tag).exec(text);
    if (!m) {
      const before = text.replace(/[\s,]+$/, '');
      if (!before) return tag.text;
      return before + (/[.;:!?]$/.test(before) ? ' ' : ', ') + tag.text;
    }
    const head = text.slice(0, m.index) + (m[1] === ',' ? '' : m[1]);
    let tail = text.slice(m.index + m[0].length);
    if (m[1] && m[1] !== ',') tail = tail.replace(/^,[ \t]*/, m[1] === '\n' ? '' : ' ');   // "groove., Sparse" reads "groove. Sparse"
    return head.trim() ? head + tail : tail.replace(/^[\s,.;:]+/, '');
  }

  /* Pills for a prompt box. They follow what is typed; `cls` is the pill's own class in each panel. */
  function buildMoodPills(input, cls, onChange) {
    const pills = MOOD_TAGS.map((tag) => h('button.' + cls, {
      type: 'button',
      title: tag.note || 'Adds “' + tag.text + '” to your prompt. Click again to take it out.',
      onclick: () => {
        input.value = toggleMoodTag(input.value, tag);
        sync();
        if (onChange) onChange(input.value);
      },
    }, tag.label));
    function sync() {
      pills.forEach((pill, i) => {
        const on = moodTagRe(MOOD_TAGS[i]).test(input.value || '');
        pill.classList.toggle('is-on', on);
        pill.setAttribute('aria-pressed', String(on));
      });
    }
    input.addEventListener('input', sync);
    sync();
    return {
      el: h('div.' + cls + '-row', { role: 'group', 'aria-label': 'Mood and groove tags' }, ...pills),
      sync,
      /* another starting text, with the tags that are switched on kept */
      withTags: (text) => MOOD_TAGS.filter((t) => moodTagRe(t).test(input.value || '')).reduce((out, t) => toggleMoodTag(out, t), text),
    };
  }

  const grooveLine = (follows) => (follows
    ? 'Follows your live groove — never overwrites human tracks'
    : 'Starts on the grid — never overwrites human tracks');

  /* Is this request about a vocal, or about the whole song? A bass or a plug-in needs no word about breaths. */
  function nuanceNoteFor(ctx) {
    if (!HX.humanFeel || typeof HX.humanFeel.getNuanceNote !== 'function') return '';
    const picked = ctx && Array.isArray(ctx.clips) ? ctx.clips.map((it) => it && it.track) : [ctx && ctx.track];
    const names = picked.map((tr) => tr && tr.name).filter(Boolean);
    if (names.length && !names.some((n) => /vocal|vox|voice|\bsing|harmony|harmonies|choir|bgv/i.test(String(n)))) return '';
    return HX.humanFeel.getNuanceNote();
  }

  let activeBackdrop = null;
  let prevFocus = null;

  function closeModal() {
    if (activeBackdrop) {
      activeBackdrop.remove();
      activeBackdrop = null;
    }
    const back = prevFocus;
    prevFocus = null;
    if (back && back.isConnected !== false && typeof back.focus === 'function') {
      try { back.focus(); } catch (_) {}
    }
  }

  function dispatchToAssistant(contextPrefix, userPrompt) {
    const clean = String(userPrompt || '').trim();
    if (!clean) return;
    const fullPrompt = '[' + contextPrefix + ']\n' + clean;
    if (typeof HX.assistantAsk === 'function') {
      const res = HX.assistantAsk(fullPrompt);
      if (res !== false) closeModal();
      return;
    }
    if (HX.toast) HX.toast('AI Assistant is not available right now.', 2400);
  }

  function openAskAiSelection(ctx) {
    closeModal();
    prevFocus = document.activeElement;
    const info = buildContextSummary(ctx || {});
    const nuanceNote = nuanceNoteFor(ctx);
    if (nuanceNote) info.contextPrefix += ' ' + nuanceNote;
    const chips = quickPromptsFor(info.scopeKind);

    /* a real song and no AI set up: the request itself can go nowhere, but Regenerate Selection reads the same words without one */
    const noAi = !!(HX.mcp && HX.mcp.connected && typeof HX.assistantHasAi === 'function' && !HX.assistantHasAi());

    const textarea = h('textarea.hx-aai-input#hxAskAiInput', {
      rows: '3',
      placeholder: noAi ? 'Describe the new part in a few words (e.g. "busy and bright", "sparse, soft")…' : 'Describe what you want the AI to do to this selection (e.g. "add gentle pumping here", "build a reverb automation swell", "add a drum riser + breakdown", "layer a shaker")…',
      'aria-label': 'Ask AI instruction for selected area',
    });

    const sendBtn = h('button.btn.sm.primary#hxAskAiSend', {
      type: 'button',
      onclick: () => {
        if (!noAi) { dispatchToAssistant(info.contextPrefix, textarea.value); return; }
        closeModal();
        if (HX.assistantAsk) HX.assistantAsk('Connect an AI');
      },
    }, noAi ? 'Connect an AI…' : '✦ Run in AI Assistant');
    if (noAi) sendBtn.classList.remove('primary');

    const cancelBtn = h('button.btn.sm#hxAskAiCancel', {
      type: 'button',
      onclick: () => closeModal(),
    }, 'Cancel');

    textarea.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        if (noAi) { if (!regenBtn.disabled) regenBtn.click(); } else if (textarea.value.trim()) dispatchToAssistant(info.contextPrefix, textarea.value);
      } else if (e.key === 'Escape') {
        e.preventDefault();
        e.stopImmediatePropagation();
        closeModal();
      }
    });

    const mood = buildMoodPills(textarea, 'hx-aai-mood');

    // Non-destructive Selection Regeneration (Moises / ACE / Suno-inspired, Human-First)
    const regenRoleSel = h('select.hx-aai-sel#hxAskAiRegenRole', { 'aria-label': 'Instrument role for selection regeneration' },
      ...SELECTION_ROLES.map((r) => h('option', { value: r.id }, r.label)));
    const regenGenreSel = h('select.hx-aai-sel#hxAskAiRegenGenre', { 'aria-label': 'Genre preset for selection regeneration' },
      ...SELECTION_GENRES.map((g) => h('option', { value: g.id }, g.label)));
    const regenTakesSel = h('select.hx-aai-sel#hxAskAiRegenTakes', { 'aria-label': 'Number of take lanes' },
      h('option', { value: '1' }, '1 Take'),
      h('option', { value: '2' }, '2 Takes'),
      h('option', { value: '3', selected: true }, '3 Takes'));
    /* starts as the Human Timing Anchor switch in the Human Feel drawer says */
    const anchored = !HX.humanFeel || typeof HX.humanFeel.getNuance !== 'function' || HX.humanFeel.getNuance().timing;
    const groove = h('div.hx-aai-groove#hxAskAiGroove', { role: 'status' }, grooveLine(anchored));
    const followChk = h('input#hxAskAiFollowGroove', {
      type: 'checkbox',
      checked: anchored,
      onchange: () => { groove.textContent = grooveLine(followChk.checked); },
    });
    const midiChk = h('input#hxAskAiIncludeMidi', { type: 'checkbox', checked: true });
    const regenResults = h('div.hx-aai-regen-results#hxAskAiRegenResults');

    const regenBtn = h('button.btn.sm#hxAskAiRegenerateBtn', {
      type: 'button',
      onclick: async () => {
        regenBtn.disabled = true;
        regenBtn.textContent = 'Generating…';
        regenResults.innerHTML = '';
        const sess = (HX.S && HX.S.session) || {};
        const key = songKey();
        const payload = {
          ...contextIds(),
          start_bar: info.startBar || 1,
          end_bar: info.endBar || 4,
          role: regenRoleSel.value || 'drums',
          genre_preset: regenGenreSel.value || 'indie',
          prompt: textarea.value.trim(),
          num_takes: Number(regenTakesSel.value) || 3,
          follow_human_groove: !!followChk.checked,
          include_midi: !!midiChk.checked,
          bpm: Number(sess.tempo) || 120,
          beats_per_bar: beatsPerBar(info.startBar || 1),
          root: key.root,
          scale: key.scale,
          source_track_id: ctx && ctx.track && ctx.track.id ? String(ctx.track.id) : null,
          source_track_name: ctx && ctx.track && ctx.track.name ? String(ctx.track.name) : null,
        };
        try {
          if (typeof fetch !== 'function') throw new Error('fetch unavailable');
          Object.assign(payload, await hearSelection(payload));
          const resp = await fetch('/api/daw/generate/selection', {
            method: 'POST',
            headers: authHeaders(),
            body: JSON.stringify(payload),
          });
          const data = await resp.json().catch(() => ({}));
          if (!resp.ok || !data.ok) throw new Error(data.error || ('HTTP ' + resp.status));
          const lanes = Array.isArray(data.take_lanes) ? data.take_lanes : [];
          regenResults.append(
            h('div.hx-aai-regen-meta', null,
              'Generated ' + lanes.length + ' non-destructive take lane(s) for Bars '
              + data.selection.start_bar + '–' + data.selection.end_bar
              + ' (human tracks untouched).' + followedNote(data)),
            ...lanes.map((lane) => h('div.hx-aai-lane-row', null,
              h('div.hx-aai-lane-info', null,
                h('strong', null, lane.label || lane.lane_name),
                h('span.hx-aai-lane-sub', null,
                  (lane.note_count || 0) + (Number(lane.note_count) === 1 ? ' note' : ' notes') + (lane.companion_midi && lane.companion_midi.included ? ' · +MIDI' : ''))),
              h('button.btn.sm', {
                type: 'button',
                onclick: () => addTakeLaneNonDestructive(lane),
              }, '+ Add Take Lane'))),
            renderInlineFeedback('selection_generate', data.action_id || ('sel_' + Date.now()), {
              role: payload.role,
              genre: payload.genre_preset,
              start_bar: payload.start_bar,
              end_bar: payload.end_bar,
            })
          );
        } catch (err) {
          regenResults.append(h('div.hx-aai-regen-err', null, 'Selection generation failed: ' + (err && err.message || err)));
        } finally {
          regenBtn.disabled = false;
          regenBtn.textContent = '↻ Regenerate Selection';
        }
      },
    }, '↻ Regenerate Selection');

    const regenBox = h('div.hx-aai-regen-box#hxAskAiRegenBox', null,
      h('div.hx-aai-regen-head', null,
        h('span.hx-aai-chips-lbl', null, 'Regenerate Selection (Non-Destructive Take Lanes · Bars ' + info.startBar + '–' + info.endBar + ')'),
        regenBtn),
      h('div.hx-aai-regen-controls', null,
        regenRoleSel,
        regenGenreSel,
        regenTakesSel,
        h('label.hx-aai-chk', null, followChk, 'Follow Human Groove'),
        h('label.hx-aai-chk', null, midiChk, '+ Companion MIDI')),
      groove,
      regenResults);

    const card = h('div.hx-aai-card', {
      role: 'dialog',
      'aria-modal': 'true',
      'aria-label': info.title,
      onclick: (e) => e.stopPropagation(),
    },
      h('div.hx-aai-head', null,
        h('div.hx-aai-title-wrap', null,
          h('span.hx-aai-badge', null, '✦ Ask AI'),
          h('h3.hx-aai-title', null, info.title)),
        h('button.hx-aai-close', {
          type: 'button',
          'aria-label': 'Close Ask AI modal',
          onclick: () => closeModal(),
        }, '×')),
      h('div.hx-aai-ctx', null,
        ...info.badges.map((b) => h('span.hx-aai-pill', null, b))),
      nuanceNote && !noAi ? h('div.hx-aai-hint#hxAskAiNuance', null, 'Sent with your request: ' + nuanceNote) : null,
      textarea,
      mood.el,
      noAi ? null : h('div.hx-aai-chips-lbl', null, 'Quick ideas (click to run or edit):'),
      noAi ? null : h('div.hx-aai-chips', null,
        ...chips.map((txt) =>
          h('button.hx-aai-chip', {
            type: 'button',
            onclick: () => {
              textarea.value = mood.withTags(txt);
              mood.sync();
              textarea.focus();
            },
          }, txt))),
      regenBox,
      h('div.hx-aai-foot', null,
        h('span.hx-aai-hint', null, noAi
          ? 'No AI is connected. Regenerate Selection makes a new part without one.'
          : 'Enter to run · Shift+Enter for newline · runs in the AI Assistant'),
        h('div.hx-aai-acts', null, cancelBtn, sendBtn)));

    /* Tab stays inside the dialog (aria-modal): it never walks into the page behind the backdrop */
    card.addEventListener('keydown', (e) => {
      if (e.key !== 'Tab') return;
      const f = Array.prototype.filter.call(card.querySelectorAll('button, textarea, input, select, [tabindex]:not([tabindex="-1"])'), (el) => !el.disabled);
      if (!f.length) return;
      const first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    });

    /* only a click that starts AND ends on the backdrop closes: selecting text in the box and letting go
       outside the card makes a click on the backdrop too, and would throw away what was typed */
    let downOnBackdrop = false;
    const backdrop = h('div.hx-aai-backdrop#hxAskAiSelectionModal', {
      onpointerdown: (e) => { downOnBackdrop = e.target === backdrop; },
      onclick: (e) => { if (e.target === backdrop && downOnBackdrop) closeModal(); downOnBackdrop = false; },
    }, card);

    activeBackdrop = backdrop;
    document.body.append(backdrop);
    requestAnimationFrame(() => {
      if (activeBackdrop !== backdrop) return;   /* closed (or replaced) before the next frame */
      try { textarea.focus(); } catch (_) {}
    });
  }

  function onAskAiEscape(e) {
    /* our own dialog is open: Escape closes it wherever the focus is (also once the engine has gone away) */
    if (!activeBackdrop || !activeBackdrop.isConnected) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopImmediatePropagation();
      closeModal();
    }
  }
  document.addEventListener('keydown', onAskAiEscape);

  HX.askAIForSelection = openAskAiSelection;
  HX.closeAskAISelection = closeModal;
  HX.addAiTakeLane = addTakeLaneNonDestructive;
  HX.aiPrompt = { buildMoodPills, grooveLine, hearSelection, followedNote };

  function bindGlobalControlContextMenus() {
    const bind = (sel, buildItems, ariaLbl) => {
      const el = document.querySelector(sel);
      if (!el || el._hxCtxBound) return;
      el._hxCtxBound = true;
      el.addEventListener('contextmenu', (e) => {
        if (typeof HX.openContextMenu !== 'function') return;
        e.preventDefault();
        const items = buildItems().filter(Boolean);
        if (items.length) HX.openContextMenu(e.clientX, e.clientY, items, ariaLbl);
      });
    };

    bind('#tempoField', () => {
      const bpm = Math.round((Number(HX.S && HX.S.session && HX.S.session.tempo) || 120) * 10) / 10;
      const minB = (HX.tempo && Number(HX.tempo.MIN_BPM)) || 20;
      const maxB = (HX.tempo && Number(HX.tempo.MAX_BPM)) || 300;
      const halfB = Math.max(minB, Math.round((bpm / 2) * 10) / 10);
      const dblB = Math.min(maxB, Math.round((bpm * 2) * 10) / 10);
      return [
        { header: 'Tempo · ' + bpm + ' BPM' },
        HX.tempo && HX.tempo.setBpm && { label: 'Half-Time (½× · ' + halfB + ' BPM)', run: () => HX.tempo.setBpm(halfB) },
        HX.tempo && HX.tempo.setBpm && { label: 'Double-Time (2× · ' + dblB + ' BPM)', run: () => HX.tempo.setBpm(dblB) },
        { sep: true },
        HX.tapMetro && { label: 'Tap Tempo & Metronome Studio…', kbd: '⌥⇧J', run: () => HX.tapMetro.open() },
        HX.speedTrainer && { label: 'BPM Speed Trainer…', kbd: '⌥⇧B', run: () => HX.speedTrainer.open() },
        HX.tempoCalc && { label: 'Delay & Reverb BPM Calculator…', kbd: '⌥⇧D', run: () => HX.tempoCalc.open() },
      ];
    }, 'Tempo options');

    bind('#btnMetro', () => [
      { header: 'Metronome & Timing' },
      HX.tapMetro && { label: 'Tap Tempo & Metronome Studio…', kbd: '⌥⇧J', run: () => HX.tapMetro.open() },
      HX.speedTrainer && { label: 'BPM Speed Trainer…', kbd: '⌥⇧B', run: () => HX.speedTrainer.open() },
    ], 'Metronome options');

    bind('#topMasterMeter', () => [
      { header: 'Master Output & Loudness' },
      HX.masterAnalyzer && { label: 'Master Analyzer & Loudness Studio…', kbd: '⌥⇧M', run: () => HX.masterAnalyzer.open() },
      HX.gainStaging && { label: 'Gain Staging & Headroom…', kbd: '⌥⇧W', run: () => HX.gainStaging.open() },
      HX.monitorTranslate && { label: 'Monitor Translation & Mono Check…', kbd: '⌥⇧L', run: () => HX.monitorTranslate.open() },
      HX.refDeck && { label: 'Reference Track A/B Deck…', kbd: '⌥⇧R', run: () => HX.refDeck.open() },
      { sep: true },
      HX.resetPeaks && { label: 'Reset Peak Holds', run: () => HX.resetPeaks() },
      { label: '✦ Ask AI about Master Mix…', run: () => openAskAiSelection({ kind: 'song' }) },
    ], 'Master output options');

    bind('#btnSongKey', () => [
      { header: 'Key, Scale & Harmony' },
      HX.camelotWheel && { label: 'Camelot Wheel & Harmonic Compass…', kbd: '⌥⇧K', run: () => HX.camelotWheel.open() },
      HX.chordPads && { label: 'Chord Pads & Progression Builder…', kbd: '⌥⇧C', run: () => HX.chordPads.open() },
      HX.tunerGen && { label: 'Chromatic Tuner & Signal Generator…', kbd: '⌥⇧U', run: () => HX.tunerGen.open() },
    ], 'Song key options');

    bind('#tabRemix', () => [
      { header: 'Remix Studio' },
      { label: 'Open Song Remixer', kbd: '⌘8', run: () => HX.setView && HX.setView('remix') },
      HX.remixMode && HX.remixMode.scanSong && { label: 'Scan Song & Detect Sections', run: () => { HX.setView && HX.setView('remix'); HX.remixMode.scanSong(); } },
      { label: '✦ Ask AI to Remix Current Song…', run: () => openAskAiSelection({ kind: 'song' }) },
    ], 'Remix tab options');

    bind('#btnLoop', () => {
      const lp = HX.S && HX.S.session && HX.S.session.loop;
      return [
        { header: 'Loop & Sections' },
        HX.loopSelectedClips && { label: 'Loop Selected Clips', kbd: '⌘L', run: () => HX.loopSelectedClips() },
        HX.arrangeSections && { label: 'Arrangement Sections…', kbd: '⌥⇧A', run: () => HX.arrangeSections.open() },
        lp && lp.end > lp.start && {
          label: '✦ Ask AI about Loop Range…',
          run: () => openAskAiSelection({ kind: 'section', startBeat: lp.start, endBeat: lp.end, sectionName: 'Loop Range' }),
        },
      ];
    }, 'Loop options');
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bindGlobalControlContextMenus);
  else bindGlobalControlContextMenus();
})();
