/* HypnoMix Studio · Arranger: Arrangement toolbar button + slide-out side panel.
   Scans long takes (audio & MIDI) via POST /api/daw/arranger (or Demo mock results),
   groups loop picks by song part (Intro / Verse / Chorus / Bridge / Outro), auditions
   any pick by loop-playing its window, and sends checked picks into Session rows in
   one undoable step via HX.commit. Not a plug-in. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;

  const PANEL_MIN = 260, PANEL_MAX = 520, PANEL_DEFAULT = 340, MAIN_MIN = 360;
  const PART_ORDER = ['Intro', 'Verse', 'Pre-Chorus', 'Chorus', 'Post-Chorus', 'Bridge', 'Outro'];
  const DEFAULT_BARS = [2, 4, 8];

  const state = {
    open: false,
    scanning: false,
    progress: 0,
    progressText: '',
    selectedTrackIds: new Set(),
    tracksTouched: false,
    bars: new Set(DEFAULT_BARS),
    perTrack: 6,
    rows: 8,
    result: null,
    scanError: null,
    checkedPickIds: new Set(),
    auditionId: null,
    savedLoop: null,
    collapsedParts: new Set(),
    width: PANEL_DEFAULT,
  };

  let auditionStarting = false, scanGen = 0;
  let panel = null, bodyEl = null, footSummary = null, sendBtn = null, scanBtn = null, progWrap = null, progFill = null, progLbl = null;

  /* ── helpers ── */
  /* Quarter-note beats in one bar (the timeline and the take scan both count quarter notes): 4 in 4/4, 3 in 3/4
     and in 6/8, 6 in 12/8. The scan takes whole numbers only, so a bar that is not a whole number of beats
     (7/8 = 3.5) is counted in the shortest run of bars that is (two bars of 7/8 = 7 beats): still on bar lines. */
  function sessionBpb() {
    const m = S.session && S.session.meter;
    if (!(Array.isArray(m) && Number(m[0]) > 0)) return 4;
    const num = Number(m[0]), den = Number(m[1]) > 0 ? Number(m[1]) : 4;
    let q = (num * 4) / den;
    for (let k = 0; k < 4 && Math.abs(q - Math.round(q)) > 1e-9; k++) q *= 2;
    q = Math.round(q);
    return q >= 1 && q <= 16 ? q : (num >= 1 && num <= 16 ? Math.round(num) : 4);
  }

  function candidateTracks() {
    if (!S.session || !Array.isArray(S.session.tracks)) return [];
    return S.session.tracks.filter((t) => t && !t.isMaster && !t.isReturn && !t.isGroup && t.kind !== 'bus');
  }

  function trackSpanBeats(t) {
    const clips = Array.isArray(t && t.clips) ? t.clips : [];
    let maxClip = 0, total = 0;
    for (const c of clips) {
      const len = Number(c && c.len) || 0;
      if (len > maxClip) maxClip = len;
      total += len;
    }
    return { maxClip, total, clipCount: clips.length };
  }

  function isLongTakeTrack(t) {
    const minBeats = 8 * sessionBpb();
    if (Array.isArray(t && t.takes) && t.takes.length > 0) return true;
    const sp = trackSpanBeats(t);
    return sp.maxClip >= minBeats || sp.total >= minBeats;
  }

  function defaultTrackIds() {
    const all = candidateTracks();
    const longs = all.filter(isLongTakeTrack);
    return (longs.length ? longs : all).map((t) => t.id);
  }

  function syncTrackSelection(reset) {
    const valid = new Set(candidateTracks().map((t) => t.id));
    if (reset || !state.tracksTouched) {
      state.selectedTrackIds = new Set(defaultTrackIds());
      state.tracksTouched = false;
      return;
    }
    for (const id of [...state.selectedTrackIds]) {
      if (!valid.has(id)) state.selectedTrackIds.delete(id);
    }
    if (!state.tracksTouched && !state.selectedTrackIds.size && valid.size) {
      state.selectedTrackIds = new Set(defaultTrackIds());
    }
  }

  function partFamily(name) {
    const s = String(name || '').replace(/[_-]+/g, ' ').trim();
    if (/\bpre\s*chorus\b/i.test(s)) return 'Pre-Chorus';
    if (/\bpost\s*chorus\b/i.test(s)) return 'Post-Chorus';
    if (/\b(?:chorus|hook|drop)\b/i.test(s)) return 'Chorus';
    if (/\bverse\b/i.test(s)) return 'Verse';
    if (/\b(?:bridge|break|solo)\b/i.test(s)) return 'Bridge';
    if (/\bintro\b/i.test(s)) return 'Intro';
    if (/\b(?:outro|end)\b/i.test(s)) return 'Outro';
    return 'Section';
  }

  function isRealScan(res) {
    return !!(res && res.source === 'loopset');
  }

  function unrenderedNote(n) {
    return n + ' ' + (n === 1 ? 'loop needs a loop file' : 'loops need loop files') + ' from a real scan: not sent';
  }

  function partOrderIndex(part) {
    const i = PART_ORDER.indexOf(part);
    return i >= 0 ? i : PART_ORDER.length;
  }

  function sceneName(part, rank, bars) {
    const clean = String(part || 'Section').replace(/\bbpm\b/ig, '').trim() || 'Section';
    return clean + ' ' + rank + ' · ' + bars + 'b';
  }

  function hostWidth() {
    const main = HX.$('#main');
    const mw = main && main.getBoundingClientRect ? main.getBoundingClientRect().width : 0;
    if (mw > 0) return mw;
    return (typeof window !== 'undefined' && window.innerWidth) || 1280;
  }

  function clampPanelWidth(w) {
    if (!Number.isFinite(Number(w))) w = PANEL_DEFAULT;      // a saved width that is not a number would size the panel "NaNpx"
    w = Number(w);
    const sc = (HX.getUiScaleValue && HX.getUiScaleValue()) || 1;
    const panelMin = Math.round(PANEL_MIN * Math.min(1.25, Math.max(1, sc)));
    const maxW = Math.max(panelMin, Math.min(PANEL_MAX, hostWidth() - MAIN_MIN));
    return Math.round(HX.clamp(w, panelMin, maxW));
  }

  function applyPanelWidth(w) {
    state.width = clampPanelWidth(w);
    if (panel) panel.style.width = state.width + 'px';
    const main = HX.$('#main');
    if (main && main.style && main.style.setProperty) {
      main.style.setProperty('--arrg-w', state.width + 'px');
    }
  }

  function cloneScenes(scenes) {
    return (scenes || []).map((sc) => ({
      name: sc.name,
      start: sc.start || 0,
      len: sc.len || 16,
      slots: (sc.slots || []).map((sl) => (sl ? Object.assign({}, sl) : null)),
    }));
  }

  function allPicks() {
    if (!state.result || !Array.isArray(state.result.tracks)) return [];
    const out = [];
    for (const t of state.result.tracks) {
      for (const p of (t.picks || [])) out.push(p);
    }
    return out;
  }

  /* ── local Demo / offline mock scan (mirrors POST /api/daw/arranger schema) ──
     Keep in step with `_arranger_stub` in `hypnomix/app/daw.py` until the real take scan replaces both. */
  function mockScan(opts) {
    const o = opts || {};
    const bpb = sessionBpb();
    const tempo = (S.session && S.session.tempo) || 120;
    const bars = (o.bars && o.bars.length ? o.bars : [...state.bars]).map(Number).filter((x) => x > 0).sort((a, b) => a - b);
    const useBars = bars.length ? bars : [2, 4, 8];
    const perTrack = HX.clamp(Number(o.perTrack != null ? o.perTrack : o.per_track != null ? o.per_track : state.perTrack) || 6, 1, 24);
    const rows = HX.clamp(Number(o.rows != null ? o.rows : state.rows) || 8, 1, 32);
    const seed = Number(o.seed) || 1;

    const avail = candidateTracks();
    let wanted;
    if (Array.isArray(o.tracks) && o.tracks.length) {
      const wantSet = new Set(o.tracks.map((x) => String(typeof x === 'object' ? (x.id || x.name) : x).toLowerCase()));
      wanted = avail.filter((t) => wantSet.has(String(t.id).toLowerCase()) || wantSet.has(String(t.name).toLowerCase()));
    } else {
      syncTrackSelection(false);
      wanted = avail.filter((t) => state.selectedTrackIds.has(t.id));
    }
    if (!wanted.length) wanted = avail.slice(0, 4);

    const sections = (S.session && Array.isArray(S.session.sections) && S.session.sections.length)
      ? S.session.sections
      : [
          { name: 'Intro', start: 0, len: 8 * bpb },
          { name: 'Verse 1', start: 8 * bpb, len: 16 * bpb },
          { name: 'Chorus 1', start: 24 * bpb, len: 16 * bpb },
          { name: 'Verse 2', start: 40 * bpb, len: 16 * bpb },
          { name: 'Chorus 2', start: 56 * bpb, len: 16 * bpb },
          { name: 'Bridge', start: 72 * bpb, len: 8 * bpb },
          { name: 'Chorus 3', start: 80 * bpb, len: 16 * bpb },
          { name: 'Outro', start: 96 * bpb, len: 8 * bpb },
        ];
    const prio = { Chorus: 0, 'Post-Chorus': 1, 'Pre-Chorus': 2, Verse: 3, Bridge: 4, Intro: 5, Outro: 6, Section: 7 };
    const rankedSecs = [...sections].sort((a, b) => (prio[partFamily(a.name)] ?? 5) - (prio[partFamily(b.name)] ?? 5) || (a.start - b.start));

    const partsSeen = new Set();
    const tracksOut = wanted.map((t, ti) => {
      const clips = Array.isArray(t.clips) ? t.clips : [];
      const takesCount = (Array.isArray(t.takes) && t.takes.length) || Math.max(1, clips.length);
      const picks = [];
      for (let r = 0; r < perTrack; r++) {
        const sec = rankedSecs[r % rankedSecs.length];
        const part = partFamily(sec.name);
        partsSeen.add(part);
        const secStart = Number(sec.start) || 0;
        const secLen = Math.max(bpb, Number(sec.len) || 8 * bpb);
        const fit = useBars.filter((b) => b * bpb <= secLen);
        const pbars = fit.length ? fit[(r + ti + seed) % fit.length] : useBars[0];
        const lenBeats = pbars * bpb;
        const maxOff = Math.max(0, Math.floor((secLen - lenBeats) / bpb));
        const offBars = maxOff ? ((Math.floor(r / rankedSecs.length) * pbars) % (maxOff + 1)) : 0;
        const startBeat = secStart + offBars * bpb;
        const absBar = Math.round(startBeat / bpb) + 1;
        const hit = clips.find((c) => c.start < startBeat + lenBeats && c.start + c.len > startBeat) || clips[0] || null;
        const hv = ((ti + 1) * 37 + (r + 1) * 17 + seed * 13) % 100;
        const score = Math.round(HX.clamp(0.96 - r * 0.035 - (hv % 7) * 0.004, 0.65, 0.98) * 1000) / 1000;
        picks.push({
          id: t.id + ':' + (r + 1),
          trackId: t.id,
          track: t.name,
          rank: r + 1,
          part,
          bar: absBar,
          abs_bar: absBar,
          startBeat,
          bars: pbars,
          lenBeats,
          take: 1 + ((r + ti) % takesCount),
          score,
          seam: Math.min(0.99, Math.round((score + 0.015) * 1000) / 1000),
          tune_score: Math.max(0.65, Math.round((score - 0.008) * 1000) / 1000),
          timing_score: Math.min(0.99, Math.round((score + 0.005) * 1000) / 1000),
          clipId: hit ? hit.id : null,
          name: sceneName(part, r + 1, pbars),
          file: null,
          flags: [],
        });
      }
      return { id: t.id, name: t.name, kind: t.kind || 'audio', takes: takesCount, picks };
    });

    const scenes = buildSceneRows(tracksOut.flatMap((t) => t.picks), rows);
    return {
      ok: true,
      source: 'demo-mock',
      tempo,
      bpb,
      bars: useBars,
      per_track: perTrack,
      rows,
      parts: [...partsSeen].sort((a, b) => partOrderIndex(a) - partOrderIndex(b) || a.localeCompare(b)),
      tracks: tracksOut,
      scenes: scenes.map((sc, idx) => ({
        index: idx, name: sc.name, part: sc.part, rank: sc.rank, bars: sc.bars, slots: sc.slotPickIds,
      })),
      warnings: [],
    };
  }

  /* ── group checked picks into Session scene rows (one scene per song part/rank, named) ── */
  function buildSceneRows(picks, rowCount) {
    const bpb = sessionBpb();
    const buckets = new Map();
    for (const p of picks || []) {
      const part = p.part || 'Section';
      const rank = Number(p.rank) || 1;
      const key = part + '::' + rank;
      let b = buckets.get(key);
      if (!b) {
        b = { part, rank, bars: Number(p.bars) || 4, start: Number(p.startBeat) || 0, byTrack: new Map(), slotPickIds: {} };
        buckets.set(key, b);
      }
      if (!b.byTrack.has(p.trackId)) {
        b.byTrack.set(p.trackId, p);
        b.slotPickIds[p.trackId] = p.id;
      }
    }
    const ordered = [...buckets.values()].sort((a, b) => partOrderIndex(a.part) - partOrderIndex(b.part) || a.part.localeCompare(b.part) || a.rank - b.rank);
    const maxRows = HX.clamp(Number(rowCount) || state.rows || 8, 1, 32);
    const tracks = (S.session && S.session.tracks) || [];
    const partSeq = {};
    const out = [];
    for (const b of ordered.slice(0, maxRows)) {
      partSeq[b.part] = (partSeq[b.part] || 0) + 1;
      const name = sceneName(b.part, partSeq[b.part], b.bars);
      const slots = tracks.map((t) => {
        const p = b.byTrack.get(t.id);
        if (!p) return null;
        return {
          clipId: p.clipId || p.id,
          name: p.track + ' · ' + p.part + ' ' + partSeq[b.part] + ' (' + p.bars + 'b)',
          len: p.lenBeats || (p.bars * bpb),
          startBeat: p.startBeat || 0,
          bars: p.bars,
          part: p.part,
          file: p.file || null,
          pickId: p.id,
        };
      });
      out.push({ name, part: b.part, rank: partSeq[b.part], bars: b.bars, start: b.start, len: b.bars * bpb, slots, byTrack: b.byTrack, slotPickIds: b.slotPickIds });
    }
    while (out.length < maxRows) {
      out.push({ name: 'Scene ' + (out.length + 1), part: '', rank: 0, bars: 4, start: 0, len: 4 * bpb, slots: tracks.map(() => null), byTrack: new Map(), slotPickIds: {} });
    }
    return out;
  }

  /* ── HX.commit undoable op handler for Session rows ── */
  HX.opHandlers = HX.opHandlers || {};
  HX.opHandlers.arrangerScenes = {
    storeOwned: true,
    get(op) { return op.before; },
    apply(op, val) {
      if (!val) return;
      S.scenes = cloneScenes(val.scenes);
      if (HX.cues && HX.cues.available && HX.cues.available() && HX.renameScene) {
        (val.scenes || []).forEach((sc, idx) => {
          if (sc && sc.name) HX.renameScene(idx, sc.name);
        });
      }
      HX.emit('cues-structure');
    },
    async send(op, val) {
      if (!val) return;
      if (HX.cues && HX.cues.available && HX.cues.available() && HX.cueSetClip) {
        for (const cell of (val.cueCells || [])) {
          try {
            if (cell.clear) await HX.cueSetClip(cell.trackId, cell.slot, { clear: true });
            else if (cell.file) await HX.cueSetClip(cell.trackId, cell.slot, { file: cell.file });
            else if (cell.regionId) await HX.cueSetClip(cell.trackId, cell.slot, { regionId: cell.regionId });
          } catch (e) {
            HX.log && HX.log('err', 'arranger cue_set_clip · ' + e.message);
          }
        }
        if (HX.renameScene) {
          (val.scenes || []).forEach((sc, idx) => { if (sc && sc.name) HX.renameScene(idx, sc.name); });
        }
        HX.cues.kick && HX.cues.kick();
        return;
      }
      HX.log && HX.log('mock', 'arranger_send_to_session ' + JSON.stringify({ scenes: (val.scenes || []).length, clips: val.clipCount || 0 }));
    },
  };

  /* ── Audition (loop-play a pick's bar window) ── */
  function stopAudition(restore) {
    if (!state.auditionId) return;
    state.auditionId = null;
    if (HX.stop && HX.T && HX.T.playing) HX.stop();
    if (restore !== false && state.savedLoop && S.session && S.session.loop) {
      const sl = state.savedLoop;
      S.session.loop.on = sl.on;
      S.session.loop.start = sl.start;
      S.session.loop.end = sl.end;
      if (HX.setLoopRange) HX.setLoopRange(sl.start, sl.end, false);
      if (HX.arrange) HX.arrange.dirty = true;
      HX.emit('transport');
    }
    state.savedLoop = null;
    syncAuditionButtons();
  }

  function toggleAudition(pick) {
    if (!pick) return;
    if (state.auditionId === pick.id) {
      stopAudition(true);
      return;
    }
    if (!state.savedLoop && S.session && S.session.loop) {
      state.savedLoop = { on: !!S.session.loop.on, start: S.session.loop.start, end: S.session.loop.end };
    }
    const start = Number(pick.startBeat) || 0;
    const end = start + Math.max(sessionBpb(), Number(pick.lenBeats) || (Number(pick.bars) || 4) * sessionBpb());
    if (S.session && S.session.loop) {
      S.session.loop.start = start;
      S.session.loop.end = end;
      S.session.loop.on = true;
    }
    state.auditionId = pick.id;
    auditionStarting = true;
    try {
      if (HX.setLoopRange) HX.setLoopRange(start, end, true);
      if (HX.locate) HX.locate(start);
      if (HX.play) HX.play(start);
      if (HX.arrange) HX.arrange.dirty = true;
      HX.emit('transport');
    } finally {
      auditionStarting = false;
    }
    /* playback did not start (an export is running, the engine refused): do not leave the ■ lit and the loop moved */
    if (HX.play && HX.T && !HX.T.playing) { stopAudition(true); return; }
    syncAuditionButtons();
  }

  /* Space, the Stop button or the song's end stop an audition like any other playback: put the song's own loop
     back and clear the lit button, or the loop stayed on the auditioned bars until the panel was closed */
  function onTransportForAudition() {
    if (state.auditionId && !auditionStarting && HX.T && !HX.T.playing) stopAudition(true);
  }

  function syncAuditionButtons() {
    if (!panel) return;
    HX.$$('.arrg-aud', panel).forEach((b) => {
      const on = b.dataset.pickId === state.auditionId;
      b.classList.toggle('on', on);
      b.setAttribute('aria-pressed', String(on));
      b.textContent = on ? '■' : '▶';
    });
  }

  /* ── Scan (backend POST /api/daw/arranger with progress, or Demo mock) ── */
  function setProgress(pct, text, visible) {
    state.progress = pct;
    state.progressText = text || '';
    if (!progWrap) return;
    const isErr = !!state.scanError;
    progWrap.hidden = !visible;
    if (progWrap.classList) progWrap.classList.toggle('err', isErr);
    if (progFill) {
      progFill.style.width = HX.clamp(pct, 0, 100) + '%';
      if (isErr) progFill.style.background = 'var(--bad, #e85a48)';
      else if (progFill.style.removeProperty) progFill.style.removeProperty('background');
    }
    if (progLbl) {
      progLbl.textContent = text || '';
      if (isErr) progLbl.style.color = 'var(--bad, #e85a48)';
      else if (progLbl.style.removeProperty) progLbl.style.removeProperty('color');
    }
  }

  async function scan(opts) {
    const o = opts || {};
    stopAudition(true);
    syncTrackSelection(false);
    const bars = (o.bars && o.bars.length ? o.bars : [...state.bars]).map(Number).filter((x) => x > 0).sort((a, b) => a - b);
    const useBars = bars.length ? bars : [2, 4, 8];
    const perTrack = HX.clamp(Number(o.perTrack != null ? o.perTrack : o.per_track != null ? o.per_track : state.perTrack) || 6, 1, 24);
    const rows = HX.clamp(Number(o.rows != null ? o.rows : state.rows) || 8, 1, 32);
    state.perTrack = perTrack;
    state.rows = rows;
    state.bars = new Set(useBars);

    const chosen = candidateTracks().filter((t) => state.selectedTrackIds.has(t.id));
    if (!chosen.length) {
      HX.toast && HX.toast('Select at least one track to scan', 2600);
      return null;
    }

    state.scanError = null;
    state.scanning = true;
    const gen = ++scanGen;
    if (scanBtn) {
      scanBtn.disabled = true;
      scanBtn.textContent = 'Scanning…';
    }
    setProgress(25, 'Scanning ' + chosen.length + ' track' + (chosen.length === 1 ? '' : 's') + '…', true);

    const liveEngine = !!(HX.mcp && HX.mcp.connected);
    let data = null;
    try {
      const payload = {
        tracks: chosen.map((t) => ({
          id: t.id,
          name: t.name,
          kind: t.kind || 'audio',
          takes: (Array.isArray(t.takes) && t.takes.length) || Math.max(1, (t.clips || []).length),
          clips: (t.clips || []).map((c) => ({ id: c.id, name: c.name, start: c.start, len: c.len })),
        })),
        sections: (S.session && S.session.sections) || [],
        bars: useBars,
        per_track: perTrack,
        rows,
        tempo: (S.session && S.session.tempo) || 120,
        bpb: sessionBpb(),
        demo: !liveEngine,
      };
      if (HX.api && HX.api.inApp && HX.api.post && !o.forceMock) {
        setProgress(55, 'Detecting song parts & scoring loops…', true);
        try {
          data = await HX.api.post('/api/daw/arranger', payload);
          if (!data || data.ok === false || data.error || !Array.isArray(data.tracks)) {
            const errMsg = (data && (data.error || data.reason || data.message)) || 'Invalid response from Studio Arranger';
            const err = new Error(errMsg);
            if (data && data.status) err.status = data.status;
            throw err;
          }
        } catch (e) {
          if (gen !== scanGen) return null;
          if (liveEngine) {
            const errMsg = (e && e.message) ? String(e.message) : 'Studio Arranger request failed';
            state.scanError = errMsg;
            state.result = null;
            state.checkedPickIds = new Set();
            state.scanning = false;
            setProgress(0, 'Scan failed: ' + errMsg, true);
            HX.log && HX.log('err', 'arranger scan · ' + errMsg);
            HX.toast && HX.toast('Arranger scan failed: ' + errMsg, 4200);
            renderPanel();
            HX.emit('arranger-scan-error', { error: errMsg });
            return null;
          }
          /* Demo / offline fallback when app server is unreachable */
          data = mockScan(Object.assign({}, o, { bars: useBars, perTrack, rows }));
        }
      } else {
        setProgress(65, 'Detecting song parts & scoring loops…', true);
        data = mockScan(Object.assign({}, o, { bars: useBars, perTrack, rows }));
      }
      /* another song was opened (or a newer scan started) while this one was out: its loops belong to tracks
         that are no longer on screen, so they are not shown and can never be sent into the new song */
      if (gen !== scanGen) return null;
      state.result = data;
      state.checkedPickIds = new Set();
      const picks = allPicks();
      const inScenes = new Set();
      for (const sc of (data.scenes || [])) {
        for (const pid of Object.values(sc.slots || {})) if (pid) inScenes.add(pid);
      }
      for (const p of picks) {
        if (!inScenes.size || inScenes.has(p.id)) state.checkedPickIds.add(p.id);
      }
      const partCount = (data.parts || []).length;
      if (isRealScan(data)) {
        setProgress(100, 'Found ' + picks.length + ' loop' + (picks.length === 1 ? '' : 's') + ' across ' + partCount + ' part' + (partCount === 1 ? '' : 's'), true);
      } else {
        setProgress(100, 'Preview: ' + picks.length + ' placeholder window' + (picks.length === 1 ? '' : 's') + ' across ' + partCount + ' part' + (partCount === 1 ? '' : 's'), true);
      }
      state.scanning = false;
      renderPanel();
      HX.emit('arranger-scan', data);
      return data;
    } finally {
      if (gen === scanGen) {
        state.scanning = false;
        if (scanBtn) {
          scanBtn.disabled = !state.selectedTrackIds.size;
          scanBtn.textContent = 'Scan takes';
        }
      }
    }
  }

  /* ── Send to Session in ONE undo step via HX.commit ── */
  async function sendToSession(opts) {
    const o = opts || {};
    stopAudition(true);
    const checked = allPicks().filter((p) => state.checkedPickIds.has(p.id));
    if (!checked.length) {
      HX.toast && HX.toast('Check at least one loop before sending to Session', 2600);
      return { ok: false, sceneCount: 0, clipCount: 0, skippedCount: 0 };
    }
    const liveCues = !!(HX.cues && HX.cues.available && HX.cues.available());
    let sendable = checked;
    let skippedCount = 0;
    if (liveCues) {
      sendable = checked.filter((p) => !!(p && p.file));
      skippedCount = checked.length - sendable.length;
      if (!sendable.length) {
        const msg = unrenderedNote(skippedCount);
        HX.toast && HX.toast(msg, 3600);
        updateFooter();
        return { ok: false, sceneCount: 0, clipCount: 0, skippedCount, reason: msg };
      }
    }
    const rows = HX.clamp(Number(o.rows != null ? o.rows : state.rows) || 8, 1, 32);
    const built = buildSceneRows(sendable, rows);
    const nextScenes = built.map((sc) => ({ name: sc.name, start: sc.start, len: sc.len, slots: sc.slots }));
    const filledScenes = built.filter((sc) => sc.slots.some(Boolean)).length;
    const clipCount = built.reduce((acc, sc) => acc + sc.slots.filter(Boolean).length, 0);

    const beforeScenes = cloneScenes(S.scenes || []);
    const beforeCueCells = [];
    const afterCueCells = [];
    if (liveCues) {
      const tracks = (S.session && S.session.tracks) || [];
      built.forEach((sc, rowIdx) => {
        tracks.forEach((t) => {
          const p = sc.byTrack.get(t.id);
          const cur = HX.cues.slot(t.id, rowIdx);
          const prevRegion = cur && !cur.empty && cur.regionId ? cur.regionId : null;
          if (p && p.file) {
            beforeCueCells.push(prevRegion ? { trackId: t.id, slot: rowIdx, regionId: prevRegion } : { trackId: t.id, slot: rowIdx, clear: true });
            afterCueCells.push({ trackId: t.id, slot: rowIdx, file: p.file });
          }
        });
      });
    }

    const op = {
      trackId: 'session',
      param: 'arrangerScenes',
      key: 'scenes',
      before: { scenes: beforeScenes, cueCells: beforeCueCells, clipCount: 0 },
      after: { scenes: nextScenes, cueCells: afterCueCells, clipCount },
    };
    await HX.commit('Arranger: send ' + clipCount + ' loops to Session', [op], o.source || 'you');
    const skipSuffix = skippedCount > 0 ? ' (' + unrenderedNote(skippedCount) + ')' : ' (' + nextScenes.length + ' rows)';
    HX.toast && HX.toast('Sent ' + clipCount + ' loop' + (clipCount === 1 ? '' : 's') + ' into ' + filledScenes + ' Session scene' + (filledScenes === 1 ? '' : 's') + skipSuffix + ' · ⌘Z to undo', 3600);
    if (o.switchView !== false && HX.setView) HX.setView('session');
    HX.emit('arranger-sent', { sceneCount: filledScenes, rows: nextScenes.length, clipCount, skippedCount });
    return { ok: true, sceneCount: filledScenes, rows: nextScenes.length, clipCount, skippedCount, scenes: nextScenes };
  }

  async function runAndSend(opts) {
    const o = opts || {};
    const res = await scan(o);
    if (!res) return { ok: false, sceneCount: 0, clipCount: 0, reason: state.scanError || undefined };
    return sendToSession(Object.assign({ switchView: true, source: 'assistant' }, o));
  }

  /* ── Panel DOM & Sidebar Resize ── */
  function syncButton() {
    const b = HX.$('#arrangerBtn');
    if (!b) return;
    b.classList.toggle('on', state.open);
    b.setAttribute('aria-expanded', String(state.open));
  }

  function addRow() {
    state.rows = HX.clamp(state.rows + 1, 1, 32);
    renderPanel();
    return state.rows;
  }

  function ensurePanel() {
    if (panel) return panel;
    const savedW = HX.prefs && HX.prefs.get ? HX.prefs.get('arrangerW', null) : null;
    state.width = savedW ? clampPanelWidth(savedW) : PANEL_DEFAULT;

    const closeBtn = h('button.tbtn.arrg-close', {
      type: 'button', 'aria-label': 'Close Arranger', title: 'Close Arranger (Esc)',
      onclick: () => close(),
    }, '×');
    const head = h('div.arrg-head', null,
      h('div.arrg-title-wrap', null,
        h('span.arrg-title', null, 'Arranger'),
        h('small.arrg-sub', null, 'Takes → Session loops')),
      closeBtn);

    bodyEl = h('div.arrg-body');
    footSummary = h('span.arrg-foot-sum', null, 'Scan to pick loops');
    sendBtn = h('button.btn.ai#arrgSendBtn', {
      type: 'button', disabled: true,
      'data-info': 'Send checked loops to Session view (one scene per song part/rank, one undo step)',
      onclick: () => sendToSession({ switchView: true }),
    }, 'Send to Session');
    const foot = h('div.arrg-foot', null, footSummary, sendBtn);

    const resizer = h('div.arrg-resize', {
      role: 'separator', 'aria-orientation': 'vertical', 'aria-label': 'Resize Arranger panel',
      title: 'Drag left or right to resize Arranger · double-click: default width',
    });
    resizer.ondblclick = () => {
      applyPanelWidth(PANEL_DEFAULT);
      HX.prefs && HX.prefs.set && HX.prefs.set('arrangerW', null);
    };
    resizer.onpointerdown = (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      resizer.classList.add('dragging');
      const x0 = e.clientX, w0 = panel.getBoundingClientRect().width || state.width;
      const move = (ev) => {
        applyPanelWidth(w0 + (x0 - ev.clientX));
      };
      const up = () => {
        resizer.classList.remove('dragging');
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', up);
        window.removeEventListener('pointercancel', up);
        window.removeEventListener('blur', up);
        try { if (resizer.releasePointerCapture && e.pointerId != null) resizer.releasePointerCapture(e.pointerId); } catch (_) {}
        HX.prefs && HX.prefs.set && HX.prefs.set('arrangerW', state.width);
      };
      /* captured, the release is heard even when the pointer left the window; a lost window ends the drag too */
      try { if (resizer.setPointerCapture && e.pointerId != null) resizer.setPointerCapture(e.pointerId); } catch (_) {}
      window.addEventListener('pointermove', move);
      window.addEventListener('pointerup', up);
      window.addEventListener('pointercancel', up);
      window.addEventListener('blur', up);
    };

    panel = h('aside.arrg-panel#arrangerPanel', {
      role: 'complementary', 'aria-label': 'Arranger', 'aria-hidden': 'true',
      style: { width: state.width + 'px' },
    }, resizer, head, bodyEl, foot);
    panel.inert = true;
    panel.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        e.preventDefault(); e.stopPropagation();
        close();
        const b = HX.$('#arrangerBtn'); if (b && b.focus) b.focus();
      } else if (!e.metaKey && !e.ctrlKey) {
        const t = e.target;
        const tag = t && t.tagName ? String(t.tagName).toUpperCase() : '';
        if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA' || (t && t.isContentEditable)) {
          e.stopPropagation();
        }
      }
    });
    const host = HX.$('#main') || document.body;
    host.append(panel);
    if (host.id === 'main' && typeof ResizeObserver === 'function') {
      new ResizeObserver(() => {
        if (panel && state.open) applyPanelWidth(state.width);
      }).observe(host);
    }
    return panel;
  }

  function updateFooter() {
    if (!footSummary || !sendBtn) return;
    const picks = allPicks().filter((p) => state.checkedPickIds.has(p.id));
    if (!state.result) {
      footSummary.textContent = state.scanError
        ? 'Scan failed · click Retry or Scan takes'
        : (state.rows + ' Session rows ready · click Scan');
      sendBtn.disabled = true;
      return;
    }
    const liveCues = !!(HX.cues && HX.cues.available && HX.cues.available());
    if (liveCues) {
      const sendable = picks.filter((p) => !!(p && p.file));
      const skipped = picks.length - sendable.length;
      if (!sendable.length && skipped > 0) {
        footSummary.textContent = unrenderedNote(skipped);
        sendBtn.disabled = true;
        return;
      }
      const built = buildSceneRows(sendable, state.rows);
      const filled = built.filter((sc) => sc.slots.some(Boolean)).length;
      let txt = sendable.length + ' loop' + (sendable.length === 1 ? '' : 's') + ' → ' + filled + '/' + state.rows + ' rows';
      if (skipped > 0) txt += ' · ' + unrenderedNote(skipped);
      footSummary.textContent = txt;
      sendBtn.disabled = !sendable.length;
      return;
    }
    const built = buildSceneRows(picks, state.rows);
    const filled = built.filter((sc) => sc.slots.some(Boolean)).length;
    footSummary.textContent = picks.length + ' loop' + (picks.length === 1 ? '' : 's') + ' → ' + filled + '/' + state.rows + ' rows';
    sendBtn.disabled = !picks.length;
  }

  /* the control that has keyboard focus, described so it can be found again after the list is rebuilt */
  function focusKeyIn(root) {
    const ae = typeof document !== 'undefined' ? document.activeElement : null;
    if (!ae || !root || !root.contains || ae === root || !root.contains(ae) || !ae.getAttribute) return null;
    const FOC = 'button, input, select';
    const list = root.querySelectorAll ? root.querySelectorAll(FOC) : [];
    return {
      id: ae.id || '',
      tag: ae.tagName,
      pick: ae.getAttribute('data-pick-id'),
      bars: ae.getAttribute('data-bars'),
      value: ae.tagName === 'INPUT' && ae.type === 'checkbox' ? ae.value : null,
      label: ae.getAttribute('aria-label'),
      at: Array.prototype.indexOf.call(list, ae),
    };
  }
  function restoreFocusIn(root, k) {
    if (!k || !root || !root.querySelectorAll) return;
    const all = Array.prototype.slice.call(root.querySelectorAll('button, input, select')).filter((el) => el.tagName === k.tag);
    let target = null;
    if (k.id) target = all.find((el) => el.id === k.id);
    if (!target && k.pick != null) target = all.find((el) => el.getAttribute('data-pick-id') === k.pick);
    if (!target && k.bars != null) target = all.find((el) => el.getAttribute('data-bars') === k.bars);
    if (!target && k.label) target = all.find((el) => el.getAttribute('aria-label') === k.label);
    if (!target && k.value != null && k.value !== 'on') target = all.find((el) => el.type === 'checkbox' && el.value === k.value);
    if (!target && k.at >= 0) {
      const cand = root.querySelectorAll('button, input, select')[k.at];
      if (cand && cand.tagName === k.tag) target = cand;
    }
    if (target && !target.disabled && typeof target.focus === 'function') { try { target.focus({ preventScroll: true }); } catch (_) { target.focus(); } }
  }

  function renderPanel() {
    ensurePanel();
    syncTrackSelection(false);
    /* the list is rebuilt on every tick of a box: without these the panel jumped back to its top and the
       keyboard lost its place each time */
    const keepScroll = bodyEl.scrollTop || 0;
    const keepFocus = focusKeyIn(bodyEl);
    bodyEl.innerHTML = '';

    /* 1. Tracks picker */
    const tracks = candidateTracks();
    const trHead = h('div.arrg-sec-h', null,
      h('span', null, 'Tracks (' + state.selectedTrackIds.size + '/' + tracks.length + ')'),
      h('span.arrg-quick', null,
        h('button.link-btn', { type: 'button', onclick: () => { state.selectedTrackIds = new Set(defaultTrackIds()); state.tracksTouched = false; renderPanel(); } }, 'Long takes'),
        h('button.link-btn', { type: 'button', onclick: () => { state.selectedTrackIds = new Set(tracks.map((t) => t.id)); state.tracksTouched = true; renderPanel(); } }, 'All'),
        h('button.link-btn', { type: 'button', onclick: () => { state.selectedTrackIds = new Set(); state.tracksTouched = true; renderPanel(); } }, 'None')));
    const trList = h('div.arrg-tracks');
    if (!tracks.length) {
      trList.append(h('div.arrg-empty', null, 'No audio or MIDI tracks in this session yet.'));
    } else {
      tracks.forEach((t) => {
        const longTake = isLongTakeTrack(t);
        const cb = h('input', { type: 'checkbox', value: t.id });
        cb.checked = state.selectedTrackIds.has(t.id);
        cb.onchange = () => {
          state.tracksTouched = true;
          if (cb.checked) state.selectedTrackIds.add(t.id); else state.selectedTrackIds.delete(t.id);
          renderPanel();
        };
        const tag = longTake ? (t.kind === 'midi' ? 'MIDI · long' : 'long take') : (t.kind === 'midi' ? 'MIDI' : 'short');
        trList.append(h('label.arrg-tr-row', null,
          cb,
          h('i.arrg-dot', { style: { background: t.color || 'var(--acc)' } }),
          h('span.arrg-tr-name', null, t.name),
          h('small.arrg-tr-tag', null, tag)));
      });
    }
    bodyEl.append(h('div.arrg-sec', null, trHead, trList));

    /* 2. Parameters: Bar lengths (2/4/8), Loops per track (default 6), Rows (default 8 + Row) */
    const barBtns = DEFAULT_BARS.map((b) => {
      const on = state.bars.has(b);
      return h('button.arrg-pill' + (on ? '.on' : ''), {
        type: 'button', 'data-bars': String(b), 'aria-pressed': String(on),
        onclick: () => {
          if (state.bars.has(b) && state.bars.size === 1) return;
          if (state.bars.has(b)) state.bars.delete(b); else state.bars.add(b);
          renderPanel();
        },
      }, b + 'b');
    });
    const perInput = h('input.arrg-num#arrgPerTrack', {
      type: 'number', min: '1', max: '24', value: String(state.perTrack), 'aria-label': 'Loops per track',
      onchange: (e) => { state.perTrack = HX.clamp(parseInt(e.target.value, 10) || 6, 1, 24); e.target.value = String(state.perTrack); },
    });
    const rowsInput = h('input.arrg-num#arrgRows', {
      type: 'number', min: '1', max: '32', value: String(state.rows), 'aria-label': 'Session rows',
      onchange: (e) => { state.rows = HX.clamp(parseInt(e.target.value, 10) || 8, 1, 32); e.target.value = String(state.rows); updateFooter(); },
    });
    const addRowBtn = h('button.btn.ghost#arrgAddRow', {
      type: 'button', 'data-info': 'Add one more Session scene row',
      onclick: () => addRow(),
    }, '+ Row');

    const params = h('div.arrg-sec.arrg-params', null,
      h('div.arrg-param-row', null, h('span.arrg-lbl', null, 'Bar lengths'), h('div.arrg-pills', { role: 'group', 'aria-label': 'Bar lengths' }, ...barBtns)),
      h('div.arrg-param-row', null, h('label.arrg-lbl', { for: 'arrgPerTrack' }, 'Loops / track'), perInput),
      h('div.arrg-param-row', null, h('label.arrg-lbl', { for: 'arrgRows' }, 'Session rows'), h('div.arrg-row-ctl', null, rowsInput, addRowBtn)));
    bodyEl.append(params);

    /* 3. Scan button + Progress */
    scanBtn = h('button.btn.arrg-scan-btn#arrgScanBtn', {
      type: 'button', disabled: state.scanning || !state.selectedTrackIds.size,
      'data-info': 'Scan selected takes for the best bar-aligned loops grouped by song part',
      onclick: () => scan(),
    }, state.scanning ? 'Scanning…' : 'Scan takes');
    scanBtn.disabled = !!(state.scanning || !state.selectedTrackIds.size);
    progFill = h('i.arrg-prog-fill', {
      style: state.scanError ? { width: state.progress + '%', background: 'var(--bad, #e85a48)' } : { width: state.progress + '%' },
    });
    progLbl = h('span.arrg-prog-lbl', {
      style: state.scanError ? { color: 'var(--bad, #e85a48)' } : null,
    }, state.progressText);
    progWrap = h('div.arrg-prog#arrgProgress' + (state.scanError ? '.err' : ''), { role: 'status', 'aria-live': 'polite', hidden: !state.progressText },
      h('div.arrg-prog-bar', null, progFill), progLbl);
    bodyEl.append(h('div.arrg-sec.arrg-scan-sec', null, scanBtn, progWrap));

    /* 4. Results grouped by song part */
    const resSec = h('div.arrg-sec.arrg-results');
    if (state.scanError) {
      resSec.append(h('div.arrg-banner.arrg-error#arrgError', {
        role: 'alert',
        style: (typeof CSS !== 'undefined' && CSS.supports && CSS.supports('color', 'color-mix(in srgb, red, blue)')) ? {
          background: 'color-mix(in srgb, var(--bad, #e85a48) 14%, var(--bg2))',
          borderColor: 'color-mix(in srgb, var(--bad, #e85a48) 50%, var(--line))',
        } : {
          background: 'var(--bg2)',
          borderColor: 'var(--bad, #e85a48)',
        },
      },
        h('strong.arrg-banner-title', null, 'Studio take scan failed'),
        h('span.arrg-err-msg', null, state.scanError),
        h('small.arrg-err-hint', { style: { color: 'var(--tx2)' } }, 'Check the Studio engine connection and session audio, then try again.'),
        h('button.btn.ghost.arrg-retry-btn#arrgRetryBtn', {
          type: 'button',
          style: { alignSelf: 'flex-start', marginTop: '4px' },
          onclick: () => scan(),
        }, 'Retry scan')));
    } else if (!state.result) {
      resSec.append(h('div.arrg-empty', null, 'Click Scan takes to find the best loops grouped by song part (Verse, Chorus, Bridge…).'));
    } else {
      const real = isRealScan(state.result);
      const warns = Array.isArray(state.result.warnings) ? state.result.warnings.filter(Boolean) : [];
      if (!real) {
        const bannerText = state.result.source === 'demo-mock'
          ? 'Demo results: placeholder loops'
          : "Preview only: the real take scan isn't wired yet; these are placeholder windows";
        const banner = h('div.arrg-banner#arrgBanner', { role: 'status', 'data-source': String(state.result.source || 'stub') },
          h('strong.arrg-banner-title', null, bannerText));
        if (warns.length) {
          banner.append(h('ul.arrg-banner-warns', null, ...warns.map((w) => h('li', null, String(w)))));
        }
        resSec.append(banner);
      } else if (warns.length) {
        resSec.append(h('div.arrg-banner#arrgBanner', { role: 'status', 'data-source': 'loopset' },
          h('ul.arrg-banner-warns', null, ...warns.map((w) => h('li', null, String(w))))));
      }
      const picks = allPicks();
      if (!picks.length) {
        resSec.append(h('div.arrg-empty', null, 'No loop windows found for the selected tracks and bar lengths.'));
      } else {
        const byPart = new Map();
        for (const p of picks) {
          const part = p.part || 'Section';
          if (!byPart.has(part)) byPart.set(part, []);
          byPart.get(part).push(p);
        }
        const partNames = [...byPart.keys()].sort((a, b) => partOrderIndex(a) - partOrderIndex(b) || a.localeCompare(b));
        partNames.forEach((part) => {
          const list = byPart.get(part).sort((a, b) => (Number(a.rank) || 0) - (Number(b.rank) || 0) || ((Number(b.score) || 0) - (Number(a.score) || 0)));
          const allOn = list.every((p) => state.checkedPickIds.has(p.id));
          const grpCb = h('input', { type: 'checkbox', 'aria-label': 'Select all ' + part + ' loops' });
          grpCb.checked = allOn;
          grpCb.onchange = () => {
            list.forEach((p) => { if (grpCb.checked) state.checkedPickIds.add(p.id); else state.checkedPickIds.delete(p.id); });
            renderPanel();
          };
          const grpEl = h('div.arrg-part', { 'data-part': part },
            h('div.arrg-part-h', null,
              grpCb,
              h('span.arrg-part-name', null, part),
              h('small.arrg-part-cnt', null, list.length + ' loop' + (list.length === 1 ? '' : 's'))));
          list.forEach((p) => {
            const tr = HX.track ? HX.track(p.trackId) : null;
            const cb = h('input', { type: 'checkbox', 'data-pick-id': p.id, 'aria-label': p.track + ' ' + p.part + ' bar ' + p.bar });
            cb.checked = state.checkedPickIds.has(p.id);
            cb.onchange = () => {
              if (cb.checked) state.checkedPickIds.add(p.id); else state.checkedPickIds.delete(p.id);
              updateFooter();
            };
            const audOn = state.auditionId === p.id;
            const audBtn = h('button.arrg-aud' + (audOn ? '.on' : ''), {
              type: 'button', 'data-pick-id': p.id, 'aria-pressed': String(audOn),
              'aria-label': (audOn ? 'Stop auditioning ' : 'Audition ') + p.track + ' bar ' + p.bar,
              title: 'Loop-play bars ' + p.bar + '–' + (p.bar + p.bars - 1),
              onclick: () => toggleAudition(p),
            }, audOn ? '■' : '▶');
            const pickAttrs = real ? {
              title: 'Seam ' + Math.round((p.seam || 0) * 100) + '% · Tune ' + Math.round((p.tune_score || 0) * 100) + '% · Timing ' + Math.round((p.timing_score || 0) * 100) + '%',
            } : null;
            const scoreEl = real
              ? h('span.arrg-pick-score', null, '#' + p.rank + ' · ' + Math.round((Number(p.score) || 0) * 100) + '%')
              : null;
            grpEl.append(h('div.arrg-pick', pickAttrs,
              cb,
              audBtn,
              h('i.arrg-dot', { style: { background: (tr && tr.color) || 'var(--acc)' } }),
              h('span.arrg-pick-main', null,
                h('b', null, p.track),
                h('small', null, 'bars ' + p.bar + '–' + (p.bar + p.bars - 1) + ' · ' + p.bars + 'b')),
              scoreEl));
          });
          resSec.append(grpEl);
        });
      }
    }
    bodyEl.append(resSec);
    if (keepScroll) bodyEl.scrollTop = keepScroll;
    restoreFocusIn(bodyEl, keepFocus);
    updateFooter();
  }

  function open() {
    ensurePanel();
    state.open = true;
    applyPanelWidth(state.width);
    panel.inert = false;
    panel.setAttribute('aria-hidden', 'false');
    panel.classList.add('open');
    const main = HX.$('#main');
    if (main) main.classList.add('arrg-open');
    renderPanel();
    syncButton();
    return true;
  }

  function close() {
    stopAudition(true);
    state.open = false;
    if (panel) {
      panel.classList.remove('open');
      panel.setAttribute('aria-hidden', 'true');
      panel.inert = true;
    }
    const main = HX.$('#main');
    if (main) main.classList.remove('arrg-open');
    syncButton();
    return false;
  }

  function toggle() { return state.open ? close() : open(); }

  /* ── Arrangement toolbar button (prominent in .arr-top .arr-tools, never hidden in More ▾) ── */
  function addToolbarButton() {
    const tools = HX.$('.arr-tools');
    if (!tools || HX.$('#arrangerBtn')) return;
    const btn = h('button.btn.ghost.arr-arranger-btn#arrangerBtn', {
      type: 'button',
      'data-pin': '1',
      'aria-expanded': String(state.open),
      'aria-controls': 'arrangerPanel',
      title: 'Arranger: scan long takes for the best loops grouped by song part and send them to Session view',
      'data-info': 'Arranger: scan long takes for the best loops grouped by song part and send them to Session view',
      onclick: () => toggle(),
    }, 'Arranger');
    const afterEl = HX.$('#autoModeBtn', tools);
    if (afterEl && afterEl.parentNode === tools) {
      tools.insertBefore(btn, afterEl.nextSibling);
    } else {
      tools.append(btn);
    }
    if (tools._hxOverflow && tools._hxOverflow.reflow) tools._hxOverflow.reflow(true);
    syncButton();
  }

  HX.arranger = {
    PANEL_MIN, PANEL_MAX, PANEL_DEFAULT, MAIN_MIN,
    state,
    open, close, toggle,
    addRow, scan, mockScan, sendToSession, runAndSend,
    toggleAudition, stopAudition,
    partFamily, isLongTakeTrack, defaultTrackIds, buildSceneRows, sessionBpb,
    mountButton: addToolbarButton,
  };

  HX.on('transport', onTransportForAudition);
  HX.on('session', () => {
    stopAudition(false);
    scanGen += 1;                 // a scan still out belongs to the song that was just closed
    state.scanning = false;
    state.result = null;
    state.scanError = null;
    state.checkedPickIds = new Set();
    state.tracksTouched = false;
    syncTrackSelection(true);
    addToolbarButton();
    if (state.open) renderPanel();
  });
  HX.on('session-light', () => { if (state.open) renderPanel(); });
  HX.on('scale', () => { if (panel && state.open) applyPanelWidth(state.width); });
  if (typeof window !== 'undefined' && window.addEventListener) {
    window.addEventListener('resize', () => {
      if (panel && state.open) applyPanelWidth(state.width);
    });
  }
  addToolbarButton();
})();
