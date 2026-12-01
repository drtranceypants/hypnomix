/* HypnoMix · Automation Shapes & LFO / Envelope Follower Modulator (Live 12 style).
   - HX.autoShapes: pure breakpoint curve generator for sine, triangle, saw_up, saw_down,
     square, ramp_up, ramp_down, and s_curve, plus one-undo-step insertion into an automation lane.
   - HX.lfo: pure LFO and Envelope-Follower evaluator + per-track modulator state for the Device panel. */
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

  function generate(shape, startBeat, endBeat, minVal, maxVal, cycles) {
    const s = Number(startBeat);
    const e = Number(endBeat);
    if (!Number.isFinite(s) || !Number.isFinite(e) || e <= s) return [];
    const lo = Number.isFinite(Number(minVal)) ? Number(minVal) : 0;
    const hi = Number.isFinite(Number(maxVal)) ? Number(maxVal) : 1;
    const cyc = Math.max(0.25, Number.isFinite(Number(cycles)) && Number(cycles) > 0 ? Number(cycles) : 1);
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
      const nCyc = Math.max(1, Math.round(span >= 1 ? span : cyc));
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
        const h = Math.sin((c + 1) * 12.9898 + s * 78.233) * 43758.5453;
        const norm = h - Math.floor(h);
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
      const nCyc = kind === 'ramp_up' ? Math.max(1, Math.round(cyc)) : Math.max(1, Math.round(cyc));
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
        const clips = sess.tracks[i].clips || [];
        for (let j = 0; j < clips.length; j++) {
          if (clips[j].id === S.ui.clipId && (clips[j].length > 0 || clips[j].len > 0)) {
            const len = clips[j].length || clips[j].len;
            return { startBeat: clips[j].start, endBeat: clips[j].start + len };
          }
        }
      }
    }
    const pos = typeof HX.pos === 'function' ? HX.pos() : 0;
    const startBeat = Math.max(0, Math.floor(pos / 4) * 4);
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

  /* ── LFO / Envelope Follower Modulator ── */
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

  function evaluate(lfo, timeSec, opts) {
    if (!lfo || lfo.enabled === false) return lfo && typeof lfo.offset === 'number' ? clamp(lfo.offset, 0, 1) : 0.5;
    const o = opts || {};
    const depth = clamp(Number.isFinite(Number(lfo.depth)) ? Number(lfo.depth) : 0.5, 0, 1);
    const offset = clamp(Number.isFinite(Number(lfo.offset)) ? Number(lfo.offset) : 0.5, 0, 1);

    if (lfo.mode === 'env') {
      const inp = clamp(Number.isFinite(Number(o.inputLevel)) ? Number(o.inputLevel) : 0, 0, 1);
      const dt = Number.isFinite(Number(o.dtSec)) && Number(o.dtSec) > 0 ? Number(o.dtSec) : null;
      let env = inp;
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
    const raw = evalWaveform(lfo.shape || 'sine', ph);
    return clamp(offset + raw * 0.5 * depth, 0, 1);
  }

  function samplePreview(lfo, count, timeOffsetSec, bpm) {
    const n = clamp(Math.round(count || 48), 8, 256);
    const out = new Array(n);
    const t0 = Number(timeOffsetSec) || 0;
    const windowSec = 2.0;
    for (let i = 0; i < n; i++) {
      const u = i / (n - 1);
      if (lfo && lfo.mode === 'env') {
        const fakeIn = Math.max(0, Math.sin(Math.PI * ((u * 2 + t0 * 0.6) % 1)) * Math.exp(-((u * 2 + t0 * 0.6) % 1) * 1.4));
        out[i] = evaluate(lfo, t0 + u * windowSec, { bpm, inputLevel: fakeIn });
      } else {
        out[i] = evaluate(lfo, t0 + u * windowSec, { bpm });
      }
    }
    return out;
  }

  let seq = 0;
  const byTrack = {};

  function create(opts) {
    const o = opts || {};
    return {
      id: o.id || ('lfo_' + (++seq)),
      mode: o.mode === 'env' ? 'env' : 'lfo',
      shape: LFO_SHAPES.includes(o.shape) ? o.shape : 'sine',
      rateHz: Number.isFinite(Number(o.rateHz)) ? clamp(Number(o.rateHz), 0.05, 20) : 1.0,
      syncRate: SYNC_RATES.includes(o.syncRate) ? o.syncRate : 'free',
      depth: Number.isFinite(Number(o.depth)) ? clamp(Number(o.depth), 0, 1) : 0.5,
      offset: Number.isFinite(Number(o.offset)) ? clamp(Number(o.offset), 0, 1) : 0.5,
      phase: Number.isFinite(Number(o.phase)) ? clamp(Number(o.phase), 0, 1) : 0,
      attackMs: Number.isFinite(Number(o.attackMs)) ? clamp(Number(o.attackMs), 1, 500) : 15,
      releaseMs: Number.isFinite(Number(o.releaseMs)) ? clamp(Number(o.releaseMs), 5, 2000) : 120,
      targetParam: typeof o.targetParam === 'string' ? o.targetParam : '',
      enabled: o.enabled !== false,
      _envState: 0,
    };
  }

  function forTrack(trackId) {
    if (!trackId) return [];
    if (!byTrack[trackId]) byTrack[trackId] = [];
    return byTrack[trackId];
  }

  function add(trackId, opts) {
    if (!trackId) return null;
    const tr = HX.track && HX.track(trackId);
    if (trackId === 'master' || (tr && tr.isMaster)) return null;
    const list = forTrack(trackId);
    const mod = create(opts);
    list.push(mod);
    return mod;
  }

  function remove(trackId, lfoId) {
    const list = forTrack(trackId);
    const idx = list.findIndex((m) => m.id === lfoId);
    if (idx < 0) return false;
    list.splice(idx, 1);
    return true;
  }

  function update(trackId, lfoId, patch) {
    const list = forTrack(trackId);
    const mod = list.find((m) => m.id === lfoId);
    if (!mod || !patch) return null;
    Object.assign(mod, patch);
    return mod;
  }

  function mappableParams(track) {
    const out = [
      { value: '', label: 'Unmapped' },
      { value: 'gain', label: 'Track Fader' },
      { value: 'pan_azimuth', label: 'Track Pan' },
    ];
    if (!track || !Array.isArray(track.devices)) return out;
    track.devices.forEach((d, di) => {
      const params = Array.isArray(d.params) ? d.params : [];
      params.forEach((p, pi) => {
        const key = 'plugin:' + (d.real ? d.index : di) + ':' + (typeof p.index === 'number' ? p.index : pi);
        out.push({ value: key, label: (d.name || 'Device') + ' · ' + (p.name || p.id || ('Param ' + pi)) });
      });
    });
    return out;
  }

  HX.lfo = {
    SHAPES: LFO_SHAPES,
    SHAPE_LABELS: LFO_SHAPE_LABELS,
    SYNC_RATES,
    syncToHz,
    evalWaveform,
    evaluate,
    samplePreview,
    create,
    forTrack,
    add,
    remove,
    update,
    mappableParams,
    _byTrack: byTrack,
  };
})();
