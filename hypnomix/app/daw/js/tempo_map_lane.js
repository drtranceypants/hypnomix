/* HypnoDAW · On-screen Human Tempo Map lane + Confidence Waveform Overlay + Live Follow UI (v2.3.0 D3-d).
   Backend: hypnomix/app/daw_tempo_map.py (/api/daw/tempo-map/*).
   Features:
     - Beat & bar lines drawn over Arrange waveforms colored by confidence (high/med/low/pinned)
     - Interactive Tempo Curve lane in Arrange (min–max BPM axis, free-time hold bands, bar handles)
     - Drag any bar line (in lane or over waveform) to pin & sub-second re-solve via /api/daw/tempo-map/solve
     - Mark "This is 1" (downbeat), Tap tempo over a section, Half (÷2) / Double (×2), Meter, Free time
     - Click check A/B card in chat ("Does the click sit right?") before applying
     - Live Follow controls: Follow Live toggle, Tight / Relaxed feel, Lock (freeze), Record map for overdubs
     - Arrange suggestion chip: "Map the tempo of this song (played without a click)" via HX.chatSuggest */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});
  const S = HX.S || {};
  const h = HX.h || function (sel, attrs, ...kids) {
    const m = String(sel).match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)$/i);
    const el = document.createElement((m && m[1]) || 'div');
    if (m && m[2]) {
      m[2].replace(/([.#])([\w-]+)/g, (_, t, n) => {
        if (t === '.') el.classList.add(n);
        else el.id = n;
      });
    }
    if (attrs) {
      for (const k in attrs) {
        const v = attrs[k];
        if (v == null || v === false) continue;
        if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
        else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
        else el.setAttribute(k, v === true ? '' : String(v));
      }
    }
    for (const k of kids.flat()) if (k != null && k !== false) el.append(k.nodeType ? k : document.createTextNode(String(k)));
    return el;
  };

  const LANE_H = 96;
  const LANE_TRACK = { id: '__tempo_map__', name: 'Tempo Map', isTempoMap: true };

  const state = {
    shown: false,
    overlayVisible: true,
    busy: false,
    map: null,           // latest solved tempo_solve dict (beats, bars, tempo_curve, free, meters, daw_points, engine_points...)
    key: '',
    path: '',
    name: '',
    fixes: [],
    solveMs: null,
    selectedBarIdx: null,
    tapMode: false,
    tapTimes: [],
    tapAnchorSec: 0,
    of: '',              // the session this map was made for
    drag: null,          // { barIndex, origSec, curSec, x }
    live: {
      active: false,
      feel: 'tight',
      frozen: false,
      recording: false,
      bpm: 120,
      confidence: 0,
      locked: false,
      beatsCount: 0,
      recordedCount: 0,
      curve: [],
      pollTimer: null,
    },
    lastClickPreview: null,
  };

  let barEl = null;

  /* ── confidence color helpers ── */
  function confTier(sure, pinned) {
    if (pinned) return 'pinned';
    const v = Number(sure);
    if (!Number.isFinite(v) || v >= 0.80) return 'high';
    if (v >= 0.65) return 'mid';
    return 'low';
  }

  function confColor(sure, pinned, isLight) {
    const tier = confTier(sure, pinned);
    if (tier === 'pinned') return isLight ? '#0d74c7' : '#5ec2ff';
    if (tier === 'high') return isLight ? '#158a52' : '#3fd08b';
    if (tier === 'mid') return isLight ? '#b87400' : '#f0b354';
    return isLight ? '#c93434' : '#f06a6a';
  }

  function secToViewBeat(sec) {
    if (typeof HX.secToBeats === 'function') return HX.secToBeats(sec);
    const bpm = (S && S.session && S.session.tempo) || 120;
    return (Number(sec) || 0) * bpm / 60;
  }

  function viewBeatToSec(vb) {
    if (typeof HX.beatsToSec === 'function') return HX.beatsToSec(vb);
    const bpm = (S && S.session && S.session.tempo) || 120;
    return (Number(vb) || 0) * 60 / bpm;
  }

  function selectedTimeRangeSec() {
    const ts = S && S.ui && S.ui.timeSel;
    if (ts && ts.end > ts.start + 1e-4) {
      return { start: Math.max(0, viewBeatToSec(ts.start)), end: Math.max(0, viewBeatToSec(ts.end)) };
    }
    return null;
  }

  function refreshArrange() {
    if (HX.arrange) {
      if (typeof HX.arrange.invalidateRows === 'function') HX.arrange.invalidateRows();
      HX.arrange.dirty = true;
    }
    if (typeof HX.renderArrangeHeaders === 'function') HX.renderArrangeHeaders();
    syncToolbarButton();
    renderBar();
  }

  function syncToolbarButton() {
    if (typeof document === 'undefined' || typeof document.getElementById !== 'function') return;
    const b = HX.$ ? HX.$('#tempoMapBtn') : document.getElementById('tempoMapBtn');
    if (b) {
      b.classList.toggle('on', !!state.shown);
      b.setAttribute('aria-pressed', String(!!state.shown));
    }
  }

  /* ── API helpers ── */
  async function apiPost(url, payload) {
    if (HX.api && typeof HX.api.post === 'function') {
      return HX.api.post(url, payload || {});
    }
    const headers = { 'Content-Type': 'application/json' };
    if (window.HX_TOKEN && !/^__/.test(window.HX_TOKEN)) headers['X-Hypnomix'] = window.HX_TOKEN;
    const r = await fetch(url, { method: 'POST', credentials: 'same-origin', headers, body: JSON.stringify(payload || {}) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || ('HTTP ' + r.status));
    return j;
  }

  async function apiGet(url) {
    if (HX.api && typeof HX.api.get === 'function') {
      return HX.api.get(url);
    }
    const headers = {};
    if (window.HX_TOKEN && !/^__/.test(window.HX_TOKEN)) headers['X-Hypnomix'] = window.HX_TOKEN;
    const r = await fetch(url, { credentials: 'same-origin', headers });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || ('HTTP ' + r.status));
    return j;
  }

  /* ── Build a demo-mode human tempo map when no real disk audio exists (e.g. demo song) ── */
  function buildDemoTempoMap(baseBpm, durSec, fixes) {
    const bpm0 = Number(baseBpm) || 94;
    const fx = Array.isArray(fixes) ? fixes : [];
    let scale = 1.0;
    let meterNum = 4, meterDen = 4;
    const pinOnes = [];
    const pinBars = [];
    const userFree = [];
    let tapBpm = null;
    fx.forEach((f) => {
      if (!f) return;
      if (f.kind === 'scale') scale *= Number(f.factor) || 1;
      else if (f.kind === 'meter') { meterNum = Number(f.num) || 4; meterDen = Number(f.den) || 4; }
      else if (f.kind === 'one' || f.kind === 'downbeat') pinOnes.push(Number(f.t) || 0);
      else if (f.kind === 'bar') pinBars.push(Number(f.t) || 0);
      else if (f.kind === 'free' && f.end > f.start) userFree.push({ start: Number(f.start), end: Number(f.end), reason: 'marked free' });
      else if (f.kind === 'taps' && Array.isArray(f.times) && f.times.length >= 2) {
        const ts = f.times.slice().sort((a, b) => a - b);
        const diffs = [];
        for (let i = 1; i < ts.length; i++) if (ts[i] - ts[i - 1] > 0.1) diffs.push(ts[i] - ts[i - 1]);
        if (diffs.length) {
          diffs.sort((a, b) => a - b);
          tapBpm = 60 / diffs[Math.floor(diffs.length / 2)];
        }
      }
    });
    const effBase = Math.max(40, Math.min(240, (tapBpm || bpm0) * scale));
    const totalDur = Math.max(16, Math.min(180, Number(durSec) || 32));
    const bars = [];
    const beats = [];
    const free = userFree.slice();
    let t = pinOnes.length ? Math.max(0, pinOnes[0] % (60 / effBase)) : 0;
    let barIdx = 1;
    while (t < totalDur - 0.5 && barIdx <= 64) {
      const drift = Math.sin(barIdx * 0.65) * 3.4 + Math.cos(barIdx * 0.25) * 1.6;
      const barBpm = Math.round((effBase + drift) * 100) / 100;
      const bpb = meterDen === 8 && meterNum % 3 === 0 ? Math.max(1, meterNum / 3) : meterNum;
      const qlen = meterDen === 8 ? (meterNum % 3 === 0 ? 1.5 : 0.5) : (4 / meterDen);
      const beatDur = 60 * qlen / barBpm;
      const barDur = beatDur * bpb;
      const tStart = Math.round(t * 1000) / 1000;
      const tEnd = Math.round((t + barDur) * 1000) / 1000;
      const isFree = free.some((fr) => tStart >= fr.start - 0.1 && tStart <= fr.end - 0.1);
      if (!isFree) {
        const isPinned = pinBars.some((pt) => Math.abs(pt - tStart) < 0.25) || pinOnes.some((pt) => Math.abs(pt - tStart) < 0.25);
        const sure = isPinned ? 1.0 : (barIdx === 4 || barIdx === 9 ? 0.56 : (barIdx % 3 === 0 ? 0.74 : 0.91));
        bars.push({
          index: barIdx, start: tStart, end: tEnd, num: meterNum, den: meterDen,
          bpm: barBpm, sure, kind: 'bar', style: 'human', resolution: 'bar',
          pinned: isPinned, runner_up: sure < 0.65 ? 'bar line shifted by 1 beat(s)' : null,
        });
        for (let b = 0; b < bpb; b++) {
          beats.push({
            t: Math.round((tStart + b * beatDur) * 1000) / 1000,
            bar: barIdx, beat: b + 1, sure: b === 0 ? sure : Math.min(0.95, sure + 0.05),
            on_hit: true, pinned: b === 0 && isPinned,
          });
        }
        barIdx++;
      }
      t += barDur;
    }
    free.forEach((fr) => {
      bars.push({ index: 0, start: fr.start, end: fr.end, num: 0, den: 0, bpm: 0, sure: 0.9, kind: 'free', style: 'free', resolution: 'hold', reason: fr.reason });
    });
    bars.sort((a, b) => a.start - b.start);
    const realBars = bars.filter((b) => b.kind === 'bar');
    const bpms = realBars.map((b) => b.bpm);
    const lo = bpms.length ? Math.min(...bpms) : effBase;
    const hi = bpms.length ? Math.max(...bpms) : effBase;
    const med = bpms.length ? bpms.slice().sort((a, b) => a - b)[Math.floor(bpms.length / 2)] : effBase;
    const wander = med > 0 ? Math.round(((hi - lo) / med) * 1000) / 10 : 0;
    const engine_points = realBars.map((b) => ({ bar: b.index, beat: 1, bpm: b.bpm, time: b.start }));
    const engine_meters = [{ bar: 1, divisions_per_bar: meterNum, note_value: meterDen }];
    return {
      version: 1,
      key: 'demo-tempo-map',
      path: '',
      name: (S.session && S.session.name) || 'Demo song',
      duration: totalDur,
      bpm: Math.round(med * 100) / 100,
      bpm_lo: lo,
      bpm_hi: hi,
      wander_pct: wander,
      steady: false,
      mode: 'follow',
      resolution: 'bar',
      meter: [meterNum, meterDen],
      bar1_s: realBars.length ? realBars[0].start : 0,
      beats,
      bars,
      meters: [{ start: realBars.length ? realBars[0].start : 0, bar: 1, num: meterNum, den: meterDen, sure: 0.9 }],
      free,
      confidence: { beats: 0.84, bars: 0.81, unsure_bars: realBars.filter((b) => b.sure < 0.65).map((b) => b.index) },
      tempo_curve: realBars.map((b) => ({ t: b.start, bpm: b.bpm, resolution: b.resolution })),
      daw_points: realBars.map((b) => ({ t: b.start, bar: b.index, beat: 1, bpm: b.bpm, num: b.num, den: b.den, ramp: false })),
      engine_points,
      engine_meters,
      fixes: fx,
      solve_ms: 4.2,
      demo: true,
    };
  }

  /* ── The recorded audio in the session, clip by clip ── */
  const clipPath = (c) => String((c && (c.sourcePath || c.path || c.source)) || '');
  const isAudioFile = (p) => /\.(wav|wave|aif|aiff|flac|mp3|ogg|m4a|aac|opus|caf|w64)$/i.test(p);
  /* A clip that is stretched does not play at its file's own speed, so the file cannot say where its beats are. */
  const isStretched = (c) => !!(c.warped || c.followTempo);
  /* Which file a clip plays, and from where in it. The engine knows (region_get_info: sourceFiles, one mono file per
     channel, and sourceStartSamples); the page knows it only of a clip it has just imported. */
  async function whereFrom(c) {
    const rate = (S.session && S.session.sampleRate) || 48000;
    const known = clipPath(c);
    const out = { paths: known ? [known] : [], offset: Math.max(0, c.real ? (Number(c.offS) || 0) / rate : viewBeatToSec(c.offs || 0)) };
    if (!c.real || !HX.mcp || !HX.mcp.connected || (HX.mcp.has && !HX.mcp.has('region_get_info'))) return out;
    const g = await HX.mcp.call('region_get_info', { regionId: String(c.id) }, { quiet: true }).catch(() => null);
    const files = g && Array.isArray(g.sourceFiles) ? g.sourceFiles.filter(Boolean).map(String) : [];
    if (files.length) out.paths = files.slice(0, 2);
    if (g && Number.isFinite(Number(g.sourceStartSamples))) out.offset = Math.max(0, Number(g.sourceStartSamples)) / rate;
    return out;
  }
  /* Every clip where it plays: [{ track, name, path, start, offset, length }] in seconds. A recording that was moved,
     trimmed or cut into takes has its beats somewhere else than its file has them. `only` is one clip. */
  async function collectSessionClips(only) {
    const want = [];
    let stretched = 0;
    const tracks = (S && S.session && Array.isArray(S.session.tracks)) ? S.session.tracks : [];
    tracks.forEach((tr, i) => {
      if (!tr || tr.isMaster || tr.isReturn || tr.kind !== 'audio') return;
      for (const c of tr.clips || []) {
        if (!c || c.kind === 'midi' || (only ? c !== only && c.id !== only.id : c.muted)) continue;
        if (!c.real && !isAudioFile(clipPath(c))) continue;                 // the demo song's clips are drawings
        if (isStretched(c)) stretched++; else want.push({ tr, i, c });
      }
    });
    const out = [];
    for (let at = 0; at < want.length; at += 8) {
      const some = want.slice(at, at + 8), from = await Promise.all(some.map((w) => whereFrom(w.c)));
      some.forEach(({ tr, i, c }, k) => {
        const paths = from[k].paths.filter(isAudioFile);
        if (!paths.length) return;
        const once = c.loop && c.loopBaseLen > 0 ? c.loopBaseLen : (c.len || 0), times = c.loop && c.loopRepeats > 1 ? c.loopRepeats : 1;
        for (let n = 0; n < times; n++) {
          out.push(Object.assign({
            track: String(tr.id || i), name: tr.name || c.name || ('Track ' + (i + 1)), path: paths[0],
            start: Math.max(0, viewBeatToSec((c.start || 0) + n * once)), offset: from[k].offset, length: Math.max(0, viewBeatToSec(once)),
          }, paths.length > 1 ? { paths } : {}));
        }
      });
    }
    if (!out.length && stretched) throw new Error('the clips here are stretched to the song’s tempo: turn Warp off on the recording to map it');
    return out;
  }

  /* ── Core operations ── */
  const sessionId = () => (S.session ? (S.session.path || S.session.dir || '') + '|' + (S.session.name || '') : '');
  function loadFromResult(result, opts) {
    if (!result) return;
    state.map = result;
    state.of = sessionId();
    state.key = result.key || state.key || '';
    state.path = result.path || state.path || '';
    state.name = result.name || result.chosen_name || state.name || 'Tempo Map';
    if (Array.isArray(result.fixes)) state.fixes = result.fixes.slice();
    state.solveMs = typeof result.solve_ms === 'number' ? result.solve_ms : null;
    if (!(opts && opts.keepHidden)) state.shown = true;
    state.overlayVisible = true;
    refreshArrange();
  }

  function clearMap() {
    state.map = null;
    state.key = '';
    state.fixes = [];
    state.selectedBarIdx = null;
    state.lastClickPreview = null;
    refreshArrange();
  }

  async function analyzeSession(opts) {
    opts = opts || {};
    state.shown = true;
    state.busy = true;
    refreshArrange();
    try {
      const sessDir = HX.songParts.folder() || null;
      const clip = opts.clip && (opts.clip.real || clipPath(opts.clip)) ? opts.clip : null;
      const clips = await collectSessionClips(clip);
      let res = null;
      if (clips.length === 1 && !clips[0].paths && clips[0].start < 0.0005 && clips[0].offset < 0.0005) {
        res = await apiPost('/api/daw/tempo-map/analyze', { path: clips[0].path, session_dir: sessDir, fixes: [] });
      } else if (clips.length) {
        res = await apiPost('/api/daw/tempo-map/analyze', { tracks: clips, session_dir: sessDir, fixes: [] });
      } else if (HX.mcp && HX.mcp.connected) {
        throw new Error(clip ? 'the file of this recording was not found' : 'there is no recorded audio in this session yet');
      } else {
        /* Demo / mock session without disk WAVs: synthesize clean interactive tempo map preview */
        const lenSec = viewBeatToSec((S.session && S.session.lengthBeats) || 64);
        res = buildDemoTempoMap((S.session && S.session.tempo) || 96, lenSec, []);
      }
      state.fixes = [];
      loadFromResult(res);
      if (HX.toast) {
        HX.toast(res.steady
          ? ('Tempo mapped: ' + res.bpm + ' BPM (fixed grid)')
          : ('Tempo mapped: ~' + Math.round(res.bpm) + ' BPM (follows the playing · ' + (res.wander_pct || 0) + '% drift)'), 4200);
      }
      return res;
    } catch (e) {
      if (HX.toast) HX.toast('Could not map tempo: ' + (e.message || e), 4200);
      return null;
    } finally {
      state.busy = false;
      refreshArrange();
    }
  }

  async function analyzeClip(track, clip) {
    return analyzeSession({ track, clip });
  }

  async function resolveWithFixes(nextFixes, label) {
    state.fixes = Array.isArray(nextFixes) ? nextFixes.slice() : [];
    state.busy = true;
    renderBar();
    try {
      let res;
      if (state.map && state.map.demo) {
        const lenSec = viewBeatToSec((S.session && S.session.lengthBeats) || 64);
        res = buildDemoTempoMap((S.session && S.session.tempo) || 96, lenSec, state.fixes);
      } else if (state.key || state.path) {
        res = await apiPost('/api/daw/tempo-map/solve', {
          key: state.key,
          path: state.path,
          session_dir: HX.songParts.folder() || null,
          fixes: state.fixes,
        });
      } else {
        return null;
      }
      loadFromResult(res);
      if (label && HX.toast) HX.toast(label + (res.solve_ms != null ? ' (' + Math.round(res.solve_ms) + ' ms)' : ''), 2600);
      return res;
    } catch (e) {
      if (HX.toast) HX.toast('Re-solve failed: ' + (e.message || e), 3600);
      return null;
    } finally {
      state.busy = false;
      refreshArrange();
    }
  }

  function addFixAndSolve(fix, label) {
    const next = state.fixes.slice();
    if (fix.kind === 'bar' || fix.kind === 'one') {
      /* Replace any previous pin within 180 ms of the same spot */
      const filtered = next.filter((f) => !(f && f.kind === fix.kind && Math.abs((f.t || 0) - fix.t) < 0.18));
      filtered.push(fix);
      return resolveWithFixes(filtered, label);
    }
    if (fix.kind === 'meter' && fix.start == null && fix.end == null) {
      const filtered = next.filter((f) => !(f && f.kind === 'meter' && f.start == null && f.end == null));
      filtered.push(fix);
      return resolveWithFixes(filtered, label);
    }
    next.push(fix);
    return resolveWithFixes(next, label);
  }

  function markThisIsOne(secOverride) {
    const sec = typeof secOverride === 'number' && Number.isFinite(secOverride)
      ? Math.max(0, secOverride)
      : Math.max(0, viewBeatToSec(typeof HX.pos === 'function' ? HX.pos() : 0));
    return addFixAndSolve({ kind: 'one', t: Math.round(sec * 1000) / 1000 }, 'Marked Bar 1 at ' + sec.toFixed(2) + ' s');
  }

  function scaleTempo(factor) {
    const rng = selectedTimeRangeSec();
    const fix = { kind: 'scale', factor: Number(factor) };
    if (rng) { fix.start = rng.start; fix.end = rng.end; }
    const tag = factor < 1 ? 'Half tempo (÷2)' : 'Double tempo (×2)';
    return addFixAndSolve(fix, tag + (rng ? ' for selection' : ''));
  }

  function setMeter(meterStr) {
    const val = String(meterStr || 'auto').trim().toLowerCase();
    const rng = selectedTimeRangeSec();
    if (val === 'auto') {
      const filtered = state.fixes.filter((f) => f && f.kind !== 'meter');
      return resolveWithFixes(filtered, 'Meter set to Auto');
    }
    const parts = val.split('/');
    const num = parseInt(parts[0], 10), den = parseInt(parts[1], 10);
    if (!(num >= 1 && den >= 1)) return Promise.resolve(null);
    const fix = { kind: 'meter', num, den };
    if (rng) { fix.start = rng.start; fix.end = rng.end; }
    return addFixAndSolve(fix, 'Meter set to ' + num + '/' + den + (rng ? ' for selection' : ''));
  }

  function markFreeTime() {
    let rng = selectedTimeRangeSec();
    if (!rng) {
      const at = Math.max(0, viewBeatToSec(typeof HX.pos === 'function' ? HX.pos() : 0));
      rng = { start: at, end: at + 4.0 };
    }
    return addFixAndSolve({ kind: 'free', start: Math.round(rng.start * 100) / 100, end: Math.round(rng.end * 100) / 100 }, 'Marked free time');
  }

  function toggleTapMode() {
    state.tapMode = !state.tapMode;
    state.tapTimes = [];
    const rng = selectedTimeRangeSec();
    state.tapAnchorSec = rng ? rng.start : Math.max(0, viewBeatToSec(typeof HX.pos === 'function' ? HX.pos() : 0));
    if (state.tapMode && HX.toast) HX.toast('Tap Tempo ready: press Tap (or T) on each beat, then Done tapping', 3600);
    renderBar();
  }

  function recordTap(nowMs) {
    const now = typeof nowMs === 'number' ? nowMs : (typeof performance !== 'undefined' ? performance.now() : Date.now());
    if (!state.tapMode) {
      state.tapMode = true;
      state.tapTimes = [];
      const rng = selectedTimeRangeSec();
      state.tapAnchorSec = rng ? rng.start : Math.max(0, viewBeatToSec(typeof HX.pos === 'function' ? HX.pos() : 0));
    }
    state.tapTimes.push(now);
    renderBar();
    if (state.tapTimes.length >= 4) {
      const t0 = state.tapTimes[0];
      const timesSec = state.tapTimes.map((ms) => Math.round((state.tapAnchorSec + (ms - t0) / 1000) * 1000) / 1000);
      addFixAndSolve({ kind: 'taps', times: timesSec, first_is_one: true }, 'Re-solved from ' + timesSec.length + ' taps');
    }
  }

  function finishTapMode() {
    if (state.tapTimes.length >= 2) {
      const t0 = state.tapTimes[0];
      const timesSec = state.tapTimes.map((ms) => Math.round((state.tapAnchorSec + (ms - t0) / 1000) * 1000) / 1000);
      state.tapMode = false;
      state.tapTimes = [];
      return addFixAndSolve({ kind: 'taps', times: timesSec, first_is_one: true }, 'Re-solved from ' + timesSec.length + ' taps');
    }
    state.tapMode = false;
    state.tapTimes = [];
    renderBar();
    return Promise.resolve(null);
  }

  function undoFix() {
    if (!state.fixes.length) return Promise.resolve(null);
    const next = state.fixes.slice(0, -1);
    return resolveWithFixes(next, 'Undid last tempo fix');
  }

  async function clickCheck() {
    if (!state.map) {
      await analyzeSession();
      if (!state.map) return null;
    }
    state.busy = true;
    renderBar();
    try {
      if (state.map.demo) {
        HX.toast('Click check preview ready in real audio sessions (demo mode has no WAV file on disk)', 3600);
        return null;
      }
      const pv = await apiPost('/api/daw/tempo-map/click-preview', {
        key: state.key,
        path: state.path,
        session_dir: HX.songParts.folder() || null,
        fixes: state.fixes,
        post_card: true,
      });
      state.lastClickPreview = pv;
      const nUnsure = Array.isArray(pv.unsure_spots) ? pv.unsure_spots.length : 0;
      if (HX.toast) {
        HX.toast('Click check A/B card posted in chat ("Does the click sit right?")' + (nUnsure ? ' · ' + nUnsure + ' unsure spot' + (nUnsure === 1 ? '' : 's') : ''), 5200);
      }
      if (HX.emit) HX.emit('tempo-click-preview', pv);
      return pv;
    } catch (e) {
      if (HX.toast) HX.toast('Click check failed: ' + (e.message || e), 4000);
      return null;
    } finally {
      state.busy = false;
      renderBar();
    }
  }

  /* Put a tempo map on the session: one step in Undo History (js/regions.js), whether it comes from the lane or from its
     chat card. The message says what the engine really did to the clips, and a refusal is said, never swallowed. */
  async function applyMap(map) {
    if (typeof HX.applyTempoMapToSession !== 'function') return false;
    const pts = map.engine_points || [{ bar: 1, beat: 1, bpm: map.bpm || 120 }];
    const meters = map.engine_meters || [{ bar: 1, divisions_per_bar: 4, note_value: 4 }];
    let r;
    try {
      r = await HX.applyTempoMapToSession(pts, meters, map.bpm);
    } catch (e) {
      const why = e && e.message ? e.message : String(e);
      if (HX.toast) HX.toast('The tempo map was not applied: ' + (HX.cleanEngineError ? HX.cleanEngineError(why) : why), 5200);
      if (HX.log) HX.log('err', 'apply tempo map · ' + why);
      return false;
    }
    if (HX.toast) {
      HX.toast((map.steady
        ? 'Applied fixed tempo: ' + map.bpm + ' BPM · '
        : 'Applied tempo map (~' + Math.round(map.bpm) + ' BPM, the grid follows the playing) · ')
        + (HX.mcp && HX.mcp.connected ? HX.tempoMovedText(r) : 'demo song: only the grid changed'), 4600);
    }
    return true;
  }
  const applyToSession = () => (state.map ? applyMap(state.map) : Promise.resolve(false));
  /* the session already has this map (a file dropped into an empty song puts it there by itself) */
  function isApplied(map) {
    const g = HX.grid && HX.grid.map, pts = map && map.engine_points, ms = map && map.engine_meters;
    if (!g || !Array.isArray(g.tempos) || !Array.isArray(pts) || g.tempos.length !== pts.length) return false;
    const barOf = (x) => (x.bbt && x.bbt.bar) || x.bar || 1;
    if (!pts.every((p, i) => Math.abs(p.bpm - g.tempos[i].bpm) < 0.02 && barOf(p) === barOf(g.tempos[i]))) return false;
    return !Array.isArray(ms) || !Array.isArray(g.meters) || (ms.length === g.meters.length
      && ms.every((m, i) => barOf(m) === barOf(g.meters[i]) && m.divisions_per_bar === g.meters[i].divisionsPerBar && m.note_value === g.meters[i].noteValue));
  }

  /* ── Live Follow controls (BeatSeeker-class CausalFollower) ── */
  function syncLiveFromResp(r) {
    if (!r) return;
    state.live.active = !!r.active;
    if (r.feel) state.live.feel = r.feel;
    state.live.frozen = !!r.frozen;
    state.live.recording = !!r.recording;
    if (r.state) {
      if (typeof r.state.bpm === 'number') state.live.bpm = r.state.bpm;
      if (typeof r.state.confidence === 'number') state.live.confidence = r.state.confidence;
      state.live.locked = !!r.state.locked;
    }
    if (typeof r.beats_count === 'number') state.live.beatsCount = r.beats_count;
    if (typeof r.recorded_count === 'number') state.live.recordedCount = r.recorded_count;
    if (Array.isArray(r.tempo_curve)) state.live.curve = r.tempo_curve;
    if (r.recorded_map && Array.isArray(r.recorded_map.bars) && r.recorded_map.bars.length) {
      loadFromResult(r.recorded_map);
    }
    if (HX.arrange) HX.arrange.dirty = true;
    if (typeof HX.renderArrangeHeaders === 'function') HX.renderArrangeHeaders();
    renderBar();
  }

  function stopLivePoll() {
    if (state.live.pollTimer) {
      clearInterval(state.live.pollTimer);
      state.live.pollTimer = null;
    }
  }

  function startLivePoll() {
    stopLivePoll();
    state.live.pollTimer = setInterval(async () => {
      if (!state.live.active) return stopLivePoll();
      try {
        const r = await apiGet('/api/daw/tempo-map/live/state');
        syncLiveFromResp(r);
      } catch (_) {}
    }, 300);
  }

  async function toggleLive() {
    state.shown = true;
    try {
      if (!state.live.active) {
        const sr = (S && S.session && S.session.sampleRate) || 44100;
        const r = await apiPost('/api/daw/tempo-map/live/start', { feel: state.live.feel, sr });
        syncLiveFromResp(r);
        startLivePoll();
        if (HX.toast) HX.toast('Follow Live on (' + state.live.feel + ') · listening for tempo', 3200);
      } else {
        stopLivePoll();
        const r = await apiPost('/api/daw/tempo-map/live/stop', {});
        syncLiveFromResp(r);
        if (HX.toast) HX.toast('Follow Live stopped', 2400);
      }
      refreshArrange();
    } catch (e) {
      if (HX.toast) HX.toast('Follow Live error: ' + (e.message || e), 3600);
    }
  }

  async function setLiveFeel(feel) {
    state.live.feel = feel === 'relaxed' ? 'relaxed' : 'tight';
    renderBar();
    try {
      const r = await apiPost('/api/daw/tempo-map/live/config', { feel: state.live.feel });
      syncLiveFromResp(r);
    } catch (_) {}
  }

  async function toggleLiveLock() {
    const next = !state.live.frozen;
    state.live.frozen = next;
    renderBar();
    try {
      const r = await apiPost('/api/daw/tempo-map/live/config', { frozen: next });
      syncLiveFromResp(r);
      if (HX.toast) HX.toast(next ? ('Tempo locked at ' + state.live.bpm.toFixed(1) + ' BPM') : 'Tempo unlocked (following live)', 2400);
    } catch (_) {}
  }

  async function toggleLiveRecord() {
    const action = state.live.recording ? 'stop' : 'start';
    try {
      if (!state.live.active && action === 'start') {
        const sr = (S && S.session && S.session.sampleRate) || 44100;
        await apiPost('/api/daw/tempo-map/live/start', { feel: state.live.feel, sr, recording: true });
        startLivePoll();
      }
      const r = await apiPost('/api/daw/tempo-map/live/record', { action });
      syncLiveFromResp(r);
      if (HX.toast) {
        HX.toast(action === 'start' ? 'Recording live-followed tempo map…' : 'Saved followed tempo map — click Apply to write it to the session', 3800);
      }
    } catch (e) {
      if (HX.toast) HX.toast('Record tempo map error: ' + (e.message || e), 3600);
    }
  }

  /* ── Canvas Drawing: Tempo Curve Lane ── */
  function tempoBounds() {
    const vals = [];
    if (state.map && Array.isArray(state.map.tempo_curve)) {
      state.map.tempo_curve.forEach((p) => { if (p && p.bpm > 0) vals.push(p.bpm); });
    }
    if (state.live.active && state.live.curve.length) {
      state.live.curve.forEach((p) => { if (p && p[1] > 0) vals.push(p[1]); });
    }
    if (!vals.length) {
      const b = (S && S.session && S.session.tempo) || 120;
      return [Math.max(40, b - 20), Math.min(240, b + 20)];
    }
    const lo = Math.max(30, Math.floor((Math.min(...vals) - 8) / 5) * 5);
    const hi = Math.min(300, Math.ceil((Math.max(...vals) + 8) / 5) * 5);
    return [lo, Math.max(lo + 16, hi)];
  }

  function drawLane(ctx, r, g) {
    const { X, w, colors } = g;
    const isLight = !!(colors && colors.light);
    const top = r.y, hgt = r.hgt;
    ctx.save();
    ctx.fillStyle = isLight ? 'rgba(244, 246, 250, 0.96)' : 'rgba(18, 20, 26, 0.94)';
    ctx.fillRect(0, top, w, hgt);
    ctx.fillStyle = colors && colors['--line'] ? colors['--line'] : '#2a2c34';
    ctx.fillRect(0, top + hgt - 1, w, 1);

    const [lo, hi] = tempoBounds();
    const yForBpm = (bpm) => {
      const frac = (bpm - lo) / Math.max(1, hi - lo);
      return top + hgt - 14 - Math.max(0, Math.min(1, frac)) * (hgt - 28);
    };

    /* BPM horizontal guides */
    ctx.strokeStyle = isLight ? 'rgba(20, 24, 32, 0.08)' : 'rgba(255, 255, 255, 0.07)';
    ctx.lineWidth = 1;
    const midBpm = Math.round((lo + hi) / 2);
    [lo, midBpm, hi].forEach((b) => {
      const gy = Math.round(yForBpm(b)) + 0.5;
      ctx.beginPath(); ctx.moveTo(0, gy); ctx.lineTo(w, gy); ctx.stroke();
    });

    const m = state.map;
    if (!m && !state.live.active) {
      ctx.fillStyle = isLight ? 'rgba(20, 24, 32, 0.55)' : 'rgba(195, 202, 218, 0.62)';
      ctx.font = '12px system-ui, -apple-system, sans-serif';
      ctx.fillText('Click Map Song (or drop audio into an empty session) to see the tempo curve · or toggle Follow Live', 72, top + hgt / 2 + 4);
      ctx.restore();
      return;
    }

    /* Free-time bands */
    if (m && Array.isArray(m.free)) {
      m.free.forEach((fr) => {
        const x0 = X(secToViewBeat(fr.start));
        const x1 = X(secToViewBeat(fr.end));
        if (x1 < 0 || x0 > w) return;
        ctx.fillStyle = isLight ? 'rgba(200, 130, 20, 0.14)' : 'rgba(240, 179, 84, 0.14)';
        ctx.fillRect(x0, top + 1, Math.max(4, x1 - x0), hgt - 2);
        ctx.fillStyle = isLight ? '#8a5200' : '#f6c978';
        ctx.font = '10px system-ui, -apple-system, sans-serif';
        ctx.fillText('Free time', Math.max(54, x0 + 4), top + 13);
      });
    }

    /* Tempo curve polyline + area fill */
    const bars = (m && Array.isArray(m.bars)) ? m.bars.filter((b) => b && b.kind === 'bar') : [];
    if (bars.length) {
      ctx.beginPath();
      bars.forEach((b, idx) => {
        const bx = X(secToViewBeat(b.start));
        const by = yForBpm(b.bpm);
        if (idx === 0) ctx.moveTo(bx, by);
        else ctx.lineTo(bx, by);
      });
      const lastBar = bars[bars.length - 1];
      ctx.lineTo(X(secToViewBeat(lastBar.end || lastBar.start)), yForBpm(lastBar.bpm));
      ctx.strokeStyle = isLight ? '#158a52' : '#58d99a';
      ctx.lineWidth = 2;
      ctx.stroke();

      /* Confidence-colored bar nodes & non-overlapping bar labels */
      let lastLblX = -999;
      bars.forEach((b) => {
        const bx = X(secToViewBeat(b.start));
        if (bx < -20 || bx > w + 20) return;
        const by = yForBpm(b.bpm);
        const col = confColor(b.sure, b.pinned, isLight);
        /* Bar tick */
        ctx.strokeStyle = col;
        ctx.lineWidth = b.pinned ? 2 : 1;
        ctx.beginPath(); ctx.moveTo(Math.round(bx) + 0.5, top + 14); ctx.lineTo(Math.round(bx) + 0.5, top + hgt - 2); ctx.stroke();
        /* Node dot */
        ctx.fillStyle = col;
        ctx.beginPath();
        ctx.arc(bx, by, b.pinned ? 4.5 : 3.2, 0, Math.PI * 2);
        ctx.fill();
        /* Bar number label only when spaced >= 24 px apart and past the BPM axis pills */
        if (bx >= 50 && bx - lastLblX >= 24) {
          ctx.fillStyle = col;
          ctx.font = '10px system-ui, -apple-system, sans-serif';
          ctx.fillText(String(b.index), bx + 3, top + 11);
          lastLblX = bx;
        }
      });
    }

    /* BPM scale pills drawn on top so labels never collide with bar ticks */
    [lo, midBpm, hi].forEach((b) => {
      const gy = Math.round(yForBpm(b));
      const txt = String(b) + ' BPM';
      ctx.fillStyle = isLight ? 'rgba(244, 246, 250, 0.88)' : 'rgba(18, 20, 26, 0.86)';
      ctx.fillRect(3, gy - 11, 44, 12);
      ctx.fillStyle = isLight ? 'rgba(20, 24, 32, 0.72)' : 'rgba(210, 216, 230, 0.78)';
      ctx.font = '10px system-ui, -apple-system, sans-serif';
      ctx.fillText(txt, 6, gy - 2);
    });

    /* Live-follow trace overlay */
    if (state.live.active && state.live.curve.length >= 2) {
      ctx.beginPath();
      state.live.curve.forEach((pt, idx) => {
        const lx = X(secToViewBeat(pt[0]));
        const ly = yForBpm(pt[1]);
        if (idx === 0) ctx.moveTo(lx, ly);
        else ctx.lineTo(lx, ly);
      });
      ctx.strokeStyle = state.live.frozen ? '#5ec2ff' : '#f0b354';
      ctx.lineWidth = 2.2;
      ctx.stroke();
    }

    /* Active bar-line drag preview */
    if (state.drag) {
      const dx = Math.round(X(secToViewBeat(state.drag.curSec))) + 0.5;
      ctx.strokeStyle = '#5ec2ff';
      ctx.lineWidth = 2;
      ctx.beginPath(); ctx.moveTo(dx, top); ctx.lineTo(dx, top + hgt); ctx.stroke();
      ctx.fillStyle = '#121318';
      ctx.fillRect(dx + 4, top + 4, 126, 18);
      ctx.fillStyle = '#8fd4ff';
      ctx.font = '11px system-ui, -apple-system, sans-serif';
      ctx.fillText('Bar ' + state.drag.barIndex + ' → ' + state.drag.curSec.toFixed(2) + ' s', dx + 8, top + 16);
    }
    ctx.restore();
  }

  /* ── Canvas Drawing: Beat & Bar Lines Over Waveforms (Colored by Confidence) ── */
  function drawOverlay(ctx, o) {
    if (!state.shown || !state.overlayVisible || !state.map) return;
    const { R, X, w, inView, colors } = o;
    const isLight = !!(colors && colors.light);
    const audioRows = R.filter((r) => inView(r) && !r.lane && !r.autoLane && !r.tempoLane && !r.tempoMapLane && !r.chordLane && !r.lyricsLane && r.t && r.t.kind === 'audio' && !r.t.isMaster && !r.t.isReturn);
    if (!audioRows.length) return;
    const m = state.map;
    const bars = Array.isArray(m.bars) ? m.bars : [];
    const beats = Array.isArray(m.beats) ? m.beats : [];
    const free = Array.isArray(m.free) ? m.free : [];

    ctx.save();
    for (let ri = 0; ri < audioRows.length; ri++) {
      const r = audioRows[ri];
      const y0 = r.y + 1, rh = Math.max(4, r.hgt - 2);
      /* Free-time shaded passages */
      for (let fi = 0; fi < free.length; fi++) {
        const fr = free[fi];
        const x0 = X(secToViewBeat(fr.start)), x1 = X(secToViewBeat(fr.end));
        if (x1 < 0 || x0 > w) continue;
        ctx.fillStyle = isLight ? 'rgba(200, 130, 20, 0.12)' : 'rgba(240, 179, 84, 0.11)';
        ctx.fillRect(x0, y0, Math.max(4, x1 - x0), rh);
      }
      /* Beat lines */
      for (let bi = 0; bi < beats.length; bi++) {
        const bt = beats[bi];
        if (!bt || bt.beat === 1) continue;
        const bx = Math.round(X(secToViewBeat(bt.t))) + 0.5;
        if (bx < 0 || bx > w) continue;
        ctx.strokeStyle = confColor(bt.sure, bt.pinned, isLight);
        ctx.globalAlpha = 0.34;
        ctx.lineWidth = 1;
        ctx.setLineDash([]);
        ctx.beginPath(); ctx.moveTo(bx, y0); ctx.lineTo(bx, y0 + rh); ctx.stroke();
      }
      /* Bar lines colored by confidence (solid for high/mid, dashed for unsure < 0.65) */
      let lastPillX = -999;
      for (let ki = 0; ki < bars.length; ki++) {
        const bar = bars[ki];
        if (!bar || bar.kind !== 'bar') continue;
        const bx = Math.round(X(secToViewBeat(bar.start))) + 0.5;
        if (bx < -4 || bx > w + 4) continue;
        const col = confColor(bar.sure, bar.pinned, isLight);
        ctx.strokeStyle = col;
        ctx.globalAlpha = bar.pinned ? 0.96 : 0.82;
        ctx.lineWidth = bar.pinned ? 2 : 1.5;
        ctx.setLineDash(bar.sure < 0.65 && !bar.pinned ? [4, 3] : []);
        ctx.beginPath(); ctx.moveTo(bx, y0); ctx.lineTo(bx, y0 + rh); ctx.stroke();
        /* Top bar-handle badge on the first visible audio track (spaced >= 22 px apart so badges never collide) */
        if (ri === 0 && bx - lastPillX >= 22) {
          ctx.setLineDash([]);
          ctx.globalAlpha = 0.92;
          ctx.fillStyle = col;
          ctx.fillRect(bx - 1, y0, 18, 12);
          ctx.fillStyle = isLight ? '#ffffff' : '#101216';
          ctx.font = 'bold 9px system-ui, -apple-system, sans-serif';
          ctx.fillText(String(bar.index), bx + 2, y0 + 9);
          lastPillX = bx;
        }
      }
    }
    ctx.setLineDash([]);
    ctx.globalAlpha = 1;
    ctx.restore();
  }

  /* ── Hit-testing & Dragging a Bar Line ── */
  function findNearestBar(x, X, tolPx) {
    if (!state.map || !Array.isArray(state.map.bars)) return null;
    const tol = tolPx || 9;
    let best = null, bestDist = tol + 1;
    for (let i = 0; i < state.map.bars.length; i++) {
      const b = state.map.bars[i];
      if (!b || b.kind !== 'bar') continue;
      const bx = X(secToViewBeat(b.start));
      const d = Math.abs(bx - x);
      if (d < bestDist) { bestDist = d; best = b; }
    }
    return best;
  }

  function startBarDrag(e, bar, opts) {
    const { rect, B, lanesWrap } = opts;
    state.selectedBarIdx = bar.index;
    state.drag = { barIndex: bar.index, origSec: bar.start, curSec: bar.start };
    if (e.preventDefault) e.preventDefault();
    if (lanesWrap && lanesWrap.setPointerCapture) { try { lanesWrap.setPointerCapture(e.pointerId); } catch (_) {} }
    const move = (ev) => {
      const cx = (ev.clientX || 0) - rect.left;
      const nextSec = Math.max(0, viewBeatToSec(B(cx)));
      state.drag.curSec = Math.round(nextSec * 1000) / 1000;
      if (HX.arrange) HX.arrange.dirty = true;
      if (HX.info) HX.info('Dragging bar ' + bar.index + ' to ' + state.drag.curSec.toFixed(2) + ' s · release to re-solve');
    };
    const up = () => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', up);
      window.removeEventListener('pointercancel', up);
      const finished = state.drag;
      state.drag = null;
      if (HX.arrange) HX.arrange.dirty = true;
      if (finished && Math.abs(finished.curSec - finished.origSec) >= 0.015) {
        addFixAndSolve({ kind: 'bar', t: finished.curSec }, 'Pinned bar ' + finished.barIndex + ' at ' + finished.curSec.toFixed(2) + ' s');
      }
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up);
    window.addEventListener('pointercancel', up);
  }

  function pointerDown(e, hit, opts) {
    if (!state.map) {
      analyzeSession();
      return;
    }
    const x = (e.clientX || 0) - opts.rect.left;
    const bar = findNearestBar(x, opts.X, 11);
    if (bar) {
      startBarDrag(e, bar, opts);
      return;
    }
    /* Clicking an empty spot in the Tempo Map lane sets the playhead/insert position for "This is 1" */
    const sec = Math.max(0, viewBeatToSec(opts.B(x)));
    if (e.altKey) {
      markThisIsOne(sec);
    } else if (S && S.ui) {
      S.ui.insertBeat = Math.max(0, opts.B(x));
      if (HX.arrange) HX.arrange.dirty = true;
      if (HX.info) HX.info('Tempo Map · drag any bar line to pin and re-solve · ⌥-click to mark Bar 1');
    }
  }

  function overlayPointerDown(e, hit, opts) {
    if (!state.shown || !state.overlayVisible || !state.map) return false;
    if (!hit || !hit.row || !hit.row.t || hit.row.t.kind !== 'audio') return false;
    const yInRow = (e.clientY || 0) - opts.rect.top - hit.row.y;
    /* Only intercept drag in the top 16px bar-handle zone of the audio row so normal clip drags stay untouched */
    if (yInRow > 16) return false;
    const x = (e.clientX || 0) - opts.rect.left;
    const bar = findNearestBar(x, opts.X, 10);
    if (!bar) return false;
    startBarDrag(e, bar, opts);
    return true;
  }

  function contextMenu(cx, cy, beat) {
    if (!HX.openContextMenu) return;
    const sec = Math.max(0, viewBeatToSec(beat || 0));
    HX.openContextMenu(cx, cy, [
      { header: 'Tempo Map (' + sec.toFixed(2) + ' s)' },
      { label: 'Mark "This is 1" (downbeat here)', run: () => markThisIsOne(sec) },
      { label: 'Half tempo (÷2)', run: () => scaleTempo(0.5) },
      { label: 'Double tempo (×2)', run: () => scaleTempo(2.0) },
      { label: 'Mark free time here', run: () => markFreeTime() },
      { sep: true },
      { label: 'Check with click (A/B in chat)', run: () => clickCheck() },
      { label: 'Apply tempo map to session', run: () => applyToSession() },
    ], 'Tempo map actions');
  }

  /* ── Arrange Header & Control Bar DOM ── */
  function rows() {
    return state.shown ? [{ t: LANE_TRACK, y: 0, hgt: LANE_H, tempoMapLane: true }] : [];
  }

  function header() {
    if (!state.shown) return [];
    const m = state.map;
    const sub = state.busy ? 'Analyzing…'
      : state.live.active ? ('Live ' + state.live.bpm.toFixed(1) + ' BPM · ' + (state.live.frozen ? 'Locked' : state.live.feel))
      : m ? ((m.steady ? (m.bpm + ' BPM · fixed') : ('~' + Math.round(m.bpm) + ' BPM · follows')) + ' · ' + m.bars.filter((b) => b.kind === 'bar').length + ' bars')
      : songHasMap() ? 'In your song' : 'Not mapped yet';
    return [h('div.th.tempo-map', {
      style: { height: LANE_H + 'px' },
      role: 'group',
      tabindex: '0',
      'data-hk': 'tempo-map',
      'aria-label': 'Tempo Map: ' + sub,
    },
      h('div.tm-hdr-top', null,
        h('span.tm-dot.' + (state.live.active ? 'live' : (m ? confTier(m.confidence && m.confidence.bars, false) : 'mid'))),
        h('b', null, 'Tempo Map')),
      h('div.tm-hdr-sub', null, sub),
      h('div.tm-hdr-btns', null,
        h('button.tm-btn', { type: 'button', onclick: () => analyzeSession(), disabled: state.busy, 'aria-label': 'Map song tempo' }, 'Map'),
        h('button.tm-btn' + (state.live.active ? '.on' : ''), { type: 'button', 'aria-pressed': String(state.live.active), onclick: () => toggleLive(), 'aria-label': 'Toggle Follow Live' }, 'Live')))];
  }

  function ensureBarMounted() {
    if (typeof document === 'undefined' || typeof document.getElementById !== 'function') return null;
    if (barEl && barEl.isConnected) return barEl;
    const arrView = document.getElementById('viewArrange') || document.querySelector('.arrange');
    if (!arrView) return null;
    const body = arrView.querySelector('.arr-body');
    barEl = h('div.tm-bar#tempoMapBar', { role: 'toolbar', 'aria-label': 'Tempo Map & Live Follow controls', hidden: !state.shown });
    if (body && body.parentNode === arrView) arrView.insertBefore(barEl, body);
    else arrView.append(barEl);
    return barEl;
  }

  /* the bars of the open song already follow a recording (applied before it was opened again), though nothing was mapped here since */
  const songHasMap = () => !!(HX.grid && HX.grid.map && HX.grid.map.tempos.length > 1);

  function renderBar() {
    const el = ensureBarMounted();
    if (!el) return;
    el.hidden = !state.shown;
    if (!state.shown) return;
    el.textContent = '';

    const m = state.map;
    const summaryText = state.busy ? 'Mapping tempo…'
      : m ? ((m.steady ? (m.bpm + ' BPM') : ('~' + Math.round(m.bpm) + ' BPM')) + (m.wander_pct ? (' · ±' + (m.wander_pct / 2).toFixed(1) + '%') : ''))
      : songHasMap() ? 'Your song has its tempo map' : 'No tempo map yet';
    const badgeCls = state.live.active
      ? (state.live.frozen ? 'tm-badge.is-frozen' : 'tm-badge.is-live')
      : (m ? (m.steady ? 'tm-badge.is-steady' : 'tm-badge.is-follow') : 'tm-badge');
    const badgeLabel = state.live.active
      ? (state.live.frozen ? ('Locked ' + state.live.bpm.toFixed(1) + ' BPM') : ('Live ' + state.live.bpm.toFixed(1) + ' BPM' + (state.live.locked ? ' · locked' : ' · listening')))
      : (m ? (m.steady ? 'Fixed grid' : 'Follows playing') : 'Ready');

    const meterCur = (m && Array.isArray(m.meter) && m.meter.length === 2) ? (m.meter[0] + '/' + m.meter[1]) : 'auto';
    const meterSel = h('select.tm-select#tmMeterSel', {
      'aria-label': 'Time signature override',
      onchange: (e) => setMeter(e.target.value),
    },
      ...['auto', '4/4', '3/4', '6/8', '2/4', '5/4', '7/8'].map((opt) =>
        h('option', { value: opt, selected: (opt === 'auto' && !state.fixes.some((f) => f && f.kind === 'meter')) || opt === meterCur }, opt === 'auto' ? 'Meter: Auto' : opt)));

    el.append(
      h('div.tm-group', null,
        h('span.tm-summary', null, summaryText),
        h('span.' + badgeCls, { id: 'tmStatusBadge' }, badgeLabel),
        h('button.tm-btn#tmMapBtn', { type: 'button', disabled: state.busy, onclick: () => analyzeSession() }, m ? 'Re-map' : 'Map song')),
      h('span.tm-sep', { 'aria-hidden': 'true' }),
      h('div.tm-group', { role: 'group', 'aria-label': 'Tempo map edits' },
        h('button.tm-btn#tmThisIsOneBtn', { type: 'button', disabled: !m || state.busy, title: 'Mark playhead or cursor as Bar 1 (downbeat)', onclick: () => markThisIsOne() }, 'This is 1'),
        state.tapMode
          ? h('button.tm-btn.on#tmTapBtn', { type: 'button', onclick: () => recordTap() }, 'Tap (' + state.tapTimes.length + ')')
          : h('button.tm-btn#tmTapBtn', { type: 'button', disabled: !m || state.busy, onclick: () => toggleTapMode() }, 'Tap tempo'),
        state.tapMode ? h('button.tm-btn.pri#tmTapDoneBtn', { type: 'button', onclick: () => finishTapMode() }, 'Done taps') : null,
        h('button.tm-btn#tmHalfBtn', { type: 'button', disabled: !m || state.busy, title: 'Half tempo (÷2)', onclick: () => scaleTempo(0.5) }, '÷2'),
        h('button.tm-btn#tmDoubleBtn', { type: 'button', disabled: !m || state.busy, title: 'Double tempo (×2)', onclick: () => scaleTempo(2.0) }, '×2'),
        meterSel,
        h('button.tm-btn#tmFreeBtn', { type: 'button', disabled: !m || state.busy, title: 'Mark selected range as free time', onclick: () => markFreeTime() }, 'Free time'),
        state.fixes.length ? h('button.tm-btn#tmUndoFixBtn', { type: 'button', disabled: state.busy, onclick: () => undoFix() }, 'Undo fix (' + state.fixes.length + ')') : null),
      h('span.tm-sep', { 'aria-hidden': 'true' }),
      h('div.tm-group', { role: 'group', 'aria-label': 'Preview and apply' },
        h('button.tm-btn#tmClickCheckBtn', { type: 'button', disabled: !m || state.busy, onclick: () => clickCheck() }, 'Check with click'),
        m && isApplied(m)
          ? h('button.tm-btn#tmApplyBtn', { type: 'button', disabled: true, title: 'The bars of this session follow this map' }, 'In the session ✓')
          : h('button.tm-btn.pri#tmApplyBtn', { type: 'button', disabled: !m || state.busy, onclick: () => applyToSession() }, 'Apply to session')),
      h('span.tm-sep', { 'aria-hidden': 'true' }),
      h('div.tm-group', { role: 'group', 'aria-label': 'Follow live controls' },
        h('button.tm-btn#tmFollowLiveBtn' + (state.live.active ? '.on' : ''), {
          type: 'button',
          'aria-pressed': String(state.live.active),
          onclick: () => toggleLive(),
        }, 'Follow live'),
        h('div.tm-seg', { role: 'group', 'aria-label': 'Follow feel' },
          h('button.tm-btn#tmFeelTight' + (state.live.feel === 'tight' ? '.on' : ''), {
            type: 'button',
            'aria-pressed': String(state.live.feel === 'tight'),
            onclick: () => setLiveFeel('tight'),
          }, 'Tight'),
          h('button.tm-btn#tmFeelRelaxed' + (state.live.feel === 'relaxed' ? '.on' : ''), {
            type: 'button',
            'aria-pressed': String(state.live.feel === 'relaxed'),
            onclick: () => setLiveFeel('relaxed'),
          }, 'Relaxed')),
        h('button.tm-btn#tmLiveLockBtn' + (state.live.frozen ? '.on' : ''), {
          type: 'button',
          'aria-pressed': String(state.live.frozen),
          onclick: () => toggleLiveLock(),
        }, state.live.frozen ? 'Locked' : 'Lock'),
        h('button.tm-btn.rec#tmLiveRecBtn' + (state.live.recording ? '.on' : ''), {
          type: 'button',
          'aria-pressed': String(state.live.recording),
          onclick: () => toggleLiveRecord(),
        }, state.live.recording ? 'Stop rec map' : 'Record map')),
      h('div.tm-legend', { 'aria-label': 'Confidence legend' },
        h('span.tm-legend-item', null, h('span.tm-dot.high'), 'Sure'),
        h('span.tm-legend-item', null, h('span.tm-dot.mid'), 'Fair'),
        h('span.tm-legend-item', null, h('span.tm-dot.low'), 'Unsure'))
    );
  }

  function toggle(force) {
    state.shown = typeof force === 'boolean' ? force : !state.shown;
    refreshArrange();
    return state.shown;
  }

  function open() {
    return toggle(true);
  }

  function info(hit) {
    if (state.live.active) {
      return 'Follow Live (' + state.live.feel + ') · ' + state.live.bpm.toFixed(1) + ' BPM · Lock freezes tempo · Record map saves it for overdubs';
    }
    return 'Tempo Map · drag any bar line to pin and re-solve · ⌥-click to mark Bar 1 · right-click for menu';
  }

  /* ── Register Arrange suggestion chip tool via public HX.chatSuggest hook ── */
  function registerSuggestTool() {
    if (HX.chatSuggest && typeof HX.chatSuggest.registerTool === 'function') {
      HX.chatSuggest.registerTool('map_human_tempo', (ctx) => {
        if (typeof HX.setView === 'function') HX.setView('arrange');
        open();
        return analyzeSession({ clip: ctx && ctx.selectedClip });
      });
    }
  }
  registerSuggestTool();
  if (HX.on) {
    HX.on('ready', registerSuggestTool);
    HX.on('session', () => {
      if (state.map && state.of !== sessionId()) clearMap();   // another song was opened: its bars are not these
      if (state.shown) refreshArrange();
    });
    HX.on('grid-read', () => { if (state.shown) renderBar(); });      // the bars of the session are known again after it was read
    HX.on('tempo-change', () => { if (state.shown) renderBar(); });   // applied, taken back or replaced: the button says which
    HX.on('chat-card-action', (ev) => {
      if (!ev || !ev.card || ev.actionId !== 'apply') return;
      if (!ev.res || !ev.res.ok) return;                 // the press was refused (answered already, expired, no connection): nothing is applied
      const d = ev.card.data;
      if (d && Array.isArray(d.engine_points) && d.engine_points.length) applyMap(d);
    });
  }

  HX.tempoMapLane = {
    LANE_H,
    state,
    isShown: () => !!state.shown,
    toggle,
    open,
    rows,
    header,
    drawLane,
    drawOverlay,
    pointerDown,
    overlayPointerDown,
    contextMenu,
    info,
    confTier,
    confColor,
    loadFromResult,
    clearMap,
    analyzeSession,
    analyzeClip,
    resolveWithFixes,
    addFixAndSolve,
    markThisIsOne,
    scaleTempo,
    setMeter,
    markFreeTime,
    toggleTapMode,
    recordTap,
    finishTapMode,
    undoFix,
    clickCheck,
    applyToSession,
    toggleLive,
    setLiveFeel,
    toggleLiveLock,
    toggleLiveRecord,
    renderBar,
  };
})();
