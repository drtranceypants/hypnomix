/* HypnoMix · manual crossfades between touching or overlapping clips in the Arrangement.

   When two audio clips on one track overlap or touch, a crossfade handle appears at the seam.
   Dragging it sets the left clip's fade-out and the right clip's fade-in over the same span
   with matching shapes (equal-power / constant_power by default). Clicking the handle opens a
   small shape picker; ⌥⌘F applies the default 10 ms crossfade (matching take comping's takes.js).
   Where clips only touch, neither clip is extended: the crossfade sits inside both clips' edges,
   shortening the request to what fits and saying so. On vocal tracks, a one-line note reminds
   that the Review scan's comp-edges check can confirm the seam does not cover a word's first consonant.

   Engine undo: the engine has no batch crossfade tool, so setting a crossfade sends two
   region_set_fades calls (2 engine undo steps), grouped into one page history entry so ⌘Z
   undoes both together. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;

  const DEFAULT_MS = 10;                  /* same default as take comping (takes.js:16) */
  const TOUCH_EPS = 1e-4;                 /* beats: handles sample-rounding on touching clips */
  const DEFAULT_SHAPE = 'constant_power';
  const SHAPES = [
    { id: 'constant_power', label: 'Equal power' },
    { id: 'linear',         label: 'Linear' },
    { id: 'fast',           label: 'Fast' },
    { id: 'slow',           label: 'Slow' },
    { id: 'symmetric',      label: 'Symmetric' },
  ];
  const SHAPE_IDS = SHAPES.map((s) => s.id);
  const VOCAL_NOTE = 'Vocal track: the Review scan’s comp-edges check can confirm the seam does not cover a word’s first consonant.';

  const XF = (HX.xfade = {
    DEFAULT_MS,
    DEFAULT_SHAPE,
    SHAPES,
    SHAPE_IDS,
    VOCAL_NOTE,
    shape: DEFAULT_SHAPE,
  });

  const validShape = (s) => (SHAPE_IDS.includes(s) ? s : DEFAULT_SHAPE);
  const shapeLabel = (s) => SHAPES.find((x) => x.id === validShape(s)).label;
  XF.shapeLabel = shapeLabel;
  /* a length the engine can take: a finite number that is not negative (a missing or broken value counts as none) */
  const num = (v) => (typeof v === 'number' && Number.isFinite(v) && v > 0 ? v : 0);
  const bpm = () => num(S.session && S.session.tempo) || 120;
  const msToBeats = (ms) => {
    const b = HX.secToBeats ? HX.secToBeats(ms / 1000) : NaN;
    return Number.isFinite(b) && b >= 0 ? b : (ms / 1000) * bpm() / 60;      /* no tempo map yet: the session's tempo */
  };
  const beatsToMs = (b) => {
    const sec = HX.beatsToSec ? HX.beatsToSec(b) : NaN;
    return (Number.isFinite(sec) ? sec : b * 60 / bpm()) * 1000;
  };

  XF.isVocal = function (t) {
    if (!t) return false;
    if (t.role === 'vocal') return true;
    return /\b(vox|vocal|vocals|lead|harmony|backing|bgv)\b/i.test(t.name || '');
  };

  /* Find all touching or overlapping adjacent audio clip pairs on a track. */
  XF.pairs = function (t) {
    if (!t || !t.clips || t.clips.length < 2) return [];
    const audio = t.clips.filter((c) => c && c.kind === 'audio' && Number.isFinite(c.start) && Number.isFinite(c.len)).slice().sort((a, b) => a.start - b.start || (a.start + a.len) - (b.start + b.len));
    const out = [];
    for (let i = 0; i < audio.length - 1; i++) {
      const left = audio[i], right = audio[i + 1];
      const lEnd = left.start + left.len, rStart = right.start, rEnd = right.start + right.len;
      if (rEnd <= lEnd + TOUCH_EPS) continue;     /* right is completely inside left */
      const gap = rStart - lEnd;
      if (gap > TOUCH_EPS) continue;              /* separated: no crossfade handle */
      const overlap = gap < -TOUCH_EPS ? lEnd - rStart : 0;
      const kind = overlap > 0 ? 'overlap' : 'touch';
      const center = overlap > 0 ? (rStart + lEnd) / 2 : lEnd;
      out.push({ track: t, left, right, kind, overlap, center });
    }
    return out;
  };

  /* Maximum crossfade length (in beats) that fits inside both clips without extending either. */
  XF.maxLength = function (left, right) {
    if (!left || !right) return 0;
    const availL = Math.max(0, num(left.len) - num(left.fadeIn));
    const availR = Math.max(0, num(right.len) - num(right.fadeOut));
    return Math.max(0, Math.min(availL, availR));
  };

  /* Build the two regionFades ops for a crossfade of lenBeats with shape. */
  XF.buildOps = function (track, left, right, lenBeats, shape) {
    const sh = validShape(shape || XF.shape);
    const req = num(lenBeats);                    /* a length that is not a number would reach the engine as NaN */
    const maxB = XF.maxLength(left, right);
    const clamped = Math.min(req, maxB);
    const shortened = req > maxB + 1e-9;
    const opL = {
      trackId: track.id,
      param: 'regionFades',
      key: left.id,
      before: { fin: left.fadeIn || 0, fout: left.fadeOut || 0, shapeIn: left.fadeInShape, shapeOut: left.fadeOutShape },
      after:  { fin: left.fadeIn || 0, fout: clamped, shapeIn: left.fadeInShape, shapeOut: sh },
    };
    const opR = {
      trackId: track.id,
      param: 'regionFades',
      key: right.id,
      before: { fin: right.fadeIn || 0, fout: right.fadeOut || 0, shapeIn: right.fadeInShape, shapeOut: right.fadeOutShape },
      after:  { fin: clamped, fout: right.fadeOut || 0, shapeIn: sh, shapeOut: right.fadeOutShape },
    };
    return { ops: [opL, opR], lenBeats: clamped, shape: sh, shortened, maxBeats: maxB };
  };

  /* Apply a crossfade as one page history entry (2 engine undo steps). */
  XF.apply = function (track, left, right, lenBeats, shape) {
    const res = XF.buildOps(track, left, right, lenBeats, shape);
    const ms = Math.round(beatsToMs(res.lenBeats));
    const label = 'Crossfade ' + left.name + ' / ' + right.name + ' (' + ms + ' ms, ' + shapeLabel(res.shape) + ')';
    HX.commit(label, res.ops);
    const vocal = XF.isVocal(track);
    if (res.shortened) {
      const msg = 'Crossfade shortened to ' + ms + ' ms to fit inside the clips' + (vocal ? ' · ' + VOCAL_NOTE : '');
      HX.toast && HX.toast(msg, 4200);
    } else if (vocal) {
      HX.toast && HX.toast('Crossfade ' + ms + ' ms · ' + VOCAL_NOTE, 4200);
    }
    return Object.assign(res, { vocal, label });
  };

  /* ⌥⌘F: crossfade the selected clip with its touching/overlapping neighbour at default 10 ms. */
  function selectedPair(what) {
    const f = S.ui.clipId && HX.findClip(S.ui.clipId);
    if (!f) { HX.toast && HX.toast('Select a clip to ' + what); return null; }
    const pairs = XF.pairs(f.track);
    const pair = pairs.find((p) => p.left.id === f.clip.id) || pairs.find((p) => p.right.id === f.clip.id);
    if (!pair) { HX.toast && HX.toast('No touching or overlapping neighbour clip to crossfade'); return null; }
    return pair;
  }
  XF.shortcut = function () {
    const pair = selectedPair('crossfade');
    return pair && XF.apply(pair.track, pair.left, pair.right, msToBeats(DEFAULT_MS), XF.shape);
  };
  /* ⇧⌥⌘F: the shape picker for the selected clip's crossfade, by keyboard (at(pair) gives the screen point) */
  XF.pickShape = function (at) {
    const pair = selectedPair('choose its crossfade shape');
    if (!pair) return null;
    const pt = at ? at(pair) : { x: window.innerWidth / 2, y: window.innerHeight / 3 };
    openPopover(pair, pt.x, pt.y);
    return pair;
  };

  /* ── Arrangement canvas hooks ── */
  /* at the foot of the seam: the top corners keep each clip's own fade handles (a split or a comp edit leaves
     touching clips with short fades, whose handles sit right at the seam) */
  function handleXY(pair, row, X) {
    const hh = row.hgt - 2;
    return { x: X(pair.center), y: row.y + 1 + hh - 7 };
  }

  XF.drawTrack = function (ctx, row, g) {
    const { X, w, colors } = g;
    const pairs = XF.pairs(row.t);
    if (!pairs.length) return;
    const emu = (HX.emulator && typeof HX.emulator.get === 'function')
      ? HX.emulator.get()
      : (typeof document !== 'undefined' && document.documentElement && document.documentElement.dataset && document.documentElement.dataset.emulator) || 'default';
    const hh = row.hgt - 2, head = hh > 34 ? 12 : 0, by = row.y + 1 + head, bh = hh - head;
    for (const p of pairs) {
      const pt = handleXY(p, row, X);
      if (pt.x < -12 || pt.x > w + 12) continue;
      const leftFade = Math.min(p.left.len || 0, Math.max(0, p.left.fadeOut || 0));
      const rightFade = Math.min(p.right.len || 0, Math.max(0, p.right.fadeIn || 0));
      const minFadePx = Math.min(leftFade, rightFade) * S.ui.zoom;
      if (minFadePx > 2) {
        const lEnd = p.left.start + p.left.len;
        const rEnd = p.right.start + p.right.len;
        const b0 = p.overlap > 0
          ? Math.max(p.left.start, p.right.start)
          : Math.max(p.left.start, p.center - leftFade);
        const b1 = p.overlap > 0
          ? Math.min(lEnd, p.right.start + Math.max(p.overlap, rightFade, leftFade))
          : Math.min(rEnd, p.center + rightFade);
        const x0 = X(b0), x1 = X(b1);
        if (x1 - x0 > 2) {
          ctx.save();
          ctx.strokeStyle = colors['--acc'];
          ctx.lineWidth = 1.2;
          ctx.beginPath();
          ctx.moveTo(x0, by); ctx.lineTo(x1, by + bh);
          ctx.moveTo(x0, by + bh); ctx.lineTo(x1, by);
          ctx.stroke();
          ctx.restore();
        }
      }
      /* diamond handle at the seam: show on hover or selection across all views for a calm, uncluttered timeline */
      if (emu === 'gb') continue;
      const hovered = !!(HX.arrange && (HX.arrange.hover === p.left.id || HX.arrange.hover === p.right.id));
      const selected = !!(HX.S && HX.S.ui && (HX.S.ui.clipId === p.left.id || HX.S.ui.clipId === p.right.id));
      if (!hovered && !selected) continue;
      ctx.save();
      ctx.fillStyle = colors['--acc'];
      ctx.strokeStyle = colors['--bg0'];
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(pt.x, pt.y - 5);
      ctx.lineTo(pt.x + 5, pt.y);
      ctx.lineTo(pt.x, pt.y + 5);
      ctx.lineTo(pt.x - 5, pt.y);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
      ctx.restore();
    }
  };

  XF.hitAt = function (row, x, y, g) {
    if (!row || row.lane || row.autoLane || row.tempoLane) return null;
    const pairs = XF.pairs(row.t);
    for (const p of pairs) {
      const pt = handleXY(p, row, g.X);
      if (Math.abs(x - pt.x) <= 7 && Math.abs(y - pt.y) <= 7) return { row, c: p.left, zone: 'xfade', pair: p, beat: g.B(x) };
    }
    return null;
  };

  XF.info = function (hit) {
    const p = hit.pair;
    const curMs = Math.round(beatsToMs(Math.min(p.left.fadeOut || 0, p.right.fadeIn || 0)));
    const base = 'Crossfade ' + p.left.name + ' / ' + p.right.name + ' (' + curMs + ' ms) · drag to set length · click for shape (⇧⌥⌘F) · ⌥⌘F = 10 ms';
    return XF.isVocal(p.track) ? base + ' · ' + VOCAL_NOTE : base;
  };

  /* Dragging the crossfade handle sets both clips' fade lengths; clicking opens the shape popover. */
  XF.pointerDown = function (e, hit, g) {
    const { rect, B, lanesWrap } = g;
    const p = hit.pair;
    const beforeL = { fin: p.left.fadeIn || 0, fout: p.left.fadeOut || 0, shapeIn: p.left.fadeInShape, shapeOut: p.left.fadeOutShape };
    const beforeR = { fin: p.right.fadeIn || 0, fout: p.right.fadeOut || 0, shapeIn: p.right.fadeInShape, shapeOut: p.right.fadeOutShape };
    const opL = { trackId: p.track.id, param: 'regionFades', key: p.left.id };
    const opR = { trackId: p.track.id, param: 'regionFades', key: p.right.id };
    const sh = validShape(p.left.fadeOutShape || p.right.fadeInShape || XF.shape);
    const maxB = XF.maxLength(p.left, p.right);
    let moved = false, lastReq = 0, lastClamped = 0;

    try { lanesWrap.setPointerCapture(e.pointerId); } catch (_) { /* the pointer is already gone: the drag still ends on pointerup */ }
    let done = false;
    const mv = (ev) => {
      if (Math.abs(ev.clientX - e.clientX) > 3) moved = true;
      if (!moved) return;
      const b = B(ev.clientX - rect.left);
      if (!Number.isFinite(b)) return;
      lastReq = Math.abs(b - p.center) * 2;
      lastClamped = Math.min(lastReq, maxB);
      HX.setLocal(opL, { fin: beforeL.fin, fout: lastClamped, shapeIn: beforeL.shapeIn, shapeOut: sh });
      HX.setLocal(opR, { fin: lastClamped, fout: beforeR.fout, shapeIn: sh, shapeOut: beforeR.shapeOut });
      HX.arrange.dirty = true;
    };
    const up = (ev) => {
      if (done) return;
      done = true;
      lanesWrap.removeEventListener('pointermove', mv);
      lanesWrap.removeEventListener('pointerup', up);
      lanesWrap.removeEventListener('pointercancel', up);
      lanesWrap.removeEventListener('lostpointercapture', up);
      if (!moved) { if (!ev || ev.type === 'pointerup') openPopover(p, e.clientX, e.clientY); return; }
      const ms = Math.round(beatsToMs(lastClamped));
      const ops = [
        Object.assign({}, opL, { before: beforeL, after: { fin: beforeL.fin, fout: lastClamped, shapeIn: beforeL.shapeIn, shapeOut: sh } }),
        Object.assign({}, opR, { before: beforeR, after: { fin: lastClamped, fout: beforeR.fout, shapeIn: sh, shapeOut: beforeR.shapeOut } }),
      ];
      HX.commit('Crossfade ' + p.left.name + ' / ' + p.right.name + ' (' + ms + ' ms, ' + shapeLabel(sh) + ')', ops);
      const vocal = XF.isVocal(p.track);
      if (lastReq > maxB + 1e-9) {
        HX.toast && HX.toast('Crossfade shortened to ' + ms + ' ms to fit inside the clips' + (vocal ? ' · ' + VOCAL_NOTE : ''), 4200);
      } else if (vocal) {
        HX.toast && HX.toast('Crossfade ' + ms + ' ms · ' + VOCAL_NOTE, 4200);
      }
    };
    lanesWrap.addEventListener('pointermove', mv);
    lanesWrap.addEventListener('pointerup', up);
    lanesWrap.addEventListener('pointercancel', up);
    /* the capture can end with no pointerup (the window loses the pointer): without this the handle would keep
       following the mouse */
    lanesWrap.addEventListener('lostpointercapture', up);
  };

  /* open, the picker counts as a modal (HX.modalOpen: the page's keys wait), so a click anywhere else closes it */
  let pop = null;
  let popBack = null;                     /* what had the keyboard before the picker opened */
  const outside = (ev) => { if (pop && !pop.contains(ev.target)) closePopover(); };
  /* Escape closes the picker wherever the keyboard is (a click on its title leaves the focus outside it, and the
     page's own keys wait while it is open) */
  const escKey = (ev) => {
    if (!pop || ev.key !== 'Escape') return;
    ev.preventDefault(); ev.stopPropagation();
    closePopover(true);
  };
  function closePopover(refocus) {
    document.removeEventListener('pointerdown', outside, true);
    document.removeEventListener('keydown', escKey, true);
    const back = popBack; popBack = null;
    if (pop) {
      pop.remove(); pop = null;
      if (refocus === true && back && back.isConnected && typeof back.focus === 'function') { try { back.focus({ preventScroll: true }); } catch (_) { /* gone */ } }
    }
  }
  function openPopover(pair, cx, cy) {
    closePopover();
    const curShape = validShape(pair.left.fadeOutShape || pair.right.fadeInShape || XF.shape);
    const curLen = Math.min(num(pair.left.fadeOut), num(pair.right.fadeIn)) || msToBeats(DEFAULT_MS);
    const was = document.activeElement;
    const sel = h('select', { 'aria-label': 'Crossfade shape', style: { background: 'var(--bg0)', color: 'var(--tx0)', border: '1px solid var(--line2)', borderRadius: 'var(--r2)', height: '24px' } },
      ...SHAPES.map((s) => h('option', { value: s.id, selected: s.id === curShape }, s.label)));
    const note = XF.isVocal(pair.track) ? h('p', { className: 'xfade-note', style: { margin: '4px 0 0', fontSize: 'var(--fs-xs)', color: 'var(--tx2)' } }, VOCAL_NOTE) : null;
    const applyBtn = h('button.btn.primary', { type: 'button', onclick: () => {
      const shape = sel.value;
      closePopover(true);
      /* the session can change under an open picker (another project, an undo): fades for clips that are gone would
         be sent to the engine for nothing */
      const there = (c) => !HX.findClip || !!HX.findClip(c.id);
      if (!there(pair.left) || !there(pair.right)) { HX.toast && HX.toast('Those clips are no longer in the session, so no crossfade was made'); return; }
      XF.shape = shape; XF.apply(pair.track, pair.left, pair.right, curLen, shape);
    } }, 'Apply');
    const closeBtn = h('button.btn', { type: 'button', onclick: () => closePopover(true) }, 'Close');
    pop = h('div.connect-pop.xfade-pop', { role: 'dialog', 'aria-label': 'Crossfade shape', style: { top: Math.min(window.innerHeight - 160, cy + 8) + 'px', left: Math.min(window.innerWidth - 260, Math.max(8, cx - 80)) + 'px', width: '240px' } },
      h('b', { style: { color: 'var(--tx0)' } }, 'Crossfade: ' + pair.left.name + ' / ' + pair.right.name),
      sel,
      note,
      h('div.row', null, closeBtn, applyBtn));
    pop.addEventListener('keydown', (e) => { e.stopPropagation(); if (e.key === 'Escape') closePopover(true); });
    document.body.append(pop);
    popBack = was && was !== document.body ? was : null;
    document.addEventListener('pointerdown', outside, true);
    document.addEventListener('keydown', escKey, true);
    sel.focus();
  }
})();
