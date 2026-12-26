/* HypnoMix · Ableton-style Clip Gain Envelope editor in the Clip view (over the selected audio clip's waveform).
   Points are stored in clip-relative seconds and dB ({ t, db }). A page-side copy is kept per session and
   region after each write; after a cut, a trim, an Undo or on another computer the line is read from the
   engine through the app (POST /api/daw/clip-line, readLine below). Every gesture commits once on release via region_set_envelope
   with [sample_offset, linear_gain] pairs, shaped by a smooth raised-cosine S-curve by default.
   Manual producer edits allow the full Ableton range (-48 dB / -inf to +12 dB) with zero 3 dB refusals;
   the smooth-automation guardrail (<= 3 dB from original, < 7 dB/s) remains available for automated AI rides
   via checkEnvelope / programmatic API options. */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});
  const h = HX.h;

  const LINE_DB = 3.0;
  const MAX_SLOPE = 7.0;
  const S_PEAK = Math.PI / 2;
  const DB_MIN = -48.0;
  const DB_MAX = 12.0;
  const SILENCE_DB = -47.9;
  const HIT_R = 9;
  const MEMO_KEY = 'hx.envelope';
  const MEMO_MAX = 400;

  const memo = (() => {
    try { return JSON.parse(localStorage.getItem(MEMO_KEY) || '{}'); } catch (e) { return {}; }
  })();
  const originals = {};
  let selectedIdx = -1;
  let selectedClipId = null;
  let snapOn = false;

  function sessionName() {
    return HX.S && HX.S.session ? HX.S.session.name || '' : '';
  }
  function memoKey(clipId) {
    return sessionName() + '|' + clipId;
  }
  function clipDurSec(c) {
    /* Math.max(0.01, NaN) is NaN: a clip with a bad length or a session with no usable
       sample rate/tempo used to put NaN into every point's time and the engine call */
    const fin = (v) => Number.isFinite(v) && v > 0;
    const sr = HX.S && HX.S.session && Number(HX.S.session.sampleRate);
    if (c && typeof c.lenS === 'number' && fin(c.lenS) && fin(sr)) {
      return Math.max(0.01, c.lenS / sr);
    }
    if (HX.beatsToSec && c && typeof c.len === 'number' && fin(c.len)) {
      const sec = Number(HX.beatsToSec(c.len));
      if (fin(sec)) return Math.max(0.01, sec);
    }
    const bpmRaw = Number(HX.S && HX.S.session && HX.S.session.tempo);
    const bpm = fin(bpmRaw) ? bpmRaw : 120;
    const lenB = c && fin(Number(c.len)) ? Number(c.len) : 4;
    return Math.max(0.01, lenB * 60 / bpm);
  }
  function sampleRate() {
    const sr = Number(HX.S && HX.S.session && HX.S.session.sampleRate);
    return Number.isFinite(sr) && sr > 0 ? sr : 48000;
  }
  function tempoBpm() {
    return (HX.S && HX.S.session && HX.S.session.tempo) || 120;
  }
  function secToBeats(sec) {
    if (HX.secToBeats) return HX.secToBeats(sec);
    return (sec * tempoBpm()) / 60;
  }
  function beatsToSec(beats) {
    if (HX.beatsToSec) return HX.beatsToSec(beats);
    return (beats * 60) / tempoBpm();
  }
  function formatBbt(sec, c) {
    const beats = Math.max(0, secToBeats(sec));
    if (HX.bbtInClip) return HX.bbtInClip(c && c.start, beats);
    const bar = Math.floor(beats / 4) + 1;
    const remBeats = beats - Math.floor(beats / 4) * 4;
    const beat = Math.floor(remBeats) + 1;
    const sixt = Math.floor((remBeats - Math.floor(remBeats)) * 4) + 1;
    return bar + '.' + beat + '.' + sixt;
  }
  function formatDb(db) {
    if (db <= SILENCE_DB) return '-∞ dB';
    if (HX.fmtDb) return HX.fmtDb(db, true) + ' dB';
    return (db > 0 ? '+' : '') + db.toFixed(1) + ' dB';
  }
  function snapSec(sec, dur, bypass) {
    if (!snapOn || bypass) return HX.clamp(Math.round(sec * 1000) / 1000, 0, dur);
    const gridB = (HX.arrange && HX.arrange.snapBeats && HX.arrange.snapBeats()) || 0.25;
    const stepB = HX.clamp(gridB, 0.125, 1);
    const b = secToBeats(sec);
    const snappedB = Math.round(b / stepB) * stepB;
    return HX.clamp(Math.round(beatsToSec(snappedB) * 1000) / 1000, 0, dur);
  }
  function clonePts(pts) {
    return (pts || []).map((p) => ({ t: Number(p.t), db: Number(p.db) }));
  }
  function flatLine(dur) {
    return [{ t: 0, db: 0 }, { t: dur, db: 0 }];
  }
  function normalizePts(pts, dur) {
    const out = clonePts(pts)
      .filter((p) => Number.isFinite(p.t) && Number.isFinite(p.db))
      .map((p) => ({
        t: HX.clamp(p.t, 0, dur),
        db: HX.clamp(Math.round(p.db * 100) / 100, DB_MIN, DB_MAX),
      }))
      .sort((a, b) => a.t - b.t);
    if (!out.length) return flatLine(dur);
    if (out.length === 1) return [{ t: 0, db: out[0].db }, { t: dur, db: out[0].db }];
    return out;
  }

  /* ── smooth-automation rules (matching hypnomix/engineer/automation_rules.py and automation.js) ── */
  function rate(t0, t1, dv, shape) {
    if (Math.abs(dv) < 1e-9) return 0;
    if (t1 - t0 <= 1e-9) return Infinity;
    const mult = shape === 'linear' ? 1.0 : S_PEAK;
    return (mult * Math.abs(dv)) / (t1 - t0);
  }
  function shortest(dv, shape) {
    const mult = shape === 'linear' ? 1.0 : S_PEAK;
    return (mult * Math.abs(dv)) / MAX_SLOPE;
  }
  /* the engine joins two points along its own curve, neither straight in dB nor an S: both shapes are written as many
     short steps, so what is heard is the line that is drawn */
  function sCurve(pts) { return steps(pts, false); }
  function steps(pts, straight) {
    if (!pts || !pts.length) return [];
    const out = [{ t: pts[0].t, db: pts[0].db }];
    for (let i = 1; i < pts.length; i++) {
      const a = pts[i - 1], b = pts[i];
      const dv = b.db - a.db;
      const dt = b.t - a.t;
      const n = Math.abs(dv) > 1e-9 ? HX.clamp(Math.ceil(dt / 0.05), 8, 64) : 1;
      for (let k = 1; k <= n; k++) {
        const f = k / n;
        out.push({
          t: a.t + dt * f,
          db: a.db + dv * (straight ? f : (1 - Math.cos(Math.PI * f)) / 2),
        });
      }
    }
    return out;
  }
  function along(pts, t) {
    if (!pts || !pts.length) return 0;
    if (t <= pts[0].t) return pts[0].db;
    for (let i = 1; i < pts.length; i++) {
      const a = pts[i - 1], b = pts[i];
      if (t <= b.t) {
        return b.t - a.t < 1e-9 ? b.db : a.db + ((b.db - a.db) * (t - a.t)) / (b.t - a.t);
      }
    }
    return pts[pts.length - 1].db;
  }
  function farthest(pts, orig, shape) {
    if (!pts || !pts.length) return null;
    const base = orig && orig.length ? orig : [{ t: 0, db: 0 }];
    const path = shape === 'linear' ? pts : sCurve(pts);
    const ts = path.map((p) => p.t).concat(
      base.map((p) => p.t).filter((t) => t > pts[0].t && t < pts[pts.length - 1].t)
    );
    let best = null;
    for (const t of ts) {
      const v = along(path, t);
      const o = along(base, t);
      const d = Math.abs(v - o);
      if (!best || d > best.d) best = { t, v, o, d };
    }
    return best;
  }
  function checkEnvelope(pts, orig, shape, opts) {
    const sh = shape || 's_curve';
    const o = opts || {};
    const useGuardrail = o.guardrail !== false;
    const limitDb = o.limitDb != null ? Number(o.limitDb) : LINE_DB;
    const maxSlope = o.maxSlope != null ? Number(o.maxSlope) : MAX_SLOPE;
    if (!pts || pts.length < 2) return 'A clip gain envelope needs at least two points.';
    for (let i = 1; i < pts.length; i++) {
      const a = pts[i - 1], b = pts[i];
      if (b.t <= a.t + 1e-6) {
        return 'Points must stay in time order without two values at the same instant.';
      }
      if (useGuardrail) {
        const r = rate(a.t, b.t, b.db - a.db, sh);
        if (r >= maxSlope) {
          const need = (shortest(b.db - a.db, sh) + 0.01).toFixed(2);
          return 'Move refused: ' + r.toFixed(1) + ' dB/s is too steep (stay under ' + maxSlope + ' dB/s; needs at least ' + need + ' s).';
        }
      }
    }
    if (useGuardrail) {
      const f = farthest(pts, orig, sh);
      if (f && f.d > limitDb + 1e-6) {
        return 'Move refused: ' + (Math.round(f.d * 10) / 10).toFixed(1) + ' dB from the original line exceeds the ' + limitDb + ' dB limit.';
      }
    }
    return '';
  }

  /* ── engine serialization: [sample_offset, linear_gain] ── */
  function toEnginePoints(pts, shape) {
    const sh = shape || 's_curve';
    const dense = steps(pts, sh === 'linear');
    const sr = sampleRate();
    return dense.map((p) => [
      Math.max(0, Math.round(p.t * sr)),
      p.db <= SILENCE_DB ? 0 : Math.round((typeof HX.dbToGain === 'function' ? HX.dbToGain(p.db) : Math.pow(10, p.db / 20)) * 1000000) / 1000000,
    ]);
  }

  /* ── per-clip state & page-side persistence ── */
  function getPoints(c) {
    const dur = clipDurSec(c);
    if (Array.isArray(c.envelope) && c.envelope.length >= 2) {
      return normalizePts(c.envelope, dur);
    }
    const k = memoKey(c.id);
    if (memo[k] && Array.isArray(memo[k].points) && memo[k].points.length >= 2) {
      c.envelope = normalizePts(memo[k].points, dur);
      c.envelopeShape = memo[k].shape || 's_curve';
      return c.envelope;
    }
    c.envelope = flatLine(dur);
    if (!c.envelopeShape) c.envelopeShape = 's_curve';
    return c.envelope;
  }
  function getOriginal(c) {
    const k = memoKey(c.id);
    if (!originals[k]) {
      /* the line the clip had before its first edit here, kept with the page-side copy so a reload
         does not let the guardrail drift from the line last saved */
      const kept = memo[k] && Array.isArray(memo[k].orig) && memo[k].orig.length >= 2 ? memo[k].orig : null;
      originals[k] = clonePts(kept || getPoints(c));
    }
    return originals[k];
  }
  function remember(c) {
    if (!c || !c.id) return;
    const k = memoKey(c.id);
    const orig = originals[k] || (memo[k] && memo[k].orig) || null;
    delete memo[k];   /* re-insert so the most recent edit is last (oldest are trimmed first) */
    memo[k] = { points: clonePts(c.envelope || []), shape: c.envelopeShape || 's_curve' };
    if (orig) memo[k].orig = clonePts(orig);
    /* this copy keeps every clip of every session ever edited: cap it so localStorage does not fill up */
    const keys = Object.keys(memo);
    for (let i = 0; i < keys.length - MEMO_MAX; i++) delete memo[keys[i]];
    try { localStorage.setItem(MEMO_KEY, JSON.stringify(memo)); } catch (e) {}
  }

  /* ── the line the engine really plays ── */
  const dbOf = (g) => (g > 0 ? HX.clamp(20 * Math.log10(g), DB_MIN, DB_MAX) : DB_MIN);
  /* the fewest points whose straight lines stay within tol dB of the engine's many short steps */
  function thin(pts, tol) {
    if (pts.length < 3) return pts.slice();
    const a = pts[0], b = pts[pts.length - 1];
    let far = 0, at = -1;
    for (let i = 1; i < pts.length - 1; i++) {
      const d = Math.abs(pts[i].db - (a.db + ((b.db - a.db) * (pts[i].t - a.t)) / Math.max(1e-9, b.t - a.t)));
      if (d > far) { far = d; at = i; }
    }
    return far <= tol ? [a, b] : thin(pts.slice(0, at + 1), tol).concat(thin(pts.slice(at), tol).slice(1));
  }
  function fromEnginePoints(points, dur) {
    const sr = sampleRate();
    const pts = (points || []).map((p) => ({ t: p[0] / sr, db: dbOf(p[1]) })).filter((p) => p.t <= dur + 1e-6);
    if (!pts.length) return flatLine(dur);
    if (pts[0].t > 0) pts.unshift({ t: 0, db: pts[0].db });
    if (pts[pts.length - 1].t < dur - 1e-6) pts.push({ t: dur, db: pts[pts.length - 1].db });
    return normalizePts(thin(pts, 0.1), dur);
  }
  /* true when the line drawn here is the one the engine plays (then its own few points and its shape are kept) */
  function playsAs(pts, shape, line) {
    const mine = toEnginePoints(pts, shape), sr = sampleRate(), dur = pts[pts.length - 1].t;
    const drawn = mine.map((p) => ({ t: p[0] / sr, db: dbOf(p[1]) })), real = line.map((p) => ({ t: p[0] / sr, db: dbOf(p[1]) }));
    if (!real.length) return drawn.every((p) => Math.abs(p.db) < 1e-6);
    return real.filter((p) => p.t <= dur).concat(drawn).every((p) => Math.abs(along(drawn, p.t) - along(real, p.t)) < 0.15);
  }
  const placeOf = (c) => [sessionName(), Math.round(c.offS || 0), Math.round(c.lenS || 0), c.reversed ? 1 : 0].join('|');
  /* asked once for a clip as it is now: again when it was cut, trimmed or slipped since */
  async function readLine(c) {
    if (!c || !c.real || c.kind === 'midi' || c.temp || !HX.api || !HX.api.inApp || !HX.mcp || !HX.mcp.connected) return false;
    const place = placeOf(c);
    if (c._linePlace === place) return false;
    c._linePlace = place;
    const wasActive = c.envelopeActive, before = c.envelope;
    if (!wasActive && getPoints(c).every((p) => Math.abs(p.db) < 1e-6)) {
      const info = await HX.mcp.call('region_get_info', { regionId: c.id }, { quiet: true }).catch(() => null);
      if (!info || !info.envelopeActive) return false;
    }
    let r = null;
    try { r = await HX.api.post('/api/daw/clip-line', { region_id: String(c.id) }); } catch (e) { c._linePlace = ''; return false; }
    if (!r || !r.ok || HX.dragging || placeOf(c) !== place || (c.envelope !== before && c.envelopeActive !== wasActive)) { c._linePlace = ''; return false; }
    if (playsAs(getPoints(c), c.envelopeShape, r.points)) return false;
    c.envelope = fromEnginePoints(r.points, clipDurSec(c));
    c.envelopeShape = 'linear';
    c.envelopeActive = c.envelope.some((p) => Math.abs(p.db) > 1e-6);
    delete originals[memoKey(c.id)];
    remember(c);
    return true;
  }

  /* ── coordinate mapping ── */
  /* the drawing area starts below the warp markers' strip (16 px, css .warp-overlay) plus 8 px, so a point at the top of
     the range is under the pointer, not under the strip; the same two numbers draw the line and find the clicks */
  const PAD_TOP = 24, PAD_BOT = 8;
  function dbToY(db, hh) {
    const span = Math.max(1, hh - PAD_TOP - PAD_BOT);
    const frac = (DB_MAX - HX.clamp(db, DB_MIN, DB_MAX)) / (DB_MAX - DB_MIN);
    return PAD_TOP + frac * span;
  }
  function yToDb(y, hh) {
    const span = Math.max(1, hh - PAD_TOP - PAD_BOT);
    const frac = HX.clamp((y - PAD_TOP) / span, 0, 1);
    return Math.round((DB_MAX - frac * (DB_MAX - DB_MIN)) * 10) / 10;
  }
  function tToX(t, dur, w) {
    return HX.clamp(t / Math.max(0.01, dur), 0, 1) * w;
  }
  function xToT(x, dur, w) {
    return HX.clamp(x / Math.max(1, w), 0, 1) * dur;
  }

  function envelopeOp(t, c, prev, prevShape, next, sh) {
    return {
      trackId: t.id,
      param: 'regionEnvelope',
      key: c.id,
      before: { points: clonePts(prev), shape: prevShape, enginePoints: toEnginePoints(prev, prevShape) },
      after: { points: clonePts(next), shape: sh, enginePoints: toEnginePoints(next, sh) },
    };
  }
  /* the op alone, for a line drawn in the Env tab (js/clip_envelopes.js) */
  function opFor(t, c, afterPts, shape) {
    const dur = clipDurSec(c);
    return envelopeOp(t, c, normalizePts(getPoints(c), dur), c.envelopeShape || 's_curve', normalizePts(afterPts, dur), shape || 's_curve');
  }

  /* ── commit helper: one undo step and one region_set_envelope call per gesture ── */
  function commitEnvelope(t, c, beforePts, afterPts, shape, label) {
    const dur = clipDurSec(c);
    const sh = shape || c.envelopeShape || 's_curve';
    const next = normalizePts(afterPts, dur);
    const prev = normalizePts(beforePts, dur);
    const prevShape = c.envelopeShape || sh;
    c.envelope = next;
    c.envelopeShape = sh;
    c.envelopeActive = next.some((p) => Math.abs(p.db) > 1e-6);
    remember(c);
    const op = envelopeOp(t, c, prev, prevShape, next, sh);
    if (HX.commit) {
      const fail = (e) => {
        if (HX.log) HX.log('err', 'envelope commit · ' + ((e && e.message) || e));
        if (HX.toast) HX.toast('Clip envelope change failed: ' + ((e && e.message) || e), 3200);
      };
      /* called synchronously so the engine call goes out in the same gesture; only its rejection is caught */
      try {
        const r = HX.commit(label || ('Clip envelope ' + c.name), [op]);
        if (r && typeof r.catch === 'function') r.catch(fail);
      } catch (e) { fail(e); }
    }
    return op;
  }

  /* ── shape preset generators (Ableton-style quick automation shapes) ── */
  function buildPresetPoints(kind, dur) {
    if (kind === 'fade_in') {
      const fadeEnd = HX.clamp(Math.min(beatsToSec(2), dur * 0.35), 0.05, Math.max(0.06, dur - 0.02));
      return [{ t: 0, db: DB_MIN }, { t: Math.round(fadeEnd * 1000) / 1000, db: 0 }, { t: dur, db: 0 }];
    }
    if (kind === 'fade_out') {
      const fadeStart = HX.clamp(dur - Math.min(beatsToSec(2), dur * 0.35), 0.02, Math.max(0.03, dur - 0.05));
      return [{ t: 0, db: 0 }, { t: Math.round(fadeStart * 1000) / 1000, db: 0 }, { t: dur, db: DB_MIN }];
    }
    if (kind === 'pump_4') {
      const beatSec = Math.max(0.12, beatsToSec(1));
      const pts = [];
      const maxBeats = Math.min(32, Math.max(1, Math.ceil(dur / beatSec)));
      for (let i = 0; i < maxBeats; i++) {
        const t0 = i * beatSec;
        if (t0 >= dur - 0.02) break;
        const tRise = Math.min(dur - 0.005, t0 + beatSec * 0.65);
        const tHold = Math.min(dur - 0.002, t0 + beatSec * 0.94);
        pts.push({ t: Math.round(t0 * 1000) / 1000, db: -18 });
        if (tRise > t0 + 0.01) pts.push({ t: Math.round(tRise * 1000) / 1000, db: 0 });
        if (tHold > tRise + 0.01 && tHold < dur - 0.01) pts.push({ t: Math.round(tHold * 1000) / 1000, db: 0 });
      }
      if (!pts.length || pts[pts.length - 1].t < dur - 0.005) pts.push({ t: dur, db: 0 });
      return normalizePts(pts, dur);
    }
    return flatLine(dur);
  }

  /* ── draw envelope over clip detail canvas ── */
  function draw(ctx, w, hh, t, c) {
    if (!c || c.kind === 'midi' || !ctx || w <= 0 || hh <= 0) return;
    const dur = clipDurSec(c);
    const pts = getPoints(c);
    const shape = c.envelopeShape || 's_curve';
    const path = shape === 'linear' ? pts : sCurve(pts);
    const acc = HX.css ? HX.css('--acc') : '#e0895d';
    const bg0 = HX.css ? HX.css('--bg0') : '#121110';
    const tx0 = HX.css ? HX.css('--tx0') : '#ede6da';
    const tx3 = HX.css ? HX.css('--tx3') : '#8f877b';
    const line2 = HX.css ? HX.css('--line2') : '#3b3530';
    const mono = HX.css ? HX.css('--mono') : 'monospace';

    /* 0 dB reference line */
    const y0 = Math.round(dbToY(0, hh)) + 0.5;
    ctx.save();
    ctx.strokeStyle = line2;
    ctx.lineWidth = 1;
    ctx.setLineDash([3, 3]);
    ctx.beginPath();
    ctx.moveTo(0, y0);
    ctx.lineTo(w, y0);
    ctx.stroke();
    ctx.setLineDash([]);

    /* subtle dB scale ticks along left edge */
    if (hh >= 70 && w >= 120) {
      ctx.font = '9px ' + mono;
      ctx.fillStyle = tx3;
      const ticks = [[12, '+12'], [0, '0dB'], [-12, '-12'], [-24, '-24'], [-48, '-∞']];
      for (let i = 0; i < ticks.length; i++) {
        const ty = dbToY(ticks[i][0], hh);
        if (ty >= PAD_TOP - 4 && ty <= hh - 2) {
          ctx.fillText(ticks[i][1], 4, Math.min(hh - 3, ty + 3));
        }
      }
    }

    /* translucent fill beneath envelope curve */
    const yBottom = dbToY(DB_MIN, hh);
    if (path.length >= 2 && typeof ctx.closePath === 'function') {
      ctx.beginPath();
      ctx.moveTo(tToX(path[0].t, dur, w), yBottom);
      for (let i = 0; i < path.length; i++) {
        ctx.lineTo(tToX(path[i].t, dur, w), dbToY(path[i].db, hh));
      }
      ctx.lineTo(tToX(path[path.length - 1].t, dur, w), yBottom);
      ctx.closePath();
      ctx.fillStyle = acc;
      ctx.globalAlpha = 0.08;
      ctx.fill();
      ctx.globalAlpha = 1;
    }

    /* envelope curve */
    ctx.strokeStyle = acc;
    ctx.lineWidth = 2;
    ctx.beginPath();
    for (let i = 0; i < path.length; i++) {
      const px = tToX(path[i].t, dur, w);
      const py = dbToY(path[i].db, hh);
      if (i === 0) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    }
    ctx.stroke();

    /* control points */
    const activeIdx = selectedClipId === c.id ? selectedIdx : -1;
    for (let i = 0; i < pts.length; i++) {
      const px = tToX(pts[i].t, dur, w);
      const py = dbToY(pts[i].db, hh);
      const sel = i === activeIdx;
      ctx.beginPath();
      ctx.arc(px, py, sel ? 5 : 3.5, 0, Math.PI * 2);
      ctx.fillStyle = sel ? acc : bg0;
      ctx.fill();
      ctx.lineWidth = sel ? 2 : 1.5;
      ctx.strokeStyle = sel ? tx0 : acc;
      ctx.stroke();
    }

    /* readout pill next to selected point */
    if (activeIdx >= 0 && activeIdx < pts.length) {
      const p = pts[activeIdx];
      const px = tToX(p.t, dur, w);
      const py = dbToY(p.db, hh);
      const label = formatDb(p.db) + ' · ' + p.t.toFixed(2) + ' s · ' + formatBbt(p.t, c);
      ctx.font = '10px ' + mono;
      const tw = ctx.measureText(label).width + 10;
      const bx = HX.clamp(px + 8, 4, Math.max(4, w - tw - 4));
      const by = py > 22 ? py - 20 : py + 8;
      ctx.fillStyle = bg0;
      ctx.globalAlpha = 0.92;
      ctx.fillRect(bx, by, tw, 16);
      ctx.globalAlpha = 1;
      ctx.strokeStyle = acc;
      ctx.lineWidth = 1;
      ctx.strokeRect(bx + 0.5, by + 0.5, tw - 1, 15);
      ctx.fillStyle = tx0;
      ctx.fillText(label, bx + 5, by + 11.5);
    }
    ctx.restore();
  }

  /* ── mount interactive controls & pointer/keyboard handlers in Clip view ── */
  function mount(wrap, cv, t, c, redraw) {
    if (!wrap || !cv || !c || c.kind === 'midi') return null;
    const dur = clipDurSec(c);
    getPoints(c);
    getOriginal(c);
    if (!c.envelopeShape) c.envelopeShape = 's_curve';
    readLine(c).then((changed) => { if (changed) HX.emit('param', { trackId: t.id, param: 'clipEnvelope', key: c.id }); });
    if (selectedClipId !== c.id) {
      selectedClipId = c.id;
      selectedIdx = -1;
    }

    const readout = h('span.clipd-env-readout.mono', { 'aria-live': 'polite', 'data-pin': '1' }, '0.0 dB');

    const setShape = (nextShape) => {
      const sh = nextShape === 'linear' ? 'linear' : 's_curve';
      if ((c.envelopeShape || 's_curve') === sh) return;
      const before = clonePts(getPoints(c));
      commitEnvelope(t, c, before, before, sh, 'Clip envelope shape ' + c.name);
      syncBar();
      redraw();
    };

    const shapeSel = h('button.btn.sm.clipd-env-shape.on', {
      type: 'button',
      'aria-pressed': 'true',
      'data-info': 'Smooth S-curve interpolation (default for natural musical volume rides)',
      onclick: () => setShape('s_curve'),
    }, 'S-curve');

    const linearBtn = h('button.btn.sm.clipd-env-linear', {
      type: 'button',
      'aria-pressed': 'false',
      'data-info': 'Linear straight-line interpolation between envelope breakpoints',
      onclick: () => setShape('linear'),
    }, 'Linear');

    const snapBtn = h('button.btn.sm.clipd-env-snap' + (snapOn ? '.on' : ''), {
      type: 'button',
      'aria-pressed': String(!!snapOn),
      'data-info': 'Snap envelope points to the beat grid (hold ⌘/⌥ while dragging to bypass)',
      onclick: () => {
        snapOn = !snapOn;
        syncBar();
      },
    }, 'Snap');

    const applyPreset = (kind, label) => {
      const before = clonePts(getPoints(c));
      const next = buildPresetPoints(kind, dur);
      selectedClipId = c.id;
      selectedIdx = -1;
      commitEnvelope(t, c, before, next, c.envelopeShape || 's_curve', label + ' ' + c.name);
      syncBar();
      redraw();
    };

    const fadeInBtn = h('button.btn.sm.clipd-env-preset', {
      type: 'button',
      'data-info': 'Apply smooth Fade In gain envelope (-∞ to 0 dB)',
      onclick: () => applyPreset('fade_in', 'Fade In envelope'),
    }, 'Fade In');

    const fadeOutBtn = h('button.btn.sm.clipd-env-preset', {
      type: 'button',
      'data-info': 'Apply smooth Fade Out gain envelope (0 dB to -∞)',
      onclick: () => applyPreset('fade_out', 'Fade Out envelope'),
    }, 'Fade Out');

    const pumpBtn = h('button.btn.sm.clipd-env-preset', {
      type: 'button',
      'data-info': 'Apply 1/4-note sidechain pump volume automation across clip',
      onclick: () => applyPreset('pump_4', 'Pump 1/4 envelope'),
    }, 'Pump 1/4');

    const resetBtn = h('button.btn.sm.clipd-env-reset', {
      type: 'button',
      'data-info': 'Reset clip gain envelope to a flat 0 dB line',
      onclick: () => resetEnvelope(t, c, redraw, syncBar),
    }, 'Reset');

    const bar = h('div.clipd-env-bar', null,
      h('span.clipd-env-title', null, 'Gain Env'),
      shapeSel,
      linearBtn,
      snapBtn,
      fadeInBtn,
      fadeOutBtn,
      pumpBtn,
      resetBtn,
      readout
    );

    const col = h('div.clipd-env-wrap', null, bar);
    if (cv.parentNode === wrap) {
      wrap.replaceChild(col, cv);
      col.append(cv);
    } else {
      col.append(cv);
      wrap.append(col);
    }

    if (HX.bindToolbarOverflow && typeof bar.getBoundingClientRect === 'function') {
      HX.bindToolbarOverflow(bar, { keepFirst: 3, label: 'More' });
    }

    cv.tabIndex = 0;
    cv.setAttribute('role', 'application');
    cv.setAttribute('aria-label', 'Clip gain envelope for ' + c.name + ': double-click to add or delete a point, drag to move (-48 to +12 dB), Shift-drag for 0.1 dB fine precision');
    cv.dataset.info = 'Clip gain envelope (-48 to +12 dB) · double-click empty to add, double-click point to delete, drag to shape, Shift-drag for 0.1 dB fine precision';

    function showNotice(msg) {
      readout.textContent = msg;
      readout.classList.remove('err');
      if (HX.toast) HX.toast(msg, 2600);
    }
    function syncBar() {
      const sh = c.envelopeShape || 's_curve';
      const isSCurve = sh !== 'linear';
      shapeSel.classList.toggle('on', isSCurve);
      if (shapeSel.setAttribute) shapeSel.setAttribute('aria-pressed', String(isSCurve));
      linearBtn.classList.toggle('on', !isSCurve);
      if (linearBtn.setAttribute) linearBtn.setAttribute('aria-pressed', String(!isSCurve));
      snapBtn.classList.toggle('on', !!snapOn);
      if (snapBtn.setAttribute) snapBtn.setAttribute('aria-pressed', String(!!snapOn));
      readout.classList.remove('err');
      const pts = getPoints(c);
      if (selectedIdx >= 0 && selectedIdx < pts.length) {
        const p = pts[selectedIdx];
        readout.textContent = formatDb(p.db) + ' · ' + formatBbt(p.t, c);
      } else {
        readout.textContent = pts.length + ' pts · ' + (isSCurve ? 'S-curve' : 'Linear');
      }
    }
    syncBar();

    function hitPoint(x, y, w, hh) {
      const pts = getPoints(c);
      let best = -1, bestD = HIT_R + 1;
      for (let i = 0; i < pts.length; i++) {
        const dx = tToX(pts[i].t, dur, w) - x;
        const dy = dbToY(pts[i].db, hh) - y;
        const d = Math.hypot(dx, dy);
        if (d < bestD) { bestD = d; best = i; }
      }
      return best;
    }

    function insertPointAt(x, y, w, hh, bypassSnap) {
      const pts = getPoints(c);
      const before = clonePts(pts);
      const nt = HX.clamp(snapSec(xToT(x, dur, w), dur, bypassSnap), 0.005, Math.max(0.006, dur - 0.005));
      const ndb = yToDb(y, hh);
      const cand = clonePts(pts);
      /* avoid exact duplicate timestamp */
      let safeT = nt;
      for (let i = 0; i < cand.length; i++) {
        if (Math.abs(cand[i].t - safeT) < 0.004) {
          safeT = HX.clamp(safeT + 0.005, 0.005, Math.max(0.006, dur - 0.005));
        }
      }
      cand.push({ t: safeT, db: ndb });
      cand.sort((a, b) => a.t - b.t);
      const idx = cand.findIndex((p) => p.t === safeT && p.db === ndb);
      c.envelope = cand;
      selectedClipId = c.id;
      selectedIdx = idx;
      return { before, cand, idx };
    }

    let drag = null;
    cv.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      const rect = cv.getBoundingClientRect();
      const w = rect.width || cv.clientWidth || 1;
      const hh = rect.height || cv.clientHeight || 1;
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;
      if (y < 16) return; /* leave top warp strip clear */
      cv.focus();
      const pts = getPoints(c);
      const before = clonePts(pts);
      const hit = hitPoint(x, y, w, hh);

      if (hit >= 0) {
        selectedClipId = c.id;
        selectedIdx = hit;
        drag = {
          idx: hit,
          before,
          moved: false,
          added: false,
          startX: x,
          startY: y,
          startDb: pts[hit].db,
          fineAnchorY: y,
          fineAnchorDb: pts[hit].db,
          wasShift: !!e.shiftKey,
        };
      } else {
        /* wait for a small drag to create+drag, keeping plain click clean so dblclick adds cleanly */
        selectedClipId = c.id;
        selectedIdx = -1;
        drag = {
          idx: -1,
          before,
          moved: false,
          added: false,
          pendingAdd: true,
          startX: x,
          startY: y,
          startDb: yToDb(y, hh),
          fineAnchorY: y,
          fineAnchorDb: yToDb(y, hh),
          wasShift: !!e.shiftKey,
        };
      }
      if (cv.setPointerCapture) try { cv.setPointerCapture(e.pointerId); } catch (err) {}
      syncBar();
      redraw();
    });

    cv.addEventListener('pointermove', (e) => {
      if (!drag) return;
      const rect = cv.getBoundingClientRect();
      const w = rect.width || cv.clientWidth || 1;
      const hh = rect.height || cv.clientHeight || 1;
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;

      if (drag.pendingAdd) {
        if (Math.hypot(x - drag.startX, y - drag.startY) < 4) return;
        const ins = insertPointAt(drag.startX, drag.startY, w, hh, e.metaKey || e.ctrlKey || e.altKey);
        drag.pendingAdd = false;
        drag.added = true;
        drag.idx = ins.idx;
        drag.startDb = ins.cand[ins.idx].db;
        drag.fineAnchorY = y;
        drag.fineAnchorDb = drag.startDb;
        drag.wasShift = !!e.shiftKey;
      }

      const pts = getPoints(c);
      const idx = drag.idx;
      if (idx < 0 || idx >= pts.length) return;
      const prevT = idx > 0 ? pts[idx - 1].t + 0.005 : 0;
      const nextT = idx < pts.length - 1 ? pts[idx + 1].t - 0.005 : dur;
      const rawT = snapSec(xToT(x, dur, w), dur, e.metaKey || e.ctrlKey || e.altKey);
      const nt = (idx === 0) ? 0 : (idx === pts.length - 1) ? dur : HX.clamp(rawT, prevT, nextT);

      let ndb;
      if (e.shiftKey) {
        if (!drag.wasShift) {
          drag.fineAnchorY = y;
          drag.fineAnchorDb = pts[idx].db;
          drag.wasShift = true;
        }
        const span = Math.max(1, hh - PAD_TOP - PAD_BOT);
        const dbPerPx = (DB_MAX - DB_MIN) / (span * 6);
        ndb = HX.clamp(Math.round((drag.fineAnchorDb - (y - drag.fineAnchorY) * dbPerPx) * 10) / 10, DB_MIN, DB_MAX);
      } else {
        drag.wasShift = false;
        ndb = yToDb(y, hh);
      }
      pts[idx] = { t: nt, db: ndb };
      drag.moved = true;
      syncBar();
      redraw();
    });

    const finishDrag = () => {
      if (!drag) return;
      const d = drag;
      drag = null;
      if (d.pendingAdd || !d.moved) return;
      const after = clonePts(getPoints(c));
      const why = checkEnvelope(after, getOriginal(c), c.envelopeShape, { guardrail: false });
      if (why) {
        c.envelope = clonePts(d.before);
        if (d.added) selectedIdx = -1;
        showNotice(why);
        redraw();
        return;
      }
      commitEnvelope(t, c, d.before, after, c.envelopeShape, (d.added ? 'Add envelope point ' : 'Move envelope point ') + c.name);
      syncBar();
      redraw();
    };
    cv.addEventListener('pointerup', finishDrag);
    const cancelDrag = () => {
      if (!drag) return;
      c.envelope = clonePts(drag.before);
      drag = null;
      syncBar();
      redraw();
    };
    cv.addEventListener('pointercancel', cancelDrag);
    /* capture lost with no pointerup (window blur, canvas re-parented): the drag used to stay live and
       the next plain mouse move kept dragging the point */
    cv.addEventListener('lostpointercapture', cancelDrag);

    cv.addEventListener('dblclick', (e) => {
      const rect = cv.getBoundingClientRect();
      const w = rect.width || cv.clientWidth || 1;
      const hh = rect.height || cv.clientHeight || 1;
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;
      if (y < 16) return;
      const pts = getPoints(c);
      const hit = hitPoint(x, y, w, hh);
      if (hit >= 0) {
        selectedClipId = c.id;
        selectedIdx = hit;
        if (pts.length > 2 && hit > 0 && hit < pts.length - 1) {
          deleteSelected(t, c, redraw, syncBar, showNotice);
        } else {
          /* double-clicking an endpoint resets it to 0 dB */
          const before = clonePts(pts);
          const cand = clonePts(pts);
          cand[hit].db = 0;
          commitEnvelope(t, c, before, cand, c.envelopeShape, 'Reset envelope point ' + c.name);
          syncBar();
          redraw();
        }
      } else {
        const ins = insertPointAt(x, y, w, hh, e.metaKey || e.ctrlKey || e.altKey);
        commitEnvelope(t, c, ins.before, ins.cand, c.envelopeShape, 'Add envelope point ' + c.name);
        syncBar();
        redraw();
      }
    });

    cv.addEventListener('keydown', (e) => {
      const pts = getPoints(c);
      if (e.key === 'Delete' || e.key === 'Backspace') {
        e.preventDefault();
        e.stopPropagation();
        deleteSelected(t, c, redraw, syncBar, showNotice);
      } else if (e.key === 'ArrowLeft') {
        e.preventDefault();
        e.stopPropagation();
        selectedClipId = c.id;
        selectedIdx = selectedIdx <= 0 ? pts.length - 1 : selectedIdx - 1;
        syncBar();
        redraw();
      } else if (e.key === 'ArrowRight') {
        e.preventDefault();
        e.stopPropagation();
        selectedClipId = c.id;
        selectedIdx = selectedIdx < 0 || selectedIdx >= pts.length - 1 ? 0 : selectedIdx + 1;
        syncBar();
        redraw();
      } else if ((e.key === 'ArrowUp' || e.key === 'ArrowDown') && selectedIdx >= 0 && selectedIdx < pts.length) {
        e.preventDefault();
        e.stopPropagation();
        const step = e.shiftKey ? 0.1 : 1.0;
        const delta = e.key === 'ArrowUp' ? step : -step;
        const before = clonePts(pts);
        const cand = clonePts(pts);
        cand[selectedIdx].db = HX.clamp(Math.round((cand[selectedIdx].db + delta) * 10) / 10, DB_MIN, DB_MAX);
        commitEnvelope(t, c, before, cand, c.envelopeShape, 'Nudge envelope point ' + c.name);
        syncBar();
        redraw();
      }
    });

    return { bar, readout, shapeSel, linearBtn, snapBtn, resetBtn, syncBar };
  }

  function deleteSelected(t, c, redraw, syncBar, showNotice) {
    const pts = getPoints(c);
    if (selectedClipId !== c.id || selectedIdx < 0 || selectedIdx >= pts.length) return false;
    if (pts.length <= 2) {
      if (showNotice) showNotice('Endpoints stay pinned; double-click to reset to 0 dB or click Reset.');
      return false;
    }
    const before = clonePts(pts);
    const cand = clonePts(pts);
    cand.splice(selectedIdx, 1);
    selectedIdx = Math.min(selectedIdx, cand.length - 1);
    commitEnvelope(t, c, before, cand, c.envelopeShape, 'Delete envelope point ' + c.name);
    if (syncBar) syncBar();
    if (redraw) redraw();
    return true;
  }

  function resetEnvelope(t, c, redraw, syncBar) {
    const dur = clipDurSec(c);
    const before = clonePts(getPoints(c));
    const flat = flatLine(dur);
    selectedClipId = c.id;
    selectedIdx = -1;
    commitEnvelope(t, c, before, flat, c.envelopeShape || 's_curve', 'Reset clip envelope ' + c.name);
    if (syncBar) syncBar();
    if (redraw) redraw();
    return flat;
  }

  function parseApiOpts(shapeOrOpts, c) {
    if (shapeOrOpts && typeof shapeOrOpts === 'object') {
      return {
        shape: shapeOrOpts.shape || (c && c.envelopeShape) || 's_curve',
        opts: shapeOrOpts,
      };
    }
    return {
      shape: shapeOrOpts || (c && c.envelopeShape) || 's_curve',
      opts: { guardrail: true },
    };
  }

  /* ── programmatic API for tests and regions.js ── */
  HX.envelope = {
    LINE_DB,
    MAX_SLOPE,
    S_PEAK,
    DB_MIN,
    DB_MAX,
    rate,
    shortest,
    sCurve,
    along,
    farthest,
    checkEnvelope,
    toEnginePoints,
    getPoints,
    getOriginal,
    remember,
    readLine,
    fromEnginePoints,
    commitEnvelope,
    op: opFor,
    deleteSelected,
    resetEnvelope,
    buildPresetPoints,
    draw,
    mount,
    setOriginal(c, pts) { originals[memoKey(c.id)] = clonePts(pts); },
    setSelected(clipId, idx) { selectedClipId = clipId; selectedIdx = idx; },
    getSelected() { return { clipId: selectedClipId, idx: selectedIdx }; },
    addPoint(t, c, pt, shapeOrOpts) {
      const dur = clipDurSec(c);
      const before = clonePts(getPoints(c));
      const cfg = parseApiOpts(shapeOrOpts, c);
      const cand = clonePts(before);
      cand.push({ t: HX.clamp(pt.t, 0, dur), db: pt.db });
      cand.sort((a, b) => a.t - b.t);
      const why = checkEnvelope(cand, getOriginal(c), cfg.shape, cfg.opts);
      if (why) return { ok: false, error: why };
      const op = commitEnvelope(t, c, before, cand, cfg.shape, 'Add envelope point ' + c.name);
      return { ok: true, op, points: c.envelope };
    },
    movePoint(t, c, idx, pt, shapeOrOpts) {
      const dur = clipDurSec(c);
      const before = clonePts(getPoints(c));
      if (idx < 0 || idx >= before.length) return { ok: false, error: 'Invalid point index.' };
      const cfg = parseApiOpts(shapeOrOpts, c);
      const cand = clonePts(before);
      cand[idx] = { t: HX.clamp(pt.t, 0, dur), db: pt.db };
      const why = checkEnvelope(cand, getOriginal(c), cfg.shape, cfg.opts);
      if (why) return { ok: false, error: why };
      const op = commitEnvelope(t, c, before, cand, cfg.shape, 'Move envelope point ' + c.name);
      return { ok: true, op, points: c.envelope };
    },
    deletePoint(t, c, idx, shapeOrOpts) {
      const before = clonePts(getPoints(c));
      if (before.length <= 2) return { ok: false, error: 'Cannot remove the last two endpoints; use Reset to return to 0 dB.' };
      if (idx < 0 || idx >= before.length) return { ok: false, error: 'Invalid point index.' };
      const cfg = parseApiOpts(shapeOrOpts, c);
      const cand = clonePts(before);
      cand.splice(idx, 1);
      const why = checkEnvelope(cand, getOriginal(c), cfg.shape, cfg.opts);
      if (why) return { ok: false, error: why };
      const op = commitEnvelope(t, c, before, cand, cfg.shape, 'Delete envelope point ' + c.name);
      return { ok: true, op, points: c.envelope };
    },
  };
})();
