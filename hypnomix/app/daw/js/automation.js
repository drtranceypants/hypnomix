/* HypnoMix · Ableton Live 12 style Arrangement Automation Mode (A), automation lanes under a track,
   and the tempo track (the engine's automation_* and tempo_get_map).

   Features:
   - Default S-curve interpolation for volume/fader/level lanes, with selectable S-Curve / Linear / Step styles
     and per-segment Alt/Option-drag curve bending (tension in -1..+1) with live tooltip & Alt+double-click reset.
   - Ableton-grade breakpoint & time-selection editing: click on curve to insert, drag with grid snap (⌘ bypasses
     snap, ⇧ fine vertical resolution), double-click point to delete, time-range segment drag with automatic
     boundary breakpoints, and right-click context menu (Edit Value…, Insert Shape, Curve Style, Simplify Envelope
     via Ramer-Douglas-Peucker, Copy/Paste/Duplicate, Clear, Lock Envelopes, Show Automated Only, Re-enable).
   - Full range in Arrangement Automation Mode (A) and interactive edits (no 3 dB refusal cap), while keeping
     HypnoMix's smooth-automation guardrails intact for non-interactive/AI guardrail checks.
   - Auto-focus last touched parameter when Automation Mode is active, bright ● dots on automated parameters.
   - Overridden automation tracking + Re-enable Automation (HX.auto.reenableAll() + #btnReenableAuto sync).
   - Automation Arm live recording (HX.auto.recordPoint / HX.auto.flushRecorded) with auto-simplification on stop.
   - Lock Envelopes (HX.auto.setLocked / HX.auto.isLocked) and multi sub-lanes (+ / -) + showAutomatedOnly().

   Hooks: arrange.js (rows, headers, the A and Tempo buttons, drawing, the pointer), regions.js (the op path: each
   write's engine undo step, and `done` reading the lane back). */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;
  const LANE_H = 44, TEMPO_H = 34, EPS = 1e-4, MIN_GAP = 0.05, EDGE = 1e-4;
  const laneH = () => {
    const sc = HX.getUiScaleValue ? HX.getUiScaleValue() : 1;
    return Math.round(46 * Math.min(1.3, Math.max(0.95, sc)));
  };
  const LINE_DB = 3, TRIM_DB = 4, MAX_SLOPE = 7, S_PEAK = Math.PI / 2, ON_LINE = 0.1;
  const LEVEL = ['gain', 'trim', 'send'];
  const CURVE_STYLES = ['scurve', 'linear', 'step'];
  const BOUND_EPS = 0.002;

  const A = (HX.auto = {
    data: {},              /* trackId -> { facts, carries, controls, lanes, originals } */
    sel: null,             /* { trackId, control, i } selected breakpoint */
    drag: null,            /* active pointer drag state */
    rangeSel: null,        /* { trackId, control, startSec, endSec } active time selection */
    clipboard: null,       /* { control, duration, curveStyle, points } copied automation */
    mode: false,           /* global Arrangement automation mode (A key) */
    fullRange: false,      /* explicit full-range override flag */
    locked: false,         /* Ableton Lock Envelopes state */
    tempo: { shown: false, points: [], loaded: false },
    _recBuffer: {},        /* Automation Arm live recording buffer */
    _lastRows: [],         /* cached rendered automation lane rows for context menu hit testing */
    get LANE_H() { return laneH(); }, laneH, rules: null,
  });

  /* Restore Lock Envelopes preference from localStorage if available */
  try {
    A.locked = localStorage.getItem('hx.auto.locked') === '1';
    if (S && S.ui) S.ui.lockEnvelopes = A.locked;
  } catch (e) {}

  const kindOf = (control) => {
    const c = String(control || '');
    if (c === 'gain' || c === 'fader' || c === 'volume') return 'gain';
    if (c === 'trim') return 'trim';
    if (c.startsWith('send:')) return 'send';
    if (c === 'pan_azimuth' || c === 'pan_width' || c === 'pan') return 'pan';
    if (c === 'mute') return 'mute';
    if (c.startsWith('plugin:') || c.startsWith('dev:')) return 'plugin';
    return 'other';
  };
  const isLevel = (control) => LEVEL.includes(kindOf(control));
  const cap = (control) => (kindOf(control) === 'trim' ? TRIM_DB : LINE_DB);
  const defaultCurveStyle = (control) => {
    const k = kindOf(control);
    if (LEVEL.includes(k)) return 'scurve';
    if (k === 'mute') return 'step';
    return 'linear';
  };
  const laneCurveStyle = (lane, control) => {
    if (lane && CURVE_STYLES.includes(lane.curveStyle)) return lane.curveStyle;
    return defaultCurveStyle(control);
  };
  const isUnrestricted = (opts) => !!(A.mode || A.fullRange || (opts && (opts.freeRange || opts.fullRange || opts.manual)));

  /* ── the rules, as the drag uses them (engineer/automation_rules.py is the one the app enforces) ── */
  const PLAYING = ['play', 'touch', 'latch'];
  const MODES = [['manual', 'Off'], ['play', 'Read'], ['touch', 'Touch'], ['latch', 'Latch'], ['write', 'Write']];
  const modeWord = (s) => (MODES.find((m) => m[0] === (s || 'manual')) || MODES[0])[1];
  A.modeWord = modeWord;
  const plays = (lane) => !!(lane && PLAYING.includes(lane.state) && lane.points.length);
  const rate = (t0, t1, d) => (Math.abs(d) < 1e-9 ? 0 : t1 - t0 <= 1e-9 ? Infinity : (S_PEAK * Math.abs(d)) / (t1 - t0));
  const reach = (control, dt) => Math.max(0, (MAX_SLOPE * Math.abs(dt)) / S_PEAK - 0.02);

  /* ── curve interpolation & per-segment tension math ── */
  function evalSegment(a, b, t, curveStyle, tension) {
    if (!a) return b ? b.v : null;
    if (!b || b.t - a.t <= 1e-9) return a.v;
    if (t <= a.t) return a.v;
    if (t >= b.t) return b.v;
    const style = CURVE_STYLES.includes(curveStyle) ? curveStyle : 'linear';
    if (style === 'step') return a.v;
    const u = HX.clamp((t - a.t) / (b.t - a.t), 0, 1);
    let s = style === 'scurve' ? 0.5 * (1 - Math.cos(Math.PI * u)) : u;
    const rawTen = typeof tension === 'number' ? tension : (typeof a.tension === 'number' ? a.tension : (typeof a.curveTension === 'number' ? a.curveTension : 0));
    const ten = HX.clamp(Number.isFinite(rawTen) ? rawTen : 0, -1, 1);
    if (Math.abs(ten) > 1e-6 && s > 0 && s < 1) {
      s = Math.pow(s, Math.pow(2, -ten * 2.5));
    }
    return a.v + (b.v - a.v) * s;
  }
  A.evalSegment = evalSegment;

  function formatTension(tension, curveStyle) {
    const ten = HX.clamp(Number(tension) || 0, -1, 1);
    const sign = ten > 0.005 ? '+' : '';
    const desc = Math.abs(ten) < 0.02
      ? (curveStyle === 'scurve' ? 'S-Curve' : curveStyle === 'step' ? 'Step' : 'Linear')
      : (ten > 0 ? 'Convex' : 'Concave');
    return 'Curve: ' + sign + ten.toFixed(2) + ' (' + desc + ')';
  }
  A.formatTension = formatTension;

  /* the value along points { t, v } at t: straight between them, flat outside */
  function along(pts, t) {
    if (!pts.length) return null;
    if (t <= pts[0].t) return pts[0].v;
    for (let i = 1; i < pts.length; i++) if (t <= pts[i].t) { const a = pts[i - 1], b = pts[i]; return b.t - a.t < 1e-9 ? b.v : a.v + ((b.v - a.v) * (t - a.t)) / (b.t - a.t); }
    return pts[pts.length - 1].v;
  }
  const origAt = (orig, t) => (!orig ? null : orig.points && orig.points.length ? along(orig.points, t) : typeof orig.value === 'number' ? orig.value : null);
  function band(control, orig, t) {
    const o = origAt(orig, t);
    return o == null ? [-Infinity, Infinity] : [o - cap(control), o + cap(control)];
  }
  function allowed(control, a, b, t, orig) {
    let [lo, hi] = band(control, orig, t);
    for (const n of [a, b]) {
      if (!n || n.v == null) continue;
      const r = reach(control, t - n.t);
      lo = Math.max(lo, n.v - r); hi = Math.min(hi, n.v + r);
    }
    return lo <= hi ? [lo, hi] : null;
  }
  function farthest(pts, orig, s) {
    if (!orig || !pts.length) return null;
    const path = s ? sCurve(pts) : pts;
    const ts = path.map((p) => p.t).concat((orig.points || []).map((p) => p.t).filter((t) => t > pts[0].t && t < pts[pts.length - 1].t));
    let best = null;
    for (const t of ts) {
      const v = along(path, t), o = origAt(orig, t);
      if (v == null || o == null) continue;
      if (!best || Math.abs(v - o) > best.d) best = { t, v, o, d: Math.abs(v - o) };
    }
    return best;
  }
  function problem(control, pts, orig) {
    if (!isLevel(control) || pts.length < 2) return '';
    for (let i = 1; i < pts.length; i++) {
      const a = pts[i - 1], b = pts[i], d = b.v - a.v;
      if (rate(a.t, b.t, d) >= MAX_SLOPE) return 'the move would be steeper than ' + MAX_SLOPE + ' dB/s';
    }
    const f = farthest(pts, orig, true);
    if (f && f.d > cap(control) + 1e-6) return 'a point would be ' + (Math.round(f.d * 10) / 10) + ' dB from the original line: at most ' + cap(control) + ' dB from it';
    return '';
  }
  function playProblem(control, pts, current, orig) {
    if (!isLevel(control) || !pts.length) return '';
    if (typeof current !== 'number') return 'the control’s value is not known (silence, -∞): 0 dB is never assumed';
    if (pts.some((p) => p.v == null)) return 'the lane holds silence among its points';
    const first = pts[0], last = pts[pts.length - 1];
    if (Math.abs(first.v - current) > ON_LINE || Math.abs(last.v - current) > ON_LINE) return 'its points would jump from the control’s value (' + HX.fmtDb(current, true) + ' dB) to theirs: they must start and end on it';
    for (let i = 1; i < pts.length; i++) if ((Math.abs(pts[i].v - pts[i - 1].v) / Math.max(1e-9, pts[i].t - pts[i - 1].t)) >= MAX_SLOPE) return 'the lane moves steeper than ' + MAX_SLOPE + ' dB/s';
    const f = farthest(pts, orig || { points: [], value: current }, false);
    if (f && f.d > cap(control) + 1e-6) return 'a point is ' + (Math.round(f.d * 10) / 10) + ' dB from the original line: at most ' + cap(control) + ' dB from it';
    return '';
  }
  function busRefusal(trackId, control) {
    const d = A.data[trackId], c = d && d.carries, k = kindOf(control);
    if (!c) return '';
    return k === 'plugin' ? c.plugin || '' : LEVEL.includes(k) ? c.level || '' : '';
  }
  A.rules = { allowed, problem, playProblem, band, reach, rate, kindOf, isLevel, cap, busRefusal, plays };

  /* the raised-cosine S between each pair, about one point every 50 ms (8 to 64 a move), as the engine writes s_curve */
  function sCurve(pts) {
    const out = pts.length ? [Object.assign({}, pts[0])] : [];
    for (let i = 1; i < pts.length; i++) {
      const a = pts[i - 1], b = pts[i];
      const ten = typeof a.tension === 'number' ? HX.clamp(a.tension, -1, 1) : 0;
      const n = Math.abs(b.v - a.v) > 1e-9 ? HX.clamp(Math.ceil((b.t - a.t) / 0.05), 8, 64) : 1;
      for (let k = 1; k <= n; k++) {
        const f = k / n;
        let ease = (1 - Math.cos(Math.PI * f)) / 2;
        if (Math.abs(ten) > 1e-6 && ease > 0 && ease < 1) ease = Math.pow(ease, Math.pow(2, -ten * 2.5));
        const pt = { t: a.t + (b.t - a.t) * f, v: a.v + (b.v - a.v) * ease };
        if (k === n && typeof b.tension === 'number') pt.tension = b.tension;
        out.push(pt);
      }
    }
    return out;
  }
  A.sCurve = sCurve;

  /* Sample any curve style (scurve / linear / step + per-segment tension) into dense breakpoints */
  function sampleCurve(pts, curveStyle) {
    const style = CURVE_STYLES.includes(curveStyle) ? curveStyle : 'linear';
    if (!pts || !pts.length) return [];
    const out = [Object.assign({}, pts[0], { anchor: true })];
    for (let i = 1; i < pts.length; i++) {
      const a = pts[i - 1], b = pts[i];
      if (style === 'step') {
        if (b.t - a.t > BOUND_EPS * 2 && Math.abs(b.v - a.v) > 1e-9) {
          out.push({ t: Math.round((b.t - BOUND_EPS) * 1e6) / 1e6, v: a.v, sampled: true });
        }
        out.push(Object.assign({}, b, { anchor: true }));
        continue;
      }
      const ten = typeof a.tension === 'number' ? HX.clamp(a.tension, -1, 1) : 0;
      const needsDense = (style === 'scurve' || Math.abs(ten) > 1e-6) && Math.abs(b.v - a.v) > 1e-9;
      if (!needsDense) {
        out.push(Object.assign({}, b, { anchor: true }));
        continue;
      }
      const n = HX.clamp(Math.ceil((b.t - a.t) / 0.05), 8, 64);
      for (let k = 1; k <= n; k++) {
        const f = k / n;
        const t = a.t + (b.t - a.t) * f;
        const pt = { t, v: evalSegment(a, b, t, style, ten) };
        if (k < n) pt.sampled = true;
        else {
          pt.anchor = true;
          if (typeof b.tension === 'number') pt.tension = b.tension;
        }
        out.push(pt);
      }
    }
    return out;
  }
  A.sampleCurve = sampleCurve;

  /* the points where a level lane's line turns or is flat: what a drag takes (all of them on any other lane) */
  function anchors(control, pts) {
    if (pts.length < 3) return pts.map((_, i) => i);
    if (pts.some((p) => p.sampled)) {
      const marked = [];
      for (let i = 0; i < pts.length; i++) if (!pts[i].sampled || i === 0 || i === pts.length - 1) marked.push(i);
      return marked;
    }
    if (!isLevel(control)) return pts.map((_, i) => i);
    const sg = (i) => { const d = pts[i + 1].v - pts[i].v; return Math.abs(d) < EPS ? 0 : d > 0 ? 1 : -1; };
    const raw = [0];
    for (let i = 1; i < pts.length - 1; i++) {
      if (pts[i].anchor) { raw.push(i); continue; }
      const p = sg(i - 1), q = sg(i);
      if (p !== q || p === 0) raw.push(i);
    }
    raw.push(pts.length - 1);
    const near = (a, b) => Math.abs(pts[b].t - pts[a].t) < 0.12 && Math.abs((pts[b].v == null ? -999 : pts[b].v) - (pts[a].v == null ? -999 : pts[a].v)) < 0.05 && !pts[a].anchor && !pts[b].anchor;
    const out = [];
    for (const i of raw) {
      if (out.length && near(out[out.length - 1], i)) { if (i === pts.length - 1 && out.length > 1) out[out.length - 1] = i; continue; }
      out.push(i);
    }
    return out;
  }
  A.anchors = anchors;

  /* the line as heard at t (seconds): a playing lane's points, respecting curve style & tension; else control's current value */
  function lineAt(lane, info, t, control) {
    if (!plays(lane)) return info && typeof info.current === 'number' ? info.current : null;
    const pts = lane.points;
    if (!pts.length) return info && typeof info.current === 'number' ? info.current : null;
    if (t <= pts[0].t) return pts[0].v;
    const last = pts[pts.length - 1];
    if (t >= last.t) return last.v;
    const style = laneCurveStyle(lane, control || (info && info.control));
    for (let i = 1; i < pts.length; i++) {
      if (t <= pts[i].t) {
        const a = pts[i - 1], b = pts[i];
        /* Dense pre-sampled points from sCurve are already curved; interpolate smoothly when sparse or tensioned */
        const hasTen = typeof a.tension === 'number' && Math.abs(a.tension) > 1e-6;
        if (style === 'step') return a.v;
        if (hasTen || (style === 'scurve' && b.t - a.t > 0.08)) return evalSegment(a, b, t, style, a.tension);
        return b.t - a.t < 1e-9 ? b.v : a.v + ((b.v - a.v) * (t - a.t)) / (b.t - a.t);
      }
    }
    return last.v;
  }
  A.lineAt = lineAt;
  A.evalLane = function (lane, t, info, control) {
    if (typeof info === 'number') return lineAt(lane, t, info, control);
    return lineAt(lane, info, t, control);
  };

  /* Ramer-Douglas-Peucker simplification for thinning dense freehand or live-recorded automation */
  function simplifyPoints(pts, epsilon, info) {
    if (!Array.isArray(pts) || pts.length <= 2) return Array.isArray(pts) ? pts.map((p) => Object.assign({}, p)) : [];
    const tol = typeof epsilon === 'number' && epsilon >= 0 ? epsilon : 0.015;
    const sorted = pts.map((p) => Object.assign({}, p)).sort((a, b) => a.t - b.t);
    const tMin = sorted[0].t, tSpan = Math.max(1e-6, sorted[sorted.length - 1].t - tMin);
    let vMin = Infinity, vMax = -Infinity;
    for (const p of sorted) { if (p.v < vMin) vMin = p.v; if (p.v > vMax) vMax = p.v; }
    const vSpan = Math.max(1e-6, vMax - vMin);
    const coords = sorted.map((p) => ({
      x: (p.t - tMin) / tSpan,
      y: info ? toPos(info, p.v) : (p.v - vMin) / vSpan,
    }));
    const perpDist = (pi, ai, bi) => {
      const p = coords[pi], a = coords[ai], b = coords[bi];
      const dx = b.x - a.x, dy = b.y - a.y;
      const lenSq = dx * dx + dy * dy;
      if (lenSq <= 1e-12) return Math.hypot(p.x - a.x, p.y - a.y);
      return Math.abs(dy * p.x - dx * p.y + b.x * a.y - b.y * a.x) / Math.sqrt(lenSq);
    };
    const keep = new Uint8Array(sorted.length);
    keep[0] = 1;
    keep[sorted.length - 1] = 1;
    const stack = [[0, sorted.length - 1]];
    while (stack.length) {
      const [lo, hi] = stack.pop();
      let maxD = -1, idx = -1;
      for (let i = lo + 1; i < hi; i++) {
        const d = perpDist(i, lo, hi);
        if (d > maxD) { maxD = d; idx = i; }
      }
      if (maxD > tol && idx > lo && idx < hi) {
        keep[idx] = 1;
        stack.push([lo, idx], [idx, hi]);
      }
    }
    const out = [];
    for (let i = 0; i < sorted.length; i++) if (keep[i]) out.push(sorted[i]);
    return out;
  }
  A.simplifyPoints = simplifyPoints;

  A.originalOf = function (t, control) {
    const d = A.data[t.id], lane = d && d.lanes[control], info = infoOf(t, control);
    if (!d || !lane || !isLevel(control)) return null;
    d.originals = d.originals || {};
    const had = d.originals[control];
    if (!lane.points.length && !(had && had.kept)) d.originals[control] = typeof (info && info.current) === 'number' ? { points: [], value: info.current } : null;
    else if (!d.originals[control]) d.originals[control] = plays(lane) ? { points: lane.points.map((p) => ({ t: p.t, v: p.v })) } : (info && typeof info.current === 'number' ? { points: [], value: info.current } : null);
    return d.originals[control];
  };

  /* what a write or clear does to a lane's points (the engine's own result is read back afterwards) */
  function after(points, call) {
    const a = call.args;
    const lo = a.start != null ? a.start : a.points && a.points.length ? a.points[0].time : -Infinity;
    const hi = a.end != null ? a.end : a.points && a.points.length ? a.points[a.points.length - 1].time : Infinity;
    const keep = call.tool === 'automation_write' && a.mode === 'replace-all' ? [] : points.filter((p) => p.t < lo - 1e-9 || p.t > hi + 1e-9);
    if (call.tool === 'automation_clear') return keep;
    let add = (a.points || []).map((p) => {
      const q = { t: p.time, v: p.value };
      if (typeof p.tension === 'number') q.tension = p.tension;
      if (p.anchor) q.anchor = true;
      if (p.sampled) q.sampled = true;
      return q;
    });
    if (!a.presampled) {
      if (a.curve === 's_curve') add = sCurve(add);
      else if (a.curve === 'step') add = sampleCurve(add, 'step');
      else if (add.some((p) => typeof p.tension === 'number' && Math.abs(p.tension) > 1e-6)) add = sampleCurve(add, 'linear');
    }
    return keep.concat(add).sort((x, y) => x.t - y.t);
  }
  A.after = after;

  /* ── values on a lane: 0 (bottom) .. 1 (top) ── */
  function valueBounds(info) {
    const k = kindOf(info && info.control);
    if (k === 'gain' || k === 'send') return [-60, 6];
    if (k === 'trim') return [typeof info.min === 'number' ? info.min : -20, typeof info.max === 'number' ? info.max : 20];
    if (k === 'pan') return [-1, 1];
    if (k === 'mute') return [0, 1];
    const lo = info && typeof info.min === 'number' ? info.min : 0;
    const hi = info && typeof info.max === 'number' ? info.max : 1;
    return [lo, hi > lo ? hi : lo + 1];
  }
  A.valueBounds = valueBounds;

  function toPos(info, v) {
    const k = kindOf(info.control);
    if (v == null) return 0;
    if (k === 'gain' || k === 'send') return HX.clamp(HX.dbToPos(v), 0, 1);
    if (k === 'pan') return HX.clamp((v + 1) / 2, 0, 1);
    if (k === 'mute') return v >= 0.5 ? 1 : 0;
    const lo = typeof info.min === 'number' ? info.min : k === 'trim' ? -20 : 0, hi = typeof info.max === 'number' ? info.max : k === 'trim' ? 20 : 1;
    return hi > lo ? HX.clamp((v - lo) / (hi - lo), 0, 1) : 0.5;
  }
  function fromPos(info, p) {
    const k = kindOf(info.control);
    p = HX.clamp(p, 0, 1);
    if (k === 'gain' || k === 'send') return Math.round(Math.max(-60, HX.posToDb(p)) * 10) / 10;
    if (k === 'pan') return Math.round((p * 2 - 1) * 100) / 100;
    if (k === 'mute') return p >= 0.5 ? 1 : 0;
    const lo = typeof info.min === 'number' ? info.min : k === 'trim' ? -20 : 0, hi = typeof info.max === 'number' ? info.max : k === 'trim' ? 20 : 1;
    return Math.round((lo + (hi - lo) * p) * 1000) / 1000;
  }
  const step = (info, fine) => { const k = kindOf(info.control); if (LEVEL.includes(k)) return fine ? 0.1 : 0.5; if (k === 'mute') return 1; const lo = typeof info.min === 'number' ? info.min : 0, hi = typeof info.max === 'number' ? info.max : 1; return ((hi - lo) * (fine ? 0.005 : 0.02)) || 0.01; };
  function fmt(info, v) {
    const k = kindOf(info.control);
    if (v == null) return '-∞ dB';
    if (LEVEL.includes(k)) return HX.fmtDb(v, true) + ' dB';
    if (k === 'pan') return info.control === 'pan_width' ? Math.round(v * 100) + '%' : HX.fmtPan(v);
    if (k === 'mute') return v >= 0.5 ? 'muted' : 'on';
    return String(Math.round(v * 1000) / 1000) + (info.unit && info.unit.length < 6 ? ' ' + info.unit : '');
  }
  function parseValue(info, raw) {
    if (typeof raw === 'number' && Number.isFinite(raw)) {
      const [lo, hi] = valueBounds(info);
      return HX.clamp(raw, lo, hi);
    }
    const s = String(raw || '').trim();
    if (!s) return null;
    const k = kindOf(info && info.control);
    const [lo, hi] = valueBounds(info);
    if (/^(-?\s*(inf|∞)|silence)$/i.test(s)) return lo;
    if (k === 'mute') {
      if (/^(muted?|on|1|true|yes)$/i.test(s)) return 1;
      if (/^(unmuted?|off|0|false|no)$/i.test(s)) return 0;
    }
    if (k === 'pan') {
      if (/^c(enter)?$/i.test(s)) return 0;
      const lr = s.match(/^([lr])\s*(\d+(?:\.\d+)?)%?$/i);
      if (lr) {
        const mag = HX.clamp(parseFloat(lr[2]) / 100, 0, 1);
        return Math.round((lr[1].toLowerCase() === 'l' ? -mag : mag) * 100) / 100;
      }
    }
    if (s.endsWith('%')) {
      const pct = parseFloat(s.slice(0, -1));
      if (!Number.isFinite(pct)) return null;
      if (info && info.control === 'pan_width') return HX.clamp(Math.round((pct / 100) * 100) / 100, lo, hi);
      if (k === 'pan') return HX.clamp(Math.round((pct / 100) * 100) / 100, lo, hi);
      return fromPos(info, HX.clamp(pct / 100, 0, 1));
    }
    const num = parseFloat(s.replace(/\s*db$/i, ''));
    if (!Number.isFinite(num)) return null;
    const clamped = HX.clamp(num, lo, hi);
    return LEVEL.includes(k) ? Math.round(clamped * 10) / 10 : Math.round(clamped * 1000) / 1000;
  }
  A.toPos = toPos; A.fromPos = fromPos; A.fmt = fmt; A.parseValue = parseValue;

  /* ── which lanes are shown: remembered per session in this browser (a convenience only) ── */
  const KEY = 'hx.auto.shown';
  const memo = (() => { try { return JSON.parse(localStorage.getItem(KEY) || '{}'); } catch (e) { return {}; } })();
  const memoKey = (t) => (S.session ? S.session.name : '') + '|' + t.id;
  const shownOf = (t) => (t && Array.isArray(t.autoShown) ? t.autoShown : []);
  let lastInserted = { at: 0, trackId: null, control: null, sec: -1 };
  function setShown(t, list) {
    t.autoShown = list;
    memo[memoKey(t)] = list;
    A._lastRows = A._lastRows.filter((r) => r.trackId !== t.id || list.includes(r.control));
    try { localStorage.setItem(KEY, JSON.stringify(memo)); } catch (e) {}
    HX.renderArrangeHeaders && HX.renderArrangeHeaders();
  }
  const available = () => (HX.mcp.connected ? HX.mcp.tools.includes('automation_list') : true);
  const infoOf = (t, control) => { const d = A.data[t.id]; return d && d.controls.find((c) => c.control === control); };
  const laneOf = (t, control) => { const d = A.data[t.id]; return d && d.lanes[control]; };

  function ensureTrackData(t) {
    if (!t) return null;
    if (!A.data[t.id]) A.data[t.id] = mockData(t);
    return A.data[t.id];
  }

  function ensureControl(t, control, meta) {
    const d = ensureTrackData(t);
    if (!d || !control) return null;
    let info = d.controls.find((c) => c.control === control);
    if (!info) {
      let name = (meta && meta.name) || control;
      let min = meta && typeof meta.min === 'number' ? meta.min : 0;
      let max = meta && typeof meta.max === 'number' ? meta.max : 1;
      let cur = meta && typeof meta.current === 'number' ? meta.current : 0;
      let unit = (meta && meta.unit) || '';
      if (control === 'gain') {
        const emu = (typeof document !== 'undefined' && document.documentElement && document.documentElement.dataset && document.documentElement.dataset.emulator) || 'default';
        name = (emu === 'logic' || emu === 'gb' || emu === 'reaper') ? 'Volume'
          : emu === 'pt' ? 'volume'
          : (emu === 'ableton' || emu === 'fl') ? 'Track Volume'
          : 'Fader';
        unit = 'dB'; cur = t.faderDb || 0;
      }
      else if (control === 'trim') { name = 'Trim'; unit = 'dB'; min = -20; max = 20; cur = 0; }
      else if (control === 'pan_azimuth') { name = 'Pan'; unit = 'pan'; min = -1; max = 1; cur = t.pan || 0; }
      else if (control === 'pan_width') { name = 'Width'; unit = '%'; min = 0; max = 1; cur = 1; }
      else if (control === 'mute') { name = 'Mute'; unit = 'toggle'; min = 0; max = 1; cur = t.mute ? 1 : 0; }
      else if (control.startsWith('send:')) {
        const key = control.slice(5);
        const snd = (t.sends || []).find((s) => String(s.id || s.key || s.name) === key);
        name = 'Send · ' + ((snd && snd.name) || key); unit = 'dB'; cur = (snd && typeof snd.db === 'number') ? snd.db : -60;
      } else if (control.startsWith('plugin:')) {
        const parts = control.split(':');
        const di = Number(parts[1]), pi = Number(parts[2]);
        const dev = (t.devices || []).find((dv, idx) => (dv.real ? dv.index === di : idx === di)) || (t.devices || [])[di];
        const par = dev && (dev.params || []).find((pp, idx) => (typeof pp.realIndex === 'number' ? pp.realIndex === pi : typeof pp.index === 'number' ? pp.index === pi : idx === pi));
        if (dev && par) {
          name = (dev.name || 'Device') + ' · ' + (par.n || par.name || ('Param ' + pi));
          if (typeof par.min === 'number') min = par.min;
          if (typeof par.max === 'number') max = par.max;
          if (typeof par.v === 'number') cur = par.v;
          if (par.unit) unit = par.unit;
        }
      }
      info = { control, name, unit, min, max, current: cur, points: 0, state: 'manual' };
      d.controls.push(info);
    }
    if (!d.lanes[control]) {
      d.lanes[control] = { points: [], state: 'manual', curveStyle: defaultCurveStyle(control), overridden: false };
    } else if (!d.lanes[control].curveStyle) {
      d.lanes[control].curveStyle = defaultCurveStyle(control);
    }
    return info;
  }
  A.ensureControl = ensureControl;

  /* Does a control on a track currently have automation points (bright ● indicator)? */
  function hasAutomation(trackId, control) {
    const d = A.data[trackId];
    if (!d) return false;
    const lane = d.lanes && d.lanes[control];
    if (lane && lane.points && lane.points.length > 0) return true;
    const ctrl = d.controls && d.controls.find((c) => c.control === control);
    return !!(ctrl && ctrl.points > 0);
  }
  A.hasAutomation = hasAutomation;

  /* ── Lock Envelopes (Ableton style) ── */
  A.isLocked = function () {
    if (S && S.ui && typeof S.ui.lockEnvelopes === 'boolean') return S.ui.lockEnvelopes;
    return !!A.locked;
  };
  A.setLocked = function (on) {
    A.locked = !!on;
    if (S && S.ui) S.ui.lockEnvelopes = A.locked;
    try { localStorage.setItem('hx.auto.locked', A.locked ? '1' : '0'); } catch (e) {}
    const btn = HX.$ && HX.$('#btnLockEnv');
    if (btn) { btn.classList.toggle('on', A.locked); btn.setAttribute('aria-pressed', String(A.locked)); }
    HX.emit && HX.emit('auto-lock', A.locked);
    A.refreshHeaders();
    return A.locked;
  };
  A.toggleLocked = function () { return A.setLocked(!A.isLocked()); };

  /* Shift or duplicate track automation when clips move (skipped when Lock Envelopes is ON).
     Writes updated unlocked automation lanes to Engine via automation_write when connected. */
  A.onClipMoved = function (trackId, oldStartBeat, newStartBeat, lenBeats, opts) {
    if (A.isLocked()) return { moved: false, locked: true, lanes: 0, writes: 0 };
    /* on the engine the lines go with the clip in the edit itself (js/regions.js), and are read back after it */
    if (HX.mcp && HX.mcp.connected && HX.timeOps && HX.timeOps.readClipLines) return { moved: false, locked: false, lanes: 0, writes: 0 };
    const t = HX.track && HX.track(trackId);
    const d = t && A.data[trackId];
    if (!d) return { moved: false, locked: false, lanes: 0, writes: 0 };
    const oldStart = HX.beatsToSec(Math.max(0, oldStartBeat));
    const oldEnd = HX.beatsToSec(Math.max(0, oldStartBeat + lenBeats));
    const delta = HX.beatsToSec(newStartBeat) - oldStart;
    const dstTrackId = (opts && opts.toTrackId) || trackId;
    const crossTrack = String(dstTrackId) !== String(trackId);
    if (Math.abs(delta) < 1e-6 && !crossTrack) return { moved: false, locked: false, lanes: 0, writes: 0 };
    const dup = !!(opts && opts.duplicate);
    const dstTrack = crossTrack && HX.track ? HX.track(dstTrackId) : t;
    const dstData = crossTrack && dstTrack ? ensureTrackData(dstTrack) : d;
    const canWriteEngine = !!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function'
      && (!Array.isArray(HX.mcp.tools) || !HX.mcp.tools.length || HX.mcp.tools.includes('automation_write')));
    let lanesMoved = 0;
    let writes = 0;

    const pushEngineLane = (trk, ctrl, laneObj) => {
      if (!canWriteEngine || !trk || trk.real === false) return;
      if (busRefusal(trk.id, ctrl)) return;
      writes++;
      Promise.resolve(HX.mcp.call('automation_write', {
        track_id: String(trk.id),
        control: ctrl,
        points: (laneObj.points || []).map((p) => ({ time: p.t, value: p.v })),
        mode: 'replace-all',
        curve: 'linear',
        state: laneObj.state || 'play',
        guard: false,
      })).catch((e) => { if (HX.log) HX.log('err', 'onClipMoved automation_write · ' + (e && e.message ? e.message : e)); });
    };

    for (const control of Object.keys(d.lanes)) {
      const lane = d.lanes[control];
      if (!lane || !lane.points || !lane.points.length) continue;
      const inRange = lane.points.filter((p) => p.t >= oldStart - EPS && p.t <= oldEnd + EPS);
      if (!inRange.length) continue;
      const shifted = inRange.map((p) => Object.assign({}, p, { t: Math.max(0, Math.round((p.t + delta) * 1e4) / 1e4) }));
      const dstLo = Math.max(0, oldStart + delta), dstHi = Math.max(dstLo, oldEnd + delta);
      if (crossTrack && dstData && dstTrack) {
        ensureControl(dstTrack, control);
        const dstLane = dstData.lanes[control];
        if (!dup) {
          lane.points = lane.points.filter((p) => p.t < oldStart - EPS || p.t > oldEnd + EPS);
          pushEngineLane(t, control, lane);
        }
        const cleanedDst = (dstLane.points || []).filter((p) => p.t < dstLo - EPS || p.t > dstHi + EPS);
        dstLane.points = cleanedDst.concat(shifted).sort((a, b) => a.t - b.t);
        if (!PLAYING.includes(dstLane.state) && PLAYING.includes(lane.state)) dstLane.state = lane.state;
        pushEngineLane(dstTrack, control, dstLane);
      } else {
        const base = dup ? lane.points.slice() : lane.points.filter((p) => p.t < oldStart - EPS || p.t > oldEnd + EPS);
        const cleaned = base.filter((p) => p.t < dstLo - EPS || p.t > dstHi + EPS);
        lane.points = cleaned.concat(shifted).sort((a, b) => a.t - b.t);
        pushEngineLane(t, control, lane);
      }
      lanesMoved++;
    }
    if (lanesMoved) {
      if (HX.arrange) HX.arrange.dirty = true;
      A.refreshHeaders();
    }
    return { moved: lanesMoved > 0, locked: false, lanes: lanesMoved, writes };
  };

  /* ── Overridden Automation & Re-Enable Automation ── */
  function overriddenList() {
    const out = [];
    for (const trackId of Object.keys(A.data)) {
      const d = A.data[trackId];
      if (!d || !d.lanes) continue;
      for (const control of Object.keys(d.lanes)) {
        const lane = d.lanes[control];
        if (lane && lane.overridden) out.push({ trackId, control });
      }
    }
    return out;
  }
  A.overriddenList = overriddenList;

  function isOverridden(trackId, control) {
    const d = A.data[trackId];
    return !!(d && d.lanes && d.lanes[control] && d.lanes[control].overridden);
  }
  A.isOverridden = isOverridden;

  function syncReenableBtn() {
    const list = overriddenList();
    const has = list.length > 0;
    if (S && S.ui) S.ui.reenableAuto = has;
    const btn = HX.$ && HX.$('#btnReenableAuto');
    if (btn) {
      btn.classList.toggle('on', has);
      btn.setAttribute('aria-pressed', String(has));
      btn.style.color = has ? 'var(--warn, #f59e0b)' : '';
      btn.setAttribute('data-info', has
        ? 'Re-enable Automation (' + list.length + ' overridden lane' + (list.length === 1 ? '' : 's') + ')'
        : 'Re-enable Automation: restore automation lanes overridden by manual moves');
    }
    return has;
  }
  A.syncReenableBtn = syncReenableBtn;

  function markOverridden(trackId, control, on) {
    const t = HX.track && HX.track(trackId);
    if (!t) return false;
    ensureControl(t, control);
    const lane = laneOf(t, control);
    if (!lane) return false;
    lane.overridden = on !== false;
    if (lane.overridden && PLAYING.includes(lane.state)) lane.state = 'manual';
    const c = infoOf(t, control);
    if (c && lane.overridden) c.state = lane.state;
    syncReenableBtn();
    A.refreshHeaders();
    return lane.overridden;
  }
  A.markOverridden = markOverridden;

  A.reenableAll = async function () {
    const list = overriddenList();
    for (const item of list) {
      const { trackId, control } = item;
      const t = HX.track && HX.track(trackId);
      const lane = t && laneOf(t, control);
      if (!lane) continue;
      if (HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function') {
        try {
          await HX.mcp.call('automation_set_state', { track_id: trackId, control, state: 'play' });
        } catch (e) {
          HX.log && HX.log('err', 'automation_set_state · ' + e.message);
        }
      }
      lane.state = 'play';
      lane.overridden = false;
      const c = infoOf(t, control);
      if (c) c.state = 'play';
      if (HX.setAuto && !String(control).startsWith('plugin:')) HX.setAuto(trackId, { [control]: 'play' });
    }
    syncReenableBtn();
    A.refreshHeaders();
    if (HX.arrange) HX.arrange.dirty = true;
    HX.emit && HX.emit('auto-reenable', { count: list.length, lanes: list });
    if (HX.toast) {
      HX.toast(list.length
        ? 'Re-enabled ' + list.length + ' overridden automation lane' + (list.length === 1 ? '' : 's')
        : 'All automation lanes are already active');
    }
    return { count: list.length, lanes: list };
  };

  /* ── Multiple Sub-Lanes (+ / -) & Show Automated Parameters ── */
  A.addSubLane = function (trackId, control) {
    const t = HX.track && HX.track(trackId);
    if (!t || t.isMaster) return null;
    const d = ensureTrackData(t);
    const cur = shownOf(t).slice();
    let target = control;
    if (!target) {
      /* Prefer an unshown parameter that already has automation, else next available control */
      const automated = d.controls.find((c) => !cur.includes(c.control) && hasAutomation(t.id, c.control));
      const fallback = d.controls.find((c) => !cur.includes(c.control));
      target = (automated && automated.control) || (fallback && fallback.control) || null;
    }
    if (!target) { HX.toast && HX.toast('All parameters for ' + t.name + ' are already shown'); return null; }
    ensureControl(t, target);
    if (!cur.includes(target)) {
      cur.push(target);
      setShown(t, cur);
    }
    if (HX.mcp && HX.mcp.connected && t.real) {
      A.loadLane(t.id, target).catch((e) => HX.log && HX.log('err', 'automation_get · ' + e.message));
    }
    if (HX.arrange) HX.arrange.dirty = true;
    return target;
  };

  A.removeSubLane = function (trackId, control) {
    const t = HX.track && HX.track(trackId);
    if (!t) return false;
    const cur = shownOf(t);
    if (!cur.includes(control)) return false;
    setShown(t, cur.filter((c) => c !== control));
    if (HX.arrange) HX.arrange.dirty = true;
    return true;
  };

  A.switchLane = function (trackId, oldControl, newControl) {
    const t = HX.track && HX.track(trackId);
    if (!t || !newControl) return false;
    ensureControl(t, newControl);
    const cur = shownOf(t).slice();
    const idx = cur.indexOf(oldControl);
    const existing = cur.indexOf(newControl);
    if (existing >= 0) {
      if (idx >= 0 && idx !== existing) cur.splice(idx, 1);
    } else if (idx >= 0) {
      cur[idx] = newControl;
    } else {
      cur.unshift(newControl);
    }
    setShown(t, cur);
    if (HX.mcp && HX.mcp.connected && t.real) {
      A.loadLane(t.id, newControl).catch((e) => HX.log && HX.log('err', 'automation_get · ' + e.message));
    }
    if (HX.arrange) HX.arrange.dirty = true;
    return true;
  };

  A.showAutomatedOnly = function (trackId) {
    const tracks = trackId
      ? [HX.track && HX.track(trackId)].filter(Boolean)
      : (HX.allTracks ? HX.allTracks() : (S.session && S.session.tracks) || []).filter((t) => t && !t.isMaster);
    const result = {};
    for (const t of tracks) {
      const d = ensureTrackData(t);
      const autoCtrls = d.controls.filter((c) => hasAutomation(t.id, c.control)).map((c) => c.control);
      /* Also include any lane key with points not yet in controls */
      for (const k of Object.keys(d.lanes)) {
        if (d.lanes[k] && d.lanes[k].points && d.lanes[k].points.length && !autoCtrls.includes(k)) autoCtrls.push(k);
      }
      setShown(t, autoCtrls);
      result[t.id] = autoCtrls;
    }
    if (HX.arrange) HX.arrange.dirty = true;
    return trackId ? (result[trackId] || []) : result;
  };

  /* ── Auto-Focus Last Touched Parameter ── */
  function controlFromOp(op) {
    if (!op || typeof op !== 'object') return null;
    if (op.param === 'autoPoints' || op.param === 'autoState' || op.param === 'auto') return null;
    if (op.control) return String(op.control);
    if (op.param === 'fader' || op.param === 'gain' || op.param === 'volume') return 'gain';
    if (op.param === 'trim') return 'trim';
    if (op.param === 'pan' || op.param === 'pan_azimuth') return 'pan_azimuth';
    if (op.param === 'pan_width' || op.param === 'width') return 'pan_width';
    if (op.param === 'mute') return 'mute';
    if (op.param === 'send' && op.key != null) return 'send:' + op.key;
    if (op.param === 'device' || op.param === 'plugin' || op.param === 'devParam') {
      if (typeof op.key === 'string' && op.key.startsWith('plugin:')) return op.key;
      const di = op.devIdx != null ? op.devIdx : (op.pluginIndex != null ? op.pluginIndex : (op.deviceIndex != null ? op.deviceIndex : 0));
      const pi = op.paramIdx != null ? op.paramIdx : (op.paramIndex != null ? op.paramIndex : (op.key != null ? op.key : 0));
      return 'plugin:' + di + ':' + pi;
    }
    if (typeof op.param === 'string' && (op.param.startsWith('send:') || op.param.startsWith('plugin:'))) return op.param;
    return null;
  }
  A.controlFromOp = controlFromOp;

  A.focusParam = function (trackId, control, meta) {
    const t = HX.track && HX.track(trackId);
    if (!t || t.isMaster || !control) return false;
    ensureControl(t, control, meta);
    const cur = shownOf(t).slice();
    if (cur[0] === control) return true;
    const next = [control].concat(cur.filter((c) => c !== control));
    /* Keep multi sub-lanes intact, replacing the primary slot if only 1 lane was open */
    const finalList = cur.length <= 1 ? [control] : [control].concat(cur.slice(1).filter((c) => c !== control));
    setShown(t, finalList.length ? finalList : next);
    if (HX.mcp && HX.mcp.connected && t.real) {
      A.loadLane(t.id, control).catch((e) => HX.log && HX.log('err', 'automation_get · ' + e.message));
    }
    if (HX.arrange) HX.arrange.dirty = true;
    return true;
  };

  /* ── Automation Arm (Live Write / Touch / Latch Recording) ── */
  A.isArmed = function () {
    return !!((S && S.ui && S.ui.autoArm) || HX.autoArm);
  };

  A.recordPoint = function (trackId, param, value, beat) {
    const t = HX.track && HX.track(trackId);
    if (!t) return null;
    const control = controlFromOp({ param }) || String(param || 'gain');
    const info = ensureControl(t, control);
    const lane = laneOf(t, control);
    if (!info || !lane) return null;
    const b = typeof beat === 'number' && Number.isFinite(beat) ? Math.max(0, beat) : (typeof HX.pos === 'function' ? Math.max(0, HX.pos()) : 0);
    const sec = Math.round(HX.beatsToSec(b) * 1e4) / 1e4;
    const [lo, hi] = valueBounds(info);
    const val = typeof value === 'number' && Number.isFinite(value) ? HX.clamp(value, lo, hi) : fromPos(info, 0.5);
    const key = trackId + '|' + control;
    if (!A._recBuffer[key]) A._recBuffer[key] = { trackId, control, points: [] };
    const buf = A._recBuffer[key].points;
    if (buf.length && Math.abs(buf[buf.length - 1].t - sec) < 0.01) buf[buf.length - 1].v = val;
    else buf.push({ t: sec, v: val });
    /* Live visual feedback on the lane while recording */
    lane.overridden = false;
    if (!PLAYING.includes(lane.state) && lane.state !== 'write') lane.state = 'write';
    const existing = lane.points.filter((p) => Math.abs(p.t - sec) >= 0.01);
    existing.push({ t: sec, v: val });
    existing.sort((x, y) => x.t - y.t);
    lane.points = existing;
    info.points = lane.points.length;
    syncReenableBtn();
    if (HX.arrange) HX.arrange.dirty = true;
    return { trackId, control, t: sec, v: val, beat: b };
  };

  A.flushRecorded = function (opts) {
    const keys = Object.keys(A._recBuffer);
    if (!keys.length) return { lanes: 0, points: 0 };
    const eps = opts && typeof opts.epsilon === 'number' ? opts.epsilon : 0.018;
    let lanesDone = 0, totalPts = 0;
    const promises = [];
    for (const key of keys) {
      const rec = A._recBuffer[key];
      delete A._recBuffer[key];
      if (!rec || !rec.points || !rec.points.length) continue;
      const t = HX.track && HX.track(rec.trackId);
      const info = t && infoOf(t, rec.control);
      const lane = t && laneOf(t, rec.control);
      if (!t || !info || !lane) continue;
      const sorted = rec.points.slice().sort((a, b) => a.t - b.t);
      const thinned = simplifyPoints(sorted, eps, info);
      const lo = thinned[0].t, hi = thinned[thinned.length - 1].t;
      const style = laneCurveStyle(lane, rec.control);
      const call = {
        tool: 'automation_write',
        args: {
          track_id: t.id,
          control: rec.control,
          points: thinned.map((p) => ({ time: p.t, value: p.v })),
          mode: 'replace-range',
          curve: style === 'scurve' ? 's_curve' : style,
          start: Math.max(0, Math.round((lo - EPS) * 1e6) / 1e6),
          end: Math.round((hi + EPS) * 1e6) / 1e6,
          state: 'play',
          guard: false,
        },
      };
      lane.recorded = thinned.length;
      lanesDone++;
      totalPts += thinned.length;
      promises.push(A.write(t, rec.control, call, 'Record ' + info.name + ' automation on ' + t.name + ' (' + thinned.length + ' pts)', { freeRange: true }));
    }
    A.refreshHeaders();
    if (lanesDone && HX.toast) {
      HX.toast('Recorded ' + totalPts + ' simplified automation point' + (totalPts === 1 ? '' : 's') + ' across ' + lanesDone + ' lane' + (lanesDone === 1 ? '' : 's'));
    }
    return { lanes: lanesDone, points: totalPts, done: Promise.all(promises) };
  };

  /* ── arrange.js hooks ── */
  A.rows = function (t, y) {
    const d = A.data[t.id];
    if (!d) return [];
    const lh = laneH();
    return shownOf(t).filter((c) => d.lanes[c] && infoOf(t, c)).map((c, i) => ({ t, y: y + i * lh, hgt: lh, autoLane: true, control: c }));
  };

  A.extraHeight = function (track) {
    if (track) {
      const t = typeof track === 'string' ? (HX.track && HX.track(track)) : track;
      if (!t) return 0;
      return A.rows(t, 0).reduce((sum, r) => sum + (r.hgt || 0), 0);
    }
    const sess = S && S.session;
    if (!sess) return 0;
    const visTracks = (sess.tracks || []).filter(
      (t) => !(HX.groups && HX.groups.hidden && HX.groups.hidden(t)) && (!HX.trackMatchesFilter || HX.trackMatchesFilter(t))
    );
    const visReturns = (sess.returns || []).filter(
      (t) => !HX.trackMatchesFilter || HX.trackMatchesFilter(t)
    );
    const all = [...visTracks, ...visReturns, ...(sess.master ? [sess.master] : [])];
    return all.reduce((total, t) => total + A.rows(t, 0).reduce((s, r) => s + (r.hgt || 0), 0), 0);
  };

  A.toggle = function (t) {
    if (!available() || (HX.mcp.connected && !t.real)) return null;
    const n = shownOf(t).length;
    const b = h('button.tog.au', { type: 'button', 'data-info': 'Automation lanes of ' + t.name + (n ? ' (' + n + ' shown)' : '') + ': choose which controls show a lane',
      title: 'Automation lanes', 'aria-label': 'Automation lanes', onclick: (e) => { e.stopPropagation(); A.choose(t); } }, 'A');
    b.classList.toggle('on', n > 0);
    b.setAttribute('aria-label', 'Automation lanes of ' + t.name);
    b.setAttribute('aria-haspopup', 'dialog');
    return b;
  };

  /* Popup parameter picker for a lane header (shows bright ● indicator dots on automated params) */
  A.openParamPicker = function (x, y, t, currentControl) {
    if (!HX.openContextMenu) return;
    const d = ensureTrackData(t);
    const items = [{ header: 'Parameter · ' + t.name }];
    d.controls.forEach((c) => {
      const auto = hasAutomation(t.id, c.control);
      items.push({
        label: (auto ? '● ' : '') + c.name + (c.points ? ' (' + c.points + ')' : ''),
        checked: c.control === currentControl,
        run: () => A.switchLane(t.id, currentControl, c.control),
      });
    });
    items.push({ sep: true });
    items.push({ label: 'Show Automated Parameters Only', run: () => A.showAutomatedOnly(t.id) });
    if (!t.isMaster) items.push({ label: 'Add Sub-Lane (+)', run: () => A.addSubLane(t.id) });
    HX.openContextMenu(x, y, items, 'Choose automation parameter for ' + t.name);
  };

  /* the lane chooser: every control the engine lists for the route, ticked when its lane shows, ● dot when automated */
  A.choose = async function (t) {
    try { await A.load(t.id); } catch (e) { HX.toast('Automation not read: ' + e.message, 3600); return; }
    const d = A.data[t.id]; if (!d) return;
    const now = new Set(shownOf(t));
    const boxes = d.controls.map((c) => {
      const box = h('input', { type: 'checkbox', value: c.control });
      box.checked = now.has(c.control);
      const auto = hasAutomation(t.id, c.control);
      const dot = auto ? h('span.auto-dot', { style: { color: 'var(--warn, #f59e0b)', marginRight: '4px' } }, '●') : null;
      return h('label.auto-pick' + (auto ? '.has-auto' : ''), null, box, ' ', dot, c.name + (c.points ? ' · ' + c.points + ' point' + (c.points === 1 ? '' : 's') : '') + (c.state && c.state !== 'manual' ? ' · ' + modeWord(c.state) : ''));
    });
    const mixed = d.carries && d.carries.others && d.carries.others.length ? ' ' + t.name + ' carries ' + d.carries.others.slice(0, 6).join(', ') + '.' : '';
    const note = d.facts && (d.facts.isBus || d.facts.isMaster || d.facts.busOfGroup) ? h('small', null, 'A bus: its level and its plug-in parameters are never automated while it carries any track that is not a vocal (automate the vocal tracks instead).' + mixed) : null;
    const body = h('div.auto-choose', null, ...boxes, note);
    const yes = await HX.dialog({
      title: 'Automation lanes · ' + t.name, body, cancel: false,
      buttons: [
        { label: 'Cancel', value: false },
        { label: 'Automated Only', value: 'auto' },
        { label: 'Show', value: true, kind: 'primary', focus: true },
      ],
    });
    if (!yes) return;
    if (yes === 'auto') { A.showAutomatedOnly(t.id); return; }
    const list = boxes.map((l) => l.querySelector('input')).filter((b) => b.checked).map((b) => b.value);
    setShown(t, list);
    await Promise.all(list.map((c) => A.loadLane(t.id, c).catch((e) => HX.log('err', 'automation_get · ' + e.message))));
    HX.renderArrangeHeaders && HX.renderArrangeHeaders();
  };

  A.headers = function (t) {
    return A.rows(t, 0).map((r) => {
      const info = infoOf(t, r.control), lane = laneOf(t, r.control);
      const sel = A.sel && A.sel.trackId === t.id && A.sel.control === r.control ? lane.points[A.sel.i] : null;
      const on = lane.state && lane.state !== 'manual';
      const auto = hasAutomation(t.id, r.control);
      const style = laneCurveStyle(lane, r.control);
      const st = h('select.auto-state', { 'aria-pressed': String(!!on), 'aria-label': 'Mode of the ' + info.name + ' automation of ' + t.name + ': ' + modeWord(lane.state),
        'data-info': 'Mode · Off: the control stays where it is · Read: plays the points · Touch: plays them until you move the control while rolling · Latch: like Touch, and keeps writing · Write: records every move while rolling',
        onpointerdown: (e) => e.stopPropagation(), onkeydown: (e) => e.stopPropagation(), onclick: (e) => e.stopPropagation(),
        onchange: (e) => { e.stopPropagation(); Promise.resolve(A.setState(t, r.control, e.target.value)).then((p) => { if (!p) A.refreshHeaders(); }); } },
        ...(t.isMaster ? MODES.slice(0, 2) : MODES).map((m) => h('option', { value: m[0] }, m[1])));
      st.value = MODES.some((m) => m[0] === lane.state) ? lane.state : 'manual';
      const readOnlyMaster = !!(t.isMaster && busRefusal(t.id, r.control));
      const sh = (!t.isMaster && HX.autoShapes) ? h('select.auto-shape', { 'aria-label': 'Insert automation shape on ' + info.name + ' of ' + t.name,
        'data-info': 'Insert an automation shape (S-Curve, Ramp, Sine, Triangle, Square, Saw, Duck Pump, Random Steps) over the selection or loop in one undo step',
        onpointerdown: (e) => e.stopPropagation(), onkeydown: (e) => e.stopPropagation(), onclick: (e) => e.stopPropagation(),
        onchange: (e) => {
          e.stopPropagation();
          const shape = e.target.value;
          e.target.value = '';
          if (shape && HX.autoShapes) HX.autoShapes.insertIntoLane(t, r.control, shape);
        } },
        h('option', { value: '' }, 'Shape…'),
        ...(HX.autoShapes.MENU_SHAPES || HX.autoShapes.SHAPES).map((s) => h('option', { value: s }, HX.autoShapes.LABELS[s] || s))) : null;
      const addSub = !t.isMaster ? h('button.auto-add-sub', { type: 'button', title: 'Add automation sub-lane', 'aria-label': 'Add automation sub-lane for ' + t.name,
        'data-info': 'Add another automation sub-lane under ' + t.name,
        onpointerdown: (e) => e.stopPropagation(), onclick: (e) => { e.stopPropagation(); A.addSubLane(t.id); } }, '+') : null;
      const hide = h('button.auto-hide', { type: 'button', 'aria-label': 'Hide the ' + info.name + ' lane of ' + t.name, 'data-info': 'Hide this lane (the automation stays)',
        onpointerdown: (e) => e.stopPropagation(), onclick: (e) => { e.stopPropagation(); setShown(t, shownOf(t).filter((c) => c !== r.control)); } }, '×');
      const n = lane.points.length;
      const curveTag = style === 'scurve' ? 'S-curves' : style === 'step' ? 'Step' : 'Linear';
      const sub = (sel ? 'point ' + (A.sel.i + 1) + ': ' + fmt(info, sel.v) + ' at ' + sel.t.toFixed(2) + ' s' : n + ' point' + (n === 1 ? '' : 's'))
        + (isLevel(r.control) || style !== 'linear' ? ' · ' + curveTag : '')
        + (readOnlyMaster ? ' · read-only' : '')
        + (lane.overridden ? ' · overridden' : '')
        + (lane.recorded ? ' · ' + lane.recorded + ' recorded' : '');
      const titleBtn = h('b.auto-param-name', {
        title: 'Click to switch automated parameter',
        onclick: (e) => {
          e.stopPropagation();
          const rc = e.currentTarget && e.currentTarget.getBoundingClientRect ? e.currentTarget.getBoundingClientRect() : { left: e.clientX || 120, bottom: e.clientY || 120 };
          A.openParamPicker(rc.left, rc.bottom + 2, t, r.control);
        },
      }, (auto ? '● ' : '') + info.name);
      const el = h('div.th.auto' + (lane.overridden ? '.overridden' : ''), { style: { height: r.hgt + 'px' }, role: 'group', tabindex: '0', 'data-hk': 'auto:' + t.id + ':' + r.control,
        'aria-label': info.name + ' automation of ' + t.name + ', ' + n + ' point' + (n === 1 ? '' : 's') + (on ? ', ' + modeWord(lane.state) : ', off') + '. Left and right arrows pick a point, up and down move it, A adds one at the playhead, Delete removes it, P plays or stops',
        'data-info': info.name + ' automation of ' + t.name + ' · ← → pick a point, ↑ ↓ move it, A add at the playhead, Delete remove, P play/off · right-click for shapes & curve options',
        onpointerdown: () => HX.select(t.id),
        onkeydown: (e) => keys(e, t, r.control),
        oncontextmenu: (e) => {
          e.preventDefault(); e.stopPropagation();
          A.contextMenu(e.clientX, e.clientY, { track: t, control: r.control, sec: HX.beatsToSec(HX.pos()), pointIdx: A.sel && A.sel.trackId === t.id && A.sel.control === r.control ? A.sel.i : -1 });
        } },
        h('i.chip', { style: { background: lane.overridden ? 'var(--warn, #f59e0b)' : t.color, opacity: lane.overridden ? 0.85 : 0.6 } }),
        h('div.th-name', null, titleBtn, h('small', null, sub)),
        h('div.auto-ctl', null, sh, st, addSub, hide));
      return el;
    });
  };

  /* the editable Arrangement tempo track: a row above the tracks */
  const TEMPO_T = { id: '__tempo', name: 'Tempo', clips: [], devices: [], sends: [], color: '#888' };
  const TEMPO_MIN_BPM = 20, TEMPO_MAX_BPM = 400;
  const clampBpm = (b) => Math.round(HX.clamp(Number(b) || 120, TEMPO_MIN_BPM, TEMPO_MAX_BPM) * 100) / 100;
  /* A drag ends three ways: the button comes up (keep the change), the pointer is cancelled, or Escape is pressed
     (both: leave everything as it was). escCancels arms Escape for one drag and returns the function that disarms it. */
  function escCancels(cancel) {
    if (typeof window === 'undefined' || typeof window.addEventListener !== 'function' || typeof window.removeEventListener !== 'function') return () => {};
    let live = true;
    const onKey = (ev) => {
      if (!live || !ev || ev.key !== 'Escape') return;
      if (ev.preventDefault) ev.preventDefault();
      if (ev.stopImmediatePropagation) ev.stopImmediatePropagation();
      cancel();
    };
    window.addEventListener('keydown', onKey, true);
    return () => { if (!live) return; live = false; window.removeEventListener('keydown', onKey, true); };
  }
  /* keep the pointer on the lanes for the length of a drag; a browser that refuses (the pointer is already gone)
     must not stop the drag being set up, which used to leave a preview on screen with nothing listening */
  function capturePointer(el, e) {
    if (!el || !el.setPointerCapture || !e) return;
    try { el.setPointerCapture(e.pointerId); } catch (_) {}
  }
  function barBeatsQ() {
    /* the meter the engine reports comes first: the local signature can be missing or left over from another session */
    const sig = (S && S.session && (S.session.meter || S.session.sig)) || [4, 4];
    const num = Number(sig[0]) || 4, den = Number(sig[1]) || 4;
    return num * (4 / den);
  }
  function beatToBarBeat(beat) {
    const qBar = barBeatsQ();
    const b = Math.max(0, Number(beat) || 0);
    const bar = Math.floor(b / qBar + 1e-6) + 1;
    const rem = Math.max(0, b - (bar - 1) * qBar);
    return { bar, beat: Math.round((1 + rem) * 1000) / 1000 };
  }
  function barBeatToBeat(bar, beat) {
    const qBar = barBeatsQ();
    return Math.max(0, ((Math.max(1, Number(bar) || 1) - 1) * qBar) + Math.max(0, (Number(beat) || 1) - 1));
  }
  function normTempoPoints(list) {
    const defBpm = clampBpm((S && S.session && S.session.tempo) || 120);
    const raw = (Array.isArray(list) ? list : []).map((p) => {
      const b = p.bar != null ? Math.max(1, Math.round(Number(p.bar) || 1)) : beatToBarBeat(HX.secToBeats(Number(p.time) || 0)).bar;
      const bt = p.beat != null ? Math.max(1, Number(p.beat) || 1) : 1;
      const absBeat = barBeatToBeat(b, bt);
      const time = Number.isFinite(Number(p.time)) ? Math.max(0, Number(p.time)) : HX.beatsToSec(absBeat);
      const bpm = clampBpm(p.bpm != null ? p.bpm : defBpm);
      const bpmEnd = clampBpm(p.bpmEnd != null ? p.bpmEnd : (p.bpm_end != null ? p.bpm_end : bpm));
      const ramped = !!(p.ramped || Math.abs(bpmEnd - bpm) > 1e-4);
      return { time, bar: b, beat: bt, bpm, bpmEnd: ramped ? bpmEnd : bpm, ramped };
    });
    if (!raw.length) {
      raw.push({ time: 0, bar: 1, beat: 1, bpm: defBpm, bpmEnd: defBpm, ramped: false });
    }
    raw.sort((a, b) => (a.bar - b.bar) || (a.beat - b.beat) || (a.time - b.time));
    if (raw[0].bar !== 1 || raw[0].beat !== 1) {
      raw.unshift({ time: 0, bar: 1, beat: 1, bpm: raw[0].bpm, bpmEnd: raw[0].bpm, ramped: false });
    } else {
      raw[0].time = 0;
    }
    /* Last point cannot ramp */
    const last = raw[raw.length - 1];
    last.ramped = false;
    last.bpmEnd = last.bpm;
    return raw;
  }
  function toEngineTempoPoints(pts) {
    const list = normTempoPoints(pts);
    return list.map((p, idx) => {
      const o = { bar: p.bar, beat: p.beat || 1, bpm: p.bpm };
      if (p.ramped && idx < list.length - 1 && Math.abs(p.bpmEnd - p.bpm) > 1e-4) {
        o.bpm_end = p.bpmEnd;
      }
      return o;
    });
  }
  function tempoBounds(pts) {
    const list = pts && pts.length ? pts : [{ bpm: (S && S.session && S.session.tempo) || 120, bpmEnd: (S && S.session && S.session.tempo) || 120 }];
    const all = list.flatMap((p) => [p.bpm, p.bpmEnd != null ? p.bpmEnd : p.bpm]);
    const lo = Math.max(TEMPO_MIN_BPM, Math.min(...all) - 20);
    const hi = Math.min(TEMPO_MAX_BPM, Math.max(...all) + 20);
    return [lo, Math.max(lo + 10, hi)];
  }
  A.tempoEditable = () => (!HX.mcp.connected || !Array.isArray(HX.mcp.tools) || !HX.mcp.tools.length || HX.mcp.tools.includes('tempo_set_points'));
  A.commitTempoPoints = function (nextPts, label) {
    const before = normTempoPoints(A.tempo.points);
    const after = normTempoPoints(nextPts);
    return HX.commit(label || 'Edit tempo map', [
      { trackId: TEMPO_T.id, param: 'tempoPoints', key: 'tempo', before, after },
    ]);
  };
  A.addTempoPoint = function (beat, bpm, opts) {
    const bb = beatToBarBeat(beat);
    const nextBpm = clampBpm(bpm != null ? bpm : ((S && S.session && S.session.tempo) || 120));
    const list = normTempoPoints(A.tempo.points);
    const time = HX.beatsToSec(Math.max(0, Number(beat) || 0));
    const existing = list.findIndex((p) => p.bar === bb.bar && Math.abs((p.beat || 1) - bb.beat) < 0.05);
    const pt = {
      time,
      bar: bb.bar,
      beat: bb.beat,
      bpm: nextBpm,
      bpmEnd: (opts && opts.ramped && opts.bpmEnd != null) ? clampBpm(opts.bpmEnd) : nextBpm,
      ramped: !!(opts && opts.ramped),
    };
    if (existing >= 0) list[existing] = pt;
    else list.push(pt);
    return A.commitTempoPoints(list, 'Add tempo point: bar ' + bb.bar + ' (' + fmtBpm(nextBpm) + ' BPM)');
  };
  A.moveTempoPoint = function (idx, nextBeat, nextBpm, opts) {
    const list = normTempoPoints(A.tempo.points);
    if (idx < 0 || idx >= list.length) return Promise.resolve(null);
    const p = Object.assign({}, list[idx]);
    if (opts && opts.ramp) {
      if (idx >= list.length - 1) {
        HX.toast && HX.toast('The last tempo point cannot ramp (add another point after it first)', 3000);
        return Promise.resolve(null);
      }
      const endBpm = clampBpm(nextBpm);
      p.bpmEnd = endBpm;
      p.ramped = Math.abs(endBpm - p.bpm) > 1e-4;
    } else {
      const bpm = clampBpm(nextBpm != null ? nextBpm : p.bpm);
      if (idx > 0 && typeof nextBeat === 'number' && Number.isFinite(nextBeat)) {
        const minBeat = barBeatToBeat(list[idx - 1].bar, list[idx - 1].beat) + 0.25;
        const maxBeat = idx + 1 < list.length ? barBeatToBeat(list[idx + 1].bar, list[idx + 1].beat) - 0.25 : Infinity;
        const clampedBeat = HX.clamp(nextBeat, minBeat, maxBeat);
        const bb = beatToBarBeat(clampedBeat);
        p.bar = bb.bar;
        p.beat = bb.beat;
        p.time = HX.beatsToSec(clampedBeat);
      }
      p.bpm = bpm;
      if (!p.ramped) p.bpmEnd = bpm;
    }
    list[idx] = p;
    return A.commitTempoPoints(list, 'Move tempo point: bar ' + p.bar + ' (' + fmtBpm(p.bpm) + (p.ramped ? '→' + fmtBpm(p.bpmEnd) : '') + ' BPM)');
  };
  A.removeTempoPoint = function (idx) {
    const list = normTempoPoints(A.tempo.points);
    if (idx <= 0 || idx >= list.length) {
      HX.toast && HX.toast('Bar 1 tempo point cannot be deleted (drag it to change initial BPM)', 2800);
      return Promise.resolve(null);
    }
    const removed = list.splice(idx, 1)[0];
    return A.commitTempoPoints(list, 'Remove tempo point at bar ' + removed.bar);
  };
  A.toggleTempoRamp = function (idx) {
    const list = normTempoPoints(A.tempo.points);
    if (idx < 0 || idx >= list.length - 1) {
      HX.toast && HX.toast('A tempo ramp needs a following tempo point', 2600);
      return Promise.resolve(null);
    }
    const p = Object.assign({}, list[idx]);
    p.ramped = !p.ramped;
    p.bpmEnd = p.ramped ? list[idx + 1].bpm : p.bpm;
    list[idx] = p;
    return A.commitTempoPoints(list, (p.ramped ? 'Ramp tempo' : 'Step tempo') + ' at bar ' + p.bar);
  };
  A.tempoRows = () => (A.tempo.shown ? [{ t: TEMPO_T, y: 0, hgt: TEMPO_H, tempoLane: true }] : []);
  A.tempoHeader = function () {
    if (!A.tempo.shown) return [];
    const pts = A.tempo.points, ramps = pts.filter((p) => p.ramped).length;
    const sub = pts.length ? pts.length + ' tempo' + (pts.length === 1 ? '' : 's') + (ramps ? ' · ' + ramps + ' ramp' + (ramps === 1 ? '' : 's') : '') : A.tempo.loaded ? 'no tempo map' : 'reading…';
    return [h('div.th.tempo', { style: { height: TEMPO_H + 'px' }, role: 'group', tabindex: '0', 'data-hk': 'tempo',
      'aria-label': 'Tempo track: ' + (pts.length ? pts.map(words).join('; ') : sub),
      'data-info': 'Editable tempo lane · click to add breakpoint · drag to adjust BPM/bar · ⇧-drag to create ramp · double-click or ⌥-click point to delete' },
      h('i.chip', { style: { background: 'var(--tx2)' } }), h('div.th-name', null, h('b', null, 'Tempo'), h('small', null, sub)))];
  };
  const words = (p) => 'bar ' + p.bar + ': ' + (p.ramped ? fmtBpm(p.bpm) + ' to ' + fmtBpm(p.bpmEnd) + ' BPM' : fmtBpm(p.bpm) + ' BPM');
  const fmtBpm = (b) => String(Math.round(b * 100) / 100);
  A.toggleTempo = function () {
    A.tempo.shown = !A.tempo.shown;
    try { localStorage.setItem('hx.auto.tempo', A.tempo.shown ? '1' : '0'); } catch (e) {}
    if (A.tempo.shown) A.loadTempo().catch((e) => HX.log('err', 'tempo_get_map · ' + e.message));
    HX.renderArrangeHeaders && HX.renderArrangeHeaders();
    return A.tempo.shown;
  };
  A.tempoAvailable = () => (HX.mcp.connected ? HX.mcp.tools.includes('tempo_get_map') : true);

  /* global Arrangement automation mode (A key): show/hide primary automation lane across Arrangement tracks */
  A.syncMode = function () {
    if (!HX.$) return;
    const on = !!A.mode;
    const tb = HX.$('#btnAutoMode');
    if (tb) { tb.classList.toggle('on', on); tb.setAttribute('aria-pressed', String(on)); }
    const ab = HX.$('#autoModeBtn');
    if (ab) {
      const hide = !available();
      ab.hidden = hide;
      ab.toggleAttribute('inert', hide);
      ab.classList.toggle('on', on);
      ab.setAttribute('aria-pressed', String(on));
      ab.style.color = on ? 'var(--acc)' : '';
    }
    syncReenableBtn();
  };
  A.setMode = function (on) {
    const next = !!on;
    A.mode = next;
    const tracks = HX.allTracks ? HX.allTracks() : (S.session && S.session.tracks) || [];
    if (next) {
      tracks.forEach((t) => {
        if (!t || t.isMaster) return;
        const cur = shownOf(t);
        if (!cur.length) t.autoShown = ['gain'];
        if (!HX.mcp.connected) {
          if (!A.data[t.id]) A.data[t.id] = mockData(t);
        } else if (t.real) {
          A.loadLane(t.id, t.autoShown[0] || 'gain').catch((e) => HX.log('err', 'automation_get · ' + e.message));
        }
      });
    } else {
      tracks.forEach((t) => {
        if (!t || t.isMaster) return;
        t.autoShown = [];
      });
      A.rangeSel = null;
    }
    A.syncMode();
    HX.renderArrangeHeaders && HX.renderArrangeHeaders();
    if (HX.arrange) HX.arrange.dirty = true;
    HX.emit && HX.emit('auto-mode', A.mode);
    return A.mode;
  };
  A.toggleMode = function () {
    return A.setMode(!A.mode);
  };

  /* ── drawing ── */
  A.drawLane = function (ctx, r, g) {
    const { X, w, colors } = g;
    const t = r.t, info = infoOf(t, r.control), lane = laneOf(t, r.control);
    if (!info || !lane) return;
    /* Cache row geometry for right-click context menu hit detection */
    const existingRow = A._lastRows.find((x) => x.trackId === t.id && x.control === r.control);
    if (existingRow) { existingRow.y = r.y; existingRow.hgt = r.hgt; existingRow.row = r; }
    else A._lastRows.push({ trackId: t.id, control: r.control, y: r.y, hgt: r.hgt, row: r });

    const y0 = r.y + 4, hh = r.hgt - 9;
    const Y = (v) => y0 + hh * (1 - toPos(info, v));
    const XS = (s) => X(HX.secToBeats(s));
    ctx.fillStyle = colors.light ? 'rgba(0,0,0,.03)' : 'rgba(0,0,0,.16)';
    ctx.fillRect(0, r.y, w, r.hgt);

    /* Time-selection highlight box */
    if (A.rangeSel && A.rangeSel.trackId === t.id && A.rangeSel.control === r.control && A.rangeSel.endSec > A.rangeSel.startSec) {
      const rx0 = Math.max(0, XS(A.rangeSel.startSec)), rx1 = Math.min(w, XS(A.rangeSel.endSec));
      if (rx1 > rx0) {
        ctx.fillStyle = colors.light ? 'rgba(56,139,253,.14)' : 'rgba(96,165,250,.18)';
        ctx.fillRect(rx0, r.y, rx1 - rx0, r.hgt);
        ctx.fillStyle = colors['--acc'] || '#60a5fa';
        ctx.fillRect(Math.round(rx0), r.y, 1, r.hgt);
        ctx.fillRect(Math.round(rx1), r.y, 1, r.hgt);
      }
    }

    const pts = A.drag && A.drag.trackId === t.id && A.drag.control === r.control && A.drag.preview ? A.drag.preview : lane.points;
    const style = laneCurveStyle(lane, r.control);
    const overridden = !!lane.overridden;
    const on = !overridden && lane.state && lane.state !== 'manual';
    const emu = (typeof document !== 'undefined' && document.documentElement && document.documentElement.dataset && document.documentElement.dataset.emulator) || 'default';
    const EMU_AUTO_COLORS = { logic: '#e8c547', gb: '#f0c93d', pt: '#5ea8ff', fl: '#5cd65c', reaper: '#4fd1c5', ableton: '#ff5252' };
    const laneCol = EMU_AUTO_COLORS[emu] || t.color;
    const strokeCol = overridden ? (colors['--warn'] || '#f59e0b') : on ? laneCol : colors['--tx3'];

    /* Build smooth polyline path for fill + stroke */
    const traceCurve = () => {
      if (!pts.length) {
        const v = lineAt(lane, info, 0, r.control);
        ctx.moveTo(0, Y(v)); ctx.lineTo(w, Y(v));
        return;
      }
      ctx.moveTo(0, Y(pts[0].v));
      ctx.lineTo(XS(pts[0].t), Y(pts[0].v));
      for (let idx = 1; idx < pts.length; idx++) {
        const a = pts[idx - 1], b = pts[idx];
        const xA = XS(a.t), xB = XS(b.t);
        if (style === 'step') {
          ctx.lineTo(xB, Y(a.v));
          ctx.lineTo(xB, Y(b.v));
        } else {
          const hasTen = typeof a.tension === 'number' && Math.abs(a.tension) > 1e-6;
          if ((hasTen || (style === 'scurve' && b.t - a.t > 0.08)) && xB - xA > 4) {
            const steps = HX.clamp(Math.ceil((xB - xA) / 4), 6, 48);
            for (let k = 1; k <= steps; k++) {
              const tt = a.t + ((b.t - a.t) * k) / steps;
              ctx.lineTo(XS(tt), Y(evalSegment(a, b, tt, style, a.tension)));
            }
          } else {
            ctx.lineTo(xB, Y(b.v));
          }
        }
      }
      ctx.lineTo(w, Y(pts[pts.length - 1].v));
    };

    /* Subtle translucent Ableton-style area fill beneath the curve */
    ctx.save();
    ctx.beginPath();
    traceCurve();
    ctx.lineTo(w, r.y + r.hgt - 1);
    ctx.lineTo(0, r.y + r.hgt - 1);
    if (ctx.closePath) ctx.closePath();
    ctx.fillStyle = strokeCol;
    ctx.globalAlpha = overridden ? 0.06 : on ? 0.14 : 0.07;
    ctx.fill();
    ctx.restore();

    /* Main automation curve stroke */
    ctx.save();
    ctx.strokeStyle = strokeCol;
    ctx.lineWidth = 1.6;
    ctx.globalAlpha = overridden ? 0.65 : on ? 1 : 0.6;
    if (overridden && ctx.setLineDash) ctx.setLineDash([4, 3]);
    ctx.beginPath();
    traceCurve();
    ctx.stroke();
    ctx.restore();

    /* Anchor breakpoints: squares (selected filled, bent segment anchor marked) */
    const an = anchors(r.control, pts);
    for (const i of an) {
      const p = pts[i], x = XS(p.t); if (x < -6 || x > w + 6) continue;
      const sel = A.sel && A.sel.trackId === t.id && A.sel.control === r.control && A.sel.i === i;
      const bad = A.drag && A.drag.trackId === t.id && A.drag.control === r.control && A.drag.i === i && A.drag.held;
      ctx.fillStyle = bad ? colors['--warn'] : sel ? colors['--tx0'] : colors['--bg0'];
      ctx.strokeStyle = bad ? colors['--warn'] : colors['--tx0']; ctx.lineWidth = 1;
      ctx.fillRect(Math.round(x) - 3, Math.round(Y(p.v)) - 3, 7, 7); ctx.strokeRect(Math.round(x) - 2.5, Math.round(Y(p.v)) - 2.5, 6, 6);
    }

    /* Live drag tooltip (value / curve tension / segment delta) */
    if (A.drag && A.drag.trackId === t.id && A.drag.control === r.control) {
      ctx.fillStyle = colors['--tx0']; ctx.font = '500 9.5px ' + HX.css('--mono'); ctx.textBaseline = 'top';
      let label = '';
      if (A.drag.mode === 'bend') label = formatTension(A.drag.tension, style);
      else if (A.drag.mode === 'range-drag') label = A.drag.tooltip || fmt(info, A.drag.v);
      else if (A.drag.mode === 'select-range') label = (A.drag.endSec - A.drag.startSec).toFixed(2) + ' s selected';
      else label = fmt(info, A.drag.v) + (A.drag.held ? '  · ' + A.drag.held : '');
      ctx.fillText(label, Math.max(2, Math.min(w - 130, XS(A.drag.t) + 6)), r.y + 2);
    }
    ctx.fillStyle = colors['--line']; ctx.fillRect(0, r.y + r.hgt - 1, w, 1);
  };

  A.drawTempo = function (ctx, r, g) {
    const { X, w, colors } = g;
    const pts = (A.drag && A.drag.tempoLane && A.drag.preview) ? A.drag.preview : A.tempo.points;
    ctx.fillStyle = colors['--bg1']; ctx.fillRect(0, r.y, w, r.hgt);
    if (pts.length) {
      const [lo, hi] = tempoBounds(pts);
      const y0 = r.y + 6, hh = r.hgt - 12, Y = (b) => y0 + hh * (1 - (b - lo) / (hi - lo));
      const XS = (s) => X(HX.secToBeats(s));
      ctx.strokeStyle = colors['--acc']; ctx.lineWidth = 1.5; ctx.beginPath();
      const tm = HX.grid && HX.grid.map ? HX.grid.get() : null;
      pts.forEach((p, i) => {
        const x0 = XS(p.time), x1 = i + 1 < pts.length ? XS(pts[i + 1].time) : w;
        if (i === 0) ctx.moveTo(Math.min(0, x0), Y(p.bpm)); else ctx.lineTo(x0, Y(p.bpm));
        const ramp = p.ramped && i + 1 < pts.length;
        if (ramp && tm && !(A.drag && A.drag.tempoLane)) {
          for (let x = Math.max(x0, 0) + 3; x < Math.min(x1, w); x += 3) {
            ctx.lineTo(x, Y(tm.bpmAt(tm.secToBeat(HX.beatsToSec(x / S.ui.zoom + S.ui.scrollX)))));
          }
        }
        ctx.lineTo(x1, Y(ramp ? p.bpmEnd : p.bpm));
      });
      ctx.stroke();
      ctx.font = '500 9.5px ' + HX.css('--mono'); ctx.textBaseline = 'top';
      pts.forEach((p, i) => {
        const x = XS(p.time), y = Y(p.bpm);
        if (x < w + 8 && x > -60) {
          const isSel = A.drag && A.drag.tempoLane && A.drag.idx === i;
          ctx.fillStyle = colors['--tx1'];
          ctx.fillRect(Math.round(x), r.y + 2, 1, r.hgt - 4);
          ctx.fillStyle = isSel ? colors['--acc'] : colors['--bg0'];
          ctx.strokeStyle = colors['--acc'];
          ctx.lineWidth = 1.2;
          ctx.fillRect(Math.round(x) - 3, Math.round(y) - 3, 7, 7);
          ctx.strokeRect(Math.round(x) - 2.5, Math.round(y) - 2.5, 6, 6);
          ctx.fillStyle = colors['--tx1'];
          ctx.fillText(p.ramped ? fmtBpm(p.bpm) + '→' + fmtBpm(p.bpmEnd) : fmtBpm(p.bpm), Math.max(2, x + 5), r.y + 2);
        }
      });
      if (A.drag && A.drag.tempoLane && A.drag.tooltip) {
        ctx.fillStyle = colors['--tx0'];
        ctx.fillText(A.drag.tooltip, Math.max(4, Math.min(w - 140, XS(A.drag.time || 0) + 8)), r.y + r.hgt - 12);
      }
    }
    ctx.fillStyle = colors['--line']; ctx.fillRect(0, r.y + r.hgt - 1, w, 1);
  };

  A.info = function (hit) {
    if (hit.row.tempoLane) return 'Tempo lane · click to add breakpoint · drag point to change BPM/bar · ⇧-drag to create ramp · double-click or ⌥-click to delete';
    const info = infoOf(hit.row.t, hit.row.control) || { name: hit.row.control };
    return info.name + ' automation of ' + hit.row.t.name + ' · click curve to insert · drag (⌘ no snap, ⇧ fine) · double-click point to delete · ⌥-drag segment to bend curve · drag horizontally to select range · right-click for shapes & tools';
  };

  /* ── hit testing (breakpoints & curve segments) ── */
  function nearest(t, control, xPx, yPx, g) {
    const info = infoOf(t, control), lane = laneOf(t, control);
    if (!info || !lane) return -1;
    const r = g.row, y0 = r.y + 4, hh = r.hgt - 9;
    let best = -1, bd = 8;
    for (const i of anchors(control, lane.points)) {
      const p = lane.points[i];
      const d = Math.hypot(g.X(HX.secToBeats(p.t)) - xPx, y0 + hh * (1 - toPos(info, p.v)) - yPx);
      if (d < bd) { bd = d; best = i; }
    }
    return best;
  }

  function hitSegment(t, control, xPx, yPx, g) {
    const info = infoOf(t, control), lane = laneOf(t, control);
    if (!info || !lane || !lane.points.length) return null;
    const r = g.row, y0 = r.y + 4, hh = r.hgt - 9;
    const style = laneCurveStyle(lane, control);
    const an = anchors(control, lane.points);
    if (an.length < 2) return null;
    const sec = HX.beatsToSec(Math.max(0, g.B ? g.B(xPx) : (xPx / (S.ui.zoom || 10) + (S.ui.scrollX || 0))));
    for (let k = 0; k < an.length - 1; k++) {
      const aIdx = an[k], bIdx = an[k + 1];
      const a = lane.points[aIdx], b = lane.points[bIdx];
      if (sec >= a.t - 0.05 && sec <= b.t + 0.05) {
        const v = evalSegment(a, b, HX.clamp(sec, a.t, b.t), style, a.tension);
        const yLine = y0 + hh * (1 - toPos(info, v));
        const dist = Math.abs(yPx - yLine);
        if (dist <= 16 || g.anyY) return { segIdx: k, aIdx, bIdx, a, b, dist, sec };
      }
    }
    return null;
  }
  A.hitSegment = hitSegment;

  /* ── per-segment curve tension bending & curve style switching ── */
  A.setSegmentTension = function (t, control, segIdx, tension) {
    const info = infoOf(t, control), lane = laneOf(t, control);
    if (!info || !lane || !lane.points.length) return Promise.resolve(null);
    const an = anchors(control, lane.points);
    if (segIdx < 0 || segIdx + 1 >= an.length) return Promise.resolve(null);
    const a = Object.assign({}, lane.points[an[segIdx]]);
    const b = Object.assign({}, lane.points[an[segIdx + 1]]);
    const ten = Math.round(HX.clamp(Number(tension) || 0, -1, 1) * 100) / 100;
    a.tension = ten;
    a.anchor = true;
    b.anchor = true;
    const style = laneCurveStyle(lane, control);
    const sampled = sampleCurve([a, b], style);
    if (sampled.length) {
      sampled[0].tension = ten;
      sampled[0].anchor = true;
      sampled[sampled.length - 1].anchor = true;
    }
    const call = {
      tool: 'automation_write',
      args: {
        track_id: t.id,
        control,
        points: sampled.map((p) => {
          const out = { time: Math.round(p.t * 1e4) / 1e4, value: p.v };
          if (typeof p.tension === 'number') out.tension = p.tension;
          if (p.anchor) out.anchor = true;
          if (p.sampled) out.sampled = true;
          return out;
        }),
        mode: 'replace-range',
        curve: 'linear',
        presampled: true,
        start: Math.round((a.t - EDGE) * 1e6) / 1e6,
        end: Math.round((b.t + EDGE) * 1e6) / 1e6,
        guard: false,
      },
    };
    return A.write(t, control, call, 'Bend ' + info.name + ' curve (' + formatTension(ten, style) + ')', { freeRange: true });
  };

  A.setCurveStyle = function (t, control, style) {
    if (!CURVE_STYLES.includes(style)) return Promise.resolve(null);
    const info = ensureControl(t, control), lane = laneOf(t, control);
    if (!info || !lane) return Promise.resolve(null);
    lane.curveStyle = style;
    if (lane.points.length >= 2) {
      const an = anchors(control, lane.points);
      const keyPts = an.map((idx) => Object.assign({}, lane.points[idx], { anchor: true }));
      const sampled = sampleCurve(keyPts, style);
      const call = {
        tool: 'automation_write',
        args: {
          track_id: t.id,
          control,
          points: sampled.map((p) => {
            const out = { time: Math.round(p.t * 1e4) / 1e4, value: p.v };
            if (typeof p.tension === 'number') out.tension = p.tension;
            if (p.anchor) out.anchor = true;
            if (p.sampled) out.sampled = true;
            return out;
          }),
          mode: 'replace-all',
          curve: 'linear',
          presampled: true,
          guard: false,
        },
      };
      return A.write(t, control, call, 'Set ' + info.name + ' curve style to ' + style, { freeRange: true });
    }
    A.refreshHeaders();
    return Promise.resolve(style);
  };

  /* ── Time-Range Segment Drag (automatic boundary breakpoints at start & end, Ableton style) ── */
  A.dragTimeRange = function (t, control, startSec, endSec, deltaOrOpts, opts) {
    const info = infoOf(t, control), lane = laneOf(t, control);
    if (!info || !lane) return null;
    const o = typeof deltaOrOpts === 'object' && deltaOrOpts !== null ? deltaOrOpts : Object.assign({ delta: Number(deltaOrOpts) || 0 }, opts || {});
    const loT = Math.max(0, Math.min(startSec, endSec));
    const hiT = Math.max(loT, Math.max(startSec, endSec));
    if (hiT - loT < 1e-4) return null;
    const [vLo, vHi] = valueBounds(info);
    const clampVal = (v) => {
      const c = HX.clamp(v, vLo, vHi);
      const k = kindOf(control);
      if (k === 'mute') return c >= 0.5 ? 1 : 0;
      return LEVEL.includes(k) ? Math.round(c * 10) / 10 : Math.round(c * 1000) / 1000;
    };
    const baseAt = (sec) => {
      const v = lineAt(lane, info, sec, control);
      return typeof v === 'number' ? v : (typeof info.current === 'number' ? info.current : fromPos(info, 0.5));
    };
    const vBefore = baseAt(loT);
    const vAfter = baseAt(hiT);
    const delta = typeof o.delta === 'number' ? o.delta : (typeof o.targetVal === 'number' ? o.targetVal - vBefore : 0);
    const inner = lane.points.filter((p) => p.t > loT + BOUND_EPS && p.t < hiT - BOUND_EPS);
    const newPts = [];
    const tPre = Math.max(0, Math.round((loT - BOUND_EPS) * 1e4) / 1e4);
    const tStart = Math.round(loT * 1e4) / 1e4;
    const tEnd = Math.round(hiT * 1e4) / 1e4;
    const tPost = Math.round((hiT + BOUND_EPS) * 1e4) / 1e4;
    if (tPre < tStart) newPts.push({ time: tPre, value: clampVal(vBefore), anchor: true });
    newPts.push({ time: tStart, value: clampVal(vBefore + delta), anchor: true });
    for (const p of inner) {
      newPts.push({ time: Math.round(p.t * 1e4) / 1e4, value: clampVal(p.v + delta), anchor: !!p.anchor });
    }
    newPts.push({ time: tEnd, value: clampVal(vAfter + delta), anchor: true });
    newPts.push({ time: tPost, value: clampVal(vAfter), anchor: true });
    const call = {
      tool: 'automation_write',
      args: {
        track_id: t.id,
        control,
        points: newPts,
        mode: 'replace-range',
        curve: 'linear',
        start: Math.max(0, Math.round((tPre - EPS) * 1e6) / 1e6),
        end: Math.round((tPost + EPS) * 1e6) / 1e6,
        guard: false,
      },
    };
    const preview = after(lane.points, call);
    if (o.previewOnly) return { points: preview, call, delta, vStart: clampVal(vBefore + delta) };
    return A.write(t, control, call, 'Move ' + info.name + ' segment (' + loT.toFixed(2) + '–' + hiT.toFixed(2) + ' s)', { freeRange: true });
  };

  /* ── Simplify / Copy / Paste / Duplicate / Clear / Edit Value ── */
  A.simplifyLane = function (t, control, epsilon, range) {
    const info = infoOf(t, control), lane = laneOf(t, control);
    if (!info || !lane || lane.points.length <= 2) {
      HX.toast && HX.toast('Envelope already simplified');
      return Promise.resolve(null);
    }
    const r = range || (A.rangeSel && A.rangeSel.trackId === t.id && A.rangeSel.control === control ? A.rangeSel : null);
    let srcPts = lane.points;
    let start = null, end = null;
    if (r && r.endSec > r.startSec) {
      srcPts = lane.points.filter((p) => p.t >= r.startSec - EPS && p.t <= r.endSec + EPS);
      start = Math.max(0, Math.round((r.startSec - EPS) * 1e6) / 1e6);
      end = Math.round((r.endSec + EPS) * 1e6) / 1e6;
    }
    if (srcPts.length <= 2) return Promise.resolve(null);
    const beforeN = srcPts.length;
    const thinned = simplifyPoints(srcPts, typeof epsilon === 'number' ? epsilon : 0.018, info);
    const call = {
      tool: 'automation_write',
      args: {
        track_id: t.id,
        control,
        points: thinned.map((p) => ({ time: Math.round(p.t * 1e4) / 1e4, value: p.v, anchor: true })),
        mode: r ? 'replace-range' : 'replace-all',
        curve: 'linear',
        ...(r ? { start, end } : {}),
        guard: false,
      },
    };
    const p = A.write(t, control, call, 'Simplify ' + info.name + ' envelope (' + beforeN + ' → ' + thinned.length + ' pts)', { freeRange: true });
    HX.toast && HX.toast('Simplified ' + info.name + ': ' + beforeN + ' → ' + thinned.length + ' points');
    return p;
  };

  A.copyRange = function (t, control, startSec, endSec) {
    const lane = laneOf(t, control);
    if (!lane || !lane.points.length) { HX.toast && HX.toast('No automation points to copy'); return null; }
    const hasRange = typeof startSec === 'number' && typeof endSec === 'number' && endSec > startSec;
    const lo = hasRange ? startSec : lane.points[0].t;
    const hi = hasRange ? endSec : lane.points[lane.points.length - 1].t;
    const pts = lane.points.filter((p) => p.t >= lo - EPS && p.t <= hi + EPS).map((p) => ({
      dt: Math.round((p.t - lo) * 1e4) / 1e4,
      v: p.v,
      ...(typeof p.tension === 'number' ? { tension: p.tension } : {}),
    }));
    if (!pts.length) { HX.toast && HX.toast('No automation points in selection'); return null; }
    A.clipboard = { control, duration: Math.max(0.05, hi - lo), curveStyle: laneCurveStyle(lane, control), points: pts };
    HX.toast && HX.toast('Copied ' + pts.length + ' automation point' + (pts.length === 1 ? '' : 's'));
    return A.clipboard;
  };

  A.pasteRange = function (t, control, atSec) {
    const clip = A.clipboard;
    const info = ensureControl(t, control), lane = laneOf(t, control);
    if (!clip || !clip.points || !clip.points.length || !info || !lane) {
      HX.toast && HX.toast('Automation clipboard is empty');
      return Promise.resolve(null);
    }
    const start = typeof atSec === 'number' && Number.isFinite(atSec) ? Math.max(0, atSec) : HX.beatsToSec(HX.pos());
    const [lo, hi] = valueBounds(info);
    const pts = clip.points.map((p) => ({
      time: Math.round((start + p.dt) * 1e4) / 1e4,
      value: HX.clamp(p.v, lo, hi),
      ...(typeof p.tension === 'number' ? { tension: p.tension } : {}),
    }));
    const end = Math.round((start + clip.duration) * 1e4) / 1e4;
    const call = {
      tool: 'automation_write',
      args: {
        track_id: t.id,
        control,
        points: pts,
        mode: 'replace-range',
        curve: 'linear',
        start: Math.max(0, Math.round((start - EPS) * 1e6) / 1e6),
        end: Math.round((end + EPS) * 1e6) / 1e6,
        guard: false,
      },
    };
    return A.write(t, control, call, 'Paste ' + info.name + ' automation at ' + start.toFixed(2) + ' s', { freeRange: true });
  };

  A.duplicateRange = function (t, control, startSec, endSec) {
    const lane = laneOf(t, control), info = infoOf(t, control);
    if (!lane || !info || !lane.points.length) { HX.toast && HX.toast('Nothing to duplicate'); return Promise.resolve(null); }
    const rs = A.rangeSel && A.rangeSel.trackId === t.id && A.rangeSel.control === control ? A.rangeSel : null;
    const lo = typeof startSec === 'number' ? startSec : (rs ? rs.startSec : lane.points[0].t);
    const hi = typeof endSec === 'number' ? endSec : (rs ? rs.endSec : lane.points[lane.points.length - 1].t);
    const span = hi - lo;
    if (span <= 1e-4) return Promise.resolve(null);
    const src = lane.points.filter((p) => p.t >= lo - EPS && p.t <= hi + EPS);
    if (!src.length) return Promise.resolve(null);
    const dstStart = hi;
    const dstEnd = hi + span;
    const dupPts = src.map((p) => ({
      time: Math.round((dstStart + (p.t - lo)) * 1e4) / 1e4,
      value: p.v,
      ...(typeof p.tension === 'number' ? { tension: p.tension } : {}),
    }));
    const call = {
      tool: 'automation_write',
      args: {
        track_id: t.id,
        control,
        points: dupPts,
        mode: 'replace-range',
        curve: 'linear',
        start: Math.round((dstStart + EPS) * 1e6) / 1e6,
        end: Math.round((dstEnd + EPS) * 1e6) / 1e6,
        guard: false,
      },
    };
    A.rangeSel = { trackId: t.id, control, startSec: dstStart, endSec: dstEnd };
    return A.write(t, control, call, 'Duplicate ' + info.name + ' automation', { freeRange: true });
  };

  A.clearLane = function (t, control, startSec, endSec) {
    const info = infoOf(t, control), lane = laneOf(t, control);
    if (!info || !lane) return Promise.resolve(null);
    const hasRange = typeof startSec === 'number' && typeof endSec === 'number' && endSec > startSec;
    const args = hasRange
      ? { track_id: t.id, control, start: Math.max(0, Math.round(startSec * 1e6) / 1e6), end: Math.round(endSec * 1e6) / 1e6 }
      : { track_id: t.id, control };
    return A.write(t, control, { tool: 'automation_clear', args },
      'Clear ' + info.name + ' automation of ' + t.name, { freeRange: true });
  };

  A.editPointValue = function (t, control, pointIdx, rawVal, atSec) {
    const info = ensureControl(t, control), lane = laneOf(t, control);
    if (!info || !lane) return Promise.resolve(null);
    const parsed = parseValue(info, rawVal);
    if (parsed == null) { HX.toast && HX.toast('Invalid value: ' + rawVal); return Promise.resolve(null); }
    if (pointIdx != null && pointIdx >= 0 && lane.points[pointIdx]) {
      const p = lane.points[pointIdx];
      const prop = A.propose(t, control, pointIdx, p.t, parsed, { freeRange: true });
      if (!prop || !prop.call) return Promise.resolve(null);
      return A.write(t, control, prop.call, 'Set ' + info.name + ' point to ' + fmt(info, parsed), { freeRange: true });
    }
    const sec = typeof atSec === 'number' && Number.isFinite(atSec) ? Math.max(0, Math.round(atSec * 1e4) / 1e4) : Math.round(HX.beatsToSec(HX.pos()) * 1e4) / 1e4;
    const call = {
      tool: 'automation_write',
      args: {
        track_id: t.id,
        control,
        points: [{ time: sec, value: parsed, anchor: true }],
        mode: 'replace-range',
        curve: 'linear',
        start: Math.max(0, sec - EPS),
        end: sec + EPS,
        guard: false,
      },
    };
    return A.write(t, control, call, 'Set ' + info.name + ' value to ' + fmt(info, parsed) + ' at ' + sec.toFixed(2) + ' s', { freeRange: true });
  };

  A.promptEditValue = async function (t, control, pointIdx, atSec) {
    const info = ensureControl(t, control), lane = laneOf(t, control);
    if (!info || !lane || !HX.dialog) return null;
    const curVal = pointIdx >= 0 && lane.points[pointIdx]
      ? lane.points[pointIdx].v
      : lineAt(lane, info, typeof atSec === 'number' ? atSec : HX.beatsToSec(HX.pos()), control);
    const inp = h('input.auto-val-inp', {
      type: 'text',
      value: curVal != null ? fmt(info, curVal) : '',
      placeholder: isLevel(control) ? 'e.g. -6.0 dB' : 'e.g. 45%',
      style: { width: '100%', padding: '6px 8px' },
    });
    const body = h('div.auto-val-dlg', null,
      h('label', { style: { display: 'block', marginBottom: '6px' } }, info.name + ' value (accepts dB, %, L/R pan, or number):'),
      inp);
    const ok = await HX.dialog({
      title: 'Edit Value · ' + info.name, body, cancel: false,
      buttons: [{ label: 'Cancel', value: false }, { label: 'Apply', value: true, kind: 'primary', focus: true }],
    });
    if (!ok) return null;
    return A.editPointValue(t, control, pointIdx, inp.value, atSec);
  };

  /* ── Right-Click Context Menu on Lane / Breakpoint ── */
  function buildContextMenuItems(ctx) {
    const t = ctx.track, control = ctx.control;
    const info = ensureControl(t, control), lane = laneOf(t, control);
    if (!info || !lane) return [];
    if (t.isMaster && busRefusal(t.id, control)) {
      return [
        { header: t.name + ' · ' + info.name + ' (read-only)' },
        { label: 'Hide Lane', run: () => setShown(t, shownOf(t).filter((c) => c !== control)) },
      ];
    }
    const sec = typeof ctx.sec === 'number' ? ctx.sec : HX.beatsToSec(HX.pos());
    const ptIdx = typeof ctx.pointIdx === 'number' ? ctx.pointIdx : -1;
    const seg = ctx.seg || null;
    const style = laneCurveStyle(lane, control);
    const rs = A.rangeSel && A.rangeSel.trackId === t.id && A.rangeSel.control === control ? A.rangeSel : null;
    const shapesApi = HX.autoShapes;
    const menuShapes = shapesApi ? (shapesApi.MENU_SHAPES || shapesApi.SHAPES) : [];
    const items = [
      { header: t.name + ' · ' + info.name + (ptIdx >= 0 && lane.points[ptIdx] ? ' (' + fmt(info, lane.points[ptIdx].v) + ')' : '') },
      { label: 'Edit Value…', run: () => A.promptEditValue(t, control, ptIdx, sec) },
      ptIdx >= 0 && { label: 'Delete Breakpoint', kbd: '⌫', run: () => A.remove(t, control, ptIdx, { freeRange: true }) },
      ptIdx < 0 && { label: 'Insert Breakpoint Here', run: () => A.add(t, control, sec, { freeRange: true }) },
      { sep: true },
      shapesApi && {
        label: 'Insert Shape ▸',
        run: () => {
          const shapeItems = [{ header: 'Insert Shape · ' + info.name }].concat(
            menuShapes.map((sid) => ({
              label: (shapesApi.LABELS && shapesApi.LABELS[sid]) || sid,
              run: () => shapesApi.insertIntoLane(t, control, sid, rs ? { startBeat: HX.secToBeats(rs.startSec), endBeat: HX.secToBeats(rs.endSec), freeRange: true } : { freeRange: true }),
            }))
          );
          if (HX.openContextMenu) HX.openContextMenu(ctx.x || 120, ctx.y || 120, shapeItems, 'Insert automation shape');
        },
      },
      { sep: true },
      { header: 'Curve Style' },
      { label: 'S-Curve (Smooth)', checked: style === 'scurve', run: () => A.setCurveStyle(t, control, 'scurve') },
      { label: 'Linear', checked: style === 'linear', run: () => A.setCurveStyle(t, control, 'linear') },
      { label: 'Step / Hold', checked: style === 'step', run: () => A.setCurveStyle(t, control, 'step') },
      seg && { label: 'Reset Segment Curve', kbd: '⌥-DblClick', run: () => A.setSegmentTension(t, control, seg.segIdx, 0) },
      { sep: true },
      { label: 'Simplify Envelope', disabled: lane.points.length <= 2, run: () => A.simplifyLane(t, control) },
      { label: 'Duplicate Selection', kbd: '⌘D', disabled: !lane.points.length, run: () => A.duplicateRange(t, control, rs ? rs.startSec : undefined, rs ? rs.endSec : undefined) },
      { label: 'Copy Automation', kbd: '⌘C', disabled: !lane.points.length, run: () => A.copyRange(t, control, rs ? rs.startSec : undefined, rs ? rs.endSec : undefined) },
      { label: 'Paste Automation', kbd: '⌘V', disabled: !A.clipboard, run: () => A.pasteRange(t, control, sec) },
      { label: rs ? 'Clear Selection' : 'Clear Envelope', danger: true, disabled: !lane.points.length, run: () => A.clearLane(t, control, rs ? rs.startSec : undefined, rs ? rs.endSec : undefined) },
      { sep: true },
      { label: 'Lock Envelopes', checked: A.isLocked(), run: () => A.toggleLocked() },
      { label: 'Show Automated Parameters', run: () => A.showAutomatedOnly(t.id) },
      (lane.overridden || overriddenList().length > 0) && { label: 'Re-enable Automation', run: () => A.reenableAll() },
    ];
    return items.filter(Boolean);
  }
  A.buildContextMenuItems = buildContextMenuItems;

  A.contextMenu = function (x, y, ctx) {
    if (!HX.openContextMenu || !ctx || !ctx.track || !ctx.control) return null;
    const items = buildContextMenuItems(Object.assign({ x, y }, ctx));
    return HX.openContextMenu(x, y, items, ctx.track.name + ' automation actions');
  };

  /* ── the pointer ── */
  function nearestTempo(xPx, yPx, row, X) {
    const pts = normTempoPoints(A.tempo.points);
    const [lo, hi] = tempoBounds(pts);
    const y0 = row.y + 6, hh = row.hgt - 12;
    let best = -1, bd = 10;
    for (let i = 0; i < pts.length; i++) {
      const px = X(HX.secToBeats(pts[i].time));
      const py = y0 + hh * (1 - (pts[i].bpm - lo) / (hi - lo));
      const d = Math.hypot(px - xPx, py - yPx);
      if (d < bd) { bd = d; best = i; }
    }
    return best;
  }

  A.pointerDown = function (e, hit, g) {
    const { rect, B, lanesWrap, X, snap } = g;
    const t = hit.row.t, control = hit.row.control;
    if (hit.row.tempoLane) {
      if (!A.tempoEditable()) return HX.locate(snap ? snap(hit.beat) : hit.beat);
      const tx = e.clientX - rect.left, ty = e.clientY - rect.top;
      const pts0 = normTempoPoints(A.tempo.points);
      const [lo, hi] = tempoBounds(pts0);
      const y0 = hit.row.y + 6, hh = Math.max(8, hit.row.hgt - 12);
      const bpmFromY = (cy) => clampBpm(lo + (1 - HX.clamp((cy - rect.top - y0) / hh, 0, 1)) * (hi - lo));
      const beatFromX = (cx, bypass) => {
        const raw = Math.max(0, B(cx - rect.left));
        return (!bypass && typeof snap === 'function') ? snap(raw) : raw;
      };
      const idx = nearestTempo(tx, ty, hit.row, X);
      if (idx >= 0) {
        if (e.altKey) {
          if (idx > 0) A.removeTempoPoint(idx);
          return;
        }
        const rampDrag = !!e.shiftKey && idx < pts0.length - 1;
        const startX = e.clientX, startY = e.clientY;
        const p0 = pts0[idx];
        A.drag = { tempoLane: true, idx, ramp: rampDrag, moved: false, preview: pts0.map((p) => Object.assign({}, p)), nextBeat: HX.secToBeats(p0.time), nextBpm: rampDrag ? p0.bpmEnd : p0.bpm, time: p0.time, tooltip: '' };
        capturePointer(lanesWrap, e); let offEsc = () => {};
        const mv = (ev) => {
          if (!A.drag || !A.drag.tempoLane) return;
          if (!A.drag.moved && Math.abs(ev.clientX - startX) < 2 && Math.abs(ev.clientY - startY) < 2) return;
          A.drag.moved = true;
          const nb = bpmFromY(ev.clientY);
          const preview = pts0.map((p) => Object.assign({}, p));
          if (rampDrag) {
            preview[idx].bpmEnd = nb;
            preview[idx].ramped = Math.abs(nb - preview[idx].bpm) > 1e-4;
            A.drag.nextBpm = nb;
            A.drag.tooltip = 'Bar ' + preview[idx].bar + ' · ' + fmtBpm(preview[idx].bpm) + '→' + fmtBpm(nb) + ' BPM (ramp)';
          } else {
            const bt = idx > 0 ? beatFromX(ev.clientX, !!(ev.metaKey || ev.ctrlKey)) : 0;
            const minBeat = idx > 0 ? barBeatToBeat(pts0[idx - 1].bar, pts0[idx - 1].beat) + 0.25 : 0;
            const maxBeat = idx + 1 < pts0.length ? barBeatToBeat(pts0[idx + 1].bar, pts0[idx + 1].beat) - 0.25 : Infinity;
            const clampedBeat = idx > 0 ? HX.clamp(bt, minBeat, maxBeat) : 0;
            const bb = beatToBarBeat(clampedBeat);
            preview[idx].bar = idx > 0 ? bb.bar : 1;
            preview[idx].beat = idx > 0 ? bb.beat : 1;
            preview[idx].time = idx > 0 ? HX.beatsToSec(clampedBeat) : 0;
            preview[idx].bpm = nb;
            if (!preview[idx].ramped) preview[idx].bpmEnd = nb;
            A.drag.nextBeat = clampedBeat;
            A.drag.nextBpm = nb;
            A.drag.time = preview[idx].time;
            A.drag.tooltip = 'Bar ' + preview[idx].bar + ' · ' + fmtBpm(nb) + ' BPM';
          }
          A.drag.preview = preview;
          if (HX.arrange) HX.arrange.dirty = true;
        };
        const off = () => { lanesWrap.removeEventListener('pointermove', mv); lanesWrap.removeEventListener('pointerup', up); lanesWrap.removeEventListener('pointercancel', cancel); offEsc(); };
        /* a cancelled pointer or Escape: the tempo point stays where it was and the playhead does not jump */
        const cancel = () => { off(); A.drag = null; if (HX.arrange) HX.arrange.dirty = true; };
        const up = () => {
          off();
          const d = A.drag; A.drag = null; if (HX.arrange) HX.arrange.dirty = true;
          if (d && d.moved) {
            A.moveTempoPoint(idx, d.nextBeat, d.nextBpm, { ramp: d.ramp });
          } else {
            HX.locate(snap ? snap(hit.beat) : hit.beat);
          }
        };
        lanesWrap.addEventListener('pointermove', mv); lanesWrap.addEventListener('pointerup', up); lanesWrap.addEventListener('pointercancel', cancel); offEsc = escCancels(cancel);
        return;
      }
      /* Click on empty space in editable Tempo lane adds a tempo breakpoint */
      const addBeat = beatFromX(e.clientX, !!(e.metaKey || e.ctrlKey));
      const addBpm = bpmFromY(e.clientY);
      A.addTempoPoint(addBeat, addBpm, { ramped: !!e.shiftKey });
      return;
    }
    HX.select(t.id);
    const info = infoOf(t, control), lane = laneOf(t, control);
    if (!info || !lane) return;
    const x = e.clientX - rect.left, y = e.clientY - rect.top;
    const y0 = hit.row.y + 4, hh = hit.row.hgt - 9;
    const snapSecFor = (clientX, bypass) => {
      const rawBeat = Math.max(0, B(clientX - rect.left));
      const b = (!bypass && typeof snap === 'function') ? snap(rawBeat) : rawBeat;
      return Math.round(HX.beatsToSec(Math.max(0, b)) * 1e4) / 1e4;
    };

    /* 1. Draw Mode (B) freehand stroke with auto-simplification on release */
    if (HX.drawMode && HX.drawMode()) {
      const why = busRefusal(t.id, control);
      if (why) { HX.toast(why, 5200); A.refreshHeaders(); return; }
      const sampleAt = (cx, cy, bypass) => {
        const tt = snapSecFor(cx, bypass);
        let vv = fromPos(info, 1 - (cy - rect.top - y0) / hh);
        if (kindOf(control) === 'mute') vv = vv >= 0.5 ? 1 : 0;
        return { t: tt, v: vv };
      };
      const stroke = [sampleAt(e.clientX, e.clientY, true)];
      /* the preview's points in time order, kept that way as each pointer move adds one (a stroke drawn left to right
         appends; one drawn back or zig-zagging inserts in place): the whole stroke is sorted once, on release, not on
         every move */
      const ordered = [];
      const addOrdered = (p) => {
        const n = ordered.length;
        if (!n || p.t >= ordered[n - 1].t) {
          if (n && p.t - ordered[n - 1].t < MIN_GAP) ordered[n - 1] = p; else ordered.push(p);
          return;
        }
        let lo = 0, hi = n;                                   // first point later than p
        while (lo < hi) { const mid = (lo + hi) >> 1; if (ordered[mid].t <= p.t) lo = mid + 1; else hi = mid; }
        let from = lo, to = lo;                               // neighbours closer than MIN_GAP give way to p
        while (from > 0 && p.t - ordered[from - 1].t < MIN_GAP) from--;
        while (to < n && ordered[to].t - p.t < MIN_GAP) to++;
        ordered.splice(from, to - from, p);
      };
      const callFor = (dedup) => {
        const lo = dedup[0].t, hi = dedup[dedup.length - 1].t;
        const style = laneCurveStyle(lane, control);
        return {
          tool: 'automation_write',
          args: {
            track_id: t.id,
            control,
            points: dedup.map((p) => ({ time: p.t, value: p.v })),
            mode: 'replace-range',
            curve: style === 'scurve' ? 's_curve' : style,
            start: Math.max(0, Math.round((lo - EPS) * 1e6) / 1e6),
            end: Math.round((hi + EPS) * 1e6) / 1e6,
            guard: false,
          },
        };
      };
      const buildCall = (ptsSrc) => {                        // a whole list at once (the simplified stroke, on release)
        const pts = ptsSrc.slice().sort((a, b) => a.t - b.t);
        const dedup = [];
        for (const p of pts) {
          if (!dedup.length || p.t - dedup[dedup.length - 1].t >= MIN_GAP) dedup.push(p);
          else dedup[dedup.length - 1] = p;
        }
        return callFor(dedup);
      };
      addOrdered(stroke[0]);
      const initCall = callFor(ordered);
      A.drag = { trackId: t.id, control, i: -1, t: stroke[0].t, v: stroke[0].v, preview: after(lane.points, initCall), moved: true, held: '', call: initCall };
      HX.arrange.dirty = true;
      capturePointer(lanesWrap, e); let offEsc = () => {};
      const mv = (ev) => {
        if (!A.drag) return;
        const pt = sampleAt(ev.clientX, ev.clientY, true);
        const prev = stroke[stroke.length - 1];
        if (Math.abs(pt.t - prev.t) < MIN_GAP) stroke[stroke.length - 1] = pt;
        else stroke.push(pt);
        addOrdered(pt);
        const call = callFor(ordered);
        Object.assign(A.drag, { t: pt.t, v: pt.v, preview: after(lane.points, call), call });
        HX.arrange.dirty = true;
      };
      const cancel = () => {
        lanesWrap.removeEventListener('pointermove', mv); lanesWrap.removeEventListener('pointerup', up); lanesWrap.removeEventListener('pointercancel', cancel); offEsc();
        A.drag = null; HX.arrange.dirty = true; A.refreshHeaders();
      };
      const up = () => {
        lanesWrap.removeEventListener('pointermove', mv); lanesWrap.removeEventListener('pointerup', up); lanesWrap.removeEventListener('pointercancel', cancel); offEsc();
        const d = A.drag; A.drag = null; HX.arrange.dirty = true;
        if (!d || !d.call) { A.refreshHeaders(); return; }
        const finalPts = stroke.length > 6 ? simplifyPoints(stroke, 0.015, info) : stroke;
        const finalCall = buildCall(finalPts);
        const nPts = finalCall.args.points.length;
        const lbl = nPts === 1
          ? 'Draw ' + info.name + ' automation point on ' + t.name + ' at ' + d.t.toFixed(2) + ' s'
          : 'Draw ' + nPts + ' ' + info.name + ' automation points on ' + t.name;
        A.write(t, control, finalCall, lbl, { freeRange: true });
      };
      lanesWrap.addEventListener('pointermove', mv); lanesWrap.addEventListener('pointerup', up); lanesWrap.addEventListener('pointercancel', cancel); offEsc = escCancels(cancel);
      return;
    }

    const i = nearest(t, control, x, y, { row: hit.row, X });

    /* 2. Existing breakpoint interaction (drag with snap / ⌘ bypass / ⇧ fine, or ⌥-click remove) */
    if (i >= 0) {
      A.sel = { trackId: t.id, control, i };
      if (e.altKey) { A.remove(t, control, i, { freeRange: true }); return; }
      const why = busRefusal(t.id, control);
      if (why) { HX.toast(why, 5200); A.refreshHeaders(); return; }
      const p0 = lane.points[i];
      const pos0 = toPos(info, p0.v);
      const startY = e.clientY;
      A.drag = { trackId: t.id, control, i, t: p0.t, v: p0.v, preview: lane.points, moved: false, held: '' };
      capturePointer(lanesWrap, e); let offEsc = () => {};
      const mv = (ev) => {
        if (!A.drag) return;
        if (Math.abs(ev.clientX - e.clientX) < 2 && Math.abs(ev.clientY - e.clientY) < 2 && !A.drag.moved) return;
        A.drag.moved = true;
        const bypassSnap = !!(ev.metaKey || ev.ctrlKey);
        const tt = snapSecFor(ev.clientX, bypassSnap);
        const rawPos = ev.shiftKey
          ? HX.clamp(pos0 + ((startY - ev.clientY) / hh) * 0.2, 0, 1)
          : HX.clamp(1 - (ev.clientY - rect.top - y0) / hh, 0, 1);
        const vv = fromPos(info, rawPos);
        const c = A.propose(t, control, i, tt, vv, { freeRange: true });
        Object.assign(A.drag, { t: c.t, v: c.v, preview: c.points, held: c.held, call: c.call });
        HX.arrange.dirty = true;
      };
      /* a cancelled pointer (the browser or the system took it mid-drag): the point stays where it was, nothing is
         written (it used to be written half-way, as if the button had been released there) */
      const cancel = () => {
        lanesWrap.removeEventListener('pointermove', mv); lanesWrap.removeEventListener('pointerup', up); lanesWrap.removeEventListener('pointercancel', cancel); offEsc();
        A.drag = null; HX.arrange.dirty = true; A.refreshHeaders();
      };
      const up = () => {
        lanesWrap.removeEventListener('pointermove', mv); lanesWrap.removeEventListener('pointerup', up); lanesWrap.removeEventListener('pointercancel', cancel); offEsc();
        const d = A.drag; A.drag = null; HX.arrange.dirty = true;
        if (!d || !d.moved || !d.call) { A.refreshHeaders(); return; }
        A.write(t, control, d.call, info.name + ' automation of ' + t.name + ': point to ' + fmt(info, d.v) + ' at ' + d.t.toFixed(2) + ' s', { freeRange: true });
      };
      lanesWrap.addEventListener('pointermove', mv); lanesWrap.addEventListener('pointerup', up); lanesWrap.addEventListener('pointercancel', cancel); offEsc = escCancels(cancel);
      return;
    }

    /* 3. Alt/Option-drag any segment between two breakpoints to bend curve tension (-1..+1) */
    if (e.altKey) {
      const seg = hitSegment(t, control, x, y, { row: hit.row, B, anyY: true });
      if (!seg) return;
      const why = busRefusal(t.id, control);
      if (why) { HX.toast(why, 5200); return; }
      const startY = e.clientY;
      const startTen = typeof seg.a.tension === 'number' ? seg.a.tension : 0;
      const dir = seg.b.v >= seg.a.v ? 1 : -1;
      const style = laneCurveStyle(lane, control);
      const midT = (seg.a.t + seg.b.t) / 2;
      A.drag = { trackId: t.id, control, mode: 'bend', segIdx: seg.segIdx, t: midT, tension: startTen, preview: lane.points, moved: false };
      capturePointer(lanesWrap, e); let offEsc = () => {};
      const mv = (ev) => {
        if (!A.drag) return;
        const dy = startY - ev.clientY;
        if (Math.abs(dy) < 2 && !A.drag.moved) return;
        A.drag.moved = true;
        const scale = ev.shiftKey ? 240 : 80;
        const nextTen = Math.round(HX.clamp(startTen + dir * (dy / scale), -1, 1) * 100) / 100;
        const aCopy = Object.assign({}, seg.a, { tension: nextTen, anchor: true });
        const bCopy = Object.assign({}, seg.b, { anchor: true });
        const sampled = sampleCurve([aCopy, bCopy], style);
        const call = {
          tool: 'automation_write',
          args: {
            track_id: t.id, control,
            points: sampled.map((p) => ({
              time: p.t, value: p.v,
              ...(typeof p.tension === 'number' ? { tension: p.tension } : {}),
              ...(p.anchor ? { anchor: true } : {}),
              ...(p.sampled ? { sampled: true } : {}),
            })),
            mode: 'replace-range', curve: 'linear', presampled: true,
            start: Math.round((seg.a.t - EDGE) * 1e6) / 1e6,
            end: Math.round((seg.b.t + EDGE) * 1e6) / 1e6,
            guard: false,
          },
        };
        A.drag.tension = nextTen;
        A.drag.preview = after(lane.points, call);
        HX.arrange.dirty = true;
      };
      const off = () => { lanesWrap.removeEventListener('pointermove', mv); lanesWrap.removeEventListener('pointerup', up); lanesWrap.removeEventListener('pointercancel', cancel); offEsc(); };
      /* a cancelled pointer or Escape: the curve keeps the bend it had */
      const cancel = () => { off(); A.drag = null; HX.arrange.dirty = true; A.refreshHeaders(); };
      const up = () => {
        off();
        const d = A.drag; A.drag = null; HX.arrange.dirty = true;
        if (d && d.moved) A.setSegmentTension(t, control, d.segIdx, d.tension);
        else A.refreshHeaders();
      };
      lanesWrap.addEventListener('pointermove', mv); lanesWrap.addEventListener('pointerup', up); lanesWrap.addEventListener('pointercancel', cancel); offEsc = escCancels(cancel);
      return;
    }

    /* 4. Time-Range Segment Drag when dragging vertically inside an active time selection */
    const clickSecRaw = HX.beatsToSec(Math.max(0, B(x)));
    const activeRS = A.rangeSel && A.rangeSel.trackId === t.id && A.rangeSel.control === control
      && clickSecRaw >= A.rangeSel.startSec && clickSecRaw <= A.rangeSel.endSec ? A.rangeSel : null;
    if (activeRS) {
      const whyRs = busRefusal(t.id, control);
      if (t.isMaster && whyRs) { HX.toast(whyRs, 5200); return; }
      const startY = e.clientY;
      const baseV = lineAt(lane, info, (activeRS.startSec + activeRS.endSec) / 2, control);
      const basePos = toPos(info, baseV != null ? baseV : 0);
      A.drag = { trackId: t.id, control, mode: 'range-drag', t: (activeRS.startSec + activeRS.endSec) / 2, v: baseV, delta: 0, preview: lane.points, moved: false };
      capturePointer(lanesWrap, e); let offEsc = () => {};
      const mv = (ev) => {
        if (!A.drag) return;
        const dy = startY - ev.clientY;
        if (Math.abs(dy) < 2 && !A.drag.moved) return;
        A.drag.moved = true;
        const sens = ev.shiftKey ? 0.2 : 1.0;
        const nextPos = HX.clamp(basePos + (dy / hh) * sens, 0, 1);
        const nextV = fromPos(info, nextPos);
        const delta = nextV - (typeof baseV === 'number' ? baseV : 0);
        const res = A.dragTimeRange(t, control, activeRS.startSec, activeRS.endSec, { delta, previewOnly: true });
        if (res) {
          A.drag.delta = delta;
          A.drag.v = res.vStart;
          A.drag.preview = res.points;
          A.drag.tooltip = fmt(info, res.vStart) + ' (Δ ' + (delta >= 0 ? '+' : '') + (isLevel(control) ? delta.toFixed(1) + ' dB' : delta.toFixed(2)) + ')';
          HX.arrange.dirty = true;
        }
      };
      const off = () => { lanesWrap.removeEventListener('pointermove', mv); lanesWrap.removeEventListener('pointerup', up); lanesWrap.removeEventListener('pointercancel', cancel); offEsc(); };
      /* a cancelled pointer or Escape: the selected stretch keeps its level, and the selection stays */
      const cancel = () => { off(); A.drag = null; HX.arrange.dirty = true; A.refreshHeaders(); };
      const up = () => {
        off();
        const d = A.drag; A.drag = null; HX.arrange.dirty = true;
        if (d && d.moved && Math.abs(d.delta) > 1e-6) {
          A.dragTimeRange(t, control, activeRS.startSec, activeRS.endSec, { delta: d.delta });
        } else {
          A.rangeSel = null;
          HX.locate(hit.beat);
          A.refreshHeaders();
        }
      };
      lanesWrap.addEventListener('pointermove', mv); lanesWrap.addEventListener('pointerup', up); lanesWrap.addEventListener('pointercancel', cancel); offEsc = escCancels(cancel);
      return;
    }

    /* 5. Click on curve to insert, vertical drag on segment to move segment, or horizontal drag for time selection */
    const curValAtClick = lineAt(lane, info, clickSecRaw, control);
    const curveY = curValAtClick != null ? (y0 + hh * (1 - toPos(info, curValAtClick))) : -999;
    const nearCurve = Math.abs(y - curveY) <= 8;
    const segUnder = nearCurve ? hitSegment(t, control, x, y, { row: hit.row, B }) : null;
    const startX = e.clientX, startY = e.clientY;
    const startSec = snapSecFor(e.clientX, !!(e.metaKey || e.ctrlKey));
    let gesture = null; /* 'select-range' | 'seg-drag' */
    capturePointer(lanesWrap, e); let offEsc = () => {};
    const mv = (ev) => {
      const dx = Math.abs(ev.clientX - startX), dy = Math.abs(ev.clientY - startY);
      if (!gesture) {
        if (dx < 4 && dy < 4) return;
        if (segUnder && dy > dx) {
          gesture = 'seg-drag';
          const bPos = toPos(info, curValAtClick != null ? curValAtClick : 0);
          A.drag = { trackId: t.id, control, mode: 'range-drag', t: (segUnder.a.t + segUnder.b.t) / 2, v: curValAtClick, basePos: bPos, delta: 0, preview: lane.points, moved: true };
        } else {
          gesture = 'select-range';
          A.drag = { trackId: t.id, control, mode: 'select-range', t: startSec, startSec, endSec: startSec, preview: null, moved: true };
        }
      }
      if (gesture === 'seg-drag' && A.drag) {
        const sens = ev.shiftKey ? 0.2 : 1.0;
        const nextPos = HX.clamp(A.drag.basePos + ((startY - ev.clientY) / hh) * sens, 0, 1);
        const nextV = fromPos(info, nextPos);
        const delta = nextV - (typeof curValAtClick === 'number' ? curValAtClick : 0);
        const res = A.dragTimeRange(t, control, segUnder.a.t, segUnder.b.t, { delta, previewOnly: true });
        if (res) {
          A.drag.delta = delta;
          A.drag.v = res.vStart;
          A.drag.preview = res.points;
          A.drag.tooltip = fmt(info, res.vStart);
          HX.arrange.dirty = true;
        }
      } else if (gesture === 'select-range' && A.drag) {
        const curS = snapSecFor(ev.clientX, !!(ev.metaKey || ev.ctrlKey));
        const loS = Math.min(startSec, curS), hiS = Math.max(startSec, curS);
        A.drag.startSec = loS; A.drag.endSec = hiS; A.drag.t = hiS;
        A.rangeSel = hiS - loS > 0.01 ? { trackId: t.id, control, startSec: loS, endSec: hiS } : null;
        HX.arrange.dirty = true;
      }
    };
    const rangeSel0 = A.rangeSel;
    const off = () => { lanesWrap.removeEventListener('pointermove', mv); lanesWrap.removeEventListener('pointerup', up); lanesWrap.removeEventListener('pointercancel', cancel); offEsc(); };
    /* a cancelled pointer or Escape: no point is added, no segment moves, and the time selection is what it was */
    const cancel = () => { off(); A.drag = null; if (gesture === 'select-range') A.rangeSel = rangeSel0; HX.arrange.dirty = true; A.refreshHeaders(); };
    const up = () => {
      off();
      const d = A.drag; A.drag = null; HX.arrange.dirty = true;
      if (gesture === 'seg-drag' && d && Math.abs(d.delta) > 1e-6) {
        const whySeg = busRefusal(t.id, control);
        if (t.isMaster && whySeg) { HX.toast(whySeg, 5200); A.refreshHeaders(); return; }
        A.dragTimeRange(t, control, segUnder.a.t, segUnder.b.t, { delta: d.delta });
        return;
      }
      if (gesture === 'select-range') { A.refreshHeaders(); return; }
      /* Plain click without drag */
      A.rangeSel = null;
      if (nearCurve && (A.mode || lane.points.length > 0)) {
        const whyClick = busRefusal(t.id, control);
        if (t.isMaster && whyClick) { HX.toast(whyClick, 5200); A.refreshHeaders(); return; }
        lastInserted = { at: Date.now(), trackId: t.id, control, sec: startSec };
        A.add(t, control, startSec, { freeRange: true });
      } else {
        A.sel = null;
        HX.locate(hit.beat);
        A.refreshHeaders();
      }
    };
    lanesWrap.addEventListener('pointermove', mv); lanesWrap.addEventListener('pointerup', up); lanesWrap.addEventListener('pointercancel', cancel); offEsc = escCancels(cancel);
  };

  A.dblclick = function (hit, e) {
    if (!hit) return false;
    if (hit.row.tempoLane) {
      if (!A.tempoEditable()) return false;
      const pts = normTempoPoints(A.tempo.points);
      const sec = HX.beatsToSec(Math.max(0, hit.beat));
      const tolSec = Math.max(0.15, 10 / Math.max(1, (S.ui && S.ui.zoom ? S.ui.zoom : 10) * 2));
      const hitIdx = pts.findIndex((p) => Math.abs(p.time - sec) <= tolSec);
      if (hitIdx > 0) {
        A.removeTempoPoint(hitIdx);
        return true;
      }
      if (e && e.shiftKey) {
        const segIdx = pts.findIndex((p, i) => i < pts.length - 1 && sec >= p.time && sec <= pts[i + 1].time);
        if (segIdx >= 0) { A.toggleTempoRamp(segIdx); return true; }
      }
      A.addTempoPoint(hit.beat, (S && S.session && S.session.tempo) || 120);
      return true;
    }
    if (!hit.row.autoLane) return false;
    const t = hit.row.t, control = hit.row.control;
    const lane = laneOf(t, control);
    const sec = HX.beatsToSec(Math.max(0, hit.beat));
    const whyDbl = t.isMaster ? busRefusal(t.id, control) : '';
    if (whyDbl) { HX.toast(whyDbl, 5200); return true; }
    /* Alt + double-click on a segment resets its curve tension to default (0) */
    if (e && e.altKey && lane && lane.points.length >= 2) {
      const an = anchors(control, lane.points);
      for (let k = 0; k < an.length - 1; k++) {
        if (sec >= lane.points[an[k]].t && sec <= lane.points[an[k + 1]].t) {
          A.setSegmentTension(t, control, k, 0);
          return true;
        }
      }
    }
    /* Double-click near an existing breakpoint deletes it (Ableton style), skipping a point just inserted on click 1 */
    if (lane && lane.points.length) {
      const an = anchors(control, lane.points);
      const tolSec = Math.max(0.08, 8 / Math.max(1, (S.ui && S.ui.zoom ? S.ui.zoom : 10) * 2));
      const justInserted = (Date.now() - lastInserted.at) < 450
        && lastInserted.trackId === t.id && lastInserted.control === control
        && Math.abs(lastInserted.sec - sec) <= tolSec;
      if (justInserted) return true;
      const hitIdx = an.find((idx) => Math.abs(lane.points[idx].t - sec) <= tolSec);
      if (hitIdx != null) {
        A.remove(t, control, hitIdx, { freeRange: true });
        return true;
      }
    }
    A.add(t, control, sec, { freeRange: true });
    return true;
  };

  /* ── the gestures: each one engine call ── */
  /* moving point i to (tt, vv): full-range in Arrangement Automation Mode / interactive edits, guardrail-clamped otherwise */
  A.propose = function (t, control, i, tt, vv, opts) {
    const lane = laneOf(t, control), pts = lane.points, level = isLevel(control);
    const info = infoOf(t, control) || { control };
    const free = isUnrestricted(opts);
    const orig = level && !free ? A.originalOf(t, control) : null;
    const an = anchors(control, pts), k = an.indexOf(i);
    const a = k > 0 ? pts[an[k - 1]] : null, b = k >= 0 && k + 1 < an.length ? pts[an[k + 1]] : null;
    let held = '';
    let nt = HX.clamp(tt, a ? a.t + MIN_GAP : 0, b ? b.t - MIN_GAP : Infinity);
    const [vLo, vHi] = valueBounds(info);
    let nv = free ? HX.clamp(vv, vLo, vHi) : vv;
    const p0 = pts[i];
    if (level && !free && (!a || !b)) { if (nv !== p0.v) held = 'the first and last points stay on the line'; nv = p0.v; }
    if (level && !free && a && b) {
      const ok = allowed(control, a, b, nt, orig);
      if (!ok) { nt = p0.t; nv = p0.v; held = 'held by the rules'; }
      else if (nv < ok[0] || nv > ok[1]) { nv = Math.round(HX.clamp(nv, ok[0], ok[1]) * 10) / 10; if (nv < ok[0]) nv += 0.1; if (nv > ok[1]) nv -= 0.1; held = 'at most ' + cap(control) + ' dB from the original line, under ' + MAX_SLOPE + ' dB/s'; }
    }
    if (level && !free && (!a || !b)) {
      const n = a || b;
      if (n && problem(control, a ? [n, { t: nt, v: nv }] : [{ t: nt, v: nv }, n], orig)) { nt = p0.t; held = 'held by the rules'; }
    }
    if (Math.abs(nt - p0.t) < 1e-6 && Math.abs((nv == null ? -999 : nv) - (p0.v == null ? -999 : p0.v)) < 1e-9) return { t: nt, v: nv, points: pts, call: null, held };
    let call;
    nt = Math.round(nt * 1e4) / 1e4;
    const P = (q) => {
      const o = { time: q.t, value: q.v };
      if (typeof q.tension === 'number') o.tension = q.tension;
      if (free) o.anchor = true;
      return o;
    };
    const edge = (x, dir) => Math.round((x + dir * EDGE) * 1e6) / 1e6;
    const style = laneCurveStyle(lane, control);
    if (level || style === 'scurve' || style === 'step') {
      const movedPt = { t: nt, v: nv };
      if (typeof p0.tension === 'number') movedPt.tension = p0.tension;
      const list = [a, movedPt, b].filter(Boolean);
      const lo = Math.min(list[0].t, p0.t), hi = Math.max(list[list.length - 1].t, p0.t);
      if (!a && !free) list.unshift({ t: lo, v: nv });
      if (!b && !free) list.push({ t: hi, v: nv });
      const uniq = list.filter((q, j) => j === 0 || q.t - list[j - 1].t > 1e-6);
      const curveArg = style === 'scurve' ? 's_curve' : style;
      call = { tool: 'automation_write', args: { track_id: t.id, control, points: uniq.map(P), mode: 'replace-range', curve: curveArg, start: edge(Math.min(uniq[0].t, lo), -1), end: edge(Math.max(uniq[uniq.length - 1].t, hi), 1), guard: false } };
    } else {
      const lo = Math.min(nt, p0.t) - EPS, hi = Math.max(nt, p0.t) + EPS;
      call = { tool: 'automation_write', args: { track_id: t.id, control, points: [P({ t: nt, v: nv, tension: p0.tension })], mode: 'replace-range', curve: 'linear', start: lo, end: hi, guard: false } };
    }
    return { t: nt, v: nv, points: after(pts, call), call, held };
  };

  A.add = function (t, control, tt, opts) {
    const info = infoOf(t, control), lane = laneOf(t, control);
    if (!info || !lane) return null;
    if (lane.points.some((p) => Math.abs(p.t - tt) < MIN_GAP)) { HX.toast('There is a point there already'); return null; }
    let v = lineAt(lane, info, tt, control);
    if (v == null) { HX.toast('Not added: the control’s value is not known'); return null; }
    if (kindOf(control) === 'mute') v = v >= 0.5 ? 1 : 0;
    const at = Math.round(tt * 1e6) / 1e6;
    const pt = { time: at, value: v };
    if (isUnrestricted(opts)) pt.anchor = true;
    return A.write(t, control, { tool: 'automation_write', args: { track_id: t.id, control, points: [pt], mode: 'replace-range', curve: 'linear', start: at, end: at, guard: false } },
      'Add a ' + info.name + ' automation point to ' + t.name + ' at ' + at.toFixed(2) + ' s', opts);
  };

  A.remove = function (t, control, i, opts) {
    const info = infoOf(t, control), lane = laneOf(t, control);
    if (!info || !lane || !lane.points[i]) return null;
    const free = isUnrestricted(opts);
    const pts = lane.points, an = anchors(control, pts), k = an.indexOf(i);
    const p = pts[i], label = 'Remove a ' + info.name + ' automation point of ' + t.name;
    if (k < 0) { HX.toast('Not removed: pick a point where the line turns or is flat (the points inside an S-curve go with it)', 4200); return null; }
    if (isLevel(control)) {
      const a = k > 0 ? pts[an[k - 1]] : null, b = k + 1 < an.length ? pts[an[k + 1]] : null;
      const style = laneCurveStyle(lane, control);
      if (a && b) {
        if (!free) {
          const why = problem(control, [a, b], A.originalOf(t, control));
          if (why) { HX.toast('Not removed: without this point ' + why + ' (smooth-automation rules)', 4200); return null; }
        }
        return A.write(t, control, { tool: 'automation_write', args: { track_id: t.id, control, points: [{ time: a.t, value: a.v }, { time: b.t, value: b.v }], mode: 'replace-range', curve: style === 'scurve' ? 's_curve' : style, start: Math.round((a.t - EDGE) * 1e6) / 1e6, end: Math.round((b.t + EDGE) * 1e6) / 1e6, guard: false } }, label, opts);
      }
      const n = a || b;
      if (!free && n && Math.abs((n.v == null ? -999 : n.v) - (p.v == null ? -999 : p.v)) > ON_LINE) { HX.toast('Not removed: this point leads into a move; remove the move’s middle point first', 4200); return null; }
      const lo = a ? a.t + EPS : p.t - EPS, hi = b ? b.t - EPS : p.t + EPS;
      return A.write(t, control, { tool: 'automation_clear', args: { track_id: t.id, control, start: Math.min(lo, p.t - EPS), end: Math.max(hi, p.t + EPS) } }, label, opts);
    }
    return A.write(t, control, { tool: 'automation_clear', args: { track_id: t.id, control, start: p.t - EPS, end: p.t + EPS } }, label, opts);
  };

  /* one gesture -> one op on the shared op path (store.js): one history entry, one engine undo step */
  A.write = function (t, control, call, label, opts) {
    const lane = laneOf(t, control);
    const free = isUnrestricted(opts);
    let why = call.tool === 'automation_write' ? busRefusal(t.id, control) : '';
    const pts = after(lane.points, call);
    const nextState = call.tool === 'automation_write' && call.args.state !== 'keep' ? (call.args.state || 'play') : lane.state;
    if (!why && !free && call.tool === 'automation_write' && isLevel(control)) {
      const orig = A.originalOf(t, control), info = infoOf(t, control);
      why = call.args.points && call.args.points.length > 1 ? problem(control, call.args.points.map((p) => ({ t: p.time, v: p.value })), orig) : '';
      if (!why && !plays(lane) && PLAYING.includes(nextState)) why = playProblem(control, pts, info && info.current, orig);
      if (why) why = 'Not written: ' + why + ' (smooth-automation rules)';
    }
    if (why) { HX.toast(why, 5200); A.sel = null; A.refreshHeaders(); return Promise.resolve(null); }
    const before = { points: lane.points.map((p) => Object.assign({}, p)), state: lane.state };
    const afterV = { points: pts, state: nextState, call };
    if (lane.overridden) { lane.overridden = false; syncReenableBtn(); }
    const info = infoOf(t, control);
    if (info) info.points = pts.length;
    A.sel = null;
    return HX.commit(label, [{ trackId: t.id, param: 'autoPoints', key: control, before, after: afterV }]);
  };

  A.setState = function (t, control, state, opts) {
    const lane = laneOf(t, control); if (!lane) return null;
    const info = infoOf(t, control);
    const free = isUnrestricted(opts);
    if (!free && PLAYING.includes(state) && !PLAYING.includes(lane.state)) {
      const why = (lane.points.length ? busRefusal(t.id, control) : '') || playProblem(control, lane.points, info && info.current, A.originalOf(t, control));
      if (why) { HX.toast(why.indexOf('not written') === 0 ? why : 'Not switched to ' + modeWord(state) + ': ' + why + ' (smooth-automation rules)', 5200); A.refreshHeaders(); return null; }
    }
    if (PLAYING.includes(state)) { lane.overridden = false; syncReenableBtn(); }
    return HX.commit('Set the ' + info.name + ' automation of ' + t.name + ' to ' + modeWord(state),
      [{ trackId: t.id, param: 'autoState', key: control, before: lane.state || 'manual', after: state }]);
  };

  /* the keyboard, on a focused lane header */
  function keys(e, t, control) {
    if (e.target !== e.currentTarget || HX.modalOpen()) return;
    const lane = laneOf(t, control), info = infoOf(t, control); if (!lane || !info) return;
    const an = anchors(control, lane.points);
    const cur = A.sel && A.sel.trackId === t.id && A.sel.control === control ? an.indexOf(A.sel.i) : -1;
    const done = () => { e.preventDefault(); e.stopPropagation(); };
    if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
      done();
      if (!an.length) return HX.toast('No points yet: A adds one at the playhead');
      let k = cur;
      if (k < 0) { const now = HX.beatsToSec(HX.pos()); k = e.key === 'ArrowRight' ? an.findIndex((j) => lane.points[j].t >= now - 1e-6) : an.length - 1 - [...an].reverse().findIndex((j) => lane.points[j].t <= now + 1e-6); if (k < 0 || k >= an.length) k = e.key === 'ArrowRight' ? an.length - 1 : 0; }
      else k = HX.clamp(k + (e.key === 'ArrowRight' ? 1 : -1), 0, an.length - 1);
      A.sel = { trackId: t.id, control, i: an[k] };
      HX.locate(HX.secToBeats(lane.points[an[k]].t));
      A.refreshHeaders();
    } else if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
      done();
      if (cur < 0) return HX.toast('Pick a point first: ← or →');
      const p = lane.points[A.sel.i], d = step(info, e.shiftKey) * (e.key === 'ArrowUp' ? 1 : -1);
      const c = A.propose(t, control, A.sel.i, p.t, (p.v == null ? -60 : p.v) + d, { freeRange: true });
      if (!c.call) return HX.toast(c.held ? 'Not moved: ' + c.held : 'Not moved');
      const i = A.sel.i;
      A.write(t, control, c.call, info.name + ' automation of ' + t.name + ': point to ' + fmt(info, c.v), { freeRange: true }).then(() => {
        const l2 = laneOf(t, control), an2 = l2 ? anchors(control, l2.points) : [];
        const j = an2.reduce((best, q) => (best < 0 || Math.abs(l2.points[q].t - c.t) < Math.abs(l2.points[best].t - c.t) ? q : best), -1);
        if (j >= 0) { A.sel = { trackId: t.id, control, i: j }; A.refreshHeaders(); }
        else if (i >= 0) A.refreshHeaders();
      });
    } else if (e.key === 'a' || e.key === 'A' || e.key === '+' || e.key === '=' || e.key === 'Insert') {
      if (e.metaKey || e.ctrlKey) return;
      done(); A.add(t, control, HX.beatsToSec(HX.pos()), { freeRange: true });
    } else if (e.key === 'Delete' || e.key === 'Backspace') {
      done();
      if (cur < 0) return HX.toast('Pick a point first: ← or →');
      A.remove(t, control, A.sel.i, { freeRange: true });
    } else if (e.key === 'p' || e.key === 'P') {
      if (e.metaKey || e.ctrlKey) return;
      done(); A.setState(t, control, lane.state && lane.state !== 'manual' ? 'manual' : 'play', { freeRange: true });
    } else if ((e.metaKey || e.ctrlKey) && (e.key === 'c' || e.key === 'C')) {
      done(); A.copyRange(t, control);
    } else if ((e.metaKey || e.ctrlKey) && (e.key === 'v' || e.key === 'V')) {
      done(); A.pasteRange(t, control);
    } else if ((e.metaKey || e.ctrlKey) && (e.key === 'd' || e.key === 'D')) {
      done(); A.duplicateRange(t, control);
    }
  }
  A.keys = keys;

  /* ── event listeners: param touch (auto-focus + arm recording + override detection) & transport stop ── */
  function readOpValue(t, control, op) {
    if (op && typeof op.after === 'number') return op.after;
    if (op && typeof op.value === 'number') return op.value;
    if (!t) return null;
    if (control === 'gain') return typeof t.faderDb === 'number' ? t.faderDb : 0;
    if (control === 'pan_azimuth') return typeof t.pan === 'number' ? t.pan : 0;
    if (control === 'mute') return t.mute ? 1 : 0;
    if (control.startsWith('send:')) {
      const key = control.slice(5);
      const snd = (t.sends || []).find((s) => String(s.id || s.key || s.name) === key);
      return snd && typeof snd.db === 'number' ? snd.db : null;
    }
    if (control.startsWith('plugin:')) {
      const parts = control.split(':');
      const di = Number(parts[1]), pi = Number(parts[2]);
      const dev = (t.devices || [])[di];
      const par = dev && (dev.params || [])[pi];
      return par && typeof par.v === 'number' ? par.v : null;
    }
    return null;
  }

  function handleTouchedParam(op) {
    if (!op || !op.trackId) return;
    const control = controlFromOp(op);
    if (!control) return;
    const t = HX.track && HX.track(op.trackId);
    if (!t || t.isMaster) return;

    /* 1. Auto-focus last touched parameter when Arrangement Automation Mode is active */
    if (A.mode) A.focusParam(t.id, control, op);

    const lane = laneOf(t, control);
    const rolling = !!(HX.T && (HX.T.playing || HX.T.rec));
    const val = readOpValue(t, control, op);

    /* 2. Automation Arm live recording while playing/recording */
    if (A.isArmed() && rolling && val != null) {
      A.recordPoint(t.id, control, val, typeof HX.pos === 'function' ? HX.pos() : 0);
      return;
    }

    /* 3. Overridden automation detection when manually editing an automated lane without Automation Arm */
    if (!A.isArmed() && lane && lane.points && lane.points.length > 0 && PLAYING.includes(lane.state)) {
      markOverridden(t.id, control, true);
    }
  }

  HX.on('param', handleTouchedParam);
  HX.on('live', (ev) => {
    if (ev && ev.trackId && (ev.param || ev.control)) handleTouchedParam(ev);
  });

  /* Transport stopped: flush Automation Arm recordings & reload engine recording lanes */
  let rolling = false;
  HX.on('transport', () => {
    const now = !!(HX.T && HX.T.playing);
    const stopped = rolling && !now;
    rolling = now;
    if (!stopped) return;
    if (Object.keys(A._recBuffer).length > 0) {
      A.flushRecorded();
    }
    if (!HX.mcp.connected) return;
    setTimeout(async () => {
      for (const id in A.data) {
        const d = A.data[id];
        for (const c in d.lanes) {
          const lane = d.lanes[c];
          if (!['touch', 'latch', 'write'].includes(lane.state)) continue;
          const had = lane.points.length;
          try { await A.loadLane(id, c); } catch (e) { continue; }
          const l2 = d.lanes[c];
          if (l2 && l2.points.length > had) l2.recorded = l2.points.length - had;
        }
      }
      A.refreshHeaders();
    }, 400);
  });

  /* the headers again, keeping the focus where it was (arrange.js puts it back by data-hk) */
  A.refreshHeaders = () => { HX.renderArrangeHeaders && HX.renderArrangeHeaders(); HX.arrange.dirty = true; };

  /* ── the ops (store.js's op path; regions.js's engine undo) ── */
  const H = (HX.opHandlers = HX.opHandlers || {});
  H.autoPoints = {
    undo: (op, v) => (v && v.call && v.call.tool === 'automation_clear' ? 'clear automation' : 'write automation'),
    tracks: () => [],
    get: (op) => { const t = HX.track(op.trackId), l = t && laneOf(t, op.key); return l && { points: l.points.map((p) => Object.assign({}, p)), state: l.state }; },
    apply(op, v) {
      const t = HX.track(op.trackId), l = t && laneOf(t, op.key); if (!l || !v) return;
      l.points = v.points.map((p) => Object.assign({}, p)); if (v.state) l.state = v.state;
      const info = infoOf(t, op.key); if (info) info.points = l.points.length;
      HX.arrange.dirty = true;
    },
    call: (op, v) => {
      if (!v || !v.call) return null;
      if (v.call.tool !== 'automation_write' || !v.call.args) return v.call;
      const a = Object.assign({}, v.call.args);
      delete a.presampled;
      if (Array.isArray(a.points)) {
        a.points = a.points.map((p) => ({ time: p.time, value: p.value }));
      }
      return { tool: v.call.tool, args: a };
    },
    done: (op) => A.loadLane(op.trackId, op.key).then(A.refreshHeaders).catch(() => {}),
  };
  /* the first tempo is what the view's time axis is measured in: the transport keeps the audio and the playhead in place */
  const firstTempo = (bpm) => { if (HX.tempo && typeof HX.tempo.applyLocalBpm === 'function') HX.tempo.applyLocalBpm(bpm); else S.session.tempo = bpm; };
  H.tempoPoints = {
    undo: 'set tempo map',
    tracks: () => [],
    get: () => normTempoPoints(A.tempo.points),
    apply(op, v) {
      const next = normTempoPoints(v);
      A.tempo.points = next;
      A.tempo.loaded = true;
      if (S && S.session && next.length) { firstTempo(next[0].bpm); S.session._userSetTempo = true; }   // drawn by hand: a dropped file never replaces it
      if (HX.arrange) HX.arrange.dirty = true;
      A.refreshHeaders();
    },
    call: (op, v) => {
      if (HX.mcp && HX.mcp.connected && Array.isArray(HX.mcp.tools) && HX.mcp.tools.length && !HX.mcp.tools.includes('tempo_set_points')) {
        return null;
      }
      return {
        tool: 'tempo_set_points',
        args: { mode: 'replace-all', points: toEngineTempoPoints(v) },
      };
    },
    done: (op, v) => {
      if (S && S.session && v && v.length) firstTempo(normTempoPoints(v)[0].bpm);   // an engine undo or redo does not come through apply
      if (!(HX.mcp && HX.mcp.connected)) return Promise.resolve();
      return A.loadTempo().catch(() => {}).then(() => (HX.tempo && HX.tempo.settle ? HX.tempo.settle() : null)).catch(() => {});
    },
  };
  H.autoState = {
    get: (op) => { const t = HX.track(op.trackId), l = t && laneOf(t, op.key); return l && l.state; },
    apply(op, v) {
      const t = HX.track(op.trackId), l = t && laneOf(t, op.key); if (!l) return;
      l.state = v;
      if (PLAYING.includes(v)) l.overridden = false;
      HX.setAuto && HX.setAuto(op.trackId, { [op.key]: v });
      syncReenableBtn();
      A.refreshHeaders();
    },
    call: (op, v) => ({ tool: 'automation_set_state', args: { track_id: op.trackId, control: op.key, state: v } }),
  };

  /* a state switched outside the lane (a held fader's "Switch the automation off", store.js): mark overridden if points exist */
  A.stateChanged = function (trackId, control, state) {
    const d = A.data[trackId]; if (!d) return;
    const c = d.controls.find((x) => x.control === control); if (c) c.state = state;
    if (d.lanes[control]) {
      const lane = d.lanes[control];
      const wasPlaying = PLAYING.includes(lane.state);
      lane.state = state;
      if (state === 'manual' && wasPlaying && lane.points && lane.points.length > 0) {
        lane.overridden = true;
      } else if (PLAYING.includes(state)) {
        lane.overridden = false;
      }
    }
    syncReenableBtn();
    A.refreshHeaders();
  };

  /* ── reading from the engine ── */
  A.load = async function (trackId) {
    const t = HX.track(trackId); if (!t) return;
    if (!HX.mcp.connected) { if (!A.data[trackId]) A.data[trackId] = mockData(t); return; }
    const r = await HX.mcp.call('automation_list', { track_id: trackId }, { quiet: true });
    const old = A.data[trackId];
    let carries = null;
    if (r && (r.isBus || r.isMaster || r.busOfGroup) && HX.api && HX.api.inApp) {
      try { carries = await HX.api.post('/api/daw/carries', { track_id: String(trackId) }); } catch (e) { carries = null; }
    }
    const st = {}; (r.controls || []).forEach((c) => { if (!String(c.control).startsWith('plugin:')) st[c.control] = c.state || 'manual'; });
    HX.setAuto(trackId, st);
    A.data[trackId] = { facts: r, carries, controls: (r.controls || []).map((c) => Object.assign({}, c)), lanes: old ? old.lanes : {}, originals: old ? old.originals || {} : {} };
  };
  A.loadLane = async function (trackId, control) {
    if (!A.data[trackId]) await A.load(trackId);
    const d = A.data[trackId]; if (!d) return;
    if (!HX.mcp.connected) { if (!d.lanes[control]) d.lanes[control] = { points: [], state: 'manual', curveStyle: defaultCurveStyle(control), overridden: false }; return; }
    const r = await HX.mcp.call('automation_get', { track_id: trackId, control }, { quiet: true });
    const prev = d.lanes[control];
    d.lanes[control] = {
      points: (r.pointList || []).filter((p) => typeof p.time === 'number').map((p) => ({ t: p.time, v: p.value })),
      state: r.state || 'manual',
      curveStyle: prev && prev.curveStyle ? prev.curveStyle : defaultCurveStyle(control),
      overridden: !!(prev && prev.overridden && (r.state || 'manual') === 'manual'),
    };
    const c = d.controls.find((x) => x.control === control); if (c) { c.points = d.lanes[control].points.length; c.state = d.lanes[control].state; }
    if (!String(control).startsWith('plugin:')) HX.setAuto(trackId, { [control]: d.lanes[control].state });
    if (isLevel(control) && HX.api && HX.api.inApp) {
      d.originals = d.originals || {};
      try {
        const o = await HX.api.post('/api/daw/original', { track_id: String(trackId), control });
        d.originals[control] = o && Array.isArray(o.points) ? { points: o.points.map((q) => ({ t: q[0], v: q[1] })), kept: o.kept === true } : o && typeof o.value === 'number' ? { points: [], value: o.value, kept: o.kept === true } : null;
      } catch (e) { delete d.originals[control]; }
    }
    HX.arrange.dirty = true;
  };
  A.reloadShown = async function () {
    for (const t of HX.allTracks()) for (const c of shownOf(t)) { try { await A.loadLane(t.id, c); } catch (e) { HX.log('err', 'automation_get · ' + e.message); } }
    if (A.tempo.shown) await A.loadTempo().catch(() => {});
    A.refreshHeaders();
  };
  A.loadTempo = async function () {
    if (!HX.mcp.connected) { A.tempo.points = [{ time: 0, bar: 1, bpm: S.session.tempo, bpmEnd: S.session.tempo, ramped: false }]; A.tempo.loaded = true; A.refreshHeaders(); return; }
    const r = await HX.mcp.call('tempo_get_map', {}, { quiet: true });
    if (HX.grid) HX.grid.set(r);
    A.tempo.points = (r.tempos || []).map((p) => ({ time: p.time, bar: p.bbt ? p.bbt.bar : null, bpm: p.bpm, bpmEnd: typeof p.bpmEnd === 'number' ? p.bpmEnd : p.bpm, ramped: !!p.ramped }));
    A.tempo.loaded = true;
    A.refreshHeaders();
  };

  /* the mock: the first vocal track's fader with one gentle ride (two S-curves, -2.5 dB for a line) */
  function mockData(t) {
    const ride = t.role === 'vocal' ? sCurve([{ t: 20, v: 0 }, { t: 21.2, v: -2.5 }, { t: 26, v: -2.5 }, { t: 27.2, v: 0 }]) : [];
    const controls = [
      { control: 'gain', name: 'Fader', unit: 'dB', current: t.faderDb || 0, points: ride.length, state: ride.length ? 'play' : 'manual' },
      { control: 'trim', name: 'Trim', unit: 'dB', min: -20, max: 20, current: 0, points: 0, state: 'manual' },
      { control: 'pan_azimuth', name: 'Pan', unit: 'pan', min: -1, max: 1, current: t.pan || 0, points: 0, state: 'manual' },
      { control: 'mute', name: 'Mute', unit: 'toggle', min: 0, max: 1, current: 0, points: 0, state: 'manual' },
    ];
    const lanes = {
      gain: { points: ride, state: ride.length ? 'play' : 'manual', curveStyle: 'scurve', overridden: false },
      trim: { points: [], state: 'manual', curveStyle: 'scurve', overridden: false },
      pan_azimuth: { points: [], state: 'manual', curveStyle: 'linear', overridden: false },
      mute: { points: [], state: 'manual', curveStyle: 'step', overridden: false },
    };
    /* Include track devices/plugins as automatable controls in mock/offline mode too */
    (t.devices || []).forEach((dev, di) => {
      (dev.params || []).forEach((par, pi) => {
        const key = 'plugin:' + (dev.real ? dev.index : di) + ':' + (typeof par.realIndex === 'number' ? par.realIndex : typeof par.index === 'number' ? par.index : pi);
        controls.push({
          control: key,
          name: (dev.name || 'Device') + ' · ' + (par.n || par.name || ('Param ' + pi)),
          unit: par.unit || '',
          min: typeof par.min === 'number' ? par.min : 0,
          max: typeof par.max === 'number' ? par.max : 1,
          current: typeof par.v === 'number' ? par.v : 0.5,
          points: 0,
          state: 'manual',
        });
        lanes[key] = { points: [], state: 'manual', curveStyle: 'linear', overridden: false };
      });
    });
    return { facts: { trackId: t.id, trackName: t.name, isBus: false }, controls, lanes };
  }

  /* ── Wire toolbar buttons (#btnReenableAuto, #btnAutoArm) & canvas contextmenu in browser DOM ── */
  let domWired = false;
  function wireDom() {
    if (domWired || typeof document === 'undefined' || !document.addEventListener) return;
    domWired = true;
    /* Capture contextmenu over .arr-lanes when cursor sits on an automation lane */
    document.addEventListener('contextmenu', (e) => {
      const wrap = e.target && e.target.closest ? e.target.closest('.arr-lanes') : null;
      if (!wrap || !A._lastRows.length) return;
      const rect = wrap.getBoundingClientRect();
      const x = e.clientX - rect.left, y = e.clientY - rect.top;
      const hitRow = A._lastRows.find((r) => {
        if (y < r.y || y >= r.y + r.hgt) return false;
        const trk = HX.track && HX.track(r.trackId);
        return !!(trk && shownOf(trk).includes(r.control));
      });
      if (!hitRow) return;
      const t = HX.track && HX.track(hitRow.trackId);
      if (!t) return;
      e.preventDefault();
      e.stopPropagation();
      const zoom = (S && S.ui && S.ui.zoom) || 10;
      const scrollX = (S && S.ui && S.ui.scrollX) || 0;
      const B = (px) => px / zoom + scrollX;
      const X = (beat) => (beat - scrollX) * zoom;
      const sec = HX.beatsToSec(Math.max(0, B(x)));
      const ptIdx = nearest(t, hitRow.control, x, y, { row: hitRow.row, X });
      const seg = ptIdx < 0 ? hitSegment(t, hitRow.control, x, y, { row: hitRow.row, B }) : null;
      A.contextMenu(e.clientX, e.clientY, { track: t, control: hitRow.control, sec, pointIdx: ptIdx, seg });
    }, true);
    /* Wire #btnReenableAuto click to HX.auto.reenableAll() */
    document.addEventListener('click', (e) => {
      const btn = e.target && e.target.closest ? e.target.closest('#btnReenableAuto') : null;
      if (!btn) return;
      e.stopImmediatePropagation();
      A.reenableAll();
    }, true);
    /* Wire #btnLockEnv click to HX.auto.toggleLocked() */
    document.addEventListener('click', (e) => {
      const btn = e.target && e.target.closest ? e.target.closest('#btnLockEnv') : null;
      if (!btn) return;
      e.stopImmediatePropagation();
      A.toggleLocked();
    }, true);
    /* Mirror HX.toggleAutoArm into S.ui.autoArm */
    document.addEventListener('click', (e) => {
      const btn = e.target && e.target.closest ? e.target.closest('#btnAutoArm') : null;
      if (!btn) return;
      setTimeout(() => { if (S && S.ui) S.ui.autoArm = !!HX.autoArm; }, 0);
    }, false);
  }
  wireDom();

  /* ── Master fade-out detection, conflict warning, view & lift helpers ── */
  const MASTER_SILENCE_DB = -40;
  const MASTER_GAIN_CONTROLS = ['gain', 'fader', 'volume'];
  let masterLoadP = {};
  let masterLoadAttempted = {};
  let lastMasterWarn = { key: '', at: 0 };

  const getMasterTrack = () => (S && S.session && S.session.master)
    || (HX.allTracks && HX.allTracks().find((t) => t && t.isMaster))
    || null;
  const isSilentVal = (v) => v === null
    || (typeof v === 'number' && !Number.isNaN(v) && v <= MASTER_SILENCE_DB)
    || (typeof v === 'string' && /^-?\s*(inf|∞)/i.test(v));
  const numVal = (v) => (typeof v === 'number' && !Number.isNaN(v) ? v : null);
  const normPoint = (p) => {
    if (!p || typeof p !== 'object') return null;
    const t = typeof p.t === 'number' ? p.t : (typeof p.time === 'number' ? p.time : NaN);
    const v = p.v !== undefined ? p.v : p.value;
    if (!Number.isFinite(t)) return null;
    return { t, v, tension: p.tension, sampled: !!p.sampled };
  };
  const secToViewBeat = (sec) => {
    if (typeof HX.secToBeats === 'function') return HX.secToBeats(sec);
    const bpm = (S && S.session && S.session.tempo) || 120;
    return (sec * bpm) / 60;
  };
  const beatToBarNum = (beat, sec) => {
    if (HX.grid && typeof HX.grid.get === 'function') {
      try {
        const tm = HX.grid.get();
        if (tm && typeof tm.secToBeat === 'function' && typeof tm.beatToBar === 'function') {
          const mb = typeof sec === 'number' ? tm.secToBeat(sec) : (HX.grid.music ? HX.grid.music(beat) : beat);
          return Math.max(1, Math.floor(tm.beatToBar(Math.max(0, mb) + 1e-3)));
        }
      } catch (e) {}
    }
    const meter = (S && S.session && S.session.meter) || [4, 4];
    const barQ = (meter[0] || 4) * (4 / (meter[1] || 4));
    return Math.max(1, Math.floor((Math.max(0, beat) + 1e-3) / (barQ || 4)) + 1);
  };
  const formatFadeDb = (v) => (v == null || v <= -120 ? '-∞' : typeof HX.fmtDb === 'function' ? HX.fmtDb(v, true) : (Math.round(v * 10) / 10).toFixed(1)) + ' dB';

  function hasMasterGainLoaded(master) {
    const d = master && A.data[master.id];
    if (!d || !d.lanes) return false;
    return MASTER_GAIN_CONTROLS.some((c) => !!d.lanes[c]);
  }

  A.loadTrack = async function (trackId) {
    const t = HX.track && HX.track(trackId);
    if (!t) return null;
    if (!A.data[trackId]) await A.load(trackId);
    const d = A.data[trackId];
    if (!d) return null;
    if (HX.mcp && HX.mcp.connected && available()) {
      const existing = (d.controls || []).find((c) => MASTER_GAIN_CONTROLS.includes(c.control));
      const ctl = existing ? existing.control : 'gain';
      if (!d.lanes[ctl]) {
        try { await A.loadLane(trackId, ctl); } catch (e) { HX.log && HX.log('err', 'automation_get · ' + e.message); }
      }
    }
    return A.data[trackId] || null;
  };

  function triggerMasterLazyLoad(master) {
    if (!master || !master.id || !HX.mcp || !HX.mcp.connected || !available()) return null;
    if (HX.mcp.tools && !HX.mcp.tools.includes('automation_get')) return null;
    if (masterLoadP[master.id]) return masterLoadP[master.id];
    if (masterLoadAttempted[master.id]) return null;
    masterLoadAttempted[master.id] = true;
    const p = A.loadTrack(master.id)
      .catch(() => null)
      .finally(() => { if (masterLoadP[master.id] === p) delete masterLoadP[master.id]; });
    masterLoadP[master.id] = p;
    return p;
  }

  function busFadeCandidateTracks(targetTrackId) {
    const master = getMasterTrack();
    const out = [];
    if (master && master.id) out.push(master);
    const all = (HX.allTracks && HX.allTracks()) || [];
    const targetTrk = targetTrackId && HX.track ? HX.track(targetTrackId) : null;
    const targetGrp = targetTrk && HX.groups && HX.groups.ofMember ? HX.groups.ofMember(targetTrk) : null;
    for (const t of all) {
      if (!t || !t.id || t.isMaster) continue;
      const isBus = !!(t.isReturn || t.isBus || t.isGroup || t.kind === 'bus' || t.kind === 'group');
      if (!isBus) continue;
      if (targetTrackId) {
        if (t.id === targetTrackId) { out.push(t); continue; }
        if ((t.isGroup || t.kind === 'group') && targetGrp && targetGrp.busId === t.id) { out.push(t); continue; }
        continue;
      }
      out.push(t);
    }
    return out;
  }

  function findFadeoutOnTrack(trk) {
    if (!trk || !trk.id) return null;
    const d = A.data[trk.id];
    if (!d || !d.lanes) return null;
    for (const ctl of MASTER_GAIN_CONTROLS) {
      const lane = d.lanes[ctl];
      if (!plays(lane) || !Array.isArray(lane.points) || lane.points.length < 2) continue;
      const pts = lane.points.map(normPoint).filter(Boolean).sort((a, b) => a.t - b.t);
      if (pts.length < 2) continue;
      if (!isSilentVal(pts[pts.length - 1].v)) continue;
      let silentIdx = pts.length - 1;
      while (silentIdx > 0 && isSilentVal(pts[silentIdx - 1].v)) silentIdx--;
      if (silentIdx === 0) continue;
      let hasAudibleBefore = false;
      for (let k = 0; k < silentIdx; k++) {
        const kv = numVal(pts[k].v);
        if (kv != null && kv > MASTER_SILENCE_DB) { hasAudibleBefore = true; break; }
      }
      if (!hasAudibleBefore) continue;
      let fadeStartIdx = silentIdx - 1;
      while (fadeStartIdx > 0) {
        const prevV = numVal(pts[fadeStartIdx - 1].v), curV = numVal(pts[fadeStartIdx].v);
        if (prevV != null && curV != null && prevV > curV + 1e-6) fadeStartIdx--;
        else break;
      }
      let fadeEndIdx = silentIdx;
      const tailV = numVal(pts[pts.length - 1].v);
      while (fadeEndIdx + 1 < pts.length) {
        const cur = pts[fadeEndIdx], nxt = pts[fadeEndIdx + 1];
        const curN = numVal(cur.v), nxtN = numVal(nxt.v);
        if (tailV === null) {
          if (curN != null && nxtN === null && (nxt.sampled || nxt.t - cur.t <= 1.0)) fadeEndIdx++;
          else break;
        } else if (curN != null && curN > tailV + 1e-3 && nxtN != null && nxtN < curN - 1e-4 && (nxt.sampled || nxt.t - cur.t <= 1.0)) {
          fadeEndIdx++;
        } else {
          break;
        }
      }
      const fadeSec = pts[fadeEndIdx].t;
      const fadeStartSec = pts[fadeStartIdx].t;
      const style = laneCurveStyle(lane, ctl);
      const prevPt = pts[silentIdx - 1], silPt = pts[silentIdx];
      let reachSilentSec = silPt.t;
      if (prevPt.v != null && silPt.v != null && prevPt.v > MASTER_SILENCE_DB && silPt.v <= MASTER_SILENCE_DB && silPt.t > prevPt.t) {
        if (style === 'step') {
          reachSilentSec = silPt.t;
        } else {
          let lo = prevPt.t, hi = silPt.t;
          for (let it = 0; it < 18; it++) {
            const mid = (lo + hi) / 2;
            const mv = evalSegment(prevPt, silPt, mid, style, prevPt.tension);
            if (mv > MASTER_SILENCE_DB) lo = mid;
            else hi = mid;
          }
          reachSilentSec = hi;
        }
      }
      const fadeBeat = secToViewBeat(fadeSec);
      const fadeStartBeat = secToViewBeat(fadeStartSec);
      const reachSilentBeat = secToViewBeat(reachSilentSec);
      const fadeBar = beatToBarNum(fadeBeat, fadeSec);
      const endDb = numVal(pts[pts.length - 1].v);
      const preDb = numVal(pts[fadeStartIdx].v);
      return {
        fadeBar,
        fadeBeat,
        fadeSec,
        fadeStartBeat,
        fadeStartSec,
        fadeStartIdx,
        fadeEndIdx,
        reachSilentSec,
        reachSilentBeat,
        preDb,
        endDb,
        trackId: trk.id,
        trackName: trk.isMaster ? 'Master' : (trk.name || 'Bus'),
        isMaster: !!trk.isMaster,
        control: ctl,
      };
    }
    return null;
  }

  function findMasterFadeout(targetTrackId) {
    let best = null;
    for (const trk of busFadeCandidateTracks(targetTrackId)) {
      const f = findFadeoutOnTrack(trk);
      if (!f) continue;
      if (!best || f.fadeBeat < best.fadeBeat - 1e-4) best = f;
    }
    return best;
  }
  A.findMasterFadeout = findMasterFadeout;
  A.findMasterFadeoutBeat = function (targetTrackId) {
    const fade = findMasterFadeout(targetTrackId);
    return fade ? fade.fadeBeat : null;
  };

  A.checkMasterFadeoutConflict = function (startBeat, endBeat, opts) {
    if (typeof startBeat !== 'number' || !Number.isFinite(startBeat)) return null;
    const sBeat = Math.max(0, startBeat);
    const hasEnd = typeof endBeat === 'number' && Number.isFinite(endBeat);
    const eBeat = hasEnd ? Math.max(sBeat, endBeat) : sBeat;
    const targetTrackId = opts && opts.trackId ? opts.trackId : null;
    const master = getMasterTrack();
    if (master && master.id && !hasMasterGainLoaded(master)) triggerMasterLazyLoad(master);
    const fade = findMasterFadeout(targetTrackId);
    if (!fade) return null;
    const endsAfterFade = eBeat > fade.fadeBeat + 0.05;
    const startsAtOrAfterFade = sBeat >= fade.fadeBeat - 0.05 && (hasEnd ? eBeat > fade.reachSilentBeat + 1e-4 : true);
    if (!endsAfterFade && !startsAtOrAfterFade) return null;
    return {
      fadeBar: fade.fadeBar,
      fadeBeat: fade.fadeBeat,
      fadeSec: fade.fadeSec,
      endDb: fade.endDb,
      trackId: fade.trackId,
      trackName: fade.trackName,
      isMaster: fade.isMaster,
      control: fade.control,
      fadeStartBeat: fade.fadeStartBeat,
      fadeStartSec: fade.fadeStartSec,
      preDb: fade.preDb,
      startBeat: sBeat,
      endBeat: eBeat,
    };
  };

  function formatMasterFadeMsg(info) {
    const dbStr = formatFadeDb(info.endDb);
    const label = info.isMaster === false && info.trackName ? (info.trackName + ' bus') : 'Master';
    return {
      toast: 'Heads up: content placed after ' + label + ' fade-out at bar ' + info.fadeBar + ' (' + dbStr + ') — it will play silent until that fade is adjusted.',
      info: 'Heads up: ' + label + ' fades to ' + dbStr + ' at bar ' + info.fadeBar + ' — content after bar ' + info.fadeBar + ' will play silent until that fade is adjusted.',
    };
  }

  A.showMasterFadeout = function (control, trackId) {
    const master = (trackId && HX.track && HX.track(trackId)) || getMasterTrack();
    if (!master) return false;
    const fade = findFadeoutOnTrack(master) || findMasterFadeout(master.id);
    const ctl = control || (fade && fade.control) || 'gain';
    ensureControl(master, ctl);
    const cur = shownOf(master).slice();
    if (!cur.includes(ctl)) {
      cur.push(ctl);
      setShown(master, cur);
    } else {
      HX.renderArrangeHeaders && HX.renderArrangeHeaders();
    }
    if (HX.mcp && HX.mcp.connected && master.real) {
      A.loadTrack(master.id).then(() => A.refreshHeaders()).catch(() => {});
    }
    if (HX.arrange) HX.arrange.dirty = true;
    if (master.isMaster && typeof HX.scrollArrangeToMaster === 'function') HX.scrollArrangeToMaster();
    if (fade && typeof HX.scrollToBeat === 'function') HX.scrollToBeat(Math.max(0, fade.fadeBeat - 8));
    return true;
  };

  A.warnIfAfterMasterFadeout = function (startBeat, lenBeats, opts) {
    if (typeof startBeat !== 'number' || !Number.isFinite(startBeat)) return null;
    const hasLen = typeof lenBeats === 'number' && Number.isFinite(lenBeats);
    const endBeat = hasLen ? startBeat + Math.max(0, lenBeats) : undefined;
    const conflict = A.checkMasterFadeoutConflict(startBeat, endBeat, opts);
    if (!conflict) {
      const master = getMasterTrack();
      if (master && !(opts && opts._fromAsync) && HX.mcp && HX.mcp.connected && !hasMasterGainLoaded(master)) {
        const p = triggerMasterLazyLoad(master);
        if (p && typeof p.then === 'function') {
          p.then(() => {
            if (hasMasterGainLoaded(master)) {
              A.warnIfAfterMasterFadeout(startBeat, lenBeats, Object.assign({}, opts, { _fromAsync: true }));
            }
          }).catch(() => {});
        }
      }
      return null;
    }
    const key = conflict.trackId + '|' + conflict.control + '|' + Math.round(conflict.fadeBeat * 100) + '|' + Math.round(conflict.startBeat * 100) + '|' + Math.round(conflict.endBeat * 100);
    const now = Date.now();
    if (opts && opts.dedupe && lastMasterWarn.key === key && (now - lastMasterWarn.at) < 250) {
      return conflict;
    }
    lastMasterWarn = { key, at: now };
    const msg = formatMasterFadeMsg(conflict);
    const refused = !!busRefusal(conflict.trackId, conflict.control);
    const actionLabel = refused
      ? (conflict.isMaster === false ? 'Show bus fade-out' : 'Show Master fade-out')
      : 'Move fade to the new end';
    if (HX.toast && !(opts && opts.silentToast)) {
      HX.toast(msg.toast, 6500, {
        action: {
          label: actionLabel,
          onClick: () => (refused
            ? A.showMasterFadeout(conflict.control, conflict.trackId)
            : A.liftMasterFadeout(conflict.endBeat, conflict.trackId)),
        },
      });
    }
    if (HX.info && !(opts && opts.silentToast)) HX.info(msg.info);
    if (HX.emit && !(opts && opts.silentEmit)) HX.emit('master-fadeout-warning', conflict);
    return conflict;
  };

  A.liftMasterFadeout = async function (targetEndBeat, trackId) {
    const targetTrk = trackId && HX.track ? HX.track(trackId) : null;
    const fade = (targetTrk && findFadeoutOnTrack(targetTrk)) || findMasterFadeout(trackId);
    if (!fade) return null;
    const master = (fade.trackId && HX.track && HX.track(fade.trackId)) || getMasterTrack();
    const control = fade.control;
    const lane = master && laneOf(master, control);
    const info = master && infoOf(master, control);
    if (!master || !lane || !lane.points || !lane.points.length) return null;
    const why = busRefusal(master.id, control);
    if (why) {
      A.showMasterFadeout(control, master.id);
      if (HX.toast) HX.toast((fade.trackName || 'Master') + ' fader automation cannot be edited in Studio (' + why + ') — adjust or bypass the fade-out in HypnoDAW.', 6500);
      return { ok: false, blocked: true, reason: why, shown: true, fade };
    }
    const pts = lane.points.map(normPoint).filter(Boolean).sort((a, b) => a.t - b.t);
    const prePt = pts[fade.fadeStartIdx];
    const preLevel = prePt && typeof prePt.v === 'number' && prePt.v > MASTER_SILENCE_DB ? prePt.v : 0;
    const keepHead = pts.slice(0, fade.fadeStartIdx + 1).map((p) => ({ t: p.t, v: p.v }));
    const fadeDur = Math.max(0.5, fade.fadeSec - fade.fadeStartSec);
    let newPts;
    let label;
    if (typeof targetEndBeat === 'number' && Number.isFinite(targetEndBeat)) {
      const targetSec = Math.max(fade.fadeSec + 0.5, typeof HX.beatsToSec === 'function' ? HX.beatsToSec(targetEndBeat) : (targetEndBeat * 60) / ((S && S.session && S.session.tempo) || 120));
      const endVal = typeof fade.endDb === 'number' ? fade.endDb : -70;
      newPts = keepHead.concat([
        { t: Math.round(targetSec * 1e4) / 1e4, v: preLevel },
        { t: Math.round((targetSec + fadeDur) * 1e4) / 1e4, v: endVal },
      ]);
      label = 'Extend Master fade-out past bar ' + beatToBarNum(targetEndBeat);
    } else {
      const lastT = Math.max(fade.fadeSec, pts[pts.length - 1].t);
      newPts = keepHead.length ? keepHead.concat([{ t: Math.round(lastT * 1e4) / 1e4, v: preLevel }]) : [{ t: 0, v: preLevel }, { t: Math.round(lastT * 1e4) / 1e4, v: preLevel }];
      label = 'Lift Master fade-out to ' + formatFadeDb(preLevel);
    }
    const uniq = newPts.filter((p, idx) => idx === 0 || p.t > newPts[idx - 1].t + 1e-6);
    const style = laneCurveStyle(lane, control);
    const call = {
      tool: 'automation_write',
      args: {
        track_id: master.id,
        control,
        points: uniq.map((p) => ({ time: Math.round(p.t * 1e4) / 1e4, value: p.v })),
        mode: 'replace-all',
        curve: style === 'scurve' ? 's_curve' : style,
        guard: false,
      },
    };
    await A.write(master, control, call, label, { freeRange: true });
    const stillSilent = findMasterFadeout();
    const rolledBack = !!stillSilent && (typeof targetEndBeat === 'number' ? Math.abs(stillSilent.fadeBeat - fade.fadeBeat) < 0.05 : true);
    if (rolledBack) {
      A.showMasterFadeout(control);
      return { ok: false, blocked: true, shown: true, fade: stillSilent };
    }
    if (HX.toast) {
      const labelName = fade.trackName || 'Master';
      HX.toast(typeof targetEndBeat === 'number'
        ? ('Moved ' + labelName + ' fade-out past bar ' + beatToBarNum(targetEndBeat))
        : ('Lifted ' + labelName + ' fade-out to ' + formatFadeDb(preLevel)), 3600);
    }
    return { ok: true, control, points: uniq, info };
  };
  A.extendMasterFadeout = A.liftMasterFadeout;

  A.checkMasterFadeoutOnSave = function (opts) {
    if (!S || !S.session) return null;
    const master = getMasterTrack();
    if (master && master.id && !(opts && opts._fromAsync) && HX.mcp && HX.mcp.connected && !hasMasterGainLoaded(master)) {
      const p = triggerMasterLazyLoad(master);
      if (p && typeof p.then === 'function') {
        return p.then(() => (hasMasterGainLoaded(master) ? A.checkMasterFadeoutOnSave({ _fromAsync: true }) : null)).catch(() => null);
      }
    }
    const all = (HX.allTracks && HX.allTracks()) || [];
    for (const busTrk of busFadeCandidateTracks()) {
      const fade = findFadeoutOnTrack(busTrk);
      if (!fade) continue;
      const isGrp = !!(busTrk.isGroup || busTrk.kind === 'group');
      let minS = Infinity, maxE = -Infinity, hitTrackId = null;
      for (const trk of all) {
        if (!trk || trk.isMaster || trk.isReturn) continue;
        if (isGrp) {
          const g = HX.groups && HX.groups.ofMember ? HX.groups.ofMember(trk) : null;
          if (!g || g.busId !== busTrk.id) continue;
        }
        for (const c of (trk.clips || [])) {
          const cs = c.start || 0, ce = cs + (c.len || 0);
          if (ce > fade.fadeBeat + 0.05) {
            minS = Math.min(minS, cs);
            maxE = Math.max(maxE, ce);
            if (!hitTrackId) hitTrackId = trk.id;
          }
        }
      }
      if (Number.isFinite(minS) && maxE > minS) {
        return A.warnIfAfterMasterFadeout(minS, maxE - minS, { trackId: hitTrackId || busTrk.id });
      }
    }
    return null;
  };
  HX.on('saved', () => A.checkMasterFadeoutOnSave());

  let lastClipMoveSig = { key: '', at: 0 };
  function handleClipMoveEvent(ev) {
    if (!ev || ev.trackId == null) return null;
    if (A.isLocked()) return { moved: false, locked: true, lanes: 0, writes: 0 };
    const oldStart = Number(ev.oldStart != null ? ev.oldStart : ev.beforeStart);
    const newStart = Number(ev.newStart != null ? ev.newStart : ev.afterStart);
    const len = Number(ev.len != null ? ev.len : ev.lenBeats);
    if (!Number.isFinite(oldStart) || !Number.isFinite(newStart) || !Number.isFinite(len) || len <= 0) return null;
    const sig = [ev.trackId, ev.toTrackId || ev.trackId, oldStart.toFixed(4), newStart.toFixed(4), len.toFixed(4), ev.duplicate ? 1 : 0].join('|');
    const now = Date.now();
    if (lastClipMoveSig.key === sig && (now - lastClipMoveSig.at) < 120) return null;
    const res = A.onClipMoved(ev.trackId, oldStart, newStart, len, {
      duplicate: !!ev.duplicate,
      toTrackId: ev.toTrackId || ev.trackId,
    });
    if (res && res.moved) lastClipMoveSig = { key: sig, at: now };
    return res;
  }
  HX.on('clip-moved', handleClipMoveEvent);

  HX.on('edit', (entry) => {
    if (!entry || !Array.isArray(entry.ops)) return;
    for (const op of entry.ops) {
      if (!op) continue;
      if ((op.param === 'regionMove' || op.param === 'regionCopy' || op.param === 'clipMove' || op.param === 'clipCopy') && op.before && op.after) {
        const bStart = typeof op.before === 'number' ? op.before : Number(op.before.start);
        const aStart = typeof op.after === 'number' ? op.after : Number(op.after.start);
        const found = HX.findClip && op.key ? HX.findClip(op.key) : null;
        const len = Number((op.after && op.after.len) || (op.before && op.before.len) || (found && found.clip && found.clip.len) || 0);
        const srcTid = (op.before && op.before.trackId) || op.trackId || (found && found.track && found.track.id);
        const dstTid = (op.after && op.after.trackId) || srcTid;
        if (srcTid && Number.isFinite(bStart) && Number.isFinite(aStart) && len > 0) {
          handleClipMoveEvent({
            trackId: srcTid,
            toTrackId: dstTid,
            oldStart: bStart,
            newStart: aStart,
            len,
            duplicate: op.param === 'regionCopy' || op.param === 'clipCopy',
          });
        }
      }
      if (op.param !== 'timeTracks' || !op.after || !op.after.tracks) continue;
      if (op.key !== 'duplicateTime' && op.key !== 'insertSilence' && op.key !== 'pasteTime') continue;
      const beforeTracks = (op.before && op.before.tracks) || {};
      let beforeMaxEnd = 0;
      for (const tid of Object.keys(beforeTracks)) {
        for (const c of (beforeTracks[tid] || [])) {
          beforeMaxEnd = Math.max(beforeMaxEnd, (c.start || 0) + (c.len || 0));
        }
      }
      let minS = Infinity, maxE = -Infinity;
      for (const tid of Object.keys(op.after.tracks)) {
        for (const c of (op.after.tracks[tid] || [])) {
          const cs = c.start || 0, ce = cs + (c.len || 0);
          if (ce > beforeMaxEnd + 1e-4) {
            minS = Math.min(minS, cs);
            maxE = Math.max(maxE, ce);
          }
        }
      }
      if (maxE > minS && Number.isFinite(minS)) {
        A.warnIfAfterMasterFadeout(minS, maxE - minS, { dedupe: true });
      }
    }
  });

  HX.on('session', () => {
    wireDom();
    A.data = {}; A.sel = null; A.drag = null; A.rangeSel = null; A._recBuffer = {}; A._lastRows = [];
    masterLoadP = {}; masterLoadAttempted = {}; lastMasterWarn = { key: '', at: 0 };
    A.mode = false; A.tempo.points = []; A.tempo.loaded = false;
    A.syncMode();
    if (!S.session) return;
    try { A.tempo.shown = localStorage.getItem('hx.auto.tempo') === '1'; } catch (e) {}
    S.session.tracks.forEach((t) => { if (Array.isArray(memo[memoKey(t)])) t.autoShown = memo[memoKey(t)].slice(); });
    if (!HX.mcp.connected) {
      const v = S.session.tracks.find((x) => x.role === 'vocal');
      if (v && memo[memoKey(v)] === undefined) v.autoShown = ['gain'];
      for (const t of HX.allTracks()) if (shownOf(t).length) A.data[t.id] = mockData(t);
      if (A.tempo.shown) A.loadTempo();
      HX.renderArrangeHeaders && HX.renderArrangeHeaders();
      return;
    }
    if (!available()) { HX.allTracks().forEach((t) => (t.autoShown = [])); return; }
    A.reloadShown().catch((e) => HX.log('err', 'automation · ' + e.message));
    if (S.session.master && S.session.master.real && HX.mcp.tools && HX.mcp.tools.includes('automation_get')) {
      triggerMasterLazyLoad(S.session.master);
    }
  });
  HX.on('assistant', (x) => { if (x && x.what === 'answered' && x.how === 'approved' && HX.mcp.connected) setTimeout(() => A.reloadShown().catch(() => {}), 400); });
})();
