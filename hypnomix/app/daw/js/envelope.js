/* HypnoMix · Clip gain envelope editor in the Clip view (over the selected audio clip's waveform).
   Points are stored in clip-relative seconds and dB ({ t, db }). There is no engine read tool for
   region envelope points (region_get_info only reports envelopeActive), so a page-side copy is kept
   per session and region after each write. Every gesture commits once on release via region_set_envelope
   with [sample_offset, linear_gain] pairs, shaped by a gentle raised-cosine S-curve by default, and
   checked against HypnoMix's smooth-automation rules (<= 3 dB from the clip's original line, < 7 dB/s). */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});
  const h = HX.h;

  const LINE_DB = 3.0;
  const MAX_SLOPE = 7.0;
  const S_PEAK = Math.PI / 2;
  const DB_MIN = -12.0;
  const DB_MAX = 6.0;
  const HIT_R = 8;
  const MEMO_KEY = 'hx.envelope';

  const memo = (() => {
    try { return JSON.parse(localStorage.getItem(MEMO_KEY) || '{}'); } catch (e) { return {}; }
  })();
  const originals = {};
  let selectedIdx = -1;
  let selectedClipId = null;

  function sessionName() {
    return HX.S && HX.S.session ? HX.S.session.name || '' : '';
  }
  function memoKey(clipId) {
    return sessionName() + '|' + clipId;
  }
  function clipDurSec(c) {
    if (c && typeof c.lenS === 'number' && HX.S && HX.S.session && HX.S.session.sampleRate) {
      return Math.max(0.01, c.lenS / HX.S.session.sampleRate);
    }
    if (HX.beatsToSec && c && typeof c.len === 'number') {
      return Math.max(0.01, HX.beatsToSec(c.len));
    }
    const bpm = (HX.S && HX.S.session && HX.S.session.tempo) || 120;
    return Math.max(0.01, ((c && c.len) || 4) * 60 / bpm);
  }
  function sampleRate() {
    return (HX.S && HX.S.session && HX.S.session.sampleRate) || 48000;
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
  function sCurve(pts) {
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
          db: a.db + (dv * (1 - Math.cos(Math.PI * f))) / 2,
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
  function checkEnvelope(pts, orig, shape) {
    const sh = shape || 's_curve';
    if (!pts || pts.length < 2) return 'A clip gain envelope needs at least two points.';
    for (let i = 1; i < pts.length; i++) {
      const a = pts[i - 1], b = pts[i];
      if (b.t <= a.t + 1e-6) {
        return 'Points must stay in time order without two values at the same instant.';
      }
      const r = rate(a.t, b.t, b.db - a.db, sh);
      if (r >= MAX_SLOPE) {
        const need = (shortest(b.db - a.db, sh) + 0.01).toFixed(2);
        return 'Move refused: ' + r.toFixed(1) + ' dB/s is too steep (stay under ' + MAX_SLOPE + ' dB/s; needs at least ' + need + ' s).';
      }
    }
    const f = farthest(pts, orig, sh);
    if (f && f.d > LINE_DB + 1e-6) {
      return 'Move refused: ' + (Math.round(f.d * 10) / 10).toFixed(1) + ' dB from the original line exceeds the ' + LINE_DB + ' dB limit.';
    }
    return '';
  }

  /* ── engine serialization: [sample_offset, linear_gain] ── */
  function toEnginePoints(pts, shape) {
    const sh = shape || 's_curve';
    const dense = sh === 'linear' ? clonePts(pts) : sCurve(pts);
    const sr = sampleRate();
    return dense.map((p) => [
      Math.max(0, Math.round(p.t * sr)),
      Math.round(HX.dbToGain(p.db) * 1000000) / 1000000,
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
         does not let the 3 dB limit drift from the line last saved */
      const kept = memo[k] && Array.isArray(memo[k].orig) && memo[k].orig.length >= 2 ? memo[k].orig : null;
      originals[k] = clonePts(kept || getPoints(c));
    }
    return originals[k];
  }
  function remember(c) {
    if (!c || !c.id) return;
    const k = memoKey(c.id);
    const orig = originals[k] || (memo[k] && memo[k].orig) || null;
    memo[k] = { points: clonePts(c.envelope || []), shape: c.envelopeShape || 's_curve' };
    if (orig) memo[k].orig = clonePts(orig);
    try { localStorage.setItem(MEMO_KEY, JSON.stringify(memo)); } catch (e) {}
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

  /* ── commit helper: one undo step and one region_set_envelope call per gesture ── */
  function commitEnvelope(t, c, beforePts, afterPts, shape, label) {
    const dur = clipDurSec(c);
    const sh = shape || c.envelopeShape || 's_curve';
    const next = normalizePts(afterPts, dur);
    const prev = normalizePts(beforePts, dur);
    c.envelope = next;
    c.envelopeShape = sh;
    c.envelopeActive = next.some((p) => Math.abs(p.db) > 1e-6);
    remember(c);
    const op = {
      trackId: t.id,
      param: 'regionEnvelope',
      key: c.id,
      before: { points: clonePts(prev), shape: sh, enginePoints: toEnginePoints(prev, sh) },
      after: { points: clonePts(next), shape: sh, enginePoints: toEnginePoints(next, sh) },
    };
    if (HX.commit) {
      HX.commit(label || ('Clip envelope ' + c.name), [op]);
    }
    return op;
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
      const label = (HX.fmtDb ? HX.fmtDb(p.db, true) : p.db.toFixed(1)) + ' dB · ' + p.t.toFixed(2) + ' s';
      ctx.font = '10px ' + mono;
      const tw = ctx.measureText(label).width + 10;
      const bx = HX.clamp(px + 8, 4, Math.max(4, w - tw - 4));
      const by = py > 22 ? py - 20 : py + 8;
      ctx.fillStyle = bg0;
      ctx.globalAlpha = 0.9;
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
    if (selectedClipId !== c.id) {
      selectedClipId = c.id;
      selectedIdx = -1;
    }

    const readout = h('span.clipd-env-readout.mono', { 'aria-live': 'polite' }, '0.0 dB');
    const shapeSel = h('button.btn.clipd-env-shape', {
      type: 'button',
      'data-info': 'Clip gain envelope curve shape: S-curve (default) or Linear',
      onclick: () => {
        const before = clonePts(getPoints(c));
        const nextShape = (c.envelopeShape || 's_curve') === 's_curve' ? 'linear' : 's_curve';
        const why = checkEnvelope(before, getOriginal(c), nextShape);
        if (why) { showRefusal(why); return; }
        commitEnvelope(t, c, before, before, nextShape, 'Clip envelope shape ' + c.name);
        syncBar();
        redraw();
      },
    }, '');
    const resetBtn = h('button.btn.clipd-env-reset', {
      type: 'button',
      'data-info': 'Reset clip gain envelope to a flat 0 dB line',
      onclick: () => resetEnvelope(t, c, redraw, syncBar),
    }, 'Reset');

    const bar = h('div.clipd-env-bar', null,
      h('span.clipd-env-title', null, 'Gain Envelope'),
      shapeSel,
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

    cv.tabIndex = 0;
    cv.setAttribute('role', 'application');
    cv.setAttribute('aria-label', 'Clip gain envelope for ' + c.name + ': click to add a point, drag to move, Delete to remove selected point');
    cv.dataset.info = 'Clip gain envelope · click to add a point, drag to move (<= 3 dB from original, < 7 dB/s), Delete removes selected point';

    function showRefusal(why) {
      readout.textContent = why;
      readout.classList.add('err');
      if (HX.toast) HX.toast(why, 4200);
    }
    function syncBar() {
      const sh = c.envelopeShape || 's_curve';
      shapeSel.textContent = sh === 's_curve' ? 'S-curve' : 'Linear';
      readout.classList.remove('err');
      const pts = getPoints(c);
      if (selectedIdx >= 0 && selectedIdx < pts.length) {
        const p = pts[selectedIdx];
        readout.textContent = (HX.fmtDb ? HX.fmtDb(p.db, true) : p.db.toFixed(1)) + ' dB @ ' + p.t.toFixed(2) + ' s';
      } else {
        readout.textContent = pts.length + ' pts · ' + (sh === 's_curve' ? 'S-curve' : 'Linear');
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

    let drag = null;
    cv.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      const rect = cv.getBoundingClientRect();
      const w = rect.width || cv.clientWidth || 1;
      const hh = rect.height || cv.clientHeight || 1;
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;
      cv.focus();
      const pts = getPoints(c);
      const before = clonePts(pts);
      const hit = hitPoint(x, y, w, hh);

      if (hit >= 0) {
        selectedClipId = c.id;
        selectedIdx = hit;
        drag = { idx: hit, before, moved: false, added: false };
      } else {
        const nt = Math.round(xToT(x, dur, w) * 1000) / 1000;
        const ndb = yToDb(y, hh);
        const cand = clonePts(pts);
        cand.push({ t: nt, db: ndb });
        cand.sort((a, b) => a.t - b.t);
        const idx = cand.findIndex((p) => p.t === nt && p.db === ndb);
        const why = checkEnvelope(cand, getOriginal(c), c.envelopeShape);
        if (why) {
          showRefusal(why);
          return;
        }
        c.envelope = cand;
        selectedClipId = c.id;
        selectedIdx = idx;
        drag = { idx, before, moved: true, added: true };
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
      const pts = getPoints(c);
      const idx = drag.idx;
      const prevT = idx > 0 ? pts[idx - 1].t + 0.01 : 0;
      const nextT = idx < pts.length - 1 ? pts[idx + 1].t - 0.01 : dur;
      const nt = (idx === 0) ? 0 : (idx === pts.length - 1) ? dur : HX.clamp(Math.round(xToT(x, dur, w) * 1000) / 1000, prevT, nextT);
      const ndb = yToDb(y, hh);
      pts[idx] = { t: nt, db: ndb };
      drag.moved = true;
      syncBar();
      redraw();
    });

    const finishDrag = () => {
      if (!drag) return;
      const d = drag;
      drag = null;
      const after = clonePts(getPoints(c));
      if (!d.moved) return;
      const why = checkEnvelope(after, getOriginal(c), c.envelopeShape);
      if (why) {
        c.envelope = clonePts(d.before);
        if (d.added) selectedIdx = -1;
        showRefusal(why);
        redraw();
        return;
      }
      commitEnvelope(t, c, d.before, after, c.envelopeShape, (d.added ? 'Add envelope point ' : 'Move envelope point ') + c.name);
      syncBar();
      redraw();
    };
    cv.addEventListener('pointerup', finishDrag);
    cv.addEventListener('pointercancel', () => {
      if (!drag) return;
      c.envelope = clonePts(drag.before);
      drag = null;
      syncBar();
      redraw();
    });

    cv.addEventListener('keydown', (e) => {
      const pts = getPoints(c);
      if (e.key === 'Delete' || e.key === 'Backspace') {
        e.preventDefault();
        e.stopPropagation();
        deleteSelected(t, c, redraw, syncBar, showRefusal);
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
        const step = e.shiftKey ? 0.1 : 0.5;
        const delta = e.key === 'ArrowUp' ? step : -step;
        const before = clonePts(pts);
        const cand = clonePts(pts);
        cand[selectedIdx].db = HX.clamp(Math.round((cand[selectedIdx].db + delta) * 10) / 10, DB_MIN, DB_MAX);
        const why = checkEnvelope(cand, getOriginal(c), c.envelopeShape);
        if (why) { showRefusal(why); return; }
        commitEnvelope(t, c, before, cand, c.envelopeShape, 'Nudge envelope point ' + c.name);
        syncBar();
        redraw();
      }
    });

    return { bar, readout, shapeSel, resetBtn, syncBar };
  }

  function deleteSelected(t, c, redraw, syncBar, showRefusal) {
    const pts = getPoints(c);
    if (selectedClipId !== c.id || selectedIdx < 0 || selectedIdx >= pts.length) return false;
    if (pts.length <= 2) {
      if (showRefusal) showRefusal('Cannot remove the last two endpoints; use Reset to return to 0 dB.');
      return false;
    }
    const before = clonePts(pts);
    const cand = clonePts(pts);
    cand.splice(selectedIdx, 1);
    const why = checkEnvelope(cand, getOriginal(c), c.envelopeShape);
    if (why) {
      if (showRefusal) showRefusal(why);
      return false;
    }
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

  /* ── programmatic API for tests and regions.js ── */
  HX.envelope = {
    LINE_DB,
    MAX_SLOPE,
    S_PEAK,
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
    commitEnvelope,
    deleteSelected,
    resetEnvelope,
    draw,
    mount,
    setOriginal(c, pts) { originals[memoKey(c.id)] = clonePts(pts); },
    setSelected(clipId, idx) { selectedClipId = clipId; selectedIdx = idx; },
    getSelected() { return { clipId: selectedClipId, idx: selectedIdx }; },
    addPoint(t, c, pt, shape) {
      const dur = clipDurSec(c);
      const before = clonePts(getPoints(c));
      const sh = shape || c.envelopeShape || 's_curve';
      const cand = clonePts(before);
      cand.push({ t: HX.clamp(pt.t, 0, dur), db: pt.db });
      cand.sort((a, b) => a.t - b.t);
      const why = checkEnvelope(cand, getOriginal(c), sh);
      if (why) return { ok: false, error: why };
      const op = commitEnvelope(t, c, before, cand, sh, 'Add envelope point ' + c.name);
      return { ok: true, op, points: c.envelope };
    },
    movePoint(t, c, idx, pt, shape) {
      const dur = clipDurSec(c);
      const before = clonePts(getPoints(c));
      if (idx < 0 || idx >= before.length) return { ok: false, error: 'Invalid point index.' };
      const sh = shape || c.envelopeShape || 's_curve';
      const cand = clonePts(before);
      cand[idx] = { t: HX.clamp(pt.t, 0, dur), db: pt.db };
      const why = checkEnvelope(cand, getOriginal(c), sh);
      if (why) return { ok: false, error: why };
      const op = commitEnvelope(t, c, before, cand, sh, 'Move envelope point ' + c.name);
      return { ok: true, op, points: c.envelope };
    },
    deletePoint(t, c, idx, shape) {
      const before = clonePts(getPoints(c));
      if (before.length <= 2) return { ok: false, error: 'Cannot remove the last two endpoints; use Reset to return to 0 dB.' };
      if (idx < 0 || idx >= before.length) return { ok: false, error: 'Invalid point index.' };
      const sh = shape || c.envelopeShape || 's_curve';
      const cand = clonePts(before);
      cand.splice(idx, 1);
      const why = checkEnvelope(cand, getOriginal(c), sh);
      if (why) return { ok: false, error: why };
      const op = commitEnvelope(t, c, before, cand, sh, 'Delete envelope point ' + c.name);
      return { ok: true, op, points: c.envelope };
    },
  };
})();
