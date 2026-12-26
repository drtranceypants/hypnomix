/* HypnoDAW · AI Arranger panel (js/ai_arranger.js).
   "Add a part": pick an instrument, describe it, press Generate; 2 to 4 variants come back, each on its own new track.
   "Make a part": one instrument from words, a number of bars long, at the playhead or the loop range (1 to 4 variants).
   Shown only when the app says the model on this computer is good enough at it (offer.parts, ace_native.PARTS); it is not yet.
   "Remix": the selected clip, or the mix of the ticked tracks, played again in another style.
   "Redo a section": the model rewrites the loop range of one track; the variants land under it and the original is never
   edited. With Lyria 4 or the Python engine; with the model on this computer once offer.redo says so (ace_native.REDO). Nothing runs until the person presses Generate. The app (hypnomix/app/ai_models.py, ai_arranger.py) does the
   work; this file collects the clips, submits the job, polls it, and lands the variants in ONE undo step through HX.commit.
   Keep / Delete / Discard all are one undo step each. A status chip in the top bar shows the running model. In REAPER
   the app answers 403, so the menu entry is hidden. */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});
  const h = (...a) => HX.h(...a);

  const PARTS = [
    { id: 'drums', label: 'Drums', color: '#e05a54', hint: 'tight live kit, punchy kick and snare, steady 8th-note hats' },
    { id: 'bass', label: 'Bass', color: '#56a6cf', hint: 'warm analog bass, syncopated 16th notes, low register' },
    { id: 'guitar', label: 'Guitar', color: '#de9b52', hint: 'clean electric guitar, gentle arpeggios, a little chorus' },
    { id: 'keyboard', label: 'Keyboard', color: '#8578de', hint: 'soft electric piano, sustained chords, mellow' },
    { id: 'synth', label: 'Synth', color: '#4fb3a9', hint: 'bright analog synth lead, simple singable melody' },
    { id: 'strings', label: 'Strings', color: '#c9a35a', hint: 'warm string section, slow sweeping legato lines' },
    { id: 'brass', label: 'Brass', color: '#d6b13f', hint: 'tight brass stabs on the off-beats, big and bright' },
    { id: 'woodwinds', label: 'Woodwinds', color: '#7fbf6a', hint: 'airy flute, light playful runs' },
    { id: 'percussion', label: 'Percussion', color: '#c4693f', hint: 'shaker and congas, loose 16th-note groove' },
    { id: 'fx', label: 'FX', color: '#9aa0a6', hint: 'slow rising sweep and a soft impact' },
    { id: 'vocals', label: 'Vocals', color: '#cf72b2', lyrics: true, hint: 'warm female lead, close and breathy, simple melody' },
    { id: 'backing_vocals', label: 'Backing vocals', color: '#b08ad6', lyrics: true, hint: 'soft stacked harmonies, ooh and aah, wide' },
  ];
  const MAX_SONG_S = 600;
  const JOB_ACTIVE = { queued: 1, running: 1 };
  const NOTE_NAMES = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B'];

  const st = {
    open: false, mode: 'add', bars: null, makeDesc: {}, remixDesc: '', remixLyrics: '', strength: 'close', remixFrom: null, size: null, part: 'bass', desc: {}, lyrics: '', count: 2, ticked: null, redoTrack: null, redoDesc: '',
    models: null, jobs: [], otherActive: 0, error: '', busy: false, allowed: true, probed: false,
    engine: 'ace-step', lyriaKey: null, keyError: '',
  };
  const ENGINE_LS = 'hx.aiArranger.engine';
  try { if (window.localStorage.getItem(ENGINE_LS) === 'lyria-4') st.engine = 'lyria-4'; } catch (e) { /* storage off: ACE-Step */ }
  const isLyria = () => st.engine === 'lyria-4';
  const LYRIA_PRICE = 0.1, LYRIA_MAX_S = 300, LYRIA_MIN_S = 3;
  const money = (x) => '$' + (Math.round((Number(x) || 0) * 100) / 100).toFixed(2);
  const lyriaCost = () => st.count * (st.mode === 'redo' ? 1 : 2) * LYRIA_PRICE;
  const landing = new Set();
  let root = null, ui = null, jobTimer = null, chipTimer = null, chipEl = null;

  const getS = () => HX.S || null;
  const sess = () => (getS() && getS().session) || {};
  const tempo = () => Number(sess().tempo || sess().bpm) || 120;
  const sampleRate = () => Number(sess().sampleRate) || 48000;
  /* the song's own tempo map when the page has one, so a part starts on its bar after a tempo change too */
  const b2s = (b) => (typeof HX.beatsToSec === 'function' ? Number(HX.beatsToSec(Number(b) || 0)) : (Number(b) || 0) * 60 / tempo());
  const s2b = (s) => (typeof HX.secToBeats === 'function' ? Number(HX.secToBeats(Number(s) || 0)) : (Number(s) || 0) * tempo() / 60);
  const clipLenS = (c) => b2s((Number(c.start) || 0) + (Number(c.len) || 0)) - b2s(c.start);
  const meter = () => { const m = sess().meter || sess().sig || [4, 4]; return [Number(m[0]) || 4, Number(m[1]) || 4]; };
  const barBeats = () => { const m = meter(); return Math.max(1, m[0] * 4 / m[1]); };
  const fmtT = (s) => { s = Math.max(0, Math.round(Number(s) || 0)); const m = Math.floor(s / 60); return m + ':' + String(s - m * 60).padStart(2, '0'); };
  const partById = (id) => PARTS.find((p) => p.id === id) || PARTS[1];
  const inApp = () => !!(HX.api && HX.api.inApp && typeof HX.api.get === 'function' && typeof HX.api.post === 'function');
  const mcpHas = (name) => !!(HX.mcp && Array.isArray(HX.mcp.tools) && HX.mcp.tools.length && HX.mcp.tools.indexOf(name) >= 0);
  const live = () => !!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function');
  const toast = (m, ms) => { if (typeof HX.toast === 'function') HX.toast(m, ms || 4000); };

  function sessionDir() {
    const p = sess().dir || sess().folder || sess().path || HX.engineSessionPath || '';
    if (!p) return '';
    return /\.[A-Za-z0-9]{2,8}$/.test(String(p).split(/[\\/]/).pop()) ? String(p).replace(/[\\/][^\\/]*$/, '') : String(p);
  }
  const sessionKey = () => sessionDir() || String(sess().name || 'demo');
  const normDir = (d) => String(d || '').replace(/[\\/]+$/, '');
  const mine = (j) => normDir(j && j.params && j.params.session_dir) === normDir(sessionDir());

  /* ── what was already put on the timeline (remembered per session, so a reload never lands a job twice) ── */
  const LS = 'hx.aiArranger.landed.';
  function readLanded() {
    try { return JSON.parse(window.localStorage.getItem(LS + sessionKey()) || '{}') || {}; } catch (e) { return {}; }
  }
  function writeLanded(rec) {
    try { window.localStorage.setItem(LS + sessionKey(), JSON.stringify(rec)); } catch (e) { /* storage full or off: landing still happened */ }
  }
  function setLanded(jobId, entry) { const rec = readLanded(); rec[jobId] = entry; writeLanded(rec); }

  /* ── clips and regions ── */
  /* variants still waiting for Keep or Delete: not something the model should hear, nor a track to redo */
  function pendingVariantIds() {
    const all = readLanded(), out = new Set();
    Object.keys(all).forEach((k) => {
      const r = all[k] || {}, kept = new Set((r.kept || []).map(String));
      (r.tracks || []).forEach((e) => { if (e && e.id != null && !kept.has(String(e.id))) out.add(String(e.id)); });
    });
    return out;
  }
  function audioTracks() {
    const pending = pendingVariantIds();
    return ((sess().tracks) || []).filter((t) => t && t.kind === 'audio' && !t.isBus && !t.isMaster && !t.isReturn && !t.aiJob && !pending.has(String(t.id)));
  }
  /* The page does not know a recorded or imported clip's file: the engine does (region_get_info: sourceFiles, one mono
     file per channel for an imported stereo file, and sourceStartSamples for a front trim). Read once per clip and edit. */
  const srcInfo = new Map();
  let resolving = null;
  const infoKey = (c) => [c.id, c.pos, c.lenS, c.offS].join('|');
  function clipInfo(c) { return c && c.real ? srcInfo.get(infoKey(c)) || null : null; }
  function clipFiles(c) {
    const i = clipInfo(c);
    if (i && i.paths.length) return i.paths;
    const p = String((c && (c.path || c.sourcePath)) || '').trim();
    return p && /[\\/]/.test(p) ? [p] : [];
  }
  function clipPath(c) { return clipFiles(c)[0] || ''; }
  function clipOffsetS(c) {
    const i = clipInfo(c);
    if (i && i.offS != null) return i.offS / sampleRate();
    return c.real ? (Number(c.offS) || 0) / sampleRate() : b2s(Number(c.offs) || 0);
  }
  function clipSource(c) {
    const files = clipFiles(c);
    const out = { path: files[0] || '', position_s: b2s(c.start), source_offset_s: clipOffsetS(c), length_s: clipLenS(c),
      gain_db: Number(c.gainDb) || 0, muted: !!c.muted };
    if (files.length > 1) out.paths = files.slice();
    return out;
  }
  function entryFrom(g) {
    const files = g && Array.isArray(g.sourceFiles) ? g.sourceFiles.filter(Boolean).map(String) : [];
    const off = g ? Number(g.sourceStartSamples) : NaN;
    return { paths: files, offS: Number.isFinite(off) ? off : null };
  }
  function resolveSources() {
    if (resolving || !live()) return resolving || Promise.resolve();
    const need = (c) => c && c.kind === 'audio' && c.real && !srcInfo.has(infoKey(c));
    const todo = audioTracks().filter((t) => (t.clips || []).some(need));
    if (!todo.length) return Promise.resolve();
    if (srcInfo.size > 4000) srcInfo.clear();
    resolving = (async () => {
      for (const t of todo.slice(0, 64)) {                 /* one call a track (track_get_regions), not one a clip */
        let list = [];
        if (mcpHas('track_get_regions')) {
          try { const r = await HX.mcp.call('track_get_regions', { id: String(t.id) }, { quiet: true }); list = (r && (r.regions || r)) || []; } catch (e) { list = []; }
        }
        const by = new Map((Array.isArray(list) ? list : []).map((g) => [String(g.regionId || g.id), g]));
        for (const c of (t.clips || []).filter(need)) {
          let g = by.get(String(c.id)) || null;
          if (!g && mcpHas('region_get_info')) { try { g = await HX.mcp.call('region_get_info', { regionId: String(c.id) }, { quiet: true }); } catch (e) { g = null; } }
          srcInfo.set(infoKey(c), entryFrom(g));             /* a clip the engine cannot describe is left out of what the model hears */
        }
      }
    })().finally(() => { resolving = null; render(); });
    return resolving;
  }
  function loopRange() {
    const l = sess().loop;
    if (l && l.on && Number(l.end) > Number(l.start)) return { start_s: b2s(l.start), end_s: b2s(l.end), loop: true };
    return null;
  }
  function songEndS(tracks) {
    let end = 0;
    tracks.forEach((t) => (t.clips || []).forEach((c) => { if (c.kind === 'audio') end = Math.max(end, b2s(c.start) + clipLenS(c)); }));
    return end;
  }
  function tickedTracks() {
    const all = audioTracks();
    if (!st.ticked) return all;
    return all.filter((t) => st.ticked[t.id] !== false);
  }
  function region(tracks) {
    const lp = loopRange();
    if (lp) return lp;
    const end = Math.min(MAX_SONG_S, songEndS(tracks));
    return { start_s: 0, end_s: end, loop: false };
  }
  function regionText(r) {
    if (r.loop) return 'Loop range ' + fmtT(r.start_s) + '-' + fmtT(r.end_s);
    return isLyria() ? 'Whole song (up to 5 min)' : 'Whole song (up to 10 min)';
  }
  function overlapS(c, r) {
    const a = b2s(c.start), b = a + clipLenS(c);
    return Math.max(0, Math.min(b, r.end_s) - Math.max(a, r.start_s));
  }
  function songKey() {
    const k = HX.getSongKey && HX.getSongKey();
    if (!k || typeof k.root !== 'number' || k.scaleId === 'none' || sess()._keyDefault) return null;
    const minor = /minor|aeolian|dorian|phrygian|locrian/.test(String(k.scaleId || ''));
    return NOTE_NAMES[((k.root % 12) + 12) % 12] + ' ' + (minor ? 'minor' : 'major');
  }

  /* ── Make a part: where it starts and how long it is ── */
  const BARS = [2, 4, 8, 16];
  const barsChoice = () => (st.bars === 'loop' && !loopRange() ? 8 : st.bars || (loopRange() ? 'loop' : 8));
  function makeRegion() {
    const lp = loopRange(), pick = barsChoice();
    if (pick === 'loop') return lp;
    const bb = barBeats();
    const at = lp ? Number(sess().loop.start) : Math.max(0, Math.round((Number(getS() && getS().transport && getS().transport.beat) || 0) / bb) * bb);
    return { start_s: b2s(at), end_s: b2s(at + pick * bb), bars: pick, bar: Math.floor(at / bb + 1e-6) + 1, loop: false };
  }
  /* ── Remix: the selected audio clip, else the ticked tracks ── */
  const STRENGTHS = [
    { id: 'close', label: 'Close', say: 'The same notes and the same beat, in a new sound.' },
    { id: 'free', label: 'Free', say: 'You still know the music, but some notes and hits change.' },
    { id: 'freest', label: 'Freest', say: 'New music in the new style. The key and the tempo stay, the tune does not.' },
  ];
  function selectedClip() {
    let ids = [];
    try { ids = typeof HX.selectedClipIds === 'function' ? HX.selectedClipIds() : []; } catch (e) { ids = []; }
    const ui0 = (getS() && getS().ui) || {};
    if (!ids.length && ui0.clipId) ids = [ui0.clipId];
    const tracks = audioTracks();
    for (const id of ids) {
      for (const t of tracks) {
        const c = (t.clips || []).find((x) => x && x.kind === 'audio' && String(x.id) === String(id));
        if (c) return { clip: c, track: t };
      }
    }
    return null;
  }
  const remixFrom = () => (st.remixFrom === 'mix' || !selectedClip() ? 'mix' : 'clip');
  function maxSeconds() {
    const o = (nativeModel() || {}).offer;
    return (o && Number(o.max_s)) || MAX_SONG_S;
  }
  function tooLong(r) {
    const m = maxSeconds();
    return r.end_s - r.start_s > m + 0.01 ? 'With the memory of this computer the limit is ' + fmtT(m) + ' at a time. Set a shorter loop range.' : '';
  }
  function hearing(r) {
    const out = [];
    tickedTracks().forEach((t) => (t.clips || []).forEach((c) => {
      if (c.kind === 'audio' && clipPath(c) && overlapS(c, r) > 0) out.push(Object.assign(clipSource(c), { track_db: Number(t.faderDb) || 0 }));
    }));
    return out;
  }
  /* The seconds of every beat in and around the range, from the song's own tempo map: a new part is played on these. */
  function beatTimes(r) {
    const first = Math.floor(s2b(Math.max(0, r.start_s - 30))), last = Math.min(first + 4000, Math.ceil(s2b(r.end_s + 30)));
    const times = [];
    for (let b = first; b <= last; b++) times.push(Math.round(b2s(b) * 1e5) / 1e5);
    return { first: first, times: times };
  }
  function musicParams(r) {
    return { bpm: tempo(), key: songKey(), timesignature: String(meter()[0]), bar_beats: barBeats(), start_s: r.start_s, end_s: r.end_s, count: st.count,
      session_dir: sessionDir() || null, seed: null, engine: 'ace-step' };
  }
  function buildMake() {
    const p = partById(st.part), words = (st.makeDesc[p.id] || '').trim(), r = makeRegion();
    if (p.lyrics) return { why: 'For singing, use Add a part: it takes lyrics.' };
    if (!words) return { why: 'Describe the part in a few words.' };
    if (tooLong(r)) return { why: tooLong(r) };
    /* what surrounds the range is sent too: a short part fits better when the model hears more of the song */
    const wide = { start_s: Math.max(0, r.start_s - 24), end_s: r.end_s + 24 };
    return { kind: 'make_part', params: Object.assign(musicParams(r), { part: p.id, caption: words, bars: r.bars || null, beats: beatTimes(r),
      sources: hearing(r).length ? hearing(wide) : [] }), region: r };
  }
  function buildRemix() {
    const words = (st.remixDesc || '').trim();
    const sel = remixFrom() === 'clip' ? selectedClip() : null;
    let r, sources, name;
    if (sel) {
      r = { start_s: b2s(sel.clip.start), end_s: b2s(sel.clip.start) + clipLenS(sel.clip), loop: false };
      if (!clipPath(sel.clip)) return { why: resolving ? 'Reading the clips on your tracks…' : 'The file of that clip was not found.' };
      sources = [Object.assign(clipSource(sel.clip), { muted: false })]; name = sel.clip.name || sel.track.name;
    } else {
      r = region(tickedTracks()); sources = hearing(r); name = 'Mix';
      if (!sources.length) return { why: resolving ? 'Reading the clips on your tracks…' : 'Select an audio clip, or tick at least one track that has audio in this range.' };
    }
    if (!words) return { why: 'Describe the new style in a few words.' };
    if (!(r.end_s - r.start_s > 0.5)) return { why: 'The range is too short.' };
    if (tooLong(r)) return { why: tooLong(r) };
    return { kind: 'remix_clip', params: Object.assign(musicParams(r), { caption: words, strength: st.strength, sources: sources,
      lyrics: (st.remixLyrics || '').trim() || null, track_name: name, src_track_id: sel ? String(sel.track.id) : null }), region: r };
  }

  /* ── what Generate would send (null and a reason when it cannot) ── */
  function buildRequest() {
    if (st.mode === 'make') return buildMake();
    if (st.mode === 'remix') return buildRemix();
    if (st.mode === 'redo') {
      const t = audioTracks().find((x) => x.id === st.redoTrack);
      const lp = loopRange();
      if (!t) return { why: 'Pick the audio track to redo.' };
      if (!lp) return { why: 'Set a loop range around the section you want redone, then press Generate.' };
      const clips = (t.clips || []).filter((c) => c.kind === 'audio' && clipPath(c) && overlapS(c, lp) > 0);
      if (!clips.length) return { why: resolving ? 'Reading the clips on your tracks…' : 'That track has no audio inside the loop range.' };
      clips.sort((a, b) => overlapS(b, lp) - overlapS(a, lp));
      const w = isLyria() ? lyriaLenWhy(lp) : '';
      if (w) return { why: w };
      return { kind: 'redo_section', params: { caption: (st.redoDesc || '').trim() || t.name, count: st.count,
        start_s: lp.start_s, end_s: lp.end_s, source: clipSource(clips[0]), track_name: t.name,
        session_dir: sessionDir() || null, seed: null, engine: st.engine }, srcTrackId: t.id, region: lp };
    }
    const tracks = tickedTracks();
    const r = region(tracks);
    const sources = [];
    tracks.forEach((t) => (t.clips || []).forEach((c) => {
      if (c.kind === 'audio' && clipPath(c) && overlapS(c, r) > 0) sources.push(Object.assign(clipSource(c), { track_db: Number(t.faderDb) || 0 }));
    }));
    if (!sources.length && resolving) return { why: 'Reading the clips on your tracks…' };
    if (!sources.length) return { why: 'Tick at least one audio track that has audio in this range, so the model has something to listen to.' };
    const lw = isLyria() ? lyriaLenWhy(r) : '';
    if (lw) return { why: lw };
    if (!(r.end_s - r.start_s > 0.5)) return { why: 'The range is too short.' };
    const p = partById(st.part);
    return { kind: 'add_part', params: { part: p.id, caption: (st.desc[p.id] || '').trim() || p.label.toLowerCase(),
      lyrics: p.lyrics ? ((st.lyrics || '').trim() || null) : null, count: st.count, bpm: tempo(), key: songKey(),
      timesignature: String(meter()[0]), bar_beats: barBeats(), beats: beatTimes(r), start_s: r.start_s, end_s: r.end_s, sources, session_dir: sessionDir() || null, seed: null, engine: st.engine }, region: r };
  }
  function lyriaLenWhy(r) {
    const d = r.end_s - r.start_s;
    if (d > LYRIA_MAX_S) return 'Lyria 4 can work on up to 5 minutes at a time. Set a loop range of 5 minutes or less.';
    if (d < LYRIA_MIN_S) return 'Lyria 4 needs at least 3 seconds of audio.';
    return '';
  }

  /* ── the tracks the variants live on: one reversible step for adding or removing a set of them ── */
  function hash(str) { let x = 2166136261; for (let i = 0; i < str.length; i++) { x ^= str.charCodeAt(i); x = Math.imul(x, 16777619); } return x >>> 0; }
  const recEntry = (t) => ({ id: t.id, name: t.name, path: t.aiPath, pos: t.aiPosS, color: t.color });
  /* the engine gives a re-made track a new id (landing, or undoing a Keep / Discard): the panel's record follows it */
  function remapLanded(jobId, prev, id) {
    if (!jobId || !prev || !id || prev === id) return;
    const all = readLanded(), rec = all[jobId];
    if (!rec || !Array.isArray(rec.tracks)) return;
    let hit = false;
    rec.tracks.forEach((e) => { if (e && String(e.id) === String(prev)) { e.id = id; hit = true; } });
    if (hit) writeLanded(all);
  }
  function trackSpec(job, v, i, ctx) {
    const lenBeats = Math.max(0.5, s2b((Number(v.position_s) || 0) + (Number(ctx.lenS) || 1)) - s2b(Number(v.position_s) || 0));
    const n = Math.max(16, Math.min(24000, Math.ceil(lenBeats * (Number(HX.PEAK_RES) || 48))));
    const peaks = new Float32Array(n); peaks.fill(0.12);
    const part = job.params && job.params.part ? partById(job.params.part) : null;
    const color = v.color || (part && part.color) || '#56b986';
    const id = 'ai-' + job.id + '-' + (i + 1);
    return {
      id: id, name: v.name || ((part ? part.label : 'AI part') + ' (AI ' + (i + 1) + ')'), color: color, kind: 'audio',
      isBus: false, real: false, aiJob: job.id, aiPath: v.path, aiPosS: Number(v.position_s) || 0,
      clips: [{ id: 'c-' + id, name: v.name || id, kind: 'audio', start: s2b(Number(v.position_s) || 0), len: lenBeats, color: color,
        fadeIn: 0, fadeOut: 0, gainDb: 0, muted: false, real: false, seed: hash(id), peaks: peaks, pres: Number(HX.PEAK_RES) || 48,
        source: String(v.path || '').split(/[\\/]/).pop(), path: v.path }],
      devices: [], sends: [], faderDb: 0, pan: 0, mute: false, solo: false, arm: false, height: 64,
      meter: { l: -100, r: -100, pk: -100, pkT: 0, clip: false },
    };
  }
  function extractId(res) {
    if (!res || typeof res !== 'object') return null;
    const made = (res.created && res.created.routes && res.created.routes[0]) || (res.created && res.created.route) || res.route || res.track || null;
    const id = res.id || res.trackId || res.track_id || res.routeId || res.route_id || (Array.isArray(res.ids) && res.ids[0]) ||
      (made && (made.id || made.routeId || made.route_id)) || null;
    return id != null ? String(id) : null;
  }
  async function placeUnder(srcId, ids) {
    if (!srcId || !mcpHas('track_reorder')) return;
    const order = ((sess().tracks) || []).map((t) => String(t.id));
    const si = order.indexOf(String(srcId));
    if (si < 0) return;
    const rest = order.filter((id) => ids.indexOf(id) < 0);
    const at = rest.indexOf(String(srcId)) + 1;
    const next = rest.slice(0, at).concat(ids.filter((id) => order.indexOf(id) >= 0), rest.slice(at));
    /* always sent: the page already shows them under the source (apply put them there), the engine does not yet */
    try { await HX.mcp.call('track_reorder', { order: next }); } catch (e) { /* the variants stay at the end */ }
  }
  /* What the engine wrote down in its own undo list while variants were put in (each file is a step), last one last. A
     track that goes leaves its steps there, and every edit made before it could not be undone any more: they go with it. */
  const adds = [];
  async function takeSteps(ids) {
    const J = HX.engineJob, there = (id) => !ids.includes(id) && !!liveTrack(id);
    while (J && adds.length && !adds[adds.length - 1].ids.some(there)) {
      const a = adds.pop();
      try { await J.backTo(a.base, a.end); } catch (e) { if (HX.log) HX.log('err', 'undo of the AI variants · ' + (e && e.message ? e.message : e)); }
    }
  }
  HX.opHandlers = HX.opHandlers || {};
  HX.opHandlers.aiArrangerTracks = {
    storeOwned: true,
    get: function (op) { return op.before; },
    apply: function (op, v) {
      const S = getS();
      if (!S || !S.session || !Array.isArray(S.session.tracks)) return;
      const tracks = S.session.tracks;
      if (Array.isArray(v) && v.length) {
        let at = tracks.length;
        if (op.srcTrackId) { const i = tracks.findIndex((t) => t && t.id === op.srcTrackId); if (i >= 0) at = i + 1; }
        const add = v.filter((tr) => tr && !tracks.some((x) => x === tr || (x && x.id === tr.id)));
        if (add.length) tracks.splice.apply(tracks, [at, 0].concat(add));
      } else {
        const ids = new Set((op.tracks || []).map((t) => t && t.id));
        for (let i = tracks.length - 1; i >= 0; i--) if ((op.tracks || []).indexOf(tracks[i]) >= 0 || (tracks[i] && ids.has(tracks[i].id))) tracks.splice(i, 1);
      }
      if (HX.arrange) HX.arrange.dirty = true;
      if (typeof HX.emit === 'function') HX.emit('session-light');
    },
    send: async function (op, v) {
      const specs = (Array.isArray(v) && v.length) ? v : (op.tracks || []);
      if (!live()) {
        if (typeof HX.log === 'function') HX.log('mock', (Array.isArray(v) && v.length ? 'ai_arranger_add ' : 'ai_arranger_remove ') + JSON.stringify(specs.map((t) => ({ id: t.id, name: t.name }))));
        return;
      }
      if (Array.isArray(v) && v.length) {
        const made = [], depth = async () => (HX.engineJob ? HX.engineJob.depth().catch(() => null) : null), base = await depth();
        for (let i = 0; i < v.length; i++) {
          const tr = v[i], prev = tr.id;
          const add = await HX.mcp.call('tracks_add', { type: 'audio', count: 1, name: tr.name });
          const id = extractId(add);
          if (id) {
            tr.id = id; tr.real = true; made.push(id);
            remapLanded(tr.aiJob, prev, id);
            const S = getS();
            /* the other entries of the undo list about this track mean the new one from now on */
            if (S) (S.history || []).concat(S.future || []).forEach((e) => (e.ops || []).forEach((o) => {
              if (o.param === 'aiArrangerTracks') (o.tracks || []).forEach((t) => { if (t && t !== tr && t.id === prev) t.id = id; });
            }));
            if (S && S.ui && S.ui.trackId === prev) S.ui.trackId = id;
            if (mcpHas('track_rename')) { try { await HX.mcp.call('track_rename', { id: id, newName: tr.name }); } catch (e) { /* the name is cosmetic */ } }
            if (tr.color && mcpHas('track_set_color')) { try { await HX.mcp.call('track_set_color', { track_id: id, color: tr.color }); } catch (e) { /* so is the colour */ } }
          }
          if (tr.aiPath) {
            const args = id ? { paths: [tr.aiPath], mode: 'to_track', track_id: id, position_samples: Math.round(tr.aiPosS * sampleRate()) }
              : { paths: [tr.aiPath], mode: 'new_tracks', position_samples: Math.round(tr.aiPosS * sampleRate()) };
            const M = HX.mcp;
            M._importing = (M._importing || 0) + 1;
            try { await M.call('session_import_audio', args, { timeoutMs: 600000 }); } finally { M._importing = Math.max(0, (M._importing || 1) - 1); }
            if (id && HX.songParts) await HX.songParts.nameClips(M, id, tr.name);   // the engine calls the file's second clip "name.1"
          }
        }
        const end = await depth();
        if (base != null && end != null) adds.push({ base: base, end: end, ids: made });
        await placeUnder(op.srcTrackId, made);             /* before the reload, so the reload shows them in place */
        if (typeof HX.reloadKeepingHistory === 'function') { try { await HX.reloadKeepingHistory(); } catch (e) { /* the next reload shows them */ } }
        render();
      } else {
        await takeSteps(specs.filter((t) => t && t.id).map((t) => String(t.id)));
        for (let i = specs.length - 1; i >= 0; i--) {
          if (specs[i] && specs[i].id && specs[i].real !== false && (!HX.mcp.tools || !HX.mcp.tools.length || mcpHas('track_remove'))) {
            await HX.mcp.call('track_remove', { track_id: specs[i].id, confirm: true });
          }
        }
        if (typeof HX.reloadKeepingHistory === 'function') { try { await HX.reloadKeepingHistory(); } catch (e) { /* as above */ } }
        render();
      }
    },
  };

  /* Keep on a redone section mutes the original only inside the range: its clip is split at the range edges and the
     middle piece muted. These are the engine's own steps (op.engineSteps), so one undo puts the clip back whole. */
  function pieceAt(r, at, right) {
    const list = (r && r.createdRegions) || [];
    const g = list.find((x) => Math.abs(Number(right ? x.startSample : x.endSample) - at) <= 1);
    return g ? String(g.regionId || g.id) : null;
  }
  HX.opHandlers.aiMuteRange = {
    undo: 'mute region',
    get: function () { return false; },
    apply: function () { if (HX.arrange) HX.arrange.dirty = true; },
    tracks: function (op) { return [op.trackId]; },
    send: async function (op, v) {
      if (!v || !live()) return null;
      op.engineSteps = []; op.mutedIds = [];
      const sr = sampleRate(), a = Math.round(op.start_s * sr), b = Math.round(op.end_s * sr);
      const step = async (tool, args, name) => { const r = await HX.mcp.call(tool, args); op.engineSteps.push(name); return r; };
      for (const id of op.clipIds || []) {
        let mid = String(id);
        const info = await HX.mcp.call('region_get_info', { regionId: mid }, { quiet: true });
        const s0 = Number(info && info.startSample), s1 = Number(info && info.endSample);
        if (!(s1 > a && s0 < b)) continue;
        if (s0 < a - 1) { mid = pieceAt(await step('region_split', { regionId: mid, sample: a }, 'split region'), a, true); if (!mid) break; }
        if (s1 > b + 1) { mid = pieceAt(await step('region_split', { regionId: mid, sample: b }, 'split region'), b, false); if (!mid) break; }
        await step('region_mute', { region_id: mid, muted: true }, 'mute region');
        op.mutedIds.push(mid);
      }
      return null;
    },
  };

  async function commit(label, ops) {
    if (typeof HX.commit === 'function') return HX.commit(label, ops);
    for (const o of ops) { const hd = HX.opHandlers[o.param]; if (hd && hd.apply) hd.apply(o, o.after); }
    return undefined;
  }

  /* ── landing a finished job: once per job, one undo step ── */
  async function landJob(job) {
    const res = job && job.result;
    if (!job || job.state !== 'done' || !res || !Array.isArray(res.variants) || !res.variants.length) return false;
    if (landing.has(job.id) || readLanded()[job.id]) return false;
    landing.add(job.id);
    try {
      const p = job.params || {};
      const lenS = Math.max(0.5, (Number(p.end_s) || 0) - (Number(p.start_s) || 0)) || 1;
      const specs = res.variants.map((v, i) => trackSpec(job, v, i, { lenS: lenS }));
      const src = job.kind === 'redo_section' ? audioTracks().find((t) => t.name === p.track_name)
        : (job.kind === 'remix_clip' && p.src_track_id ? liveTrack(p.src_track_id) : null);
      const rec = { tracks: specs.map(recEntry), srcTrackId: src ? src.id : null, muted: [], t: Date.now() };
      setLanded(job.id, rec);                              /* remembered before the commit: a second poll can never add them again */
      const op = { trackId: src ? src.id : '', param: 'aiArrangerTracks', key: 'ai:' + job.id, srcTrackId: src ? src.id : null,
        before: null, after: specs, tracks: specs };
      try {
        await commit('AI Arranger: ' + (job.kind === 'redo_section' ? 'redo ' + (p.track_name || 'section') : job.kind === 'remix_clip' ? 'remix ' + (p.track_name || 'clip') : partById(p.part).label) +
          ' (' + specs.length + (specs.length === 1 ? ' variant)' : ' variants)'), [op]);
      } catch (e) {
        const r2 = readLanded(); delete r2[job.id]; writeLanded(r2);
        throw e;
      }
      const now = readLanded()[job.id] || rec;           /* send() already moved the record onto the engine's ids */
      now.tracks = specs.map(recEntry);
      rec.tracks = now.tracks;
      setLanded(job.id, now);
      toast('Added ' + specs.length + (specs.length === 1 ? ' variant' : ' variants') + '. Press Play solo to hear each one.', 4500);
      render();
      return true;
    } catch (e) {
      st.error = (e && e.message) || 'Could not add the variants to the session';
      toast(st.error, 6000);
      return false;
    } finally { landing.delete(job.id); }
  }

  /* ── per-variant actions ── */
  function liveTrack(id) {
    if (typeof HX.track === 'function') { const t = HX.track(id); if (t) return t; }
    return ((sess().tracks) || []).find((t) => t && String(t.id) === String(id)) || null;
  }
  function variantTracks(jobId) {
    const rec = readLanded()[jobId];
    if (!rec) return [];
    return (rec.tracks || []).map((v) => ({ v: v, t: liveTrack(v.id) })).filter((x) => x.t);
  }
  function sourceClipsInRange(job, rec) {
    const p = job.params || {};
    const t = rec && rec.srcTrackId ? liveTrack(rec.srcTrackId) : null;
    if (!t) return [];
    const r = { start_s: Number(p.start_s) || 0, end_s: Number(p.end_s) || 0 };
    return (t.clips || []).filter((c) => c.kind === 'audio' && overlapS(c, r) > 0);
  }
  async function removeTracks(label, jobId, list, extraOps) {
    if (!list.length && !(extraOps && extraOps.length)) return;
    /* what undo puts back: the engine's track objects no longer know their file, so each copy carries it again */
    const rec = readLanded()[jobId] || {};
    const job = (st.jobs || []).find((j) => j && j.id === jobId);
    const vars = (job && job.result && job.result.variants) || [];
    list = list.map((t) => {
      const e = (rec.tracks || []).find((x) => x && String(x.id) === String(t.id)) || {};
      const v = vars.find((x) => x && x.path === e.path) || {};
      const pos = e.pos != null ? Number(e.pos) : Number(v.position_s) || 0;
      return Object.assign({}, t, { aiJob: jobId, aiPath: e.path || t.aiPath || v.path, aiPosS: pos, color: t.color || e.color });
    });
    const ops = [];
    const srcId = rec.srcTrackId && liveTrack(rec.srcTrackId) ? rec.srcTrackId : null;   /* undo puts a redo take back under its source */
    if (list.length) ops.push({ trackId: list[0].id, param: 'aiArrangerTracks', key: 'rm:' + jobId + ':' + list.map((t) => t.id).join(','), before: list, after: null, tracks: list, srcTrackId: srcId });
    await commit(label, ops.concat(extraOps || []));
    render();
  }
  async function keepVariant(job, trackId) {
    const rec = readLanded()[job.id];
    const all = variantTracks(job.id);
    const others = all.filter((x) => String(x.t.id) !== String(trackId)).map((x) => x.t);
    const extra = [];
    let noteMute = [];
    if (job.kind === 'redo_section') {
      const p = job.params || {};
      const src = rec && rec.srcTrackId ? liveTrack(rec.srcTrackId) : null;
      const clips = sourceClipsInRange(job, rec).filter((c) => !c.muted);
      const engine = live() && mcpHas('region_split') && mcpHas('region_mute');
      if (src && clips.length && typeof HX.commit === 'function') {
        if (engine) {
          extra.push({ trackId: src.id, param: 'aiMuteRange', key: 'mr:' + job.id, start_s: Number(p.start_s) || 0, end_s: Number(p.end_s) || 0,
            clipIds: clips.map((c) => String(c.id)), before: false, after: true });
        } else if (!live()) {
          clips.forEach((c) => { extra.push({ trackId: src.id, param: 'regionMute', key: c.id, before: false, after: true }); noteMute.push(c.id); });
        }
      }
    }
    const kept = all.find((x) => String(x.t.id) === String(trackId));
    await removeTracks('Keep ' + (kept ? kept.t.name : 'variant'), job.id, others, extra);
    const mr = extra.find((o) => o.param === 'aiMuteRange');
    if (mr) noteMute = (mr.mutedIds || []).slice();
    const now = readLanded()[job.id];
    if (now) { now.kept = [String(trackId)]; if (noteMute.length) now.muted = (now.muted || []).concat(noteMute); setLanded(job.id, now); }
    if (job.kind === 'redo_section' && !noteMute.length) toast('Mute the original part yourself.', 4500);
    else if (job.kind === 'redo_section') toast('Kept. The original part is muted in that range, not deleted.', 4500);
    render();
  }
  async function deleteVariant(job, trackId) {
    const x = variantTracks(job.id).find((y) => String(y.t.id) === String(trackId));
    if (x) await removeTracks('Delete ' + x.t.name, job.id, [x.t], null);
  }
  async function discardAll(job) {
    const rec = readLanded()[job.id];
    const list = variantTracks(job.id).map((x) => x.t);
    const src = rec && rec.srcTrackId ? liveTrack(rec.srcTrackId) : null;
    const extra = [];
    if (src) (src.clips || []).forEach((c) => { if (c.muted && rec.muted && rec.muted.indexOf(c.id) >= 0) extra.push({ trackId: src.id, param: 'regionMute', key: c.id, before: true, after: false }); });
    await removeTracks('Discard AI variants', job.id, list, extra);
    const now = readLanded()[job.id];
    if (now) { now.muted = []; now.kept = []; setLanded(job.id, now); }
  }
  async function playSolo(job, trackId) {
    const ops = [];
    ((sess().tracks) || []).forEach((t) => {
      if (!t) return;
      const want = String(t.id) === String(trackId) ? !t.solo : false;
      if (!!t.solo !== want) ops.push({ trackId: t.id, param: 'solo', before: !!t.solo, after: want });
    });
    if (ops.length) await commit('Solo AI variant', ops);
    render();
  }

  /* ── talking to the app ── */
  async function loadModels() {
    try { st.models = await HX.api.get('/api/daw/ai/models'); st.allowed = true; }
    catch (e) { if (e && e.status === 403) { st.allowed = false; hideEntry(); } else st.error = (e && e.message) || st.error; }
    updateChip();
  }
  async function loadJobs() {
    try {
      const r = await HX.api.get('/api/daw/ai/jobs');
      const all = ((r && r.jobs) || []).slice().sort((a, b) => (Number(b.created_at || b.submitted_at || 0) - Number(a.created_at || a.submitted_at || 0)) || 0);
      st.jobs = all.filter(mine);                          /* a job lands in, and is listed for, the song it was made for */
      st.otherActive = all.filter((j) => !mine(j) && JOB_ACTIVE[j.state]).length;
    } catch (e) { if (e && e.status === 403) { st.allowed = false; hideEntry(); } return; }
    for (const j of st.jobs) await landJob(j);
  }
  const anyActive = () => st.jobs.some((j) => JOB_ACTIVE[j.state]) || st.otherActive > 0;
  const installing = () => !!(st.models && (st.models.models || []).some((m) => m.state === 'installing' || m.state === 'starting'));
  function schedule() {
    if (jobTimer) { clearInterval(jobTimer); jobTimer = null; }
    if (st.open && (anyActive() || installing())) {
      jobTimer = setInterval(async () => { await loadJobs(); await loadModels(); render(); if (!anyActive() && !installing()) schedule(); }, 1500);
    }
  }
  async function loadLyriaKey() {
    try { st.lyriaKey = await HX.api.get('/api/daw/ai/lyria/key'); } catch (e) { st.lyriaKey = { set: false, hint: null }; }
  }
  async function setEngine(id) {
    st.engine = id; st.error = ''; st.keyError = '';
    fixMode();
    try { window.localStorage.setItem(ENGINE_LS, id); } catch (e) { /* the choice just is not remembered */ }
    render();
    if (isLyria() && inApp()) { await loadLyriaKey(); render(); }
  }
  async function saveKey(input) {
    const key = String(input.value || '').trim();
    if (!key) { st.keyError = 'Paste your Gemini API key first.'; render(); return; }
    st.keyError = '';
    try {
      await HX.api.post('/api/daw/ai/lyria/key', { key: key });
      input.value = '';
      await loadLyriaKey();
    } catch (e) { input.value = ''; st.keyError = (e && e.body && e.body.error) || (e && e.message) || 'Could not save the key.'; }
    render();
  }
  async function removeKey() {
    try { await HX.api.post('/api/daw/ai/lyria/key/delete', {}); } catch (e) { st.keyError = (e && e.message) || ''; }
    await loadLyriaKey(); render();
  }
  async function refresh() { await loadModels(); if (isLyria()) await loadLyriaKey(); await loadJobs(); render(); schedule(); }

  async function generate() {
    await resolveSources();
    const req = buildRequest();
    if (!req.kind) { st.error = req.why || ''; render(); return; }
    st.busy = true; st.error = ''; render();
    try {
      await HX.api.post('/api/daw/ai/jobs', { kind: req.kind, params: req.params });
      await loadJobs();
    } catch (e) { st.error = (e && (e.message || (e.body && e.body.error))) || 'Could not start the job'; }
    st.busy = false; render(); schedule();
  }
  async function cancelJob(id) {
    try { await HX.api.post('/api/daw/ai/jobs/' + encodeURIComponent(id) + '/cancel', {}); } catch (e) { st.error = (e && e.message) || ''; }
    await loadJobs(); render(); schedule();
  }
  async function installModel(id, size) {
    st.error = '';
    try { await HX.api.post('/api/daw/ai/models/install', size ? { model: id, size: size } : { model: id }); } catch (e) { st.error = (e && e.message) || 'Could not start the install'; }
    await loadModels(); render(); schedule();
  }
  async function modelAction(what, id) {                 /* 'cancel-install' or 'remove' */
    st.error = '';
    try { await HX.api.post('/api/daw/ai/models/' + what, { model: id }); } catch (e) { st.error = (e && e.body && e.body.error) || (e && e.message) || ''; }
    await loadModels(); render(); schedule();
  }
  async function removeModel(m) {
    if (await HX.confirm('Remove the music model from this computer?', 'Your parts and songs stay. You can download it again later.', 'Remove')) await modelAction('remove', m.id);
  }
  async function unload() {
    try { await HX.api.post('/api/daw/ai/models/stop', {}); } catch (e) { st.error = (e && e.message) || ''; }
    await loadModels(); render();
  }

  /* ── the top-bar chip ── */
  function activeModel() {
    const ms = (st.models && st.models.models) || [];
    return ms.find((m) => m.installed && (m.state === 'running' || m.state === 'starting')) || ms.find((m) => m.installed) || null;
  }
  const models = () => (st.models && st.models.models) || [];
  const NATIVE = 'ace-step-native', PYTHON = 'ace-step-1.5';
  const NATIVE_MODES = { make: 1, remix: 1 };
  function nativeModel() { return models().find((m) => m.id === NATIVE) || null; }
  const offered = (what) => { const m = nativeModel(); return !!(m && m.offer && m.offer[what]); };
  const partsOn = () => offered('parts');
  const pythonReady = () => models().some((m) => m.id === PYTHON && m.installed);
  /* What the chosen engine can do. A new part and Redo on this computer need the Python engine, or a native one that
     offers them. */
  function modes() {
    if (isLyria()) return ['add', 'redo'];
    const add = !nativeModel() || pythonReady() || (partsOn() && nativeReady());
    const redo = !nativeModel() || pythonReady() || offered('redo');
    return (add ? ['add'] : []).concat(partsOn() ? ['make'] : [], redo ? ['redo'] : [], ['remix']);
  }
  function fixMode() { const m = modes(); if (m.indexOf(st.mode) < 0) st.mode = !isLyria() ? 'remix' : m[0]; }
  const nativeReady = () => { const m = nativeModel(); return !!(m && m.installed); };
  const gb = (mb) => (Number(mb) >= 1024 ? (Number(mb) / 1024).toFixed(1) + ' GB' : Math.round(Number(mb) || 0) + ' MB');
  /* the chip comes and goes in a full bar: the buttons at its right end move into More when there is no room */
  function refitBar() { if (HX.reflowToolbars) setTimeout(HX.reflowToolbars, 0); }
  function updateChip() {
    if (!chipEl) return;
    const m = activeModel();
    /* a model that is not in memory has nothing to say up there: the bar keeps its room */
    const show = !!(st.allowed && m && m.state !== 'stopped' && m.state !== 'installed');
    const width = chipEl.chip.hidden ? 0 : (chipEl.label.textContent || '').length;
    chipEl.chip.hidden = !show;
    if (!show) { if (width) refitBar(); return; }
    const name = String(m.name || m.id || 'Model').replace(/\s*\(.*\)$/, '').replace(/\s*[\d.]+$/, '');
    const state = m.state === 'running' ? 'running · ' + gb(m.rss_mb) : (m.state === 'error' ? 'needs attention' : m.state);
    chipEl.label.textContent = name + ' · ' + state;
    chipEl.unload.hidden = !(m.state === 'running' || m.state === 'starting');
    if (chipEl.label.textContent.length !== width) refitBar();
    chipEl.chip.setAttribute('data-info', chipEl.label.textContent + '. The AI model that makes the parts. It runs only while you use it and stops by itself after a few idle minutes.' +
      (st.models && st.models.free_ram_mb != null ? ' Free memory: ' + gb(st.models.free_ram_mb) + '.' : ''));
  }
  function chipDelay() {
    const m = activeModel();
    return (m && (m.state === 'running' || m.state === 'starting')) || anyActive() ? 5000 : 30000;
  }
  function chipLoop() {
    if (chipTimer) clearTimeout(chipTimer);
    chipTimer = setTimeout(async () => {
      if (st.allowed && inApp()) { await loadModels(); chipLoop(); }
    }, chipDelay());
  }
  function hideEntry() {
    const b = document.getElementById && document.getElementById('btnToolAiArranger');
    if (b) b.hidden = true;
  }

  /* ── drawing ── */
  function progressPct(j) { let p = Number(j.progress) || 0; if (p > 1) p /= 100; return Math.max(0, Math.min(100, Math.round(p * 100))); }
  const STATE_TEXT = { queued: 'Waiting', running: 'Working', done: 'Done', failed: 'Failed', cancelled: 'Cancelled' };
  function jobTitle(j) {
    const p = j.params || {};
    if (j.kind === 'redo_section') return 'Redo: ' + (p.track_name || 'a section');
    if (j.kind === 'remix_clip') return 'Remix: ' + (p.track_name || 'a clip');
    return partById(p.part).label + ' part';
  }
  function droppedNote(res) {
    const d = (res && res.dropped) || [];
    if (!d.length) return '';
    const WHY = { noise: 'mostly noise', copy: 'too much like a copy of your mix', silent: 'silent', broken: 'broken sound', key: 'out of key',
      instrument: 'mostly another instrument', beat: 'off the beat', gap: 'silent for part of it' };
    const why = Object.keys(WHY).filter((k) => d.some((x) => x.reason === k)).map((k) => WHY[k]);
    const some = (Number(res.wanted) || 0) - (res.variants || []).length;
    if (Number(res.wanted) && some <= 0) {
      return d.length + (d.length === 1 ? ' try was ' : ' tries were ') + (why.join(', ') || 'not usable') + ' and ' + (d.length === 1 ? 'was' : 'were') + ' made again.';
    }
    return (some > 0 ? 'Only ' + (res.variants || []).length + ' of ' + res.wanted + ' passed the check. ' : '') +
      d.length + (d.length === 1 ? ' variant was dropped: ' : ' variants were dropped: ') + 'it was ' + (why.join(', ') || 'not usable') + '.';
  }

  const gbytes = (b) => ((Number(b) || 0) / 1e9).toFixed(1) + ' GB';
  function pythonCard(m, free) {
    const isInstalling = m.state === 'installing';
    const tail = Array.isArray(m.install_log_tail) ? m.install_log_tail.join('\n') : String(m.install_log_tail || '');
    return h('div.aia-card', { 'data-role': 'python-card' },
      h('div.aia-card-h', { text: nativeModel() ? 'The Python version' : 'Install the AI model' }),
      h('p', { text: nativeModel() ? 'The same model with its makers\u2019 own Python programs, for people who already work with those. Add a part and Redo a section work with it.'
        : 'ACE-Step 1.5, a free open-source music model that runs on this computer.' }),
      h('p.aia-dim', { text: 'It needs about 20 GB of disk space' + (free != null ? ' (you have ' + free.toFixed(0) + ' GB free).' : '.') + ' Nothing leaves your computer.' }),
      m.error ? h('p.aia-warn', { text: m.error }) : null,
      isInstalling ? h('pre.aia-log', { 'data-role': 'install-log', text: tail || 'Starting…' })
        : h('button.btn' + (nativeModel() ? '' : '.primary'), { type: 'button', 'data-act': nativeModel() ? 'install-python' : 'install', onclick: () => installModel(m.id || PYTHON) }, 'Install'));
  }
  function licenceBlock(o) {
    const pre = h('pre.aia-log', { 'data-role': 'licence-text', hidden: true });
    return h('div.aia-field', { 'data-role': 'licences' }, h('span.aia-lab', { text: 'Licences' }),
      (o.licences || []).map((l) => h('p.aia-dim', null, h('a', { href: l.url, target: '_blank', rel: 'noopener' }, l.what), ': ' + l.licence + ', by ' + l.owner)),
      h('button.btn.sm', { type: 'button', 'data-act': 'licence-text', onclick: async () => {
        if (!pre.hidden) { pre.hidden = true; return; }
        try { const r = await HX.api.get('/api/daw/ai/models/licences'); pre.textContent = r.text || ''; } catch (e) { pre.textContent = (e && e.message) || ''; }
        pre.hidden = false;
      } }, 'Show the full texts'), pre);
  }
  function nativeCard(m, free) {
    const o = m.offer || {}, d = m.download || {}, sizes = o.sizes || [];
    const head = h('div.aia-card-h', { text: 'Download the music model' });
    if (m.state === 'installing') {
      const pct = d.total ? Math.min(100, Math.floor(100 * d.done / d.total)) : 0;
      const log = m.install_log_tail || [];
      return h('div.aia-card', { 'data-role': 'native-card' }, h('div.aia-card-h', { text: 'Downloading the music model' }),
        h('div.aia-bar', { role: 'progressbar', 'aria-valuenow': String(pct), 'aria-valuemin': '0', 'aria-valuemax': '100' }, h('i', { style: { width: pct + '%' } })),
        h('p.aia-dim', { 'data-role': 'dl-progress', text: gbytes(d.done) + ' of ' + gbytes(d.total) + ' · ' + pct + '%' }),
        log.length ? h('p.aia-dim', { text: log[log.length - 1] }) : null,
        h('button.btn.sm', { type: 'button', 'data-act': 'dl-cancel', onclick: () => modelAction('cancel-install', m.id) }, 'Stop'),
        h('p.aia-dim', { text: 'If you stop, the next download continues from here.' }));
    }
    if (!o.supported) return h('div.aia-card', { 'data-role': 'native-card' }, head, h('p.aia-warn', { 'data-role': 'too-small', text: o.why || 'This computer cannot run the music model.' }));
    if (!o.program) return h('div.aia-card', { 'data-role': 'native-card' }, head, h('p.aia-warn', { 'data-role': 'no-program', text: o.program_help || '' }));
    const pick = sizes.find((x) => x.id === st.size) || sizes.find((x) => x.recommended) || sizes[0] || { bytes: 0, left: 0 };
    const begun = pick.left > 0 && pick.left < pick.bytes;
    return h('div.aia-card', { 'data-role': 'native-card' }, head,
      h('p', { text: 'ACE-Step 1.5 ' + (partsOn() ? 'makes parts and remixes' : 'plays your music again in another style,') + ' on this computer. It needs the internet for this download only; your music is not sent anywhere.' }),
      sizes.length > 1 ? h('div.aia-row', { role: 'group', 'aria-label': 'Download size' }, sizes.map((x) => h('button.aia-chip' + (x.id === pick.id ? '.on' : ''),
        { type: 'button', 'data-act': 'size-' + x.id, onclick: () => { st.size = x.id; render(); } }, x.label + ' · ' + gbytes(x.bytes)))) : null,
      h('p.aia-dim', { 'data-role': 'size', text: gbytes(pick.bytes) + ' in 3 files from ' + (o.from || 'huggingface.co') + (free != null ? '. You have ' + free.toFixed(0) + ' GB free.' : '.') }),
      licenceBlock(o),
      m.error ? h('p.aia-warn', { 'data-role': 'dl-error', text: m.error }) : null,
      h('div.aia-row', null,
        h('button.btn.primary', { type: 'button', 'data-act': 'install', onclick: () => installModel(m.id, pick.id) },
          begun ? 'Continue (' + gbytes(pick.left) + ' left)' : 'Download ' + gbytes(pick.bytes)),
        begun ? h('button.btn.sm', { type: 'button', 'data-act': 'dl-discard', onclick: () => modelAction('remove', m.id) }, 'Delete what has arrived') : null));
  }
  function installedLine(m) {
    const o = m.offer || {};
    const s = (o.sizes || []).find((x) => x.id === o.set), better = (o.sizes || []).find((x) => x.recommended && x.id !== o.set && x.left > 0);
    return h('div.aia-row', { 'data-role': 'native-installed' },
      h('span.aia-dim', { text: 'Music model: ACE-Step 1.5' + (s ? ', ' + s.label.toLowerCase() + ', ' + gbytes(s.bytes) : '') }),
      better && o.set === 'small' ? h('button.btn.sm', { type: 'button', 'data-act': 'dl-better', onclick: () => installModel(m.id, better.id) }, 'Get full quality (' + gbytes(better.left) + ')') : null,
      h('button.btn.sm', { type: 'button', 'data-act': 'model-remove', onclick: () => removeModel(m) }, 'Remove'));
  }
  /* The native model first; the Python one folded away below it, for who wants that. */
  function renderInstall() {
    ui.install.innerHTML = ''; ui.model.innerHTML = '';
    if (isLyria() || !st.models) { ui.install.hidden = true; return; }
    const free = st.models.free_disk_gb != null ? Number(st.models.free_disk_gb) : null;
    const nat = nativeModel(), py = models().find((x) => x.id === PYTHON) || null;
    const any = models().some((m) => m.installed);
    const cards = [];
    if (nat && nat.state === 'installing') cards.push(nativeCard(nat, free));
    else if (nat && !nat.installed && (!any || NATIVE_MODES[st.mode])) cards.push(nativeCard(nat, free));
    if (nat && nat.installed && nat.state !== 'installing') ui.model.append(installedLine(nat));
    if (nat && nat.installed && nat.offer && !nat.offer.program) cards.push(h('p.aia-warn', { 'data-role': 'no-program', text: nat.offer.program_help || '' }));
    if (py && py.state === 'installing') cards.push(pythonCard(py, free));
    else if (py && !any && !nat) cards.push(pythonCard(py, free));
    else if (py && !any && nat.state !== 'installing') cards.push(h('details.aia-more', { 'data-role': 'python-more', open: st.pyOpen || undefined,
      ontoggle: (e) => { st.pyOpen = !!(e && e.target && e.target.open); } }, h('summary', { text: 'Other ways to install it' }), pythonCard(py, free)));
    ui.install.hidden = !cards.length;
    cards.forEach((c) => ui.install.append(c));
  }

  function renderLyriaKey(f) {
    const k = st.lyriaKey;
    if (k && k.set) {
      f.append(h('div.aia-card', { 'data-role': 'lyria-key-saved' },
        h('p', { text: 'Gemini key saved (' + (k.hint || '') + ')' }),
        h('button.btn.sm', { type: 'button', 'data-act': 'lyria-remove', onclick: removeKey }, 'Remove')));
    } else {
      const input = h('input.aia-text', { type: 'password', 'data-role': 'lyria-key', autocomplete: 'off', placeholder: 'Paste your Gemini API key' });
      f.append(h('div.aia-card', { 'data-role': 'lyria-key-card' },
        h('div.aia-card-h', { text: 'Your Gemini key' }),
        h('p', { text: "Lyria 4 runs on Google's servers and is billed to your Google account: about $0.10 per request. There is no free tier." }),
        h('p.aia-dim', null, 'Get a key at ', h('a', { href: 'https://aistudio.google.com/apikey', target: '_blank', rel: 'noopener' }, 'aistudio.google.com/apikey')),
        input,
        h('button.btn.primary', { type: 'button', 'data-act': 'lyria-save', onclick: () => saveKey(input) }, 'Save'),
        st.keyError ? h('p.aia-warn', { 'data-role': 'key-error', text: st.keyError }) : null));
    }
    f.append(h('p.aia-dim', { text: 'Lyria 4 only accepts instrumental audio. Untick vocal tracks, or make an instrumental first with Tools \u2192 AI Stem Separation.' }));
    f.append(h('p.aia-dim', { text: 'Your audio is sent to Google. Google adds an inaudible SynthID watermark to what it makes.' }));
  }

  function hearList() {
    const tr = audioTracks();
    return tr.length ? tr.map((t) => h('label.aia-check', null,
      h('input', { type: 'checkbox', 'data-role': 'hear', 'data-track': t.id, checked: st.ticked ? st.ticked[t.id] !== false : true,
        onchange: (e) => { st.ticked = st.ticked || {}; st.ticked[t.id] = !!e.target.checked; renderForm(); } }), ' ' + t.name))
      : [h('span.aia-dim', { text: 'No audio tracks yet.' })];
  }
  function renderNativeForm(f, counts) {
    let where;
    if (st.mode === 'make') {
      const usable = PARTS.filter((x) => !x.lyrics);
      if (partById(st.part).lyrics) st.part = 'bass';
      const p = partById(st.part), pick = barsChoice(), lp = loopRange();
      f.append(h('div.aia-chips', { role: 'group', 'aria-label': 'Instrument' }, usable.map((x) =>
        h('button.aia-chip' + (x.id === st.part ? '.on' : ''), { type: 'button', 'data-act': 'part-' + x.id, onclick: () => { st.part = x.id; renderForm(); } }, x.label))));
      f.append(h('label.aia-field', null, h('span.aia-lab', { text: 'Describe the part' }),
        h('textarea.aia-text', { rows: '2', 'data-role': 'desc', placeholder: 'For example: ' + p.hint, text: st.makeDesc[p.id] || '', oninput: (e) => { st.makeDesc[p.id] = e.target.value; } })));
      f.append(h('div.aia-row', { role: 'group', 'aria-label': 'Length' }, h('span.aia-lab', { text: 'Length' }),
        (lp ? ['loop'] : []).concat(BARS).map((n) => h('button.aia-chip' + (n === pick ? '.on' : ''), { type: 'button', 'data-act': 'bars-' + n,
          onclick: () => { st.bars = n; renderForm(); } }, n === 'loop' ? 'Loop range' : n + ' bars'))));
      const r = makeRegion();
      where = r.loop ? regionText(r) : 'Starts at bar ' + r.bar + (lp ? ' (the loop start)' : ' (the playhead)') + ', ' + r.bars + ' bars, ' + (r.end_s - r.start_s).toFixed(1) + ' s';
      f.append(h('div.aia-field', null, h('span.aia-lab', { text: 'It plays along with' }), hearList()));
    } else {
      const sel = selectedClip(), from = remixFrom();
      f.append(h('div.aia-row', { role: 'group', 'aria-label': 'What to remix' }, h('span.aia-lab', { text: 'Remix' }),
        h('button.aia-chip' + (from === 'clip' ? '.on' : ''), { type: 'button', 'data-act': 'from-clip', disabled: !sel || undefined, onclick: () => { st.remixFrom = null; renderForm(); } },
          sel ? 'Clip: ' + (sel.clip.name || sel.track.name) : 'Selected clip'),
        h('button.aia-chip' + (from === 'mix' ? '.on' : ''), { type: 'button', 'data-act': 'from-mix', onclick: () => { st.remixFrom = 'mix'; renderForm(); } }, 'Ticked tracks')));
      f.append(h('label.aia-field', null, h('span.aia-lab', { text: 'Describe the new style' }),
        h('textarea.aia-text', { rows: '2', 'data-role': 'desc', placeholder: 'For example: slow dub reggae, deep bass, tape echo', text: st.remixDesc || '', oninput: (e) => { st.remixDesc = e.target.value; } })));
      f.append(h('div.aia-row', { role: 'group', 'aria-label': 'How close to the original' }, h('span.aia-lab', { text: 'How close to the original' }),
        STRENGTHS.map((x) => h('button.aia-chip' + (x.id === st.strength ? '.on' : ''), { type: 'button', 'data-act': 'strength-' + x.id, onclick: () => { st.strength = x.id; renderForm(); } }, x.label))));
      f.append(h('p.aia-dim', { 'data-role': 'strength-help', text: (STRENGTHS.find((x) => x.id === st.strength) || STRENGTHS[0]).say }));
      f.append(h('label.aia-field', null, h('span.aia-lab', { text: 'Lyrics (only when somebody sings in it)' }),
        h('textarea.aia-text', { rows: '2', 'data-role': 'lyrics', placeholder: 'Leave empty for an instrumental remix', text: st.remixLyrics || '', oninput: (e) => { st.remixLyrics = e.target.value; } })));
      if (from === 'clip') where = 'The whole clip, ' + fmtT(b2s(sel.clip.start)) + '-' + fmtT(b2s(sel.clip.start) + clipLenS(sel.clip));
      else {
        f.append(h('div.aia-field', null, h('span.aia-lab', { text: 'Tracks to remix, as one sound' }), hearList()));
        where = regionText(region(tickedTracks()));
      }
    }
    f.append(counts);
    f.append(h('p.aia-dim', { 'data-role': 'region', text: where }));
    f.append(h('p.aia-dim', { text: 'Every variant is a new file on a new track. Nothing is written over your audio.' }));
    f.append(h('button.btn.primary', { type: 'button', 'data-act': 'generate', disabled: st.busy || !inApp() || undefined, onclick: generate }, st.busy ? 'Starting…' : 'Generate'));
    if (st.error) f.append(h('p.aia-warn', { 'data-role': 'error', text: st.error }));
  }

  function renderForm(engineOnly) {
    const f = ui.form; f.innerHTML = '';
    f.append(h('div.aia-row', { 'data-role': 'engine' }, h('span.aia-lab', { text: 'Engine' }),
      h('button.aia-chip' + (!isLyria() ? '.on' : ''), { type: 'button', 'data-act': 'engine-ace', onclick: () => setEngine('ace-step') }, 'On this computer (free)'),
      h('button.aia-chip' + (isLyria() ? '.on' : ''), { type: 'button', 'data-act': 'engine-lyria', onclick: () => setEngine('lyria-4') }, 'Google Lyria 4 (your key)')));
    if (engineOnly) return;                              /* ACE-Step not installed: only the engine row, next to the install card */
    if (isLyria()) renderLyriaKey(f);
    const can = modes();
    const TABS = [['add', 'Add a part'], ['make', 'Make a part'], ['redo', 'Redo a section'], ['remix', 'Remix']];
    f.append(h('div.aia-tabs', { role: 'tablist' }, TABS.filter((t) => can.indexOf(t[0]) >= 0).map((t) =>
      h('button.aia-tab' + (st.mode === t[0] ? '.on' : ''), { type: 'button', role: 'tab', 'aria-selected': st.mode === t[0] ? 'true' : 'false', 'data-act': 'tab-' + t[0],
        onclick: () => { st.mode = t[0]; st.error = ''; render(); } }, t[1]))));
    f.append(h('p.aia-dim', { 'data-role': 'mode-help', text: { add: 'A new instrument for the loop range or the whole song, made to fit the tracks you tick.',
      make: 'One instrument, as many bars long as you choose, from your own words.', redo: 'One stretch of one track, played again.',
      remix: 'A clip or a mix of tracks, played again in another style.' }[st.mode] }));
    if (can.indexOf('add') < 0) f.append(h('p.aia-dim', { 'data-role': 'no-parts', text: (can.indexOf('redo') < 0 ? 'For a new instrument part, or to redo a section, choose' : 'For a new instrument part, choose') +
      ' Google Lyria 4 above. The model on this computer does not do that yet.' }));
    if (NATIVE_MODES[st.mode] && !nativeReady()) {
      f.append(h('p.aia-dim', { 'data-role': 'needs-native', text: 'This works with the music model above. Download it first.' }));
      if (st.error) f.append(h('p.aia-warn', { 'data-role': 'error', text: st.error }));
      return;
    }
    const least = NATIVE_MODES[st.mode] ? 1 : 2;
    if (st.count < least) st.count = least;
    const counts = h('div.aia-row', null, h('span.aia-lab', { text: 'Variants' }),
      [1, 2, 3, 4].filter((n) => n >= least).map((n) => h('button.aia-chip' + (st.count === n ? '.on' : ''), { type: 'button', 'data-act': 'count-' + n, onclick: () => { st.count = n; renderForm(); } }, String(n))));
    if (NATIVE_MODES[st.mode]) { renderNativeForm(f, counts); return; }
    const reqNow = buildRequest();
    if (st.mode === 'add') {
      const p = partById(st.part);
      f.append(h('div.aia-chips', { role: 'group', 'aria-label': 'Instrument' }, PARTS.map((x) =>
        h('button.aia-chip' + (x.id === st.part ? '.on' : ''), { type: 'button', 'data-act': 'part-' + x.id, onclick: () => { st.part = x.id; renderForm(); } }, x.label))));
      f.append(h('label.aia-field', null, h('span.aia-lab', { text: 'Describe the part' }),
        h('textarea.aia-text', { rows: '2', 'data-role': 'desc', placeholder: 'For example: ' + p.hint, text: st.desc[p.id] || '', oninput: (e) => { st.desc[p.id] = e.target.value; } })));
      if (p.lyrics) {
        f.append(h('label.aia-field', null, h('span.aia-lab', { text: 'Lyrics (optional)' }),
          h('textarea.aia-text', { rows: '3', 'data-role': 'lyrics', placeholder: 'Type the words to sing, or leave empty for a wordless part', text: st.lyrics || '', oninput: (e) => { st.lyrics = e.target.value; } })));
      }
      f.append(h('div.aia-field', null, h('span.aia-lab', { text: 'The model hears' }), hearList()));
    } else {
      const tr = audioTracks();
      if (!st.redoTrack && tr.length) st.redoTrack = tr[0].id;
      const sel = h('select.aia-select', { 'data-role': 'redo-track', onchange: (e) => { st.redoTrack = e.target.value; renderForm(); } },
        tr.map((t) => h('option', { value: t.id, selected: t.id === st.redoTrack }, t.name)));
      f.append(h('label.aia-field', null, h('span.aia-lab', { text: 'Track to redo' }), sel));
      f.append(h('label.aia-field', null, h('span.aia-lab', { text: 'Describe the new version' }),
        h('textarea.aia-text', { rows: '2', 'data-role': 'desc', placeholder: 'For example: same notes, but warmer and a little looser', text: st.redoDesc || '', oninput: (e) => { st.redoDesc = e.target.value; } })));
      if (!loopRange()) f.append(h('p.aia-warn', { 'data-role': 'noloop', text: 'There is no loop range. Set one around the section you want redone, then press Generate.' }));
    }
    f.append(counts);
    const r = st.mode === 'redo' ? loopRange() : region(tickedTracks());
    f.append(h('p.aia-dim', { 'data-role': 'region', text: r && st.mode === 'redo' ? regionText(r) : (st.mode === 'redo' ? 'Needs a loop range' : regionText(r)) }));
    f.append(h('p.aia-dim', { text: 'Every variant is a new file on a new track. Nothing is written over your audio.' }));
    const go = h('button.btn.primary', { type: 'button', 'data-act': 'generate', disabled: st.busy || !inApp() || (isLyria() && !(st.lyriaKey && st.lyriaKey.set)) || undefined, onclick: generate },
      st.busy ? 'Starting…' : (isLyria() ? 'Generate (about ' + money(lyriaCost()) + ')' : 'Generate'));
    f.append(go);
    if (reqNow && reqNow.why && st.mode === 'redo' && loopRange()) f.append(h('p.aia-warn', { text: reqNow.why }));
    else if (reqNow && reqNow.why && isLyria() && /^Lyria 4/.test(reqNow.why)) f.append(h('p.aia-warn', { 'data-role': 'lyria-why', text: reqNow.why }));
    if (st.error) f.append(h('p.aia-warn', { 'data-role': 'error', text: st.error }));
  }

  function renderJobs() {
    const el = ui.jobs; el.innerHTML = '';
    if (st.otherActive) el.append(h('p.aia-dim', { 'data-role': 'other-jobs', text: st.otherActive === 1 ? 'A part for another song is being made first.' : st.otherActive + ' parts for other songs are being made first.' }));
    if (!st.jobs.length) { el.append(h('p.aia-dim', { text: 'Nothing generated yet.' })); return; }
    st.jobs.forEach((j) => {
      const card = h('div.aia-job', { 'data-job': j.id, 'data-state': j.state });
      const active = JOB_ACTIVE[j.state];
      card.append(h('div.aia-job-h', null, h('b', { text: jobTitle(j) }),
        (j.params && j.params.engine === 'lyria-4') ? h('span.aia-tag', { 'data-role': 'engine-tag', text: 'Lyria 4' }) : null, h('span.aia-state', { text: STATE_TEXT[j.state] || j.state })));
      if (active) {
        const pct = progressPct(j);
        card.append(h('div.aia-bar', { role: 'progressbar', 'aria-valuenow': String(pct), 'aria-valuemin': '0', 'aria-valuemax': '100' }, h('i', { style: { width: pct + '%' } })));
        card.append(h('div.aia-dim', { 'data-role': 'progress', text: (j.message || j.label || (j.state === 'queued' ? 'Waiting for its turn' : 'Working')) + ' · ' + pct + '%' }));
        card.append(h('button.btn.sm', { type: 'button', 'data-act': 'cancel', onclick: () => cancelJob(j.id) }, 'Cancel'));
      }
      if (j.state === 'failed') card.append(h('p.aia-warn', { text: j.error || 'The job did not finish.' }));
      if (j.state === 'done') {
        const cost = j.result && j.result.cost_usd;
        if (typeof cost === 'number') {
          const n = Number(j.result.requests) || 0;
          card.append(h('p.aia-dim', { 'data-role': 'cost', text: 'Cost: about ' + money(cost) + (n ? ' (' + n + (n === 1 ? ' request)' : ' requests)') : '') }));
        }
        const note = droppedNote(j.result);
        if (note) card.append(h('p.aia-dim', { 'data-role': 'dropped', text: note }));
        const rec = readLanded()[j.id];
        const vs = variantTracks(j.id);
        /* the one you kept, as long as it is the only one left (Undo brings the others back) */
        const isKept = (id) => j.kind !== 'redo_section' && vs.length === 1 && !!(rec && (rec.kept || []).map(String).includes(String(id)));
        if (!rec) card.append(h('p.aia-dim', { text: 'Adding the variants to your session…' }));
        vs.forEach((x) => {
          const soloOn = !!x.t.solo;
          card.append(h('div.aia-var', { 'data-track': x.t.id }, h('span.aia-var-n', { text: x.t.name }),
            h('button.btn.sm', { type: 'button', 'data-act': 'solo', onclick: () => playSolo(j, x.t.id) }, soloOn ? 'Stop solo' : 'Play solo'),
            isKept(x.t.id) ? h('span.aia-state', { 'data-role': 'kept', text: 'Kept ✓' })
              : h('button.btn.sm.primary', { type: 'button', 'data-act': 'keep', onclick: () => keepVariant(j, x.t.id) }, 'Keep'),
            h('button.btn.sm', { type: 'button', 'data-act': 'delete', onclick: () => deleteVariant(j, x.t.id) }, 'Delete')));
        });
        if (vs.length && !isKept(vs[0].t.id)) card.append(h('button.btn.sm', { type: 'button', 'data-act': 'discard', onclick: () => discardAll(j) }, 'Discard all'));
        if (j.kind === 'redo_section' && vs.length) card.append(h('p.aia-dim', { text: 'Keep mutes the original part in that range. It is never deleted.' }));
      }
      el.append(card);
    });
  }

  function render() {
    if (!ui || !st.open) return;
    ui.demo.hidden = inApp();
    ui.body.hidden = !inApp();
    if (st.models) fixMode();
    renderInstall();
    if (inApp()) resolveSources();
    const noModel = !isLyria() && models().length > 0 && !models().some((x) => x.installed);
    /* the job poll re-renders every 1.5 s: never rebuild the form under someone who is typing in it */
    const ae = typeof document !== 'undefined' ? document.activeElement : null;
    const typing = !!(ae && ui.form.contains && ui.form.contains(ae) && /^(TEXTAREA|INPUT)$/.test(String(ae.tagName || '')));
    if (!typing) renderForm(noModel);
    renderJobs();
  }

  function build() {
    if (root) return;
    ui = {
      demo: h('p.aia-warn', { hidden: true, text: 'The AI Arranger needs HypnoDAW and a connected engine. It is not available in the demo.' }),
      install: h('div.aia-install', { hidden: true }),
      form: h('div.aia-form'),
      jobs: h('div.aia-jobs'),
      model: h('div.aia-model'),
    };
    ui.body = h('div.aia-body', null, ui.install, ui.form, h('div.aia-sub', { text: 'Your parts' }), ui.jobs, ui.model);
    root = h('section.aia-panel#aiaPanel', { role: 'dialog', 'aria-label': 'AI Arranger', hidden: true },
      h('div.aia-head', null, h('span.aia-title', { text: 'AI Arranger' }),
        h('button.btn.sm.aia-x', { type: 'button', 'aria-label': 'Close the AI Arranger', 'data-act': 'close', onclick: close }, '×')),
      ui.demo, ui.body);
    document.body.append(root);
  }

  function onEscape(e) {
    if ((HX.modalOpen && HX.modalOpen()) || (HX.topMenuOpen && HX.topMenuOpen())) return;   // a dialog or a menu closes first
    if (st.open && e && e.key === 'Escape' && !e.defaultPrevented) { e.preventDefault(); close(); }
  }
  let opener = null;
  function open(mode) {
    if (mode === 'add' || mode === 'make' || mode === 'redo' || mode === 'remix') {
      st.mode = mode;
      if (NATIVE_MODES[mode]) st.engine = 'ace-step';
    }
    if (!st.allowed) { toast('The AI Arranger is not available in REAPER.', 3500); return false; }
    build();
    if (HX.closeOtherStudioDrawers) HX.closeOtherStudioDrawers('aiArranger');
    if (!st.open) {
      opener = document.activeElement;
      if (document.addEventListener) document.addEventListener('keydown', onEscape);   // listens only while the panel is open
    }
    st.open = true; root.hidden = false;
    render();
    if (inApp()) refresh();
    return true;
  }
  function close() {
    if (document.removeEventListener) document.removeEventListener('keydown', onEscape);
    const hadFocus = !!(root && root.contains && root.contains(document.activeElement));
    st.open = false;
    if (root) root.hidden = true;
    if (hadFocus && opener && opener.isConnected && opener.focus) opener.focus();
    schedule();
  }
  HX.openAiArranger = open;

  function init() {
    if (typeof document !== 'undefined' && document.getElementById) {
      const chip = document.getElementById('aiChip');
      if (chip) {
        const label = document.getElementById('aiChipLabel'), unloadBtn = document.getElementById('aiChipUnload');
        chipEl = { chip: chip, label: label, unload: unloadBtn };
        if (unloadBtn) unloadBtn.addEventListener('click', unload);
      }
    }
    if (!inApp()) return Promise.resolve();
    return HX.api.get('/api/daw/ai/models').then((m) => { st.models = m; st.probed = true; updateChip(); chipLoop(); },
      (e) => { if (e && e.status === 403) { st.allowed = false; hideEntry(); updateChip(); } });
  }
  HX.aiArranger = { open: open, close: close, init: init, state: st, landJob: landJob, refresh: refresh, buildRequest: buildRequest,
    keepVariant: keepVariant, deleteVariant: deleteVariant, discardAll: discardAll, playSolo: playSolo, PARTS: PARTS };
  if (typeof document !== 'undefined' && document.addEventListener && !window.__HX_AIA_NOAUTO) {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
  }
})();
