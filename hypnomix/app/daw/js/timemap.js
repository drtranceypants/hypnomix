/* HypnoMix · tempo-map time helper (pure, no DOM).
   Converts between quarter-note beats, seconds, and 1-based bars across constant tempo segments,
   linear-in-beats tempo ramps, and time-signature (meter) changes.

   Ramp maths matches hypnomix/project/ardour_automation.py (_span / seconds) and the engine:
   a ramp from bpm0 to bpm1 over L quarter-note beats changes BPM linearly in beats:
     bpm(dq) = bpm0 + (bpm1 - bpm0) * (dq / L) = bpm0 * (1 + k * dq),  k = (bpm1 - bpm0) / (L * bpm0)
     dt(dq)  = (60 / (bpm0 * k)) * ln(1 + k * dq)
     dq(dt)  = expm1(bpm0 * k * dt / 60) / k
*/
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});
  const EPS = 1e-9;
  const TICKS = 1920;
  const MAX_LINES = 200000;

  function spanSec(bpm0, bpm1, len, dq) {
    if (Math.abs(bpm1 - bpm0) < EPS || len <= 0) return (dq * 60) / bpm0;
    const k = (bpm1 - bpm0) / (len * bpm0);
    return (60 / (bpm0 * k)) * Math.log1p(k * dq);
  }

  function invSpanBeat(bpm0, bpm1, len, dt) {
    if (Math.abs(bpm1 - bpm0) < EPS || len <= 0) return (dt * bpm0) / 60;
    const k = (bpm1 - bpm0) / (len * bpm0);
    return Math.expm1((bpm0 * k * dt) / 60) / k;
  }

  function buildMeters(rawMeters) {
    const list = [];
    if (Array.isArray(rawMeters)) {
      for (let i = 0; i < rawMeters.length; i++) {
        const m = rawMeters[i];
        if (!m) continue;
        /* a bar, a bar length or a note value that is not a finite number would make every later bar line NaN */
        const rawBar = m.bbt && typeof m.bbt.bar === 'number' ? m.bbt.bar : typeof m.bar === 'number' ? m.bar : 1;
        const bar = isFinite(rawBar) ? Math.max(1, Math.round(rawBar)) : 1;
        const d = Number(m.divisionsPerBar || m.beatsPerBar || m.num) || 4;
        const nv = Number(m.noteValue || m.denom) || 4;
        if (d > 0 && nv > 0 && isFinite(d) && isFinite(nv)) list.push({ bar: bar, divisionsPerBar: d, noteValue: nv });
      }
    }
    list.sort(function (a, b) { return a.bar - b.bar; });
    const dedup = [];
    for (let i = 0; i < list.length; i++) {
      if (dedup.length && dedup[dedup.length - 1].bar === list[i].bar) {
        dedup[dedup.length - 1] = list[i];
      } else {
        dedup.push(list[i]);
      }
    }
    if (!dedup.length || dedup[0].bar > 1) {
      dedup.unshift({ bar: 1, divisionsPerBar: 4, noteValue: 4 });
    }
    let startBeat = 0;
    return dedup.map(function (m, i) {
      if (i > 0) {
        const prev = dedup[i - 1];
        startBeat += (m.bar - prev.bar) * prev.divisionsPerBar * (4 / prev.noteValue);
      }
      const divQ = 4 / m.noteValue;
      return {
        bar: m.bar,
        startBeat: startBeat,
        divisionsPerBar: m.divisionsPerBar,
        noteValue: m.noteValue,
        divQ: divQ,
        barQ: m.divisionsPerBar * divQ
      };
    });
  }

  function meterAtBar(meters, bar) {
    let cur = meters[0];
    for (let i = 1; i < meters.length; i++) {
      if (meters[i].bar <= bar) cur = meters[i];
      else break;
    }
    return cur;
  }

  function meterAtBeat(meters, beat) {
    let cur = meters[0];
    for (let i = 1; i < meters.length; i++) {
      if (meters[i].startBeat <= beat + EPS) cur = meters[i];
      else break;
    }
    return cur;
  }

  function barToBeatFn(meters, bar) {
    const m = meterAtBar(meters, bar);
    return m.startBeat + (bar - m.bar) * m.barQ;
  }

  function beatToBarFn(meters, beat) {
    const m = meterAtBeat(meters, beat);
    return m.bar + (beat - m.startBeat) / m.barQ;
  }

  function pointBeat(p, meters) {
    if (p.bbt && typeof p.bbt.bar === 'number') {
      const m = meterAtBar(meters, p.bbt.bar);
      const b = typeof p.bbt.beat === 'number' ? p.bbt.beat : 1;
      const tick = typeof p.bbt.tick === 'number' ? p.bbt.tick : 0;
      return barToBeatFn(meters, p.bbt.bar) + (b - 1) * m.divQ + (tick / TICKS) * m.divQ;
    }
    if (typeof p.beat === 'number') return p.beat;
    if (typeof p.bar === 'number') return barToBeatFn(meters, p.bar);
    return 0;
  }

  function buildTempos(rawTempos, meters, fallbackBpm) {
    const pts = [];
    if (Array.isArray(rawTempos)) {
      for (let i = 0; i < rawTempos.length; i++) {
        const p = rawTempos[i];
        if (!p) continue;
        const bpm = Number(p.bpm);
        if (!(bpm > 0) || !isFinite(bpm)) continue;
        let bpmEnd = bpm;
        if (p.ramped !== false) {
          if (typeof p.bpmEnd === 'number' && p.bpmEnd > 0 && isFinite(p.bpmEnd)) bpmEnd = p.bpmEnd;
          else if (typeof p.bpm_end === 'number' && p.bpm_end > 0 && isFinite(p.bpm_end)) bpmEnd = p.bpm_end;
        }
        const beat = pointBeat(p, meters);
        if (!isFinite(beat)) continue;                 /* a point with no usable position would unsort the whole map */
        pts.push({ beat: Math.max(0, beat), bpm: bpm, bpmEnd: bpmEnd });   /* nothing starts before the session does */
      }
    }
    pts.sort(function (a, b) { return a.beat - b.beat; });
    const dedup = [];
    for (let i = 0; i < pts.length; i++) {
      if (dedup.length && Math.abs(dedup[dedup.length - 1].beat - pts[i].beat) < EPS) {
        dedup[dedup.length - 1] = pts[i];
      } else {
        dedup.push(pts[i]);
      }
    }
    if (!dedup.length) {
      dedup.push({ beat: 0, bpm: fallbackBpm, bpmEnd: fallbackBpm });
    } else if (dedup[0].beat > EPS) {
      dedup.unshift({ beat: 0, bpm: dedup[0].bpm, bpmEnd: dedup[0].bpm });
    }
    dedup[dedup.length - 1].bpmEnd = dedup[dedup.length - 1].bpm;

    const segs = [];
    let t = 0;
    for (let i = 0; i < dedup.length; i++) {
      const cur = dedup[i];
      const next = i + 1 < dedup.length ? dedup[i + 1] : null;
      const b0 = cur.beat;
      const b1 = next ? next.beat : Infinity;
      const len = next ? b1 - b0 : 0;
      const bpm0 = cur.bpm;
      const bpm1 = next ? cur.bpmEnd : cur.bpm;
      const dt = next ? spanSec(bpm0, bpm1, len, len) : Infinity;
      segs.push({ b0: b0, b1: b1, len: len, t0: t, t1: next ? t + dt : Infinity, bpm0: bpm0, bpm1: bpm1 });
      if (next) t += dt;
    }
    return segs;
  }

  HX.timemap = function (map, sampleRate) {
    const usable = function (v) { return typeof v === 'number' && v > 0 && isFinite(v); };
    const sr = usable(sampleRate) ? sampleRate : 48000;
    const sessionBpm = HX.S && HX.S.session && usable(HX.S.session.tempo) ? HX.S.session.tempo : 120;
    const fallbackBpm = map && usable(map.tempo) ? map.tempo : sessionBpm;
    const meters = buildMeters(map && map.meters);
    const segs = buildTempos(map && map.tempos, meters, fallbackBpm);

    function beatToSec(b) {
      if (b <= segs[0].b0) return (b - segs[0].b0) * 60 / segs[0].bpm0;
      let seg = segs[segs.length - 1];
      for (let i = 0; i < segs.length; i++) {
        if (b < segs[i].b1) { seg = segs[i]; break; }
      }
      return seg.t0 + spanSec(seg.bpm0, seg.bpm1, seg.len, b - seg.b0);
    }

    function secToBeat(s) {
      if (s <= segs[0].t0) return segs[0].b0 + ((s - segs[0].t0) * segs[0].bpm0) / 60;
      let seg = segs[segs.length - 1];
      for (let i = 0; i < segs.length; i++) {
        if (s < segs[i].t1) { seg = segs[i]; break; }
      }
      return seg.b0 + invSpanBeat(seg.bpm0, seg.bpm1, seg.len, s - seg.t0);
    }

    function barToBeat(bar) {
      return barToBeatFn(meters, bar);
    }

    function beatToBar(b) {
      return beatToBarFn(meters, b);
    }

    function bpmAt(beat) {
      if (beat <= segs[0].b0) return segs[0].bpm0;
      let seg = segs[segs.length - 1];
      for (let i = 0; i < segs.length; i++) {
        if (beat < segs[i].b1) { seg = segs[i]; break; }
      }
      if (Math.abs(seg.bpm1 - seg.bpm0) < EPS || seg.len <= 0) return seg.bpm0;
      return seg.bpm0 + (seg.bpm1 - seg.bpm0) * ((beat - seg.b0) / seg.len);
    }

    function gridLines(fromBeat, toBeat, pxPerBeat) {
      const lo = Math.max(0, Number(fromBeat) || 0);
      const hi = Number(toBeat) || 0;
      if (!isFinite(lo) || !isFinite(hi) || hi < lo) return [];   /* an open-ended range would never end */
      const ppb = typeof pxPerBeat === 'number' && pxPerBeat > 0 ? pxPerBeat : 16;
      const out = [];
      for (let mi = 0; mi < meters.length; mi++) {
        const m = meters[mi];
        const nextM = mi + 1 < meters.length ? meters[mi + 1] : null;
        const mEndBeat = nextM ? nextM.startBeat : Infinity;
        if (mEndBeat < lo - EPS) continue;
        if (m.startBeat > hi + EPS) break;

        const barPx = m.barQ * ppb;
        let barStep = 1;
        while (barPx * barStep < 28 && barStep < 64) barStep *= 2;
        const showBeats = barStep === 1 && m.divQ * ppb >= 16;
        const showSubs = showBeats && m.divQ * ppb >= 64;

        const firstBar = Math.max(m.bar, Math.floor(m.bar + (lo - m.startBeat) / m.barQ));
        const lastBar = nextM
          ? Math.min(nextM.bar - 1, Math.ceil(m.bar + (hi - m.startBeat) / m.barQ))
          : Math.ceil(m.bar + (hi - m.startBeat) / m.barQ);

        /* straight to the bars that are drawn (every barStep-th from the meter's first): a long session zoomed right
           out is as many steps as it has lines, not as many as it has bars */
        const startBar = barStep > 1 ? m.bar + Math.ceil((firstBar - m.bar) / barStep) * barStep : firstBar;
        for (let bar = startBar; bar <= lastBar; bar += barStep) {
          if (out.length >= MAX_LINES) return out;       /* more lines than any screen shows: stop, never hang the page */
          const offset = bar - m.bar;
          const b0 = m.startBeat + offset * m.barQ;
          if (b0 >= lo - EPS && b0 <= hi + EPS) {
            out.push({ beat: b0, sec: beatToSec(b0), bar: bar, beatInBar: 1, kind: 'bar' });
          }
          if (showBeats) {
            for (let d = 0; d < m.divisionsPerBar; d++) {
              const bd = b0 + d * m.divQ;
              if (d > 0 && bd >= lo - EPS && bd <= hi + EPS) {
                out.push({ beat: bd, sec: beatToSec(bd), bar: bar, beatInBar: d + 1, kind: 'beat' });
              }
              if (showSubs) {
                const bs = bd + m.divQ * 0.5;
                if (bs >= lo - EPS && bs <= hi + EPS) {
                  out.push({ beat: bs, sec: beatToSec(bs), bar: bar, beatInBar: d + 1.5, kind: 'sub' });
                }
              }
            }
          }
        }
      }
      return out;
    }

    return {
      sampleRate: sr,
      beatToSec: beatToSec,
      secToBeat: secToBeat,
      barToBeat: barToBeat,
      beatToBar: beatToBar,
      bpmAt: bpmAt,
      gridLines: gridLines,
      meterAtBar: function (bar) {
        const m = meterAtBar(meters, bar);
        return { bar: m.bar, divisionsPerBar: m.divisionsPerBar, noteValue: m.noteValue, divQ: m.divQ, barQ: m.barQ };
      }
    };
  };
})();
