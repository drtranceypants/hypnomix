/* HypnoDAW · what the open song plays (HX.songParts), for the views that listen to it: Remix Mode and the Gen AI panel.
   The page knows a clip's place, not its file: the engine does (region_get_info), and it keeps an imported stereo
   recording as two mono files. Everything here asks the engine and reads nothing itself. */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});

  const VOCAL_RX = /(vox|vocal|voice|sing|harm|bgv|choir|backing|double|adlib|lead\s*v)/i;
  /* the most clips a song is described with (the server reads only each clip's span of its file) */
  const MAX_CLIPS = 600;
  const MAX_NOTES = 4000;

  const kindOf = (tr) => String((tr && (tr.type || tr.kind)) || '').toLowerCase();   /* a track read from the engine says its kind */
  const isSpecial = (tr) => !tr || tr.isMaster || tr.isReturn || tr.isBus || /^(bus|master|return)$/.test(kindOf(tr));
  const num = (v) => (v != null && v !== '' && Number.isFinite(Number(v)) ? Number(v) : null);
  const canAsk = () => !!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function');

  function regionFiles(info) {
    if (!info) return [];
    const files = Array.isArray(info.sourceFiles) ? info.sourceFiles.filter(Boolean).map(String) : [];
    if (files.length) return files;
    const one = info.sourcePath || info.filePath || (info.audio && (info.audio.sourcePath || info.audio.filePath)) || '';
    return one ? [String(one).trim()] : [];
  }

  /* The tracks that are heard: no buses, not the ones `skip` names, no muted ones; a solo leaves the others out. */
  function heard(tracks, skip) {
    const own = (Array.isArray(tracks) ? tracks : []).filter((tr) => !isSpecial(tr) && !(skip && skip(tr)));
    const soloed = own.some((tr) => tr.solo);
    return own.filter((tr) => !tr.mute && (!soloed || tr.solo));
  }

  /* Every unmuted clip of every audio track that is heard: its files, its place, its trim, its length, its track fader
     plus clip gain, its pan and its track's name. Asked of the engine in small batches, once per clip. Effects, sends,
     buses, fades and automation are not part of it.
     opt: { sr, bpm (the session's, which the view counts in), skip(track), isCopy(track, clip): not the song's own clip,
     keep(track): not to be cut from, grid: the song's bars, to count from the first whole one } */
  async function clips(tracks, opt) {
    const o = opt || {};
    const spb = 60 / o.bpm;
    const want = [];
    heard(tracks, o.skip).forEach((tr) => {
      if (kindOf(tr) === 'midi') return;
      const faderDb = num(tr.faderDb) || 0;
      if (faderDb <= -120) return;
      const name = String(tr.name || '');
      const pan = Math.max(-1, Math.min(1, num(tr.pan) || 0));
      (Array.isArray(tr.clips) ? tr.clips : []).forEach((cl) => {
        if (want.length >= MAX_CLIPS || !cl || cl.muted || cl.kind === 'midi' || (o.isCopy && o.isCopy(tr, cl))) return;
        want.push({ cl, e: { track: String(tr.id), name, vocal: VOCAL_RX.test(name), pan, gain_db: faderDb + (num(cl.gainDb) || 0),
          keep: (o.keep && o.keep(tr)) || undefined } });
      });
    });
    const out = [];
    const ask = canAsk();
    for (let i = 0; i < want.length; i += 8) {
      const batch = want.slice(i, i + 8);
      const infos = await Promise.all(batch.map((w) => (ask && w.cl.id != null && w.cl.real !== false
        ? Promise.resolve().then(() => HX.mcp.call('region_get_info', { regionId: String(w.cl.id) }, { quiet: true })).catch(() => null)
        : Promise.resolve(null))));
      batch.forEach((w, k) => {
        const cl = w.cl, info = infos[k];
        let files = regionFiles(info);
        if (!files.length) {
          const p = String(cl.sourcePath || cl.filePath || cl.source || '').trim();
          if (p && /[\\/]/.test(p)) files = [p];
        }
        if (!files.length) return;
        const from = num(info && info.sourceStartSamples) ?? (num(cl.offS) || 0);
        const pos = num(info && info.startSample) ?? num(cl.pos);
        const lenS = num(info && info.lengthSamples) ?? num(cl.lenS);
        const start_s = (pos != null ? pos / o.sr : (Number(cl.start) || 0) * spb) - ((o.grid && o.grid.origin) || 0);
        const length_s = lenS != null && lenS > 0 ? lenS / o.sr : (Number(cl.len) || 0) * spb;
        const e = Object.assign({ path: files[0], start_s, offset_s: Math.max(0, from) / o.sr }, w.e);
        if (length_s > 0) e.length_s = length_s;      /* not known: the file to its end */
        if (files.length > 1) e.paths = files.slice(0, 2);
        out.push(e);
      });
    }
    return out;
  }

  /* The notes of the MIDI tracks that are heard, by `bucket(track)`: → { bucketName: [{pitch, start, dur, vel}] }, `start` in
     beats of the song: from its start, or with `grid` from its first whole bar. A bucket named '' is left out. */
  async function notes(tracks, opt) {
    const o = opt || {};
    const out = {};
    const midi = heard(tracks, o.skip).filter((tr) => kindOf(tr) === 'midi');
    const first = o.grid && o.grid.origin > 0 && HX.grid && HX.secToBeats ? HX.grid.music(HX.secToBeats(o.grid.origin)) : 0;
    for (let ti = 0; ti < midi.length; ti++) {
      const tr = midi[ti];
      const key = o.bucket ? o.bucket(tr) : 'all';
      if (!key) continue;
      const dest = out[key] || (out[key] = []);
      const own = (Array.isArray(tr.clips) ? tr.clips : []).filter((cl) => cl && !cl.muted && !cl.generated && !(o.isCopy && o.isCopy(tr, cl)));
      for (let ci = 0; ci < own.length && dest.length < MAX_NOTES; ci++) {
        const cl = own[ci];
        /* a clip's place is a view beat, its notes count music beats: only in music beats do chords stay on their bars */
        const at0 = (HX.grid && typeof HX.grid.music === 'function' ? HX.grid.music(num(cl.start) || 0) : num(cl.start) || 0) - first;
        let list = Array.isArray(cl.notes) ? cl.notes : [];
        if (!list.length && cl.real && typeof HX.loadClipNotes === 'function') {
          try { await HX.loadClipNotes(cl); } catch (_) {}
          list = Array.isArray(cl.notes) ? cl.notes : [];
        }
        for (let ni = 0; ni < list.length && dest.length < MAX_NOTES; ni++) {
          const n = list[ni];
          if (!n || n.muted) continue;
          const t = num(n.t) ?? num(n.start) ?? 0;          /* a note's time counts from its clip's start */
          const d = num(n.len) ?? num(n.dur) ?? 0.5;
          if (at0 + t + d <= 0) continue;                   /* played in the pickup */
          dest.push({ pitch: num(n.pitch) ?? num(n.note) ?? num(n.p) ?? 60, start: Math.max(0, at0 + t), dur: Math.max(0.01, d + Math.min(0, at0 + t)),
            vel: num(n.vel) ?? num(n.velocity) ?? num(n.v) ?? 96 });
        }
      }
    }
    return out;
  }

  /* The bars of the song, for tools that write new music to it. They count in beats of one steady tempo from the song's
     first whole bar; the song has its own bars (its tempo map: a recording played by people, a lead-in before bar 2).
     `end` = where the song ends (view beat). →
       bar    the bar the new music begins at: 1, or 2 when bar 1 is only a pickup
       origin that bar's place in seconds: `clips` and `notes` count from it when they are given this grid
       bpm    the song's tempo; with a tempo map the one it comes to over the whole song
       bars   how many bars of four beats the song runs from there
       beats  where each beat of the song is, in seconds from `origin`; null when they are exactly at `bpm`
       view(b), place(b): the view beat, and the { bar, beat } of the session, where beat `b` of the new music sounds
       music(b, d): how many beats of the session `d` beats of the new music are there */
  const TAIL_BEATS = 0.25;      /* a recording that runs a moment past its last bar line has no bar more for it */
  const MIN_BARS = 4, MAX_BARS = 256, STEADY_S = 0.003;
  function grid(end, opt) {
    const G = HX.grid;
    const sess = (HX.S && HX.S.session) || {};
    const own = num(sess.tempo) > 0 ? num(sess.tempo) : 120;
    const viewSec = (vb) => (HX.beatsToSec ? HX.beatsToSec(vb) : (vb * 60) / own);
    const secView = (s) => (HX.secToBeats ? HX.secToBeats(s) : (s * own) / 60);
    let tm = null, bar = 1;
    try {
      tm = G && G.map && typeof G.get === 'function' ? G.get() : null;
      bar = tm && typeof G.pickup === 'function' && G.pickup() ? 2 : 1;
    } catch (_) { tm = null; }
    const q0 = tm ? tm.barToBeat(bar) : 0;
    const origin = tm ? tm.beatToSec(q0) : 0;
    const sec = (b) => (tm ? tm.beatToSec(q0 + b) - origin : (b * 60) / own);
    const endS = Math.max(0, viewSec(Math.max(0, Number(end) || 0)) - origin);
    const long = tm ? tm.secToBeat(origin + endS) - q0 : (endS * own) / 60;
    const min = (opt && opt.minBars) || MIN_BARS;
    const bars = Math.max(min, Math.min(MAX_BARS, Math.ceil((long - TAIL_BEATS) / 4 - 1e-6) || 0));
    const n = bars * 4;
    let bpm = own, beats = null;
    if (tm) {
      const last = Math.max(4, Math.min(n, Math.round(long)));      /* what lies behind the song's end does not count */
      const raw = (60 * last) / sec(last);
      const at = [];
      for (let b = 0; b <= n; b++) at.push(Math.round(sec(b) * 1e4) / 1e4);
      const steady = at.every((t, b) => Math.abs(t - (b * 60) / raw) <= STEADY_S);
      bpm = Math.round(raw * 100) / 100;
      if (!steady) beats = at;
    }
    const view = (b) => secView(origin + ((Number(b) || 0) * 60) / bpm);
    const inMusic = (b) => (G && typeof G.music === 'function' ? G.music(view(b)) : view(b));
    return { bar, origin, bpm, bars, beats, view, place: (b) => bbt(view(b)), music: (b, d) => inMusic(b + d) - inMusic(b) };
  }
  /* bar and beat (both from 1, the beat with its fraction, in the meter of that bar) at a view beat */
  function bbt(vb) {
    const v = Math.max(0, vb) + 0.0005;                /* to the nearest thousandth: 4.9996 is beat 1 of the next bar */
    if (HX.grid && typeof HX.grid.where === 'function') {
      const w = HX.grid.where(v);
      return { bar: w.bar, beat: Math.floor((w.beat + w.part) * 1000) / 1000 };
    }
    const bar = Math.floor(v / 4);
    return { bar: bar + 1, beat: Math.floor((v - bar * 4 + 1) * 1000) / 1000 };
  }

  /* A part that comes behind a song with bars of its own (a tempo map: people played it) is written on those bars, while
     the ruler back there goes on at the last tempo. This gives it the song's time signatures and tempo from bar `first` on,
     so the part's sections, notes and copies stand on its bar lines. `g` = grid(…) of the song; `beats` = the part's beats
     in seconds from its first one. Ends with the grid read again; true when there was something to set. */
  async function rulerBehind(E, g, first, beats) {
    const G = HX.grid, M = HX.mcp;
    const has = (n) => !M || !Array.isArray(M.tools) || M.tools.includes(n);
    const tm = G && G.map && typeof G.get === 'function' ? G.get() : null;
    if (!tm || !Array.isArray(beats) || beats.length < 5 || !has('tempo_set_points') || !has('tempo_set_meter')) return false;
    const end = beats.length - 1;
    const meters = [], lines = [];                        /* lines: the part's beats that are beats of the song's bars */
    let now = tm.meterAtBar(first);
    for (let k = 0, q = 0; q < end - 1e-6 && k < 1024; k++) {
      const m = tm.meterAtBar(g.bar + k);
      if (m.divisionsPerBar !== now.divisionsPerBar || m.noteValue !== now.noteValue) meters.push({ bar: first + k, divisions_per_bar: m.divisionsPerBar, note_value: m.noteValue });
      now = m;
      for (let d = 0; d < m.divisionsPerBar; d++) {
        const b = q + d * m.divQ, at = Math.round(b);
        if (Math.abs(b - at) < 1e-6 && at < end) lines.push({ bar: first + k, beat: d + 1, q: at, t: beats[at] });
      }
      q += m.barQ;
    }
    lines.push({ q: end, t: beats[end] });
    /* one tempo for a bar whose beats are even, else one for each beat; `clock` = where the ruler is by then, so what is
       rounded off one bar is made good in the next */
    const points = [], NEAR = 0.0005, EVEN = 0.001;
    let clock = lines[0].t, bpm = 0;
    const go = (a, b) => {
      const dq = b.q - a.q;
      if (!bpm || Math.abs(clock + (dq * 60) / bpm - b.t) > NEAR) {
        bpm = Math.max(20, Math.min(400, Math.round((dq * 6e4) / Math.max(0.01, b.t - clock)) / 1e3));
        points.push({ bar: a.bar, beat: a.beat, bpm });
      }
      clock += (dq * 60) / bpm;
    };
    for (let i = 0; i < lines.length - 1;) {
      let j = i + 1;
      while (j < lines.length - 1 && lines[j].beat !== 1) j++;
      const a = lines[i], z = lines[j];
      const even = lines.slice(i, j).every((x) => Math.abs(a.t + ((x.q - a.q) * (z.t - a.t)) / (z.q - a.q) - x.t) <= EVEN);
      if (even && a.beat === 1) go(a, z);
      else for (let n = i; n < j; n++) go(lines[n], lines[n + 1]);
      i = j;
    }
    for (const m of meters) await E.call('tempo_set_meter', m);
    await E.call('tempo_set_points', { mode: 'replace-range', start_bar: first, points });
    await G.load();
    return true;
  }

  /* Notes the way the engine's note import takes them. notes = [{ t, len, note, vel, channel }], t and len in quarter notes
     from the first beat of the clip they go into: the engine counts an event's bar from that clip's start (not the song's),
     in the meter written beside them, so the song's own meter does not matter here. */
  function noteImport(notes, opt) {
    const o = opt || {};
    const whole = (v, lo, hi, other) => Math.max(lo, Math.min(hi, Math.round(num(v) == null ? other : num(v))));
    const events = (notes || []).map((n) => {
      const t = Math.max(0, num(n.t));
      const bar = Math.floor(t / 4 + 1e-9);
      return {
        bar: bar + 1,
        b: Math.round((1 + Math.max(0, t - bar * 4)) * 1e5) / 1e5,
        n: whole(n.note, 0, 127, 60),
        v: whole(n.vel, 1, 127, 100),
        l: Math.max(1 / 64, Math.round(num(n.len) * 1e5) / 1e5),
        channel: whole(n.channel, 1, 16, whole(o.channel, 1, 16, 1)),
      };
    }).sort((x, y) => x.bar - y.bar || x.b - y.b);
    return {
      ticks_per_quarter: 960,
      time_signature: '4/4',
      channel_base: 'one',
      channel: whole(o.channel, 1, 16, 1),
      is_drum_mode: !!o.drums,
      midi_events: events,
    };
  }

  /* The folder the song is saved in, '' when it has none yet. A song that was opened again says only where its file is
     (`path`), so everything that needs the folder asks here instead of reading `session.dir` or `session.folder`. The demo
     song has none: the project that was open before it is not its folder. */
  function folder() {
    const sess = (HX.S && HX.S.session) || {};
    const open = HX.userMock ? '' : HX.engineSessionPath || (HX.engineState && HX.engineState.session) || '';
    const raw = String(sess.dir || sess.folder || sess.path || open).trim();
    if (raw[0] === '~' || /^\/mock(\/|$)/.test(raw)) return '';
    return raw.replace(/[\\/][^\\/]+\.ardour$/i, '').replace(/[\\/]+$/, '');
  }

  /* A section of a remix: its name and, in beats from the remix's start, where it begins and ends. A plan counts its bars
     from 0, a list written by hand from 1; `start_beat` means the same in both, so it decides where it is given
     (part_levels.section_bars is the same on the server). */
  function section(sec, i) {
    const s = sec || {};
    const beat = num(s.start_beat), last = num(s.end_beat), bars = num(s.bars), end = num(s.end_bar);
    const first = Math.max(0, beat != null ? Math.round(beat / 4) : Math.max(1, num(s.start_bar) || 1) - 1);
    const stop = last != null ? Math.round(last / 4) : bars > 0 ? first + bars : end != null ? end : first + 4;
    const to = Math.max(first + 1, stop);
    const role = String(s.role || s.type || '');
    const name = String(s.name || s.label || (role ? role[0].toUpperCase() + role.slice(1) : 'Section ' + ((i || 0) + 1)));
    return { name, first, bars: to - first, from: first * 4, to: to * 4 };
  }

  /* Where the faders of new instrument tracks start: the server plays a few bars of each and sets it beside the song's own
     parts (hypnomix/app/daw_part_levels.py). `parts`: [{ id, role, muted, notes: [{start}], like }], beats counted from the
     remix's start; `secOf(beat)` = where that is in the session; `host_mix` = clips(), counted from `origin` seconds.
     → { trackId: { fader_db, words } }, empty when nothing could be measured. */
  async function levels(E, parts, opt) {
    const o = opt || {};
    const bars = Math.max(1, Math.min(1024, Math.round(Number(o.bars) || 0)));
    const withNotes = (parts || []).filter((p) => p && p.id != null && Array.isArray(p.notes) && p.notes.length).slice(0, 48);
    if (!withNotes.length || !HX.api || typeof HX.api.post !== 'function' || !canAsk()) return {};
    try {
      if (HX.mcp.tools && HX.mcp.tools.includes('transport_stop')) await E.call('transport_stop', {}, { quiet: true });   /* it can't play into a file while it plays */
      const res = await HX.api.post('/api/daw/parts/levels', {
        parts: withNotes.map((p) => ({ id: String(p.id), role: p.role, muted: !!p.muted, like: p.like || undefined,
          bars: Array.from(new Set(p.notes.map((n) => Math.floor((num(n.start) ?? num(n.t) ?? 0) / 4 + 1e-6)))).filter((b) => b >= 0 && b < bars) })),
        bar_sec: Array.from({ length: bars + 1 }, (_, b) => Math.round(o.secOf(b * 4) * 1e5) / 1e5),
        origin_s: o.origin || 0, host_mix: o.host_mix || [], companion_balance: o.balance, taste: o.taste || undefined,
      });
      return (res && res.levels) || {};
    } catch (e) {
      if (HX.log) HX.log('warn', 'The new tracks keep their start levels: ' + (e && e.message ? e.message : e));
      return {};
    }
  }

  /* How loud tracks are after their effects, before their faders, in a few seconds in which they play. Asked before and
     after new effects go on them, the second time with the `at` of the first answer.
     → { loudness: { trackId: LU }, at }, or null when it can't be measured. */
  async function loudness(E, tracks, before) {
    const list = heard(tracks).slice(0, 48);
    if (!list.length || !HX.api || typeof HX.api.post !== 'function' || !canAsk()) return null;
    try {
      if (HX.mcp.tools && HX.mcp.tools.includes('transport_stop')) await E.call('transport_stop', {}, { quiet: true });
      const sess = (HX.S && HX.S.session) || {};
      const sec = (vb) => Math.max(0, HX.beatsToSec ? HX.beatsToSec(vb) : (vb * 60) / (num(sess.tempo) || 120));
      const spans = (tr) => (Array.isArray(tr.clips) ? tr.clips : []).filter((c) => c && !c.muted)
        .map((c) => [sec(num(c.start) || 0), sec((num(c.start) || 0) + (num(c.len) || 0))]);
      const res = await HX.api.post('/api/daw/parts/loudness', before
        ? { tracks: list.map((tr) => ({ id: String(tr.id) })), at: before.at }
        : { tracks: list.map((tr) => ({ id: String(tr.id), spans: spans(tr) })),
          host_mix: await clips(list, { sr: num(sess.sampleRate) || num(sess.sr) || 48000, bpm: num(sess.tempo) || 120 }) });
      return res && res.loudness ? { loudness: res.loudness, at: res.at || [] } : null;
    } catch (e) {
      if (HX.log) HX.log('warn', 'The tracks could not be measured: ' + (e && e.message ? e.message : e));
      return null;
    }
  }

  /* What the song plays in some of its bars, for a new part written to exactly those: { bar_chords, drum_groove } counted
     from the first of them (daw_remix.analyze_song), {} when there is nothing to listen to. A take made before is not the
     song. The same bars of an unchanged song are heard once. */
  const TAKE_RX = /^AI (Drums|Bass|Guitar|Keys|Synth|Percussion|Sample Loop|One-Shot) · Bars /;
  let lastHeard = { key: '', got: null };
  async function hear(fromBar, toBar, opt) {
    const o = opt || {};
    if (!HX.api || typeof HX.api.post !== 'function' || !canAsk()) return {};
    try {
      const sess = (HX.S && HX.S.session) || {};
      const tracks = Array.isArray(sess.tracks) ? sess.tracks : [];
      const own = num(sess.tempo) > 0 ? num(sess.tempo) : 120;
      const bpb = num(o.beatsPerBar) || 4;
      const tm = HX.grid && HX.grid.map && typeof HX.grid.get === 'function' ? HX.grid.get() : null;
      const q0 = tm ? tm.barToBeat(fromBar) : (fromBar - 1) * bpb;
      const beats = tm ? tm.barToBeat(toBar + 1) - q0 : (toBar + 1 - fromBar) * bpb;
      const bars = Math.max(4, Math.min(64, Math.ceil(beats / 4 - 1e-6)));      /* four beats each, as the server counts */
      const origin = tm ? tm.beatToSec(q0) : (q0 * 60) / own;
      const at = Array.from({ length: bars * 4 + 1 }, (_, b) => Math.round((tm ? tm.beatToSec(q0 + b) - origin : (b * 60) / own) * 1e4) / 1e4);
      const bpm = tm ? Math.round((6000 * 4 * bars) / at[bars * 4]) / 100 : own;
      const steady = at.every((t, b) => Math.abs(t - (b * 60) / bpm) <= STEADY_S);
      const grid = { origin, bpm };
      const skip = (tr) => TAKE_RX.test(String(tr.name || '')) || !!tr.nonDestructiveTakeLane;
      const ends = origin + at[bars * 4];
      const host_mix = (await clips(tracks, { sr: num(sess.sampleRate) || num(sess.sr) || 48000, bpm: own, skip, grid }))
        .filter((c) => c.start_s < ends - origin && (c.length_s == null || c.start_s + c.length_s > 0));
      const midi = await notes(tracks, { skip, grid, bucket: (tr) => {
        const n = String(tr.name || '');
        return tr.drumRack || /drum|kick|snare|hat|perc|kit|beat|tom|cym/i.test(n) ? 'drums' : (VOCAL_RX.test(n) ? '' : 'harmony');
      } });
      const near = (list) => (list || []).filter((n) => n.start < bars * 4);
      const harmony = near(midi.harmony), drums = near(midi.drums);
      if (!host_mix.length && !harmony.length && !drums.length) return {};
      const body = { bpm, bars, cap_bars: true, conform_tempo: false, root: o.root, scale: o.scale,
        host_mix: host_mix.length ? host_mix : undefined, song_beats: steady ? undefined : at,
        harmonic_midi_notes: harmony.length ? harmony : undefined, drum_midi_notes: drums.length ? drums : undefined };
      const key = JSON.stringify(body);
      if (lastHeard.key !== key) {
        const res = await HX.api.post('/api/daw/remix/analyze', body);
        const bp = (res && res.blueprint) || res || {};
        const said = !!(host_mix.length || harmony.length) && Array.isArray(bp.bar_chords) && (bp.detected_from_audio || harmony.length);
        lastHeard = { key, got: { bar_chords: said ? bp.bar_chords : undefined,
          drum_groove: bp.drum_groove && bp.drum_groove.has_user_drums ? bp.drum_groove : undefined } };
      }
      return lastHeard.got;
    } catch (e) {
      if (HX.log) HX.log('warn', 'The song could not be listened to: ' + (e && e.message ? e.message : e));
      return {};
    }
  }

  /* An imported clip is called after its file; it gets the part's name, as its track has. A read of the engine, then E.call
     (an engine job's), so the names belong to the same undo step. */
  async function nameClips(E, trackId, name) {
    if (!name || !HX.mcp || typeof HX.mcp.has !== 'function' || !HX.mcp.has('region/rename')) return;
    try {
      const got = await HX.mcp.call('track_get_regions', { id: trackId }, { quiet: true });
      for (const rg of (got && got.regions) || []) {
        if (rg && rg.regionId != null && rg.name !== name) await E.call('region/rename', { region_id: String(rg.regionId), name });
      }
    } catch (_) {}      /* a clip with its file's name still plays */
  }

  /* Making a part takes minutes, and the song may be another one by then (another song opened, an import undone). Taken before
     the work starts, the answer says whether what was listened to is still there. */
  function stillThere() {
    const now = () => {
      const s = (HX.S && HX.S.session) || {};
      return { path: s.path, tempo: num(s.tempo), tracks: Array.isArray(s.tracks) ? s.tracks : [] };
    };
    const was = now();
    const ids = was.tracks.filter((t) => t && (t.clips || []).length && !/^R\d+ · /.test(String(t.name || ''))).map((t) => String(t.id));
    return () => {
      const is = now();
      const have = new Set(is.tracks.filter((t) => t && (t.clips || []).length).map((t) => String(t.id)));
      return is.path === was.path && is.tempo === was.tempo && ids.every((id) => have.has(id));
    };
  }
  const CHANGED = 'The song changed while the new parts were being made, so nothing was added. Press the button again.';

  HX.songParts = { hear, nameClips, stillThere, CHANGED, clips, notes, grid, bbt, rulerBehind, noteImport, section, levels, loudness, heard, kindOf, folder, regionFiles, MAX_CLIPS };
})();
