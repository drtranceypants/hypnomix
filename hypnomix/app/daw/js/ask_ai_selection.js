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
    return String(s || '')
      .replace(/[\x00-\x1f\x7f|\[\]]+/g, ' ')
      .replace(/\s+/g, ' ')
      .trim()
      .slice(0, 80);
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

  /* ---- Bar-Marked Scoped AI Edits (Moment / Track / Whole Song + A/B + Try 3 + Reach Check) ---- */
  const SCOPE_MODES = ['moment', 'track', 'song'];
  const SCOPE_OPTIONS = [
    { id: 'moment', label: 'Moment (marked bars)' },
    { id: 'track', label: 'Track (whole track)' },
    { id: 'song', label: 'Whole Song' },
  ];

  function extractContextTracks(ctx) {
    const out = [];
    const seen = Object.create(null);
    const push = (tr) => {
      if (!tr || typeof tr !== 'object') return;
      const id = tr.id != null ? String(tr.id).trim() : '';
      const name = safeLabel(tr.name || id);
      const key = id || ('name:' + name.toLowerCase());
      if (!key || seen[key]) return;
      seen[key] = true;
      out.push({ id, name });
    };
    if (ctx && ctx.track) push(ctx.track);
    if (ctx && Array.isArray(ctx.clips)) {
      ctx.clips.forEach((it) => { if (it && it.track) push(it.track); });
    }
    return out;
  }

  function defaultScopeForContext(ctx) {
    if (!ctx || typeof ctx !== 'object') return 'moment';
    if (ctx.kind === 'track' || ctx.kind === 'device') return 'track';
    return 'moment';
  }

  function normalizeScopeClient(spec) {
    const raw = (spec && typeof spec === 'object') ? spec : {};
    const modeRaw = String(raw.mode || raw.scope || 'moment').trim().toLowerCase();
    const mode = SCOPE_MODES.indexOf(modeRaw) >= 0 ? modeRaw : 'moment';
    const bpb = Number(raw.beats_per_bar) > 0 ? Number(raw.beats_per_bar) : beatsPerBar(raw.start_bar || 1);
    const trackIds = Array.isArray(raw.track_ids)
      ? raw.track_ids.map((x) => String(x || '').trim()).filter(Boolean)
      : [];
    const trackNames = Array.isArray(raw.track_names)
      ? raw.track_names.map((x) => safeLabel(x)).filter(Boolean)
      : [];
    const startBar = Math.max(1, Math.round(Number(raw.start_bar) || 1));
    const endBar = Math.max(startBar, Math.round(Number(raw.end_bar) || startBar));
    const startBeat = Number.isFinite(Number(raw.start_beat)) ? Math.max(0, Number(raw.start_beat)) : (startBar - 1) * bpb;
    const endBeat = Number.isFinite(Number(raw.end_beat)) ? Math.max(startBeat + 0.25, Number(raw.end_beat)) : endBar * bpb;
    const explicitOptIn = mode === 'song' ? !!(raw.explicit_opt_in || raw.song_opt_in || raw.confirm_song) : false;
    let label = 'Whole Song (explicit opt-in)';
    if (mode === 'moment') {
      const barTxt = startBar === endBar ? ('Bar ' + startBar) : ('Bars ' + startBar + '–' + endBar);
      const tTxt = trackNames.length ? trackNames.join(', ') : (trackIds.length ? trackIds.join(', ') : 'Marked section');
      label = 'Moment · ' + barTxt + ' · ' + tTxt;
    } else if (mode === 'track') {
      const tTxt = trackNames.length ? trackNames.join(', ') : (trackIds.length ? trackIds.join(', ') : 'Selected tracks');
      label = 'Track · ' + tTxt;
    }
    return {
      mode,
      track_ids: trackIds,
      track_names: trackNames,
      start_bar: mode === 'moment' ? startBar : null,
      end_bar: mode === 'moment' ? endBar : null,
      start_beat: mode === 'moment' ? startBeat : null,
      end_beat: mode === 'moment' ? endBeat : null,
      beats_per_bar: bpb,
      explicit_opt_in: explicitOptIn,
      label,
    };
  }

  function formatScopeContract(scopeSpec, undoneList, opts) {
    const scope = normalizeScopeClient(scopeSpec);
    const o = opts || {};
    const barsPart = scope.mode === 'moment'
      ? (scope.start_bar + '-' + scope.end_bar)
      : 'all';
    let tracksPart = 'all';
    if (scope.mode === 'song') {
      tracksPart = 'all (explicit opt-in)';
    } else if (scope.track_names.length || scope.track_ids.length) {
      const items = [];
      const count = Math.max(scope.track_names.length, scope.track_ids.length);
      for (let i = 0; i < count; i++) {
        const nm = scope.track_names[i];
        const id = scope.track_ids[i];
        if (nm && id) items.push(safeLabel(nm) + ' (' + safeLabel(id) + ')');
        else if (nm) items.push(safeLabel(nm));
        else if (id) items.push(safeLabel(id));
      }
      tracksPart = items.join(', ') || 'selected';
    } else {
      tracksPart = scope.mode === 'moment' ? 'marked section' : 'selected';
    }
    const list = Array.isArray(undoneList) ? undoneList : scopedState.undone;
    const recentUndone = list.slice(-3)
      .map((u) => safeLabel(typeof u === 'string' ? u : (u && (u.summary || u.prompt || u.reason))))
      .filter(Boolean);
    const undonePart = recentUndone.length ? recentUndone.join('; ') : 'none';
    const parts = [
      'SCOPE: ' + scope.mode,
      'BARS: ' + barsPart,
      'TRACKS: ' + tracksPart,
    ];
    if (o.tryThree || o.try_three) parts.push('TRY: 3 variations');
    parts.push('UNDONE: ' + undonePart);
    return '[' + parts.join(' | ') + ']';
  }

  function scopeCaptionText(scope) {
    const s = normalizeScopeClient(scope);
    if (s.mode === 'song') {
      return 'Explicit opt-in: edits may touch any track or bar in the song.';
    }
    if (s.mode === 'track') {
      const who = s.track_names.length ? s.track_names.join(', ') : (s.track_ids.length ? s.track_ids.join(', ') : 'the selected track');
      return 'Full-song edits on ' + who + ' only — other tracks stay untouched.';
    }
    const bars = s.start_bar === s.end_bar ? ('Bar ' + s.start_bar) : ('Bars ' + s.start_bar + '–' + s.end_bar);
    const who = s.track_names.length ? (' on ' + s.track_names.join(', ')) : '';
    return 'Strict bar-marked edit: only ' + bars + who + ' may change.';
  }

  const scopedState = {
    active: false,
    awaitingEdit: false,
    userEditedSinceMark: false,
    rejectConfirmPending: false,
    mark_id: null,
    prompt: '',
    scope: null,
    try_three: false,
    ab_mode: 'before',
    active_variant: null,
    variants: [],
    reach_check: null,
    undone: [],
    before_snapshot: null,
    variant_snapshots: Object.create(null),
  };

  const TRACK_STRIP_KEYS = {
    meter: 1,
    meters: 1,
    selected: 1,
    height: 1,
    expanded: 1,
    dirty: 1,
    timestamp: 1,
    ui: 1,
    armed_preview: 1,
    peaks: 1,
    waveform: 1,
    peakCache: 1,
    waveformData: 1,
  };
  const CLIP_STRIP_KEYS = {
    peaks: 1,
    waveform: 1,
    peakCache: 1,
    waveformData: 1,
    selected: 1,
    dirty: 1,
    ui: 1,
    timestamp: 1,
  };
  const CLIP_PRESERVE_LIVE_KEYS = ['peaks', 'waveform', 'peakCache', 'waveformData', 'real', 'pos', 'lenS'];
  const NOTE_STRIP_KEYS = { selected: 1, ui: 1 };

  let applyingSnapshot = false;
  let autoVerifyTimer = null;
  let rejectConfirmTimer = null;

  function scopedSessionParams() {
    const sess = (HX.S && HX.S.session) || {};
    const out = {};
    if (sess.path) out.session_dir = String(sess.path);
    const sid = String(sess.id || sess.name || 'default');
    if (sid) out.session_id = sid;
    return out;
  }

  function safeJsonClone(val) {
    if (val === undefined) return undefined;
    try { return JSON.parse(JSON.stringify(val)); } catch (_) { return undefined; }
  }

  function stripClipForSnapshot(clip) {
    if (!clip || typeof clip !== 'object') return null;
    const copy = {};
    Object.keys(clip).forEach((ck) => {
      if (CLIP_STRIP_KEYS[ck]) return;
      if (ck === 'notes' && Array.isArray(clip.notes)) {
        copy.notes = clip.notes.map((n) => {
          if (!n || typeof n !== 'object') return null;
          const nc = {};
          Object.keys(n).forEach((nk) => {
            if (NOTE_STRIP_KEYS[nk]) return;
            const cloned = safeJsonClone(n[nk]);
            if (cloned !== undefined) nc[nk] = cloned;
          });
          return nc;
        }).filter(Boolean);
        return;
      }
      const cloned = safeJsonClone(clip[ck]);
      if (cloned !== undefined) copy[ck] = cloned;
    });
    return copy;
  }

  function stripTrackForSnapshot(tr) {
    if (!tr || typeof tr !== 'object') return null;
    const copy = {};
    Object.keys(tr).forEach((k) => {
      if (TRACK_STRIP_KEYS[k]) return;
      if (k === 'clips' && Array.isArray(tr.clips)) {
        copy.clips = tr.clips.map(stripClipForSnapshot).filter(Boolean);
        return;
      }
      if (k === 'slots' && Array.isArray(tr.slots)) {
        copy.slots = tr.slots.map((sl) => (sl && typeof sl === 'object' ? stripClipForSnapshot(sl) : sl));
        return;
      }
      const cloned = safeJsonClone(tr[k]);
      if (cloned !== undefined) copy[k] = cloned;
    });
    return copy;
  }

  function captureSessionSnapshot() {
    const sess = (HX.S && HX.S.session) || {};
    const tracks = Array.isArray(sess.tracks) ? sess.tracks : [];
    const cleanTracks = tracks.map(stripTrackForSnapshot).filter(Boolean);
    const hasTempo = sess.tempo !== undefined && sess.tempo !== null && sess.tempo !== '' && Number.isFinite(Number(sess.tempo));
    const snap = {
      tempo: hasTempo ? Number(sess.tempo) : null,
      key: sess.key !== undefined ? sess.key : null,
      scale: sess.scale !== undefined ? sess.scale : null,
      meter: Array.isArray(sess.meter) ? sess.meter.slice() : null,
      tracks: cleanTracks,
    };
    if (sess.loop && typeof sess.loop === 'object') {
      const lp = safeJsonClone(sess.loop);
      if (lp !== undefined) snap.loop = lp;
    }
    if (sess.master && typeof sess.master === 'object') {
      const m = stripTrackForSnapshot(sess.master);
      if (m) snap.master = m;
    }
    if (Array.isArray(sess.returns)) {
      snap.returns = sess.returns.map(stripTrackForSnapshot).filter(Boolean);
    }
    return snap;
  }

  function snapshotSignature(snap) {
    try { return JSON.stringify(snap); } catch (_) { return ''; }
  }

  function updateClipInPlace(targetClip, snapClip, liveCaches) {
    const saved = Object.create(null);
    CLIP_PRESERVE_LIVE_KEYS.forEach((k) => {
      if (Object.prototype.hasOwnProperty.call(targetClip, k) && targetClip[k] !== undefined) {
        saved[k] = targetClip[k];
      } else if (liveCaches && liveCaches[k] !== undefined) {
        saved[k] = liveCaches[k];
      }
    });
    Object.keys(targetClip).forEach((k) => {
      if (CLIP_STRIP_KEYS[k] || CLIP_PRESERVE_LIVE_KEYS.indexOf(k) >= 0) return;
      if (!Object.prototype.hasOwnProperty.call(snapClip, k)) delete targetClip[k];
    });
    Object.keys(snapClip).forEach((k) => {
      if (CLIP_STRIP_KEYS[k]) return;
      const cloned = safeJsonClone(snapClip[k]);
      if (cloned !== undefined) targetClip[k] = cloned;
    });
    CLIP_PRESERVE_LIVE_KEYS.forEach((k) => {
      if (!Object.prototype.hasOwnProperty.call(snapClip, k) && saved[k] !== undefined) {
        targetClip[k] = saved[k];
      }
    });
    return targetClip;
  }

  function updateTrackInPlace(targetTrack, snapTrack, liveClipById) {
    const existingClipsById = Object.create(null);
    if (Array.isArray(targetTrack.clips)) {
      targetTrack.clips.forEach((c) => {
        if (c && c.id != null) existingClipsById[String(c.id)] = c;
      });
    }
    Object.keys(targetTrack).forEach((k) => {
      if (k === 'clips' || TRACK_STRIP_KEYS[k] || k === 'real') return;
      if (!Object.prototype.hasOwnProperty.call(snapTrack, k)) delete targetTrack[k];
    });
    Object.keys(snapTrack).forEach((k) => {
      if (k === 'clips' || TRACK_STRIP_KEYS[k]) return;
      const cloned = safeJsonClone(snapTrack[k]);
      if (cloned !== undefined) targetTrack[k] = cloned;
    });
    if (Array.isArray(snapTrack.clips)) {
      const nextClips = snapTrack.clips.map((sc) => {
        if (!sc || typeof sc !== 'object') return null;
        const cid = sc.id != null ? String(sc.id) : '';
        const liveCache = cid ? liveClipById[cid] : null;
        if (cid && existingClipsById[cid]) {
          return updateClipInPlace(existingClipsById[cid], sc, liveCache);
        }
        const fresh = {};
        return updateClipInPlace(fresh, sc, liveCache);
      }).filter(Boolean);
      if (Array.isArray(targetTrack.clips)) {
        targetTrack.clips.splice.apply(targetTrack.clips, [0, targetTrack.clips.length].concat(nextClips));
      } else {
        targetTrack.clips = nextClips;
      }
    }
    return targetTrack;
  }

  function applySessionSnapshotInPlace(snapshot) {
    if (!snapshot || typeof snapshot !== 'object') return false;
    HX.S = HX.S || {};
    const sess = (HX.S.session = HX.S.session || { tracks: [] });
    const prevApplying = applyingSnapshot;
    applyingSnapshot = true;
    try {
      const existingTracksById = Object.create(null);
      const liveClipById = Object.create(null);
      if (Array.isArray(sess.tracks)) {
        sess.tracks.forEach((tr) => {
          if (!tr || typeof tr !== 'object') return;
          if (tr.id != null) existingTracksById[String(tr.id)] = tr;
          if (Array.isArray(tr.clips)) {
            tr.clips.forEach((c) => {
              if (!c || typeof c !== 'object' || c.id == null) return;
              const cache = Object.create(null);
              CLIP_PRESERVE_LIVE_KEYS.forEach((pk) => {
                if (c[pk] !== undefined) cache[pk] = c[pk];
              });
              liveClipById[String(c.id)] = cache;
            });
          }
        });
      }
      if (Array.isArray(snapshot.tracks)) {
        const nextTracks = snapshot.tracks.map((st) => {
          if (!st || typeof st !== 'object') return null;
          const tid = st.id != null ? String(st.id) : '';
          if (tid && existingTracksById[tid]) {
            return updateTrackInPlace(existingTracksById[tid], st, liveClipById);
          }
          const fresh = { clips: [] };
          return updateTrackInPlace(fresh, st, liveClipById);
        }).filter(Boolean);
        if (Array.isArray(sess.tracks)) {
          sess.tracks.splice.apply(sess.tracks, [0, sess.tracks.length].concat(nextTracks));
        } else {
          sess.tracks = nextTracks;
        }
      }
      if (snapshot.tempo !== undefined && snapshot.tempo !== null) sess.tempo = snapshot.tempo;
      if (snapshot.key !== undefined) sess.key = snapshot.key;
      if (snapshot.scale !== undefined) sess.scale = snapshot.scale;
      if (Array.isArray(snapshot.meter)) sess.meter = snapshot.meter.slice();
      if (snapshot.loop && typeof snapshot.loop === 'object') {
        const lp = safeJsonClone(snapshot.loop);
        if (lp !== undefined) sess.loop = lp;
      }
      if (snapshot.master && typeof snapshot.master === 'object') {
        if (sess.master && typeof sess.master === 'object') {
          updateTrackInPlace(sess.master, snapshot.master, liveClipById);
        } else {
          sess.master = updateTrackInPlace({ clips: [] }, snapshot.master, liveClipById);
        }
      }
      if (Array.isArray(snapshot.returns)) {
        const existingReturns = Object.create(null);
        if (Array.isArray(sess.returns)) {
          sess.returns.forEach((r) => { if (r && r.id != null) existingReturns[String(r.id)] = r; });
        }
        const nextReturns = snapshot.returns.map((sr) => {
          if (!sr || typeof sr !== 'object') return null;
          const rid = sr.id != null ? String(sr.id) : '';
          if (rid && existingReturns[rid]) return updateTrackInPlace(existingReturns[rid], sr, liveClipById);
          return updateTrackInPlace({ clips: [] }, sr, liveClipById);
        }).filter(Boolean);
        if (Array.isArray(sess.returns)) {
          sess.returns.splice.apply(sess.returns, [0, sess.returns.length].concat(nextReturns));
        } else {
          sess.returns = nextReturns;
        }
      }
      if (HX.renderArrangeHeaders) HX.renderArrangeHeaders();
      if (HX.mountMixer) HX.mountMixer();
      if (HX.mountSession) HX.mountSession();
      if (HX.arrange) HX.arrange.dirty = true;
      if (HX.emit) HX.emit('session-light');
      return true;
    } finally {
      applyingSnapshot = prevApplying;
    }
  }

  async function syncSnapshotToEngine(fromSnap, toSnap) {
    if (!toSnap || typeof toSnap !== 'object') return;
    const mcp = HX.mcp;
    if (!mcp || !mcp.connected || typeof mcp.call !== 'function') {
      if (typeof HX.log === 'function') HX.log('mock', 'scoped_snapshot_sync ' + JSON.stringify({ tracks: (toSnap.tracks || []).length }));
      return;
    }
    const callSafe = async (tool, args) => {
      if (!engineHas(tool)) return;
      try { await mcp.call(tool, args); } catch (e) { logErr('scoped sync · ' + tool, e); }
    };
    const prevTempo = fromSnap && fromSnap.tempo;
    if (toSnap.tempo != null && prevTempo !== toSnap.tempo) {
      await callSafe('session_set_tempo', { bpm: Number(toSnap.tempo) });
    }
    const prevTracks = Object.create(null);
    ((fromSnap && fromSnap.tracks) || []).forEach((t) => { if (t && t.id != null) prevTracks[String(t.id)] = t; });
    const liveTracks = Object.create(null);
    ((HX.S && HX.S.session && HX.S.session.tracks) || []).forEach((t) => { if (t && t.id != null) liveTracks[String(t.id)] = t; });

    const nextList = Array.isArray(toSnap.tracks) ? toSnap.tracks : [];
    for (let i = 0; i < nextList.length; i++) {
      const tr = nextList[i];
      if (!tr || tr.id == null) continue;
      const tid = String(tr.id);
      const liveTr = liveTracks[tid];
      if (liveTr && liveTr.real === false) continue;
      const prev = prevTracks[tid] || {};
      if (tr.faderDb != null && tr.faderDb !== prev.faderDb) {
        await callSafe('track_set_fader_db', { id: tid, db: +Number(tr.faderDb).toFixed(2) });
      }
      if (tr.pan != null && tr.pan !== prev.pan) {
        await callSafe('track_set_pan', { id: tid, position: +((1 - Number(tr.pan)) / 2).toFixed(3) });
      }
      if (tr.mute !== undefined && Boolean(tr.mute) !== Boolean(prev.mute)) {
        await callSafe('track_set_mute', { id: tid, mute: !!tr.mute });
      }
      if (tr.solo !== undefined && Boolean(tr.solo) !== Boolean(prev.solo)) {
        await callSafe('track_set_solo', { id: tid, solo: !!tr.solo });
      }
      const prevClips = Object.create(null);
      (Array.isArray(prev.clips) ? prev.clips : []).forEach((c) => { if (c && c.id != null) prevClips[String(c.id)] = c; });
      const liveClips = Object.create(null);
      (liveTr && Array.isArray(liveTr.clips) ? liveTr.clips : []).forEach((c) => { if (c && c.id != null) liveClips[String(c.id)] = c; });
      const nextClips = Array.isArray(tr.clips) ? tr.clips : [];
      for (let ci = 0; ci < nextClips.length; ci++) {
        const cl = nextClips[ci];
        if (!cl || cl.id == null) continue;
        const cid = String(cl.id);
        const pc = prevClips[cid] || {};
        const lc = liveClips[cid];
        if (lc && lc.real === false) continue;
        if (cl.gainDb != null && cl.gainDb !== pc.gainDb) {
          await callSafe('region_set_gain_db', { id: cid, db: +Number(cl.gainDb).toFixed(2) });
        }
        if (cl.muted !== undefined && Boolean(cl.muted) !== Boolean(pc.muted)) {
          await callSafe('region_set_muted', { id: cid, muted: !!cl.muted });
        }
        if (Array.isArray(cl.notes) && snapshotSignature(cl.notes) !== snapshotSignature(pc.notes || [])) {
          if (typeof HX.syncClipToEngine === 'function') {
            try { await HX.syncClipToEngine(liveTr || tr, lc || cl); } catch (e) { logErr('scoped sync clip', e); }
          } else if (engineHas('midi_region_replace_notes')) {
            await callSafe('midi_region_replace_notes', { regionId: cid, trackId: tid, notes: cl.notes });
          }
        }
      }
    }
  }

  HX.opHandlers = HX.opHandlers || {};
  HX.opHandlers.scopedSnapshot = {
    storeOwned: true,
    get: function (op) { return op.before; },
    apply: function (_op, snap) { applySessionSnapshotInPlace(snap); },
    send: async function (op, snap) {
      const prev = snap === op.before ? op.after : op.before;
      await syncSnapshotToEngine(prev, snap);
    },
  };

  async function commitSessionSnapshot(label, targetSnapshot) {
    if (!targetSnapshot || typeof targetSnapshot !== 'object') return false;
    const prevSnap = captureSessionSnapshot();
    const prevApplying = applyingSnapshot;
    applyingSnapshot = true;
    try {
      if (typeof HX.commit === 'function') {
        await HX.commit(label, [{
          param: 'scopedSnapshot',
          trackId: '__session__',
          before: prevSnap,
          after: targetSnapshot,
        }], 'scoped-edit');
        return true;
      }
      applySessionSnapshotInPlace(targetSnapshot);
      await syncSnapshotToEngine(prevSnap, targetSnapshot);
      if (HX.S && Array.isArray(HX.S.history)) {
        HX.S.history.push({
          label,
          source: 'scoped-edit',
          undo: () => {
            applySessionSnapshotInPlace(prevSnap);
            return syncSnapshotToEngine(targetSnapshot, prevSnap);
          },
          redo: () => {
            applySessionSnapshotInPlace(targetSnapshot);
            return syncSnapshotToEngine(prevSnap, targetSnapshot);
          },
        });
        HX.S.future = [];
        if (HX.syncUndoRedo) HX.syncUndoRedo();
        if (HX.emit) HX.emit('history');
      }
      return true;
    } finally {
      applyingSnapshot = prevApplying;
    }
  }

  function applySessionSnapshot(snapshot) {
    return applySessionSnapshotInPlace(snapshot);
  }

  function isTypingTarget(el) {
    let cur = el;
    while (cur && typeof cur === 'object') {
      const tag = String(cur.tagName || '').toUpperCase();
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
      if (cur.isContentEditable === true) return true;
      if (typeof cur.getAttribute === 'function') {
        const ce = cur.getAttribute('contenteditable');
        if (ce !== null && String(ce).toLowerCase() !== 'false') return true;
      }
      cur = cur.parentElement || cur.parentNode || null;
    }
    return false;
  }

  let reviewBarEl = null;

  function removeReviewBar() {
    if (reviewBarEl && typeof reviewBarEl.remove === 'function') {
      reviewBarEl.remove();
    }
    reviewBarEl = null;
    if (document && document.body && document.body.classList && typeof document.body.classList.remove === 'function') {
      document.body.classList.remove('hx-has-scoped-bar');
    }
  }

  function renderReviewBar() {
    if (!scopedState.active) {
      removeReviewBar();
      return null;
    }
    removeReviewBar();
    const scope = scopedState.scope || normalizeScopeClient({});
    const reach = scopedState.reach_check;
    const hasVariants = Array.isArray(scopedState.variants) && scopedState.variants.length > 0;
    const showVariants = !!scopedState.try_three || hasVariants;
    const isAfter = scopedState.ab_mode === 'after';

    let reachCls = 'hx-scoped-reach is-pending';
    let reachText = 'Awaiting edit';
    if (reach && reach.ok === true) {
      reachCls = 'hx-scoped-reach is-clean';
      reachText = 'Scope clean';
    } else if (reach && reach.ok === false) {
      const n = Array.isArray(reach.violations) ? reach.violations.length : 1;
      reachCls = 'hx-scoped-reach is-warn';
      reachText = n + ' out-of-scope';
    }

    const abBtn = h('button.hx-scoped-btn#hxScopedAbBtn', {
      type: 'button',
      disabled: !hasVariants,
      'aria-pressed': String(isAfter),
      title: hasVariants
        ? 'Toggle Before / After comparison (shortcut: B)'
        : 'Waiting for an AI edit before comparing Before / After',
      onclick: () => { if (hasVariants) scopedEdits.toggleAB(); },
    }, h('kbd.hx-scoped-kbd', null, 'B'), isAfter ? ' After' : ' Before');
    abBtn.disabled = !hasVariants;
    if (isAfter) abBtn.classList.add('is-on');

    const checkBtn = h('button.hx-scoped-btn#hxScopedCheckBtn', {
      type: 'button',
      title: 'Run Reach Check against the current session now',
      onclick: () => {
        const slot = (!scopedState.awaitingEdit && (!scopedState.try_three || scopedState.variants.length >= 3))
          ? (scopedState.active_variant || 1)
          : null;
        scopedEdits.verify(null, slot ? { variant_slot: slot } : {});
      },
    }, 'Check Now');

    const rejectLabel = scopedState.rejectConfirmPending
      ? ' Confirm Take Back'
      : ' Take Back';
    const rejectBtn = h('button.hx-scoped-btn.is-danger#hxScopedRejectBtn', {
      type: 'button',
      title: scopedState.userEditedSinceMark
        ? 'Manual edits detected since AI take — click twice or press X twice to revert to Before (or use Undo)'
        : 'Take Back — restore Before snapshot and log to undone (shortcut: X)',
      onclick: () => { scopedEdits.reject(); },
    }, h('kbd.hx-scoped-kbd', null, 'X'), rejectLabel);

    const keepBtn = h('button.hx-scoped-btn.is-keep#hxScopedKeepBtn', {
      type: 'button',
      title: 'Keep current edit and close review bar',
      onclick: () => { scopedEdits.keep(); },
    }, 'Keep');

    let variantWrap = null;
    if (showVariants) {
      const slotBtns = [1, 2, 3].map((slot) => {
        const found = scopedState.variants.find((v) => Number(v.slot) === slot);
        const active = isAfter && Number(scopedState.active_variant) === slot;
        const b = h('button.hx-scoped-var#hxScopedVar' + slot, {
          type: 'button',
          'data-slot': String(slot),
          'aria-pressed': String(active),
          disabled: !found,
          title: found ? (found.label || ('Take ' + slot)) : ('Take ' + slot + ' (pending)'),
          onclick: () => { if (found) scopedEdits.selectVariant(slot); },
        }, String(slot));
        b.disabled = !found;
        if (active) b.classList.add('is-on');
        return b;
      });
      variantWrap = h('div.hx-scoped-vars#hxScopedVariants', {
        role: 'group',
        'aria-label': 'Try 3 variations',
      }, ...slotBtns);
    }

    let warnList = null;
    if (reach && reach.ok === false && Array.isArray(reach.violations) && reach.violations.length) {
      warnList = h('ul.hx-scoped-violations#hxScopedViolations', { role: 'alert' },
        ...reach.violations.slice(0, 4).map((v) => h('li', null, safeLabel(v && (v.detail || v.kind) || 'Out-of-scope change'))));
    }

    const bar = h('div.hx-scoped-bar#hxScopedReviewBar', {
      role: 'region',
      'aria-label': 'Scoped edit review bar',
    },
      h('div.hx-scoped-row', null,
        h('span.hx-scoped-meta', null, scope.label || 'Scoped Mark'),
        h('span.' + reachCls.split(' ').join('.') + '#hxScopedReachBadge', { role: 'status' }, reachText),
        checkBtn,
        abBtn,
        variantWrap,
        rejectBtn,
        keepBtn),
      warnList);

    reviewBarEl = bar;
    if (document.body) {
      document.body.append(bar);
      if (document.body.classList && typeof document.body.classList.add === 'function') {
        document.body.classList.add('hx-has-scoped-bar');
      }
    }
    return bar;
  }

  async function postScopedApi(endpoint, payload) {
    if (typeof fetch !== 'function') return null;
    try {
      const resp = await fetch('/api/daw/scoped-edit/' + endpoint, {
        method: 'POST',
        headers: authHeaders(),
        body: JSON.stringify(Object.assign(scopedSessionParams(), payload || {})),
      });
      const data = await resp.json().catch(() => null);
      return { status: resp.status, ok: resp.ok, data };
    } catch (_) {
      return null;
    }
  }

  function applyStatusData(data) {
    if (!data || typeof data !== 'object') return;
    if (data.active !== undefined) scopedState.active = !!data.active;
    if (data.mark_id !== undefined) scopedState.mark_id = data.mark_id;
    if (data.prompt !== undefined) scopedState.prompt = data.prompt;
    if (data.scope) scopedState.scope = data.scope;
    if (data.try_three !== undefined) scopedState.try_three = !!data.try_three;
    if (data.ab_mode) scopedState.ab_mode = data.ab_mode;
    if (data.active_variant !== undefined) scopedState.active_variant = data.active_variant;
    if (Array.isArray(data.variants)) scopedState.variants = data.variants;
    if (data.reach_check !== undefined) scopedState.reach_check = data.reach_check;
    if (Array.isArray(data.undone)) scopedState.undone = data.undone;
  }

  const scopedEdits = {
    SCOPE_MODES,
    SCOPE_OPTIONS,
    normalizeScope: normalizeScopeClient,
    formatScopeContract,
    captureSessionSnapshot,
    applySessionSnapshot,
    isTypingTarget,
    renderReviewBar,

    getState() {
      return {
        active: scopedState.active,
        awaiting_edit: scopedState.awaitingEdit,
        user_edited_since_mark: scopedState.userEditedSinceMark,
        mark_id: scopedState.mark_id,
        prompt: scopedState.prompt,
        scope: scopedState.scope,
        try_three: scopedState.try_three,
        ab_mode: scopedState.ab_mode,
        active_variant: scopedState.active_variant,
        variants: scopedState.variants.slice(),
        reach_check: scopedState.reach_check,
        undone: scopedState.undone.slice(),
      };
    },

    getUndone() {
      return scopedState.undone.slice();
    },

    async begin(opts) {
      bindScopedAutoHooks();
      const o = opts || {};
      const scope = normalizeScopeClient(o.scope || o);
      const before = o.before_state || captureSessionSnapshot();
      const markId = o.mark_id || ('mark_' + Date.now());
      if (autoVerifyTimer) { clearTimeout(autoVerifyTimer); autoVerifyTimer = null; }
      if (rejectConfirmTimer) { clearTimeout(rejectConfirmTimer); rejectConfirmTimer = null; }
      scopedState.active = true;
      scopedState.awaitingEdit = true;
      scopedState.userEditedSinceMark = false;
      scopedState.rejectConfirmPending = false;
      scopedState.mark_id = markId;
      scopedState.prompt = safeLabel(o.prompt || '');
      scopedState.scope = scope;
      scopedState.try_three = !!(o.try_three || o.tryThree);
      scopedState.ab_mode = 'before';
      scopedState.active_variant = null;
      scopedState.variants = [];
      scopedState.reach_check = null;
      scopedState.before_snapshot = before;
      scopedState.variant_snapshots = Object.create(null);
      renderReviewBar();

      const res = await postScopedApi('begin', {
        mark_id: markId,
        prompt: scopedState.prompt,
        try_three: scopedState.try_three,
        scope,
        before_state: before,
      });
      if (res && res.ok && res.data && res.data.ok) {
        applyStatusData(Object.assign({ active: true }, res.data));
        renderReviewBar();
      }
      return scopedEdits.getState();
    },

    async verify(afterState, opts) {
      const o = opts || {};
      if (!scopedState.active) return { ok: false, error: 'No active scoped edit mark.' };
      const after = afterState || captureSessionSnapshot();
      const res = await postScopedApi('verify', {
        mark_id: scopedState.mark_id,
        after_state: after,
        variant_slot: o.variant_slot || o.slot || null,
        label: o.label || null,
        summary: o.summary || '',
      });
      if (res && res.data) {
        if (!res.ok || !res.data.ok) {
          if (!o.silent && HX.toast && res.data.error) HX.toast(res.data.error, 3000);
          return res.data;
        }
        applyStatusData(Object.assign({ active: true }, res.data));
        scopedState.awaitingEdit = false;
        scopedState.userEditedSinceMark = false;
        scopedState.rejectConfirmPending = false;
        if (res.data.slot) scopedState.variant_snapshots[res.data.slot] = after;
        renderReviewBar();
        return res.data;
      }
      // Graceful offline/local fallback when backend route is not mounted
      const used = scopedState.variants.map((v) => Number(v.slot));
      let slot = Number(o.variant_slot || o.slot) || 0;
      if (!slot) {
        for (let s = 1; s <= 3; s++) {
          if (used.indexOf(s) < 0) { slot = s; break; }
        }
      }
      if (!slot || slot < 1 || slot > 3) return { ok: false, error: 'All 3 variation slots are filled.' };
      const reach = o.reach_check || { ok: true, violations: [], summary: 'Scope clean' };
      const entry = {
        slot,
        label: o.label || ('Take ' + slot),
        summary: safeLabel(o.summary || ''),
        reach_check: reach,
      };
      scopedState.variants = scopedState.variants.filter((v) => Number(v.slot) !== slot).concat([entry]).sort((a, b) => a.slot - b.slot);
      scopedState.variant_snapshots[slot] = after;
      scopedState.active_variant = slot;
      scopedState.ab_mode = 'after';
      scopedState.reach_check = reach;
      scopedState.awaitingEdit = false;
      scopedState.userEditedSinceMark = false;
      scopedState.rejectConfirmPending = false;
      renderReviewBar();
      return { ok: true, slot, variant: entry, variants: scopedState.variants.slice(), ab_mode: 'after', active_variant: slot, reach_check: reach };
    },

    async toggleAB(opts) {
      const o = opts || {};
      if (!scopedState.active) return { ok: false, error: 'No active scoped edit mark.' };
      const res = await postScopedApi('toggle-ab', {
        mode: o.mode || null,
        variant_slot: o.variant_slot || o.slot || null,
      });
      if (res && res.data && res.ok && res.data.ok) {
        applyStatusData(Object.assign({ active: true }, res.data));
        const lbl = scopedState.ab_mode === 'before'
          ? 'Scoped A/B: Before'
          : ('Scoped A/B: After' + (scopedState.active_variant ? (' (Take ' + scopedState.active_variant + ')') : ''));
        if (res.data.state) await commitSessionSnapshot(lbl, res.data.state);
        renderReviewBar();
        if (HX.toast) {
          HX.toast(scopedState.ab_mode === 'before'
            ? 'A/B: Before (original)'
            : ('A/B: After' + (scopedState.active_variant ? (' · Take ' + scopedState.active_variant) : '')), 1600);
        }
        return res.data;
      }
      if (res && res.data && !res.data.ok) {
        if (HX.toast && res.data.error) HX.toast(res.data.error, 2200);
        return res.data;
      }
      // Local fallback toggle
      let targetSlot = Number(o.variant_slot || o.slot) || scopedState.active_variant;
      let targetMode = o.mode ? String(o.mode).toLowerCase() : (scopedState.ab_mode === 'after' ? 'before' : 'after');
      if (o.variant_slot || o.slot) targetMode = 'after';
      if (targetMode === 'before') {
        scopedState.ab_mode = 'before';
        if (scopedState.before_snapshot) await commitSessionSnapshot('Scoped A/B: Before', scopedState.before_snapshot);
      } else {
        if (!targetSlot && scopedState.variants.length) targetSlot = scopedState.variants[scopedState.variants.length - 1].slot;
        const snap = targetSlot ? scopedState.variant_snapshots[targetSlot] : null;
        if (!snap) return { ok: false, error: 'No After candidate recorded yet.' };
        scopedState.ab_mode = 'after';
        scopedState.active_variant = targetSlot;
        const found = scopedState.variants.find((v) => Number(v.slot) === targetSlot);
        if (found && found.reach_check) scopedState.reach_check = found.reach_check;
        await commitSessionSnapshot('Scoped A/B: After (Take ' + targetSlot + ')', snap);
      }
      renderReviewBar();
      return { ok: true, ab_mode: scopedState.ab_mode, active_variant: scopedState.active_variant };
    },

    selectVariant(slot) {
      return scopedEdits.toggleAB({ variant_slot: slot });
    },

    async reject(opts) {
      const o = opts || {};
      if (!scopedState.active) return { ok: false, error: 'No active scoped edit mark.' };
      if (scopedState.userEditedSinceMark && !o.force && !scopedState.rejectConfirmPending) {
        scopedState.rejectConfirmPending = true;
        if (rejectConfirmTimer) clearTimeout(rejectConfirmTimer);
        rejectConfirmTimer = setTimeout(() => {
          scopedState.rejectConfirmPending = false;
          rejectConfirmTimer = null;
          if (scopedState.active) renderReviewBar();
        }, 8000);
        renderReviewBar();
        const msg = 'Manual edits detected after this AI take — press X or click Confirm Take Back to revert to Before (or use Undo).';
        if (HX.toast) HX.toast(msg, 4200);
        return { ok: false, warned: true, reason: 'user_edited_since_mark', message: msg };
      }
      if (autoVerifyTimer) { clearTimeout(autoVerifyTimer); autoVerifyTimer = null; }
      if (rejectConfirmTimer) { clearTimeout(rejectConfirmTimer); rejectConfirmTimer = null; }
      scopedState.rejectConfirmPending = false;

      const res = await postScopedApi('reject', {
        reason: o.reason || 'rejected by producer',
        summary: o.summary || scopedState.prompt || '',
      });
      if (res && res.ok && res.data && res.data.ok) {
        if (res.data.state) await commitSessionSnapshot('Take Back scoped edit', res.data.state);
        else if (scopedState.before_snapshot) await commitSessionSnapshot('Take Back scoped edit', scopedState.before_snapshot);
        if (Array.isArray(res.data.undone)) scopedState.undone = res.data.undone;
      } else {
        if (scopedState.before_snapshot) await commitSessionSnapshot('Take Back scoped edit', scopedState.before_snapshot);
        scopedState.undone.push({
          mark_id: scopedState.mark_id,
          prompt: scopedState.prompt,
          summary: safeLabel(o.summary || scopedState.prompt || (scopedState.scope && scopedState.scope.label) || 'scoped edit'),
          reason: safeLabel(o.reason || 'rejected by producer'),
        });
        if (scopedState.undone.length > 20) scopedState.undone = scopedState.undone.slice(-20);
      }
      scopedState.active = false;
      scopedState.awaitingEdit = false;
      scopedState.userEditedSinceMark = false;
      scopedState.mark_id = null;
      scopedState.ab_mode = 'before';
      scopedState.active_variant = null;
      scopedState.variants = [];
      scopedState.reach_check = null;
      scopedState.before_snapshot = null;
      scopedState.variant_snapshots = Object.create(null);
      removeReviewBar();
      if (HX.toast) HX.toast('Took back scoped edit — restored Before.', 2200);
      return { ok: true, restored: true, undone: scopedState.undone.slice() };
    },

    keep() {
      if (autoVerifyTimer) { clearTimeout(autoVerifyTimer); autoVerifyTimer = null; }
      if (rejectConfirmTimer) { clearTimeout(rejectConfirmTimer); rejectConfirmTimer = null; }
      scopedState.active = false;
      scopedState.awaitingEdit = false;
      scopedState.userEditedSinceMark = false;
      scopedState.rejectConfirmPending = false;
      scopedState.mark_id = null;
      scopedState.before_snapshot = null;
      scopedState.variant_snapshots = Object.create(null);
      removeReviewBar();
      if (HX.toast) HX.toast('Kept scoped edit.', 1800);
      return { ok: true };
    },

    async refreshStatus() {
      if (typeof fetch !== 'function') return scopedEdits.getState();
      try {
        const params = scopedSessionParams();
        const qs = Object.keys(params).map((k) => encodeURIComponent(k) + '=' + encodeURIComponent(params[k])).join('&');
        const resp = await fetch('/api/daw/scoped-edit/status' + (qs ? ('?' + qs) : ''), {
          method: 'GET',
          headers: authHeaders(),
        });
        const data = await resp.json().catch(() => null);
        if (resp.ok && data && data.ok) {
          applyStatusData(data);
          scopedState.awaitingEdit = !!(scopedState.active && (!Array.isArray(scopedState.variants) || scopedState.variants.length === 0));
          renderReviewBar();
        }
      } catch (_) {}
      return scopedEdits.getState();
    },
  };

  function hasSnapshotChangedSinceKnown(snap) {
    const sig = snapshotSignature(snap);
    if (!sig) return false;
    if (scopedState.before_snapshot && sig === snapshotSignature(scopedState.before_snapshot)) return false;
    const keys = Object.keys(scopedState.variant_snapshots);
    for (let i = 0; i < keys.length; i++) {
      if (sig === snapshotSignature(scopedState.variant_snapshots[keys[i]])) return false;
    }
    return true;
  }

  function scheduleAutoVerify(summary, delayMs, opts) {
    if (!scopedState.active || applyingSnapshot) return;
    if (autoVerifyTimer) clearTimeout(autoVerifyTimer);
    const o = opts || {};
    autoVerifyTimer = setTimeout(() => {
      autoVerifyTimer = null;
      if (!scopedState.active || applyingSnapshot) return;
      const snap = captureSessionSnapshot();
      if (!hasSnapshotChangedSinceKnown(snap)) return;
      const vOpts = { summary: summary || '', silent: true };
      if (o.variant_slot) vOpts.variant_slot = o.variant_slot;
      scopedEdits.verify(snap, vOpts);
    }, delayMs == null ? 60 : delayMs);
  }

  function autoVerifySlotForAssistant() {
    if (scopedState.awaitingEdit) return null;
    if (scopedState.try_three && scopedState.variants.length < 3) return null;
    return scopedState.active_variant || 1;
  }

  let scopedAutoHooksBound = false;
  function bindScopedAutoHooks() {
    if (scopedAutoHooksBound || typeof HX.on !== 'function') return;
    scopedAutoHooksBound = true;
    HX.on('edit', (entry) => {
      if (!scopedState.active || applyingSnapshot) return;
      const src = entry && entry.source;
      if (src === 'scoped-edit') return;
      const isAssistantEdit = src === 'assistant';
      if (scopedState.awaitingEdit || isAssistantEdit) {
        const slot = isAssistantEdit ? autoVerifySlotForAssistant() : null;
        scheduleAutoVerify(entry && entry.label ? String(entry.label) : '', 40, slot ? { variant_slot: slot } : null);
        return;
      }
      scopedState.userEditedSinceMark = true;
      scopedState.rejectConfirmPending = false;
      renderReviewBar();
    });
    HX.on('assistant', (ev) => {
      if (!scopedState.active || applyingSnapshot || !ev) return;
      const completed = (ev.what === 'answered' && ev.how === 'approved')
        || ev.what === 'done'
        || ev.what === 'reply'
        || ev.what === 'turn-complete';
      if (!completed) return;
      const slot = autoVerifySlotForAssistant();
      scheduleAutoVerify('', 120, slot ? { variant_slot: slot } : null);
    });
    const onSessionRefresh = () => {
      if (!scopedState.active || applyingSnapshot || scopedState.userEditedSinceMark) return;
      const slot = autoVerifySlotForAssistant();
      scheduleAutoVerify('', 80, slot ? { variant_slot: slot } : null);
    };
    HX.on('session-light', onSessionRefresh);
    HX.on('session', onSessionRefresh);
  }
  bindScopedAutoHooks();
  scopedEdits.bindAutoHooks = bindScopedAutoHooks;

  function onScopedKeydown(e) {
    if (!scopedState.active) return;
    if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey || e.isComposing) return;
    if (isTypingTarget(e.target) || isTypingTarget(document.activeElement)) return;
    const key = String(e.key || '').toLowerCase();
    if (key === 'b') {
      e.preventDefault();
      scopedEdits.toggleAB();
    } else if (key === 'x') {
      e.preventDefault();
      scopedEdits.reject();
    }
  }
  document.addEventListener('keydown', onScopedKeydown);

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

  function dispatchToAssistant(contextPrefix, userPrompt, scopedOpts) {
    const clean = String(userPrompt || '').trim();
    if (!clean) return;
    const o = scopedOpts || {};
    let fullPrompt = '[' + contextPrefix + ']\n' + clean;
    if (o.scope) {
      const contract = formatScopeContract(o.scope, scopedState.undone, { tryThree: !!o.tryThree });
      fullPrompt = contract + '\n[' + contextPrefix + ']\n' + clean;
      if (o.tryThree) {
        fullPrompt += '\nPlease create 3 musically distinct variations of this passage so I can A/B compare them (1 / 2 / 3).';
      }
      scopedEdits.begin({
        scope: o.scope,
        prompt: clean,
        try_three: !!o.tryThree,
      });
    }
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

    const ctxTracks = extractContextTracks(ctx);
    let selectedScopeMode = defaultScopeForContext(ctx);
    let tryThree = false;

    const currentScopeSpec = () => normalizeScopeClient({
      mode: selectedScopeMode,
      track_ids: ctxTracks.map((t) => t.id).filter(Boolean),
      track_names: ctxTracks.map((t) => t.name).filter(Boolean),
      start_bar: info.startBar || 1,
      end_bar: info.endBar || (info.startBar || 1),
      start_beat: ctx && Number.isFinite(ctx.startBeat) ? ctx.startBeat : undefined,
      end_beat: ctx && Number.isFinite(ctx.endBeat) ? ctx.endBeat : undefined,
      beats_per_bar: beatsPerBar(info.startBar || 1),
      explicit_opt_in: selectedScopeMode === 'song',
    });

    /* a real song and no AI set up: the request itself can go nowhere, but Regenerate Selection reads the same words without one */
    const noAi = !!(HX.mcp && HX.mcp.connected && typeof HX.assistantHasAi === 'function' && !HX.assistantHasAi());

    const scopeNote = h('div.hx-aai-scope-note#hxAskAiScopeNote', { role: 'status' }, scopeCaptionText(currentScopeSpec()));
    const scopePills = SCOPE_OPTIONS.map((opt) => {
      const pill = h('button.hx-aai-scope-pill', {
        type: 'button',
        role: 'radio',
        'data-scope': opt.id,
        'aria-checked': String(selectedScopeMode === opt.id),
        onclick: () => {
          selectedScopeMode = opt.id;
          syncScopePills();
        },
      }, opt.label);
      return pill;
    });
    function syncScopePills() {
      scopePills.forEach((p, idx) => {
        const on = SCOPE_OPTIONS[idx].id === selectedScopeMode;
        p.classList.toggle('is-on', on);
        p.setAttribute('aria-checked', String(on));
      });
      scopeNote.textContent = scopeCaptionText(currentScopeSpec());
    }
    syncScopePills();

    const scopeRow = h('div.hx-aai-scope-box#hxAskAiScopeBox', null,
      h('div.hx-aai-scope-row#hxAskAiScopeRow', {
        role: 'radiogroup',
        'aria-label': 'Edit scope',
      }, ...scopePills),
      scopeNote);

    const textarea = h('textarea.hx-aai-input#hxAskAiInput', {
      rows: '3',
      placeholder: noAi ? 'Describe the new part in a few words (e.g. "busy and bright", "sparse, soft")…' : 'Describe what you want the AI to do to this selection (e.g. "add gentle pumping here", "build a reverb automation swell", "add a drum riser + breakdown", "layer a shaker")…',
      'aria-label': 'Ask AI instruction for selected area',
    });

    const submitToAssistant = () => {
      dispatchToAssistant(info.contextPrefix, textarea.value, {
        scope: currentScopeSpec(),
        tryThree,
      });
    };

    const sendBtn = h('button.btn.sm.primary#hxAskAiSend', {
      type: 'button',
      onclick: () => {
        if (!noAi) { submitToAssistant(); return; }
        closeModal();
        if (HX.assistantAsk) HX.assistantAsk('Connect an AI');
      },
    }, noAi ? 'Connect an AI…' : '✦ Run in AI Assistant');
    if (noAi) sendBtn.classList.remove('primary');

    const try3Btn = h('button.btn.sm.hx-aai-try3#hxAskAiTry3', {
      type: 'button',
      'aria-pressed': 'false',
      title: 'Ask for 3 musically distinct variations of the marked passage to compare with 1 / 2 / 3',
      onclick: () => {
        tryThree = !tryThree;
        try3Btn.classList.toggle('is-on', tryThree);
        try3Btn.setAttribute('aria-pressed', String(tryThree));
        if (!noAi) sendBtn.textContent = tryThree ? '✦ Run 3 Variations' : '✦ Run in AI Assistant';
        if (tryThree && regenTakesSel) regenTakesSel.value = '3';
      },
    }, 'Try 3 Variations');

    const cancelBtn = h('button.btn.sm#hxAskAiCancel', {
      type: 'button',
      onclick: () => closeModal(),
    }, 'Cancel');

    textarea.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        if (noAi) { if (!regenBtn.disabled) regenBtn.click(); } else if (textarea.value.trim()) submitToAssistant();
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
      scopeRow,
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
        h('div.hx-aai-acts', null, cancelBtn, noAi ? null : try3Btn, sendBtn)));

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
  HX.scopedEdits = scopedEdits;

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
