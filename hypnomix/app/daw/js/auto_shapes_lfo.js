/* HypnoMix · Automation Shapes & Real-Time Audio-Thread Modulators (LFO / Env Follower / MSEG Shaper).
   - HX.autoShapes: pure breakpoint curve generator for sine, triangle, saw_up, saw_down,
     square, ramp_up, ramp_down, and s_curve, plus one-undo-step insertion into an automation lane.
   - HX.lfo: LFO, Envelope Follower, and MSEG Shaper evaluator + real-time Engine 0.6.0 MCP wiring
     (mod_list, mod_add, mod_set, mod_remove, mod_map, mod_unmap) with current-track and cross-track
     parameter mapping, and honest legacy-engine detection on <0.6.0 engines. */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});
  const clamp = (v, lo, hi) => (v < lo ? lo : v > hi ? hi : v);
  const round4 = (v) => Math.round(v * 1e4) / 1e4;
  const EPS_BEAT = 1e-4;

  /* ── Automation Shapes ── */
  const SHAPE_IDS = [
    's_curve_rise', 's_curve_fall', 'ramp_up', 'ramp_down',
    'sine', 'triangle', 'square', 'saw_up', 'saw_down',
    'duck_pump', 'random_steps', 's_curve',
  ];
  const SHAPE_LABELS = {
    s_curve_rise: 'S-Curve Rise',
    s_curve_fall: 'S-Curve Fall',
    ramp_up: 'Linear Ramp Up',
    ramp_down: 'Linear Ramp Down',
    sine: 'Sine Wave',
    triangle: 'Triangle',
    square: 'Square',
    saw_up: 'Sawtooth Up',
    saw_down: 'Sawtooth Down',
    duck_pump: 'Duck 1/4 Pump',
    random_steps: 'Random Steps',
    s_curve: 'S-Curve',
  };

  const MAX_CYCLES = 512;
  function generate(shape, startBeat, endBeat, minVal, maxVal, cycles) {
    const s = Number(startBeat);
    const e = Number(endBeat);
    if (!Number.isFinite(s) || !Number.isFinite(e) || e <= s) return [];
    const lo = Number.isFinite(Number(minVal)) ? Number(minVal) : 0;
    const hi = Number.isFinite(Number(maxVal)) ? Number(maxVal) : 1;
    /* capped: a typo like 10000 cycles used to build ~10^5 points per loop and freeze the UI */
    const cyc = Math.min(MAX_CYCLES, Math.max(0.25, Number.isFinite(Number(cycles)) && Number(cycles) > 0 ? Number(cycles) : 1));
    const span = e - s;
    const kind = SHAPE_IDS.includes(shape) ? shape : 'sine';
    const pts = [];
    const push = (beat, val) => {
      const b = round4(clamp(beat, s, e));
      const v = round4(val);
      if (pts.length && Math.abs(pts[pts.length - 1].beat - b) < 1e-6 && Math.abs(pts[pts.length - 1].value - v) < 1e-6) return;
      pts.push({ beat: b, value: v });
    };

    if (kind === 'sine') {
      const steps = clamp(Math.round(cyc * 24), 16, 256);
      for (let i = 0; i <= steps; i++) {
        const u = i / steps;
        const norm = 0.5 + 0.5 * Math.sin(2 * Math.PI * cyc * u);
        push(s + u * span, lo + (hi - lo) * norm);
      }
      return pts;
    }

    if (kind === 's_curve' || kind === 's_curve_rise' || kind === 's_curve_fall') {
      const falling = kind === 's_curve_fall';
      const nCyc = Math.max(1, Math.round(cyc));
      const stepsPer = 16;
      const cSpan = span / nCyc;
      for (let c = 0; c < nCyc; c++) {
        const cs = s + c * cSpan;
        for (let i = 0; i <= stepsPer; i++) {
          const u = i / stepsPer;
          const ease = 0.5 * (1 - Math.cos(Math.PI * u));
          const norm = falling ? (1 - ease) : ease;
          const b = c > 0 && i === 0 ? cs + EPS_BEAT : cs + u * cSpan;
          push(b, lo + (hi - lo) * norm);
        }
      }
      return pts;
    }

    if (kind === 'duck_pump') {
      /* Quarter-note sidechain pump: sharp dip at each beat, smooth recovery to hi */
      const nCyc = Math.min(MAX_CYCLES, Math.max(1, Math.round(span >= 1 ? span : cyc)));
      const cSpan = span / nCyc;
      const stepsPer = 8;
      for (let c = 0; c < nCyc; c++) {
        const cs = s + c * cSpan;
        const ce = c === nCyc - 1 ? e : cs + cSpan;
        push(c > 0 ? cs + EPS_BEAT : cs, lo);
        for (let i = 1; i <= stepsPer; i++) {
          const u = i / stepsPer;
          const norm = Math.pow(u, 0.55);
          const b = i === stepsPer ? (c < nCyc - 1 ? ce - EPS_BEAT : ce) : cs + u * cSpan;
          push(b, lo + (hi - lo) * norm);
        }
      }
      return pts;
    }

    if (kind === 'random_steps') {
      /* Stepped sample-and-hold random automation (deterministic per step index) */
      const nSteps = clamp(Math.round(cyc * 4), 2, 64);
      const stepSpan = span / nSteps;
      for (let c = 0; c < nSteps; c++) {
        const cs = s + c * stepSpan;
        const ce = c === nSteps - 1 ? e : cs + stepSpan;
        const hv = Math.sin((c + 1) * 12.9898 + s * 78.233) * 43758.5453;
        const norm = hv - Math.floor(hv);
        const val = lo + (hi - lo) * norm;
        push(c > 0 ? cs + EPS_BEAT : cs, val);
        push(c < nSteps - 1 ? ce - EPS_BEAT : ce, val);
      }
      return pts;
    }

    if (kind === 'triangle') {
      const nCyc = Math.max(1, Math.round(cyc));
      const cSpan = span / nCyc;
      for (let c = 0; c < nCyc; c++) {
        const cs = s + c * cSpan;
        push(cs, lo);
        push(cs + cSpan * 0.5, hi);
        if (c === nCyc - 1) push(e, lo);
      }
      return pts;
    }

    if (kind === 'saw_up' || kind === 'ramp_up') {
      const nCyc = Math.max(1, Math.round(cyc));
      const cSpan = span / nCyc;
      for (let c = 0; c < nCyc; c++) {
        const cs = s + c * cSpan;
        const ce = c === nCyc - 1 ? e : cs + cSpan;
        push(c > 0 ? cs + EPS_BEAT : cs, lo);
        push(c < nCyc - 1 ? ce - EPS_BEAT : ce, hi);
      }
      return pts;
    }

    if (kind === 'saw_down' || kind === 'ramp_down') {
      const nCyc = Math.max(1, Math.round(cyc));
      const cSpan = span / nCyc;
      for (let c = 0; c < nCyc; c++) {
        const cs = s + c * cSpan;
        const ce = c === nCyc - 1 ? e : cs + cSpan;
        push(c > 0 ? cs + EPS_BEAT : cs, hi);
        push(c < nCyc - 1 ? ce - EPS_BEAT : ce, lo);
      }
      return pts;
    }

    if (kind === 'square') {
      const nCyc = Math.max(1, Math.round(cyc));
      const cSpan = span / nCyc;
      for (let c = 0; c < nCyc; c++) {
        const cs = s + c * cSpan;
        const mid = cs + cSpan * 0.5;
        const ce = c === nCyc - 1 ? e : cs + cSpan;
        push(c > 0 ? cs + EPS_BEAT : cs, hi);
        push(mid - EPS_BEAT, hi);
        push(mid + EPS_BEAT, lo);
        push(c < nCyc - 1 ? ce - EPS_BEAT : ce, lo);
      }
      return pts;
    }

    return pts;
  }

  const MENU_SHAPES = [
    's_curve_rise', 's_curve_fall', 'ramp_up', 'ramp_down',
    'sine', 'triangle', 'square', 'saw_up', 'duck_pump', 'random_steps',
  ];

  function activeRange(track, control) {
    const s2b = typeof HX.secToBeats === 'function' ? HX.secToBeats : (s) => s * 2;
    const rs = HX.auto && HX.auto.rangeSel;
    if (rs && track && rs.trackId === track.id && (!control || rs.control === control) && rs.endSec > rs.startSec) {
      return { startBeat: round4(s2b(rs.startSec)), endBeat: round4(s2b(rs.endSec)) };
    }
    const S = HX.S || {};
    const sess = S.session;
    if (sess && sess.loop && typeof sess.loop.start === 'number' && typeof sess.loop.end === 'number' && sess.loop.end > sess.loop.start) {
      return { startBeat: sess.loop.start, endBeat: sess.loop.end };
    }
    if (S.ui && S.ui.clipId && sess && Array.isArray(sess.tracks)) {
      for (let i = 0; i < sess.tracks.length; i++) {
        const clips = (sess.tracks[i] && sess.tracks[i].clips) || [];
        for (let j = 0; j < clips.length; j++) {
          if (clips[j] && clips[j].id === S.ui.clipId && (clips[j].length > 0 || clips[j].len > 0)) {
            const len = clips[j].length || clips[j].len;
            return { startBeat: clips[j].start, endBeat: clips[j].start + len };
          }
        }
      }
    }
    const pos = typeof HX.pos === 'function' ? Number(HX.pos()) : 0;
    if (HX.grid && HX.grid.many && HX.grid.many()) {      /* the bars of a song with several tempos are not all as long */
      const bar = Math.floor(HX.barOf(Number.isFinite(pos) ? pos : 0) + 0.001);
      return { startBeat: HX.barStart(bar), endBeat: HX.barStart(bar + 4) };
    }
    const startBeat = Number.isFinite(pos) ? Math.max(0, Math.floor(pos / 4) * 4) : 0;
    return { startBeat, endBeat: startBeat + 16 };
  }

  function insertIntoLane(track, control, shape, opts) {
    if (!track || !HX.auto || typeof HX.auto.write !== 'function') return Promise.resolve(null);
    const o = opts || {};
    const rng = (typeof o.startBeat === 'number' && typeof o.endBeat === 'number')
      ? { startBeat: o.startBeat, endBeat: o.endBeat }
      : activeRange(track, control);
    const d = HX.auto.data && HX.auto.data[track.id];
    const info = d && d.controls ? d.controls.find((c) => c.control === control) : null;
    const isLevel = HX.auto.rules && HX.auto.rules.isLevel ? HX.auto.rules.isLevel(control) : false;
    let minVal = typeof o.minVal === 'number' ? o.minVal : null;
    let maxVal = typeof o.maxVal === 'number' ? o.maxVal : null;

    if (minVal == null || maxVal == null) {
      if (isLevel) {
        const cur = info && typeof info.current === 'number' ? info.current : 0;
        if (shape === 'duck_pump') {
          const depth = (HX.auto.mode || HX.auto.fullRange || o.freeRange) ? 8.0 : 2.5;
          minVal = minVal == null ? Math.max(-60, cur - depth) : minVal;
          maxVal = maxVal == null ? cur : maxVal;
        } else {
          minVal = minVal == null ? cur - 2.0 : minVal;
          maxVal = maxVal == null ? cur + 2.0 : maxVal;
        }
      } else if (control === 'pan_azimuth' || control === 'pan_width') {
        minVal = minVal == null ? -0.8 : minVal;
        maxVal = maxVal == null ? 0.8 : maxVal;
      } else if (control === 'mute') {
        minVal = minVal == null ? 0 : minVal;
        maxVal = maxVal == null ? 1 : maxVal;
      } else {
        minVal = minVal == null ? (info && typeof info.min === 'number' ? info.min : 0) : minVal;
        maxVal = maxVal == null ? (info && typeof info.max === 'number' ? info.max : 1) : maxVal;
      }
    }

    const singleCycle = shape === 'ramp_up' || shape === 'ramp_down' || shape === 's_curve' || shape === 's_curve_rise' || shape === 's_curve_fall';
    const cycles = typeof o.cycles === 'number' ? o.cycles : (singleCycle ? 1 : 2);
    const rawPts = generate(shape, rng.startBeat, rng.endBeat, minVal, maxVal, cycles);
    if (!rawPts.length) return Promise.resolve(null);

    const b2s = typeof HX.beatsToSec === 'function' ? HX.beatsToSec : (b) => b * 0.5;
    const points = rawPts.map((p) => ({ time: round4(b2s(p.beat)), value: p.value }));
    const startSec = round4(b2s(rng.startBeat));
    const endSec = round4(b2s(rng.endBeat));
    const call = {
      tool: 'automation_write',
      args: {
        track_id: track.id,
        control,
        points,
        mode: 'replace-range',
        curve: 'linear',
        start: startSec,
        end: endSec,
        guard: false,
      },
    };
    const name = SHAPE_LABELS[shape] || shape;
    const ctrlName = info ? info.name : control;
    return HX.auto.write(track, control, call, 'Insert ' + name + ' shape on ' + ctrlName + ' of ' + track.name, { freeRange: true });
  }

  HX.autoShapes = {
    SHAPES: SHAPE_IDS,
    MENU_SHAPES,
    LABELS: SHAPE_LABELS,
    generate,
    activeRange,
    insertIntoLane,
  };

  /* ── Real-Time Modulators (LFO / Env Follower / MSEG Shaper) ── */
  const MODES = ['lfo', 'env', 'shaper'];
  const MODE_LABELS = { lfo: 'LFO', env: 'Env Follower', shaper: 'Shaper' };
  const LFO_SHAPES = ['sine', 'triangle', 'saw_up', 'saw_down', 'square', 'random_sh'];
  const LFO_SHAPE_LABELS = {
    sine: 'Sine',
    triangle: 'Triangle',
    saw_up: 'Saw Up',
    saw_down: 'Saw Down',
    square: 'Square',
    random_sh: 'S&H',
  };
  const SYNC_BEATS = {
    '4/1': 16,
    '2/1': 8,
    '1/1': 4,
    '1/2': 2,
    '1/4': 1,
    '1/8': 0.5,
    '1/16': 0.25,
  };
  const SYNC_RATES = ['free', '4/1', '2/1', '1/1', '1/2', '1/4', '1/8', '1/16'];
  const LEGACY_MOD_NOTICE = 'Upgrade to Engine 0.6.0 for real-time modulation (or use Automation Shapes)';

  function defaultShaperPoints() {
    return [
      { x: 0, y: 0 },
      { x: 0.25, y: 1 },
      { x: 0.6, y: 0.35 },
      { x: 1, y: 0 },
    ];
  }

  function normShaperPoints(pts) {
    if (!Array.isArray(pts) || pts.length < 2) return defaultShaperPoints();
    /* clamp() passes NaN through, so a hand-edited or corrupt point broke the sort and the curve */
    const fin = (v, d) => (Number.isFinite(Number(v)) ? Number(v) : d);
    const out = pts.map((p, i) => ({
      x: round4(clamp(fin(p && p.x, i / (pts.length - 1)), 0, 1)),
      y: round4(clamp(fin(p && p.y, 0.5), 0, 1)),
    })).sort((a, b) => a.x - b.x);
    out[0].x = 0;
    out[out.length - 1].x = 1;
    return out;
  }

  function hasEngineModTools() {
    return !!(HX.mcp && HX.mcp.connected && HX.mcp.has && HX.mcp.has('mod_add'));
  }

  function isLegacyEngine() {
    return !!(HX.mcp && HX.mcp.connected && !(HX.mcp.has && HX.mcp.has('mod_add')));
  }

  function syncToHz(syncRate, bpm) {
    const beats = SYNC_BEATS[syncRate];
    if (!beats) return null;
    const tempo = Number.isFinite(Number(bpm)) && Number(bpm) > 0 ? Number(bpm) : 120;
    return (tempo / 60) / beats;
  }

  function evalWaveform(shape, phase) {
    const p = ((phase % 1) + 1) % 1;
    if (shape === 'triangle') return p < 0.5 ? (p * 4 - 1) : (3 - p * 4);
    if (shape === 'saw_up') return p * 2 - 1;
    if (shape === 'saw_down') return 1 - p * 2;
    if (shape === 'square') return p < 0.5 ? 1 : -1;
    if (shape === 'random_sh') {
      const step = Math.floor(phase * 4);
      const x = Math.sin(step * 12.9898 + 78.233) * 43758.5453;
      return (x - Math.floor(x)) * 2 - 1;
    }
    return Math.sin(2 * Math.PI * p);
  }

  function evalShaper(points, phase) {
    const pts = normShaperPoints(points);
    const p = ((phase % 1) + 1) % 1;
    if (p <= pts[0].x) return pts[0].y;
    for (let i = 0; i < pts.length - 1; i++) {
      const a = pts[i], b = pts[i + 1];
      if (p >= a.x && p <= b.x) {
        const span = b.x - a.x;
        const u = span > 1e-6 ? (p - a.x) / span : 0;
        return a.y + (b.y - a.y) * u;
      }
    }
    return pts[pts.length - 1].y;
  }

  function readRealTrackAudioNorm(track) {
    if (!track) return null;
    const lm = HX.liveMeters && HX.liveMeters[track.id];
    const m = (track && track.meter) || lm || null;
    if (!m) return null;
    const db = Number.isFinite(m.rms) ? m.rms
      : (Number.isFinite(m.l) && Number.isFinite(m.r) ? Math.max(m.l, m.r)
        : (Number.isFinite(m.pk) ? m.pk : -96));
    if (db <= -72) return 0;
    return clamp((db + 60) / 60, 0, 1);
  }

  function evaluate(lfo, timeSec, opts) {
    if (!lfo || lfo.enabled === false) return lfo && typeof lfo.offset === 'number' ? clamp(lfo.offset, 0, 1) : 0.5;
    const o = opts || {};
    const depth = clamp(Number.isFinite(Number(lfo.depth)) ? Number(lfo.depth) : 0.5, 0, 1);
    const offset = clamp(Number.isFinite(Number(lfo.offset)) ? Number(lfo.offset) : 0.5, 0, 1);

    if (lfo.mode === 'env') {
      const rawIn = Number.isFinite(Number(o.inputLevel))
        ? Number(o.inputLevel)
        : (readRealTrackAudioNorm(o.track) || 0);
      const gain = clamp(Number.isFinite(Number(lfo.gain)) ? Number(lfo.gain) : 1, 0, 4);
      const sens = clamp(Number.isFinite(Number(lfo.sensitivity)) ? Number(lfo.sensitivity) : 0.5, 0.05, 1);
      const inp = clamp(Math.pow(clamp(rawIn * gain, 0, 1), 1.5 - sens), 0, 1);
      const dt = Number.isFinite(Number(o.dtSec)) && Number(o.dtSec) > 0 ? Number(o.dtSec) : null;
      let env = inp;
      if (dt != null && typeof lfo._envState === 'number' && !Number.isFinite(lfo._envState)) lfo._envState = 0;
      if (dt != null && typeof lfo._envState === 'number') {
        const atk = Math.max(1, Number(lfo.attackMs) || 15) / 1000;
        const rel = Math.max(1, Number(lfo.releaseMs) || 120) / 1000;
        const coeff = inp > lfo._envState ? (1 - Math.exp(-dt / atk)) : (1 - Math.exp(-dt / rel));
        env = lfo._envState + (inp - lfo._envState) * coeff;
        lfo._envState = env;
      }
      return clamp(offset + (env - 0.5) * depth, 0, 1);
    }

    const bpm = Number.isFinite(Number(o.bpm)) ? Number(o.bpm) : (HX.S && HX.S.session && HX.S.session.tempo) || 120;
    const hz = lfo.syncRate && lfo.syncRate !== 'free'
      ? (syncToHz(lfo.syncRate, bpm) || 1)
      : Math.max(0.01, Number.isFinite(Number(lfo.rateHz)) ? Number(lfo.rateHz) : 1);
    const ph = (Number.isFinite(Number(lfo.phase)) ? Number(lfo.phase) : 0) + (Number(timeSec) || 0) * hz;

    if (lfo.mode === 'shaper') {
      const raw01 = evalShaper(lfo.points, ph);
      const v = offset + (raw01 - 0.5) * depth;
      return Number.isFinite(v) ? clamp(v, 0, 1) : offset;
    }

    const raw = evalWaveform(lfo.shape || 'sine', ph);
    const smooth = clamp(Number.isFinite(Number(lfo.smooth)) ? Number(lfo.smooth) : 0, 0, 1);
    const shaped = smooth > 0 ? raw * (1 - smooth * 0.35) : raw;
    const v = offset + shaped * 0.5 * depth;
    /* a bad tempo (NaN BPM) made the phase NaN, and NaN went straight to the engine */
    return Number.isFinite(v) ? clamp(v, 0, 1) : offset;
  }

  function samplePreview(lfo, count, timeOffsetSec, bpm, track) {
    const n = clamp(Math.round(count || 48), 8, 256);
    const out = new Array(n);
    const t0 = Number(timeOffsetSec) || 0;
    const windowSec = 2.0;

    if (lfo && lfo.mode === 'shaper') {
      const depth = clamp(Number.isFinite(Number(lfo.depth)) ? Number(lfo.depth) : 0.5, 0, 1);
      const offset = clamp(Number.isFinite(Number(lfo.offset)) ? Number(lfo.offset) : 0.5, 0, 1);
      for (let i = 0; i < n; i++) {
        const u = i / (n - 1);
        const y = evalShaper(lfo.points, u);
        out[i] = clamp(offset + (y - 0.5) * depth, 0, 1);
      }
      return out;
    }

    if (lfo && lfo.mode === 'env') {
      const realLvl = readRealTrackAudioNorm(track);
      if (track && realLvl != null) {
        if (!Array.isArray(lfo._envHistory) || lfo._envHistory.length !== n) {
          lfo._envHistory = new Array(n).fill(evaluate(lfo, t0, { bpm, inputLevel: 0 }));
        }
        const curVal = evaluate(lfo, t0, { bpm, inputLevel: realLvl, dtSec: 1 / 30 });
        lfo._envHistory.push(curVal);
        while (lfo._envHistory.length > n) lfo._envHistory.shift();
        return lfo._envHistory.slice();
      }
    }

    for (let i = 0; i < n; i++) {
      const u = i / (n - 1);
      if (lfo && lfo.mode === 'env') {
        const demoPulse = Math.max(0, Math.sin(Math.PI * ((u * 2 + t0 * 0.6) % 1)) * Math.exp(-((u * 2 + t0 * 0.6) % 1) * 1.4));
        out[i] = evaluate(lfo, t0 + u * windowSec, { bpm, inputLevel: demoPulse });
      } else {
        out[i] = evaluate(lfo, t0 + u * windowSec, { bpm });
      }
    }
    return out;
  }

  let seq = 0;
  let mapSeq = 0;
  const byTrack = {};

  const WAVEFORM_TO_ENGINE = {
    sine: 'sine',
    tri: 'triangle',
    saw: 'saw_up',
    square: 'square',
    s_h: 'sample_hold',
  };
  const WAVEFORM_FROM_ENGINE = {
    sine: 'sine',
    triangle: 'tri',
    tri: 'tri',
    saw_up: 'saw',
    saw_down: 'saw',
    saw: 'saw',
    square: 'square',
    sample_hold: 's_h',
    s_h: 's_h',
  };

  function normEnginePoints(raw) {
    if (!Array.isArray(raw)) return null;
    return raw.map((pt) => (Array.isArray(pt) ? { x: Number(pt[0]), y: Number(pt[1]) } : pt));
  }

  function create(opts) {
    const o = opts || {};
    const rawType = o.mode || o.type;
    const mode = rawType === 'env_follower' ? 'env' : (MODES.includes(rawType) ? rawType : 'lfo');
    const rawShape = o.shape || o.waveform;
    const shape = WAVEFORM_FROM_ENGINE[rawShape] || (LFO_SHAPES.includes(rawShape) ? rawShape : 'sine');
    let syncRate = SYNC_RATES.includes(o.syncRate || o.sync_rate) ? (o.syncRate || o.sync_rate) : 'free';
    if (o.tempo_sync && typeof o.sync_beats === 'number') {
      const hit = Object.keys(SYNC_BEATS).find((k) => Math.abs(SYNC_BEATS[k] - o.sync_beats) < 0.01);
      if (hit) syncRate = hit;
    }
    const smooth = Number.isFinite(Number(o.smooth)) ? clamp(Number(o.smooth), 0, 1)
      : (Number.isFinite(Number(o.smooth_ms)) ? clamp(Number(o.smooth_ms) / 250, 0, 1) : 0);
    return {
      id: o.id || ('lfo_' + (++seq)),
      engineModId: o.engineModId || o.mod_id || null,
      mode,
      shape,
      rateHz: Number.isFinite(Number(o.rateHz != null ? o.rateHz : o.rate_hz)) ? clamp(Number(o.rateHz != null ? o.rateHz : o.rate_hz), 0.05, 30) : 1.0,
      syncRate,
      depth: Number.isFinite(Number(o.depth)) ? clamp(Number(o.depth), 0, 1) : 0.5,
      offset: Number.isFinite(Number(o.offset)) ? clamp(Number(o.offset), 0, 1) : 0.5,
      phase: Number.isFinite(Number(o.phase)) ? clamp(Number(o.phase), 0, 1) : 0,
      smooth,
      attackMs: Number.isFinite(Number(o.attackMs != null ? o.attackMs : o.attack_ms)) ? clamp(Number(o.attackMs != null ? o.attackMs : o.attack_ms), 1, 500) : 15,
      releaseMs: Number.isFinite(Number(o.releaseMs != null ? o.releaseMs : o.release_ms)) ? clamp(Number(o.releaseMs != null ? o.releaseMs : o.release_ms), 5, 2000) : 120,
      gain: Number.isFinite(Number(o.gain)) ? clamp(Number(o.gain), 0, 4) : 1.0,
      sensitivity: Number.isFinite(Number(o.sensitivity)) ? clamp(Number(o.sensitivity), 0.05, 1) : 0.5,
      points: normShaperPoints(normEnginePoints(o.shaper_points) || o.points),
      targetTrackId: typeof o.targetTrackId === 'string' ? o.targetTrackId : '',
      targetParam: typeof o.targetParam === 'string' ? o.targetParam : '',
      mappings: Array.isArray(o.mappings) ? o.mappings.slice() : [],
      enabled: o.enabled !== false,
      _envState: 0,
    };
  }

  function modToEngineArgs(trackId, mod, includeId) {
    const args = {
      track_id: String(trackId),
      enabled: mod.enabled !== false,
      depth: mod.depth,
      offset: mod.offset,
    };
    if (includeId) {
      args.mod_id = String(mod.engineModId || mod.id);
    } else {
      args.type = mod.mode === 'env' ? 'env_follower' : mod.mode;
    }
    if (mod.mode === 'env') {
      args.attack_ms = mod.attackMs;
      args.release_ms = mod.releaseMs;
      args.gain = mod.gain;
      args.sensitivity = mod.sensitivity;
    } else if (mod.mode === 'shaper') {
      args.rate_hz = mod.rateHz;
      args.tempo_sync = mod.syncRate !== 'free';
      if (mod.syncRate !== 'free' && SYNC_BEATS[mod.syncRate]) args.sync_beats = SYNC_BEATS[mod.syncRate];
      args.phase = mod.phase;
      args.smooth_ms = Math.round(clamp(mod.smooth, 0, 1) * 250 * 10) / 10;
      args.shaper_points = normShaperPoints(mod.points).map((pt) => [pt.x, pt.y]);
    } else {
      args.waveform = WAVEFORM_TO_ENGINE[mod.shape] || 'sine';
      args.rate_hz = mod.rateHz;
      args.tempo_sync = mod.syncRate !== 'free';
      if (mod.syncRate !== 'free' && SYNC_BEATS[mod.syncRate]) args.sync_beats = SYNC_BEATS[mod.syncRate];
      args.phase = mod.phase;
      args.smooth_ms = Math.round(clamp(mod.smooth, 0, 1) * 250 * 10) / 10;
    }
    return args;
  }

  function parseTargetKey(defaultTrackId, rawKey) {
    const key = String(rawKey || '').trim();
    if (!key) return null;
    let targetTrackId = String(defaultTrackId || '');
    let sub = key;
    if (key.indexOf('track:') === 0) {
      const rest = key.slice(6);
      const sep = rest.indexOf(':');
      if (sep > 0) {
        targetTrackId = rest.slice(0, sep);
        sub = rest.slice(sep + 1);
      }
    }
    if (sub.indexOf('plugin:') === 0) {
      const parts = sub.split(':');
      return {
        targetTrackId,
        targetControl: sub,
        pluginIndex: Number(parts[1]) || 0,
        parameterIndex: Number(parts[2]) || 0,
      };
    }
    return {
      targetTrackId,
      targetControl: sub,
      pluginIndex: null,
      parameterIndex: null,
    };
  }

  function forTrack(trackId) {
    if (!trackId) return [];
    if (!byTrack[trackId]) byTrack[trackId] = [];
    return byTrack[trackId];
  }

  function hydrateTrack(trackId) {
    if (!trackId || !HX.mcp || !HX.mcp.connected || !HX.mcp.call || !HX.mcp.has || !HX.mcp.has('mod_list')) {
      return Promise.resolve(forTrack(trackId));
    }
    return HX.mcp.call('mod_list', { track_id: String(trackId) }, { quiet: true }).then((res) => {
      const raw = Array.isArray(res) ? res : (res && (res.modulators || res.mods || res.items)) || [];
      if (Array.isArray(raw)) {
        byTrack[trackId] = raw.map((item) => {
          const m = create(Object.assign({}, item, {
            id: String(item.mod_id || item.id || ('lfo_' + (++seq))),
            engineModId: String(item.mod_id || item.id || ''),
          }));
          if (Array.isArray(item.mappings) && item.mappings.length) {
            const first = item.mappings[0];
            const tid = String(first.target_track_id || trackId);
            const ctl = first.plugin_index != null
              ? ('plugin:' + first.plugin_index + ':' + (first.parameter_index != null ? first.parameter_index : 0))
              : String(first.target_control || '');
            m.targetTrackId = tid;
            m.targetParam = tid !== String(trackId) ? ('track:' + tid + ':' + ctl) : ctl;
          }
          return m;
        });
        if (HX.renderDevices) HX.renderDevices();
      }
      return forTrack(trackId);
    }).catch(() => forTrack(trackId));
  }

  function add(trackId, opts) {
    if (!trackId) return null;
    const tr = HX.track && HX.track(trackId);
    if (trackId === 'master' || (tr && tr.isMaster)) return null;
    if (isLegacyEngine()) {
      if (opts && opts.fromUi && HX.toast) HX.toast(LEGACY_MOD_NOTICE, 3800);
      return null;
    }
    const list = forTrack(trackId);
    const mod = create(opts);
    mod.targetTrackId = String(trackId);
    list.push(mod);
    if (hasEngineModTools() && HX.mcp.call) {
      const args = modToEngineArgs(trackId, mod, false);
      mod._creatingPromise = HX.mcp.call('mod_add', args, { quiet: true }).then((res) => {
        const mid = res && (res.mod_id != null ? res.mod_id : (res.id != null ? res.id : null));
        if (mid != null) mod.engineModId = String(mid);
        return mod;
      }).catch((err) => {
        HX.log && HX.log('err', 'mod_add · ' + ((err && err.message) || err));
        /* used to fail silently: the LFO showed in the list but never moved anything */
        if (HX.toast) HX.toast('The engine could not add this LFO: ' + ((err && err.message) || err), 3600);
        mod.engineError = (err && err.message) || String(err);
        return mod;
      }).finally(() => {
        mod._creatingPromise = null;
      });
    } else if (HX.log && (!HX.mcp || !HX.mcp.connected)) {
      HX.log('mock', 'mod_add ' + JSON.stringify(modToEngineArgs(trackId, mod, false)));
    }
    return mod;
  }

  function remove(trackId, lfoId) {
    const list = forTrack(trackId);
    const idx = list.findIndex((m) => m.id === lfoId || m.engineModId === lfoId);
    if (idx < 0) return false;
    const mod = list[idx];
    list.splice(idx, 1);
    if (hasEngineModTools() && HX.mcp.has('mod_remove') && HX.mcp.call) {
      const sendRemove = () => HX.mcp.call('mod_remove', {
        track_id: String(trackId),
        mod_id: String(mod.engineModId || mod.id),
      }, { quiet: true }).catch((err) => {
        HX.log && HX.log('err', 'mod_remove · ' + ((err && err.message) || err));
      });
      if (mod._creatingPromise) mod._creatingPromise.then(sendRemove, sendRemove);
      else sendRemove();
    } else if (HX.log && (!HX.mcp || !HX.mcp.connected)) {
      HX.log('mock', 'mod_remove ' + JSON.stringify({ track_id: String(trackId), mod_id: mod.id }));
    }
    return true;
  }

  function update(trackId, lfoId, patch) {
    const list = forTrack(trackId);
    const mod = list.find((m) => m.id === lfoId || m.engineModId === lfoId);
    if (!mod || !patch) return null;
    if (patch.points) patch = Object.assign({}, patch, { points: normShaperPoints(patch.points) });
    Object.assign(mod, patch);
    if (patch.targetParam !== undefined) {
      mapTarget(trackId, mod.id, patch.targetParam);
      return mod;
    }
    if (hasEngineModTools() && HX.mcp.has('mod_set') && HX.mcp.call) {
      const sendSet = () => HX.mcp.call('mod_set', modToEngineArgs(trackId, mod, true), { quiet: true }).catch((err) => {
        HX.log && HX.log('err', 'mod_set · ' + ((err && err.message) || err));
      });
      if (mod._creatingPromise) mod._creatingPromise.then(sendSet, sendSet);
      else sendSet();
    } else if (HX.log && (!HX.mcp || !HX.mcp.connected)) {
      HX.log('mock', 'mod_set ' + JSON.stringify(modToEngineArgs(trackId, mod, true)));
    }
    return mod;
  }

  function mapTarget(trackOrId, lfoId, rawTargetKey, opts) {
    const trackId = (trackOrId && typeof trackOrId === 'object') ? String(trackOrId.id) : String(trackOrId);
    const list = forTrack(trackId);
    const mod = list.find((m) => m.id === lfoId || m.engineModId === lfoId);
    if (!mod) return Promise.resolve(null);
    const prevMappings = Array.isArray(mod.mappings) ? mod.mappings.slice() : [];
    const targetKeyStr = (rawTargetKey && typeof rawTargetKey === 'object')
      ? ((rawTargetKey.trackId ? 'track:' + rawTargetKey.trackId + ':' : '')
         + 'plugin:'
         + (rawTargetKey.deviceIndex != null ? rawTargetKey.deviceIndex : (rawTargetKey.pluginIndex || 0))
         + ':'
         + (rawTargetKey.paramIndex != null ? rawTargetKey.paramIndex : (rawTargetKey.parameterIndex || 0)))
      : String(rawTargetKey || '');
    const parsed = parseTargetKey(trackId, targetKeyStr);
    mod.targetParam = targetKeyStr;
    mod.targetTrackId = parsed ? parsed.targetTrackId : trackId;

    if (!parsed) {
      mod.mappings = [];
      if (hasEngineModTools() && HX.mcp.has('mod_unmap') && HX.mcp.call) {
        return Promise.all(prevMappings.map((mp) => HX.mcp.call('mod_unmap', {
          track_id: String(trackId),
          mod_id: String(mod.engineModId || mod.id),
          mapping_id: String(mp.mappingId || mp.id),
        }, { quiet: true }).catch(() => {}))).then(() => null);
      }
      return Promise.resolve(null);
    }

    const depth = opts && typeof opts.depth === 'number' ? clamp(opts.depth, -1, 1) : mod.depth;
    const mapping = {
      mappingId: 'mmap_' + (++mapSeq),
      targetTrackId: parsed.targetTrackId,
      targetControl: parsed.targetControl,
      pluginIndex: parsed.pluginIndex,
      parameterIndex: parsed.parameterIndex,
      depth,
    };
    if (!(opts && opts.append)) mod.mappings = [mapping];
    else mod.mappings.push(mapping);

    const args = {
      track_id: String(trackId),
      mod_id: String(mod.engineModId || mod.id),
      target_track_id: parsed.targetTrackId,
      depth: clamp(Math.abs(depth), 0, 1),
    };
    if (parsed.pluginIndex != null) {
      args.plugin_index = parsed.pluginIndex;
      args.parameter_index = parsed.parameterIndex;
    } else if (parsed.targetControl) {
      args.control = parsed.targetControl === 'pan_azimuth' ? 'pan' : parsed.targetControl;
    }

    if (hasEngineModTools() && HX.mcp.has('mod_map') && HX.mcp.call) {
      const sendMap = () => {
        args.mod_id = String(mod.engineModId || mod.id);
        return HX.mcp.call('mod_map', args, { quiet: true }).then((res) => {
          if (res && (res.mapping_id || res.id)) mapping.mappingId = String(res.mapping_id || res.id);
          return mapping;
        }).catch((err) => {
          HX.log && HX.log('err', 'mod_map · ' + ((err && err.message) || err));
          return mapping;
        });
      };
      return mod._creatingPromise ? mod._creatingPromise.then(sendMap, sendMap) : sendMap();
    }
    if (HX.log && (!HX.mcp || !HX.mcp.connected)) {
      HX.log('mock', 'mod_map ' + JSON.stringify(args));
    }
    return Promise.resolve(mapping);
  }

  function unmapTarget(trackId, lfoId, mappingId) {
    const list = forTrack(trackId);
    const mod = list.find((m) => m.id === lfoId || m.engineModId === lfoId);
    if (!mod) return Promise.resolve(false);
    mod.mappings = (mod.mappings || []).filter((mp) => mp.mappingId !== String(mappingId));
    if (!mod.mappings.length) mod.targetParam = '';
    if (hasEngineModTools() && HX.mcp.has('mod_unmap') && HX.mcp.call) {
      return HX.mcp.call('mod_unmap', {
        track_id: String(trackId),
        mod_id: String(mod.engineModId || mod.id),
        mapping_id: String(mappingId),
      }, { quiet: true }).then(() => true).catch(() => false);
    }
    return Promise.resolve(true);
  }

  function mappableParams(track, opts) {
    const out = [
      { value: '', label: 'Unmapped' },
      { value: 'gain', label: 'Track Fader' },
      { value: 'pan_azimuth', label: 'Track Pan' },
    ];
    if (track && Array.isArray(track.devices)) {
      track.devices.forEach((d, di) => {
        const params = Array.isArray(d.params) ? d.params : [];
        params.forEach((p, pi) => {
          const pIdx = typeof p.realIndex === 'number' ? p.realIndex : (typeof p.index === 'number' ? p.index : pi);
          const key = 'plugin:' + (d.real ? d.index : di) + ':' + pIdx;
          out.push({ value: key, label: (d.name || 'Device') + ' · ' + (p.n || p.name || p.id || ('Param ' + pi)) });
        });
      });
    }
    if (opts && opts.crossTrack) {
      const allTracks = (HX.allTracks && HX.allTracks()) || (HX.S && HX.S.session && HX.S.session.tracks) || [];
      allTracks.forEach((ot) => {
        if (!ot || (track && String(ot.id) === String(track.id))) return;
        const prefix = (ot.name || ('Track ' + ot.id)) + ' → ';
        out.push({ value: 'track:' + ot.id + ':gain', label: prefix + 'Track Fader' });
        out.push({ value: 'track:' + ot.id + ':pan_azimuth', label: prefix + 'Track Pan' });
        (ot.devices || []).forEach((d, di) => {
          (d.params || []).forEach((p, pi) => {
            const pIdx = typeof p.realIndex === 'number' ? p.realIndex : (typeof p.index === 'number' ? p.index : pi);
            const key = 'track:' + ot.id + ':plugin:' + (d.real ? d.index : di) + ':' + pIdx;
            out.push({ value: key, label: prefix + (d.name || 'Device') + ' · ' + (p.n || p.name || p.id || ('Param ' + pi)) });
          });
        });
      });
    }
    return out;
  }

  HX.lfo = {
    MODES,
    MODE_LABELS,
    SHAPES: LFO_SHAPES,
    SHAPE_LABELS: LFO_SHAPE_LABELS,
    SYNC_RATES,
    LEGACY_MOD_NOTICE,
    hasEngineModTools,
    isLegacyEngine,
    defaultShaperPoints,
    normShaperPoints,
    syncToHz,
    evalWaveform,
    evalShaper,
    evaluate,
    samplePreview,
    create,
    forTrack,
    hydrateTrack,
    add,
    remove,
    update,
    mapTarget,
    unmapTarget,
    parseTargetKey,
    mappableParams,
    mappableParamsAllTracks: (track) => mappableParams(track, { crossTrack: true }),
    _byTrack: byTrack,
  };
})();
