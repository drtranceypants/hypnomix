/* Hypnomix · Arrangement view. Lanes are one canvas (redrawn only when something changes);
   the playhead is a 1px element moved with transform every frame. Track headers sit on the right, as in Live. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h, TV = HX.tv;
  const GAP = 6, TOP_SEC = 18, TOP_BAR = 20;
  let showOverview = false;
  try { showOverview = localStorage.getItem('hx.arrange.overview') === '1'; } catch (_) {}
  let TOP_OVW = showOverview ? 14 : 0;
  let TOP_H = TOP_OVW + TOP_SEC + TOP_BAR;
  let arrTopEl = null;
  const syncOverviewClass = () => {
    if (typeof document !== 'undefined' && document.documentElement) {
      if (document.documentElement.classList) {
        document.documentElement.classList.toggle('show-arr-overview', showOverview);
      }
      if (document.documentElement.style && document.documentElement.style.setProperty) {
        document.documentElement.style.setProperty('--arr-ruler-h', TOP_H + 'px');
      }
    }
    if (arrTopEl && arrTopEl.style && arrTopEl.style.setProperty) {
      arrTopEl.style.setProperty('--arr-ruler-h', TOP_H + 'px');
    }
  };
  syncOverviewClass();
  HX.getArrangeOverview = () => showOverview;
  HX.setArrangeOverview = (on) => {
    showOverview = !!on;
    TOP_OVW = showOverview ? 14 : 0;
    TOP_H = TOP_OVW + TOP_SEC + TOP_BAR;
    try { localStorage.setItem('hx.arrange.overview', showOverview ? '1' : '0'); } catch (_) {}
    syncOverviewClass();
    A.dirty = true;
    return showOverview;
  };
  const A = (HX.arrange = {});
  /* Every change to what the lanes show asks for a redraw by setting HX.arrange.dirty (here and in takes.js,
     automation.js, groups.js, chord_track.js …), so a set is also the signal that the row layout may have changed:
     it bumps rowsGen, which retires the cached rows(). A clip drag holds the layout (A._rowsHold) while it runs, since
     moving or trimming a clip never changes a row. */
  let arrDirty = true, rowsGen = 0;
  Object.defineProperty(A, 'dirty', {
    configurable: true,
    enumerable: true,
    get() { return arrDirty; },
    set(v) { arrDirty = v; if (v && !A._rowsHold) rowsGen++; if (v && typeof HX.wakeFrame === 'function') HX.wakeFrame(); },
  });
  function getEmulator() {
    return (HX.emulator && typeof HX.emulator.get === 'function')
      ? HX.emulator.get()
      : ((typeof document !== 'undefined' && document.documentElement && document.documentElement.dataset && document.documentElement.dataset.emulator) || 'default');
  }
  function makeSvg(w, hgt, viewBox, shapes, cls) {
    if (typeof document === 'undefined' || !document.createElementNS) {
      return h('span' + (cls ? '.' + cls : ''), { 'aria-hidden': 'true' });
    }
    const NS = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('width', String(w));
    svg.setAttribute('height', String(hgt));
    svg.setAttribute('viewBox', viewBox);
    svg.setAttribute('aria-hidden', 'true');
    if (cls) svg.setAttribute('class', cls);
    for (let i = 0; i < shapes.length; i++) {
      const node = document.createElementNS(NS, shapes[i][0]);
      const attrs = shapes[i][1];
      for (const k in attrs) node.setAttribute(k, String(attrs[k]));
      svg.appendChild(node);
    }
    return svg;
  }
  function isDrumTrack(t) {
    if (!t) return false;
    const nm = String(t.name || '') + ' ' + String(t.role || '');
    return /\b(drum|drums|drummer|kick|snare|hat|hihat|perc|percussion|kit|beat|808|909)\b/i.test(nm);
  }
  function emuTrackIcon(emu, t) {
    const nm = String((t && t.name) || '') + ' ' + String((t && t.role) || '');
    if (emu === 'logic') {
      let shapes;
      if (t && t.isMaster) {
        shapes = [
          ['circle', { cx: 4.5, cy: 6, r: 2.7, fill: 'none', stroke: 'currentColor', 'stroke-width': 1.2 }],
          ['circle', { cx: 7.5, cy: 6, r: 2.7, fill: 'none', stroke: 'currentColor', 'stroke-width': 1.2 }],
        ];
      } else if (t && t.isReturn) {
        shapes = [
          ['path', { d: 'M2 8h6l-2-2m2 2-2 2M2 4h8', fill: 'none', stroke: 'currentColor', 'stroke-width': 1.2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }],
        ];
      } else if (t && t.kind === 'midi') {
        shapes = [
          ['rect', { x: 1.5, y: 2, width: 9, height: 8, rx: 1, fill: 'none', stroke: 'currentColor', 'stroke-width': 1.1 }],
          ['path', { d: 'M4.5 2v4.5M7.5 2v4.5', stroke: 'currentColor', 'stroke-width': 1.4 }],
        ];
      } else {
        shapes = [
          ['path', { d: 'M1.5 6h1.6l1.1-3.5 1.6 7 1.5-5.2 1.1 1.7h2.1', fill: 'none', stroke: 'currentColor', 'stroke-width': 1.2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }],
        ];
      }
      return h('span.emu-logic-icon', { 'aria-hidden': 'true' }, makeSvg(12, 12, '0 0 12 12', shapes));
    }
    if (emu === 'gb') {
      let shapes;
      if (t.isMaster) {
        shapes = [
          ['path', { d: 'M3 5.5h2.8L9.5 2.5v11L5.8 10.5H3z', fill: 'none', stroke: 'currentColor', 'stroke-width': 1.3, 'stroke-linejoin': 'round' }],
          ['path', { d: 'M11.6 5.2a3.6 3.6 0 0 1 0 5.6M13.3 3.5a6 6 0 0 1 0 9', fill: 'none', stroke: 'currentColor', 'stroke-width': 1.2, 'stroke-linecap': 'round' }],
        ];
      } else if (/\b(drum|kit|perc|808|beat|kick|snare|hat)s?\b/i.test(t.name || '') || isDrumTrack(t)) {
        shapes = [
          ['ellipse', { cx: 8, cy: 5.5, rx: 5.5, ry: 2.2, fill: 'none', stroke: 'currentColor', 'stroke-width': 1.3 }],
          ['path', { d: 'M2.5 5.5v5c0 1.2 2.5 2.2 5.5 2.2s5.5-1 5.5-2.2v-5M5 7.5v4.6M11 7.5v4.6', fill: 'none', stroke: 'currentColor', 'stroke-width': 1.2 }],
        ];
      } else if (/\b(vox|vocal|voice|sing|mic|rap|choir|harm|harmony|harmonies|backing|adlib)s?\b/i.test(t.name || '')) {
        shapes = [
          ['rect', { x: 5.5, y: 2, width: 5, height: 7, rx: 2.5, fill: 'none', stroke: 'currentColor', 'stroke-width': 1.3 }],
          ['path', { d: 'M3.5 7.5a4.5 4.5 0 0 0 9 0M8 12v2.2M5.5 14.2h5', fill: 'none', stroke: 'currentColor', 'stroke-width': 1.3, 'stroke-linecap': 'round' }],
        ];
      } else if (/\b(guit(?:ar)?|bass(?:es)?|sub|pluck|strum|acoustic)s?\b/i.test(t.name || '')) {
        shapes = [
          ['path', { d: 'M12.2 1.8l2 2-1.5 1.5-2-2zM10.9 4.5L7.6 7.8', fill: 'none', stroke: 'currentColor', 'stroke-width': 1.3, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }],
          ['path', { d: 'M7.8 7.5c-1.1-.7-2.6-.5-3.4.5-.6.8-.5 1.7-.9 2.3-.5.7-1.6.9-1.9 2-.3 1.2.6 2.3 1.8 2.4 1.2.1 2.2-.7 2.8-1.6.5-.7 1.4-.9 2-1.7.8-1 .7-2.9-.4-3.9z', fill: 'none', stroke: 'currentColor', 'stroke-width': 1.25, 'stroke-linejoin': 'round' }],
          ['circle', { cx: 5.1, cy: 11.1, r: 1, fill: 'currentColor' }],
        ];
      } else {
        shapes = [
          ['rect', { x: 2, y: 3.5, width: 12, height: 9, rx: 1.4, fill: 'none', stroke: 'currentColor', 'stroke-width': 1.3 }],
          ['path', { d: 'M5 3.5v5M8 3.5v5M11 3.5v5', stroke: 'currentColor', 'stroke-width': 1.5 }],
        ];
      }
      return h('span.emu-gb-icon', { 'aria-hidden': 'true' }, makeSvg(16, 16, '0 0 16 16', shapes));
    }
    return null;
  }
  function emuGbMuteSvg() {
    return makeSvg(12, 12, '0 0 12 12', [
      ['path', { d: 'M2 4.5h2.2L7 2.2v7.6L4.2 7.5H2z', fill: 'currentColor' }],
      ['path', { d: 'M8.6 4.1a2.6 2.6 0 0 1 0 3.8M10 2.7a4.5 4.5 0 0 1 0 6.6', fill: 'none', stroke: 'currentColor', 'stroke-width': 1.15, 'stroke-linecap': 'round' }],
    ]);
  }
  function emuGbSoloSvg() {
    return makeSvg(12, 12, '0 0 12 12', [
      ['path', { d: 'M2.2 6.8a3.8 3.8 0 0 1 7.6 0', fill: 'none', stroke: 'currentColor', 'stroke-width': 1.25, 'stroke-linecap': 'round' }],
      ['rect', { x: 1.5, y: 6.3, width: 2.1, height: 3.5, rx: 0.9, fill: 'currentColor' }],
      ['rect', { x: 8.4, y: 6.3, width: 2.1, height: 3.5, rx: 0.9, fill: 'currentColor' }],
    ]);
  }
  function roundRectPath(ctx, x, y, w, hgt, r) {
    const rad = Math.min(r, w / 2, hgt / 2);
    if (rad <= 0) { ctx.rect(x, y, w, hgt); return; }
    ctx.moveTo(x + rad, y);
    ctx.arcTo(x + w, y, x + w, y + hgt, rad);
    ctx.arcTo(x + w, y + hgt, x, y + hgt, rad);
    ctx.arcTo(x, y + hgt, x, y, rad);
    ctx.arcTo(x, y, x + w, y, rad);
    ctx.closePath();
  }
  function toggleInputMonitor(t) {
    if (!t || t.isMaster || t.isReturn) return;
    const cur = String(t.monitor || 'auto').toLowerCase();
    const isIn = cur === 'input' || cur === 'in';
    const next = isIn ? 'auto' : 'input';
    if (HX.cueMon && typeof HX.cueMon.setTrackMonitor === 'function') {
      HX.cueMon.setTrackMonitor(t, next).then(() => syncHeader(t)).catch((err) => {
        if (HX.toast) HX.toast('Monitor: ' + (err && err.message ? err.message : err), 3000);
      });
    } else {
      t.monitor = next;
      HX.emit('param', { trackId: t.id, param: 'monitor', value: next });
      syncHeader(t);
    }
  }
  const warnMasterFade = (startBeat, lenBeats, opts) => (HX.auto && typeof HX.auto.warnIfAfterMasterFadeout === 'function' ? HX.auto.warnIfAfterMasterFadeout(startBeat, lenBeats, opts) : null);
  let fadeDrag = null;
  /* On-clip Ableton-style fade-in / fade-out handle math, hit-testing, clamping, and double-click reset. */
  A.fades = {
    beatsToMs(beats, tempo) {
      const bpm = tempo || (S.session && S.session.tempo) || 120;
      return ((beats || 0) * 60000) / bpm;
    },
    msToBeats(ms, tempo) {
      const bpm = tempo || (S.session && S.session.tempo) || 120;
      return ((ms || 0) * bpm) / 60000;
    },
    formatMs(ms) {
      return Math.round(Math.max(0, ms || 0)) + ' ms';
    },
    clampFadeIn(beats, c) {
      return HX.clamp(beats || 0, 0, Math.max(0, (c && c.len || 0) - (c && c.fadeOut || 0)));
    },
    clampFadeOut(beats, c) {
      return HX.clamp(beats || 0, 0, Math.max(0, (c && c.len || 0) - (c && c.fadeIn || 0)));
    },
    clampFadeInMs(ms, clipDurationMs, fadeOutMs) {
      return HX.clamp(ms || 0, 0, Math.max(0, (clipDurationMs || 0) - (fadeOutMs || 0)));
    },
    clampFadeOutMs(ms, clipDurationMs, fadeInMs) {
      return HX.clamp(ms || 0, 0, Math.max(0, (clipDurationMs || 0) - (fadeInMs || 0)));
    },
    /* Ordered bottom (most concave / bowed down) → top (most convex / bowed up) so dragging up always bows the curve up */
    SHAPE_ORDER_IN: ['slow', 'symmetric', 'linear', 'constant_power', 'fast'],
    SHAPE_ORDER_OUT: ['fast', 'symmetric', 'linear', 'constant_power', 'slow'],
    shapeLabel(shape) {
      return ({
        constant_power: 'Equal Power',
        linear: 'Linear',
        fast: 'Fast',
        slow: 'Slow',
        symmetric: 'S-Curve',
      })[shape] || 'Equal Power';
    },
    /* Cubic Bézier control points + exact t=0.5 midpoint for a fade-in or fade-out curve */
    curveGeom(kind, x0, x1, by, bh, shape) {
      const sh = shape || 'constant_power';
      const dx = x1 - x0;
      let sx, sy, ex, ey, c1x, c1y, c2x, c2y;
      if (kind === 'in') {
        sx = x0; sy = by + bh; ex = x1; ey = by;
        if (sh === 'linear') {
          c1x = x0 + dx * 0.33; c1y = by + bh * 0.67; c2x = x0 + dx * 0.67; c2y = by + bh * 0.33;
        } else if (sh === 'symmetric') {
          c1x = x0 + dx * 0.48; c1y = by + bh; c2x = x0 + dx * 0.52; c2y = by;
        } else if (sh === 'fast') {
          c1x = x0 + dx * 0.14; c1y = by + bh * 0.12; c2x = x0 + dx * 0.48; c2y = by + bh * 0.02;
        } else if (sh === 'slow') {
          c1x = x0 + dx * 0.52; c1y = by + bh * 0.98; c2x = x0 + dx * 0.86; c2y = by + bh * 0.88;
        } else { /* constant_power */
          c1x = x0 + dx * 0.32; c1y = by + bh * 0.30; c2x = x0 + dx * 0.65; c2y = by + bh * 0.06;
        }
      } else {
        sx = x0; sy = by; ex = x1; ey = by + bh;
        if (sh === 'linear') {
          c1x = x0 + dx * 0.33; c1y = by + bh * 0.33; c2x = x0 + dx * 0.67; c2y = by + bh * 0.67;
        } else if (sh === 'symmetric') {
          c1x = x0 + dx * 0.48; c1y = by; c2x = x0 + dx * 0.52; c2y = by + bh;
        } else if (sh === 'slow') {
          c1x = x0 + dx * 0.52; c1y = by + bh * 0.02; c2x = x0 + dx * 0.86; c2y = by + bh * 0.12;
        } else if (sh === 'fast') {
          c1x = x0 + dx * 0.14; c1y = by + bh * 0.88; c2x = x0 + dx * 0.48; c2y = by + bh * 0.98;
        } else { /* constant_power */
          c1x = x0 + dx * 0.35; c1y = by + bh * 0.06; c2x = x0 + dx * 0.68; c2y = by + bh * 0.30;
        }
      }
      const mx = 0.125 * sx + 0.375 * c1x + 0.375 * c2x + 0.125 * ex;
      const my = 0.125 * sy + 0.375 * c1y + 0.375 * c2y + 0.125 * ey;
      return { sx, sy, ex, ey, c1x, c1y, c2x, c2y, mx, my };
    },
    hitTest(c, x, y, geom) {
      if (!c || c.kind !== 'audio' || !geom) return null;
      const { x0, x1, by, bh, zoom } = geom;
      if (x1 - x0 <= 16) return null;
      const fiPx = Math.max(0, (c.fadeIn || 0) * zoom);
      const foPx = Math.max(0, (c.fadeOut || 0) * zoom);
      if (y >= by && y <= by + 10) {
        const inX = x0 + Math.max(fiPx, 3);
        const outX = x1 - Math.max(foPx, 3);
        const dIn = Math.abs(x - inX);
        const dOut = Math.abs(x - outX);
        if (dIn <= 6 && dOut <= 6) return dIn <= dOut ? 'fadeIn' : 'fadeOut';
        if (dIn <= 6) return 'fadeIn';
        if (dOut <= 6) return 'fadeOut';
      }
      if (bh > 12) {
        let best = null, bestD = 9.5;
        if (fiPx > 10) {
          const fxi = Math.min(x1, x0 + fiPx);
          const g = A.fades.curveGeom('in', x0, fxi, by, bh, c.fadeInShape);
          const d = Math.hypot(x - g.mx, y - g.my);
          if (d <= bestD) { best = 'fadeInCurve'; bestD = d; }
        }
        if (foPx > 10) {
          const fxo = Math.max(x0, x1 - foPx);
          const g = A.fades.curveGeom('out', fxo, x1, by, bh, c.fadeOutShape);
          const d = Math.hypot(x - g.mx, y - g.my);
          if (d <= bestD) { best = 'fadeOutCurve'; bestD = d; }
        }
        if (best) return best;
      }
      return null;
    },
    resetFade(trackId, c, zone) {
      if (!c) return false;
      if (zone === 'fadeInCurve' || zone === 'fadeOutCurve') {
        const before = { fin: c.fadeIn || 0, fout: c.fadeOut || 0, shapeIn: c.fadeInShape, shapeOut: c.fadeOutShape };
        const after = {
          fin: before.fin,
          fout: before.fout,
          shapeIn: zone === 'fadeInCurve' ? 'linear' : before.shapeIn,
          shapeOut: zone === 'fadeOutCurve' ? 'linear' : before.shapeOut,
        };
        if (after.shapeIn === before.shapeIn && after.shapeOut === before.shapeOut) return false;
        const op = { trackId, param: 'regionFades', key: c.id, before, after };
        HX.commit((zone === 'fadeInCurve' ? 'Reset fade-in curve ' : 'Reset fade-out curve ') + c.name, [op]);
        return true;
      }
      if (zone !== 'fadeIn' && zone !== 'fadeOut') return false;
      const before = { fin: c.fadeIn || 0, fout: c.fadeOut || 0, shapeIn: c.fadeInShape, shapeOut: c.fadeOutShape };
      const after = { fin: zone === 'fadeIn' ? 0 : before.fin, fout: zone === 'fadeOut' ? 0 : before.fout, shapeIn: before.shapeIn, shapeOut: before.shapeOut };
      if (Math.abs(after.fin - before.fin) <= 1e-9 && Math.abs(after.fout - before.fout) <= 1e-9) return false;
      const op = { trackId, param: 'regionFades', key: c.id, before, after };
      HX.commit((zone === 'fadeIn' ? 'Reset fade in ' : 'Reset fade out ') + c.name, [op]);
      return true;
    },
  };
  S.ui.follow = !HX.prefs || HX.prefs.get('follow', true) !== false;   /* remembered on this computer */
  Object.defineProperty(A, 'follow', {
    get() { return !!S.ui.follow; },
    set(v) { S.ui.follow = !!v; if (!S.ui.follow) S.ui.followPaused = false; },
    enumerable: true,
  });
  Object.defineProperty(A, 'followPaused', {
    get() { return !!S.ui.followPaused; },
    set(v) { S.ui.followPaused = !!v; },
    enumerable: true,
  });
  A.isFollowing = () => !!(S.ui.follow && !S.ui.followPaused);
  /* Page-scroll maths: advance by whole pages only when the playhead leaves the visible span (no constant smooth scroll). */
  A.pageScroll = function (beat, scrollX, zoom, width, lengthBeats) {
    const z = zoom > 0 ? zoom : 1;
    const w = width > 0 ? width : 800;
    const pageBeats = w / z;
    if (beat >= scrollX && beat <= scrollX + pageBeats) return scrollX;
    let next;
    if (beat > scrollX + pageBeats) {
      next = scrollX + Math.floor((beat - scrollX) / pageBeats) * pageBeats;
    } else {
      next = Math.floor(Math.max(0, beat) / pageBeats) * pageBeats;
    }
    const maxScroll = Math.max(0, (lengthBeats || 0) - pageBeats + 8);
    return HX.clamp(next, 0, maxScroll);
  };
  A.syncFollow = syncFollow;
  A.toggleFollow = function () {
    if (S.ui.follow && S.ui.followPaused) {
      S.ui.followPaused = false;
    } else {
      S.ui.follow = !S.ui.follow;
      S.ui.followPaused = false;
    }
    syncFollow();
    if (A.isFollowing() && HX.T.playing && lanesWrap) {
      const next = A.pageScroll(HX.pos(), S.ui.scrollX, S.ui.zoom, lanesWrap.clientWidth, S.session.lengthBeats);
      if (next !== S.ui.scrollX) { S.ui.scrollX = next; A.dirty = true; }
    }
    return A.isFollowing();
  };
  A.pauseFollow = function () {
    if (!S.ui.follow || S.ui.followPaused) return;
    S.ui.followPaused = true;
    syncFollow();
  };
  A.resumeFollow = function () {
    if (!S.ui.follow || !S.ui.followPaused) return;
    S.ui.followPaused = false;
    syncFollow();
  };
  let root, topCv, locOverlayEl = null, lanesWrap, lanesCv, headers, ph, phTop, insEl, body, zoomSliderEl = null, hScrollEl = null, hdrRefs = {}, colors = {};
  let arrMixerEl = null, srGridEl = null, infoViewEl = null, videoPanelEl = null;

  /* ── Linked-Track Editing (Ableton Live 12 phase-locked multi-track editing) ── */
  const linkedState = { groups: [], seq: 1 };
  const LT = (HX.linkedTracks = {
    groups() { return linkedState.groups.map((g) => ({ id: g.id, color: g.color, trackIds: g.trackIds.slice() })); },
    groupOf(trackId) {
      if (!trackId) return null;
      return linkedState.groups.find((g) => g.trackIds.includes(trackId)) || null;
    },
    isLinked(trackId) { return !!LT.groupOf(trackId); },
    groupTracks(trackId) {
      const g = LT.groupOf(trackId);
      if (!g) return [];
      return g.trackIds.map((id) => HX.track && HX.track(id)).filter(Boolean);
    },
    link(trackIds) {
      const clean = [...new Set((trackIds || []).filter((id) => {
        const t = HX.track && HX.track(id);
        return t && !t.isMaster && !t.isReturn;
      }))];
      if (clean.length < 2) {
        HX.toast && HX.toast('Select 2 or more tracks to link for phase-locked editing');
        return null;
      }
      LT.unlink(clean, { silent: true });
      const palette = ['#38bdf8', '#f5a623', '#a78bfa', '#34d399', '#fb7185'];
      const grp = { id: 'link-' + (linkedState.seq++), color: palette[(linkedState.seq - 2) % palette.length], trackIds: clean };
      linkedState.groups.push(grp);
      if (HX.renderArrangeHeaders) HX.renderArrangeHeaders();
      HX.emit && HX.emit('linked-tracks', grp);
      HX.toast && HX.toast('Linked ' + clean.length + ' tracks for phase-locked editing');
      return grp;
    },
    unlink(trackIds, opts) {
      const drop = new Set(Array.isArray(trackIds) ? trackIds : [trackIds]);
      let changed = false;
      for (let i = linkedState.groups.length - 1; i >= 0; i--) {
        const g = linkedState.groups[i];
        const next = g.trackIds.filter((id) => !drop.has(id));
        if (next.length !== g.trackIds.length) {
          changed = true;
          if (next.length < 2) linkedState.groups.splice(i, 1);
          else g.trackIds = next;
        }
      }
      if (changed && !(opts && opts.silent)) {
        if (HX.renderArrangeHeaders) HX.renderArrangeHeaders();
        HX.emit && HX.emit('linked-tracks', null);
        HX.toast && HX.toast('Unlinked tracks');
      }
      return changed;
    },
    toggleLinkSelected() {
      const sel = (HX.selectedTrackIds && HX.selectedTrackIds()) || (S.ui.trackId ? [S.ui.trackId] : []);
      if (sel.length && sel.every((id) => LT.isLinked(id))) return LT.unlink(sel);
      return LT.link(sel);
    },
    /* Find sibling clips on linked tracks overlapping [start, end] for phase-locked trim/fade/delete/mute */
    linkedClipsFor(trackId, clip) {
      if (!clip) return [];
      const grp = LT.groupTracks(trackId);
      if (!grp.length) return [];
      const out = [];
      const c0 = clip.start, c1 = clip.start + clip.len;
      for (const tr of grp) {
        if (tr.id === trackId) continue;
        const match = (tr.clips || []).find((oc) => oc && oc.start < c1 - 1e-6 && oc.start + oc.len > c0 + 1e-6);
        if (match) out.push({ track: tr, clip: match });
      }
      return out;
    },
  });

  function emitClipMoved(payload) {
    if (HX.emit) HX.emit('clip-moved', payload);
  }

  HX.on('theme', readColors);
  function readColors() {
    ['--bg0', '--bg1', '--bg2', '--bg3', '--grid1', '--grid2', '--tx0', '--tx1', '--tx2', '--tx3', '--acc', '--acc-2', '--ai', '--ai-2', '--line', '--line2', '--ok', '--bad', '--warn', '--ui', '--mono'].forEach((k) => (colors[k] = HX.css(k)));
    const uiF = colors['--ui'] || 'sans-serif';
    const monoF = colors['--mono'] || 'monospace';
    colors.clipFont = '600 9.5px ' + uiF;
    colors.uiFont10 = '600 10px ' + uiF;
    colors.monoFont85 = '700 8.5px ' + monoF;
    colors.monoFont9 = '700 9px ' + monoF;
    colors.monoFont95 = '700 9.5px ' + monoF;
    colors.monoFont10 = '700 10px ' + monoF;
    const th = document.documentElement.dataset.theme, emu = document.documentElement.dataset.emulator;
    /* DAW layouts keep their own dark palette in every theme, so they draw with the dark-theme inks */
    colors.light = (th === 'light' || th === 'paper' || th === 'session-classic') && (!emu || emu === 'default');
    A.dirty = true;
  }

  const scaledMinRowH = () => {
    const sc = HX.getUiScaleValue ? HX.getUiScaleValue() : 1;
    return TV && typeof TV.scaledMinH === 'function'
      ? TV.scaledMinH()
      : Math.round(24 * Math.min(1.4, Math.max(0.95, sc)));
  };
  const masterRowHeight = (t, minOnly) => {
    const sc = HX.getUiScaleValue ? HX.getUiScaleValue() : 1;
    const isDj = S.ui && S.ui.view === 'dj';
    if (isDj) {
      const djH = Math.round(26 * sc);
      return minOnly ? djH : djH;
    }
    const minH = Math.round(32 * sc);
    const defH = Math.round((TV.MASTER_DEF || 38) * sc);
    if (minOnly) return minH;
    const raw = (t && typeof t.height === 'number' && t.height > 0 && t.height !== TV.DEF) ? t.height : defH;
    return Math.max(raw, minH);
  };
  const trackRowHeight = (t) => {
    if (!t) return TV.DEF;
    if (t.isMaster) return masterRowHeight(t);
    if (t.miniMuted) return Math.max(22, TV.MINI || 22);
    const sc = HX.getUiScaleValue ? HX.getUiScaleValue() : 1;
    const minRowH = scaledMinRowH();
    const emu = getEmulator();
    const emuFloor = (emu === 'gb' || emu === 'logic') ? (t.isReturn ? 42 : 48) : 0;
    const effMin = Math.max(minRowH, emuFloor);
    if (t.height <= TV.MIN + 6) return Math.max(t.height, effMin);
    if (t.height === TV.DEF) {
      if (sc > 1.05) return Math.max(t.height, effMin, Math.min(104, Math.round(64 * Math.min(1.5, sc))));
    }
    return Math.max(t.height, effMin);
  };
  /* rows() is asked for on every hover move, drag move and redraw; it is rebuilt only when the layout can have changed:
     a redraw request or any app event (rowsGen), another session or track count, or a track height, fold or the UI
     scale, emulator or filter (rowsSig, read without building anything). */
  let rowsCache = null, rowsCacheGen = -1, rowsCacheSig = NaN, rowsCacheSess = null;
  if (HX.on) HX.on('*', (ev) => { if (ev === 'session' || !A._rowsHold) rowsGen++; });
  const rowsSig = () => {
    const sess = S.session;
    let h = (sess.tracks.length * 31 + (sess.returns || []).length) | 0;
    const ts = sess.tracks;
    for (let i = 0; i < ts.length; i++) { const t = ts[i]; h = (h * 33 + ((t && t.height) | 0) + (t && t.miniMuted ? 7 : 0)) | 0; }
    const rs = sess.returns || [];
    for (let i = 0; i < rs.length; i++) { const t = rs[i]; h = (h * 33 + ((t && t.height) | 0)) | 0; }
    const m = sess.master;
    h = (h * 33 + ((m && m.height) | 0)) | 0;
    const sc = HX.getUiScaleValue ? HX.getUiScaleValue() : 1;
    h = (h * 33 + Math.round(sc * 1000)) | 0;
    h = (h * 33 + (S.ui && S.ui.view === 'dj' ? 1 : 0)) | 0;
    const emu = getEmulator(), f = (S.ui && S.ui.trackFilter) || '';
    for (let i = 0; i < emu.length; i++) h = (h * 33 + emu.charCodeAt(i)) | 0;
    for (let i = 0; i < f.length; i++) h = (h * 33 + f.charCodeAt(i)) | 0;
    return h;
  };
  const rows = () => {
    const sig = rowsSig();
    if (rowsCache && rowsCacheGen === rowsGen && rowsCacheSess === S.session && rowsCacheSig === sig) return rowsCache;
    const out = buildRows();
    rowsCache = out; rowsCacheGen = rowsGen; rowsCacheSess = S.session; rowsCacheSig = sig;
    return out;
  };
  A.rows = rows;
  A.invalidateRows = () => { rowsGen++; };
  const buildRows = () => {
    const out = []; let y = 0;
    const lanes = (t) => { if (HX.auto) HX.auto.rows(t, y).forEach((r) => { out.push(r); y += r.hgt; }); };   // automation lanes (js/automation.js)
    if (HX.auto) HX.auto.tempoRows().forEach((r) => { out.push(r); y += r.hgt; });                          // the tempo track
    if (HX.tempoMapLane) HX.tempoMapLane.rows().forEach((r) => { r.y = y; out.push(r); y += r.hgt; });      // the Human Tempo Map & Live Follow lane (js/tempo_map_lane.js)
    if (HX.chordTrack) HX.chordTrack.rows().forEach((r) => { r.y = y; out.push(r); y += r.hgt; });          // the Chord Track (js/chord_track.js)
    if (HX.lyrics) HX.lyrics.rows().forEach((r) => { r.y = y; out.push(r); y += r.hgt; });                  // the Lyrics Track (js/lyrics.js)
    S.session.tracks.forEach((t) => {
      if (HX.groups && HX.groups.hidden(t)) return;      /* folded group members: js/groups.js */
      if (HX.trackMatchesFilter && !HX.trackMatchesFilter(t)) return;
      const group = HX.groups && HX.groups.ofBus ? HX.groups.ofBus(t) : null;
      const th = trackRowHeight(t);
      out.push({ t, y, hgt: th, group }); y += th;
      if (HX.takes) HX.takes.rows(t, y).forEach((r) => { out.push(r); y += r.hgt; });   // take lanes (js/takes.js)
      lanes(t);
    });
    y += GAP;
    if (getEmulator() !== 'gb') {
      S.session.returns.forEach((t) => {
        if (HX.trackMatchesFilter && !HX.trackMatchesFilter(t)) return;
        const rh = trackRowHeight(t);
        out.push({ t, y, hgt: rh }); y += rh; lanes(t);
      });
    }
    const mh = masterRowHeight(S.session.master);
    out.push({ t: S.session.master, y, hgt: mh }); y += mh;
    lanes(S.session.master);
    out.total = y;
    return out;
  };
  const X = (beat) => (beat - S.ui.scrollX) * S.ui.zoom;
  const B = (x) => x / S.ui.zoom + S.ui.scrollX;

  /* ── grid and snap (kept per session in localStorage) ── */
  const VIEW_KEY = 'hx.arrange.view';
  const ADAPTIVE_GRIDS = [
    { id: 'adaptive_widest',    label: 'Auto: Widest',    short: 'Auto 4×',  mult: 4 },
    { id: 'adaptive_wide',      label: 'Auto: Wide',      short: 'Auto 2×',  mult: 2 },
    { id: 'adaptive',           label: 'Auto: Medium',    short: 'Auto',     mult: 1 },
    { id: 'adaptive_narrow',    label: 'Auto: Narrow',    short: 'Auto ½×',  mult: 0.5 },
    { id: 'adaptive_narrowest', label: 'Auto: Narrowest', short: 'Auto ¼×',  mult: 0.25 },
  ];
  const FIXED_GRID = [
    { id: '8bar', label: '8 bars', beats: 32 },
    { id: '4bar', label: '4 bars', beats: 16 },
    { id: '2bar', label: '2 bars', beats: 8 },
    { id: '1bar', label: '1 bar', beats: 4 },
    { id: '1/2', label: '1/2', beats: 2 },
    { id: '1/4', label: '1/4', beats: 1 },
    { id: '1/8', label: '1/8', beats: 0.5 },
    { id: '1/16', label: '1/16', beats: 0.25 },
    { id: '1/32', label: '1/32', beats: 0.125 },
  ];
  const isAdaptiveGrid = (g) => ADAPTIVE_GRIDS.some((a) => a.id === g);
  const viewMemo = (() => { try { return JSON.parse(localStorage.getItem(VIEW_KEY) || '{}'); } catch (e) { return {}; } })();
  const sessionKey = () => (S.session && S.session.name) || '';
  function saveViewState() {
    const k = sessionKey();
    if (!k) return;
    viewMemo[k] = { grid: S.ui.grid, triplet: !!S.ui.triplet, snap: !!S.ui.snap, rulerMode: S.ui.rulerMode || 'bars' };
    try { localStorage.setItem(VIEW_KEY, JSON.stringify(viewMemo)); } catch (e) {}
  }
  function loadViewState() {
    const k = sessionKey(), saved = k && viewMemo[k];
    S.ui.grid = (saved && (isAdaptiveGrid(saved.grid) || FIXED_GRID.some((g) => g.id === saved.grid))) ? saved.grid : 'adaptive';
    S.ui.triplet = !!(saved && saved.triplet);
    S.ui.snap = saved && typeof saved.snap === 'boolean' ? saved.snap : true;
    S.ui.rulerMode = (saved && (saved.rulerMode === 'time' || saved.rulerMode === 'bars')) ? saved.rulerMode : (S.ui.rulerMode || 'bars');
    syncGrid();
    syncRulerModeBtn();
  }
  function adaptiveBeats(zoom, gridId) {
    const base = zoom < 5 ? 4 : zoom < 16 ? 1 : 0.25;
    const def = ADAPTIVE_GRIDS.find((a) => a.id === gridId);
    return base * (def ? def.mult : 1);
  }
  function snapBeats(zoom, grid, triplet) {
    const z = zoom == null ? S.ui.zoom : zoom;
    const g = grid == null ? S.ui.grid : grid;
    const tr = triplet == null ? S.ui.triplet : triplet;
    const fixed = FIXED_GRID.find((f) => f.id === g);
    const base = fixed ? fixed.beats : adaptiveBeats(z, g);
    return tr ? base * (2 / 3) : base;
  }
  function gridLabel() {
    if (!S.ui.snap) return 'Off';
    const adapt = ADAPTIVE_GRIDS.find((a) => a.id === S.ui.grid);
    const fixed = FIXED_GRID.find((f) => f.id === S.ui.grid);
    const base = adapt ? adapt.short : (fixed ? fixed.label : S.ui.grid);
    return base + (S.ui.triplet ? 'T' : '');
  }
  function syncGrid() {
    const b = HX.$('#gridBtn');
    if (b) {
      b.textContent = gridLabel();
      b.classList.toggle('on', S.ui.snap && (S.ui.grid !== 'adaptive' || S.ui.triplet));
      b.style.color = !S.ui.snap ? 'var(--tx3)' : (S.ui.grid !== 'adaptive' || S.ui.triplet) ? 'var(--acc)' : '';
    }
    const sel = HX.$('#gridDivSel');
    if (sel) sel.value = S.ui.grid;
    const tb = HX.$('#gridTripletBtn');
    if (tb) {
      tb.classList.toggle('on', !!S.ui.triplet);
      tb.setAttribute('aria-pressed', String(!!S.ui.triplet));
      tb.style.color = S.ui.triplet ? 'var(--acc)' : '';
    }
    const sb = HX.$('#gridSnapBtn');
    if (sb) {
      sb.classList.toggle('on', !!S.ui.snap);
      sb.setAttribute('aria-pressed', String(!!S.ui.snap));
      sb.style.color = S.ui.snap ? '' : 'var(--tx3)';  /* lit: .arr-tools button.on sets ink on accent */
    }
  }
  function setGrid(g) {
    if (!isAdaptiveGrid(g) && !FIXED_GRID.some((f) => f.id === g)) return;
    S.ui.grid = g;
    saveViewState(); syncGrid(); A.dirty = true;
  }
  function stepGrid(dir) {
    /* dir > 0: narrower (8bar -> 1/32); dir < 0: wider (1/32 -> 8bar) */
    if (isAdaptiveGrid(S.ui.grid)) {
      const aIdx = ADAPTIVE_GRIDS.findIndex((a) => a.id === S.ui.grid);
      const nextA = HX.clamp(aIdx + dir, 0, ADAPTIVE_GRIDS.length - 1);
      if (nextA !== aIdx) {
        setGrid(ADAPTIVE_GRIDS[nextA].id);
        HX.toast('Grid ' + ADAPTIVE_GRIDS[nextA].label + (S.ui.triplet ? ' triplet' : ''));
        return;
      }
    }
    let idx = FIXED_GRID.findIndex((f) => f.id === S.ui.grid);
    if (idx < 0) {
      const ab = adaptiveBeats(S.ui.zoom, S.ui.grid);
      idx = FIXED_GRID.findIndex((f) => f.beats <= ab);
      if (idx < 0) idx = FIXED_GRID.length - 1;
    }
    const next = HX.clamp(idx + dir, 0, FIXED_GRID.length - 1);
    setGrid(FIXED_GRID[next].id);
    HX.toast('Grid ' + FIXED_GRID[next].label + (S.ui.triplet ? ' triplet' : ''));
  }
  function toggleTriplet() {
    S.ui.triplet = !S.ui.triplet;
    saveViewState(); syncGrid(); A.dirty = true;
    HX.toast('Triplet grid ' + (S.ui.triplet ? 'on' : 'off'));
  }
  function toggleSnap() {
    S.ui.snap = !S.ui.snap;
    saveViewState(); syncGrid(); A.dirty = true;
    HX.toast('Snap ' + (S.ui.snap ? 'on' : 'off'));
  }
  /* Min:Sec / Timecode ruler toggle */
  function syncRulerModeBtn() {
    const btn = HX.$('#rulerModeBtn');
    if (!btn) return;
    const isTime = S.ui.rulerMode === 'time';
    btn.textContent = isTime ? 'Min:Sec' : 'Bars';
    btn.classList.toggle('on', isTime);
    btn.setAttribute('aria-pressed', String(isTime));
  }
  function setRulerMode(mode) {
    S.ui.rulerMode = mode === 'time' ? 'time' : 'bars';
    saveViewState();
    syncRulerModeBtn();
    A.dirty = true;
    return S.ui.rulerMode;
  }
  function toggleRulerMode() {
    const next = setRulerMode(S.ui.rulerMode === 'time' ? 'bars' : 'time');
    HX.toast('Ruler: ' + (next === 'time' ? 'Min:Sec timecode' : 'Bars & Beats'));
    return next;
  }
  A.ADAPTIVE_GRIDS = ADAPTIVE_GRIDS;
  A.FIXED_GRID = FIXED_GRID;
  A.snapBeats = snapBeats;
  A.setGrid = setGrid; A.stepGrid = stepGrid; A.toggleTriplet = toggleTriplet; A.toggleSnap = toggleSnap;
  A.setRulerMode = setRulerMode; A.toggleRulerMode = toggleRulerMode;
  A.saveViewState = saveViewState; A.loadViewState = loadViewState;

  let gridPop = null;
  function closeGridMenu() {
    if (!gridPop) return;
    gridPop.remove(); gridPop = null;
    const b = HX.$('#gridBtn'); if (b) b.setAttribute('aria-expanded', 'false');
  }
  function openGridMenu(x, y) {
    if (gridPop) { closeGridMenu(); return; }
    const btn = HX.$('#gridBtn');
    const r = btn ? btn.getBoundingClientRect() : { bottom: 60, right: 200 };
    const left = x != null ? Math.min(x, Math.max(8, innerWidth - 190)) : Math.max(8, r.right - 180);
    const top = y != null ? Math.min(y, Math.max(8, innerHeight - 360)) : r.bottom + 6;
    const opt = (label, active, key, fn) => h('button.grid-opt' + (active ? '.on' : ''), {
      type: 'button', role: 'menuitemradio', 'aria-checked': String(!!active),
      onclick: () => { fn(); closeGridMenu(); },
    }, h('span', null, (active ? '✓ ' : '') + label), key ? h('kbd', null, key) : null);
    gridPop = h('div.grid-pop', { role: 'menu', 'aria-label': 'Grid and snap', style: { top: top + 'px', left: left + 'px' } },
      ...ADAPTIVE_GRIDS.map((g) => opt(g.label, S.ui.grid === g.id, '', () => setGrid(g.id))),
      h('div.grid-sep'),
      ...FIXED_GRID.map((g) => opt(g.label, S.ui.grid === g.id, '', () => setGrid(g.id))),
      h('div.grid-sep'),
      opt('Triplet', S.ui.triplet, '⌥3', toggleTriplet),
      opt('Snap to grid', S.ui.snap, '⌥4', toggleSnap),
      h('div.grid-sep'),
      opt('Ruler: Bars & Beats', S.ui.rulerMode !== 'time', '', () => setRulerMode('bars')),
      opt('Ruler: Min:Sec Timecode', S.ui.rulerMode === 'time', '', () => setRulerMode('time')));
    document.body.append(gridPop);
    if (btn) btn.setAttribute('aria-expanded', 'true');
    const first = gridPop.querySelector('button'); if (first) first.focus();
    gridPop.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeGridMenu(); if (btn) btn.focus(); }
    });
  }
  document.addEventListener('pointerdown', (e) => {
    if (gridPop && !gridPop.contains(e.target) && e.target !== HX.$('#gridBtn')) closeGridMenu();
    if (addTrackPop && !addTrackPop.contains(e.target) && e.target !== HX.$('#addTrackBtn')) closeAddTrackMenu();
  });

  let addTrackPop = null, emptyHint = null, mockTrackSeq = 0;
  function closeAddTrackMenu() {
    if (!addTrackPop) return;
    addTrackPop.remove(); addTrackPop = null;
    const b = HX.$('#addTrackBtn'); if (b) b.setAttribute('aria-expanded', 'false');
  }
  const ADD_TRACK_KINDS = [
    { kind: 'audio', label: 'Audio', name: 'Audio', color: '#5b8def' },
    { kind: 'midi', label: 'MIDI', name: 'MIDI', color: '#a78bfa' },
    { kind: 'bus', label: 'Bus', name: 'Bus', color: '#38bdf8' },
  ];
  HX.opHandlers = HX.opHandlers || {};
  /* our own add / remove changed the engine's track list: read it again, keeping the undo history, zoom and scroll
     (HX.loadFromEngine alone starts the history afresh and fits the zoom), then select the new track */
  async function rereadTracks(selectId) {
    try {
      if (HX.reloadKeepingHistory) await HX.reloadKeepingHistory();
      else if (HX.liveEngine && HX.liveEngine.refresh) await HX.liveEngine.refresh();
    } catch (e) { HX.log && HX.log('err', 'refresh · ' + e.message); }
    if (selectId && HX.track(selectId) && HX.select) HX.select(selectId);
  }
  const plainErr = (m) => { const e = new Error(m); e.plain = true; return e; };
  HX.opHandlers.trackAdd = {
    storeOwned: true,   /* sent by its own send below, not as a region op (js/regions.js) */
    get: (op) => op.before,
    apply(op, v) {
      if (HX.mcp && HX.mcp.connected) return;
      if (v) {
        if (!S.session.tracks.includes(v)) S.session.tracks.push(v);
        if (HX.select) HX.select(v.id);
      } else if (op.after) {
        const i = S.session.tracks.indexOf(op.after);
        if (i >= 0) S.session.tracks.splice(i, 1);
      }
      renderHeaders();
      HX.emit('session-light');
    },
    async send(op, v) {
      if (!HX.mcp || !HX.mcp.connected) {
        HX.log && HX.log('mock', (v ? (op.key === 'bus' ? 'buses_add ' : 'tracks_add ') : 'track_remove ') + JSON.stringify(v || op.after));
        return;
      }
      if (HX.preserveHistoryWindow) HX.preserveHistoryWindow(4000);
      if (v) {
        const beforeIds = new Set((HX.allTracks ? HX.allTracks() : (S.session && S.session.tracks) || []).map((t) => t && t.id).filter(Boolean));
        const res = op.key === 'bus'
          ? await HX.mcp.call('buses_add', { type: 'audio', count: 1, inputChannels: 2, outputChannels: 2 })
          : await HX.mcp.call('tracks_add', { type: op.key, count: 1 });
        const made = res && ((res.created && res.created.routes && res.created.routes[0]) || (res.created && res.created.route) || res.route || res.bus || res.track);
        let id = res && (res.id || res.trackId || res.track_id || res.routeId || res.route_id || (res.ids && res.ids[0]) || (made && (made.id || made.routeId || made.route_id)));
        if (id) v.id = id;
        await rereadTracks(id);
        if (!id || !(HX.track && HX.track(id))) {
          const all = HX.allTracks ? HX.allTracks() : ((S.session && S.session.tracks) || []);
          const wantKind = op.key === 'bus' ? 'bus' : (op.key === 'midi' ? 'midi' : 'audio');
          const added = all.filter((t) => t && t.id && !beforeIds.has(t.id));
          const found = added.find((t) => t.kind === wantKind || (op.key === 'bus' && t.isReturn)) || added[added.length - 1];
          if (found) {
            id = found.id;
            v.id = id;
            if (op.after && typeof op.after === 'object') op.after.id = id;
            if (HX.select) HX.select(id);
          }
        }
      } else if (op.after && op.after.id) {
        /* the undo removes only the empty track it made: one with clips on it now is kept, and the undo stays */
        const t = HX.track(op.after.id);
        if (t && t.clips && t.clips.length) throw plainErr(t.name + ' has clips on it now, so it was kept');
        if (!(HX.mcp.has && HX.mcp.has('track_remove'))) throw plainErr('This engine cannot remove tracks, so the track was kept');
        await HX.mcp.call('track_remove', { track_id: op.after.id, confirm: true });
        await rereadTracks();
      }
    },
  };
  function addTrack(kind) {
    const info = ADD_TRACK_KINDS.find((k) => k.kind === kind) || ADD_TRACK_KINDS[0];
    const n = S.session.tracks.length + 1;
    const spec = {
      id: 'mock-track-' + (++mockTrackSeq),
      name: info.name + ' ' + n,
      color: info.color,
      kind: kind === 'midi' ? 'midi' : 'audio',
      isBus: kind === 'bus',
      real: false,
      height: TV.DEF,
      clips: [],
      devices: [],
      sends: [],
      faderDb: 0,
      pan: 0,
      mute: false,
      solo: false,
      arm: false,
    };
    return HX.commit('Add ' + info.label.toLowerCase() + (kind === 'bus' ? '' : ' track'), [
      { trackId: '', param: 'trackAdd', key: kind, before: null, after: spec },
    ]);
  }
  function openAddTrackMenu() {
    if (addTrackPop) { closeAddTrackMenu(); return; }
    const btn = HX.$('#addTrackBtn');
    const r = btn && btn.getBoundingClientRect ? btn.getBoundingClientRect() : { bottom: 60, right: 200 };
    const left = Math.max(8, Math.min(r.left || 8, Math.max(8, innerWidth - 170)));
    const top = (r.bottom || 60) + 6;
    const opt = (info) => h('button.grid-opt', {
      type: 'button', role: 'menuitem',
      onclick: () => { closeAddTrackMenu(); addTrack(info.kind); },
    }, h('span', null, info.label));
    addTrackPop = h('div.grid-pop.add-track-pop', { role: 'menu', 'aria-label': 'Add track', style: { top: top + 'px', left: left + 'px' } },
      ...ADD_TRACK_KINDS.map(opt));
    document.body.append(addTrackPop);
    if (btn) btn.setAttribute('aria-expanded', 'true');
    const first = addTrackPop.querySelector('button'); if (first) first.focus();
    addTrackPop.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeAddTrackMenu(); if (btn) btn.focus(); }
    });
  }
  HX.addTrack = addTrack;
  HX.openAddTrackMenu = openAddTrackMenu;

  HX.mountArrange = function () {
    root = HX.$('#viewArrange');
    root.innerHTML = '';
    readColors();
    topCv = h('canvas');
    phTop = h('div.playhead.ruler');
    locOverlayEl = h('div.arr-loc-overlay', { 'aria-label': 'Arrangement locators' });
    const topLeft = h('div', { style: { position: 'relative', overflow: 'hidden' } }, topCv, phTop, locOverlayEl);
    /* a button of the tools: its words in the status line (data-info) and as a tooltip (title), so it explains itself on hover */
    const tool = (sel, label, info, fn, attrs) => h('button.btn.ghost' + sel, Object.assign({ type: 'button', title: info, 'data-info': info, onclick: fn }, attrs || {}), label);
    const ZOOM_MAX = 120;
    const minZoomForSlider = () => {
      const w = (lanesWrap && lanesWrap.clientWidth) || 600;
      const len = Math.max(32, (S.session && S.session.lengthBeats) || 320);
      return Math.max(0.2, Math.min(1.2, ((w - 16) / len) * 0.85));
    };
    const zoomToSlider = (z) => {
      const zMin = minZoomForSlider();
      return Math.round(HX.clamp(Math.log(HX.clamp(z || 18, zMin, ZOOM_MAX) / zMin) / Math.log(ZOOM_MAX / zMin), 0, 1) * 100);
    };
    const sliderToZoom = (v) => {
      const zMin = minZoomForSlider();
      return zMin * Math.pow(ZOOM_MAX / zMin, HX.clamp(v / 100, 0, 1));
    };
    zoomSliderEl = h('input.hx-width-slider#arrWidthSlider', {
      type: 'range', min: '0', max: '100', step: '1', value: String(zoomToSlider(S.ui.zoom)),
      'aria-label': 'Arrangement track width (horizontal zoom)',
      title: 'Drag left to fit all clips in view, right to zoom in · double-click to Fit',
      'data-info': 'Widen or narrow Arrangement tracks horizontally (full song to beat detail) · double-click to Fit',
      oninput: (e) => {
        const zMin = minZoomForSlider();
        const target = sliderToZoom(parseFloat(e.target.value) || 0);
        S.ui.zoom = HX.clamp(target, zMin, ZOOM_MAX);
        clampScroll();
        A.dirty = true;
        HX.peaks && HX.peaks.hold && HX.peaks.hold();
      },
      ondblclick: () => HX.zoomFit(),
    });
    const tools = h('div.arr-tools', null,
      h('div.arr-zoom', { role: 'group', 'aria-label': 'Zoom in time' },
        h('span.label', { 'aria-hidden': 'true' }, 'Zoom'),
        tool('.zb#zoomOutBtn', '−', 'Zoom out: more of the song · key −, or pinch, or ⌘-scroll over the lanes', () => zoomBy(1 / TV.ZOOM_STEP), { 'aria-label': 'Zoom out' }),
        zoomSliderEl,
        tool('.zb#zoomInBtn', '+', 'Zoom in: more detail · key +, or pinch, or ⌘-scroll over the lanes', () => zoomBy(TV.ZOOM_STEP), { 'aria-label': 'Zoom in' }),
        tool('#zoomFitBtn', 'Fit', 'Zoom to selection or fit whole song · key Z (restore previous zoom with X)', () => HX.zoomFit({ vertical: true }), { 'aria-label': 'Zoom to fit the whole song' })),
      h('div.arr-zoom', { role: 'group', 'aria-label': 'Track height' },
        h('span.label', { 'aria-hidden': 'true' }, 'Height'),
        tool('.zb#tracksShorterBtn', '−', 'All tracks shorter · ⌥− , or ⌥-scroll · one track: drag the lower edge of its header', () => HX.trackHeights(-1), { 'aria-label': 'All tracks shorter' }),
        tool('.zb#tracksTallerBtn', '+', 'All tracks taller · ⌥+ , or ⌥-scroll · one track: drag the lower edge of its header', () => HX.trackHeights(1), { 'aria-label': 'All tracks taller' }),
        tool('#tracksFoldBtn', 'Fold', 'Collapse all tracks to compact height, or expand back', () => HX.toggleFoldTracks(), { 'aria-label': 'Collapse or expand all tracks', 'aria-pressed': 'false' })),
      h('div.simple-quick-bar', { role: 'group', 'aria-label': 'Quick start', 'data-pin': '1' },
        tool('.simple-quick-btn#btnSimpleAddAudio', '+ Audio', 'Add a new audio track for vocals, guitar, or recordings · ⌘T', () => {
          const b = HX.$('#btnCreateAudio'); if (b) b.click(); else if (HX.addTrack) HX.addTrack('audio');
        }),
        tool('.simple-quick-btn#btnSimpleAddInst', '+ Instrument', 'Add a new MIDI / instrument track for synths, drums, or keys · ⇧⌘T', () => {
          const b = HX.$('#btnCreateMidi'); if (b) b.click(); else if (HX.addTrack) HX.addTrack('midi');
        }),
        tool('.simple-quick-btn#btnSimpleSounds', 'Sounds & FX', 'Open the Library to browse instruments, loops, and audio effects · ⌘⌥B', () => {
          const b = HX.$('#togBrowser'); if (b) b.click(); else if (HX.toggleBrowser) HX.toggleBrowser();
        })),
      h('span.arr-break', { 'aria-hidden': 'true' }),
      h('div.arr-grid-ctl', { role: 'group', 'aria-label': 'Grid and snap' },
        h('select.grid-div#gridDivSel', {
          'aria-label': 'Grid division',
          title: 'Grid division · ⌥1 narrower · ⌥2 wider',
          'data-info': 'Arrangement grid division (5 Adaptive densities + Fixed 8 bars to 1/32) · ⌥1 narrower · ⌥2 wider · right-click the ruler for the full grid menu',
          onchange: (e) => setGrid(e.target.value),
        },
          ...ADAPTIVE_GRIDS.map((g) => h('option', { value: g.id }, g.id === 'adaptive' ? 'Auto' : g.label)),
          ...FIXED_GRID.map((g) => h('option', { value: g.id }, g.label))),
        tool('#gridTripletBtn', 'T', 'Triplet grid · ⌥3', () => toggleTriplet(), { 'aria-label': 'Triplet grid', 'aria-pressed': 'false' }),
        tool('#gridSnapBtn', 'Snap', 'Snap to grid · ⌥4 (hold ⌘ or ⌥ while dragging to bypass)', () => toggleSnap(), { 'aria-label': 'Snap to grid', 'aria-pressed': 'true' }),
        tool('#rulerModeBtn', S.ui.rulerMode === 'time' ? 'Min:Sec' : 'Bars', 'Toggle timeline ruler between Bars & Beats and Min:Sec timecode', () => toggleRulerMode(), { 'aria-label': 'Toggle ruler time format', 'aria-pressed': String(S.ui.rulerMode === 'time') })),
      tool('#autoModeBtn', 'Automation', 'Toggle global Arrangement automation mode · key A (hold ≥ 500 ms to peek)', () => { if (HX.auto) HX.auto.toggleMode(); }, { 'aria-pressed': 'false' }),
      tool('#timeBtn', 'Time…', 'Arrangement time editing: Insert Silence (⌘I), Duplicate Time (⇧⌘D), Delete Time (⇧⌘⌫), Cut Time (⇧⌘X), Paste Time (⇧⌘V)', () => { if (HX.timeOps) HX.timeOps.openMenu(HX.$('#timeBtn')); }, { 'aria-haspopup': 'menu', 'aria-expanded': 'false' }),
      h('div.arr-zoom.arr-loc', { role: 'group', 'aria-label': 'Locators' },
        tool('.zb#locPrevBtn', '◀', 'Jump to previous locator', () => { if (HX.locators) HX.locators.jumpPrev(); }, { 'aria-label': 'Previous locator' }),
        tool('#locSetBtn', 'Set', 'Add a locator at the playhead', () => { if (HX.locators) HX.locators.add(); }, { 'aria-label': 'Set locator at playhead' }),
        tool('.zb#locNextBtn', '▶', 'Jump to next locator', () => { if (HX.locators) HX.locators.jumpNext(); }, { 'aria-label': 'Next locator' })),
      tool('#arrMixerBtn', 'Mix', 'Show or hide compact Arrangement Mixer drawer · ⌥⌘M', () => HX.toggleArrangeMixer && HX.toggleArrangeMixer(), { 'aria-label': 'Toggle Arrangement Mixer', 'aria-pressed': 'false' }),
      tool('#videoTrackBtn', 'Video', 'Open floating Video Reference Track synchronized to the playhead for scoring to picture', () => HX.videoTrack && HX.videoTrack.toggle(), { 'aria-label': 'Toggle Video Reference Track', 'aria-pressed': 'false' }),
      tool('#tempoBtn', 'Tempo', 'Show or hide the tempo track: the tempo map, ramps drawn as slopes', () => { if (HX.auto) HX.auto.toggleTempo(); syncTempo(); }, { 'aria-pressed': 'false' }),
      tool('#tempoMapBtn', 'Tempo Map', 'Show or hide the human Tempo Map lane & Live Follow controls', () => { if (HX.tempoMapLane) HX.tempoMapLane.toggle(); }, { 'aria-pressed': 'false' }),
      /* Active filter badge: hidden at rest so Arrange stays uncluttered; appears only when Mixer role/text filter is active */
      tool('#arrFilterPill', 'Filter ×', 'Track filter active — click to show all tracks', () => {
        if (HX.setTrackRoleFilter) HX.setTrackRoleFilter('all');
        if (HX.setTrackFilter) HX.setTrackFilter('');
      }, { hidden: true, 'aria-label': 'Clear active track filter' }),
      tool('#abSwitchBtn', 'A | B: B', 'A = your original mix, B = with the fixes. Switch any time, even while it plays. The plug-ins on Main (such as a limiter) stay on for both sides. · ⌥⇧`', () => { if (HX.abSwitch) HX.abSwitch.toggle(); }, { hidden: true, 'aria-pressed': 'false', 'aria-label': 'Switch the whole song between your original mix (A) and the fixed mix (B)' }),
      tool('#followBtn', 'Follow', 'Follow the playhead by pages while the song plays · key F (scrolling by hand pauses it until Follow or Play)', () => A.toggleFollow()));
    const cornerTools = h('div.arr-corner', null,
      tool('#addTrackBtn', '+ Track', 'Add an audio track, MIDI track, or bus · ⌥⌘N', () => openAddTrackMenu(), { 'aria-haspopup': 'menu', 'aria-expanded': 'false' }),
      tool('#aiPartBtn', '✦ AI Part', 'Generate a key- and tempo-locked instrument part onto a new track (Generative Music Mode)', () => { if (HX.openAiPartModal) HX.openAiPartModal(); }, { hidden: !(HX.getGenerativeMode && HX.getGenerativeMode()) }),
      tool('#importBtn', 'Import audio…', 'Import audio: choose files, type or paste file paths, or drop files from the Finder onto the lanes', openImport));
    arrTopEl = h('div.arr-top', null, topLeft, tools, cornerTools);
    syncOverviewClass();
    root.append(arrTopEl);   /* topLeft first: code and tests find the ruler canvas by position; CSS grid puts the tools on row 1 */
    lanesCv = h('canvas');
    ph = h('div.playhead');
    insEl = h('div.insert-marker');
    emptyHint = h('div.arr-empty', { role: 'status', style: { pointerEvents: 'none' } }, 'No tracks yet: Add track, or drop audio files here');
    lanesWrap = h('div.arr-lanes', null, lanesCv, insEl, ph, emptyHint);
    headers = h('div.arr-headers');
    body = h('div.arr-body', null, h('div.arr-grid', null, lanesWrap, headers));
    hScrollEl = null;
    /* Compact Arrangement Mixer drawer (⌥⌘M), Screen-Reader Clip Mirror, and Collapsible Info View */
    arrMixerEl = h('div.arr-mixer-drawer#arrMixerDrawer', { hidden: true, role: 'region', 'aria-label': 'Arrangement Mixer' });
    arrMixerEl.hidden = true;
    srGridEl = h('div.sr-only.hx-sr-grid', { role: 'grid', 'aria-label': 'Arrangement tracks and clips' });
    srGridEl.addEventListener && srGridEl.addEventListener('focusin', () => syncSrClipMirror());
    root.append(body, arrMixerEl, srGridEl);
    mountInfoView();
    if (HX.bindToolbarOverflow) HX.bindToolbarOverflow(tools, { keepFirst: 1, label: 'More' });
    bindLanes(); bindTop();
    let lastScrollTop = 0;
    body.addEventListener('scroll', () => {
      const curTop = body ? body.scrollTop : 0;
      if (curTop !== lastScrollTop && !A.dirty) A._verticalScrollOnly = true;
      else A._verticalScrollOnly = false;
      lastScrollTop = curTop;
      A.dirty = true;
    }, { passive: true });   // only the rows in view are drawn: the ones scrolled in need drawing
    new ResizeObserver(() => {
      A.dirty = true;
      if (!A.fitted && lanesWrap.clientWidth > 0) {
        A.fitted = true;
        if (typeof requestAnimationFrame === 'function') requestAnimationFrame(() => HX.zoomFit());
        else HX.zoomFit();
      }
    }).observe(lanesWrap);
    bindZoom(topCv); bindZoom(headers, true);
    /* Prevent native scroll on body whenever Shift+wheel is used anywhere in Arrange */
    body.addEventListener('wheel', (e) => {
      if (e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey) e.preventDefault();
    }, { passive: false });
    renderHeaders();
    syncFollow();
    syncGrid();
    syncRulerModeBtn();
    syncArrFilterPill();
    scheduleSrClipMirror();
    if (HX.auto && HX.auto.syncMode) HX.auto.syncMode();
  };
  function syncArrFilterPill() {
    const pill = HX.$('#arrFilterPill');
    if (!pill) return;
    const role = (S.ui && S.ui.trackRoleFilter && S.ui.trackRoleFilter !== 'all') ? S.ui.trackRoleFilter : '';
    const q = (S.ui && S.ui.trackFilter || '').trim();
    const wasHidden = pill.hidden;
    if (!role && !q) {
      pill.hidden = true;
      pill.classList.remove('on');
    } else {
      const roleLabels = { vox: 'Vox', drums: 'Drums', bass: 'Bass', guitar: 'Gtr', keys: 'Keys', bus: 'Bus' };
      const parts = [];
      if (role) parts.push(roleLabels[role] || role);
      if (q) parts.push('"' + q.slice(0, 12) + '"');
      pill.textContent = 'Filter: ' + parts.join(' · ') + ' ×';
      pill.hidden = false;
      pill.classList.add('on');
    }
    if (wasHidden !== pill.hidden && typeof window !== 'undefined' && typeof window.dispatchEvent === 'function' && typeof Event === 'function') {
      window.dispatchEvent(new Event('resize'));
    }
  }
  if (HX.on) {
    HX.on('track-filter', syncArrFilterPill);
    HX.on('session', syncArrFilterPill);
  }
  function syncTempo() {
    const b = HX.$('#tempoBtn'); if (!b) return;
    const on = !!(HX.auto && HX.auto.tempo.shown);
    const hide = !(HX.auto && HX.auto.tempoAvailable());
    b.hidden = hide;
    b.toggleAttribute('inert', hide);
    b.classList.toggle('on', on); b.setAttribute('aria-pressed', String(on)); b.style.color = '';
  }
  function syncFollow() {
    if (HX.prefs) HX.prefs.set('follow', !!S.ui.follow);
    const active = A.isFollowing();
    const b = HX.$('#followBtn');
    if (b) { b.classList.toggle('on', active); b.setAttribute('aria-pressed', String(active)); b.style.color = ''; }
    const tb = HX.$('#btnFollow');
    if (tb) { tb.classList.toggle('on', active); tb.setAttribute('aria-pressed', String(active)); }
  }

  /* Zoom-to-Selection stack (Z zooms into selection/clip, X restores previous zoom) */
  const zoomStack = [];
  function pushZoomState() {
    if (zoomStack.length >= 16) zoomStack.shift();
    zoomStack.push({ zoom: S.ui.zoom, scrollX: S.ui.scrollX });
  }
  HX.zoomToSelection = function () {
    const w = (lanesWrap && lanesWrap.clientWidth) || 800;
    const ts = S.ui && S.ui.timeSel && S.ui.timeSel.end > S.ui.timeSel.start + 1e-6 ? S.ui.timeSel : null;
    let start = null, end = null;
    if (ts) {
      start = ts.start;
      end = ts.end;
    } else {
      const selIds = HX.selectedClipIds ? HX.selectedClipIds() : (S.ui.clipId ? [S.ui.clipId] : []);
      const found = selIds.map((id) => HX.findClip && HX.findClip(id)).filter(Boolean);
      if (found.length) {
        start = Math.min(...found.map((f) => f.clip.start));
        end = Math.max(...found.map((f) => f.clip.start + f.clip.len));
      }
    }
    pushZoomState();
    if (start != null && end != null && end > start + 1e-4) {
      const span = Math.max(0.5, end - start);
      const pad = span * 0.08;
      S.ui.zoom = HX.clamp(w / (span + pad * 2), TV.ZOOM_MIN, TV.ZOOM_MAX);   // the same limits as the wheel and the buttons: past them the next wheel turn jumped the zoom back
      S.ui.scrollX = Math.max(0, start - pad);
      clampScroll();
      A.dirty = true;
      HX.peaks && HX.peaks.hold && HX.peaks.hold();
      HX.toast && HX.toast('Zoomed to selection (' + HX.bbtStr(start) + ' – ' + HX.bbtStr(end) + ') · X to restore');
      return true;
    }
    HX.zoomFit({ vertical: true });
    return true;
  };
  HX.zoomRestore = function () {
    const prev = zoomStack.pop();
    if (!prev) {
      HX.toast && HX.toast('No previous zoom state to restore');
      return false;
    }
    S.ui.zoom = HX.clamp(Number(prev.zoom) > 0 ? Number(prev.zoom) : S.ui.zoom, TV.ZOOM_MIN, TV.ZOOM_MAX);
    S.ui.scrollX = Number.isFinite(Number(prev.scrollX)) ? Number(prev.scrollX) : 0;
    clampScroll();
    A.dirty = true;
    HX.peaks && HX.peaks.hold && HX.peaks.hold();
    return true;
  };
  A.zoomStack = zoomStack;

  /* ── Arrangement Mixer drawer (⌥⌘M, Live 12 compact embedded mixer) ── */
  function renderArrangeMixer() {
    if (!arrMixerEl || arrMixerEl.hidden || !S.ui.arrangeMixerOpen || !S.session) return;
    if (arrMixerEl.replaceChildren) arrMixerEl.replaceChildren();
    else arrMixerEl.innerHTML = '';
    const hdr = h('div.arr-mixer-head', null,
      h('span.arr-mixer-title', null, 'Arrangement Mixer'),
      h('button.btn.ghost.arr-mixer-close', { type: 'button', 'aria-label': 'Close Arrangement Mixer', onclick: () => HX.toggleArrangeMixer(false) }, '✕'));
    const strips = h('div.arr-mixer-strips');
    const list = [...(S.session.tracks || []), ...(S.session.returns || []), S.session.master].filter(Boolean);
    for (const t of list) {
      const db = typeof t.faderDb === 'number' ? t.faderDb : 0;
      const fader = h('input.arr-mix-fader', {
        type: 'range', min: '-60', max: '6', step: '0.5', value: String(HX.clamp(db, -60, 6)),
        'aria-label': t.name + ' volume',
        oninput: (e) => {
          const val = parseFloat(e.target.value);
          if (HX.live) HX.live({ trackId: t.id, param: 'fader' }, val);
          else { t.faderDb = val; syncHeader(t); }
          valLbl.textContent = HX.fmtDb(val) + ' dB';
        },
        onchange: (e) => {
          const val = parseFloat(e.target.value);
          HX.edit && HX.edit({ trackId: t.id, param: 'fader' }, val, t.name + ' volume');
        },
      });
      const valLbl = h('span.arr-mix-val', null, HX.fmtDb(db) + ' dB');
      const mBtn = !t.isMaster ? h('button.tog.m' + (t.mute ? '.on' : ''), {
        type: 'button', 'aria-label': 'Mute ' + t.name, 'aria-pressed': String(!!t.mute),
        onclick: () => { HX.edit && HX.edit({ trackId: t.id, param: 'mute' }, !t.mute, (t.mute ? 'Unmute ' : 'Mute ') + t.name); renderArrangeMixer(); },
      }, 'M') : null;
      const sBtn = !t.isMaster ? h('button.tog.s' + (t.solo ? '.on' : ''), {
        type: 'button', 'aria-label': 'Solo ' + t.name, 'aria-pressed': String(!!t.solo),
        onclick: () => { HX.soloTrack && HX.soloTrack(t, false); renderArrangeMixer(); },
      }, 'S') : null;
      const panInp = !t.isMaster ? h('input.arr-mix-pan', {
        type: 'range', min: '-1', max: '1', step: '0.02', value: String(HX.clamp(t.pan || 0, -1, 1)),
        'aria-label': t.name + ' pan',
        oninput: (e) => {
          const v = parseFloat(e.target.value);
          if (HX.live) HX.live({ trackId: t.id, param: 'pan' }, v);
          else { t.pan = v; syncHeader(t); }
        },
        onchange: (e) => { HX.edit && HX.edit({ trackId: t.id, param: 'pan' }, parseFloat(e.target.value), t.name + ' pan'); },
      }) : null;
      strips.append(h('div.arr-mix-strip' + (t.isMaster ? '.master' : '') + (HX.isTrackSelected && HX.isTrackSelected(t.id) ? '.sel' : ''), {
        onclick: () => HX.select && HX.select(t.id),
      },
        h('div.arr-mix-chip', { style: { background: t.color || 'var(--acc)' } }),
        h('div.arr-mix-name', { title: t.name }, t.name),
        h('div.arr-mix-togs', null, mBtn, sBtn),
        fader,
        valLbl,
        panInp));
    }
    arrMixerEl.append(hdr, strips);
  }
  HX.toggleArrangeMixer = function (force) {
    if (!arrMixerEl) return false;
    const next = force === undefined ? !!arrMixerEl.hidden : !!force;
    arrMixerEl.hidden = !next;
    S.ui.arrangeMixerOpen = next;
    const btn = HX.$('#arrMixerBtn');
    if (btn) { btn.classList.toggle('on', next); btn.setAttribute('aria-pressed', String(next)); }
    if (next) renderArrangeMixer();
    A.dirty = true;
    return next;
  };

  /* ── Screen-Reader Accessible Clip Mirror (WCAG keyboard grid mirror of canvas clips) ── */
  let srMirrorSig = '', srMirrorTimer = null;
  function srClipMirrorSignature() {
    if (!S.session) return '';
    const tracks = S.session.tracks || [];
    let s = String(tracks.length);
    for (let ti = 0; ti < tracks.length; ti++) {
      const t = tracks[ti];
      const clips = t.clips || [];
      s += '|' + t.id + ':' + (t.name || '') + ':' + clips.length;
      for (let ci = 0; ci < clips.length; ci++) {
        const c = clips[ci];
        s += ',' + c.id + '@' + (c.start || 0) + ':' + (c.len || 0) + ':' + (c.name || '') + (c.muted ? 'M' : '');
      }
    }
    return s;
  }
  function syncSrClipMirror(force) {
    if (srMirrorTimer) { clearTimeout(srMirrorTimer); srMirrorTimer = null; }
    if (!srGridEl || !S.session) return;
    const sig = srClipMirrorSignature();
    if (!force && sig === srMirrorSig) return;
    srMirrorSig = sig;
    const frag = (typeof document !== 'undefined' && document.createDocumentFragment) ? document.createDocumentFragment() : null;
    const target = frag || srGridEl;
    if (!frag) {
      if (srGridEl.replaceChildren) srGridEl.replaceChildren();
      else srGridEl.innerHTML = '';
    }
    const tracks = S.session.tracks || [];
    for (let ti = 0; ti < tracks.length; ti++) {
      const t = tracks[ti];
      const rowEl = h('div.hx-sr-row', { role: 'row', 'aria-label': t.name + ' (' + (t.kind || 'audio') + ' track)' });
      const clips = t.clips || [];
      if (!clips.length) {
        rowEl.append(h('span', { role: 'gridcell' }, t.name + ': empty track'));
      } else {
        for (let ci = 0; ci < clips.length; ci++) {
          const c = clips[ci];
          const at = HX.barOf(c.start || 0), bar = Math.floor(at);
          const bars = Math.round((HX.barOf((c.start || 0) + (c.len || 0)) - at) * 100) / 100;
          const cell = h('button', {
            type: 'button',
            role: 'gridcell',
            'data-clip-id': c.id,
            'data-track-id': t.id,
            'aria-label': c.name + ' on ' + t.name + ', bar ' + bar + ', ' + bars + ' bars' + (c.muted ? ', muted' : ''),
            onclick: () => {
              HX.select && HX.select(t.id, c.id);
              HX.locate && HX.locate(c.start || 0);
              HX.scrollToBeat && HX.scrollToBeat(c.start || 0);
            },
          }, c.name + ' (Bar ' + bar + ', ' + bars + ' bars)');
          rowEl.append(cell);
        }
      }
      target.append(rowEl);
    }
    if (frag) {
      if (srGridEl.replaceChildren) srGridEl.replaceChildren(frag);
      else { srGridEl.innerHTML = ''; srGridEl.append(frag); }
    }
  }
  function scheduleSrClipMirror() {
    if (!srGridEl || !S.session) return;
    if (srMirrorTimer) return;
    if (typeof setTimeout === 'function') {
      srMirrorTimer = setTimeout(() => { srMirrorTimer = null; syncSrClipMirror(); }, 80);
    } else {
      syncSrClipMirror();
    }
  }
  A.syncSrClipMirror = syncSrClipMirror;

  /* ── Optional Info View panel (hidden by default; hover tooltips already cover controls) ── */
  const infoViewState = { open: false, title: 'Info View', body: 'Hover or focus any control to see what it does and its keyboard shortcut.', shortcut: '' };
  function parseInfoText(raw, fallbackTitle) {
    const text = String(raw || '').trim();
    if (!text) return null;
    const parts = text.split(/\s*[·—]\s*/).map((s) => s.trim()).filter(Boolean);
    let shortcut = '';
    const descParts = [];
    for (let i = 0; i < parts.length; i++) {
      const p = parts[i];
      if (/^(?:key\s+|keys\s+)?[⌘⌥⇧⌃]?[A-Z0-9←→↑↓⌫⏎+\-?\/]+(?:\s+[⌘⌥⇧⌃]?[A-Z0-9←→↑↓⌫⏎+\-?\/]+)?$/i.test(p) || /^key\s+/i.test(p)) {
        shortcut = shortcut ? (shortcut + ' · ' + p) : p;
      } else {
        descParts.push(p);
      }
    }
    const title = fallbackTitle || (descParts[0] ? descParts[0].slice(0, 48) : 'Control');
    const bodyText = descParts.length > 1 ? descParts.join(' — ') : (descParts[0] || text);
    return { title, body: bodyText, shortcut };
  }
  function updateInfoViewDisplay(title, bodyText, shortcut) {
    infoViewState.title = title || 'Info View';
    infoViewState.body = bodyText || '';
    infoViewState.shortcut = shortcut || '';
    if (!infoViewEl) return;
    const tEl = infoViewEl.querySelector && infoViewEl.querySelector('.hx-iv-title');
    const bEl = infoViewEl.querySelector && infoViewEl.querySelector('.hx-iv-body');
    const kEl = infoViewEl.querySelector && infoViewEl.querySelector('.hx-iv-kbd');
    if (tEl) tEl.textContent = infoViewState.title;
    if (bEl) bEl.textContent = infoViewState.body;
    if (kEl) { kEl.textContent = infoViewState.shortcut; kEl.hidden = !infoViewState.shortcut; }
  }
  let infoViewBound = false;
  function mountInfoView() {
    if (!root || typeof document === 'undefined') return;
    const box = h('aside.hx-info-view' + (infoViewState.open ? '.open' : ''), {
      id: 'hxInfoView',
      role: 'region',
      'aria-label': 'Info View',
      hidden: !infoViewState.open,
    },
      h('div.hx-iv-head', null,
        h('button.hx-iv-toggle#btnInfoViewToggle', {
          type: 'button',
          'aria-expanded': String(infoViewState.open),
          'aria-label': 'Toggle Info View help panel',
          title: 'Toggle Info View',
          onclick: () => HX.infoView.toggle(),
        }, infoViewState.open ? '▾ ?' : '▸ ?'),
        h('strong.hx-iv-title', null, infoViewState.title),
        h('kbd.hx-iv-kbd', { hidden: !infoViewState.shortcut }, infoViewState.shortcut)),
      h('div.hx-iv-body', { hidden: !infoViewState.open }, infoViewState.body));
    infoViewEl = box;
    root.append(box);
    if (!infoViewBound && document.addEventListener) {
      infoViewBound = true;
      const inspectEl = (target) => {
        if (!infoViewState.open) return;
        if (!target || !target.closest) return;
        const el = target.closest('[data-info], [title], [aria-label]');
        if (!el || (infoViewEl && infoViewEl.contains && infoViewEl.contains(el))) return;
        const raw = (el.getAttribute && (el.getAttribute('data-info') || el.getAttribute('title'))) || '';
        const lbl = (el.getAttribute && el.getAttribute('aria-label')) || (el.textContent && el.textContent.trim().slice(0, 32)) || '';
        const parsed = parseInfoText(raw || lbl, lbl || undefined);
        if (parsed) updateInfoViewDisplay(parsed.title, parsed.body, parsed.shortcut);
      };
      document.addEventListener('mouseover', (ev) => inspectEl(ev.target), { passive: true });
      document.addEventListener('focusin', (ev) => inspectEl(ev.target), { passive: true });
    }
  }
  HX.infoView = {
    isOpen: () => infoViewState.open,
    show(title, bodyText, shortcut) { updateInfoViewDisplay(title, bodyText, shortcut); },
    toggle(force) {
      infoViewState.open = force === undefined ? !infoViewState.open : !!force;
      if (infoViewEl) {
        infoViewEl.hidden = !infoViewState.open;
        infoViewEl.classList.toggle('open', infoViewState.open);
        const btn = infoViewEl.querySelector && infoViewEl.querySelector('#btnInfoViewToggle');
        const bd = infoViewEl.querySelector && infoViewEl.querySelector('.hx-iv-body');
        if (btn) { btn.textContent = infoViewState.open ? '▾ ?' : '▸ ?'; btn.setAttribute('aria-expanded', String(infoViewState.open)); }
        if (bd) bd.hidden = !infoViewState.open;
      }
      return infoViewState.open;
    },
  };

  /* ── Video Reference Track (floating scoring-to-picture player synced to playhead) ── */
  const videoState = { open: false, srcUrl: '', name: '', offsetSec: 0, muted: true, opacity: 1, videoEl: null };
  function syncVideoTime(beat, playing) {
    const v = videoState.videoEl;
    if (!v || !videoState.srcUrl) return;
    const sec = (HX.beatsToSec ? HX.beatsToSec(beat) : (beat * 60) / ((S.session && S.session.tempo) || 120)) + (videoState.offsetSec || 0);
    const target = Math.max(0, isFinite(sec) ? sec : 0);
    if (playing) {
      if (v.paused && typeof v.play === 'function') {
        try { const p = v.play(); if (p && p.catch) p.catch(() => {}); } catch (_) {}
      }
      if (typeof v.currentTime === 'number' && Math.abs(v.currentTime - target) > 0.12) {
        try { v.currentTime = target; } catch (_) {}
      }
    } else {
      if (!v.paused && typeof v.pause === 'function') { try { v.pause(); } catch (_) {} }
      if (typeof v.currentTime === 'number' && Math.abs(v.currentTime - target) > 0.02) {
        try { v.currentTime = target; } catch (_) {}
      }
    }
  }
  function ensureVideoPanel() {
    if (videoPanelEl) return videoPanelEl;
    if (typeof document === 'undefined' || !document.body) return null;
    const fileInp = h('input', {
      type: 'file', accept: 'video/mp4,video/quicktime,video/webm,.mp4,.mov,.webm', style: { display: 'none' },
      onchange: (e) => {
        const f = e.target && e.target.files && e.target.files[0];
        if (!f) return;
        HX.videoTrack.loadFile(f);
        fileInp.value = '';
      },
    });
    const vid = h('video.hx-video-el', { playsinline: 'true', muted: true, preload: 'auto' });
    vid.muted = videoState.muted;
    videoState.videoEl = vid;
    const tcEl = h('span.hx-video-tc', null, '0:00.0');
    const nameEl = h('span.hx-video-name', null, 'No video loaded');
    const offInp = h('input.hx-video-off', {
      type: 'number', step: '0.1', value: '0', title: 'Video start offset in seconds', 'aria-label': 'Video offset seconds',
      onchange: (e) => {
        videoState.offsetSec = Number(e.target.value) || 0;
        syncVideoTime(HX.pos ? HX.pos() : 0, !!(HX.T && HX.T.playing));
      },
    });
    const muteBtn = h('button.btn.ghost', {
      type: 'button', 'aria-label': 'Mute reference video audio',
      onclick: () => {
        videoState.muted = !videoState.muted;
        vid.muted = videoState.muted;
        muteBtn.textContent = videoState.muted ? '🔇' : '🔊';
      },
    }, '🔇');
    const head = h('div.hx-video-head', null,
      h('strong', null, 'Video Reference'),
      nameEl,
      tcEl,
      h('button.btn.ghost', { type: 'button', onclick: () => fileInp.click() }, 'Load…'),
      muteBtn,
      h('button.btn.ghost', { type: 'button', 'aria-label': 'Close video window', onclick: () => HX.videoTrack.close() }, '✕'));
    const foot = h('div.hx-video-foot', null,
      h('label', null, 'Offset (s) ', offInp),
      h('small', null, 'Synced to Arrangement playhead'));
    const panel = h('div.hx-video-panel#hxVideoPanel', { role: 'dialog', 'aria-label': 'Video Reference Track', hidden: true },
      head, h('div.hx-video-stage', null, vid), foot, fileInp);
    panel._nameEl = nameEl;
    panel._tcEl = tcEl;
    /* Draggable floating title bar */
    head.addEventListener('pointerdown', (e) => {
      if (e.target && e.target.closest && e.target.closest('button, input')) return;
      const r = panel.getBoundingClientRect ? panel.getBoundingClientRect() : { left: 20, top: 80 };
      const ox = e.clientX - r.left, oy = e.clientY - r.top;
      const mv = (ev) => {
        panel.style.left = Math.max(8, ev.clientX - ox) + 'px';
        panel.style.top = Math.max(40, ev.clientY - oy) + 'px';
        panel.style.right = 'auto';
        panel.style.bottom = 'auto';
      };
      const up = () => { window.removeEventListener('pointermove', mv); window.removeEventListener('pointerup', up); };
      window.addEventListener('pointermove', mv);
      window.addEventListener('pointerup', up);
    });
    document.body.append(panel);
    videoPanelEl = panel;
    return panel;
  }
  HX.videoTrack = {
    isOpen: () => videoState.open,
    state: () => Object.assign({}, videoState, { videoEl: undefined }),
    open() {
      const p = ensureVideoPanel();
      videoState.open = true;
      if (p) p.hidden = false;
      const btn = HX.$('#videoTrackBtn');
      if (btn) { btn.classList.add('on'); btn.setAttribute('aria-pressed', 'true'); }
      syncVideoTime(HX.pos ? HX.pos() : 0, !!(HX.T && HX.T.playing));
      return true;
    },
    close() {
      videoState.open = false;
      if (videoPanelEl) videoPanelEl.hidden = true;
      if (videoState.videoEl && typeof videoState.videoEl.pause === 'function') { try { videoState.videoEl.pause(); } catch (_) {} }
      const btn = HX.$('#videoTrackBtn');
      if (btn) { btn.classList.remove('on'); btn.setAttribute('aria-pressed', 'false'); }
      return false;
    },
    toggle() { return videoState.open ? HX.videoTrack.close() : HX.videoTrack.open(); },
    loadFile(fileOrUrl, name) {
      const p = ensureVideoPanel();
      if (videoState.srcUrl && videoState.srcUrl.startsWith('blob:') && typeof URL !== 'undefined' && URL.revokeObjectURL) {
        try { URL.revokeObjectURL(videoState.srcUrl); } catch (_) {}
      }
      if (typeof fileOrUrl === 'string') {
        videoState.srcUrl = fileOrUrl;
        videoState.name = name || fileOrUrl.split(/[\\/]/).pop();
      } else if (fileOrUrl && typeof URL !== 'undefined' && URL.createObjectURL) {
        videoState.srcUrl = URL.createObjectURL(fileOrUrl);
        videoState.name = name || fileOrUrl.name || 'Video';
      }
      if (videoState.videoEl) videoState.videoEl.src = videoState.srcUrl;
      if (p && p._nameEl) p._nameEl.textContent = videoState.name;
      HX.videoTrack.open();
      syncVideoTime(HX.pos ? HX.pos() : 0, !!(HX.T && HX.T.playing));
      return videoState.srcUrl;
    },
    setOffset(sec) {
      videoState.offsetSec = Number(sec) || 0;
      syncVideoTime(HX.pos ? HX.pos() : 0, !!(HX.T && HX.T.playing));
    },
    sync: syncVideoTime,
  };

  /* zoom in time by a factor, around anchorX (px from the left of the lanes): the pointer for a wheel or a pinch, else
     the playhead when it is in view, else the middle */
  function zoomBy(f, anchorX) {
    const w = lanesWrap.clientWidth;
    const ax = anchorX == null ? TV.anchor(X(HX.pos()), w) : anchorX;
    const z = TV.zoomAt(S.ui.zoom, S.ui.scrollX, f, ax);
    S.ui.zoom = z.zoom; S.ui.scrollX = z.scrollX;
    clampScroll(); A.dirty = true; HX.peaks.hold();
  }
  HX.zoomBy = zoomBy;
  HX.zoomFit = function (opts) {
    const w = lanesWrap.clientWidth || 800;
    S.ui.zoom = TV.fit(w, S.session.lengthBeats);
    S.ui.scrollX = 0;
    const appEl = HX.$('#app');
    const bottomClosed = !!(appEl && appEl.classList.contains('bottom-min'));
    if ((opts && opts.vertical) || bottomClosed) {
      const availH = (body && body.clientHeight) || 0;
      if (availH > 120 && S.session) {
        const sc = HX.getUiScaleValue ? HX.getUiScaleValue() : 1;
        const visTracks = (S.session.tracks || []).filter(
          (t) => !(HX.groups && HX.groups.hidden(t)) && (!HX.trackMatchesFilter || HX.trackMatchesFilter(t))
        );
        const visReturns = getEmulator() === 'gb'
          ? []
          : (S.session.returns || []).filter(
              (t) => !HX.trackMatchesFilter || HX.trackMatchesFilter(t)
            );
        const tempoH = (HX.auto && HX.auto.tempoRows)
          ? HX.auto.tempoRows().reduce((s, r) => s + (r.hgt || 0), 0)
          : 0;
        const takesH = (HX.takes && HX.takes.rows)
          ? visTracks.reduce((s, t) => s + HX.takes.rows(t, 0).reduce((a, r) => a + (r.hgt || 0), 0), 0)
          : 0;
        const autoH = (HX.auto && HX.auto.extraHeight) ? HX.auto.extraHeight() : 0;
        const masterH = S.session.master ? masterRowHeight(S.session.master) : 0;
        const fixedTracksH =
          visTracks.reduce((sum, t) => sum + (t.miniMuted ? trackRowHeight(t) : 0), 0) +
          visReturns.reduce((sum, t) => sum + (t.height <= TV.MIN + 6 ? trackRowHeight(t) : 0), 0);
        const fixedH = GAP + tempoH + takesH + autoH + masterH + fixedTracksH;
        const growTracks = [
          ...visTracks.filter((t) => !t.miniMuted),
          ...visReturns.filter((t) => t.height > TV.MIN + 6),
        ];
        if (growTracks.length) {
          const minPer = scaledMinRowH();
          let per = HX.clamp(Math.floor((availH - fixedH - 2) / growTracks.length), minPer, TV.MAX);
          if (sc > 1.05 && per === TV.DEF && Math.round(64 * Math.min(1.5, sc)) > per) {
            per = Math.max(minPer, per - 1);
          }
          growTracks.forEach((t) => TV.set(t, per));
          TV.save();
          syncHeights();
          syncFoldBtn();
          if (body) body.scrollTop = 0;
        }
      }
    }
    A.dirty = true;
  };
  let savedFoldHeights = null;
  const trackExpandHeights = new Map();
  function syncFoldBtn() {
    const b = HX.$('#tracksFoldBtn');
    if (!b || !S.session) return;
    const trks = TV.tracks().filter((t) => !t.isMaster);
    const folded = trks.length > 0 && trks.every((t) => t.height <= TV.MIN + 4);
    b.classList.toggle('on', folded);
    b.setAttribute('aria-pressed', String(folded));
    b.textContent = folded ? 'Expand' : 'Fold';
  }
  function toggleFoldTrack(t) {
    if (!t || t.isMaster) return;
    if (t.miniMuted) {
      t.miniMuted = false;
      TV.set(t, TV.DEF);
      TV.save();
      renderHeaders();
      return;
    }
    const folded = t.height <= TV.MIN + 4;
    if (folded) {
      const prev = trackExpandHeights.get(t.id);
      TV.set(t, prev && prev > TV.MIN + 4 ? prev : TV.DEF);
    } else {
      trackExpandHeights.set(t.id, t.height);
      TV.set(t, TV.MIN);
    }
    TV.save();
    syncHeights();
    syncFoldBtn();
  }
  function syncFoldTriangle(r, t) {
    if (!r || !r.foldBtn || !t) return;
    const folded = t.height <= TV.MIN + 4;
    r.foldBtn.textContent = folded ? '▸' : '▾';
    r.foldBtn.setAttribute('aria-expanded', String(!folded));
    r.foldBtn.setAttribute('aria-label', (folded ? 'Expand ' : 'Minimize ') + t.name);
    r.foldBtn.title = (folded ? 'Expand ' : 'Minimize ') + t.name + ' track';
    r.foldBtn.setAttribute('data-folded', String(folded));
  }
  /* Called for every header on each selection, preview and parameter change: the badge is re-built only when what it
     shows changed (it used to be emptied and made again every time, for every track). */
  function syncLatencyBadge(r, t) {
    if (!r || !r.latSlot || !t) return;
    const badge = (HX.lowLatency && typeof HX.lowLatency.trackBadge === 'function') ? HX.lowLatency.trackBadge(t) : null;
    const tip = badge ? (badge.title || (badge.getAttribute && badge.getAttribute('title')) || '') : '';
    const cls = badge ? (badge.className || (badge.getAttribute && badge.getAttribute('class')) || '') : '';
    const sig = badge ? ((badge.textContent || '') + '|' + tip + '|' + cls) : '';
    if (r._latSig === sig) return;
    r._latSig = sig;
    r.latSlot.innerHTML = '';
    if (badge) r.latSlot.append(badge);
  }
  if (!HX.resolveSessionExportPath) {
    const isAbsExportPath = (p) => /^(?:\/|[A-Za-z]:[\\/]|\\\\[^\\/]+[\\/])/.test(String(p || '').trim());
    const extractSessionDir = (raw) => {
      const s = String(raw || '').trim();
      if (!s || /^~/.test(s)) return '';
      if (/\.ardour$/i.test(s)) return s.replace(/[\\/][^\\/]+$/, '');
      return s.replace(/[\\/]+$/, '');
    };
    const joinExportPath = (base, ...parts) => {
      const b = String(base || '').replace(/[\\/]+$/, '');
      const sep = (b.includes('\\') && (!b.includes('/') || /^[A-Za-z]:\\|^\\\\/.test(b))) ? '\\' : '/';
      let out = b;
      for (const pt of parts) {
        const clean = String(pt || '').replace(/^[\\/]+|[\\/]+$/g, '');
        if (clean) out += sep + clean;
      }
      return out;
    };
    HX.resolveSessionExportPath = async function (fileName) {
      const sess = S.session;
      if (sess && sess.exportDir && isAbsExportPath(sess.exportDir)) {
        return joinExportPath(sess.exportDir, fileName);
      }
      let dir = extractSessionDir(sess && (sess.dir || sess.folder || sess.path || sess.sessionPath));
      if (!dir && HX.api && typeof HX.api.get === 'function') {
        const st = await HX.api.get('/api/daw/state').catch(() => null);
        dir = extractSessionDir(st && (st.sessionDir || st.session_dir || st.dir || st.session || st.sessionPath));
      }
      if (!dir && HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function') {
        const info = await HX.mcp.call('session_get_info', {}, { quiet: true }).catch(() => null);
        dir = extractSessionDir(info && (info.sessionDir || info.session_dir || info.dir || info.folder || info.sessionPath || info.session_path || info.path || info.file));
      }
      if (dir && isAbsExportPath(dir)) {
        if (sess && !sess.dir) sess.dir = dir;
        return joinExportPath(dir, 'export', fileName);
      }
      if (HX.api && HX.api.inApp && typeof HX.api.post === 'function') {
        const def = await HX.api.post('/api/daw/export-prepare', { action: 'default' }).catch(() => null);
        if (def && def.folder && isAbsExportPath(def.folder)) {
          return joinExportPath(def.folder, fileName);
        }
      }
      return '';
    };
  }
  async function bounceTrack(t) {
    if (!t || t.isMaster || t.isReturn) return false;
    const why = HX.editBlocked && HX.editBlocked();
    if (why) { HX.toast && HX.toast(why, 3600); return false; }
    const isHold = (c) => !!(HX.timeOps && HX.timeOps.isHoldingRegion && HX.timeOps.isHoldingRegion(c));
    const clips = (t.clips || []).filter((c) => c && c.len > 0 && !isHold(c));
    const startBeat = clips.length ? Math.min(...clips.map((c) => Math.max(0, c.start || 0))) : 0;
    const endBeat = clips.length
      ? Math.max(...clips.map((c) => (c.start || 0) + (c.len || 0)))
      : Math.max(4, (S.session && S.session.lengthBeats) || 32);
    const sr = (S.session && S.session.sampleRate) || 48000;
    const bpm = (S.session && S.session.tempo) || 120;
    const startSamples = Math.max(0, Math.round((startBeat * 60 / bpm) * sr));
    const endSamples = Math.max(startSamples + sr, Math.round((endBeat * 60 / bpm) * sr));
    const safeName = String(t.name || t.id || 'track').replace(/[^\w.-]+/g, '_');
    const args = { track_id: t.id, start_samples: startSamples, end_samples: endSamples, bit_depth: 24, wait_ms: 60000 };
    const resolvedPath = await HX.resolveSessionExportPath(safeName + '-bounce-' + Date.now() + '.wav');
    if (resolvedPath) args.path = resolvedPath;
    if (!HX.mcp || !HX.mcp.connected || !t.real) {
      HX.log && HX.log('mock', 'track_bounce ' + JSON.stringify(args));
      HX.toast && HX.toast('Flattened / Bounced ' + t.name + ' (demo)');
      return true;
    }
    if (!args.path) {
      HX.toast && HX.toast('Bounce failed: session export folder is unknown', 4200);
      HX.log && HX.log('err', 'track_bounce · missing session directory for export path');
      return false;
    }
    HX.toast && HX.toast('Bouncing ' + t.name + '…', 60000);
    try {
      const res = await HX.mcp.call('track_bounce', args);
      HX.toast && HX.toast('Bounced ' + t.name + (res && res.path ? ' → ' + res.path.split(/[\\/]/).pop() : ''), 3600);
      await rereadTracks(t.id);
      return res || true;
    } catch (err) {
      HX.toast && HX.toast('Bounce failed: ' + (HX.cleanEngineError ? HX.cleanEngineError(err.message) : err.message), 4200);
      HX.log && HX.log('err', 'track_bounce · ' + err.message);
      return false;
    }
  }
  HX.bounceTrack = bounceTrack;
  HX.toggleFoldTracks = function () {
    const trks = TV.tracks();
    if (!trks.length) return;
    const nonMaster = trks.filter((t) => !t.isMaster);
    const isFolded = nonMaster.length > 0 && nonMaster.every((t) => t.height <= TV.MIN + 4);
    if (!isFolded) {
      savedFoldHeights = new Map(trks.map((t) => [t.id, t.height]));
      TV.setAll(TV.MIN);
    } else {
      trks.forEach((t) => {
        const prev = savedFoldHeights && savedFoldHeights.get(t.id);
        TV.set(t, prev && prev > TV.MIN + 4 ? prev : TV.DEF);
      });
    }
    TV.save();
    syncHeights();
    syncFoldBtn();
  };
  /* every track taller (1) or shorter (-1) by one step; remembered for this session */
  HX.trackHeights = function (dir) {
    if (!TV.nudgeAll(dir)) return HX.toast(dir > 0 ? 'The tracks are as tall as they go' : 'The tracks are as short as they go');
    TV.save(); syncHeights(); syncFoldBtn();
  };
  /* a session with no length yet (empty, still loading) or a scroll that is not a number keeps the view at the start:
     NaN here blanked the whole timeline */
  function clampScroll() {
    const w = lanesWrap.clientWidth || 800;
    const len = Number(S.session && S.session.lengthBeats);
    const z = S.ui.zoom > 0 && isFinite(S.ui.zoom) ? S.ui.zoom : (S.ui.zoom = TV.ZOOM_MIN);
    const sx = Number(S.ui.scrollX);
    S.ui.scrollX = HX.clamp(isFinite(sx) ? sx : 0, 0, Math.max(0, (isFinite(len) && len > 0 ? len : 0) - w / z + 8));
  }
  HX.scrollToBeat = function (beat) {
    const w = lanesWrap.clientWidth;
    if (X(beat) < 0 || X(beat) > w * 0.9) { S.ui.scrollX = beat - (w * 0.2) / S.ui.zoom; clampScroll(); A.dirty = true; }
  };

  /* ── headers (DOM) ── */
  /* the headers are drawn again on every structural change (a T or fold button, a poll, an edit): a control that had the
     focus gets it back afterwards, found by its header (data-hk: the track, or the take lane) and its kind (its class),
     never by its name, which changes with its state. A track folded away hands it to its group's header. */
  const CTL_KINDS = ['arr-fold-btn', 'tk', 'au', 'mpe', 'auto-state', 'auto-hide', 'grp-fold', 'grp-x', 'take-comp', 'mon-cycle', 'm', 's', 'r', 'th-size'];
  function focusedHeaderKey() {
    const a = document.activeElement;
    if (!a || !headers || !headers.contains(a)) return null;
    const row = a.closest('[data-hk]'); if (!row) return null;
    return { hk: row.dataset.hk, kind: a === row ? '' : CTL_KINDS.find((c) => a.classList.contains(c)) || '' };
  }
  function restoreHeaderFocus(k) {
    if (!k) return;
    const rows = [...headers.querySelectorAll('[data-hk]')];
    let row = rows.find((r) => r.dataset.hk === k.hk);
    if (!row) {
      const tid = k.hk.startsWith('take:') || k.hk.startsWith('auto:') ? k.hk.split(':')[1] : k.hk, t = HX.track(tid);
      const g = t && HX.groups && HX.groups.ofMember(t);
      row = rows.find((r) => r.dataset.hk === (g && g.busId)) || rows.find((r) => r.dataset.hk === tid);
      k = { kind: '' };
    }
    if (!row) return;
    const el = (k.kind && row.querySelector('.' + k.kind)) || row;
    try { el.focus({ preventScroll: true }); } catch (e) {}
  }
  function renderHeaders() {
    for (const id in hdrRefs) HX.unwatchVisible(hdrRefs[id].meter);
    if (!headers) return;                               // not mounted yet
    const hadFocus = focusedHeaderKey();
    headers.innerHTML = ''; hdrRefs = {};
    const curEmu = getEmulator();
    const lanes = (t) => {
      if (!HX.auto) return;
      const nodes = HX.auto.headers(t);
      nodes.forEach((node) => {
        const nameBox = node.querySelector && node.querySelector('.th-name');
        const paramEl = node.querySelector && node.querySelector('.auto-param-name');
        const subEl = nameBox && nameBox.querySelector('small');
        if (subEl && subEl.textContent) {
          const tip = subEl.textContent.trim();
          if (paramEl) {
            paramEl.title = (paramEl.title ? paramEl.title + ' · ' : '') + tip;
          }
          node.title = tip;
          subEl.hidden = true;
        }
        if (paramEl) {
          paramEl.style.color = 'var(--tx0)';
          paramEl.style.minWidth = '60px';
          paramEl.style.maxWidth = '115px';
          paramEl.style.overflow = 'hidden';
          paramEl.style.textOverflow = 'ellipsis';
          paramEl.style.whiteSpace = 'nowrap';
        }
        const stSel = node.querySelector && node.querySelector('select.auto-state');
        if (stSel) {
          stSel.style.maxWidth = '56px';
          if (curEmu === 'ableton' || curEmu === 'gb') stSel.hidden = true;
        }
      });
      headers.append(...nodes);
    };
    if (HX.auto) headers.append(...HX.auto.tempoHeader());
    if (HX.tempoMapLane) headers.append(...HX.tempoMapLane.header());
    if (HX.chordTrack) headers.append(...HX.chordTrack.header());
    if (HX.lyrics) headers.append(...HX.lyrics.header());
    let visTrackIdx = 0;
    S.session.tracks.forEach((t) => {
      if (HX.groups && HX.groups.hidden(t)) return;      /* folded group members: js/groups.js */
      if (HX.trackMatchesFilter && !HX.trackMatchesFilter(t)) return;
      visTrackIdx++;
      headers.append(header(t, null, visTrackIdx)); if (HX.takes) headers.append(...HX.takes.headers(t));
      lanes(t);
    });
    headers.append(h('div.lane-gap'));
    if (curEmu !== 'gb') {
      S.session.returns.forEach((t, ri) => {
        if (HX.trackMatchesFilter && !HX.trackMatchesFilter(t)) return;
        headers.append(header(t, 'return', String.fromCharCode(65 + ri))); lanes(t);
      });
    }
    headers.append(header(S.session.master, 'master', 'M'));
    lanes(S.session.master);
    restoreHeaderFocus(hadFocus);
    if (emptyHint) emptyHint.hidden = S.session.tracks.length > 0;
    syncTempo();
    syncFoldBtn();
    scheduleSrClipMirror();
    if (S.ui.arrangeMixerOpen && arrMixerEl && !arrMixerEl.hidden) renderArrangeMixer();
    A.dirty = true;
  }
  HX.renderArrangeHeaders = renderHeaders;

  /* REAPER 7 TCP: FX chain button + I/O route button (lit when the track has an active send or a non-default output) */
  function appendReaperTcpButtons(t, ctl) {
    const hasFx = Array.isArray(t.devices) && t.devices.length > 0;
    const fxBtn = h('button.tog.emu-rpr-fx' + (hasFx ? '.on' : ''), {
      type: 'button',
      'aria-label': 'FX Chain for ' + t.name,
      'data-info': 'Open FX Chain for ' + t.name + ' (F)',
      onclick: (e) => {
        e.stopPropagation();
        if (typeof HX.select === 'function') HX.select(t.id);
        const appEl = document.getElementById('app');
        if (appEl && appEl.classList.contains('bottom-min') && typeof HX.toggleBottom === 'function') HX.toggleBottom();
        if (HX.S && HX.S.ui) HX.S.ui.bottom = 'devices';
        if (typeof HX.emit === 'function') HX.emit('bottom');
      },
    }, 'FX');
    ctl.append(fxBtn);
    if (t.isMaster) return;
    const io = HX.ioRouting && typeof HX.ioRouting.getState === 'function' ? HX.ioRouting.getState(t) : null;
    const outTo = io && io.audioTo && io.audioTo !== 'master' ? String(io.audioTo) : 'Master';
    const sends = Array.isArray(t.sends) ? t.sends.filter((sd) => sd && Number.isFinite(sd.db) && sd.db > -60) : [];
    const routed = outTo !== 'Master' || sends.length > 0;
    const ioBtn = h('button.tog.emu-rpr-io' + (routed ? '.on' : ''), {
      type: 'button',
      'aria-label': 'Routing (I/O) for ' + t.name,
      'data-info': 'Routing for ' + t.name + ': out to ' + outTo + (sends.length ? ' + ' + sends.length + ' send' + (sends.length === 1 ? '' : 's') : '') + ' · click to open I/O in the Mixer',
      onclick: (e) => {
        e.stopPropagation();
        if (typeof HX.select === 'function') HX.select(t.id);
        if (HX.ioRouting && typeof HX.ioRouting.setVisible === 'function') HX.ioRouting.setVisible(true);
        if (typeof HX.setView === 'function') HX.setView('mixer');
      },
    }, 'I/O');
    ctl.append(ioBtn);
  }

  function header(t, cls, trackNum) {
    const r = {};
    const emu = getEmulator();
    const dispName = (t.isMaster && emu === 'ableton') ? 'Main' : t.name;
    const rowH = trackRowHeight(t);
    const tier = TV.tier(rowH);
    const emuCls = emu !== 'default' ? ('.emu-th-' + emu) : '';
    const compactCls = (rowH < 72 ? '.th-compact-sub' : '') + (rowH < 68 ? '.th-compact-ctl' : '') + (t.miniMuted ? '.th-mini-muted' : '');
    const el = h('div.th.th-3row.th-' + tier + compactCls + (cls ? '.' + cls : '') + emuCls + (t.frozen ? '.frozen' : ''), {
      style: { height: rowH + 'px' },
      role: 'group',
      'data-emu': emu !== 'default' ? emu : null,
      'aria-label': dispName + (t.miniMuted ? ' (muted mini-bar, double-click to expand)' : ''),
      title: t.miniMuted ? (dispName + ' (muted · double-click to expand)') : null,
      tabindex: '0',
      'data-hk': t.id,
      onpointerdown: (e) => HX.selectPress(e, t.id),
      ondblclick: t.isMaster ? (e) => {
        if (e && e.target && e.target.closest && e.target.closest('.val, .th-size, button, input')) return;
        if (HX.openMasterDevices) HX.openMasterDevices();
      } : (e) => {
        if (!t.miniMuted) return;
        if (e && e.target && e.target.closest && e.target.closest('button, input')) return;
        e.stopPropagation();
        t.miniMuted = false;
        TV.set(t, TV.DEF);
        TV.save();
        renderHeaders();
      },
      onkeydown: (e) => { if (e.target === el && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); HX.selectClick(e, t.id); } },
    });
    if (el.style && el.style.setProperty) el.style.setProperty('--tc', t.color || '#d4a24e');
    r.el = el;
    r.emu = emu;
    r.meter = h('canvas.meter-v');
    HX.watchVisible(r.meter);
    const sub = t.isMaster ? 'Out 1/2 · ' + S.session.sampleRate / 1000 + ' kHz' : t.isReturn ? 'Return A · ' + t.devices.length + (t.devices.length === 1 ? ' device' : ' devices') : t.kind === 'midi' && t.real && !t.devices.length ? 'MIDI · no instrument: silent' : (t.kind === 'midi' ? 'MIDI · ' : 'Audio · ') + t.devices.length + (t.devices.length === 1 ? ' device' : ' devices');
    /* a MIDI track with notes and no instrument: where the engine can load one, a click on its line gives it the default drum kit */
    const kitHere = HX.drumKit && HX.drumKit.silent(t) && HX.drumKit.ready();
    const subEl = kitHere ? h('small.th-kit', { role: 'button', tabindex: '0', 'aria-label': 'Give ' + t.name + ' the default drum kit', 'data-info': t.name + ' has no instrument, so it is silent · click to give it the default drum kit',
      onclick: (e) => { e.stopPropagation(); HX.drumKit.giveAndShow(t); }, onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); e.stopPropagation(); HX.drumKit.giveAndShow(t); } } }, 'MIDI · no instrument: add drum kit')
      : h('small', null, sub);
    if (!t.isMaster) {
      r.foldBtn = h('button.arr-fold-btn', {
        type: 'button',
        style: { width: '22px', height: '22px', fontSize: '15px', lineHeight: '1', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', flexShrink: '0' },
        'data-info': 'Minimize or expand ' + t.name + ' track height',
        onpointerdown: (e) => e.stopPropagation(),
        ondblclick: (e) => e.stopPropagation(),
        onclick: (e) => { e.stopPropagation(); toggleFoldTrack(t); },
      });
      syncFoldTriangle(r, t);
    }
    r.freezeBadge = !t.isMaster && !t.isReturn
      ? h('span.freeze-badge', {
          title: 'Frozen track',
          'aria-label': 'Frozen',
          hidden: !t.frozen,
          style: { color: '#64d2ff', fontSize: '10px', lineHeight: '1', flexShrink: 0 },
        }, '❄')
      : null;
    const linkGrp = !t.isMaster && !t.isReturn ? LT.groupOf(t.id) : null;
    r.linkBadge = !t.isMaster && !t.isReturn
      ? h('span.th-link-badge', {
          title: linkGrp ? 'Linked track editing active (phase-locked split, trim, fade, delete, mute, comp)' : '',
          'aria-label': 'Linked track',
          hidden: !linkGrp,
          style: { color: linkGrp ? linkGrp.color : 'var(--acc)', fontSize: '10px', lineHeight: '1', flexShrink: 0 },
        }, '⛓')
      : null;
    r.latSlot = h('span.th-lat-slot', { style: { display: 'inline-flex', alignItems: 'center', flexShrink: 0, marginLeft: '4px' } });
    const isAppleEmu = emu === 'logic' || emu === 'gb';
    r.nameEl = h('b', {
      style: isAppleEmu
        ? { minWidth: '88px', flex: '1 1 88px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }
        : { minWidth: 0, flex: '1 1 auto' },
      title: dispName,
    }, dispName);
    const logicIcon = emu === 'logic' ? emuTrackIcon('logic', t) : null;
    const logicNum = (emu === 'logic' && !t.isMaster && trackNum != null) ? h('span.emu-logic-num', null, String(trackNum)) : null;
    const gbIcon = emu === 'gb' ? emuTrackIcon('gb', t) : null;
    const nameRow = h('div.th-name-row', isAppleEmu ? { style: { width: '100%' } } : null, r.foldBtn || null, logicIcon, logicNum, gbIcon, r.nameEl, r.linkBadge || null, r.freezeBadge || null);
    const subRow = h('div.th-sub-row', null, subEl, r.latSlot);
    r.nameWrap = nameRow;
    const ctl = h('div.th-ctl', isAppleEmu ? { style: { width: '100%', flex: '1 1 auto', gap: '3px' } } : null);
    if (!t.isMaster) {
      const muteClick = (e) => { e.stopPropagation(); HX.edit({ trackId: t.id, param: 'mute' }, !t.mute, (t.mute ? 'Unmute ' : 'Mute ') + t.name); };
      const soloClick = (e) => { e.stopPropagation(); HX.soloTrack(t, !!e.altKey, e); };
      const armClick = (e) => { e.stopPropagation(); HX.armTrack(t, e); };
      const makeInlineSlider = (sliderCls) => {
        const sl = h('input.' + sliderCls, {
          type: 'range', min: '0', max: '1', step: '0.005',
          value: String(HX.dbToPos ? HX.dbToPos(t.faderDb) : 0.75),
          style: { flex: '1 1 56px', minWidth: '42px', maxWidth: '104px' },
          'aria-label': t.name + ' volume',
          'data-info': t.name + ' volume · drag or double-click = 0 dB',
          onpointerdown: (e) => e.stopPropagation(),
          onclick: (e) => e.stopPropagation(),
          ondblclick: (e) => { e.stopPropagation(); HX.edit({ trackId: t.id, param: 'fader' }, 0, t.name + ' volume 0.0 dB'); },
          oninput: (e) => {
            const pos = parseFloat(e.target.value);
            const db = HX.posToDb ? Math.round(HX.posToDb(pos) * 10) / 10 : 0;
            HX.edit({ trackId: t.id, param: 'fader' }, db, t.name + ' volume ' + HX.fmtDb(db) + ' dB');
          },
        });
        r.inlineVol = sl;
        return sl;
      };
      const makeMiniPan = (extraCls) => {
        const needle = h('span.emu-pan-needle', {
          style: {
            position: 'absolute', left: '50%', top: '2px', width: '2px', height: '7px',
            marginLeft: '-1px', borderRadius: '1px', background: '#e5e7eb',
            transformOrigin: '50% 7px', pointerEvents: 'none',
          },
        });
        const dial = h('span.emu-pan-mini.' + extraCls, {
          role: 'slider',
          tabindex: '0',
          'aria-label': t.name + ' pan',
          'aria-valuemin': '-1',
          'aria-valuemax': '1',
          'aria-valuenow': String(t.pan || 0),
          title: 'Pan: ' + HX.fmtPan(t.pan),
          'data-info': t.name + ' pan · drag up/down, double-click = centre',
          style: {
            position: 'relative', display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
            width: '18px', height: '18px', borderRadius: '50%', flexShrink: '0', cursor: 'ns-resize',
          },
          onpointerdown: (e) => e.stopPropagation(),
          onclick: (e) => e.stopPropagation(),
        }, needle);
        HX.bindDrag(dial, () => ({ trackId: t.id, param: 'pan' }), {
          min: -1, max: 1, sens: 0.01, step: 0.02, reset: 0,
          label: (op, v) => t.name + ' pan ' + HX.fmtPan(v),
        });
        r.miniPan = dial;
        r.miniPanNeedle = needle;
        return dial;
      };
      if (emu === 'ableton') {
        const actLbl = trackNum != null ? String(trackNum) : 'M';
        r.m = h('button.tog.m.emu-abl-act', { 'data-info': 'Track Activator (Mute ' + t.name + ') · M on the selected track', 'aria-label': 'Mute ' + t.name, onclick: muteClick }, actLbl);
        r.s = h('button.tog.s', { 'data-info': 'Solo ' + t.name + ' · Alt-click for exclusive solo · S on the selected track', 'aria-label': 'Solo ' + t.name, onclick: soloClick }, 'S');
        ctl.append(r.m, r.s);
        if (!t.isReturn) {
          r.r = h('button.tog.r', { 'data-info': 'Arm ' + t.name + ' for recording', 'aria-label': 'Record arm ' + t.name, onclick: armClick }, '●');
          ctl.append(r.r);
        }
        if (emu === 'reaper') appendReaperTcpButtons(t, ctl);
        r.ablVol = h('span.val.emu-abl-vol', { 'data-info': 'Volume (dB) · drag, shift = fine, double-click = 0 dB' });
        HX.bindDrag(r.ablVol, () => ({ trackId: t.id, param: 'fader' }), { toPos: HX.dbToPos, fromPos: (p) => Math.round(HX.posToDb(p) * 10) / 10, sens: 0.004, reset: 0, label: (op, v) => t.name + ' volume ' + HX.fmtDb(v) + ' dB' });
        ctl.append(r.ablVol);
      } else if (emu === 'logic') {
        r.m = h('button.tog.m.emu-logic-m', { 'data-info': 'Mute ' + t.name + ' · M on the selected track', 'aria-label': 'Mute ' + t.name, onclick: muteClick }, 'M');
        r.s = h('button.tog.s.emu-logic-s', { 'data-info': 'Solo ' + t.name + ' · Alt-click for exclusive solo · S on the selected track', 'aria-label': 'Solo ' + t.name, onclick: soloClick }, 'S');
        ctl.append(r.m, r.s);
        if (!t.isReturn) {
          r.r = h('button.tog.r.emu-logic-r', { 'data-info': 'Arm ' + t.name + ' for recording', 'aria-label': 'Record arm ' + t.name, onclick: armClick }, 'R');
          r.inpMon = h('button.tog.emu-logic-i', { type: 'button', 'data-info': 'Input Monitoring for ' + t.name, 'aria-label': 'Input monitoring ' + t.name, onclick: (e) => { e.stopPropagation(); toggleInputMonitor(t); } }, 'I');
          ctl.append(r.r, r.inpMon);
        }
        ctl.append(makeInlineSlider('emu-logic-vol-slider'), makeMiniPan('emu-logic-pan'));
      } else if (emu === 'pt') {
        r.m = h('button.tog.m.emu-pt-mute', { 'data-info': 'Mute ' + t.name + ' · M on the selected track', 'aria-label': 'Mute ' + t.name, onclick: muteClick }, 'M');
        r.s = h('button.tog.s.emu-pt-solo', { 'data-info': 'Solo ' + t.name + ' · Alt-click for exclusive solo · S on the selected track', 'aria-label': 'Solo ' + t.name, onclick: soloClick }, 'S');
        if (!t.isReturn) {
          r.r = h('button.tog.r.emu-pt-rec', { 'data-info': 'Arm ' + t.name + ' for recording', 'aria-label': 'Record arm ' + t.name, onclick: armClick }, '●');
          r.inpMon = h('button.tog.emu-pt-inp', { type: 'button', 'data-info': 'Input Monitoring for ' + t.name, 'aria-label': 'Input monitoring ' + t.name, onclick: (e) => { e.stopPropagation(); toggleInputMonitor(t); } }, 'I');
          ctl.append(r.r, r.inpMon, r.s, r.m);
        } else {
          ctl.append(r.s, r.m);
        }
        ctl.append(
          h('span.emu-pt-badge.emu-pt-view', { title: 'Track view' }, t.kind === 'midi' ? 'notes' : 'waveform'),
          h('span.emu-pt-badge.emu-pt-auto', { title: 'Automation mode' }, 'read')
        );
      } else if (emu === 'gb') {
        r.m = h('button.tog.m.emu-gb-mute', { 'data-info': 'Mute ' + t.name + ' · M on the selected track', 'aria-label': 'Mute ' + t.name, onclick: muteClick }, emuGbMuteSvg());
        r.s = h('button.tog.s.emu-gb-solo', { 'data-info': 'Solo ' + t.name + ' · Alt-click for exclusive solo · S on the selected track', 'aria-label': 'Solo ' + t.name, onclick: soloClick }, emuGbSoloSvg());
        ctl.append(r.m, r.s, makeInlineSlider('emu-gb-vol-slider'), makeMiniPan('emu-gb-pan'));
      } else {
        r.m = h('button.tog.m', { 'data-info': 'Mute ' + t.name + ' · M on the selected track', 'aria-label': 'Mute ' + t.name, onclick: muteClick }, 'M');
        r.s = h('button.tog.s', { 'data-info': 'Solo ' + t.name + ' · Alt-click for exclusive solo · S on the selected track', 'aria-label': 'Solo ' + t.name, onclick: soloClick }, 'S');
        ctl.append(r.m, r.s);
        if (!t.isReturn) {
          r.r = h('button.tog.r', { 'data-info': 'Arm ' + t.name + ' for recording', 'aria-label': 'Record arm ' + t.name, onclick: armClick }, '●');
          ctl.append(r.r);
        }
        if (emu === 'reaper') appendReaperTcpButtons(t, ctl);
      }
      if (!t.isReturn) {
        r.bta = h('button.tog.bta', {
          type: 'button',
          'data-track-bta': t.id,
          'data-info': 'Back to Arrangement · return ' + t.name + ' from Session to Arrangement playback',
          'aria-label': 'Back to Arrangement · ' + t.name,
          'aria-pressed': 'false',
          title: 'Back to Arrangement (' + t.name + ')',
          hidden: true,
          onpointerdown: (e) => e.stopPropagation(),
          onclick: (e) => {
            e.stopPropagation();
            if (typeof HX.backToArrangement === 'function') HX.backToArrangement(t.id);
          },
        }, '▤');
        ctl.append(r.bta);
      }
      const tk = !t.isReturn && HX.takes && HX.takes.toggle(t); if (tk) ctl.append(tk);   // show / hide take lanes
      const au = HX.auto && HX.auto.toggle(t); if (au) ctl.append(au);                    // choose automation lanes
      const mp = !t.isReturn && HX.mpe && HX.mpe.toggle(t);
      if (mp) {
        mp.textContent = mp.getAttribute('aria-pressed') === 'true' ? 'MPE ▾' : 'MPE';
        ctl.append(mp);
      }
    }
    const midRow = h('div.th-mid-row', isAppleEmu ? { style: { width: '100%' } } : null, subRow, ctl);
    const name = h('div.th-name', {
      style: isAppleEmu ? { flexDirection: 'column', alignItems: 'stretch', justifyContent: 'center', gap: '2px' } : null,
      ondblclick: (e) => {
        if (e && e.target && e.target.closest && e.target.closest('button, input, .val')) return;
        if (t.isMaster) { if (HX.openMasterDevices) HX.openMasterDevices(); }
        else toggleFoldTrack(t);
      },
      'data-info': t.name + (t.isMaster ? ' · double-click to open Master device chain' : (t.kind === 'midi' && t.real && !t.devices.length ? ' · its notes are here but it has no instrument, so it makes no sound: add one in Devices below (+)' + (kitHere ? ', or click the line under its name for a drum kit' : '') : '') + ' · double-click: small, or back to the usual height · drag the lower edge of this header for any height · ⌘R to rename'),
    }, nameRow, midRow);
    const ctl2 = h('div.th-ctl2');
    r.vol = h('span.val', { 'data-info': 'Volume (dB) · drag, shift = fine, double-click = 0 dB' });
    HX.bindDrag(r.vol, () => ({ trackId: t.id, param: 'fader' }), { toPos: HX.dbToPos, fromPos: (p) => Math.round(HX.posToDb(p) * 10) / 10, sens: 0.004, reset: 0, label: (op, v) => t.name + ' volume ' + HX.fmtDb(v) + ' dB' });
    ctl2.append(r.vol);
    if (!t.isMaster) {
      r.pan = h('span.val', { 'data-info': 'Pan · drag, double-click = centre' });
      HX.bindDrag(r.pan, () => ({ trackId: t.id, param: 'pan' }), { min: -1, max: 1, sens: 0.01, step: 0.02, reset: 0, label: (op, v) => t.name + ' pan ' + HX.fmtPan(v) });
      ctl2.append(r.pan);
    }
    const visSends = (t.sends || []).filter((s) => !(HX.isInternalSidechainSend && HX.isInternalSidechainSend(s, S.session && S.session.returns)));
    if (visSends.length) {
      r.send = h('span.val', { 'data-info': 'Send to ' + visSends[0].name + ' (dB)' });
      HX.bindDrag(r.send, () => ({ trackId: t.id, param: 'send', key: visSends[0].index }), { toPos: HX.dbToPos, fromPos: (p) => Math.round(HX.posToDb(p) * 10) / 10, sens: 0.004, reset: -193, label: (op, v) => t.name + ' → ' + visSends[0].name + ' ' + HX.fmtDb(v) + ' dB' });
      ctl2.append(h('span.label', null, 'A'), r.send);
    }
    if (!t.isMaster && !t.isReturn && HX.cueMon && typeof HX.cueMon.renderMonitorCycleBtn === 'function') {
      const monBtn = HX.cueMon.renderMonitorCycleBtn(t);
      if (monBtn) {
        monBtn.hidden = (tier === 's');
        r.monBtn = monBtn;
        ctl2.append(monBtn);
      }
    }
    el.append(h('i.chip' + (emu === 'pt' ? '.emu-pt-bar' : ''), { style: { background: t.color } }), name, r.meter);
    if (HX.groups) HX.groups.decorateHeader(t, el, name);   /* group bus header / member indent: js/groups.js */
    el.addEventListener('contextmenu', (e) => {
      e.preventDefault();
      if (!HX.isTrackSelected || !HX.isTrackSelected(t.id)) HX.select(t.id);
      if (!HX.openContextMenu) return;
      const curMon = String(t.monitor || 'auto').toLowerCase();
      const monNorm = (curMon === 'in' || curMon === 'input') ? 'input' : (curMon === 'off' || curMon === 'disk') ? 'disk' : 'auto';
      const monLabel = monNorm === 'input' ? 'In' : monNorm === 'disk' ? 'Off' : 'Auto';
      const setMon = (mode) => {
        if (HX.cueMon && typeof HX.cueMon.setTrackMonitor === 'function') {
          HX.cueMon.setTrackMonitor(t, mode).then(() => syncHeader(t)).catch((err) => {
            if (HX.toast) HX.toast('Monitor: ' + err.message, 3000);
          });
        } else {
          t.monitor = mode;
          HX.emit('param', { trackId: t.id, param: 'monitor', value: mode });
          syncHeader(t);
        }
      };
      const items = [
        { header: t.name },
        HX.askAIForSelection && { label: '✦ Ask AI about ' + t.name + '…', run: () => HX.askAIForSelection({ kind: 'track', track: t }) },
        { sep: true },
        !t.isMaster && { label: 'Rename', kbd: '⌘R', run: () => HX.renameSelectedTrack && HX.renameSelectedTrack() },
        !t.isMaster && !t.isReturn && {
          label: 'Duplicate Track',
          run: () => HX.duplicateTrack && HX.duplicateTrack(t.id),
        },
        !t.isMaster && { label: 'Delete Track', kbd: '⌫', danger: true, run: () => HX.deleteTrack && HX.deleteTrack(t) },
        { sep: true },
        { label: 'Insert Audio Track', kbd: '⌘T', run: () => HX.addTrack && HX.addTrack('audio') },
        { label: 'Insert MIDI Track', kbd: '⇧⌘T', run: () => HX.addTrack && HX.addTrack('midi') },
        { label: 'Insert Return / Bus', kbd: '⌥⌘T', run: () => HX.addTrack && HX.addTrack('bus') },
        { sep: true },
        !t.isMaster && { label: t.mute ? 'Unmute Track' : 'Mute Track', kbd: 'M', checked: !!t.mute, run: () => HX.edit({ trackId: t.id, param: 'mute' }, !t.mute, (t.mute ? 'Unmute ' : 'Mute ') + t.name) },
        !t.isMaster && { label: t.solo ? 'Unsolo Track' : 'Solo Track', kbd: 'S', checked: !!t.solo, run: () => HX.soloTrack(t, false) },
        !t.isMaster && !t.isReturn && { label: t.arm ? 'Disarm Recording' : 'Arm for Recording', checked: !!t.arm, run: () => HX.armTrack(t) },
        !t.isMaster && !t.isReturn && {
          label: 'Input Monitoring: ' + monLabel + ' ▸',
          run: () => {
            HX.openContextMenu(e.clientX, e.clientY, [
              { header: t.name + ' · Input Monitoring' },
              { label: 'Auto', checked: monNorm === 'auto', run: () => setMon('auto') },
              { label: 'In', checked: monNorm === 'input', run: () => setMon('input') },
              { label: 'Off', checked: monNorm === 'disk', run: () => setMon('disk') },
            ], t.name + ' input monitoring');
          },
        },
        !t.isMaster && !t.isReturn && { sep: true },
        !t.isMaster && !t.isReturn && {
          label: t.frozen ? 'Unfreeze Track' : 'Freeze Track',
          checked: !!t.frozen,
          run: () => (HX.toggleFreeze ? HX.toggleFreeze(t) : HX.edit({ trackId: t.id, param: 'frozen' }, !t.frozen, (t.frozen ? 'Unfreeze ' : 'Freeze ') + t.name)),
        },
        !t.isMaster && !t.isReturn && {
          label: 'Flatten Track / Bounce in Place',
          run: () => bounceTrack(t),
        },
        !t.isMaster && HX.trackOrganizer && {
          label: 'Auto-Organize & Color All Tracks…',
          kbd: '⌥⇧O',
          run: () => HX.trackOrganizer.open(),
        },
        !t.isMaster && !t.isReturn && {
          label: LT.isLinked(t.id) ? 'Unlink Track Editing' : 'Link Selected Tracks (Phase-Locked)',
          checked: LT.isLinked(t.id),
          run: () => {
            if (LT.isLinked(t.id)) LT.unlink([t.id]);
            else LT.toggleLinkSelected();
          },
        },
        !t.isMaster && { sep: true },
        !t.isMaster && { label: t.height <= TV.MIN + 4 ? 'Unfold Track Height' : 'Fold Track Height', run: () => toggleFoldTrack(t) },
        HX.auto && HX.auto.setMode && { label: 'Show Automation', kbd: 'A', run: () => HX.auto.setMode(true) },
        !t.isMaster && { sep: true },
        !t.isMaster && {
          swatches: HX.STUDIO_COLORS, active: t.color, label: 'Track Color',
          onPick: (col) => HX.edit({ trackId: t.id, param: 'color' }, col, t.name + ' color'),
        },
        !t.isMaster && !t.isReturn && HX.assignTrackColorToClips && { label: 'Assign Track Color to Clips', run: () => HX.assignTrackColorToClips(t) },
        { sep: true },
        { label: 'Add Device / Plug-in…', run: () => { const app = HX.$('#app'); if (app && app.classList.contains('bottom-min') && HX.toggleBottom) HX.toggleBottom(); if (HX.openDevicePicker) HX.openDevicePicker(t, el); } },
      ];
      HX.openContextMenu(e.clientX, e.clientY, items, t.name + ' track options');
    });
    el.addEventListener('dblclick', (e) => {
      if (t.miniMuted) return;
      if (e.target && e.target.closest && e.target.closest('button, input, select, .th-size, .fader, .knob, .tog')) return;
      HX.select(t.id);
      const app = HX.$('#app');
      if (app && app.classList.contains('bottom-min') && typeof HX.toggleBottom === 'function') HX.toggleBottom();
      S.ui.bottom = 'devices';
      HX.emit('bottom');
    });
    el.append(ctl2, sizer(t, r));       /* the volume / pan row is hidden by the header's tier (css: .th-s) when the row is short */
    hdrRefs[t.id] = r;
    syncHeader(t);
    return el;
  }
  /* the lower edge of a header: drag it to make the track taller or shorter (⌥-drag: every track), double-click for the
     usual height; with the keyboard it is a separator: ↑ ↓ change it (⇧ = fine), Home / End the smallest and tallest,
     Enter the usual height. The header is resized in place while dragging (drawn again only when the track list changes). */
  function sizer(t, r) {
    const info = 'Track height of ' + t.name + ' · drag up or down (⌥-drag: every track) · double-click: the usual height · keys ↑ ↓, Home, End, Enter';
    const el = h('div.th-size', { role: 'separator', 'aria-orientation': 'horizontal', tabindex: '0', title: 'Drag to change the track height', 'data-info': info,
      'aria-label': 'Height of ' + t.name, 'aria-valuemin': String(TV.MIN), 'aria-valuemax': String(TV.MAX), 'aria-valuenow': String(t.height) });
    r.size = el;
    el.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      e.preventDefault(); e.stopPropagation();
      const y0 = e.clientY, h0 = trackRowHeight(t);
      let moved = false;
      try { el.setPointerCapture(e.pointerId); } catch (err) {}
      el.classList.add('drag');
      const mv = (ev) => {
        const minH = t.isMaster ? masterRowHeight(t, true) : scaledMinRowH();
        const v = Math.max(minH, TV.clampH(h0 + ev.clientY - y0));
        if ((ev.altKey ? TV.setAll(v) : TV.set(t, v))) { moved = true; syncHeights(); }
      };
      /* on the window, not on the handle: a header drawn again mid-drag removes the handle, and the drag still ends and saves */
      const up = () => { window.removeEventListener('pointermove', mv); window.removeEventListener('pointerup', up); window.removeEventListener('pointercancel', up); el.classList.remove('drag'); if (moved) { TV.save(); syncFoldBtn(); } };
      window.addEventListener('pointermove', mv); window.addEventListener('pointerup', up); window.addEventListener('pointercancel', up);
    });
    el.addEventListener('dblclick', (e) => { e.stopPropagation(); if (TV.reset(t)) { TV.save(); syncHeights(); syncFoldBtn(); } });
    el.addEventListener('click', (e) => e.stopPropagation());
    el.addEventListener('keydown', (e) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const v = TV.keyHeight(e.key, t.height, e.shiftKey);
      if (v == null) return;
      e.preventDefault(); e.stopPropagation();
      if (TV.set(t, v)) { TV.save(); syncHeights(); syncFoldBtn(); }
    });
    return el;
  }
  /* heights changed: every header takes its new height and tier where it stands, and the lanes are drawn again */
  function syncHeights() {
    for (const id in hdrRefs) {
      const r = hdrRefs[id], t = HX.track(id); if (!t) continue;
      const rowH = trackRowHeight(t);
      r.el.style.height = rowH + 'px';
      r._mh = 0;
      const tier = TV.tier(rowH);
      ['s', 'm', 'l'].forEach((k) => r.el.classList.toggle('th-' + k, k === tier));
      r.el.classList.toggle('th-compact-sub', rowH < 72);
      r.el.classList.toggle('th-compact-ctl', rowH < 68);
      if (r.size) r.size.setAttribute('aria-valuenow', String(t.height));
      syncFoldTriangle(r, t);
      if (r.monBtn) r.monBtn.hidden = (tier === 's');
    }
    A.dirty = true;
  }
  A.syncHeights = syncHeights;
  /* A header is synced for every track on each selection, AI preview and cue change, and for its own track on every
     step of a fader or clip drag: each write below happens only when the value changed, so an unchanged header costs
     a few comparisons and no DOM work. */
  const setTxt = (el, v) => { if (el && el.textContent !== v) el.textContent = v; };
  const setAttr = (el, k, v) => {
    if (!el || !el.setAttribute) return;
    if (!el.getAttribute || el.getAttribute(k) !== v) el.setAttribute(k, v);
  };
  /* A group whose own Solo is off while a track inside it is soloed: the group is still heard (its soloed tracks play
     through it), so its Solo button shows an outline. Without it a folded group gave no sign of why the rest of the
     song went silent. */
  function groupSoloInside(t) {
    if (!t || t.solo || !HX.groups || typeof HX.groups.ofBus !== 'function') return false;
    const g = HX.groups.ofBus(t);
    if (!g) return false;
    const seen = new Set([t.id]);
    const walk = (grp) => {
      const ms = (grp && grp.members) || [];
      for (let i = 0; i < ms.length; i++) {
        const m = HX.track(ms[i].trackId);
        if (!m || seen.has(m.id)) continue;
        seen.add(m.id);
        if (m.solo) return true;
        const sub = HX.groups.ofBus(m);
        if (sub && walk(sub)) return true;
      }
      return false;
    };
    return walk(g);
  }
  A.groupSoloInside = groupSoloInside;
  function syncSoloButton(r, t) {
    if (!r || !r.s) return;
    const on = !!t.solo, inside = !on && groupSoloInside(t);
    r.s.classList.toggle('on', on);
    r.s.classList.toggle('solo-inside', inside);
    setAttr(r.s, 'aria-pressed', inside ? 'mixed' : String(on));
    if (r.s._soloInside !== inside) {
      r.s._soloInside = inside;
      if (r.s.style) {
        r.s.style.boxShadow = inside ? 'inset 0 0 0 2px #5aa8ff' : '';
        r.s.style.color = inside ? '#5aa8ff' : '';
      }
      if (inside) { r.s._soloTitle = r.s.getAttribute ? r.s.getAttribute('title') : null; setAttr(r.s, 'title', 'A track inside this group is soloed'); }
      else if (r.s._soloTitle) setAttr(r.s, 'title', r.s._soloTitle);
      else if (r.s.removeAttribute) r.s.removeAttribute('title');
    }
  }
  /* the group headers above a track whose Solo changed */
  function syncSoloAncestors(t) {
    if (!t || !HX.groups || typeof HX.groups.ancestors !== 'function') return;
    const anc = HX.groups.ancestors(t);
    for (let i = 0; i < anc.length; i++) {
      const bus = anc[i] && anc[i].busId ? HX.track(anc[i].busId) : null;
      if (bus && hdrRefs[bus.id]) syncSoloButton(hdrRefs[bus.id], bus);
    }
  }
  function syncHeader(t) {
    const r = hdrRefs[t.id]; if (!r) return;
    const dispName = (t.isMaster && r.emu === 'ableton') ? 'Main' : t.name;
    r.el.classList.toggle('sel', HX.isTrackSelected(t.id));
    r.el.classList.toggle('frozen', !!t.frozen);
    setTxt(r.nameEl, dispName);
    if (r.freezeBadge && r.freezeBadge.hidden !== !t.frozen) r.freezeBadge.hidden = !t.frozen;
    setAttr(r.el, 'aria-label', dispName);
    const dbTxt = HX.fmtDb(t.faderDb);
    setTxt(r.vol, dbTxt);
    setTxt(r.ablVol, dbTxt);
    if (r.inlineVol && document.activeElement !== r.inlineVol) {
      const pos = String(HX.dbToPos ? HX.dbToPos(t.faderDb) : 0.75);
      if (r.inlineVol.value !== pos) r.inlineVol.value = pos;
    }
    HX.markHeld(r.vol, { trackId: t.id, param: 'fader' }); HX.markHeld(r.pan, { trackId: t.id, param: 'pan' });
    if (r.send) HX.markHeld(r.send, { trackId: t.id, param: 'send', key: t.sends[0].index });
    if (r.pan) setTxt(r.pan, HX.fmtPan(t.pan));
    if (r.miniPan) {
      const p = Number(t.pan) || 0;
      if (r.miniPan._p !== p) {
        r.miniPan._p = p;
        r.miniPan.title = 'Pan: ' + HX.fmtPan(p);
        r.miniPan.setAttribute('aria-valuenow', String(p));
        if (r.miniPanNeedle) r.miniPanNeedle.style.transform = 'rotate(' + Math.round(p * 135) + 'deg)';
      }
    }
    if (r.send) setTxt(r.send, HX.fmtDb(t.sends[0].db));
    if (r.m) {
      r.m.classList.toggle('on', !!t.mute);
      setAttr(r.m, 'aria-pressed', String(!!t.mute));
      if (r.emu === 'ableton') {
        r.m.classList.toggle('emu-act-on', !t.mute);
        r.m.classList.toggle('off', !!t.mute);
        setAttr(r.m, 'data-active', String(!t.mute));
      }
    }
    syncSoloButton(r, t);
    r.r && (r.r.classList.toggle('on', !!t.arm), setAttr(r.r, 'aria-pressed', String(!!t.arm)));
    if (r.inpMon) {
      const monIn = String(t.monitor || '').toLowerCase();
      const on = monIn === 'input' || monIn === 'in';
      r.inpMon.classList.toggle('on', on);
      setAttr(r.inpMon, 'aria-pressed', String(on));
    }
    if (r.bta) {
      const overridden = !!(HX.cues && typeof HX.cues.isTrackOverridden === 'function' && HX.cues.isTrackOverridden(t.id));
      if (r.bta.hidden !== !overridden) r.bta.hidden = !overridden;
      r.bta.classList.toggle('on', overridden);
      setAttr(r.bta, 'aria-pressed', String(overridden));
      setAttr(r.bta, 'aria-label', 'Back to Arrangement · ' + t.name);
      const btaTitle = 'Back to Arrangement (' + t.name + ')';
      if (r.bta.title !== btaTitle) r.bta.title = btaTitle;
    }
    if (r.monBtn && typeof r.monBtn._sync === 'function') r.monBtn._sync(t);
    syncLatencyBadge(r, t);
    const pv = HX.preview;
    if (r.vol) r.vol.classList.toggle('ai', !!(pv && pv.touches(t.id, 'vol')));
    if (r.pan) r.pan.classList.toggle('ai', !!(pv && pv.touches(t.id, 'pan')));
    if (r.send) r.send.classList.toggle('ai', !!(pv && pv.touches(t.id, 'send')));
  }
  HX.renameSelectedTrack = function () {
    const why = HX.editBlocked && HX.editBlocked();
    if (why) { HX.toast(why, 3600); return false; }
    const hidden = (t) => !!(t && HX.groups && HX.groups.hidden(t));
    const sel0 = HX.track(S.ui.trackId), sel = hidden(sel0) ? null : sel0;
    if (!sel) { HX.toast('Select a track to rename'); return false; }
    if (sel.isMaster) { HX.toast('Master cannot be renamed'); return false; }
    if (S.ui.view !== 'arrange' && HX.setView) HX.setView('arrange');
    const r = hdrRefs[sel.id];
    if (!r || !r.nameWrap || !r.nameEl) return false;
    const existing = r.nameWrap.querySelector('input.th-rename');
    if (existing) { existing.focus(); existing.select(); return true; }
    const inp = h('input.th-rename', { type: 'text', value: sel.name, 'aria-label': 'Rename ' + sel.name, spellcheck: 'false', autocomplete: 'off' });
    r.nameEl.hidden = true;
    r.nameWrap.insertBefore(inp, r.nameEl);
    let done = false;
    const finish = (commit) => {
      if (done) return;
      done = true;
      const next = inp.value.trim();
      inp.remove();
      r.nameEl.hidden = false;
      if (commit && next && next !== sel.name) {
        HX.edit({ trackId: sel.id, param: 'name' }, next, 'Rename ' + sel.name + ' to ' + next);
      }
      /* the rename re-draws the headers (and the Mixer): focus the header row as it is now */
      const back = hdrRefs[sel.id] || r;
      try { back.el.focus({ preventScroll: true }); } catch (e) {}
    };
    inp.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter') { ev.preventDefault(); ev.stopPropagation(); finish(true); }
      else if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); finish(false); }
    });
    inp.addEventListener('pointerdown', (ev) => ev.stopPropagation());
    inp.addEventListener('dblclick', (ev) => ev.stopPropagation());
    inp.addEventListener('blur', () => finish(true));
    inp.focus();
    inp.select();
    return true;
  };
  HX.on('param', (op) => {
    if (!op || op.param === 'devParam') return;
    const t = HX.track(op.trackId);
    if (t) syncHeader(t);
    if (t && op.param === 'solo') syncSoloAncestors(t);   // a group header shows that a track inside it is soloed
    if (op.param === 'name') { HX.emit('session-light'); HX.emit('select'); A.dirty = true; }
    if (/^(clip|mute|solo|fader|frozen)/.test(op.param)) A.dirty = true;
  });
  HX.on('select', () => { HX.allTracks().forEach(syncHeader); A.dirty = true; });
  HX.on('preview', () => { HX.allTracks().forEach(syncHeader); A.dirty = true; });
  HX.on('findings', () => (A.dirty = true));
  HX.on('peaks', () => (A.dirty = true));
  HX.on('low-latency', () => { HX.allTracks().forEach((t) => syncLatencyBadge(hdrRefs[t.id], t)); });
  HX.on('cue-monitor', () => { HX.allTracks().forEach(syncHeader); });
  const syncTrackBtaHeaders = () => {
    HX.allTracks().forEach((t) => {
      const r = hdrRefs[t.id];
      if (!r || !r.bta) return;
      const overridden = !!(HX.cues && typeof HX.cues.isTrackOverridden === 'function' && HX.cues.isTrackOverridden(t.id));
      r.bta.hidden = !overridden;
      r.bta.classList.toggle('on', overridden);
      r.bta.setAttribute('aria-pressed', String(overridden));
    });
  };
  HX.on('bta-state', syncTrackBtaHeaders);
  HX.on('cues', syncTrackBtaHeaders);
  HX.on('cues-structure', syncTrackBtaHeaders);
  HX.on('launch', syncTrackBtaHeaders);
  HX.on('back-to-arrangement', syncTrackBtaHeaders);

  /* ── drawing ── */
  let lastTopSig = '';
  function draw() {
    const w = lanesWrap.clientWidth;
    const R = rows();
    const scrollY = body ? Math.max(0, Math.floor(body.scrollTop)) : 0;
    const bodyH = body && body.clientHeight > 60 ? body.clientHeight : 900;
    /* Cap canvas texture height to the visible viewport (+buffer) so 150–500 track sessions never
       exceed WebKit/WKWebView's 16,384px max GPU texture limit (~8 MB vs ~280 MB at 191 tracks). */
    const viewH = Math.min(R.total, Math.max(200, bodyH + 160));
    const paintY = Math.max(0, Math.min(Math.max(0, R.total - viewH), scrollY));
    if (lanesWrap && lanesWrap.style) lanesWrap.style.height = R.total + 'px';
    const ctx = HX.fitCanvas(lanesCv, w, viewH);
    if (lanesCv && lanesCv.style) {
      lanesCv.style.position = 'absolute';
      lanesCv.style.top = '0px';
      lanesCv.style.left = '0px';
      lanesCv.style.transform = paintY > 0 ? ('translate3d(0,' + paintY + 'px,0)') : '';
    }
    if (typeof ctx.save === 'function') ctx.save();
    if (paintY > 0 && typeof ctx.translate === 'function') ctx.translate(0, -paintY);
    const z = S.ui.zoom, sx = S.ui.scrollX;
    /* only the rows that touch the canvas are drawn, which keeps a redraw of a 200-track session about as cheap
       as one of ten. The cut is the canvas itself: a row past its edge has no pixels to land on (a margin here
       drew clip titles into nothing on the first paints, while the window was still settling its height) */
    const vTop = paintY, vBot = paintY + viewH;
    const visTop = paintY, visH = viewH;
    const inView = (r) => r.y + r.hgt > vTop && r.y < vBot;
    ctx.fillStyle = colors['--bg0']; ctx.fillRect(0, visTop, w, visH);
    // selected lane tint + lane separators
    R.forEach((r) => {
      if (!inView(r)) return;
      if (r.t.id === S.ui.trackId) { ctx.fillStyle = colors.light ? 'rgba(0,0,0,.035)' : 'rgba(255,255,255,.025)'; ctx.fillRect(0, r.y, w, r.hgt); }
      ctx.fillStyle = colors['--line']; ctx.fillRect(0, r.y + r.hgt - 1, w, 1);
    });
    // returns gap
    const gy = R.find((r) => r.t.isReturn || r.t.isMaster).y - GAP;
    if (gy + GAP >= visTop && gy <= visTop + visH) { ctx.fillStyle = colors['--bg1']; ctx.fillRect(0, gy, w, GAP); }
    // grid
    /* bars from the tempo map (js/tempogrid.js): a tempo change or a ramp moves them; zoomed far out every 2nd,
       4th… bar, never a solid wash. Between them, lines for the active grid setting (its step in music beats, so
       they follow the tempo map too). */
    const GL = HX.grid.lines(Math.floor(sx), Math.ceil(B(w)), z);
    for (const gl of GL) {
      if (gl.kind !== 'bar') continue;
      const x = Math.round(X(gl.at)) + 0.5;
      ctx.fillStyle = (gl.bar - 1) % (4 * GL.step) === 0 ? colors['--grid2'] : colors['--grid1'];
      ctx.fillRect(x, visTop, 1, visH);
    }
    const step = snapBeats();
    if (step < 4 && step * z >= 6) {
      const tm = HX.grid.get();
      const m0 = Math.max(0, HX.grid.music(Math.max(0, sx))), m1 = HX.grid.music(Math.max(0, B(w)));
      ctx.fillStyle = colors['--grid1'];
      for (let i = Math.floor(m0 / step), i1 = Math.ceil(m1 / step); i <= i1; i++) {
        const mb = i * step, bar = tm.beatToBar(mb);
        if (Math.abs(bar - Math.round(bar)) < 1e-6) continue;          // a bar line is drawn above
        const x = Math.round(X(HX.grid.view(mb))) + 0.5;
        ctx.globalAlpha = Math.abs(mb - Math.round(mb)) < 1e-6 ? 0.5 : 0.3;
        ctx.fillRect(x, visTop, 1, visH);
      }
      ctx.globalAlpha = 1;
    }
    // loop
    const L = S.session.loop;
    if (L.on) { ctx.fillStyle = colors['--acc-2']; ctx.globalAlpha = 0.35; ctx.fillRect(X(L.start), visTop, (L.end - L.start) * z, visH); ctx.globalAlpha = 1; }
    // clips
    R.forEach((r) => {
      if (!inView(r)) return;
      if (r.autoLane) return HX.auto.drawLane(ctx, r, { X, w, colors });
      if (r.tempoLane) return HX.auto.drawTempo(ctx, r, { X, w, colors });
      if (r.tempoMapLane) return HX.tempoMapLane.drawLane(ctx, r, { X, B, w, colors });
      if (r.chordLane) return HX.chordTrack.draw(ctx, r, { X, w, colors });
      if (r.lyricsLane) return HX.lyrics.draw(ctx, r, { X, w, colors });
      if (r.lane) return HX.takes.drawLane(ctx, r, { X, w, colors, drawClip });
      if (r.t && r.t.isMaster) { drawMasterWave(ctx, r, w); return; }
      if (r.t && r.t.isGroup && r.group) { drawGroupRow(ctx, r, w); return; }
      r.t.clips.forEach((c) => {
        const x0 = X(c.start), x1 = X(c.start + c.len);
        if (x1 < 0 || x0 > w) return;
        drawClip(ctx, r.t, c, x0, r.y + 1, x1 - x0, r.hgt - 2);
      });
      if (HX.xfade) HX.xfade.drawTrack(ctx, r, { X, w, colors });
    });
    if (HX.tempoMapLane && HX.tempoMapLane.drawOverlay) HX.tempoMapLane.drawOverlay(ctx, { R, X, B, w, visTop, visH, inView, colors });
    // Ableton-style time selection highlight overlay
    const ts = S.ui && S.ui.timeSel;
    if (ts && ts.end > ts.start + 1e-6) {
      const tx0 = X(ts.start), tx1 = X(ts.end), tw = Math.max(1, tx1 - tx0);
      if (tx1 >= 0 && tx0 <= w) {
        const wanted = Array.isArray(ts.trackIds) && ts.trackIds.length ? new Set(ts.trackIds) : null;
        const fillCol = colors.light ? 'rgba(34, 122, 230, 0.22)' : 'rgba(88, 178, 255, 0.24)';
        const edgeCol = colors.light ? 'rgba(26, 108, 212, 0.88)' : 'rgba(130, 206, 255, 0.92)';
        ctx.save();
        R.forEach((r) => {
          if (!inView(r) || r.lane || r.autoLane || r.tempoLane || !r.t || r.t.isMaster || r.t.isReturn) return;
          if (wanted && !wanted.has(r.t.id)) return;
          ctx.fillStyle = fillCol;
          ctx.fillRect(tx0, r.y + 1, tw, Math.max(2, r.hgt - 2));
          ctx.fillStyle = edgeCol;
          ctx.fillRect(Math.round(tx0), r.y + 1, 1.5, Math.max(2, r.hgt - 2));
          ctx.fillRect(Math.round(tx1) - 1, r.y + 1, 1.5, Math.max(2, r.hgt - 2));
        });
        if (typeof ctx.restore === 'function') ctx.restore();
      }
    }
    // Ableton-style insert cursor line directly on the clicked track/clip (visible even while playhead plays elsewhere)
    const ib = S.ui && typeof S.ui.insertBeat === 'number' ? S.ui.insertBeat : null;
    if (ib != null && !(ts && ts.end > ts.start + 1e-6)) {
      const ix = Math.round(X(ib));
      if (ix >= 0 && ix <= w) {
        const selClip = S.ui.clipId && HX.findClip ? HX.findClip(S.ui.clipId) : null;
        const targetTid = (selClip && selClip.track && selClip.track.id) || S.ui.trackId || null;
        const trRow = targetTid ? R.find((r) => r.t && r.t.id === targetTid && !r.lane && !r.autoLane && !r.tempoLane) : null;
        if (trRow && inView(trRow)) {
          ctx.save();
          ctx.fillStyle = 'rgba(0,0,0,0.75)';
          ctx.fillRect(ix - 1, trRow.y + 1, 4, Math.max(2, trRow.hgt - 2));
          ctx.fillStyle = '#ffffff';
          ctx.fillRect(ix, trRow.y + 1, 2, Math.max(2, trRow.hgt - 2));
          if (typeof ctx.restore === 'function') ctx.restore();
        }
      }
    }
    // review findings: thin violet ticks on their lanes
    if (S.findings.length && S.ui.view === 'arrange') S.findings.forEach((f) => {
      if (f.status === 'skipped') return;
      const r = R.find((r) => r.t.id === f.track); if (!r || !inView(r)) return;
      const x = Math.round(X(f.at)) + 0.5;
      ctx.fillStyle = f.status === 'approved' ? (colors['--ok'] || HX.css('--ok')) : colors['--ai'];
      ctx.beginPath(); ctx.moveTo(x - 4, r.y + 1); ctx.lineTo(x + 4, r.y + 1); ctx.lineTo(x, r.y + 6); ctx.fill();
    });
    if (typeof ctx.restore === 'function') ctx.restore();
    const lp = S.session && S.session.loop;
    const topSig = [
      w, sx, z,
      S.session ? (S.session.lengthBeats || 0) : 0,
      S.session ? (S.session.tempo || 0) : 0,
      S.ui ? (S.ui.rulerMode || '') : '',
      lp ? ((lp.on ? 1 : 0) + ':' + lp.start + ':' + lp.end) : '',
      S.session && S.session.locators ? S.session.locators.length : 0,
      S.session && S.session.sections ? S.session.sections.length : 0,
      S.findings ? S.findings.length : 0,
      colors['--bg1'] || '',
      TOP_OVW,
    ].join('|');
    const skipTop = A._verticalScrollOnly && topSig === lastTopSig;
    A._verticalScrollOnly = false;
    if (!skipTop) {
      lastTopSig = topSig;
      drawTop(w);
    }
  }

  /* Reusable typed buffers for 60 fps zero-GC composite Master waveform rendering */
  let mwCap = 0;
  let mwPosSq = null, mwNegSq = null, mwPosMax = null, mwNegMax = null, mwRmsSq = null, mwHas = null;
  let mwPosPk = null, mwNegPk = null, mwRms = null, mwSort = null;
  function ensureMasterBufs(n) {
    if (n <= mwCap) return;
    mwCap = Math.max(n, mwCap * 2, 1024);
    mwPosSq = new Float32Array(mwCap);
    mwNegSq = new Float32Array(mwCap);
    mwPosMax = new Float32Array(mwCap);
    mwNegMax = new Float32Array(mwCap);
    mwRmsSq = new Float32Array(mwCap);
    mwHas = new Uint8Array(mwCap);
    mwPosPk = new Float32Array(mwCap);
    mwNegPk = new Float32Array(mwCap);
    mwRms = new Float32Array(mwCap);
    mwSort = new Float32Array(mwCap);
  }

  /* Real, auto-normalized high-detail summed Master waveform (shown in Arrange Mode and DJ Mode peek strip) */
  function drawMasterWave(ctx, r, w) {
    if (getEmulator() !== 'default') return;
    const iw = Math.ceil(w);
    if (iw <= 0 || !S.session || !Array.isArray(S.session.tracks)) return;
    const trks = S.session.tracks;
    const anySolo = trks.some((t) => t && !t.isMaster && !t.isReturn && t.solo);
    const dbToGain = HX.dbToGain || ((db) => (db <= -190 ? 0 : Math.pow(10, db / 20)));
    const z = S.ui.zoom;
    const visB0 = B(0), visB1 = B(iw);
    const sr = S.session.sampleRate || 48000;
    const bpm = S.session.tempo || 120;
    const spbv = (sr * 60) / bpm;
    const sppA = spbv / z;
    const spp = HX.peaks ? HX.peaks.level(sppA) : 256;
    const TILE = HX.peaks ? HX.peaks.TILE : 256;

    let songStart = Infinity, songEnd = -Infinity;
    const activeClips = [];
    for (let ti = 0; ti < trks.length; ti++) {
      const t = trks[ti];
      if (!t || t.isMaster || t.isReturn) continue;
      if (anySolo ? !t.solo : t.mute) continue;
      const tg = dbToGain(t.faderDb || 0);
      if (tg <= 1e-5) continue;
      const clips = t.clips;
      if (!clips || !clips.length) continue;
      for (let ci = 0; ci < clips.length; ci++) {
        const c = clips[ci];
        if (!c || c.muted || c.kind !== 'audio' || !(c.len > 0)) continue;
        const cStart = c.start || 0, cEnd = cStart + c.len;
        if (cStart < songStart) songStart = cStart;
        if (cEnd > songEnd) songEnd = cEnd;
        if (cEnd <= visB0 || cStart >= visB1) continue;
        const prevDb = HX.preview && HX.preview.clipGain ? HX.preview.clipGain(c.id) : null;
        const cg = tg * dbToGain(prevDb != null ? prevDb : (c.gainDb || 0));
        if (cg <= 1e-5) continue;
        const x0 = X(cStart);
        const xa = Math.max(0, Math.floor(x0));
        const xb = Math.min(iw, Math.ceil(X(cEnd)));
        if (xa >= xb) continue;
        const shift = c.real && HX.peaks ? ((c.offS || 0) - HX.peaks.origin(c.id)) : 0;
        if (c.real && HX.peaks && HX.peaks.want) {
          const s0 = (xa - x0) * sppA + shift, s1 = (xb - x0) * sppA + shift;
          HX.peaks.want(c, spp, Math.max(0, s0), Math.min(c.lenS || s1, s1));
        }
        activeClips.push({ c, x0, xa, xb, gain: cg, shift });
      }
    }

    if (!(songEnd > songStart)) return;
    const y = r.y + 1, hgt = Math.max(1, r.hgt - 2);
    const bodyX0 = Math.max(0, X(songStart)), bodyX1 = Math.min(w, X(songEnd));
    if (bodyX1 <= bodyX0) return;
    const bodyW = bodyX1 - bodyX0;

    ensureMasterBufs(iw);
    mwPosSq.fill(0, 0, iw);
    mwNegSq.fill(0, 0, iw);
    mwPosMax.fill(0, 0, iw);
    mwNegMax.fill(0, 0, iw);
    mwRmsSq.fill(0, 0, iw);
    mwHas.fill(0, 0, iw);

    for (let ai = 0; ai < activeClips.length; ai++) {
      const item = activeClips[ai];
      const c = item.c, x0 = item.x0, xa = item.xa, xb = item.xb, gain = item.gain, shift = item.shift;
      const fin = c.fadeIn || 0, fout = c.fadeOut || 0, cStart = c.start || 0, cLen = c.len;
      const res = c.pres || HX.PEAK_RES || 48;
      const P = c.peaks;

      if (c.real && HX.peaks) {
        let tile = null, tIdx = -1;
        for (let px = xa; px < xb; px++) {
          const a = (px - x0) * sppA + shift, b = a + sppA;
          if (a < 0) continue;
          const i0 = Math.floor(a / spp), i1 = Math.max(i0 + 1, Math.floor(b / spp));
          let lo = 0, hi = 0, sq = 0, cnt = 0, got = false;
          for (let i = i0; i < i1; i++) {
            const ti = (i / TILE) | 0;
            if (ti !== tIdx) { tIdx = ti; tile = HX.peaks.tile(c.id, spp, ti); }
            if (!tile) { got = false; break; }
            const j = i - ti * TILE;
            if (j >= tile.n) break;
            const lv = tile.lo[j], hv = tile.hi[j];
            if (!got || lv < lo) lo = lv;
            if (!got || hv > hi) hi = hv;
            const avg = 0.5 * (Math.abs(lv) + Math.abs(hv));
            sq += avg * avg;
            cnt++;
            got = true;
          }
          let pHi = 0, pLo = 0, pRms = 0;
          if (got) {
            pHi = hi > 0 ? hi : 0;
            pLo = lo < 0 ? -lo : 0;
            pRms = cnt > 0 ? Math.sqrt(sq / cnt) : 0.5 * (pHi + pLo);
          } else if (P && P.length) {
            const k0 = Math.floor((a / spbv) * res), k1 = Math.max(k0 + 1, Math.floor((b / spbv) * res));
            let m = 0, cs = 0, cn = 0;
            for (let k = k0; k < k1 && k < P.length; k++) {
              const v = Math.abs(P[k]);
              if (v > m) m = v;
              cs += v * v;
              cn++;
            }
            pHi = m; pLo = m; pRms = cn > 0 ? Math.sqrt(cs / cn) : m * 0.7;
          } else {
            continue;
          }
          let fade = 1;
          if (fin > 1e-6 || fout > 1e-6) {
            const rel = (px + 0.5 - x0) / z;
            if (fin > 1e-6 && rel < fin) fade *= Math.max(0, rel / fin);
            if (fout > 1e-6 && cLen - rel < fout) fade *= Math.max(0, (cLen - rel) / fout);
          }
          const eff = gain * fade;
          pHi *= eff; pLo *= eff; pRms *= eff;
          mwPosSq[px] += pHi * pHi;
          mwNegSq[px] += pLo * pLo;
          if (pHi > mwPosMax[px]) mwPosMax[px] = pHi;
          if (pLo > mwNegMax[px]) mwNegMax[px] = pLo;
          mwRmsSq[px] += pRms * pRms;
          mwHas[px] = 1;
        }
      } else if (P && P.length) {
        const perPx = res / z;
        const off = Math.round((c.offs || 0) * res);
        const pLen = P.length;
        const looped = !!(c.loop && pLen > 0);
        for (let px = xa; px < xb; px++) {
          const i0 = off + Math.floor((px - x0) * perPx);
          const i1 = Math.max(i0 + 1, off + Math.floor((px + 1 - x0) * perPx));
          let m = 0, sum = 0, n = 0;
          for (let i = i0; i < i1; i++) {
            const idx = looped ? ((i % pLen) + pLen) % pLen : i;
            if (idx < 0 || idx >= pLen) continue;
            const v = Math.abs(P[idx]);
            if (v > m) m = v;
            sum += v * v;
            n++;
          }
          if (!n) continue;
          let fade = 1;
          if (fin > 1e-6 || fout > 1e-6) {
            const rel = (px + 0.5 - x0) / z;
            if (fin > 1e-6 && rel < fin) fade *= Math.max(0, rel / fin);
            if (fout > 1e-6 && cLen - rel < fout) fade *= Math.max(0, (cLen - rel) / fout);
          }
          const eff = gain * fade;
          const pPk = m * eff;
          const pRms = Math.sqrt(sum / n) * eff;
          mwPosSq[px] += pPk * pPk;
          mwNegSq[px] += pPk * pPk;
          if (pPk > mwPosMax[px]) mwPosMax[px] = pPk;
          if (pPk > mwNegMax[px]) mwNegMax[px] = pPk;
          mwRmsSq[px] += pRms * pRms;
          mwHas[px] = 1;
        }
      }
    }

    // Energy + peak blend across overlapping stems, then compute 98th percentile & max for auto-normalization
    let absMax = 0, nzCount = 0;
    for (let px = 0; px < iw; px++) {
      if (!mwHas[px]) continue;
      const pPos = 0.65 * Math.sqrt(mwPosSq[px]) + 0.35 * mwPosMax[px];
      const pNeg = 0.65 * Math.sqrt(mwNegSq[px]) + 0.35 * mwNegMax[px];
      const pk = pPos > pNeg ? pPos : pNeg;
      const rVal = Math.min(Math.sqrt(mwRmsSq[px]) * 0.72, pk * 0.92);
      mwPosPk[px] = pPos;
      mwNegPk[px] = pNeg;
      mwRms[px] = rVal;
      if (pk > absMax) absMax = pk;
      if (pk > 1e-5) mwSort[nzCount++] = pk;
    }

    let p98 = absMax;
    if (nzCount > 4) {
      const slice = mwSort.subarray(0, nzCount);
      slice.sort();
      p98 = slice[Math.min(nzCount - 1, Math.floor(nzCount * 0.98))];
    }
    const maxPk = p98 > 1e-4 ? Math.max(p98, absMax * 0.72) : absMax;
    const scale = maxPk > 1e-4 ? (0.86 / maxPk) : 0;
    const softKnee = (v) => {
      const x = v * scale;
      if (x <= 0.88) return x;
      return 0.88 + 0.10 * Math.tanh((x - 0.88) / 0.18);
    };

    const acc = colors['--acc'] || '#f5a623';
    const isHex6 = acc && acc.startsWith('#') && acc.length === 7;
    const headPad = hgt >= 42 ? 12 : (hgt >= 36 ? 10 : 2);
    const wy = y + headPad, wh = Math.max(6, hgt - headPad - 2);
    const mid = wy + wh / 2, half = Math.max(2, wh / 2 - 1);

    ctx.save();
    ctx.beginPath();
    ctx.rect(0, y, w, hgt);
    ctx.clip();

    // 1. Subtle tinted Master waveform clip body across [songStart, songEnd]
    ctx.fillStyle = acc;
    ctx.globalAlpha = colors.light ? 0.11 : 0.09;
    ctx.fillRect(bodyX0, y, bodyW, hgt);
    ctx.globalAlpha = colors.light ? 0.34 : 0.28;
    ctx.strokeStyle = acc;
    ctx.lineWidth = 1;
    ctx.strokeRect(Math.round(bodyX0) + 0.5, y + 0.5, Math.max(1, Math.round(bodyW) - 1), hgt - 1);

    if (hgt >= 36) {
      ctx.globalAlpha = colors.light ? 0.82 : 0.78;
      ctx.fillStyle = colors.light ? (isHex6 ? shade(acc, 0.35) : colors['--tx1']) : colors['--tx1'];
      ctx.font = colors.clipFont || ('600 9.5px ' + (colors['--ui'] || 'sans-serif'));
      ctx.textBaseline = 'middle';
      ctx.fillText('Master Mix · Auto-Detail', Math.max(bodyX0, 0) + 6, y + 6.5);
    }

    // 2. Outer peak envelope (translucent warm amber/accent fill) + denser inner RMS core
    if (scale > 0) {
      ctx.fillStyle = colors.light ? (isHex6 ? shade(acc, 0.18) : acc) : acc;
      ctx.globalAlpha = colors.light ? 0.40 : 0.36;
      ctx.beginPath();
      for (let px = 0; px < iw; px++) {
        if (!mwHas[px]) continue;
        const hi = softKnee(mwPosPk[px]) * half;
        const lo = softKnee(mwNegPk[px]) * half;
        if (hi + lo < 0.2) continue;
        ctx.rect(px, mid - hi, 1, Math.max(1, hi + lo));
      }
      ctx.fill();

      ctx.fillStyle = colors.light ? (isHex6 ? shade(acc, 0.34) : acc) : '#ffc46b';
      ctx.globalAlpha = colors.light ? 0.84 : 0.86;
      ctx.beginPath();
      for (let px = 0; px < iw; px++) {
        if (!mwHas[px]) continue;
        const rh = softKnee(mwRms[px]) * half;
        if (rh < 0.2) continue;
        ctx.rect(px, mid - rh, 1, Math.max(1, rh * 2));
      }
      ctx.fill();
    }

    // 3. Hairline center zero-crossing line
    ctx.fillStyle = colors['--tx0'] || '#fff';
    ctx.globalAlpha = colors.light ? 0.22 : 0.24;
    ctx.fillRect(bodyX0, Math.round(mid), bodyW, 1);

    if (typeof ctx.restore === 'function') ctx.restore();
  }
  A.drawMasterWave = drawMasterWave;

  function getGroupMembers(r) {
    if (HX.groups && typeof HX.groups.members === 'function') return HX.groups.members(r.t) || [];
    if (!r.group || !Array.isArray(r.group.members)) return [];
    return r.group.members.map((m) => HX.track(m.trackId)).filter(Boolean);
  }

  function mergeGroupSpans(members) {
    const raw = [];
    for (let i = 0; i < members.length; i++) {
      const m = members[i];
      const clips = (m && m.clips) || [];
      for (let j = 0; j < clips.length; j++) {
        const c = clips[j];
        if (!c || !(c.len > 0)) continue;
        raw.push({ start: c.start || 0, end: (c.start || 0) + c.len, track: m, clip: c, memberIdx: i });
      }
    }
    if (!raw.length) return [];
    raw.sort((a, b) => a.start - b.start || a.end - b.end);
    const spans = [];
    let cur = { start: raw[0].start, end: raw[0].end, items: [raw[0]] };
    for (let i = 1; i < raw.length; i++) {
      const it = raw[i];
      if (it.start <= cur.end + 0.5) {
        if (it.end > cur.end) cur.end = it.end;
        cur.items.push(it);
      } else {
        spans.push(cur);
        cur = { start: it.start, end: it.end, items: [it] };
      }
    }
    spans.push(cur);
    return spans;
  }

  function drawMiniMemberClip(ctx, m, c, cx, cy, cw, ch, fallbackCol, visW) {
    if (cw < 1 || ch < 2) return;
    ctx.save();
    ctx.beginPath();
    ctx.rect(Math.max(0, cx), cy, Math.min(visW, cx + cw) - Math.max(0, cx), ch);
    ctx.clip();
    const muted = c.muted || m.mute;
    const col = muted ? colors['--tx3'] : (c.color || m.color || fallbackCol);
    ctx.fillStyle = col;
    ctx.globalAlpha = muted ? 0.12 : (colors.light ? 0.26 : 0.20);
    ctx.fillRect(cx, cy, cw, ch);
    if (ch >= 7) {
      ctx.globalAlpha = muted ? 0.45 : 0.92;
      ctx.fillRect(cx, cy, cw, 2);
    }
    const bodyY = cy + (ch >= 7 ? 2 : 0);
    const bodyH = Math.max(2, ch - (ch >= 7 ? 2 : 0));
    const ink = colors.light ? shade(col, 0.38) : col;
    if (c.kind === 'midi' && Array.isArray(c.notes) && c.notes.length) {
      let lo = 127, hi = 0;
      for (let i = 0; i < c.notes.length; i++) {
        const p = c.notes[i].pitch;
        if (p < lo) lo = p;
        if (p > hi) hi = p;
      }
      const span = Math.max(8, hi - lo + 2);
      const nh = Math.max(1.2, Math.min(3, (bodyH - 1) / span));
      ctx.fillStyle = ink;
      ctx.globalAlpha = muted ? 0.35 : 0.9;
      ctx.beginPath();
      for (let i = 0; i < c.notes.length; i++) {
        const n = c.notes[i];
        const at = HX.noteToView(c.start || 0, n.t), nx = cx + at * S.ui.zoom;
        const nw = Math.max(1.5, (HX.noteToView(c.start || 0, n.t + n.len) - at) * S.ui.zoom - 0.5);
        if (nx > visW || nx + nw < 0) continue;
        const ny = bodyY + 1 + ((hi + 0.5 - n.pitch) / span) * Math.max(1, bodyH - 2);
        ctx.rect(nx, ny, nw, nh);
      }
      ctx.fill();
    } else if (c.peaks && c.peaks.length) {
      const z = S.ui.zoom, res = c.pres || HX.PEAK_RES || 48, P = c.peaks;
      const g = HX.dbToGain ? HX.dbToGain(c.gainDb || 0) : 1;
      const mid = bodyY + bodyH / 2, half = Math.max(1, bodyH / 2 - 0.5);
      const xa = Math.max(0, Math.floor(cx)), xb = Math.min(visW, Math.ceil(cx + cw));
      const perPx = res / z, off = Math.round((c.offs || 0) * res);
      ctx.fillStyle = ink;
      ctx.globalAlpha = muted ? 0.32 : 0.88;
      if (c.real && HX.peaks && HX.peaks.tile) {
        const spbv = ((S.session.sampleRate || 48000) * 60) / (S.session.tempo || 120);
        const sppA = spbv / z;
        const spp = HX.peaks.level(sppA), TILE = HX.peaks.TILE;
        const shift = (c.offS || 0) - HX.peaks.origin(c.id);
        const s0 = (xa - cx) * sppA + shift, s1 = (xb - cx) * sppA + shift;
        HX.peaks.want(c, spp, Math.max(0, s0), Math.min(c.lenS || s1, s1));
        let tile = null, tIdx = -1;
        ctx.beginPath();
        for (let px = xa; px < xb; px++) {
          const a = (px - cx) * sppA + shift, b = a + sppA;
          if (a < 0) continue;
          const i0 = Math.floor(a / spp), i1 = Math.max(i0 + 1, Math.floor(b / spp));
          let lo = 0, hi = 0, got = false;
          for (let i = i0; i < i1; i++) {
            const ti = (i / TILE) | 0;
            if (ti !== tIdx) { tIdx = ti; tile = HX.peaks.tile(c.id, spp, ti); }
            if (!tile) { got = false; break; }
            const j = i - ti * TILE; if (j >= tile.n) break;
            if (!got || tile.lo[j] < lo) lo = tile.lo[j];
            if (!got || tile.hi[j] > hi) hi = tile.hi[j];
            got = true;
          }
          if (!got) {
            const k0 = Math.floor((a / spbv) * res), k1 = Math.max(k0 + 1, Math.floor((b / spbv) * res));
            let mPk = 0; for (let k = k0; k < k1 && k < P.length; k++) if (P[k] > mPk) mPk = P[k];
            lo = -mPk; hi = mPk;
          }
          const top = mid - Math.min(1, hi * g) * half, bot = mid - Math.max(-1, lo * g) * half;
          if (bot - top > 0.2) ctx.rect(px, top, 1, Math.max(1, bot - top));
        }
        ctx.fill();
      } else if (xa < xb) {
        ctx.beginPath();
        for (let px = xa; px < xb; px++) {
          const i0 = off + Math.floor((px - cx) * perPx), i1 = Math.max(i0 + 1, off + Math.floor((px + 1 - cx) * perPx));
          let mPk = 0;
          for (let i = i0; i < i1 && i < P.length; i++) { const v = Math.abs(P[i]); if (v > mPk) mPk = v; }
          const pk = Math.min(1, mPk * g) * half;
          if (pk > 0.1) ctx.rect(px, mid - pk, 1, Math.max(1, pk * 2));
        }
        ctx.fill();
      }
    }
    if (cw >= 52 && bodyH >= 11) {
      ctx.globalAlpha = muted ? 0.55 : 0.92;
      ctx.fillStyle = colors.light ? 'rgba(0,0,0,0.82)' : 'rgba(255,255,255,0.9)';
      ctx.font = '600 8.5px ' + (colors['--ui'] || 'sans-serif');
      ctx.textBaseline = 'top';
      ctx.fillText(c.name || m.name, Math.max(cx + 3, 3), bodyY + 1);
    }
    if (typeof ctx.restore === 'function') ctx.restore();
  }

  function drawGroupRow(ctx, r, w) {
    const members = getGroupMembers(r);
    const busCol = r.t.color || colors['--acc'] || '#9aa3ad';
    const spans = mergeGroupSpans(members);
    if (!spans.length) {
      (r.t.clips || []).forEach((c) => {
        const x0 = X(c.start), x1 = X(c.start + c.len);
        if (x1 < 0 || x0 > w) return;
        drawClip(ctx, r.t, c, x0, r.y + 1, x1 - x0, r.hgt - 2);
      });
      return;
    }
    const y = r.y + 1, hgt = Math.max(4, r.hgt - 2);
    if (r.group.folded) {
      const head = hgt > 28 ? 12 : 0;
      for (let si = 0; si < spans.length; si++) {
        const sp = spans[si];
        const x0 = X(sp.start), x1 = X(sp.end), sw = x1 - x0;
        if (x1 < 0 || x0 > w || sw < 1) continue;
        ctx.save();
        ctx.beginPath();
        ctx.rect(Math.max(0, x0), y, Math.min(w, x1) - Math.max(0, x0), hgt);
        ctx.clip();
        ctx.fillStyle = busCol;
        ctx.globalAlpha = colors.light ? 0.16 : 0.12;
        ctx.fillRect(x0, y, sw, hgt);
        ctx.globalAlpha = 1;
        if (head) {
          ctx.fillStyle = busCol;
          ctx.globalAlpha = colors.light ? 0.78 : 0.68;
          ctx.fillRect(x0, y, sw, head);
          ctx.globalAlpha = 1;
          if (sw >= 26) {
            const trackIds = [];
            for (let k = 0; k < sp.items.length; k++) {
              const id = sp.items[k].track.id;
              if (!trackIds.includes(id)) trackIds.push(id);
            }
            const nTracks = trackIds.length || members.length;
            const pill = '▸ ' + nTracks + (nTracks === 1 ? ' track' : ' tracks');
            const tx = Math.max(x0, 0) + 4;
            const pillFont = colors.monoFont85 || ('700 8.5px ' + (colors['--mono'] || 'monospace'));
            ctx.font = pillFont;
            const pw = Math.ceil(measureTextWidth(ctx, pillFont, pill)) + 8;
            if (sw >= pw + 8) {
              ctx.fillStyle = 'rgba(0,0,0,0.52)';
              ctx.fillRect(tx, y + 1.5, pw, head - 3);
              ctx.fillStyle = '#fff';
              ctx.textBaseline = 'middle';
              ctx.fillText(pill, tx + 4, y + head / 2 + 0.5);
            }
            if (sw >= pw + 48) {
              ctx.fillStyle = 'rgba(0,0,0,0.82)';
              ctx.font = colors.clipFont || ('600 9.5px ' + (colors['--ui'] || 'sans-serif'));
              ctx.textBaseline = 'middle';
              ctx.fillText(r.group.name || r.t.name, tx + pw + 6, y + head / 2 + 0.5);
            }
          }
        }
        const by = y + head, bh = Math.max(2, hgt - head);
        const activeMembers = [];
        for (let k = 0; k < members.length; k++) {
          const m = members[k];
          if (sp.items.some((it) => it.track === m)) activeMembers.push(m);
        }
        const subCount = Math.min(activeMembers.length, Math.max(1, Math.floor(bh / 4)));
        const subH = bh / subCount;
        for (let mi = 0; mi < activeMembers.length; mi++) {
          const m = activeMembers[mi];
          const slot = mi % subCount;
          const subY = by + slot * subH;
          for (let k = 0; k < sp.items.length; k++) {
            const it = sp.items[k];
            if (it.track !== m) continue;
            const cx = X(it.start), cw = X(it.end) - cx;
            if (cx + cw < 0 || cx > w) continue;
            drawMiniMemberClip(ctx, m, it.clip, cx, subY, cw, Math.max(2, subH - 0.5), busCol, w);
          }
        }
        if (typeof ctx.restore === 'function') ctx.restore();
        ctx.strokeStyle = busCol;
        ctx.globalAlpha = colors.light ? 0.65 : 0.55;
        ctx.lineWidth = 1;
        ctx.strokeRect(Math.round(x0) + 0.5, y + 0.5, Math.max(1, Math.round(sw) - 1), hgt - 1);
        ctx.globalAlpha = 1;
      }
      return;
    }

    /* Unfolded Group Bus: Ableton-style summary bracket bar + mini composite silhouette */
    for (let si = 0; si < spans.length; si++) {
      const sp = spans[si];
      const x0 = X(sp.start), x1 = X(sp.end), sw = x1 - x0;
      if (x1 < 0 || x0 > w || sw < 1) continue;
      ctx.save();
      ctx.beginPath();
      ctx.rect(Math.max(0, x0), y, Math.min(w, x1) - Math.max(0, x0), hgt);
      ctx.clip();
      ctx.fillStyle = busCol;
      ctx.globalAlpha = colors.light ? 0.14 : 0.11;
      ctx.fillRect(x0, y, sw, hgt);
      /* Top bracket rail + vertical end-caps */
      ctx.globalAlpha = colors.light ? 0.85 : 0.78;
      ctx.fillRect(x0, y, sw, 3);
      const capH = Math.min(hgt, Math.max(8, Math.round(hgt * 0.42)));
      ctx.fillRect(x0, y, 2, capH);
      ctx.fillRect(x1 - 2, y, 2, capH);
      /* Mini composite silhouette across active member clips */
      const silTop = y + 5, silH = Math.max(2, hgt - 8);
      if (silH >= 4) {
        const lanes = Math.min(members.length, Math.max(1, Math.floor(silH / 2)));
        const lh = Math.max(1, silH / lanes);
        for (let k = 0; k < sp.items.length; k++) {
          const it = sp.items[k];
          const cx = X(it.start), cw = X(it.end) - cx;
          if (cx + cw < 0 || cx > w) continue;
          const ly = silTop + (it.memberIdx % lanes) * lh;
          ctx.fillStyle = it.clip.color || it.track.color || busCol;
          ctx.globalAlpha = 0.42;
          ctx.fillRect(cx, ly, Math.max(1, cw), Math.max(1, lh - 0.5));
        }
      }
      if (sw >= 72 && hgt >= 20) {
        ctx.globalAlpha = colors.light ? 0.82 : 0.78;
        ctx.fillStyle = colors['--tx1'] || '#fff';
        ctx.font = colors.clipFont || ('600 9.5px ' + (colors['--ui'] || 'sans-serif'));
        ctx.textBaseline = 'top';
        ctx.fillText((r.group.name || r.t.name) + ' · ' + members.length + ' tracks', Math.max(x0 + 5, 5), y + 4);
      }
      if (typeof ctx.restore === 'function') ctx.restore();
    }
  }

  /* Cached canvas text measurement & binary-search truncation: avoids allocating
   * hundreds of WebCore TextMetrics wrappers per animation frame in WKWebView. */
  const _textWidthCache = new Map();
  const _fitLabelCache = new Map();
  function measureTextWidth(ctx, font, text) {
    if (!text) return 0;
    const key = font + '\0' + text;
    let w = _textWidthCache.get(key);
    if (w !== undefined) return w;
    if (_textWidthCache.size >= 2048) _textWidthCache.delete(_textWidthCache.keys().next().value);
    if (ctx.font !== font) ctx.font = font;
    w = ctx.measureText(text).width;
    _textWidthCache.set(key, w);
    return w;
  }
  function fitClipLabel(ctx, font, text, maxW) {
    if (!text || maxW <= 8) return maxW > 8 ? text : '';
    const fullW = measureTextWidth(ctx, font, text);
    if (fullW <= maxW) return text;
    const bucketW = Math.floor(maxW / 4) * 4;
    const key = font + '\0' + bucketW + '\0' + text;
    const cached = _fitLabelCache.get(key);
    if (cached !== undefined) return cached;
    if (_fitLabelCache.size >= 2048) _fitLabelCache.delete(_fitLabelCache.keys().next().value);
    if (ctx.font !== font) ctx.font = font;
    let lo = 1, hi = text.length - 1, best = 0;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (ctx.measureText(text.slice(0, mid) + '…').width <= maxW) {
        best = mid;
        lo = mid + 1;
      } else {
        hi = mid - 1;
      }
    }
    const out = best > 0 ? text.slice(0, best) + '…' : '';
    _fitLabelCache.set(key, out);
    return out;
  }

  function drawClip(ctx, t, c, x, y, w, hgt) {
    const emu = getEmulator();
    const sel = HX.isClipSelected ? HX.isClipSelected(c.id) : S.ui.clipId === c.id;
    const muted = c.muted || t.mute;
    let head = hgt > 34 ? 18 : (hgt > 22 ? 14 : 0);
    let radius = 0;
    let col = muted ? colors['--tx3'] : (c.color || t.color);
    if (emu === 'ableton') {
      radius = 0;
      head = hgt > 20 ? 14 : 0;
    } else if (emu === 'logic') {
      radius = 4;
      head = hgt > 30 ? 16 : (hgt > 20 ? 13 : 0);
      if (!muted) col = (c.kind === 'midi' || t.kind === 'midi') ? '#3da85b' : '#3b7dd8';
    } else if (emu === 'pt') {
      radius = 0;
      head = 0;
    } else if (emu === 'gb') {
      radius = 5;
      head = hgt > 30 ? 16 : (hgt > 20 ? 13 : 0);
      if (!muted) col = isDrumTrack(t) ? '#d9a72e' : ((c.kind === 'midi' || t.kind === 'midi') ? '#46b362' : '#3a82d4');
    } else if (emu === 'fl') {
      radius = 3;
      head = hgt > 24 ? 15 : 0;
    } else if (emu === 'reaper') {
      radius = 1;
      head = hgt > 26 ? 14 : 0;
    }
    const prev = HX.preview && HX.preview.clipGain(c.id);
    ctx.save();
    ctx.beginPath();
    if (radius > 0) {
      roundRectPath(ctx, x, y, w, hgt, radius);
    } else {
      ctx.rect(Math.max(x, -2), y, Math.min(w, lanesCv.width) + 4, hgt);
    }
    ctx.clip();
    // body
    ctx.globalAlpha = emu === 'ableton' ? (colors.light ? 0.84 : 0.80)
      : emu === 'pt' ? (colors.light ? 0.78 : 0.72)
      : (colors.light ? 0.30 : 0.2);
    ctx.fillStyle = col; ctx.fillRect(x, y, w, hgt); ctx.globalAlpha = 1;
    const clipLabel = c.name + (c.loop && (c.loopRepeats || 1) > 1 ? '  · loop ×' + c.loopRepeats : '') + (c.gainDb ? '  ' + (c.gainDb > 0 ? '+' : '') + c.gainDb.toFixed(1) + ' dB' : '') + (c.muted ? '  · muted' : '') + (c.building ? '  · the engine is building its waveform…' : c.loading ? (c.kind === 'midi' ? '  · reading notes…' : '  · reading peaks…') : c.noteErr ? '  · notes not read: ' + c.noteErr : c.peakErr ? '  · no waveform: ' + c.peakErr : '');
    if (head) {
      ctx.fillStyle = col; ctx.fillRect(x, y, w, head);
      if (emu === 'ableton') {
        ctx.fillStyle = 'rgba(0,0,0,.18)';
        ctx.fillRect(x, y + head - 1, w, 1);
      }
      // WCAG relative luminance (sRGB-linearised) so the clip title ink is whichever of
      // white / near-black gives the higher contrast on the clip colour (keeps titles >= 4.5:1).
      const hexLum = (hx) => {
        const str = String(hx || '').trim();
        let r, g, b;
        const m = /^#?([0-9a-f]{6})$/i.exec(str);
        const mr = /^rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)/i.exec(str);
        if (m) { const n = parseInt(m[1], 16); r = (n >> 16) & 255; g = (n >> 8) & 255; b = n & 255; }
        else if (mr) { r = +mr[1]; g = +mr[2]; b = +mr[3]; }
        else return 0.5;
        const lin = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
        return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
      };
      const bgL = hexLum(col);
      const autoInk = (bgL + 0.05) / 0.06 >= 1.05 / (bgL + 0.05) ? 'rgba(12,16,24,.92)' : 'rgba(255,255,255,.95)';
      ctx.fillStyle = (emu === 'logic' || emu === 'gb') ? autoInk : emu === 'ableton' ? '#111111' : autoInk;
      const lblFont = colors.clipFont || ('600 9.5px ' + HX.css('--ui'));
      ctx.font = lblFont;
      ctx.textBaseline = 'middle';
      const lblX = Math.max(x, 0) + 4;
      const maxLblW = Math.max(0, (x + w - 4) - lblX);
      const drawLbl = maxLblW > 8 ? fitClipLabel(ctx, lblFont, clipLabel, maxLblW) : clipLabel;
      if (drawLbl) ctx.fillText(drawLbl, lblX, y + head / 2 + 0.5);
    }
    const fxN = (c.fx && c.fx.length) || c.fxCount || 0;
    let badgeRight = x + w - 3;
    if (fxN) {
      const badge = 'FX ' + fxN;
      const bFont = colors.monoFont9 || ('700 9px ' + (colors['--mono'] || 'monospace'));
      ctx.font = bFont;
      const bw = Math.ceil(measureTextWidth(ctx, bFont, badge)) + 8;
      const bh0 = Math.min(13, Math.max(10, head || hgt - 2));
      const bx = badgeRight - bw;
      const by0 = y + (head ? (head - bh0) / 2 : 1);
      if (bx > x + 2) {
        ctx.fillStyle = 'rgba(0,0,0,.72)';
        ctx.fillRect(bx, by0, bw, bh0);
        ctx.fillStyle = '#fff';
        ctx.textBaseline = 'middle';
        ctx.fillText(badge, bx + 4, by0 + bh0 / 2 + 0.5);
        badgeRight = bx - 3;
      }
    }
    if (c.reversed) {
      const revBadge = '↺';
      const rFont = colors.monoFont10 || ('700 10px ' + (colors['--mono'] || 'monospace'));
      ctx.font = rFont;
      const rbw = Math.ceil(measureTextWidth(ctx, rFont, revBadge)) + 6;
      const rbh = Math.min(13, Math.max(10, head || hgt - 2));
      const rbx = badgeRight - rbw;
      const rby = y + (head ? (head - rbh) / 2 : 1);
      if (rbx > x + 2) {
        ctx.fillStyle = 'rgba(0,0,0,.55)';
        ctx.fillRect(rbx, rby, rbw, rbh);
        ctx.fillStyle = '#fff';
        ctx.textBaseline = 'middle';
        ctx.fillText(revBadge, rbx + 3, rby + rbh / 2 + 0.5);
        badgeRight = rbx - 3;
      }
    }
    if (t && t.frozen) {
      const frzBadge = '❄';
      const fFont = colors.monoFont95 || ('700 9.5px ' + (colors['--mono'] || 'monospace'));
      ctx.font = fFont;
      const fbw = Math.ceil(measureTextWidth(ctx, fFont, frzBadge)) + 6;
      const fbh = Math.min(13, Math.max(10, head || hgt - 2));
      const fbx = badgeRight - fbw;
      const fby = y + (head ? (head - fbh) / 2 : 1);
      if (fbx > x + 2) {
        ctx.fillStyle = 'rgba(20, 60, 95, 0.72)';
        ctx.fillRect(fbx, fby, fbw, fbh);
        ctx.fillStyle = '#bfe8ff';
        ctx.textBaseline = 'middle';
        ctx.fillText(frzBadge, fbx + 3, fby + fbh / 2 + 0.5);
        badgeRight = fbx - 3;
      }
    }
    const by = y + head, bh = hgt - head;
    const ink = emu === 'ableton'
      ? '#181818'
      : emu === 'pt'
        ? '#14161a'
        : (colors.light ? shade(col, 0.42) : col); // waveforms need more contrast on the pale body
    if (c.kind === 'midi') drawNotes(ctx, c, x, by, w, bh, ink);
    else drawWave(ctx, c, x, by, w, bh, ink, prev);
    if (emu === 'pt' && hgt >= 14 && w >= 18) {
      ctx.save();
      const ptFont = colors.clipFont || ('600 9.5px ' + HX.css('--ui'));
      ctx.font = ptFont;
      ctx.textBaseline = 'top';
      const tx = Math.max(x, 0) + 4;
      const ty = y + 2.5;
      const maxPtW = Math.max(0, w - 10);
      const ptLbl = maxPtW > 8 ? fitClipLabel(ctx, ptFont, clipLabel, maxPtW) : clipLabel;
      const tw = Math.min(w - 8, Math.ceil(measureTextWidth(ctx, ptFont, ptLbl)) + 6);
      if (tw > 8 && ptLbl) {
        ctx.fillStyle = colors.light ? 'rgba(255,255,255,.78)' : 'rgba(255,255,255,.62)';
        ctx.fillRect(tx - 2, ty - 1, tw, 12);
      }
      ctx.fillStyle = '#111418';
      if (ptLbl) ctx.fillText(ptLbl, tx, ty);
      if (typeof ctx.restore === 'function') ctx.restore();
    }
    if (c.loop && c.loopBaseLen > 0 && c.len > c.loopBaseLen + 1e-6) {
      const seamCol = colors.light ? 'rgba(0,0,0,.45)' : 'rgba(255,255,255,.45)';
      ctx.save();
      ctx.strokeStyle = seamCol;
      ctx.fillStyle = seamCol;
      ctx.lineWidth = 1;
      for (let b = c.loopBaseLen; b < c.len - 1e-6; b += c.loopBaseLen) {
        const sx = Math.round(x + b * S.ui.zoom) + 0.5;
        if (sx <= x + 1 || sx >= x + w - 1) continue;
        ctx.setLineDash([2, 2]);
        ctx.beginPath(); ctx.moveTo(sx, by); ctx.lineTo(sx, by + bh); ctx.stroke();
        ctx.setLineDash([]);
        ctx.beginPath(); ctx.moveTo(sx - 3, by); ctx.lineTo(sx + 3, by); ctx.lineTo(sx, by + 4); ctx.closePath(); ctx.fill();
        ctx.beginPath(); ctx.moveTo(sx - 3, by + bh); ctx.lineTo(sx + 3, by + bh); ctx.lineTo(sx, by + bh - 4); ctx.closePath(); ctx.fill();
      }
      if (typeof ctx.restore === 'function') ctx.restore();
    }
    const isClipActive = sel || A.hover === c.id;
    const warpEditActive = !!(S.ui && (S.ui.warpMode || S.ui.warpEdit || S.ui.tool === 'warp')) || !!(HX.warp && HX.warp.editMode);
    const showWarpMarkers = emu === 'default'
      ? true
      : emu === 'ableton'
        ? (warpEditActive && isClipActive)
        : isClipActive;
    if (HX.warp && c.kind === 'audio' && showWarpMarkers) {
      HX.warp.drawArrange(ctx, c, x, by, w, bh, colors);
      if (HX.warp.drawArrangeFlags) HX.warp.drawArrangeFlags(ctx, c, x, by, w, bh, colors);
    }
    // fades: shaded fade ramp curve across the waveform + Ableton-style top corner handles & center curve-shape dots
    const fi = Math.max(0, (c.fadeIn || 0) * S.ui.zoom), fo = Math.max(0, (c.fadeOut || 0) * S.ui.zoom);
    const draggingThis = fadeDrag && fadeDrag.clipId === c.id;
    let inCurve = null, outCurve = null;
    ctx.strokeStyle = colors.light ? 'rgba(0,0,0,.45)' : 'rgba(255,255,255,.55)'; ctx.lineWidth = 1.25;
    ctx.fillStyle = colors.light ? 'rgba(0,0,0,.10)' : 'rgba(0,0,0,.28)';
    if (fi > 0.5) {
      const fxi = Math.min(x + w, x + fi);
      inCurve = A.fades.curveGeom('in', x, fxi, by, bh, c.fadeInShape);
      ctx.beginPath();
      ctx.moveTo(inCurve.sx, inCurve.sy);
      ctx.bezierCurveTo(inCurve.c1x, inCurve.c1y, inCurve.c2x, inCurve.c2y, inCurve.ex, inCurve.ey);
      ctx.lineTo(x, by);
      ctx.closePath();
      ctx.fill();
      ctx.beginPath();
      ctx.moveTo(inCurve.sx, inCurve.sy);
      ctx.bezierCurveTo(inCurve.c1x, inCurve.c1y, inCurve.c2x, inCurve.c2y, inCurve.ex, inCurve.ey);
      ctx.stroke();
    }
    if (fo > 0.5) {
      const fxo = Math.max(x, x + w - fo);
      outCurve = A.fades.curveGeom('out', fxo, x + w, by, bh, c.fadeOutShape);
      ctx.beginPath();
      ctx.moveTo(outCurve.sx, outCurve.sy);
      ctx.bezierCurveTo(outCurve.c1x, outCurve.c1y, outCurve.c2x, outCurve.c2y, outCurve.ex, outCurve.ey);
      ctx.lineTo(x + w, by);
      ctx.closePath();
      ctx.fill();
      ctx.beginPath();
      ctx.moveTo(outCurve.sx, outCurve.sy);
      ctx.bezierCurveTo(outCurve.c1x, outCurve.c1y, outCurve.c2x, outCurve.c2y, outCurve.ex, outCurve.ey);
      ctx.stroke();
    }
    const showFadeHandles = (sel || A.hover === c.id || draggingThis);
    if (c.kind === 'audio' && w > 16 && showFadeHandles) {
      const inCx = HX.clamp(x + Math.max(fi, 3), x + 3, x + w - 3);
      const outCx = HX.clamp(x + w - Math.max(fo, 3), x + 3, x + w - 3);
      const drawHandle = (cx, active) => {
        const hx = Math.round(cx) - 3, hy = Math.round(by);
        ctx.fillStyle = active ? colors['--ai'] : colors['--tx0'];
        ctx.fillRect(hx, hy, 6, 6);
        ctx.strokeStyle = colors.light ? 'rgba(255,255,255,.85)' : 'rgba(0,0,0,.85)';
        ctx.lineWidth = 1;
        ctx.strokeRect(hx + 0.5, hy + 0.5, 5, 5);
      };
      const drawCurveDot = (g, active) => {
        if (!g) return;
        const r = active ? 4.4 : 3.4;
        ctx.beginPath();
        ctx.arc(g.mx, g.my, r, 0, Math.PI * 2);
        ctx.fillStyle = active ? colors['--ai'] : colors['--tx0'];
        ctx.fill();
        ctx.strokeStyle = colors.light ? 'rgba(255,255,255,.9)' : 'rgba(0,0,0,.9)';
        ctx.lineWidth = 1.1;
        ctx.stroke();
      };
      drawHandle(inCx, draggingThis && fadeDrag.zone === 'fadeIn');
      drawHandle(outCx, draggingThis && fadeDrag.zone === 'fadeOut');
      if (bh > 12 && (sel || A.hover === c.id || draggingThis)) {
        if (inCurve && fi > 10) drawCurveDot(inCurve, (draggingThis && fadeDrag.zone === 'fadeInCurve') || (A.hover === c.id && A.hoverZone === 'fadeInCurve'));
        if (outCurve && fo > 10) drawCurveDot(outCurve, (draggingThis && fadeDrag.zone === 'fadeOutCurve') || (A.hover === c.id && A.hoverZone === 'fadeOutCurve'));
      }
      if (draggingThis) {
        const isCurve = fadeDrag.zone === 'fadeInCurve' || fadeDrag.zone === 'fadeOutCurve';
        const badge = isCurve ? A.fades.shapeLabel(fadeDrag.shape) : A.fades.formatMs(fadeDrag.ms);
        ctx.font = '700 9px ' + HX.css('--mono');
        const bw = Math.ceil(ctx.measureText(badge).width) + 8;
        const bh0 = 13;
        let anchorX, by0;
        if (isCurve) {
          const g = fadeDrag.zone === 'fadeInCurve' ? inCurve : outCurve;
          anchorX = g ? (fadeDrag.zone === 'fadeInCurve' ? g.mx + 8 : g.mx - bw - 8) : x + 4;
          by0 = g ? HX.clamp(g.my - bh0 / 2, by + 2, Math.max(by + 2, by + bh - bh0 - 2)) : by + 2;
        } else {
          anchorX = fadeDrag.zone === 'fadeIn' ? inCx + 6 : outCx - bw - 6;
          by0 = by + 2;
        }
        const bx = HX.clamp(anchorX, x + 2, Math.max(x + 2, x + w - bw - 2));
        ctx.fillStyle = 'rgba(0,0,0,.82)';
        ctx.fillRect(bx, by0, bw, bh0);
        ctx.fillStyle = '#fff';
        ctx.textBaseline = 'middle';
        ctx.fillText(badge, bx + 4, by0 + bh0 / 2 + 0.5);
      }
    }
    if (t && t.frozen) {
      ctx.fillStyle = 'rgba(110, 200, 255, 0.14)';
      ctx.fillRect(x, y, w, hgt);
    }
    if (typeof ctx.restore === 'function') ctx.restore();
    // outline
    ctx.strokeStyle = sel ? colors['--tx0'] : prev != null ? colors['--ai'] : 'rgba(0,0,0,.35)';
    ctx.lineWidth = sel || prev != null ? 1.5 : 1;
    if (radius > 0) {
      ctx.beginPath();
      roundRectPath(ctx, Math.round(x) + 0.5, y + 0.5, Math.max(1, Math.round(w) - 1), Math.max(1, hgt - 1), radius);
      ctx.stroke();
    } else {
      ctx.strokeRect(Math.round(x) + 0.5, y + 0.5, Math.round(w) - 1, hgt - 1);
    }
  }

  const shadeCache = {};
  function shade(hex, f) {
    const k = hex + f; if (shadeCache[k]) return shadeCache[k];
    const n = parseInt(hex.slice(1), 16), r = (n >> 16) & 255, g = (n >> 8) & 255, b = n & 255;
    return (shadeCache[k] = 'rgb(' + Math.round(r * (1 - f)) + ',' + Math.round(g * (1 - f)) + ',' + Math.round(b * (1 - f)) + ')');
  }
  /* a region on the engine: min/max from region_get_peaks at a resolution matched to the zoom (js/regions.js
     fetches the tiles the view asks for), the coarse pass while they load */
  function drawRealWave(ctx, c, x, w, mid, half, g, xa, xb) {
    const spbv = (S.session.sampleRate * 60) / S.session.tempo, sppA = spbv / S.ui.zoom;
    const spp = HX.peaks.level(sppA), TILE = HX.peaks.TILE, res = c.pres || HX.PEAK_RES, P = c.peaks;
    const shift = (c.offS || 0) - HX.peaks.origin(c.id);          // a front trim being dragged
    const s0 = (xa - x) * sppA + shift, s1 = (xb - x) * sppA + shift;
    HX.peaks.want(c, spp, Math.max(0, s0), Math.min(c.lenS, s1));
    let tile = null, tIdx = -1;
    ctx.globalAlpha = 0.9;
    for (let px = xa; px < xb; px++) {
      const a = (px - x) * sppA + shift, b = a + sppA;
      if (a < 0) continue;
      const i0 = Math.floor(a / spp), i1 = Math.max(i0 + 1, Math.floor(b / spp));
      let lo = 0, hi = 0, got = false;
      for (let i = i0; i < i1; i++) {
        const ti = (i / TILE) | 0;
        if (ti !== tIdx) { tIdx = ti; tile = HX.peaks.tile(c.id, spp, ti); }
        if (!tile) { got = false; break; }
        const j = i - ti * TILE; if (j >= tile.n) break;
        if (!got || tile.lo[j] < lo) lo = tile.lo[j];
        if (!got || tile.hi[j] > hi) hi = tile.hi[j];
        got = true;
      }
      if (!got && P) {                                             // not fetched yet: the coarse pass, mirrored
        const k0 = Math.floor((a / spbv) * res), k1 = Math.max(k0 + 1, Math.floor((b / spbv) * res));
        let m = 0; for (let k = k0; k < k1 && k < P.length; k++) if (P[k] > m) m = P[k];
        lo = -m; hi = m;
      }
      const top = mid - Math.min(1, hi * g) * half, bot = mid - Math.max(-1, lo * g) * half;
      ctx.rect(px, top, 1, Math.max(1, bot - top));
    }
    ctx.fill();
    ctx.globalAlpha = 1;
  }

  function gainLineY(db, y, hgt) { return y + hgt * (1 - HX.clamp(HX.dbToPos(db), 0, 1) * 0.92); }

  function drawWave(ctx, c, x, y, w, hgt, col, prevGain) {
    const z = S.ui.zoom, res = HX.PEAK_RES, P = c.peaks;
    const g = HX.dbToGain(prevGain != null ? prevGain : c.gainDb || 0);
    const mid = y + hgt / 2, half = hgt / 2 - 1;
    const viewW = (lanesCv.width / (window.devicePixelRatio || 1)) || 4000;
    const xa = Math.max(0, Math.floor(x)), xb = Math.min(viewW, Math.ceil(x + w));
    const perPx = res / z, off = Math.round((c.offs || 0) * res);  // a trimmed mock clip starts later in its audio
    ctx.fillStyle = col;
    if (c.real) {
      ctx.beginPath();
      drawRealWave(ctx, c, x, w, mid, half, g, xa, xb);
    } else if (xa < xb) {
      const span = xb - xa;
      const pks = new Float32Array(span).fill(-1), rmss = new Float32Array(span).fill(-1);
      const loopSpan = (c.loop && c.loopBaseLen > 0) ? Math.max(1, Math.round(c.loopBaseLen * res)) : P.length;
      for (let px = xa; px < xb; px++) {
        const i0 = off + Math.floor((px - x) * perPx), i1 = Math.max(i0 + 1, off + Math.floor((px + 1 - x) * perPx));
        let m = 0, sum = 0, n = 0;
        for (let i = i0; i < i1; i++) {
          const idx = (c.loop && loopSpan > 0) ? ((i % loopSpan) + loopSpan) % loopSpan : i;
          if (idx < 0 || idx >= P.length) continue;
          const v = P[idx]; if (v > m) m = v; sum += v * v; n++;
        }
        if (!n) continue;
        pks[px - xa] = Math.min(1, m * g) * half;
        rmss[px - xa] = Math.min(1, Math.sqrt(sum / n) * 0.72 * g) * half;
      }
      ctx.globalAlpha = 0.5;
      ctx.beginPath();
      for (let k = 0; k < span; k++) { const pk = pks[k]; if (pk >= 0) ctx.rect(xa + k, mid - pk, 1, pk * 2 || 1); }
      ctx.fill();
      ctx.globalAlpha = 1;
      ctx.beginPath();
      for (let k = 0; k < span; k++) { const rms = rmss[k]; if (rms >= 0) ctx.rect(xa + k, mid - rms, 1, rms * 2 || 1); }
      ctx.fill();
    }
    ctx.globalAlpha = 1;
    const showLine = g > 1.0001 || g < 0.9999, hover = A.hover === c.id || S.ui.clipId === c.id;
    if (showLine || hover) { // clip gain line (drag it up or down)
      ctx.fillStyle = prevGain != null ? colors['--ai'] : colors['--tx0'];
      const gy = gainLineY(prevGain != null ? prevGain : c.gainDb || 0, y, hgt);
      ctx.globalAlpha = showLine ? 0.7 : 0.25; ctx.fillRect(x, Math.round(gy), w, 1); ctx.globalAlpha = 1;
    }
  }

  function drawNotes(ctx, c, x, y, w, hgt, col) {
    const notes = c.notes;
    if (!notes || !notes.length) return;
    let lo = 127, hi = 0;
    for (let i = 0; i < notes.length; i++) {
      const p = notes[i].pitch;
      if (p < lo) lo = p;
      if (p > hi) hi = p;
    }
    const span = Math.max(12, hi - lo + 2), nh = Math.max(1.5, (hgt - 4) / span);
    const viewW = (lanesCv.width / (window.devicePixelRatio || 1)) || 4000;
    const zoom = S.ui.zoom;
    const yScale = (hgt - 4) / span;
    ctx.fillStyle = col;
    for (let i = 0; i < notes.length; i++) {
      const n = notes[i];
      const at = HX.noteToView(c.start || 0, n.t);
      const nx = x + at * zoom, nw = Math.max(1, (HX.noteToView(c.start || 0, n.t + n.len) - at) * zoom - 1);
      if (nx > viewW || nx + nw < 0) continue;
      const ny = y + 2 + (hi + 1 - n.pitch) * yScale;
      ctx.globalAlpha = 0.45 + (n.vel / 127) * 0.55;
      ctx.fillRect(nx, ny, nw, nh);
    }
    ctx.globalAlpha = 1;
  }

  /* overview + sections + bar ruler */
  function drawTop(w) {
    const ctx = HX.fitCanvas(topCv, w, TOP_H);
    const z = S.ui.zoom, L = S.session.lengthBeats;
    ctx.fillStyle = colors['--bg1']; ctx.fillRect(0, 0, w, TOP_H);
    // overview: every track as a 1px row of its clips (optional, off by default in Settings → Look & Feel)
    if (TOP_OVW > 0) {
      ctx.fillStyle = colors['--bg0']; ctx.fillRect(0, 0, w, TOP_OVW);
      const ow = w / L, tr = S.session.tracks, rh = Math.max(1, (TOP_OVW - 3) / Math.max(1, tr.length));
      tr.forEach((t, i) => { ctx.globalAlpha = 0.75; t.clips.forEach((c) => { ctx.fillStyle = c.color || t.color; ctx.fillRect(c.start * ow, 1.5 + i * rh, Math.max(1, c.len * ow), Math.max(1, rh - 0.5)); }); });
      ctx.globalAlpha = 1;
      const vx = S.ui.scrollX * ow, vw = (w / z) * ow;
      ctx.strokeStyle = colors['--tx1']; ctx.lineWidth = 1; ctx.strokeRect(Math.round(vx) + 0.5, 0.5, Math.max(4, Math.round(vw) - 1), TOP_OVW - 1);
      ctx.fillStyle = colors['--line']; ctx.fillRect(0, TOP_OVW, w, 1);
    }
    // sections (with optional TinyMU chord/scale annotations)
    const uiFont = colors['--ui'] || 'sans-serif', monoFont = colors['--mono'] || 'monospace';
    ctx.textBaseline = 'middle';
    const locs = Array.isArray(S.session.locators) ? S.session.locators : [];
    S.session.sections.forEach((s, i) => {
      const x0 = X(s.start), x1 = X(s.start + s.len);
      if (x1 < 0 || x0 > w) return;
      ctx.fillStyle = i % 2 ? colors['--bg2'] : colors['--bg3'];
      ctx.fillRect(x0, TOP_OVW + 1, x1 - x0 - 1, TOP_SEC - 2);
      const hasSameLoc = locs.some((loc) => loc && Math.abs(Number(loc.beat) - Number(s.start)) < 0.5);
      if (hasSameLoc && !s.scale && !s.chords) return;
      ctx.save(); ctx.beginPath(); ctx.rect(x0, TOP_OVW, x1 - x0 - 2, TOP_SEC); ctx.clip();
      const tx = Math.max(x0, 0) + 5, ty = TOP_OVW + TOP_SEC / 2;
      if (!hasSameLoc) {
        ctx.font = '600 10px ' + uiFont;
        ctx.fillStyle = colors['--tx1'];
        ctx.fillText(s.name, tx, ty);
      }
      if (s.scale || s.chords) {
        const secFont = '600 10px ' + uiFont;
        const nw = hasSameLoc ? 0 : measureTextWidth(ctx, secFont, s.name);
        const tag = [s.scale, s.chords].filter(Boolean).join(' · ');
        ctx.font = '600 9px ' + monoFont;
        ctx.fillStyle = colors['--ai'] || colors['--acc'];
        ctx.fillText((hasSameLoc ? '' : '  ') + tag, tx + nw + (hasSameLoc ? 0 : 3), ty);
      }
      if (typeof ctx.restore === 'function') ctx.restore();
    });
    // locator flags in the ruler + lightweight MIDI/Key mappable DOM targets
    if (HX.locators) {
      HX.locators.draw(ctx, w, X, TOP_OVW, TOP_SEC, colors);
      if (locOverlayEl && HX.locators.syncMapTargets) HX.locators.syncMapTargets(locOverlayEl, X, TOP_OVW, TOP_SEC);
    }
    /* loop brace: body and end handles (drag either end or the body) */
    const emuTop = getEmulator();
    const Lp = S.session.loop, ly = TOP_OVW + TOP_SEC;
    const lx0 = X(Lp.start), lx1 = X(Lp.end), lw = Math.max(0, lx1 - lx0);
    if (emuTop === 'logic' || emuTop === 'gb') {
      ctx.fillStyle = Lp.on ? '#e8c534' : '#7b6d2e';
      ctx.globalAlpha = Lp.on ? 0.96 : 0.45;
      ctx.fillRect(lx0, ly, lw, 7);
      if (lw >= 4) {
        ctx.fillStyle = Lp.on ? '#f6dc64' : '#94833b';
        ctx.fillRect(lx0, ly, 3, 9);
        ctx.fillRect(lx1 - 3, ly, 3, 9);
      }
    } else {
      ctx.fillStyle = Lp.on ? colors['--acc'] : colors['--tx3']; ctx.globalAlpha = Lp.on ? 0.9 : 0.45;
      ctx.fillRect(lx0, ly, lw, 5);
      if (lw >= 4) {
        ctx.fillRect(lx0, ly, 3, 8);
        ctx.fillRect(lx1 - 3, ly, 3, 8);
      }
    }
    ctx.globalAlpha = 1;
    // bars OR Min:Sec timecode ruler
    ctx.font = '500 9.5px ' + HX.css('--mono'); ctx.textBaseline = 'alphabetic';
    if (S.ui.rulerMode === 'time') {
      const bpm = (S.session && S.session.tempo) || 120;
      const b2s = (b) => (HX.beatsToSec ? HX.beatsToSec(b) : (b * 60) / bpm);
      const s2b = (s) => (HX.secToBeats ? HX.secToBeats(s) : (s * bpm) / 60);
      const sec0 = Math.max(0, b2s(S.ui.scrollX)), sec1 = Math.max(sec0 + 0.5, b2s(B(w)));
      const pxPerSec = Math.max(1, (bpm / 60) * z);
      const steps = [0.25, 0.5, 1, 2, 5, 10, 15, 30, 60, 120];
      let secStep = steps[steps.length - 1];
      for (let i = 0; i < steps.length; i++) {
        if (steps[i] * pxPerSec >= 54) { secStep = steps[i]; break; }
      }
      const fmtTime = (s) => {
        const m = Math.floor(s / 60);
        const rem = s - m * 60;
        const whole = Math.floor(rem);
        const frac = Math.round((rem - whole) * 10);
        const ss = (whole < 10 ? '0' : '') + whole;
        return secStep < 1 ? (m + ':' + ss + '.' + frac) : (m + ':' + ss);
      };
      const k0 = Math.floor(sec0 / secStep), k1 = Math.ceil(sec1 / secStep);
      for (let k = k0; k <= k1; k++) {
        const tSec = k * secStep;
        if (tSec < 0) continue;
        const x = Math.round(X(s2b(tSec))) + 0.5;
        if (x < -10 || x > w + 10) continue;
        ctx.fillStyle = colors['--tx2'];
        ctx.fillRect(x, TOP_H - 8, 1, 8);
        ctx.fillStyle = colors['--tx1'];
        ctx.fillText(fmtTime(tSec), x + 3, TOP_H - 6);
      }
    } else {
      const GL = HX.grid.lines(S.ui.scrollX, B(w), z), RL = GL.filter((gl) => gl.kind === 'bar');
      /* the filtered list loses barPx: read it from the full one, or every bar number is drawn and they overlap */
      const barPx = GL.barPx || (RL.length > 1 ? (RL[1].at - RL[0].at) * z : 999);
      const minPx = 44; let every = 1; while (every * barPx < minPx && every < 1024) every *= 2;
      for (const gl of RL) {
        const x = Math.round(X(gl.at)) + 0.5;
        const major = (gl.bar - 1) % every === 0;
        ctx.fillStyle = major ? colors['--tx2'] : colors['--tx3'];
        ctx.fillRect(x, TOP_H - (major ? 8 : 4), 1, major ? 8 : 4);
        if (major && x + 22 < w) { ctx.fillStyle = colors['--tx1']; ctx.fillText(String(gl.bar), x + 3, TOP_H - 6); }
      }
    }
    // findings markers in the ruler: cluster within 10px (keeping highest severity) and sit above bar numbers
    const sevRank = (sev) => (sev === 'high' ? 3 : sev === 'med' ? 2 : 1);
    const markers = [];
    S.findings.forEach((f) => {
      if (f.status === 'skipped') return;
      const x = X(f.at); if (x < -4 || x > w + 4) return;
      markers.push({ x, sev: f.sev, r: sevRank(f.sev) });
    });
    markers.sort((a, b) => a.x - b.x);
    const clustered = [];
    for (const m of markers) {
      const prev = clustered.length ? clustered[clustered.length - 1] : null;
      if (prev && Math.abs(m.x - prev.x) < 10) {
        if (m.r > prev.r) { prev.sev = m.sev; prev.r = m.r; }
      } else {
        clustered.push({ x: m.x, sev: m.sev, r: m.r });
      }
    }
    const my = ly + 3.5;
    for (const m of clustered) {
      ctx.fillStyle = m.sev === 'high' ? colors['--bad'] : m.sev === 'med' ? colors['--warn'] : colors['--tx2'];
      ctx.beginPath(); ctx.moveTo(m.x, my - 2.5); ctx.lineTo(m.x + 2.5, my); ctx.lineTo(m.x, my + 2.5); ctx.lineTo(m.x - 2.5, my); ctx.closePath(); ctx.fill();
    }
    ctx.fillStyle = colors['--line']; ctx.fillRect(0, TOP_H - 1, w, 1);
  }

  /* ── interaction ── */
  function bindLanes() {
    bindZoom(lanesWrap);
    const marqueeEl = h('div.arr-marquee', { hidden: true, 'aria-hidden': 'true' });
    lanesWrap.append(marqueeEl);
    lanesWrap.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      const rect = lanesWrap.getBoundingClientRect();
      const x = e.clientX - rect.left, y = e.clientY - rect.top;
      const hit = hitAt(x, y);
      if (!hit) return;
      if (hit.row.tempoMapLane) return HX.tempoMapLane.pointerDown(e, hit, { rect, B, X, snap, lanesWrap });
      if (HX.tempoMapLane && HX.tempoMapLane.overlayPointerDown && HX.tempoMapLane.overlayPointerDown(e, hit, { rect, B, X, lanesWrap })) return;
      if (hit.row.chordLane) return HX.chordTrack.pointerDown(e, hit, { rect, B, X, lanesWrap });   // a chord block (js/chord_track.js)
      if (hit.row.lyricsLane) return HX.lyrics.pointerDown(e, hit, { rect, B, X, lanesWrap });      // a lyric line (js/lyrics.js)
      if (hit.row.lane) return HX.takes.pointerDown(e, hit, { rect, B, snap, lanesWrap });   // drag across a take: comp it
      if (hit.row.autoLane || hit.row.tempoLane) return HX.auto.pointerDown(e, hit, { rect, B, X, snap, lanesWrap });   // an automation point, or the tempo track
      if (hit.zone === 'xfade') return HX.xfade.pointerDown(e, hit, { rect, B, X, lanesWrap });
      const { row, c, zone } = hit;
      const mod = !!(e.metaKey || e.ctrlKey || e.shiftKey);
      const clickBeat = Math.max(0, HX.snapBeat(hit.beat, e));
      if (!c) {
        /* Empty lane: single-click sets Live-style insert marker immediately; drag draws rubber-band marquee selection */
        S.ui.insertBeat = clickBeat;
        A.dirty = true;
        const baseIds = mod && HX.selectedClipIds ? HX.selectedClipIds() : [];
        if (!mod) HX.select(row.t.id, null);
        if (lanesWrap.setPointerCapture) { try { lanesWrap.setPointerCapture(e.pointerId); } catch (_) {} }
        const startX = x, startY = y;
        let draggingMarquee = false;
        let lastPickSig = null;            // the selection as last sent: a move that picks the same clips sends nothing
        const updateMarquee = (cx, cy, ev) => {
          const x0 = Math.max(0, Math.min(startX, cx)), x1 = Math.max(0, Math.max(startX, cx));
          const y0 = Math.max(0, Math.min(startY, cy)), y1 = Math.max(0, Math.max(startY, cy));
          marqueeEl.hidden = false;
          marqueeEl.style.left = x0 + 'px';
          marqueeEl.style.top = y0 + 'px';
          marqueeEl.style.width = Math.max(1, x1 - x0) + 'px';
          marqueeEl.style.height = Math.max(1, y1 - y0) + 'px';
          const b0 = Math.max(0, sn(B(x0), ev)), b1 = Math.max(0, sn(B(x1), ev));
          const picked = baseIds.slice();
          const pickedSet = new Set(picked);
          const trackIds = [];
          const trackSet = new Set();
          let firstTrack = row.t.id;
          rows().forEach((r) => {
            if (r.lane || r.autoLane || r.tempoLane || !r.t || !r.t.clips || r.t.isMaster || r.t.isReturn) return;
            if (r.y + r.hgt < y0 || r.y > y1) return;
            if (!trackSet.has(r.t.id)) { trackSet.add(r.t.id); trackIds.push(r.t.id); }
            r.t.clips.forEach((cl) => {
              if (cl.start + cl.len > b0 && cl.start < b1) {
                if (!pickedSet.has(cl.id)) { pickedSet.add(cl.id); picked.push(cl.id); }
                if (!firstTrack) firstTrack = r.t.id;
              }
            });
          });
          /* 'select' re-syncs every track header, every mixer strip and the Session grid: it is sent only when the
             rubber band picks a different set of clips, not on every pointer move */
          const pickSig = firstTrack + '\u0001' + picked.join('\u0001');
          if (pickSig !== lastPickSig) {
            lastPickSig = pickSig;
            if (HX.setSelectedClips) HX.setSelectedClips(picked, firstTrack);
          }
          S.ui.timeSel = b1 > b0 + 1e-6 ? { start: b0, end: b1, trackIds: trackIds.length ? trackIds : [row.t.id] } : null;
          A.dirty = true;
          HX.info(picked.length ? ('Selected ' + (b1 - b0).toFixed(2).replace(/\.00$/, '') + ' beats · ⌘C copy · ⌘X cut · ⌘D duplicate · ⌘E split · ⌘L loop · ⌫ delete') : 'Drag across clips to select');
        };
        const sn = (b, ev) => HX.snapBeat(b, ev);
        const mvM = (ev) => {
          const cx = ev.clientX - rect.left, cy = ev.clientY - rect.top;
          if (!draggingMarquee && Math.hypot(cx - startX, cy - startY) >= 4) draggingMarquee = true;
          if (draggingMarquee) updateMarquee(cx, cy, ev);
        };
        const offM = () => {
          marqueeEl.hidden = true;
          lanesWrap.removeEventListener('pointermove', mvM);
          lanesWrap.removeEventListener('pointerup', upM);
          lanesWrap.removeEventListener('pointercancel', cancelM);
        };
        /* a cancelled pointer only takes the rubber band away: it is not a click, so it neither clears the time
           selection nor moves the playhead on the Master lane */
        const cancelM = () => { offM(); A.dirty = true; };
        const upM = () => {
          offM();
          if (!draggingMarquee) {
            S.ui.timeSel = null;
            const targetBeat = Math.max(0, snap(hit.beat));
            S.ui.insertBeat = targetBeat;
            if (row.t && row.t.id) S.ui.insertTrackId = row.t.id;
            if (row.t && row.t.isMaster && HX.locate) {
              HX.locate(targetBeat);
            }
            A.dirty = true;
          }
        };
        lanesWrap.addEventListener('pointermove', mvM);
        lanesWrap.addEventListener('pointerup', upM);
        lanesWrap.addEventListener('pointercancel', cancelM);
        return;
      }
      const slipChord = !!(c && c.kind === 'audio' && (e.metaKey || e.ctrlKey) && e.altKey && (zone === 'move' || zone === 'select'));
      if (e.shiftKey && !mod && !slipChord && (zone === 'move' || zone === 'select') && HX.selectClipRange) {
        HX.selectClipRange(row.t.id, c.id);
        A.dirty = true;
        return;
      }
      if (mod && !slipChord && zone === 'move' && HX.toggleClipSelection) {
        HX.toggleClipSelection(row.t.id, c.id);
        return;
      }
      const alreadyInMulti = HX.isClipSelected && HX.isClipSelected(c.id) && (HX.selectedClipIds ? HX.selectedClipIds().length > 1 : false);
      if (!alreadyInMulti) HX.select(row.t.id, c.id);
      if (!slipChord && (zone === 'move' || zone === 'timeSel')) {
        S.ui.insertBeat = clickBeat;
        if (row.t && row.t.id) S.ui.insertTrackId = row.t.id;
        A.dirty = true;
      }
      if (lanesWrap.setPointerCapture) { try { lanesWrap.setPointerCapture(e.pointerId); } catch (_) {} }
      const sn = (b, ev) => HX.snapBeat(b, ev);                  // hold ⌘ (or ⌥) while dragging, or turn Snap off: no snapping
      const bx = (ev) => B(ev.clientX - rect.left);
      let moved = false, mv, up, revert = null;   // revert: puts the clip(s) back as they were (pointercancel, Escape)
      if (slipChord) {
        /* Ableton Live 12 ⌘⌥-Drag Interactive Canvas Slip Editing (shifts audio inside clip via region_slip) */
        const sr = (S.session && S.session.sampleRate) || 48000;
        const bpm = (S.session && S.session.tempo) || 120;
        const spbVal = (sr * 60) / bpm;
        const startBeat = hit.beat;
        const origSlip = c.slipSamples || 0;
        const origOffs = c.offs || 0;
        const origOffS = c.offS || 0;
        let curDeltaSamples = 0;
        lanesWrap.style.cursor = 'ew-resize';
        mv = (ev) => {
          if (Math.abs(ev.clientX - e.clientX) > 2) moved = true;
          if (!moved) return;
          const deltaBeats = bx(ev) - startBeat;
          /* Dragging right shifts audio later -> region_slip uses negative delta_samples (same sign as batchd.slipDelta) */
          curDeltaSamples = -Math.round(deltaBeats * spbVal);
          c.slipSamples = origSlip + curDeltaSamples;
          c.offs = Math.max(0, origOffs - deltaBeats);
          c.offS = Math.max(0, origOffS + curDeltaSamples);
          A.dirty = true;
          HX.info('Slip ' + c.name + ' · ' + (deltaBeats >= 0 ? '+' : '') + deltaBeats.toFixed(2) + ' beats');
        };
        revert = () => { c.slipSamples = origSlip; c.offs = origOffs; c.offS = origOffS; };
        up = () => {
          lanesWrap.style.cursor = '';
          if (!moved || curDeltaSamples === 0) return;
          c.slipSamples = origSlip;
          c.offs = origOffs;
          c.offS = origOffS;
          HX.commit('Slip ' + c.name + ' (' + curDeltaSamples + ' samples)', [{
            trackId: row.t.id,
            param: 'regionSlip',
            key: c.id,
            before: origSlip,
            after: origSlip + curDeltaSamples,
          }]);
        };
      } else if (zone === 'move') {
        S.ui.timeSel = null;
        A.dirty = true;
        const selIds = alreadyInMulti && HX.selectedClipIds ? HX.selectedClipIds() : [c.id];
        if (selIds.length > 1) {
          const group = selIds.map((id) => HX.findClip(id)).filter(Boolean).map((f) => ({
            c: f.clip, from: f.track, beforeStart: f.clip.start, beforeTrackId: f.track.id,
          }));
          const minStart = Math.min(...group.map((g) => g.beforeStart));
          const anchorEntry = group.find((g) => g.c.id === c.id) || group[0];
          const grabOff = hit.beat - anchorEntry.beforeStart;
          const sameSourceTrack = new Set(group.map((g) => g.beforeTrackId)).size === 1;
          let lastDelta = NaN, lastTargetTrackId;      // the step as last applied
          mv = (ev) => {
            if (Math.abs(ev.clientX - e.clientX) > 3 || Math.abs(ev.clientY - e.clientY) > 6) {
              moved = true;
              HX.dragging = true;
              lanesWrap.style.cursor = 'grabbing';
            }
            if (!moved) return;
            const curRect = lanesWrap.getBoundingClientRect();
            const targetAnchor = Math.max(0, sn(B(ev.clientX - curRect.left) - grabOff, ev));
            const delta = Math.max(-minStart, targetAnchor - anchorEntry.beforeStart);
            let targetTrackId = null;
            if (sameSourceTrack) {
              const r = rows().find((rowItem) => { const yy = ev.clientY - curRect.top; return yy >= rowItem.y && yy < rowItem.y + rowItem.hgt; });
              if (r && !r.tempoLane && r.t && canHold(r.t, anchorEntry.c)) targetTrackId = r.t.id;
            }
            /* with snap on, most pointer moves land on the grid step already applied: nothing to move or re-draw */
            if (delta === lastDelta && targetTrackId === lastTargetTrackId) return;
            lastDelta = delta; lastTargetTrackId = targetTrackId;
            group.forEach((g) => {
              const to = targetTrackId || g.from.id;
              HX.setLocal({ trackId: g.from.id, param: 'regionMove', key: g.c.id }, { trackId: to, start: Math.max(0, g.beforeStart + delta) });
            });
          };
          revert = () => group.forEach((g) => {
            HX.setLocal({ trackId: g.beforeTrackId, param: 'regionMove', key: g.c.id }, { trackId: g.beforeTrackId, start: g.beforeStart });
          });
          up = () => {
            lanesWrap.style.cursor = '';
            if (!moved) { HX.select(row.t.id, c.id); S.ui.insertBeat = Math.max(0, snap(hit.beat)); A.dirty = true; return; }
            const ops = group.map((g) => {
              const cur = HX.findClip(g.c.id);
              const afterTrackId = cur ? cur.track.id : g.from.id;
              return {
                trackId: g.beforeTrackId, param: 'regionMove', key: g.c.id,
                before: { trackId: g.beforeTrackId, start: g.beforeStart },
                after: { trackId: afterTrackId, start: g.c.start },
              };
            }).filter((o) => o.after.trackId !== o.before.trackId || Math.abs(o.after.start - o.before.start) > 1e-9);
            if (ops.length) {
              HX.commit('Move ' + ops.length + ' clips', ops);
              ops.forEach((o) => {
                const fc = HX.findClip && HX.findClip(o.key);
                emitClipMoved({
                  clipId: o.key, trackId: o.after.trackId, fromTrackId: o.before.trackId,
                  start: o.after.start, beforeStart: o.before.start, deltaBeats: o.after.start - o.before.start,
                  len: fc && fc.clip ? fc.clip.len : 0, isCopy: false,
                });
              });
              const minS = Math.min(...ops.map((o) => o.after.start));
              const maxE = Math.max(...ops.map((o) => {
                const fc = HX.findClip && HX.findClip(o.key);
                return o.after.start + (fc && fc.clip ? fc.clip.len : 0);
              }));
              warnMasterFade(minS, Math.max(0, maxE - minS));
            }
          };
        } else {
        const grabOff = hit.beat - c.start, from = row.t, before = { trackId: from.id, start: c.start };
        const op = { trackId: from.id, param: 'regionMove', key: c.id };
        mv = (ev) => {
          if (Math.abs(ev.clientX - e.clientX) > 3 || Math.abs(ev.clientY - e.clientY) > 6) {
            moved = true;
            HX.dragging = true;
            lanesWrap.style.cursor = 'grabbing';
          }
          if (!moved) return;
          const curRect = lanesWrap.getBoundingClientRect();
          const r = rows().find((rowItem) => { const yy = ev.clientY - curRect.top; return yy >= rowItem.y && yy < rowItem.y + rowItem.hgt; });
          const cur = HX.findClip(c.id); if (!cur) return;
          const to = r && !r.tempoLane && r.t && canHold(r.t, c) ? r.t.id : cur.track.id;
          const ns = Math.max(0, sn(B(ev.clientX - curRect.left) - grabOff, ev));
          if (to === cur.track.id && ns === cur.clip.start) return;   // already there (the same grid step): nothing to move or re-draw
          HX.setLocal(op, { trackId: to, start: ns });
        };
        revert = () => HX.setLocal(op, { trackId: before.trackId, start: before.start });
        up = () => {
          lanesWrap.style.cursor = '';
          const cur = HX.findClip(c.id);
          if (!moved) { S.ui.insertBeat = Math.max(0, snap(hit.beat)); A.dirty = true; return; }     // single-click sets insert marker without jumping playhead
          const after = cur && { trackId: cur.track.id, start: c.start };
          if (after && (after.trackId !== before.trackId || Math.abs(after.start - before.start) > 1e-9)) {
            HX.commit('Move ' + c.name + (after.trackId !== before.trackId ? ' to ' + HX.track(after.trackId).name : ''), [Object.assign({}, op, { before, after })]);
            emitClipMoved({
              clipId: c.id, trackId: after.trackId, fromTrackId: before.trackId,
              start: after.start, beforeStart: before.start, deltaBeats: after.start - before.start,
              len: c.len || 0, isCopy: false,
            });
            warnMasterFade(after.start, c.len);
          }
        };
        }
      } else if (zone === 'trimL' || zone === 'trimR') {
        const stretchMode = !!(e.shiftKey && c.kind === 'audio');
        const before = { start: c.start, len: c.len, stretchFactor: c.stretchFactor || 1, warped: !!c.warped };
        const end = c.start + c.len, minLen = 1 / 16;
        if (stretchMode) {
          /* Ableton Live 12 Shift+Drag Audio Clip Edge Time-Stretch via region_set_warp */
          const op = { trackId: row.t.id, param: 'regionStretch', key: c.id };
          const origLen = before.len;
          mv = (ev) => {
            moved = true;
            const ns = zone === 'trimL' ? HX.clamp(sn(bx(ev), ev), 0, end - minLen) : c.start;
            const ne = zone === 'trimR' ? Math.max(c.start + minLen, sn(bx(ev), ev)) : end;
            const newLen = Math.max(minLen, ne - ns);
            const factor = Math.round((newLen / Math.max(minLen, origLen)) * 1000) / 1000;
            HX.setLocal(op, { start: ns, len: newLen, origLen, stretchFactor: factor, warped: true });
            HX.info('Time-stretch ' + c.name + ' · ' + Math.round(factor * 100) + '% (' + newLen.toFixed(2) + ' beats)');
            A.dirty = true;
          };
          revert = () => HX.setLocal(op, { start: before.start, len: before.len, origLen, stretchFactor: before.stretchFactor, warped: before.warped });
          up = () => {
            if (moved && (Math.abs(c.start - before.start) > 1e-6 || Math.abs(c.len - before.len) > 1e-6)) {
              const factor = Math.round((c.len / Math.max(minLen, origLen)) * 1000) / 1000;
              HX.commit('Time-stretch ' + c.name + ' (' + Math.round(factor * 100) + '%)', [{
                trackId: row.t.id, param: 'regionStretch', key: c.id,
                before: { start: before.start, len: before.len, stretchFactor: before.stretchFactor, warped: before.warped },
                after: { start: c.start, len: c.len, origLen, stretchFactor: factor, warped: true },
              }]);
              if (c.start + c.len > before.start + before.len + 1e-9) warnMasterFade(c.start, c.len);
            }
          };
        } else {
          /* the left edge never goes before the start of the clip's audio file: the engine refuses a region that would
             (a mock clip knows its own offset; a real audio clip's comes from the engine, read now if it is not known,
             and until it is the edge may shorten the clip but not reach further left) */
          const loopy = !!c.loop;
          const realAudio = !!(c.real && c.kind === 'audio' && !loopy);
          const W = HX.warp;
          let offReading = false;
          if (zone === 'trimL' && realAudio && W && W.sourceOffset && W.sourceOffset(c) == null && W.readSourceOffset
              && HX.mcp && HX.mcp.has && HX.mcp.has('take_list')) {
            offReading = true;
            Promise.resolve(W.readSourceOffset(c)).catch(() => {}).then(() => { offReading = false; });
          }
          const srcStartNow = () => {
            if (!realAudio) return 0;
            const off = W && W.sourceOffset ? W.sourceOffset(c) : 0;
            if (off == null) return offReading ? before.start : 0;
            return Math.max(0, before.start - (HX.secToBeats ? HX.secToBeats(off) : off * ((S.session && S.session.tempo) || 120) / 60));
          };
          const srcStart = c.real ? 0 : c.start - (c.offs || 0);                     // a mock clip cannot reach before its audio
          const srcEnd = (c.loop || c.real || !c.peaks) ? Infinity : c.start - (c.offs || 0) + c.peaks.length / HX.PEAK_RES;
          const op = { trackId: row.t.id, param: 'regionTrim', key: c.id };
          const linkedSibs = LT.linkedClipsFor(row.t.id, c).map((s) => ({
            track: s.track, clip: s.clip, before: { start: s.clip.start, len: s.clip.len },
          }));
          if (zone === 'trimR' && c.loop && !c.loopBaseLen) c.loopBaseLen = before.len;
          mv = (ev) => {
            moved = true;
            if (zone === 'trimL') {
              const floorB = c.real ? srcStartNow() : srcStart;
              const ns = HX.clamp(sn(bx(ev), ev), Math.min(Math.max(0, floorB), end - minLen), end - minLen);
              if (ns === c.start && c.len === end - ns) return;        // the same grid step: already applied
              const dStart = ns - before.start;
              HX.setLocal(op, { start: ns, len: end - ns });
              linkedSibs.forEach((s) => {
                const sEnd = s.before.start + s.before.len;
                const sns = HX.clamp(s.before.start + dStart, 0, sEnd - minLen);
                HX.setLocal({ trackId: s.track.id, param: 'regionTrim', key: s.clip.id }, { start: sns, len: sEnd - sns });
              });
            } else {
              const ne = HX.clamp(sn(bx(ev), ev), c.start + minLen, srcEnd);
              if (c.len === ne - c.start) return;                      // the same grid step: already applied
              const dEnd = ne - end;
              HX.setLocal(op, { start: c.start, len: ne - c.start });
              if (c.loop && c.loopBaseLen > 0) c.loopRepeats = Math.max(1, Math.ceil(c.len / c.loopBaseLen));
              linkedSibs.forEach((s) => {
                const sne = Math.max(s.before.start + minLen, s.before.start + s.before.len + dEnd);
                HX.setLocal({ trackId: s.track.id, param: 'regionTrim', key: s.clip.id }, { start: s.before.start, len: sne - s.before.start });
              });
            }
          };
          revert = () => {
            HX.setLocal(op, { start: before.start, len: before.len });
            linkedSibs.forEach((s) => HX.setLocal({ trackId: s.track.id, param: 'regionTrim', key: s.clip.id }, { start: s.before.start, len: s.before.len }));
          };
          up = () => {
            if (moved && (c.start !== before.start || c.len !== before.len)) {
              const ops = [Object.assign({}, op, { before: { start: before.start, len: before.len }, after: { start: c.start, len: c.len } })];
              linkedSibs.forEach((s) => {
                if (s.clip.start !== s.before.start || s.clip.len !== s.before.len) {
                  ops.push({ trackId: s.track.id, param: 'regionTrim', key: s.clip.id, before: s.before, after: { start: s.clip.start, len: s.clip.len } });
                }
              });
              HX.commit(ops.length > 1 ? ('Trim ' + ops.length + ' linked clips') : ('Trim ' + c.name), ops);
              if (c.start + c.len > before.start + before.len + 1e-9) warnMasterFade(c.start, c.len);
            }
          };
        }
      } else if (zone === 'fadeIn' || zone === 'fadeOut') {
        const before = { fin: c.fadeIn || 0, fout: c.fadeOut || 0, shapeIn: c.fadeInShape, shapeOut: c.fadeOutShape };
        const op = { trackId: row.t.id, param: 'regionFades', key: c.id };
        const linkedSibs = LT.linkedClipsFor(row.t.id, c).map((s) => ({
          track: s.track, clip: s.clip,
          before: { fin: s.clip.fadeIn || 0, fout: s.clip.fadeOut || 0, shapeIn: s.clip.fadeInShape, shapeOut: s.clip.fadeOutShape },
        }));
        fadeDrag = { clipId: c.id, zone, ms: A.fades.beatsToMs(zone === 'fadeIn' ? before.fin : before.fout) };
        A.dirty = true;
        mv = (ev) => {
          moved = true;
          const b = bx(ev);
          const fin = zone === 'fadeIn' ? A.fades.clampFadeIn(b - c.start, c) : (c.fadeIn || 0);
          const fout = zone === 'fadeOut' ? A.fades.clampFadeOut(c.start + c.len - b, c) : (c.fadeOut || 0);
          HX.setLocal(op, { fin, fout, shapeIn: c.fadeInShape, shapeOut: c.fadeOutShape });
          linkedSibs.forEach((s) => {
            const sFin = zone === 'fadeIn' ? A.fades.clampFadeIn(fin, s.clip) : (s.clip.fadeIn || 0);
            const sFout = zone === 'fadeOut' ? A.fades.clampFadeOut(fout, s.clip) : (s.clip.fadeOut || 0);
            HX.setLocal({ trackId: s.track.id, param: 'regionFades', key: s.clip.id }, { fin: sFin, fout: sFout, shapeIn: s.clip.fadeInShape, shapeOut: s.clip.fadeOutShape });
          });
          const ms = A.fades.beatsToMs(zone === 'fadeIn' ? fin : fout);
          fadeDrag = { clipId: c.id, zone, ms };
          HX.info((zone === 'fadeIn' ? 'Fade in ' : 'Fade out ') + c.name + ' · ' + A.fades.formatMs(ms));
          A.dirty = true;
        };
        revert = () => {
          HX.setLocal(op, before);
          linkedSibs.forEach((s) => HX.setLocal({ trackId: s.track.id, param: 'regionFades', key: s.clip.id }, s.before));
        };
        up = () => {
          fadeDrag = null;
          A.dirty = true;
          if (moved && (c.fadeIn !== before.fin || c.fadeOut !== before.fout)) {
            const ms = A.fades.beatsToMs(zone === 'fadeIn' ? c.fadeIn : c.fadeOut);
            const ops = [Object.assign({}, op, { before, after: { fin: c.fadeIn, fout: c.fadeOut, shapeIn: c.fadeInShape, shapeOut: c.fadeOutShape } })];
            linkedSibs.forEach((s) => {
              ops.push({ trackId: s.track.id, param: 'regionFades', key: s.clip.id, before: s.before, after: { fin: s.clip.fadeIn || 0, fout: s.clip.fadeOut || 0, shapeIn: s.clip.fadeInShape, shapeOut: s.clip.fadeOutShape } });
            });
            HX.commit((zone === 'fadeIn' ? 'Fade in ' : 'Fade out ') + (ops.length > 1 ? (ops.length + ' linked clips') : c.name) + ' (' + A.fades.formatMs(ms) + ')', ops);
          }
        };
      } else if (zone === 'fadeInCurve' || zone === 'fadeOutCurve') {
        const isIn = zone === 'fadeInCurve';
        const order = isIn ? A.fades.SHAPE_ORDER_IN : A.fades.SHAPE_ORDER_OUT;
        const before = { fin: c.fadeIn || 0, fout: c.fadeOut || 0, shapeIn: c.fadeInShape, shapeOut: c.fadeOutShape };
        const startShape = (isIn ? c.fadeInShape : c.fadeOutShape) || 'constant_power';
        const startIdx = Math.max(0, order.indexOf(startShape));
        const op = { trackId: row.t.id, param: 'regionFades', key: c.id };
        fadeDrag = { clipId: c.id, zone, shape: startShape };
        A.dirty = true;
        mv = (ev) => {
          moved = true;
          const dy = e.clientY - ev.clientY;   /* drag up = more convex / higher bow; drag down = more concave */
          const stepPx = ev.shiftKey ? 28 : 16;
          const idx = HX.clamp(startIdx + Math.round(dy / stepPx), 0, order.length - 1);
          const sh = order[idx];
          const shapeIn = isIn ? sh : c.fadeInShape;
          const shapeOut = isIn ? c.fadeOutShape : sh;
          HX.setLocal(op, { fin: before.fin, fout: before.fout, shapeIn, shapeOut });
          fadeDrag = { clipId: c.id, zone, shape: sh };
          HX.info((isIn ? 'Fade-in curve ' : 'Fade-out curve ') + c.name + ' · ' + A.fades.shapeLabel(sh));
          A.dirty = true;
        };
        revert = () => HX.setLocal(op, before);
        up = () => {
          fadeDrag = null;
          A.dirty = true;
          if (moved && (c.fadeInShape !== before.shapeIn || c.fadeOutShape !== before.shapeOut)) {
            const sh = isIn ? c.fadeInShape : c.fadeOutShape;
            HX.commit((isIn ? 'Fade-in curve ' : 'Fade-out curve ') + c.name + ' (' + A.fades.shapeLabel(sh) + ')', [Object.assign({}, op, { before, after: { fin: c.fadeIn || 0, fout: c.fadeOut || 0, shapeIn: c.fadeInShape, shapeOut: c.fadeOutShape } })]);
          }
        };
      } else if (zone === 'select') {
        /* Ableton-style waveform body click-drag: click = place playhead; drag = select part of clip(s) across 1+ tracks */
        const startX = x, startY = y;
        const anchorBeat = Math.max(0, sn(hit.beat, e));
        let draggingSel = false;
        let lastSelSig = null;             // the clips as last selected: the same set is not sent again
        mv = (ev) => {
          const cx = ev.clientX - rect.left, cy = ev.clientY - rect.top;
          if (!draggingSel && Math.hypot(cx - startX, cy - startY) >= 4) draggingSel = true;
          if (!draggingSel) return;
          moved = true;
          const curBeat = Math.max(0, sn(bx(ev), ev));
          const b0 = Math.min(anchorBeat, curBeat), b1 = Math.max(anchorBeat, curBeat);
          const y0 = Math.min(startY, cy), y1 = Math.max(startY, cy);
          const trackIds = [];
          const trackSet = new Set();
          const picked = [];
          const pickedSet = new Set();
          rows().forEach((r) => {
            if (r.lane || r.autoLane || r.tempoLane || !r.t || !r.t.clips || r.t.isMaster || r.t.isReturn) return;
            if (r.y + r.hgt < y0 || r.y > y1) return;
            if (!trackSet.has(r.t.id)) { trackSet.add(r.t.id); trackIds.push(r.t.id); }
            r.t.clips.forEach((cl) => {
              if (cl.start + cl.len > b0 + 1e-6 && cl.start < b1 - 1e-6 && !pickedSet.has(cl.id)) { pickedSet.add(cl.id); picked.push(cl.id); }
            });
          });
          if (!trackIds.length) trackIds.push(row.t.id);
          if (b1 > b0 + 1e-6) {
            S.ui.timeSel = { start: b0, end: b1, trackIds };
            if (HX.setSelectedClips && picked.length) {
              const selSig = trackIds[0] + '\u0001' + picked.join('\u0001');
              if (selSig !== lastSelSig) { lastSelSig = selSig; HX.setSelectedClips(picked, trackIds[0]); }
            }
            const beatsStr = (b1 - b0).toFixed(2).replace(/\.00$/, '');
            HX.info('Selected ' + beatsStr + ' beats (' + HX.bbtStr(b0) + ' – ' + HX.bbtStr(b1) + ') · ⌘C copy · ⌘X cut · ⌘D duplicate · ⌘E split · ⌘L loop · ⌫ delete');
          } else {
            S.ui.timeSel = null;
          }
          A.dirty = true;
        };
        const prevTimeSel = S.ui.timeSel;
        revert = () => { S.ui.timeSel = prevTimeSel || null; };
        up = () => {
          if (!draggingSel) {
            S.ui.timeSel = null;
            HX.select(row.t.id, c.id);
            S.ui.insertBeat = Math.max(0, sn(hit.beat, e));
            A.dirty = true;
          }
        };
      } else if (zone === 'gain') {
        const before = c.gainDb || 0, op = { trackId: row.t.id, param: 'clipGain', key: c.id };
        mv = (ev) => {
          moved = true;
          const db = before - (ev.clientY - e.clientY) * (ev.shiftKey ? 0.05 : 0.25);   // 4 px a dB, shift = fine
          HX.live(op, Math.round(HX.clamp(db, -24, 12) * 10) / 10);
        };
        revert = () => HX.live(op, before);
        up = () => { if (moved && c.gainDb !== before) HX.commit(c.name + ' clip gain ' + HX.fmtDb(c.gainDb, true) + ' dB', [Object.assign({}, op, { before, after: c.gainDb })]); };
      }
      let finished = false;
      const hasWinEvt = typeof window !== 'undefined' && typeof window.addEventListener === 'function';
      A._rowsHold = true;                                 // moving, trimming or fading a clip never changes a row
      const detach = () => {
        finished = true;
        HX.dragging = false;
        A._rowsHold = false;
        if (mv) lanesWrap.removeEventListener('pointermove', mv);
        lanesWrap.removeEventListener('pointerup', upAll);
        lanesWrap.removeEventListener('pointercancel', cancelAll);
        if (hasWinEvt) {
          window.removeEventListener('pointerup', upAll);
          window.removeEventListener('pointercancel', cancelAll);
          window.removeEventListener('keydown', escKey, true);
        }
      };
      const upAll = () => {
        if (finished) return;
        detach();
        if (typeof up === 'function') up();              // a part of a clip with no drag of its own: a plain click
        A.dirty = true;
      };
      /* a cancelled pointer (the system took it: a gesture, an alert, the window losing it) or Escape puts the clip(s)
         back where they were and commits nothing; before, a cancel committed the half-finished drag */
      const cancelAll = () => {
        if (finished) return;
        finished = true;
        /* put back while HX.dragging is still set: listeners of a finished move ('clip-moved') never saw this drag */
        if (moved && revert) { try { revert(); } catch (err) { HX.log && HX.log('err', 'drag cancel · ' + (err && err.message)); } }
        detach();
        fadeDrag = null;
        lanesWrap.style.cursor = '';
        A.dirty = true;
        if (moved) HX.info('Drag cancelled · nothing changed');
      };
      function escKey(ev) {
        if (ev.key !== 'Escape') return;
        ev.preventDefault();
        if (ev.stopImmediatePropagation) ev.stopImmediatePropagation();
        cancelAll();
      }
      A._cancelClipDrag = cancelAll;
      if (mv) lanesWrap.addEventListener('pointermove', mv);
      lanesWrap.addEventListener('pointerup', upAll);
      lanesWrap.addEventListener('pointercancel', cancelAll);
      if (hasWinEvt) {
        window.addEventListener('pointerup', upAll);
        window.addEventListener('pointercancel', cancelAll);
        window.addEventListener('keydown', escKey, true);
      }
    });
    lanesWrap.addEventListener('dblclick', (e) => {
      const rect = lanesWrap.getBoundingClientRect();
      const hit = hitAt(e.clientX - rect.left, e.clientY - rect.top);
      if (hit && hit.row && hit.row.chordLane) return HX.chordTrack.dblclick(hit, e);   /* a chord block, or an empty spot on the Chord Track */
      if (hit && hit.row && hit.row.lyricsLane) return HX.lyrics.dblclick(hit, e);      /* a lyric line on the Lyrics Track */
      if (HX.auto && HX.auto.dblclick(hit)) return;   /* a point on the line of an automation lane */
      if (hit && hit.row && hit.row.t && hit.row.t.isMaster) {
        if (HX.openMasterDevices) HX.openMasterDevices();
        return;
      }
      if (hit && hit.row && hit.row.t && hit.row.t.miniMuted) {
        hit.row.t.miniMuted = false;
        TV.set(hit.row.t, TV.DEF);
        TV.save();
        renderHeaders();
        return;
      }
      if (hit && hit.foldedGroupClip && HX.groups && typeof HX.groups.toggleFold === 'function') {
        const tr = hit.foldedGroupTrack, cl = hit.foldedGroupClip;
        HX.groups.toggleFold(hit.row.t.id);
        if (tr && cl && HX.select) HX.select(tr.id, cl.id);
        return;
      }
      if (hit && hit.c && (hit.zone === 'fadeIn' || hit.zone === 'fadeOut' || hit.zone === 'fadeInCurve' || hit.zone === 'fadeOutCurve')) { A.fades.resetFade(hit.row.t.id, hit.c, hit.zone); return; }
      if (hit && hit.c && hit.row && hit.row.t) {
        /* Ableton-style double-click on a clip: select it, expand the bottom drawer if collapsed, and open the Clip Editor */
        S.ui.timeSel = null;
        if (HX.select) HX.select(hit.row.t.id, hit.c.id);
        const appEl = HX.$ && HX.$('#app');
        if (appEl && appEl.classList && appEl.classList.contains('bottom-min') && typeof HX.toggleBottom === 'function') {
          HX.toggleBottom();
        }
        S.ui.bottom = 'clip';
        HX.emit('bottom');
        A.dirty = true;
        return;
      }
      if (hit && typeof hit.beat === 'number') {
        const b = Math.max(0, snap(hit.beat));
        S.ui.insertBeat = b;
        HX.locate(b);
      }
    });
    /* "3 bars", or beats when it is not whole bars: counted on the ruler, where a song with a tempo map has its bars */
    function selectionLength(ts) {
      const count = (n, one) => { const r = Math.round(n * 100) / 100; return r + ' ' + one + (r === 1 ? '' : 's'); };
      const bars = HX.barOf ? HX.barOf(ts.end) - HX.barOf(ts.start) : 0;
      if (bars > 0.5 && Math.abs(bars - Math.round(bars)) < 0.005) return count(Math.round(bars), 'bar');
      return count(HX.grid && HX.grid.music ? HX.grid.music(ts.end) - HX.grid.music(ts.start) : ts.end - ts.start, 'beat');
    }
    function loopSelectionToClips(found) {
      if (!found || !found.length || !S.session || !S.session.loop) return;
      const start = Math.min(...found.map((f) => f.clip.start));
      const end = Math.max(...found.map((f) => f.clip.start + f.clip.len));
      if (end <= start) return;
      if (HX.setLoopRange) {
        HX.setLoopRange(start, end, true);
      } else {
        S.session.loop.start = start;
        S.session.loop.end = end;
        S.session.loop.on = true;
        HX.emit('transport');
      }
      HX.locate(start);
      A.dirty = true;
      HX.toast('Loop set to ' + HX.bbtStr(start) + ' – ' + HX.bbtStr(end));
    }
    HX.loopSelectedClips = () => {
      const ts = S.ui && S.ui.timeSel;
      if (ts && ts.end > ts.start + 1e-6 && S.session && S.session.loop) {
        if (HX.setLoopRange) {
          HX.setLoopRange(ts.start, ts.end, true);
        } else {
          S.session.loop.start = ts.start;
          S.session.loop.end = ts.end;
          S.session.loop.on = true;
          HX.emit('transport');
        }
        HX.locate(ts.start);
        A.dirty = true;
        HX.toast('Loop set to ' + HX.bbtStr(ts.start) + ' – ' + HX.bbtStr(ts.end));
        return;
      }
      const ids = HX.selectedClipIds ? HX.selectedClipIds() : (S.ui.clipId ? [S.ui.clipId] : []);
      const found = ids.map((id) => HX.findClip(id)).filter(Boolean);
      if (found.length) loopSelectionToClips(found);
      else HX.toast('Select a time range or clip to loop');
    };

    function openClipMenu(x, y, row, c, clickBeat) {
      if (!HX.openContextMenu) return;
      const ts = S.ui && S.ui.timeSel && S.ui.timeSel.end > S.ui.timeSel.start + 1e-6 ? S.ui.timeSel : null;
      const ids = HX.selectedClipIds && HX.isClipSelected && HX.isClipSelected(c.id) ? HX.selectedClipIds() : [c.id];
      const found = ids.map((id) => HX.findClip(id)).filter(Boolean);
      const multi = found.length > 1;
      const allMuted = found.every((f) => !!f.clip.muted);
      const hasClipboard = !!(S.clipboard && (S.clipboard.clip || (S.clipboard.clips && S.clipboard.clips.length) || (S.clipboard.slots && S.clipboard.slots.length)));
      const atBeat = snap(clickBeat != null ? clickBeat : HX.pos());
      const canSplitHere = !multi && atBeat > c.start + 1e-6 && atBeat < c.start + c.len - 1e-6;

      const items = [
        { header: ts ? ('Selection · ' + selectionLength(ts)) : (multi ? (found.length + ' Clips Selected') : c.name) },
        HX.askAIForSelection && {
          label: ts
            ? '✦ Ask AI about Selected Range…'
            : (multi ? ('✦ Ask AI about ' + found.length + ' Selected Clips…') : ('✦ Ask AI about "' + c.name + '"…')),
          run: () => {
            if (ts) {
              HX.askAIForSelection({ kind: 'section', startBeat: ts.start, endBeat: ts.end, track: row.t });
            } else if (multi) {
              HX.askAIForSelection({ kind: 'clips', clips: found });
            } else {
              HX.askAIForSelection({ kind: 'clip', track: row.t, clip: c });
            }
          },
        },
        { sep: true },
        { label: ts ? 'Cut Selection' : (multi ? ('Cut ' + found.length + ' Clips') : 'Cut'), kbd: '⌘X', run: () => HX.cutClip && HX.cutClip(ts || multi ? null : c.id) },
        { label: ts ? 'Copy Selection' : (multi ? ('Copy ' + found.length + ' Clips') : 'Copy'), kbd: '⌘C', run: () => HX.copyClip && HX.copyClip(ts || multi ? null : c.id) },
        hasClipboard && { label: ts ? 'Paste Over Selection' : (typeof S.ui.insertBeat === 'number' ? 'Paste at Insert Marker' : 'Paste at Playhead'), kbd: '⌘V', run: () => HX.pasteClip && HX.pasteClip(row.t.id) },   // where HX.pasteClip puts it
        { label: ts ? 'Duplicate Selection' : (multi ? ('Duplicate ' + found.length + ' Clips') : 'Duplicate'), kbd: '⌘D', run: () => HX.duplicateClip && HX.duplicateClip(ts || multi ? null : c.id) },
        { label: ts ? 'Delete Selection' : (multi ? ('Delete ' + found.length + ' Clips') : 'Delete'), kbd: '⌫', danger: true, run: () => {
          if (ts && HX.deleteTimeSelection && HX.deleteTimeSelection()) return;
          const ops = found.map((f) => ({
            trackId: f.track.id, param: 'regionRemove', key: f.clip.id,
            before: { clip: Object.assign({}, f.clip), index: f.track.clips.indexOf(f.clip) }, after: null,
          }));
          HX.commit(multi ? ('Delete ' + found.length + ' clips') : ('Delete ' + c.name), ops);
          if (HX.setSelectedClips) HX.setSelectedClips([]);
        } },
        { sep: true },
        ts
          ? { label: 'Split at Selection Edges', kbd: '⌘E', run: () => splitAtSelectionOrPlayhead() }
          : (canSplitHere && { label: 'Split at ' + HX.bbtStr(atBeat), kbd: '⌘E', run: () => HX.commit('Split ' + c.name + ' at ' + HX.bbtStr(atBeat), [{ trackId: row.t.id, param: 'regionSplit', key: c.id, before: Object.assign({}, c), after: atBeat }]) }),
        { label: ts ? 'Consolidate Selection' : 'Consolidate', kbd: '⌘J', run: () => HX.consolidateClip && HX.consolidateClip(ts ? null : c.id) },
        !multi && { label: ts ? 'Crop to Selection' : 'Crop Clip', run: () => HX.cropClip && HX.cropClip(c.id) },
        !multi && c.kind === 'midi' && { label: 'Quantize Notes', kbd: '⌘U', run: () => HX.quantizeSelectedClip && HX.quantizeSelectedClip() },
        !multi && c.kind === 'midi' && HX.midiHumanize && { label: 'Humanize, Strum & Scale-Snap…', kbd: '⌥⇧Z', run: () => HX.midiHumanize.open() },
        !multi && c.kind !== 'midi' && HX.stripSilence && { label: 'Strip Silence…', run: () => HX.stripSilence.open() },
        { label: 'Loop Selection', kbd: '⌘L', run: () => HX.loopSelectedClips() },
        !multi && { label: c.loop ? 'Unloop Clip' : 'Loop Clip (×2)', run: () => HX.toggleClipLoop && HX.toggleClipLoop(c.id) },
        { sep: true },
        { label: allMuted ? (multi ? 'Activate Clips' : 'Activate Clip') : (multi ? 'Deactivate Clips' : 'Deactivate Clip'), kbd: '0', run: () => {
          const nextMute = !allMuted;
          const ops = found.map((f) => ({ trackId: f.track.id, param: 'regionMute', key: f.clip.id, before: !!f.clip.muted, after: nextMute }));
          HX.commit((nextMute ? 'Mute ' : 'Unmute ') + (multi ? found.length + ' clips' : c.name), ops);
        } },
        !multi && { label: 'Rename Clip…', run: () => HX.renameClip && HX.renameClip(c.id) },
        !multi && { label: 'Show Clip in Bottom Bar', run: () => {
          const app = HX.$('#app');
          if (app && app.classList.contains('bottom-min') && HX.toggleBottom) HX.toggleBottom();
          S.ui.bottom = 'clip'; HX.emit('bottom');
        } },
        {
          swatches: HX.STUDIO_COLORS, active: c.color || row.t.color, label: 'Clip Color',
          onPick: (col) => {
            const ops = found.map((f) => ({
              trackId: f.track.id,
              param: 'clipColor',
              key: f.clip.id,
              before: f.clip.color || null,
              after: col,
            }));
            if (typeof HX.commit === 'function' && ops.length) {
              HX.commit(multi ? ('Color ' + found.length + ' clips') : ('Color ' + c.name), ops);
            } else {
              found.forEach((f) => { f.clip.color = col; });
            }
            A.dirty = true;
            HX.toast(multi ? ('Colored ' + found.length + ' clips') : ('Colored ' + c.name));
          },
        },
      ];
      if (!multi && c.kind === 'audio') {
        items.push({ sep: true });
        items.push({
          label: 'Match song tempo' + (c.detectedBpm ? ' (~' + Math.round(c.detectedBpm) + ' BPM)' : ''),
          run: () => HX.matchClipToSongTempo && HX.matchClipToSongTempo(row.t, c),
        });
        if (HX.tempoMapLane && HX.tempoMapLane.analyzeClip) {
          items.push({ label: 'Map tempo of this clip…', run: () => HX.tempoMapLane.analyzeClip(row.t, c) });
        }
        items.push({ label: 'Normalize…', run: () => HX.normalizeClip && HX.normalizeClip(c.id) });
        if (HX.batchd && HX.batchd.canReverse()) {
          items.push({ label: 'Reverse Clip', run: () => HX.batchd.reverseRegion(row.t, c) });
        }
        if (HX.batchd && HX.batchd.canSlip()) {
          items.push({ label: 'Slip Audio…', run: async () => {
            const ans = typeof HX.promptDialog === 'function'
              ? await HX.promptDialog({ title: 'Slip Audio Inside Clip', label: 'Slip audio inside ' + c.name + ' by beats (positive = later, negative = earlier):', value: '0.25', confirmLabel: 'Slip' })
              : (typeof prompt === 'function' ? prompt('Slip audio inside ' + c.name + ' by beats (positive = later, negative = earlier):', '0.25') : null);
            if (ans == null) return;
            const beats = Number(ans);
            if (!isFinite(beats) || beats === 0) return;
            HX.batchd.slipRegion(row.t, c, HX.batchd.slipDelta(beats));
          } });
        }
        if (HX.tuneAlign && HX.tuneAlign.menuItems) HX.tuneAlign.menuItems(row.t, c).slice(1).forEach((si) => items.push(si));
        if (HX.sliceMidi && HX.sliceMidi.menuItems) {
          HX.sliceMidi.menuItems(row.t, c).forEach((si) => items.push(si));
        }
      }
      if (multi && HX.stemBatch) HX.stemBatch.menuItems(found).forEach((si) => items.push(si));
      const clipRng = activeRangeForMenu(c, clickBeat);
      items.push({ sep: true });
      items.push({ label: clipRng.source === 'selection' ? 'Create & Name Song Section from Selection…' : 'Create & Name Song Section from Clip…', run: () => openRangeSectionModal(clipRng.start, clipRng.end, 'section') });
      items.push({ label: clipRng.source === 'selection' ? 'Add Selection to Session Scene…' : 'Add Clip Range to Session Scene…', run: () => openRangeSectionModal(clipRng.start, clipRng.end, 'scene') });
      HX.openContextMenu(x, y, items, c.name + ' actions');
    }

    function activeRangeForMenu(fallbackClip, fallbackBeat) {
      const ts = S.ui && S.ui.timeSel && S.ui.timeSel.end > S.ui.timeSel.start + 1e-6 ? S.ui.timeSel : null;
      if (ts) return { start: ts.start, end: ts.end, source: 'selection' };
      const lp = S.session && S.session.loop && (S.session.loop.on || S.session.loop.enabled) && S.session.loop.end > S.session.loop.start + 1e-6 ? S.session.loop : null;
      if (lp) return { start: lp.start, end: lp.end, source: 'loop' };
      if (fallbackClip) return { start: fallbackClip.start, end: fallbackClip.start + Math.max(1, fallbackClip.len || 4), source: 'clip' };
      const at = Math.max(0, snap(fallbackBeat || 0));
      return { start: at, end: at + 16, source: 'cursor' };
    }

    function openRangeSectionModal(startBeat, endBeat, mode) {
      const p1 = HX.barOf(startBeat), p2 = HX.barOf(endBeat);
      const b1 = Math.floor(p1);
      const b2 = Math.max(b1, Math.ceil(p2 - 1));
      const bars = Math.max(1, Math.round(p2 - p1));
      const isScene = mode === 'scene';

      let ov = document.getElementById('hxRangeSecOverlay');
      if (!ov) {
        ov = h('div.overlay#hxRangeSecOverlay', { hidden: true });
        document.body.appendChild(ov);
      }
      const onEsc = (e) => {
        if (e.key === 'Escape' && !ov.hidden) { e.preventDefault(); closeModal(); }
      };
      const closeModal = () => {
        document.removeEventListener('keydown', onEsc);
        ov.hidden = true;
        ov.replaceChildren();
      };
      document.addEventListener('keydown', onEsc);
      const nameInp = h('input#hxRangeSecName', {
        type: 'text',
        value: isScene ? ('Scene · Bar ' + b1) : ('Section · Bar ' + b1),
        placeholder: 'e.g. Pre-Chorus, Chorus, Post-Chorus, Verse 1, Bridge',
        'aria-label': 'Section or Scene Name',
        style: 'width:100%;padding:7px 10px;border-radius:7px;border:1px solid var(--line2,#374357);background:var(--bg0,#0f1217);color:var(--tx0,#f2f5fa);font-size:13px;font-weight:600;',
      });
      const alsoChk = h('input#hxRangeSecAlso', { type: 'checkbox', checked: true });
      const chips = ['Intro', 'Verse', 'Pre-Chorus', 'Chorus', 'Post-Chorus', 'Drop', 'Bridge', 'Breakdown', 'Outro'].map((lbl) =>
        h('button.btn.sm', {
          type: 'button',
          onclick: () => { nameInp.value = lbl; nameInp.focus(); nameInp.select(); },
        }, lbl)
      );
      const submit = () => {
        const nm = (nameInp.value || '').trim() || ('Bar ' + b1);
        const doBoth = !!alsoChk.checked;
        if (isScene || doBoth) {
          if (typeof HX.createSceneFromRange === 'function') Promise.resolve(HX.createSceneFromRange(startBeat, endBeat, nm)).catch(() => {});
        }
        if (!isScene || doBoth) {
          if (HX.arrangeSections && typeof HX.arrangeSections.createSectionFromRange === 'function') {
            HX.arrangeSections.createSectionFromRange(startBeat, endBeat, nm);
          }
        }
        closeModal();
      };
      nameInp.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter') { ev.preventDefault(); submit(); }
        if (ev.key === 'Escape') { ev.preventDefault(); closeModal(); }
      });

      const dlg = h('div.export-dlg#hxRangeSecDlg', {
        role: 'dialog',
        'aria-modal': 'true',
        'aria-label': isScene ? 'Add Range to Session Scene' : 'Create and Name Song Section',
        style: 'max-width:440px;',
      },
        h('h3', null, isScene ? 'Add Range to Session Scene' : 'Create & Name Song Section',
          h('small', null, 'Bar ' + b1 + ' – ' + b2 + ' · ' + bars + ' bar' + (bars === 1 ? '' : 's'))),
        h('div', { style: 'display:flex;flex-direction:column;gap:10px;margin:10px 0;' },
          nameInp,
          h('div', { style: 'display:flex;flex-wrap:wrap;gap:5px;' }, ...chips),
          h('label', { style: 'display:flex;align-items:center;gap:7px;font-size:12px;color:var(--tx1,#d2dae6);cursor:pointer;' },
            alsoChk,
            h('span', null, isScene ? 'Also create a named Song Section marker' : 'Also add overlapping clips to a new Session Scene'),
          ),
        ),
        h('div.exp-actions', null,
          h('button.btn.ghost#hxRangeSecCancel', { type: 'button', onclick: closeModal }, 'Cancel'),
          h('button.btn.pri#hxRangeSecConfirm', { type: 'button', onclick: submit }, isScene ? 'Add to Scene' : 'Create Section'),
        ),
      );
      ov.onclick = (ev) => { if (ev.target === ov) closeModal(); };
      ov.replaceChildren(dlg);
      ov.hidden = false;
      setTimeout(() => { nameInp.focus(); nameInp.select(); }, 20);
    }

    function openEmptyLaneMenu(x, y, row, beat) {
      if (!HX.openContextMenu) return;
      const at = Math.max(0, snap(beat));
      const t = row.t;
      const rng = activeRangeForMenu(null, at);
      const hasClipboard = !!(S.clipboard && (S.clipboard.clip || (S.clipboard.clips && S.clipboard.clips.length) || (S.clipboard.slots && S.clipboard.slots.length)));
      const items = [
        { header: t.name + ' · ' + HX.bbtStr(at) },
        HX.askAIForSelection && {
          label: rng.source === 'selection' ? '✦ Ask AI about Selected Section…' : ('✦ Ask AI about ' + t.name + ' / Section…'),
          run: () => HX.askAIForSelection({ kind: 'section', startBeat: rng.start, endBeat: rng.end, track: rng.source === 'selection' ? null : t }),
        },
        { sep: true },
        { label: rng.source === 'selection' ? 'Create & Name Song Section from Selection…' : 'Create & Name Song Section Here…', run: () => openRangeSectionModal(rng.start, rng.end, 'section') },
        { label: rng.source === 'selection' ? 'Add Selection to Session Scene…' : 'Add Range to Session Scene…', run: () => openRangeSectionModal(rng.start, rng.end, 'scene') },
        { sep: true },
        hasClipboard && !t.isReturn && !t.isMaster && { label: 'Paste Here', kbd: '⌘V', run: () => HX.pasteClip && HX.pasteClip(t.id, at) },
        t.kind === 'midi' && !t.isReturn && !t.isMaster && {
          label: 'Insert Empty MIDI Clip', kbd: '⇧⌘M',
          run: () => HX.insertEmptyMidiClip && HX.insertEmptyMidiClip({ trackId: t.id, start: at, len: snapBeats() > 1 ? snapBeats() * 4 : 0 }),
        },
        t.kind === 'audio' && !t.isReturn && !t.isMaster && { label: 'Import Audio Here…', run: () => openImport && openImport() },
        { sep: true },
        { label: 'Set Playhead Here', run: () => HX.locate(at) },
        HX.locators && HX.locators.add && { label: 'Add Locator Here', run: () => HX.locators.add(at) },
        { label: 'Select All Clips', kbd: '⌘A', run: () => {
          const allIds = [];
          (S.session.tracks || []).forEach((tr) => (tr.clips || []).forEach((cl) => allIds.push(cl.id)));
          if (HX.setSelectedClips) HX.setSelectedClips(allIds);
          A.dirty = true;
          HX.toast('Selected ' + allIds.length + ' clips');
        } },
        { sep: true },
        { label: 'Insert Audio Track', kbd: '⌘T', run: () => HX.addTrack && HX.addTrack('audio') },
        { label: 'Insert MIDI Track', kbd: '⇧⌘T', run: () => HX.addTrack && HX.addTrack('midi') },
        { label: 'Insert Return / Bus', kbd: '⌥⌘T', run: () => HX.addTrack && HX.addTrack('bus') },
        { sep: true },
        { label: 'Grid & Snap Options…', run: () => openGridMenu(x, y) },
      ];
      HX.openContextMenu(x, y, items, t.name + ' lane actions');
    }

    lanesWrap.addEventListener('contextmenu', (e) => {
      const rect = lanesWrap.getBoundingClientRect();
      const hit = hitAt(e.clientX - rect.left, e.clientY - rect.top);
      if (!hit || !hit.row || !hit.row.t) return;
      e.preventDefault();
      if (hit.row.tempoMapLane) return HX.tempoMapLane.contextMenu && HX.tempoMapLane.contextMenu(e.clientX, e.clientY, hit.beat);
      if (hit.row.chordLane) return HX.chordTrack.contextMenu(e.clientX, e.clientY, hit.beat);
      if (hit.row.lyricsLane) return HX.lyrics.open();
      if (hit.c) {
        if (!HX.isClipSelected || !HX.isClipSelected(hit.c.id)) HX.select(hit.row.t.id, hit.c.id);
        openClipMenu(e.clientX, e.clientY, hit.row, hit.c, hit.beat);
      } else {
        openEmptyLaneMenu(e.clientX, e.clientY, hit.row, hit.beat);
      }
    });
    const CURSOR = { move: 'grab', select: 'text', trimL: 'w-resize', trimR: 'e-resize', fadeIn: 'col-resize', fadeOut: 'col-resize', fadeInCurve: 'ns-resize', fadeOutCurve: 'ns-resize', gain: 'ns-resize', xfade: 'ew-resize' };
    const INFO = {
      move: 'drag title bar to move (to another track too) · double-click to open Clip Editor · ⌘-drag = no snap · ⌘E split · ⌘D duplicate',
      select: 'drag across waveform to select part of clip · double-click to open Clip Editor · drag title bar to move',
      trimL: 'drag to trim the start', trimR: 'drag to trim the end',
      fadeIn: 'drag the fade-in handle · double-click to reset to 0 ms', fadeOut: 'drag the fade-out handle · double-click to reset to 0 ms',
      fadeInCurve: 'drag up or down to bend the fade-in curve · double-click to reset to Linear', fadeOutCurve: 'drag up or down to bend the fade-out curve · double-click to reset to Linear',
      gain: 'drag the clip gain line up or down (shift = fine)',
    };
    lanesWrap.addEventListener('mousemove', (e) => {
      if (e.buttons) return;
      const rect = lanesWrap.getBoundingClientRect();
      const hit = hitAt(e.clientX - rect.left, e.clientY - rect.top);
      const c = hit && hit.c;
      const hv = c ? c.id : null;
      const hz = c ? hit.zone : null;
      if (A.hover !== hv || A.hoverZone !== hz) { A.hover = hv; A.hoverZone = hz; A.dirty = true; }
      lanesWrap.style.cursor = c ? CURSOR[hit.zone] : '';
      HX.info(hit && hit.zone === 'xfade' ? HX.xfade.info(hit) : hit && hit.row.tempoMapLane ? HX.tempoMapLane.info(hit) : hit && (hit.row.autoLane || hit.row.tempoLane) ? HX.auto.info(hit) : hit && hit.row.chordLane ? HX.chordTrack.info(hit) : hit && hit.row.lyricsLane ? HX.lyrics.info(hit) : hit && hit.row.lane ? HX.takes.info(hit) : c ? c.name + ' · ' + hit.row.t.name + ' · bar ' + (Math.floor(c.start / 4) + 1) + ', ' + (c.len / 4).toFixed(2) + ' bars · ' + INFO[hit.zone] : 'Click to place the playhead · pinch, ⌘-scroll, or Shift-scroll to zoom at pointer · ⌥-scroll: track height · drop audio files here to import');
    });
    lanesWrap.addEventListener('mouseleave', () => { if (A.hover || A.hoverZone) { A.hover = null; A.hoverZone = null; A.dirty = true; } });
    bindDrop();
  }
  /* wheel and pinch over the lanes, the ruler and the headers (js/trackview.js says what a turn means): pinch or
     ⌘ / ctrl + wheel zooms in time at the pointer, ⌥ + wheel makes every track taller or shorter, shift or a sideways
     turn moves in time */
  function bindZoom(el, noTime) {
    const ax = (e) => { const r = lanesWrap.getBoundingClientRect(); return HX.clamp(e.clientX - r.left, 0, r.width); };
    const nudgeHeightsAtPointer = (dir, e) => {
      const hasBody = !!(body && body.getBoundingClientRect);
      let anchorTrackId = null, anchorFrac = 0.5, anchorScreenY = 0;
      let fallbackRelY = 0, fallbackPtrY = 0;
      if (hasBody) {
        const br = body.getBoundingClientRect();
        const ptrY = HX.clamp(e.clientY - br.top, 0, br.height);
        fallbackPtrY = ptrY;
        fallbackRelY = (body.scrollTop + ptrY) / Math.max(1, body.scrollHeight);
        const curRows = rows();
        /* 1) If a clip or track is selected, keep that selected track/clip anchored in view */
        const selClip = S.ui && S.ui.clipId && HX.findClip ? HX.findClip(S.ui.clipId) : null;
        const selTid = (selClip && selClip.track && selClip.track.id) || (S.ui && S.ui.trackId) || null;
        const selRow = selTid ? curRows.find((r) => r.t && r.t.id === selTid && !r.lane && !r.autoLane && !r.tempoLane) : null;
        if (selRow) {
          anchorTrackId = selRow.t.id;
          anchorFrac = 0.5;
          const midY = selRow.y + selRow.hgt * 0.5 - body.scrollTop;
          /* If selected track is already in view, lock its exact screen Y; otherwise center it in view */
          anchorScreenY = (midY >= 0 && midY <= br.height) ? midY : (br.height * 0.5);
        } else {
          /* 2) Nothing selected: expand outward from the exact row/position under the mouse pointer */
          const contentY = body.scrollTop + ptrY;
          const hitRow = curRows.find((r) => contentY >= r.y && contentY < r.y + r.hgt);
          if (hitRow && hitRow.t) {
            anchorTrackId = hitRow.t.id;
            anchorFrac = hitRow.hgt > 0 ? HX.clamp((contentY - hitRow.y) / hitRow.hgt, 0, 1) : 0.5;
            anchorScreenY = ptrY;
          }
        }
      }
      if (!TV.nudgeAll(dir, 6)) return;
      syncHeights();
      if (hasBody && body.scrollHeight > 0) {
        const maxScroll = Math.max(0, body.scrollHeight - body.clientHeight);
        let nextScroll = null;
        if (anchorTrackId) {
          const newRow = rows().find((r) => r.t && r.t.id === anchorTrackId && !r.lane && !r.autoLane && !r.tempoLane);
          if (newRow) nextScroll = (newRow.y + newRow.hgt * anchorFrac) - anchorScreenY;
        }
        if (nextScroll == null) nextScroll = fallbackRelY * body.scrollHeight - fallbackPtrY;
        body.scrollTop = HX.clamp(nextScroll, 0, maxScroll);
      }
      clearTimeout(hSave);
      hSave = setTimeout(TV.save, 300);
    };
    let hAcc = 0, hSave = 0;
    el.addEventListener('wheel', (e) => {
      if (e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey) {
        e.preventDefault();
        e.stopPropagation();
        const raw = (Math.abs(e.deltaY) >= Math.abs(e.deltaX) ? e.deltaY : e.deltaX) * (e.deltaMode === 1 ? 16 : 1);
        if (Math.abs(raw) > 0.01) {
          hAcc += Math.abs(raw);
          if (hAcc < 24) return;
          hAcc = 0;
          nudgeHeightsAtPointer(raw < 0 ? 1 : -1, e);
        }
        return;
      }
      const a = TV.wheel(e);
      if (!a || (noTime && a.kind !== 'height')) return;
      e.preventDefault();
      if (a.kind === 'zoom') zoomBy(a.factor, ax(e));
      else if (a.kind === 'scroll') { S.ui.scrollX += a.dx / S.ui.zoom; clampScroll(); A.pauseFollow(); A.dirty = true; HX.peaks.hold(); }
      else {                                              /* a trackpad sends many small turns: one step every 40 px of them */
        hAcc += Math.abs(e.deltaY || e.deltaX || 0) * (e.deltaMode === 1 ? 16 : 1);
        if (hAcc < 40) return;
        hAcc = 0;
        nudgeHeightsAtPointer(a.dir, e);
      }
    }, { passive: false });
    if (noTime) return;
    let last = 1;                                         /* Safari and the app's own window: a pinch is a gesture */
    el.addEventListener('gesturestart', (e) => { e.preventDefault(); last = e.scale || 1; });
    el.addEventListener('gesturechange', (e) => { e.preventDefault(); const f = TV.pinch(last, e.scale); last = e.scale || 1; if (f !== 1) zoomBy(f, ax(e)); });
    el.addEventListener('gestureend', (e) => e.preventDefault());
  }
  /* what is under the pointer: the lane, the clip (the topmost, as drawn last) and which part of it */
  function hitAt(x, y) {
    const row = rows().find((r) => y >= r.y && y < r.y + r.hgt);
    if (!row) return null;
    const beat = B(x);
    if (row.lane || row.autoLane || row.tempoLane || row.tempoMapLane || row.chordLane) return { row, beat };
    if (row.t && row.t.isGroup && row.group && row.group.folded) {
      const members = getGroupMembers(row);
      const hits = [];
      for (let i = 0; i < members.length; i++) {
        const m = members[i];
        const mc = (m.clips || []).find((cl) => cl && beat >= cl.start && beat < cl.start + cl.len);
        if (mc) hits.push({ track: m, clip: mc });
      }
      if (hits.length) {
        const head = (row.hgt - 2) > 28 ? 12 : 0;
        const by = row.y + 1 + head, bh = Math.max(2, row.hgt - 2 - head);
        const subCount = Math.min(hits.length, Math.max(1, Math.floor(bh / 4)));
        const idx = HX.clamp(Math.floor(((y - by) / bh) * subCount), 0, hits.length - 1);
        const picked = hits[idx] || hits[0];
        return { row, beat, foldedGroup: row.group, foldedGroupTrack: picked.track, foldedGroupClip: picked.clip };
      }
      return { row, beat };
    }
    if (HX.xfade) { const xf = HX.xfade.hitAt(row, x, y, { X, B }); if (xf) return xf; }
    const c = [...(row.t.clips || [])].reverse().find((c) => beat >= c.start && beat < c.start + c.len);
    if (!c) return { row, beat };
    const z = S.ui.zoom, x0 = X(c.start), x1 = X(c.start + c.len), y0 = row.y + 1, hh = row.hgt - 2;
    const head = hh > 34 ? 18 : (hh > 22 ? 14 : 0), by = y0 + head, bh = hh - head;
    let zone = (head > 0 && y >= by) ? 'select' : 'move';
    const audio = c.kind === 'audio', wide = x1 - x0 > 16;
    /* the outermost 2 px of each edge always trim, over the whole height (the fade handle sits just inside it) */
    const fadeHit = (wide && (x - x0 <= 2 || x1 - x <= 2)) ? null : A.fades.hitTest(c, x, y, { x0, x1, by, bh, zoom: z });
    if (fadeHit) zone = fadeHit;
    else if (wide && x - x0 <= 5) zone = 'trimL';
    else if (wide && x1 - x <= 5) zone = 'trimR';
    else if (audio && y > by && Math.abs(y - gainLineY(c.gainDb || 0, by, bh)) <= 3) zone = 'gain';
    return { row, c, zone, beat, by, bh };
  }
  const canHold = (t, c) => !t.isReturn && !t.isMaster && (c.kind === 'midi' ? t.kind === 'midi' : t.kind === 'audio');

  let dupSeq = 0, consSeq = 0;
  function splitAtSelectionOrPlayhead() {
    const ts = S.ui && S.ui.timeSel;
    if (ts && ts.end > ts.start + 1e-6) {
      const tracks = (S.session && S.session.tracks ? S.session.tracks : []).filter((t) => {
        if (!t || t.isMaster || t.isReturn) return false;
        if (Array.isArray(ts.trackIds) && ts.trackIds.length) return ts.trackIds.includes(t.id);
        return true;
      });
      const cuts = [ts.start, ts.end];
      let did = false;
      for (const cut of cuts) {
        const ops = [];
        for (const t of tracks) {
          const cl = (t.clips || []).find((x) => cut > x.start + 1e-6 && cut < x.start + x.len - 1e-6);
          if (cl) ops.push({ trackId: t.id, param: 'regionSplit', key: cl.id, before: Object.assign({}, cl), after: cut });
        }
        if (ops.length) {
          HX.commit('Split at ' + HX.bbtStr(cut), ops);
          did = true;
        }
      }
      if (!did) HX.toast('Selection edges are not inside a clip to split');
      return did;
    }
    const hasInsert = S.ui && typeof S.ui.insertBeat === 'number';
    const at = hasInsert ? S.ui.insertBeat : HX.snapBeat(HX.pos());
    let f = S.ui.clipId && HX.findClip(S.ui.clipId);
    if (!f || at <= f.clip.start + 1e-6 || at >= f.clip.start + f.clip.len - 1e-6) {
      const tr = S.ui.trackId && HX.track(S.ui.trackId);
      const hitClip = tr && (tr.clips || []).find((x) => at > x.start + 1e-6 && at < x.start + x.len - 1e-6);
      if (hitClip) f = { track: tr, clip: hitClip };
    }
    if (!f) { HX.toast('Select a clip to split'); return false; }
    const c = f.clip;
    if (at <= c.start + 1e-6 || at >= c.start + c.len - 1e-6) {
      HX.toast('Click inside ' + c.name + ' where you want to split it, then press ⌘E');
      return false;
    }
    const splitOps = [{ trackId: f.track.id, param: 'regionSplit', key: c.id, before: Object.assign({}, c), after: at }];
    const linked = LT.groupTracks(f.track.id);
    for (const lt of linked) {
      if (lt.id === f.track.id) continue;
      const lc = (lt.clips || []).find((x) => at > x.start + 1e-6 && at < x.start + x.len - 1e-6);
      if (lc) splitOps.push({ trackId: lt.id, param: 'regionSplit', key: lc.id, before: Object.assign({}, lc), after: at });
    }
    HX.commit(splitOps.length > 1 ? ('Split ' + splitOps.length + ' linked clips at ' + HX.bbtStr(at)) : ('Split ' + c.name + ' at ' + HX.bbtStr(at)), splitOps);
    return true;
  }
  HX.duplicateClip = function (clipId) {
    if (!clipId && S.ui && S.ui.timeSel && S.ui.timeSel.end > S.ui.timeSel.start + 1e-6 && HX.duplicateTimeSelection) {
      return HX.duplicateTimeSelection();
    }
    const ids = clipId ? [clipId] : (HX.selectedClipIds ? HX.selectedClipIds() : (S.ui.clipId ? [S.ui.clipId] : []));
    const found = ids.map((id) => HX.findClip(id)).filter(Boolean);
    if (!found.length) { HX.toast('Select a clip to duplicate'); return false; }
    if (found.length === 1) {
      const c = found[0].clip, t = found[0].track;
      const newId = c.id + '.dup' + (++dupSeq);
      const start = c.start + c.len;
      const res = HX.commit('Duplicate ' + c.name, [{
        trackId: t.id,
        param: 'regionDuplicate',
        key: c.id,
        before: null,
        after: { id: newId, start, len: c.len, clip: Object.assign({}, c) },
      }]);
      warnMasterFade(start, c.len);
      return res;
    }
    const minStart = Math.min(...found.map((f) => f.clip.start));
    const maxEnd = Math.max(...found.map((f) => f.clip.start + f.clip.len));
    const shift = Math.max(0.25, maxEnd - minStart);
    const newIds = [];
    const ops = found.map((f) => {
      const c = f.clip, newId = c.id + '.dup' + (++dupSeq);
      newIds.push(newId);
      return {
        trackId: f.track.id,
        param: 'regionDuplicate',
        key: c.id,
        before: null,
        after: { id: newId, start: c.start + shift, len: c.len, clip: Object.assign({}, c) },
      };
    });
    const res = HX.commit('Duplicate ' + found.length + ' clips', ops);
    if (HX.setSelectedClips && newIds.length) HX.setSelectedClips(newIds);
    const dupMin = Math.min(...ops.map((o) => o.after.start));
    const dupMax = Math.max(...ops.map((o) => o.after.start + o.after.len));
    warnMasterFade(dupMin, Math.max(0, dupMax - dupMin));
    return res;
  };
  HX.consolidateClip = function (clipId) {
    const ts = !clipId && S.ui && S.ui.timeSel && S.ui.timeSel.end > S.ui.timeSel.start + 1e-6 ? S.ui.timeSel : null;
    const f = HX.findClip(clipId || S.ui.clipId);
    let t = (ts && ts.trackIds && ts.trackIds[0] && HX.track(ts.trackIds[0])) || (f ? f.track : HX.track(S.ui.trackId));
    let start, end, anchorId, label;
    if (ts && t) {
      start = ts.start;
      end = ts.end;
      anchorId = null;
      label = t.name;
    } else if (f) {
      start = f.clip.start;
      end = f.clip.start + f.clip.len;
      anchorId = f.clip.id;
      label = f.clip.name;
    } else if (t && S.session && S.session.loop && S.session.loop.on && S.session.loop.end > S.session.loop.start) {
      start = S.session.loop.start;
      end = S.session.loop.end;
      anchorId = null;
      label = t.name;
    } else {
      HX.toast('Select a clip to consolidate');
      return false;
    }
    const affected = (t.clips || []).filter((c) => c.start < end - 1e-6 && c.start + c.len > start + 1e-6);
    if (!affected.length) { HX.toast('No clips in range to consolidate'); return false; }
    const newId = (anchorId || t.id) + '.cons' + (++consSeq);
    const name = label.replace(/\s*\(consolidated\)$/i, '') + ' (consolidated)';
    return HX.commit('Consolidate ' + label, [{
      trackId: t.id,
      param: 'regionConsolidate',
      key: anchorId || affected[0].id,
      before: { clips: affected.map((c) => Object.assign({}, c)), clipId: S.ui.clipId },
      after: { id: newId, start, end, name, kind: t.kind === 'midi' ? 'midi' : 'audio', mode: 'render' },
    }]);
  };

  function nudgeSelectedClip(dir, fine) {
    const f = S.ui.clipId && HX.findClip(S.ui.clipId);
    if (!f) return false;
    const c = f.clip;
    /* a grid of whole bars steps by the bar it is in (3 beats in 3/4, 3.5 in 7/8), not always by 4 beats */
    const gridStep = snapBeats();
    const step = fine ? 0.05 : (S.ui.snap ? (gridStep >= 4 - 1e-9 ? (gridStep / 4) * barLenAt(dir < 0 ? Math.max(0, c.start - 1e-6) : c.start) : gridStep) : 1 / 16);
    /* several clips selected: they all move, by the same amount (only the last one clicked used to move, which pulled
       the group apart), and the earliest stops at the start of the song with the others stopping with it */
    const selIds = HX.selectedClipIds ? HX.selectedClipIds() : [c.id];
    const group = selIds.length > 1 && selIds.indexOf(c.id) >= 0 ? selIds.map((id) => HX.findClip(id)).filter(Boolean) : [];
    if (group.length > 1) {
      const minStart = Math.min(...group.map((g) => g.clip.start));
      const delta = Math.max(-minStart, dir * step);
      if (Math.abs(delta) <= 1e-9) return true;
      const moves = group.map((g) => ({ g, before: g.clip.start, after: Math.max(0, Math.round((g.clip.start + delta) * 1e6) / 1e6) }));
      HX.commit('Nudge ' + moves.length + ' clips' + (dir < 0 ? ' left' : ' right'), moves.map((m) => (
        { trackId: m.g.track.id, param: 'regionMove', key: m.g.clip.id, before: { trackId: m.g.track.id, start: m.before }, after: { trackId: m.g.track.id, start: m.after } }
      )));
      moves.forEach((m) => emitClipMoved({
        clipId: m.g.clip.id, trackId: m.g.track.id, fromTrackId: m.g.track.id,
        start: m.after, beforeStart: m.before, deltaBeats: m.after - m.before,
        len: m.g.clip.len || 0, isCopy: false,
      }));
      if (dir > 0) {
        const lo = Math.min(...moves.map((m) => m.after)), hi = Math.max(...moves.map((m) => m.after + (m.g.clip.len || 0)));
        warnMasterFade(lo, Math.max(0, hi - lo));
      }
      return true;
    }
    const nextStart = Math.max(0, Math.round((c.start + dir * step) * 1e6) / 1e6);
    if (Math.abs(nextStart - c.start) <= 1e-9) return true;
    const prevStart = c.start;
    HX.commit('Nudge ' + c.name + (dir < 0 ? ' left' : ' right'), [
      { trackId: f.track.id, param: 'regionMove', key: c.id, before: { trackId: f.track.id, start: prevStart }, after: { trackId: f.track.id, start: nextStart } },
    ]);
    emitClipMoved({
      clipId: c.id, trackId: f.track.id, fromTrackId: f.track.id,
      start: nextStart, beforeStart: prevStart, deltaBeats: nextStart - prevStart,
      len: c.len || 0, isCopy: false,
    });
    if (dir > 0) warnMasterFade(nextStart, c.len);
    return true;
  }
  A.nudgeSelectedClip = nudgeSelectedClip;
  HX.nudgeClip = nudgeSelectedClip;

  HX.opHandlers.midiClipInsert = HX.opHandlers.midiClipInsert || {
    undo: 'add midi region',   // the engine's own name of the step; with notes a second one, see op.engineSteps
    get: (op) => {
      const t = HX.track && HX.track(op.trackId);
      const found = t && Array.isArray(t.clips) ? t.clips.find((c) => c && c.id === op.key) : null;
      return found ? JSON.parse(JSON.stringify(found)) : null;
    },
    apply(op, v) {
      const t = HX.track && HX.track(op.trackId);
      if (!t) return;
      if (!Array.isArray(t.clips)) t.clips = [];
      const ix = t.clips.findIndex((c) => c && c.id === op.key);
      if (v) {
        const clone = JSON.parse(JSON.stringify(v));
        if (ix >= 0) t.clips[ix] = clone;
        else t.clips.push(clone);
        HX.select && HX.select(t.id, clone.id);
      } else if (ix >= 0) {
        t.clips.splice(ix, 1);
      }
      A.dirty = true;
      HX.emit && HX.emit('regions');
    },
    send: async (op, v) => {
      if (!HX.mcp || !HX.mcp.connected) {
        HX.log && HX.log('mock', (v ? 'midi_region_add_samples ' : 'region_remove ') + JSON.stringify({ trackId: op.trackId, key: op.key }));
        return null;
      }
      if (v && (!HX.mcp.has || HX.mcp.has('midi_region_add_samples'))) {
        const sr = (S.session && Number(S.session.sampleRate)) || 48000;
        const bpm = (S.session && Number(S.session.tempo)) || 120;
        const spb = (60 / bpm) * sr;
        const startSample = Math.max(0, Math.round((Number(v.start) || 0) * spb));
        const endSample = Math.max(startSample + 256, Math.round(((Number(v.start) || 0) + (Number(v.len) || 4)) * spb));
        const res = await HX.mcp.call('midi_region_add_samples', {
          trackId: String(op.trackId),
          name: String(v.name || 'MIDI Clip'),
          startSample,
          endSample,
        });
        op.engineSteps = ['add midi region'];
        const newId = res && ((res.created && res.created.regionId) || (res.region && (res.region.regionId || res.region.id)) || res.regionId || res.id);   // the real engine answers {created:{regionId}}
        if (newId) {
          const t = HX.track && HX.track(op.trackId);
          const local = t && Array.isArray(t.clips) && t.clips.find((c) => c && c.id === op.key);
          if (local) {
            local.id = String(newId);
            local.real = true;
            op.key = String(newId);
            if (op.after) op.after.id = String(newId);
            HX.select && HX.select(t.id, local.id);
          }
          if (Array.isArray(v.notes) && v.notes.length && (!HX.mcp.has || HX.mcp.has('midi_note_import_json_into_region'))) {
            const importJson = (notes) => (HX.pianoRoll && HX.pianoRoll.notesToImportJson ? HX.pianoRoll.notesToImportJson(notes.map((n) => ({
              t: n.t || 0, len: n.len || 0.5, pitch: n.pitch != null ? n.pitch : (n.p != null ? n.p : 60), vel: n.vel != null ? n.vel : (n.v != null ? n.v : 100), channel: n.channel,
            }))) : { ticks_per_quarter: 480, time_signature: '4/4', channel_base: 'one', midi_events: notes.map((n) => ({
              bar: Math.floor((n.t || 0) / 4) + 1, b: 1 + ((n.t || 0) % 4), n: n.pitch != null ? n.pitch : (n.p != null ? n.p : 60), v: n.vel != null ? n.vel : (n.v != null ? n.v : 100), l: n.len || 0.5, channel: n.channel || 1 })) });
            await HX.mcp.call('midi_note_import_json_into_region', {
              regionId: String(newId),
              midi: importJson(v.notes),   // the engine's format is midi.midi_events (bar / b / n / v / l), not midi.notes
            }).then(() => op.engineSteps.push('import midi json')).catch(() => {});
          }
          HX.liveEngine && HX.liveEngine.refreshRegions && HX.liveEngine.refreshRegions();
        }
        return res;
      }
      if (!v && (!HX.mcp.has || HX.mcp.has('region_remove'))) {
        return HX.mcp.call('region_remove', { region_id: String(op.key) }).catch(() => null);
      }
      return null;
    },
  };

  HX.opHandlers.trackDuplicate = HX.opHandlers.trackDuplicate || {
    undo: 'duplicate track',
    get: (op) => {
      const list = S.session && S.session.tracks;
      const found = Array.isArray(list) ? list.find((tr) => tr && tr.id === op.key) : null;
      return found ? JSON.parse(JSON.stringify(found)) : null;
    },
    apply(op, v) {
      if (!S.session || !Array.isArray(S.session.tracks)) return;
      const ix = S.session.tracks.findIndex((tr) => tr && tr.id === op.key);
      if (v) {
        const clone = JSON.parse(JSON.stringify(v));
        if (ix >= 0) S.session.tracks[ix] = clone;
        else {
          const srcIx = S.session.tracks.findIndex((tr) => tr && tr.id === op.trackId);
          S.session.tracks.splice(srcIx >= 0 ? srcIx + 1 : S.session.tracks.length, 0, clone);
        }
        HX.select && HX.select(clone.id);
      } else if (ix >= 0) {
        S.session.tracks.splice(ix, 1);
      }
      HX.emit && HX.emit('session-light');
      renderHeaders();
      A.dirty = true;
    },
    send: async (op, v) => {
      if (!HX.mcp || !HX.mcp.connected) {
        HX.log && HX.log('mock', (v ? 'tracks_add ' : 'track_remove ') + JSON.stringify({ key: op.key }));
        return null;
      }
      if (v && (!HX.mcp.has || HX.mcp.has('tracks_add'))) {
        const kind = v.kind === 'midi' ? 'midi' : 'audio';
        const res = await HX.mcp.call('tracks_add', { type: kind, count: 1 });
        const created = res && ((Array.isArray(res.tracks) && res.tracks[0]) || res.track || res);
        const newId = created && (created.trackId || created.id);
        if (newId) {
          const local = S.session && Array.isArray(S.session.tracks) && S.session.tracks.find((tr) => tr && tr.id === op.key);
          if (local) {
            local.id = String(newId);
            local.real = true;
            op.key = String(newId);
            if (op.after) op.after.id = String(newId);
          }
          if (v.name && (!HX.mcp.has || HX.mcp.has('track_rename'))) {
            await HX.mcp.call('track_rename', { id: String(newId), newName: String(v.name) }).catch(() => {});
          }
          if (typeof v.faderDb === 'number' && (!HX.mcp.has || HX.mcp.has('track_set_gain'))) {
            await HX.mcp.call('track_set_gain', { trackId: String(newId), db: v.faderDb }).catch(() => {});
          }
          if (typeof v.pan === 'number' && (!HX.mcp.has || HX.mcp.has('track_set_pan'))) {
            await HX.mcp.call('track_set_pan', { id: String(newId), position: v.pan }).catch(() => {});
          }
          HX.liveEngine && HX.liveEngine.refresh && HX.liveEngine.refresh();
        }
        return res;
      }
      if (!v && (!HX.mcp.has || HX.mcp.has('track_remove'))) {
        return HX.mcp.call('track_remove', { track_id: String(op.key), confirm: true }).catch(() => null);
      }
      return null;
    },
  };

  /* A copy of a track as the engine has it: clips, volume, pan, colour, sends, and the plug-ins with their settings and files.
     One Undo takes it away. Gives back what a plug-in may keep beyond that (a sampler's zones): no tool reads those. */
  async function duplicateInEngine(t, name) {
    const call = (tool, args) => HX.mcp.call(tool, args);
    const src = await call('track_get_info', { id: String(t.id) });
    const made = await call('tracks_add', { type: t.kind === 'midi' ? 'midi' : 'audio', count: 1, name, insert: 'after', relativeToId: String(t.id) });
    const id = String(made.created.routes[0].id);
    if (src.fader && Number.isFinite(src.fader.db)) await call('track_set_fader_db', { id, db: src.fader.db });
    if (src.pan && Number.isFinite(src.pan.position)) await call('track_set_pan', { id, position: src.pan.position });
    if (/^#[0-9a-f]{6}$/i.test(String(t.color || ''))) await call('track_set_color', { track_id: id, color: t.color }).catch(() => {});
    const own = [];
    const known = (src.plugins || []).length ? (await call('plugin_list_available', {})).plugins || [] : [];
    for (const p of src.plugins || []) {
      const d = await call('plugin_get_description', { id: String(t.id), pluginIndex: p.index });
      const k = known.find((x) => x.uniqueId === (d.plugin || {}).uniqueId) || known.find((x) => x.name === p.name);
      if (!k) { own.push(p.displayName || p.name); continue; }
      const add = await call('plugin_add_by_plugin_id', { id, pluginId: k.pluginId || k.type + ':' + k.uniqueId });
      const at = { id, pluginIndex: add.pluginIndex };
      for (const q of d.parameters || []) {
        if (q.isInput !== false && !q.isOutput && Number.isFinite(q.currentValue) && q.currentValue !== q.default) await call('plugin_set_parameter_by_index_value', Object.assign({ parameterIndex: q.index, value: q.currentValue }, at));
      }
      const got = await call('plugin_get_files', { id: String(t.id), pluginIndex: p.index }).catch(() => null);
      for (const f of (got && (got.files || got.properties)) || []) {
        const path = f.path || f.value, property = f.property || f.uri || f.propertyUri;
        if (path && property) await call('plugin_set_file', Object.assign({ property, path }, at)).catch(() => {});
      }
      if (/sampler|simpler|drum rack|sound ?font|fluid/i.test(p.name || '')) own.push(p.displayName || p.name);
      if (p.postFader) await call('plugin_set_position', Object.assign({ postFader: true }, at)).catch(() => {});
      if (p.enabled === false) await call('plugin_set_enabled', Object.assign({ enabled: false }, at));
    }
    for (const s of src.sends || []) {
      if (s.targetId != null) await call('track_add_send', Object.assign({ id, targetId: String(s.targetId) }, Number.isFinite(s.db) ? { db: s.db } : {}, typeof s.postFader === 'boolean' ? { postFader: s.postFader } : {})).catch(() => {});
    }
    for (const r of (await call('track_get_regions', { id: String(t.id) })).regions || []) {
      await call('region_copy_to_sample', { regionId: String(r.regionId), sample: r.startSample, trackId: id });
    }
    return { id, own };
  }

  HX.duplicateTrack = function (trackId) {
    if (!S.session) return false;
    const t = HX.track && HX.track(trackId || S.ui.trackId);
    if (!t || t.isMaster || t.isReturn) {
      HX.toast('Select an audio or MIDI track to duplicate');
      return false;
    }
    if (HX.mcp && HX.mcp.connected && HX.engineJob) {
      if (HX.editBlocked && HX.editBlocked()) { HX.toast(HX.editBlocked(), 3600); return false; }
      const name = t.name + ' (Copy)';
      return HX.engineJob.around('Duplicate ' + t.name, () => duplicateInEngine(t, name)).then((r) => {
        HX.select(r.id);
        HX.toast('Duplicated ' + t.name + (r.own.length ? '. Check ' + r.own.join(', ') + ' in the copy: its knobs were copied, the sounds loaded into it may not be.' : ''), r.own.length ? 6000 : undefined);
        return true;
      }, (e) => { HX.toast('Could not duplicate ' + t.name + ': ' + (e && e.message ? e.message : e), 4200); return false; });
    }
    const copy = JSON.parse(JSON.stringify(t));
    copy.id = 't_' + Date.now().toString(36) + '_' + (++dupSeq);
    copy.name = t.name + ' (Copy)';
    copy.real = false;
    (copy.clips || []).forEach((c, idx) => { c.id = copy.id + '_c' + idx; c.real = false; });
    if (typeof HX.commit === 'function') {
      HX.commit('Duplicate ' + t.name, [{ trackId: t.id, param: 'trackDuplicate', key: copy.id, before: null, after: copy }]);
    } else {
      const ix = S.session.tracks.indexOf(t);
      S.session.tracks.splice(ix >= 0 ? ix + 1 : S.session.tracks.length, 0, copy);
      HX.select(copy.id);
      HX.emit('session-light');
      renderHeaders();
    }
    HX.toast('Duplicated ' + t.name);
    return true;
  };

  HX.insertEmptyMidiClip = function (opts) {
    const o = opts && typeof opts === 'object' ? opts : {};
    const t = HX.track && HX.track(o.trackId || S.ui.trackId);
    if (!t || t.isMaster || t.isReturn || t.kind !== 'midi') {
      HX.toast('Select a MIDI track first to insert an empty MIDI clip (⇧⌘M)');
      return false;
    }
    const ts = S.ui && S.ui.timeSel && S.ui.timeSel.end > S.ui.timeSel.start + 1e-6 ? S.ui.timeSel : null;
    const rawStart = typeof o.start === 'number' ? o.start : (ts ? ts.start : (S.ui && typeof S.ui.insertBeat === 'number' ? S.ui.insertBeat : HX.pos()));
    const start = Math.max(0, snap(rawStart));
    /* `beats` counts beats of the music (what a clip's notes count), `len` lies on the view's axis. Neither: one bar, as long as
       the bar at that place is, also after a change of tempo or time signature. */
    const G = HX.grid, music = o.beats > 0 ? o.beats : (G ? G.barLength(G.barOf(start)) : 4);
    const len = typeof o.len === 'number' && o.len > 0
      ? o.len
      : (ts && !(o.beats > 0) ? Math.max(0.25, ts.end - ts.start) : (G ? HX.noteToView(start, music) : music));
    const clip = {
      id: 'midi.' + t.id + '.' + Date.now().toString(36) + '.' + (++dupSeq),
      name: o.name || (t.name + ' MIDI'),
      kind: 'midi',
      start,
      len,
      offs: 0,
      notes: Array.isArray(o.notes) ? JSON.parse(JSON.stringify(o.notes)) : [],
      muted: false,
      color: o.color || t.color,
    };
    if (typeof HX.commit === 'function') {
      HX.commit('Insert MIDI clip', [{ trackId: t.id, param: 'midiClipInsert', key: clip.id, before: null, after: clip }]);
    } else {
      if (!Array.isArray(t.clips)) t.clips = [];
      t.clips.push(clip);
      HX.select(t.id, clip.id);
    }
    S.ui.bottom = 'clip';
    HX.emit('bottom');
    A.dirty = true;
    HX.toast('Inserted ' + len.toFixed(1).replace(/\.0$/, '') + '-beat MIDI clip on ' + t.name);
    warnMasterFade(start, len);
    return true;
  };
  /* Rename Clip: the engine's region keeps the name (saved with the session, one undo step); an engine without
     region/rename is told so instead of the name changing only on this page */
  HX.renameClip = function (clipId, name) {
    const f = HX.findClip && HX.findClip(clipId || S.ui.clipId);
    if (!f) { HX.toast('Select a clip to rename'); return false; }
    const c = f.clip;
    const applyRename = (next) => {
      if (!next || !next.trim() || next.trim() === c.name) return false;
      if (HX.mcp.connected && c.real && !HX.mcp.has('region/rename')) { HX.toast('This engine can’t rename clips (it needs region/rename): update the DAW engine', 4200); return false; }
      HX.commit('Rename ' + c.name + ' to ' + next.trim(), [{ trackId: f.track.id, param: 'regionRename', key: c.id, before: c.name, after: next.trim() }]);
      return true;
    };
    if (name != null) return applyRename(String(name));
    if (typeof HX.promptDialog === 'function') {
      HX.promptDialog({ title: 'Rename Clip', label: 'Clip name:', value: c.name, confirmLabel: 'Rename' }).then((ans) => { if (ans != null) applyRename(ans); });
      return true;
    }
    const next = typeof prompt === 'function' ? prompt('Rename clip:', c.name) : null;
    return applyRename(next);
  };
  /* Crop Clip: with a time selection over the clip, trim the clip to it (the same region trim as dragging its
     edges: start and length only, same name, no new file, one undo step). Audio with no selection has nothing to crop to. */
  HX.opHandlers.midiNotes = HX.opHandlers.midiNotes || {
    undo: 'edit midi notes',
    get: (op) => {
      const f = HX.findClip && HX.findClip(op.key);
      return f && f.clip ? { notes: (f.clip.notes || []).map((n) => Object.assign({}, n)), edits: [] } : null;
    },
    apply(op, v) {
      const f = HX.findClip && HX.findClip(op.key);
      if (!f || !f.clip || !v) return;
      f.clip.notes = (v.notes || []).map((n) => Object.assign({}, n));
      if (v.offs !== undefined) f.clip.offs = v.offs;
      A.dirty = true;
      HX.emit && HX.emit('midiNotes', f.clip.id);
    },
    call: (op, v) => (v && v.edits && v.edits.length ? { tool: 'midi_note_edit', args: { regionId: op.key, edits: v.edits } } : null),
    send: async (op, v) => {
      const d = HX.opHandlers.midiNotes.call(op, v);
      if (!d) return null;
      if (!HX.mcp || !HX.mcp.connected) { HX.log && HX.log('mock', d.tool + ' ' + JSON.stringify(d.args)); return null; }
      return HX.mcp.call(d.tool, d.args);
    },
  };
  HX.cropClip = function (clipId) {
    const f = HX.findClip && HX.findClip(clipId || S.ui.clipId);
    if (!f) { HX.toast('Select a clip to crop'); return false; }
    const c = f.clip;
    const ts = S.ui && S.ui.timeSel && S.ui.timeSel.end > S.ui.timeSel.start + 1e-6 ? S.ui.timeSel : null;
    let commitLabel = null, commitOps = null, afterMsg = '';
    if (ts && (!ts.trackIds || !ts.trackIds.length || ts.trackIds.indexOf(f.track.id) >= 0)) {
      const ns = Math.max(c.start, ts.start), ne = Math.min(c.start + c.len, ts.end);
      if (ne - ns < 1 / 16) { HX.toast('The selection does not cover this clip'); return false; }
      if (Math.abs(ns - c.start) < 1e-6 && Math.abs(ne - (c.start + c.len)) < 1e-6) { HX.toast(c.name + ' is already that length'); return false; }
      commitLabel = 'Crop ' + c.name;
      commitOps = [{ trackId: f.track.id, param: 'regionTrim', key: c.id, before: { start: c.start, len: c.len }, after: { start: ns, len: ne - ns } }];
    } else if (c.kind !== 'midi') {
      HX.toast('Select a time range on the clip, then Crop Clip trims it to that range');
      return false;
    } else if (Array.isArray(c.notes)) {
      const before = c.notes.map((n) => Object.assign({}, n));
      const kept = [];
      const edits = [];
      let anyMovedOrTrimmed = false;
      for (const n of before) {
        if (n.t + n.len <= 0 || n.t >= c.len) {
          if (n.noteId != null && n.noteId !== '') edits.push({ noteId: String(n.noteId), delete: true });
          anyMovedOrTrimmed = true;
          continue;
        }
        const nt = Math.max(0, n.t);
        const nlen = Math.max(0.0625, Math.min(c.len, n.t + n.len) - nt);
        kept.push(Object.assign({}, n, { t: nt, len: nlen }));
        if (Math.abs(nt - n.t) > 1e-6 || Math.abs(nlen - n.len) > 1e-6) {
          anyMovedOrTrimmed = true;
          if (n.noteId != null && n.noteId !== '') {
            const ed = { noteId: String(n.noteId) };
            if (Math.abs(nt - n.t) > 1e-6) ed.startBeats = nt;
            if (Math.abs(nlen - n.len) > 1e-6) ed.lengthBeats = nlen;
            edits.push(ed);
          }
        }
      }
      if (!anyMovedOrTrimmed) {
        HX.toast(c.name + ' is already cropped to its bounds');
        return false;
      }
      commitLabel = 'Crop ' + c.name;
      commitOps = [{ trackId: f.track.id, param: 'midiNotes', key: c.id, before: { notes: before, edits: [], offs: c.offs || 0 }, after: { notes: kept, edits, offs: 0 } }];
      afterMsg = 'Cropped MIDI clip ' + c.name + ' (' + kept.length + ' notes kept, ' + Math.max(0, before.length - kept.length) + ' trimmed)';
    } else {
      return false;
    }
    const res = HX.commit(commitLabel, commitOps);
    if (afterMsg) { c.offs = 0; A.dirty = true; HX.emit('select'); HX.toast(afterMsg); }
    return res;
  };
  HX.quantizeSelectedClip = function () {
    const f = S.ui.clipId && HX.findClip && HX.findClip(S.ui.clipId);
    if (!f || !f.clip || f.clip.kind !== 'midi' || !Array.isArray(f.clip.notes) || !f.clip.notes.length) {
      HX.toast('Select a MIDI clip with notes to quantize (⌘U)');
      return false;
    }
    const grid = Math.max(1 / 16, snapBeats());
    const before = f.clip.notes.map((n) => Object.assign({}, n));
    const after = before.map((n) => Object.assign({}, n));
    const edits = [];
    let moved = 0;
    after.forEach((n) => {
      const q = Math.max(0, Math.round(n.t / grid) * grid);
      if (Math.abs(q - n.t) > 1e-4) {
        n.t = q;
        moved++;
        if (n.noteId != null && n.noteId !== '') {
          edits.push({ noteId: String(n.noteId), startBeats: q });
        }
      }
    });
    if (!moved) {
      HX.toast(f.clip.name + ' is already quantized');
      return true;
    }
    if (typeof HX.commit === 'function') {
      HX.commit('Quantize ' + f.clip.name, [{
        trackId: f.track.id,
        param: 'midiNotes',
        key: f.clip.id,
        before: { notes: before, edits: [] },
        after: { notes: after, edits },
      }]);
    } else {
      f.clip.notes = after;
    }
    A.dirty = true;
    HX.emit('select');
    HX.toast('Quantized ' + moved + ' note' + (moved === 1 ? '' : 's') + ' in ' + f.clip.name);
    return true;
  };

  /* ── clip keys (Live's): ⌘C/⌘X/⌘V copy/cut/paste, ⌘E split, ⌘D duplicate, ⌘J consolidate, ⇧⌘M insert MIDI, ⌘U quantize, ←/→ nudge, 0 mute, Delete/Backspace remove ── */
  const typingNow = () => { const el = document.activeElement; return !!el && (/INPUT|TEXTAREA|SELECT/.test(el.tagName) || el.isContentEditable); };
  const hasTextSel = () => { try { const sel = window.getSelection && window.getSelection(); return !!(sel && !sel.isCollapsed && String(sel).length > 0); } catch (e) { return false; } };
  let _lastClipEditMs = 0;
  function runClipEditAction(action) {
    if (typingNow() || HX.modalOpen() || (HX.noEngineScreen && HX.noEngineScreen())) return false;
    if (action === 'undo') {
      if (typeof HX.undo === 'function') { HX.undo(); return true; }
      return false;
    }
    if (action === 'redo') {
      if (typeof HX.redo === 'function') { HX.redo(); return true; }
      return false;
    }
    const inClipView = S.ui.view === 'arrange' || S.ui.view === 'session';
    if (!inClipView) return false;
    if (action === 'selectAll') {
      if (S.ui.view !== 'arrange' || hasTextSel()) return false;
      const allIds = [];
      ((S.session && S.session.tracks) || []).forEach((tr) => ((tr && tr.clips) || []).forEach((cl) => { if (cl) allIds.push(cl.id); }));
      if (!allIds.length) { HX.toast('No clips to select'); return true; }     // an empty session: nothing to select, nothing thrown
      if (HX.setSelectedClips) HX.setSelectedClips(allIds);
      A.dirty = true;
      HX.toast('Selected ' + allIds.length + (allIds.length === 1 ? ' clip' : ' clips'));
      return true;
    }
    if (action === 'copy') {
      if (hasTextSel()) return false;
      _lastClipEditMs = Date.now();
      if (S.ui.view === 'session') {
        if (HX.copySessionSlots) { Promise.resolve(HX.copySessionSlots()).catch(() => {}); return true; }
      } else if (HX.copyClip) {
        HX.copyClip();
        return true;
      }
      return false;
    }
    if (action === 'cut') {
      if (hasTextSel()) return false;
      _lastClipEditMs = Date.now();
      if (S.ui.view === 'session') {
        if (HX.cutSessionSlots) { Promise.resolve(HX.cutSessionSlots()).catch(() => {}); return true; }
      } else if (HX.cutClip) {
        HX.cutClip();
        return true;
      }
      return false;
    }
    if (action === 'paste') {
      _lastClipEditMs = Date.now();
      if (S.ui.view === 'session') {
        if (HX.pasteToSession) { Promise.resolve(HX.pasteToSession()).catch(() => {}); return true; }
      } else if (HX.pasteClip) {
        HX.pasteClip();
        return true;
      }
      return false;
    }
    return false;
  }
  HX.menuEdit = runClipEditAction;
  /* Native clipboard event fallback (for browsers / macOS WKWebView Edit menu when keydown is intercepted) */
  ['copy', 'cut', 'paste'].forEach((evName) => {
    document.addEventListener(evName, (e) => {
      if (Date.now() - _lastClipEditMs < 80) return;
      if (typingNow() || HX.modalOpen() || (evName !== 'paste' && hasTextSel())) return;
      const inClipView = S.ui.view === 'arrange' || S.ui.view === 'session';
      if (!inClipView) return;
      if (runClipEditAction(evName)) {
        e.preventDefault();
        if (evName !== 'paste' && e.clipboardData && typeof e.clipboardData.setData === 'function') {
          try { e.clipboardData.setData('text/plain', 'hypnomix-clip'); } catch (_) {}
        }
      }
    });
  });
  document.addEventListener('keydown', (e) => {
    const inClipView = S.ui.view === 'arrange' || S.ui.view === 'session';
    if (!inClipView || typingNow() || HX.modalOpen() || e.defaultPrevented || (HX.noEngineScreen && HX.noEngineScreen())) return;
    const f = S.ui.clipId && HX.findClip(S.ui.clipId);
    const mod = e.metaKey || e.ctrlKey;
    if (S.ui.view === 'arrange' && mod && !e.shiftKey && e.altKey && (e.code === 'KeyM' || e.key.toLowerCase() === 'm')) {
      e.preventDefault();
      HX.toggleArrangeMixer && HX.toggleArrangeMixer();
      return;
    }
    if (S.ui.view === 'arrange' && mod && e.shiftKey && !e.altKey && e.key.toLowerCase() === 'm') {
      e.preventDefault();
      HX.insertEmptyMidiClip();
      return;
    }
    if (S.ui.view === 'arrange' && mod && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'u') {
      e.preventDefault();
      HX.quantizeSelectedClip();
      return;
    }
    if (S.ui.view === 'arrange' && !mod && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'z') {
      e.preventDefault();
      if (e.stopImmediatePropagation) e.stopImmediatePropagation();
      HX.zoomToSelection();
      return;
    }
    if (S.ui.view === 'arrange' && !mod && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'x' && !(HX.matchAction && HX.matchAction(e, 'switchView'))) {
      e.preventDefault();
      HX.zoomRestore();
      return;
    }
    if (S.ui.view === 'arrange' && !mod && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'r' && f && f.clip && f.clip.kind === 'audio' && !(HX.matchAction && (HX.matchAction(e, 'record') || HX.matchAction(e, 'loop')))) {
      e.preventDefault();
      if (e.stopImmediatePropagation) e.stopImmediatePropagation();
      HX.reverseClip && HX.reverseClip(f.clip.id);
      return;
    }
    if (mod && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'a') {
      if (runClipEditAction('selectAll')) e.preventDefault();
    } else if (mod && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'l') {
      if (S.ui.view !== 'arrange') return;
      e.preventDefault();
      if (HX.loopSelectedClips) HX.loopSelectedClips();
    } else if (mod && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'c') {
      if (runClipEditAction('copy')) e.preventDefault();
    } else if (mod && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'x') {
      if (runClipEditAction('cut')) e.preventDefault();
    } else if (mod && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'v') {
      if (runClipEditAction('paste')) e.preventDefault();
    } else if (S.ui.view === 'arrange' && (HX.matchAction ? HX.matchAction(e, 'split') : (mod && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'e'))) {
      e.preventDefault();
      splitAtSelectionOrPlayhead();
    } else if (S.ui.view === 'arrange' && mod && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'd') {
      e.preventDefault();
      HX.duplicateClip();
    } else if (S.ui.view === 'arrange' && mod && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'j') {
      e.preventDefault();
      HX.consolidateClip();
    } else if (S.ui.view === 'arrange' && mod && e.altKey && (e.code === 'KeyF' || e.key.toLowerCase() === 'f')) {
      e.preventDefault();
      const near = (p) => { const r = lanesWrap.getBoundingClientRect(); return { x: r.left + HX.clamp(X(p.center), 0, r.width), y: r.top + 24 }; };
      if (HX.xfade) { if (e.shiftKey) HX.xfade.pickShape(near); else HX.xfade.shortcut(); }
    } else if (S.ui.view === 'arrange' && !mod && !e.shiftKey && f && (e.key === 'ArrowLeft' || e.key === 'ArrowRight')) {
      e.preventDefault();
      e.stopImmediatePropagation();
      nudgeSelectedClip(e.key === 'ArrowLeft' ? -1 : 1, e.altKey);
    } else if ((f || (S.ui.timeSel && S.ui.timeSel.end > S.ui.timeSel.start + 1e-6)) && (HX.matchAction ? HX.matchAction(e, 'deleteClip') : (!mod && (e.key === 'Delete' || e.key === 'Backspace')))) {
      e.preventDefault();
      if (S.ui.timeSel && S.ui.timeSel.end > S.ui.timeSel.start + 1e-6 && HX.deleteTimeSelection && HX.deleteTimeSelection()) return;
      if (!f) return;
      const selIds = HX.selectedClipIds ? HX.selectedClipIds() : [f.clip.id];
      const found = selIds.map((id) => HX.findClip(id)).filter(Boolean);
      const expanded = found.slice();
      const seenDel = new Set(expanded.map((x) => x.clip.id));
      found.forEach((x) => {
        LT.linkedClipsFor(x.track.id, x.clip).forEach((sib) => {
          if (!seenDel.has(sib.clip.id)) { seenDel.add(sib.clip.id); expanded.push(sib); }
        });
      });
      const ops = expanded.map((x) => ({ trackId: x.track.id, param: 'regionRemove', key: x.clip.id, before: { clip: Object.assign({}, x.clip), index: x.track.clips.indexOf(x.clip) }, after: null }));
      HX.commit(expanded.length > 1 ? ('Delete ' + expanded.length + ' clips') : ('Delete ' + f.clip.name), ops);
      if (HX.setSelectedClips) HX.setSelectedClips([]);
    } else if (S.ui.view === 'arrange' && !mod && e.altKey && !e.shiftKey) {
      if (e.code === 'Digit1' || e.key === '1') { e.preventDefault(); stepGrid(1); }
      else if (e.code === 'Digit2' || e.key === '2') { e.preventDefault(); stepGrid(-1); }
      else if (e.code === 'Digit3' || e.key === '3') { e.preventDefault(); toggleTriplet(); }
      else if (e.code === 'Digit4' || e.key === '4') { e.preventDefault(); toggleSnap(); }
    } else if (!mod && f && e.key === '0') {
      e.preventDefault();
      const selIds = HX.selectedClipIds ? HX.selectedClipIds() : [f.clip.id];
      const found = selIds.map((id) => HX.findClip(id)).filter(Boolean);
      const expanded = found.slice();
      const seenMute = new Set(expanded.map((x) => x.clip.id));
      found.forEach((x) => {
        LT.linkedClipsFor(x.track.id, x.clip).forEach((sib) => {
          if (!seenMute.has(sib.clip.id)) { seenMute.add(sib.clip.id); expanded.push(sib); }
        });
      });
      const nextMute = !found.every((x) => !!x.clip.muted);
      const ops = expanded.map((x) => ({ trackId: x.track.id, param: 'regionMute', key: x.clip.id, before: !!x.clip.muted, after: nextMute }));
      HX.commit((nextMute ? 'Mute ' : 'Unmute ') + (expanded.length > 1 ? expanded.length + ' clips' : f.clip.name), ops);
    } else if (e.key === 'Escape' && (S.ui.timeSel || (S.ui.clipSel && S.ui.clipSel.length > 1))) {
      S.ui.timeSel = null;
      if (HX.setSelectedClips) HX.setSelectedClips(S.ui.clipId ? [S.ui.clipId] : []);
      A.dirty = true;
    }
  });

  /* ── import: drop files from the Finder, Browser, or Chat cards onto Arrange lanes ── */
  const EMPTY_HINT_IDLE = 'No tracks yet: Add track, or drop audio files here';
  const EMPTY_HINT_DROP = 'Drop audio files here to create tracks at bar 1';
  function bindDrop() {
    const mark = h('div.hx-drop-mark', { style: { position: 'absolute', left: 0, right: 0, pointerEvents: 'none', display: 'none', background: 'var(--acc-2)', borderTop: '1px solid var(--acc)', borderBottom: '1px solid var(--acc)' } });
    const line = h('div.hx-drop-line', { style: { position: 'absolute', top: 0, bottom: 0, width: '1px', pointerEvents: 'none', display: 'none', background: 'var(--acc)' } });
    const insertLine = h('div.hx-drop-insert-below', { style: { position: 'absolute', left: 0, right: 0, height: '2px', pointerEvents: 'none', display: 'none', background: 'var(--acc)', zIndex: 5 } });
    const ghost = h('div.hx-drop-ghost', { style: { position: 'absolute', pointerEvents: 'none', display: 'none', border: '1px dashed var(--acc)', background: 'rgba(212, 162, 78, 0.18)', borderRadius: '4px', padding: '2px 6px', fontSize: '11px', color: 'var(--tx0)', overflow: 'hidden', whiteSpace: 'nowrap', textOverflow: 'ellipsis', zIndex: 4 } });
    lanesWrap.append(mark, line, insertLine, ghost);
    const isEmptySession = () => !(S.session && Array.isArray(S.session.tracks) && S.session.tracks.length > 0);
    const files = (e) => {
      if (!e || !e.dataTransfer) return false;
      const types = Array.from(e.dataTransfer.types || []);
      if (types.includes('Files')) return true;
      return !!(e.dataTransfer.files && e.dataTransfer.files.length > 0);
    };
    const browserAudio = (e) => {
      if (HX._dragBrowserAudio) return true;
      return !!(e && e.dataTransfer && Array.from(e.dataTransfer.types || []).includes('application/x-hypnomix-audio'));
    };
    /* only what the drag itself carries says so: HX._dragChatCard can be left over from a card that was redrawn mid-drag */
    const chatCardAudio = (e) => {
      return !!(e && e.dataTransfer && Array.from(e.dataTransfer.types || []).includes('application/x-hypnomix-chat-card'));
    };
    const dragMeta = (e) => {
      if (chatCardAudio(e)) {
        const c = (HX.chatCards && HX.chatCards.readDragPayload && HX.chatCards.readDragPayload(e && e.dataTransfer)) || HX._dragChatCard;
        if (c) return { kind: 'chat', name: c.name || 'Chat audio', seconds: Number(c.seconds || 0) || 0, count: 1 };
      }
      if (browserAudio(e)) {
        let b = HX._dragBrowserAudio || null;
        if (!b && e && e.dataTransfer && e.dataTransfer.getData) {
          try { b = JSON.parse(e.dataTransfer.getData('application/x-hypnomix-audio') || 'null'); } catch (_) {}
        }
        if (b) return { kind: 'browser', name: b.name || 'Sound', seconds: Number(b.seconds || 0) || 0, count: 1 };
      }
      const nFiles = (e && e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length)
        || (e && e.dataTransfer && e.dataTransfer.items && e.dataTransfer.items.length) || 1;
      return { kind: 'files', name: '', seconds: 0, count: nFiles };
    };
    const isPluginDrag = (e) => {
      if (HX._dragPlugin) return true;
      const types = Array.from((e && e.dataTransfer && e.dataTransfer.types) || []);
      return types.includes('application/x-hypnomix-plugin') || types.includes('application/x-hx-plugin');
    };
    const readDraggedPlugin = (e) => {
      if (HX._dragPlugin) return HX._dragPlugin;
      try {
        const dt = e && e.dataTransfer;
        const raw = dt && (dt.getData('application/x-hypnomix-plugin') || dt.getData('application/x-hx-plugin'));
        return raw ? JSON.parse(raw) : null;
      } catch (err) { return null; }
    };
    const pluginRow = (e) => {
      const rect = lanesWrap && lanesWrap.getBoundingClientRect ? lanesWrap.getBoundingClientRect() : { left: 0, top: 0, width: 0 };
      const y = (Number.isFinite(e.clientY) ? e.clientY : rect.top) - rect.top;
      const row = ((typeof rows === 'function' ? rows() : []) || []).find((r) => y >= r.y && y < r.y + r.hgt);
      return row && !row.lane && !row.autoLane && !row.tempoLane && !row.tempoMapLane && row.t ? row : null;
    };
    const target = (e, meta) => {
      const rect = lanesWrap && lanesWrap.getBoundingClientRect ? lanesWrap.getBoundingClientRect() : { left: 0, top: 0, width: 0 };
      const cx = Number.isFinite(e.clientX) ? e.clientX : rect.left;
      const cy = Number.isFinite(e.clientY) ? e.clientY : rect.top;
      const x = cx - rect.left, y = cy - rect.top;
      const empty = isEmptySession();
      const allRows = (typeof rows === 'function' ? rows() : []) || [];
      const row = empty ? null : allRows.find((r) => y >= r.y && y < r.y + r.hgt);
      const hoverTrack = row && !row.lane && !row.autoLane && !row.tempoLane && !row.tempoMapLane && !row.chordLane && !row.lyricsLane
        && row.t && !row.t.isReturn && !row.t.isMaster ? row.t : null;
      if (empty) return { t: null, hoverTrack: null, insertBelowTrack: null, coveringClip: null, row: null, x: 0, beat: 0, empty: true, ghostBeats: 0 };
      const w = (lanesWrap && lanesWrap.clientWidth) || rect.width || 0;
      const rawBeat = (w > 0 && x > w) ? (typeof HX.pos === 'function' ? HX.pos() : 0) : Math.max(0, snap(B(Math.max(0, x))));
      const beat = Number.isFinite(rawBeat) ? rawBeat : 0;
      const ghostBeats = meta && meta.seconds > 0 && typeof HX.secToBeats === 'function' ? HX.secToBeats(meta.seconds) : (meta && meta.seconds > 0 ? meta.seconds * ((S.session && S.session.tempo) || 120) / 60 : 0);
      const shiftNewBelow = !!(e && e.shiftKey && hoverTrack);
      const altSeparate = !!(e && e.altKey);
      const isNonAudioTrack = !!(hoverTrack && hoverTrack.kind !== 'audio');
      const insertBelowTrack = (isNonAudioTrack || shiftNewBelow) ? hoverTrack : null;
      const t = (hoverTrack && hoverTrack.kind === 'audio' && !shiftNewBelow && !altSeparate) ? hoverTrack : null;
      let coveringClip = null;
      if (t && Array.isArray(t.clips) && t.clips.length) {
        const spanEnd = beat + Math.max(0.25, ghostBeats || 0.25);
        coveringClip = t.clips.find((c) => c && (c.start + (c.len || 0)) > beat + 1e-6 && c.start < spanEnd - 1e-6) || null;
      }
      return { t, hoverTrack, insertBelowTrack, coveringClip, row, x, beat, empty: false, ghostBeats, shiftNewBelow, altSeparate, isNonAudioTrack };
    };
    const hide = () => {
      mark.style.display = line.style.display = insertLine.style.display = ghost.style.display = 'none';
      if (body && body.classList) body.classList.remove('hx-drop-active');
      if (lanesWrap && lanesWrap.classList) lanesWrap.classList.remove('hx-drop-active');
      if (emptyHint && emptyHint.dataset && emptyHint.dataset.dropActive === '1') {
        emptyHint.dataset.dropActive = '';
        emptyHint.textContent = EMPTY_HINT_IDLE;
        if (emptyHint.style) emptyHint.style.color = '';
      }
    };
    const dropHintText = (tg, meta) => {
      if (tg.empty) return EMPTY_HINT_DROP;
      if (tg.isNonAudioTrack) return 'Drop to add a new audio track below ' + tg.hoverTrack.name;
      if (tg.shiftNewBelow) return 'Drop (⇧) to add a new audio track below ' + tg.hoverTrack.name;
      if (tg.altSeparate) return 'Drop (⌥) to put on separate new tracks at ' + HX.bbtStr(tg.beat);
      if (tg.t && tg.coveringClip) {
        return 'Drop onto ' + tg.t.name + ' at ' + HX.bbtStr(tg.beat) + ' · will cover part of ' + tg.coveringClip.name + ' (hold ⇧ for a new track below)';
      }
      if (tg.t) {
        return meta && meta.count > 1
          ? ('Drop ' + meta.count + ' files end to end onto ' + tg.t.name + ' at ' + HX.bbtStr(tg.beat) + ' (hold ⌥ for separate tracks)')
          : ('Drop to import onto ' + tg.t.name + ' at ' + HX.bbtStr(tg.beat));
      }
      return 'Drop to import as new tracks at ' + HX.bbtStr(tg.beat);
    };
    A._computeDropTarget = (e) => {
      const m = dragMeta(e);
      const tg = target(e, m);
      return Object.assign({}, tg, { hint: dropHintText(tg, m), meta: m });
    };
    /* the whole lane area takes drops: Finder files, Browser audio, Chat audio cards, plugins, empty space, or brand-new empty session */
    body.addEventListener('dragover', (e) => {
      if (isPluginDrag(e)) {
        const row = pluginRow(e);
        if (!row) return hide();
        e.preventDefault(); if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy';
        line.style.display = insertLine.style.display = ghost.style.display = 'none';
        mark.style.display = ''; mark.style.top = row.y + 'px'; mark.style.height = row.hgt + 'px';
        const p = HX._dragPlugin;
        HX.info('Drop to add ' + (p ? p.name : 'plug-in') + ' to ' + row.t.name);
        return;
      }
      if (!files(e) && !browserAudio(e) && !chatCardAudio(e)) return;
      e.preventDefault();
      if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy';
      const meta = dragMeta(e);
      const tg = target(e, meta);
      if (body && body.classList) body.classList.add('hx-drop-active');
      if (lanesWrap && lanesWrap.classList) lanesWrap.classList.add('hx-drop-active');
      const leftPx = Math.max(0, X(tg.beat));
      line.style.display = ''; line.style.left = leftPx + 'px';
      if (tg.insertBelowTrack && tg.row) {
        mark.style.display = 'none';
        insertLine.style.display = '';
        insertLine.style.top = (tg.row.y + tg.row.hgt - 1) + 'px';
      } else if (tg.t && tg.row) {
        insertLine.style.display = 'none';
        mark.style.display = ''; mark.style.top = tg.row.y + 'px'; mark.style.height = tg.row.hgt + 'px';
      } else {
        mark.style.display = insertLine.style.display = 'none';
      }
      if (tg.ghostBeats > 0 && tg.row && !tg.empty) {
        const gw = Math.max(12, Math.round(tg.ghostBeats * S.ui.zoom));
        ghost.style.display = '';
        ghost.style.left = leftPx + 'px';
        ghost.style.top = (tg.insertBelowTrack ? (tg.row.y + tg.row.hgt + 2) : (tg.row.y + 3)) + 'px';
        ghost.style.width = gw + 'px';
        ghost.style.height = Math.max(20, (tg.row.hgt || 48) - 6) + 'px';
        ghost.textContent = meta.name || 'Audio';
      } else {
        ghost.style.display = 'none';
      }
      const hint = dropHintText(tg, meta);
      if (tg.empty) {
        if (emptyHint) {
          if (emptyHint.dataset) emptyHint.dataset.dropActive = '1';
          emptyHint.textContent = EMPTY_HINT_DROP;
          if (emptyHint.style) emptyHint.style.color = 'var(--acc)';
        }
      }
      HX.info(hint);
    });
    body.addEventListener('dragleave', (e) => { if (!e.relatedTarget || !body.contains(e.relatedTarget)) hide(); });
    body.addEventListener('dragend', hide);
    body.addEventListener('drop', async (e) => {
      const isChatCard = chatCardAudio(e);
      const cardPayload = isChatCard ? ((HX.chatCards && HX.chatCards.readDragPayload && HX.chatCards.readDragPayload(e.dataTransfer)) || HX._dragChatCard) : null;
      if (isPluginDrag(e)) {
        e.preventDefault(); hide();
        const row = pluginRow(e), p = readDraggedPlugin(e);
        HX._dragPlugin = null; HX._dragChatCard = null;
        if (row && p && HX.insertPlugin) await HX.insertPlugin(row.t, p);
        return;
      }
      const isBrowser = !isChatCard && browserAudio(e);
      if (!files(e) && !isBrowser && !isChatCard) { HX._dragChatCard = null; return; }
      e.preventDefault(); hide();
      const meta = dragMeta(e);
      HX._dragChatCard = null;                               // whatever was dropped, that drag is over
      const tg = target(e, meta);
      const dropOpts = {
        trackId: tg.t && tg.t.id,
        beat: tg.beat,
        insertBelowTrackId: tg.insertBelowTrack ? tg.insertBelowTrack.id : null,
        forceNewTracks: !!(tg.insertBelowTrack || tg.altSeparate),
        endToEnd: !tg.altSeparate,
        coveringClipName: (tg.t && tg.coveringClip) ? tg.coveringClip.name : null,
      };
      if (!HX.mcp.connected) return HX.toast('Importing needs the engine: connect first', 3200);
      if (isChatCard) {
        if (!cardPayload || (!cardPayload.path && !cardPayload.url)) return HX.toast('That chat card has no audio file to import', 3200);
        try {
          let path = cardPayload.path || '';
          let fileMeta = [{ path, name: cardPayload.name, duration_s: cardPayload.seconds || 0 }];
          if (!path && cardPayload.url) {
            const resp = await fetch(cardPayload.url, { credentials: 'same-origin' });
            if (!resp.ok) throw new Error('could not read audio from chat card');
            const blob = await resp.blob();
            const fname = /\.[a-z0-9]{2,5}$/i.test(cardPayload.name || '') ? cardPayload.name : ((cardPayload.name || 'chat-audio').replace(/[^a-z0-9._-]+/gi, '_') + '.wav');
            const fObj = typeof File === 'function' ? new File([blob], fname, { type: blob.type || 'audio/wav' }) : Object.assign(blob, { name: fname });
            const up = await HX.uploadForImport(fObj);
            path = up.path;
            fileMeta = [up];
          }
          const r = await HX.importAudio([path], Object.assign({}, dropOpts, { fileMeta, deferFadeoutWarn: true }));
          if (!r || !r._tempoToastShown || ((r.failed || []).length && !r._failuresShown)) reportImport(r);
        } catch (err) {
          HX.toast('Import failed: ' + HX.cleanEngineError(err.message), 4200);
        }
        return;
      }
      if (isBrowser) {
        const f = HX.browserDropFile && HX.browserDropFile(e.dataTransfer);
        HX._dragBrowserAudio = null;
        if (!f) return HX.toast('That is not a sound the Browser listed', 3200);
        HX.browserPlace(f, dropOpts);
        return;
      }
      const list = Array.from((e.dataTransfer && e.dataTransfer.files) || []);
      if (!list.length) return;
      await importFiles(list, dropOpts);
    });
  }
  /* files from a drop or from the Choose files button: MIDI is turned away (the engine imports audio only), the rest is
     sent to the app and then imported from there; returns the engine's answer, or null when nothing was sent */
  function warnImportedAfterMasterFade(beforeIds) {
    let minS = Infinity, maxE = -Infinity;
    for (const trk of (HX.allTracks ? HX.allTracks() : [])) {
      if (!trk || trk.isMaster || trk.isReturn) continue;
      for (const c of (trk.clips || [])) {
        if (!beforeIds.has(c.id)) {
          minS = Math.min(minS, c.start || 0);
          maxE = Math.max(maxE, (c.start || 0) + (c.len || 0));
        }
      }
    }
    if (Number.isFinite(minS) && maxE > minS) warnMasterFade(minS, maxE - minS);
  }
  async function importFiles(list, opts) {
    const mid = list.find((f) => HX.isMidiFile(f.name));
    if (mid) { HX.toast(HX.midiRefusal(mid.name), 4200); list = list.filter((f) => !HX.isMidiFile(f.name)); if (!list.length) return null; }
    const sorted = list.slice().sort((a, b) => String(a.name || '').localeCompare(String(b.name || ''), undefined, { numeric: true, sensitivity: 'base' }));
    try {
      const paths = [];
      const fileMeta = [];
      for (const [i, f] of sorted.entries()) {
        const up = await HX.uploadForImport(f, (p) => HX.toast('Sending ' + f.name + ' to the app · ' + Math.round(p * 100) + '%' + (sorted.length > 1 ? ' (' + (i + 1) + ' of ' + sorted.length + ')' : ''), 4000));
        paths.push(up.path);
        fileMeta.push(up);
      }
      const beforeIds = new Set((HX.allTracks ? HX.allTracks() : []).flatMap((trk) => (trk.clips || []).map((c) => c.id)));
      HX.toast('Importing ' + sorted.map((f) => f.name).join(', ') + '…', 60000);
      const r = await HX.importAudio(paths, Object.assign({}, opts, { fileMeta, deferFadeoutWarn: true }));
      if (!r || !r._tempoToastShown || ((r.failed || []).length && !r._failuresShown)) reportImport(r);
      if (r && r.imported && r.imported.length) warnImportedAfterMasterFade(beforeIds);
      return r;
    } catch (err) { HX.toast('Import failed: ' + HX.cleanEngineError(err.message), 4200); HX.log('err', 'import · ' + err.message); return null; }
  }
  HX.importAudioFiles = importFiles;
  function reportImport(r) {
    const ok = (r && r.imported) || [], bad = (r && r.failed) || [];
    HX.toast(ok.length ? 'Imported ' + ok.length + ' file' + (ok.length > 1 ? 's' : '') + (bad.length ? ' · ' + bad.length + ' failed' : '') : 'Nothing imported' + (bad.length ? ': ' + HX.cleanEngineError(bad[0].error || bad[0].reason || JSON.stringify(bad[0])) : ''), 4200);
  }
  let importPop = null;
  function openImport() {
    if (importPop) { importPop.remove(); importPop = null; return; }
    const btn = HX.$('#importBtn'), r = btn.getBoundingClientRect();
    const sel = HX.track(S.ui.trackId);
    const onto = sel && sel.real && sel.kind === 'audio' ? sel : null;
    const ta = h('textarea', { rows: 4, spellcheck: 'false', placeholder: '/path/to/Song/Vocals.wav\n(one path a line)', style: { resize: 'vertical', background: 'var(--bg0)', border: '1px solid var(--line2)', borderRadius: 'var(--r2)', padding: '6px', color: 'var(--tx0)', font: '500 var(--fs-xs)/1.5 var(--mono)', outline: 'none' } });
    const where = h('select', { style: { background: 'var(--bg0)', color: 'var(--tx0)', border: '1px solid var(--line2)', borderRadius: 'var(--r2)', height: '24px' } },
      h('option', { value: 'new' }, 'New tracks, at the playhead'),
      onto ? h('option', { value: 'onto' }, 'Onto ' + onto.name + ', at the playhead') : h('option', { value: 'new', disabled: true }, '(select an audio track to import onto it)'));
    const err = h('p.err');
    const go = h('button.btn.imp-go', null, 'Import');
    const pick = h('input', { type: 'file', multiple: true, accept: 'audio/*,.wav,.wave,.aif,.aiff,.flac,.mp3,.m4a,.m4b,.aac,.ogg,.opus,.wma,.caf,.mp4,.webm', style: { display: 'none' } });
    const choose = h('button.btn.primary', { onclick: () => pick.click() }, 'Choose files…');
    const close = () => { if (importPop) { importPop.remove(); importPop = null; } };
    importPop = h('div.connect-pop', { style: { top: r.bottom + 6 + 'px', right: Math.max(8, innerWidth - r.right) + 'px', width: '360px' } },
      h('b', { style: { color: 'var(--tx0)' } }, 'Import audio'),
      h('p', null, 'Choose audio files, or drop them here or onto the tracks. They are copied into the song; your files stay as they are.'),
      where, err, pick, h('div.row', null, h('button.btn', { onclick: close }, 'Cancel'), choose),
      h('details', { ontoggle: (e) => { if (e.target.open) ta.focus({ preventScroll: true }); } },
        h('summary', { style: { cursor: 'pointer', color: 'var(--tx2)' } }, 'Paste file paths instead'),
        h('div', { style: { display: 'flex', flexDirection: 'column', gap: 'var(--s3)', marginTop: 'var(--s3)' } },
          ta, h('div.row', null, go))));
    document.body.append(importPop);
    choose.focus({ preventScroll: true });
    importPop.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); close(); btn.focus({ preventScroll: true }); } });
    /* the files the picker (or a drop onto this box) gives: the same upload-then-import as a drop on the lanes */
    const run = async (list) => {
      err.textContent = '';
      if (!HX.mcp.connected) { err.textContent = 'Importing needs the engine: connect first'; return; }
      go.disabled = choose.disabled = true;
      try {
        const res = await importFiles(list, { trackId: where.value === 'onto' && onto ? onto.id : null, beat: HX.pos() });
        if (res && res.imported && res.imported.length) close();
      } finally { go.disabled = choose.disabled = false; }
    };
    pick.addEventListener('change', () => { const list = Array.from(pick.files || []); pick.value = ''; if (list.length) run(list); });
    importPop.addEventListener('dragover', (e) => { if (e.dataTransfer && Array.from(e.dataTransfer.types || []).includes('Files')) { e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; } });
    importPop.addEventListener('drop', (e) => { if (!e.dataTransfer || !e.dataTransfer.files || !e.dataTransfer.files.length) return; e.preventDefault(); run(Array.from(e.dataTransfer.files)); });
    ta.addEventListener('keydown', (e) => { e.stopPropagation(); if (e.key === 'Escape') close(); if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) go.click(); });
    go.addEventListener('click', async () => {
      err.textContent = '';
      const paths = ta.value.split('\n').map((p) => p.trim().replace(/^['"]|['"]$/g, '').replace(/\\ /g, ' ')).filter(Boolean);
      if (!paths.length) { err.textContent = 'Paste at least one path'; return; }
      const rel = paths.find((p) => !/^(?:\/|[A-Za-z]:[\\/]|\\\\[^\\/]+[\\/])/.test(p));
      if (rel) { err.textContent = 'Use full paths (/, C:\\..., or \\\\server\\share\\...): ' + rel; return; }
      const mid = paths.find((p) => HX.isMidiFile(p));
      if (mid) { err.textContent = HX.midiRefusal(mid); return; }
      if (!HX.mcp.connected) { err.textContent = 'Importing needs the engine: connect first'; return; }
      go.disabled = true; go.textContent = 'Importing…';
      try {
        const beforeIds = new Set((HX.allTracks ? HX.allTracks() : []).flatMap((trk) => (trk.clips || []).map((c) => c.id)));
        const res = await HX.importAudio(paths, { trackId: where.value === 'onto' && onto ? onto.id : null, beat: HX.pos(), deferFadeoutWarn: true });
        reportImport(res);
        if (res && res.imported && res.imported.length) { warnImportedAfterMasterFade(beforeIds); close(); }
        else err.textContent = 'Nothing imported' + (res && res.failed && res.failed.length ? ': ' + HX.cleanEngineError(res.failed[0].error || res.failed[0].reason || JSON.stringify(res.failed[0])) : '');
      } catch (e) { err.textContent = HX.cleanEngineError(e.message); }
      finally { go.disabled = false; go.textContent = 'Import'; }
    });
  }
  function snapBeat(b, opts) {
    if (opts && (opts.metaKey || opts.ctrlKey || opts.altKey)) return b;
    const useSnap = opts && typeof opts.snap === 'boolean' ? opts.snap : S.ui.snap;
    if (!useSnap) return b;
    const s = opts && ('zoom' in opts || 'grid' in opts || 'triplet' in opts) ? snapBeats(opts.zoom, opts.grid, opts.triplet) : snapBeats();
    return HX.grid ? meterSnap(b, s) : Math.round(b / s) * s;      /* to the bars and beats of the tempo map */
  }
  /* Snap in the bar's own meter. The grid sizes are counted in quarter notes (1 bar = 4, 2 bars = 8 ...), which is only
     a bar in 4/4:
       · 2, 4 and 8 bars snap to every 2nd, 4th or 8th bar line (they used to snap to every bar line);
       · a step shorter than a bar is counted from the start of its bar, and the next bar line is always a place to
         snap to. Counted from the start of the song, a 1/4 grid in 7/8 (bars 3.5 quarter notes long) or a 1/2 grid in
         3/4 never landed on most bar lines, so a clip could not be put on a downbeat;
       · 1 bar stays the nearest bar line (HX.grid.snap). */
  function meterSnap(vb, step) {
    const G = HX.grid;
    try {
      if (G.get && G.music && G.view && step > 0 && isFinite(step) && isFinite(vb)) {
        const tm = G.get();
        if (tm && tm.beatToBar && tm.barToBeat) {
          const mb = Math.max(0, G.music(vb));
          const tidy = (x) => Math.round(x * 1e9) / 1e9;
          const nBars = step / 4;
          if (nBars >= 2 - 1e-9 && Math.abs(nBars - Math.round(nBars)) < 1e-9) {
            const every = Math.round(nBars);
            const bar = 1 + Math.round((tm.beatToBar(mb) - 1) / every) * every;
            return Math.max(0, tidy(G.view(tm.barToBeat(Math.max(1, bar)))));
          }
          if (step < 4 - 1e-9) {
            const bar = Math.max(1, Math.floor(tm.beatToBar(mb) + 1e-9));
            const b0 = tm.barToBeat(bar), b1 = tm.barToBeat(bar + 1);
            if (b1 > b0) {
              const lo = Math.min(b1, b0 + Math.floor((mb - b0) / step + 1e-9) * step);
              const hi = Math.min(b1, lo + step);
              return Math.max(0, tidy(G.view(mb - lo <= hi - mb ? lo : hi)));
            }
          }
        }
      }
    } catch (_) { /* a map that cannot answer: the plain snap below */ }
    return HX.grid.snap(vb, step);
  }
  /* how long the bar at a beat is, in beats of the view (4 in 4/4, 3 in 3/4 and 6/8, 3.5 in 7/8) */
  function barLenAt(vb) {
    const G = HX.grid;
    try {
      if (G && G.get && G.music && G.view) {
        const tm = G.get(), mb = Math.max(0, G.music(Math.max(0, Number(vb) || 0)));
        const bar = Math.max(1, Math.floor(tm.beatToBar(mb) + 1e-9));
        const len = G.view(tm.barToBeat(bar + 1)) - G.view(tm.barToBeat(bar));
        if (len > 0 && isFinite(len)) return len;
      }
    } catch (_) {}
    return 4;
  }
  A.barLenAt = barLenAt;
  const snap = snapBeat;
  A.snap = snapBeat;
  HX.snapBeat = snapBeat;

  function loopHit(x, y) {
    const ly = TOP_OVW + TOP_SEC;
    if (y < ly || y >= ly + 10) return null;
    const Lp = S.session && S.session.loop;
    if (!Lp || Lp.end <= Lp.start) return null;
    const lx0 = X(Lp.start), lx1 = X(Lp.end);
    if (Math.abs(x - lx0) <= 6) return 'loopL';
    if (Math.abs(x - lx1) <= 6) return 'loopR';
    if (x > lx0 + 6 && x < lx1 - 6) return 'loopBody';
    return null;
  }
  A.loopHit = loopHit;

  function bindTop() {
    /* Dragging the loop brace: the transport bar and the other views (about twenty listeners) hear about it once per
       frame, not once per pointer move; the last position is always sent when the drag ends. */
    let loopEmitRaf = 0;
    const emitLoopSoon = () => {
      if (typeof requestAnimationFrame !== 'function') { HX.emit('transport'); return; }
      if (loopEmitRaf) return;
      loopEmitRaf = requestAnimationFrame(() => { loopEmitRaf = 0; HX.emit('transport'); });
    };
    const flushLoopEmit = () => {
      if (!loopEmitRaf) return;
      if (typeof cancelAnimationFrame === 'function') cancelAnimationFrame(loopEmitRaf);
      loopEmitRaf = 0;
      HX.emit('transport');
    };
    topCv.addEventListener('contextmenu', (e) => {
      e.preventDefault();
      const rect = topCv.getBoundingClientRect();
      const loc = HX.locators && HX.locators.hitAt(e.clientX - rect.left, e.clientY - rect.top, X, TOP_OVW, TOP_SEC);
      if (loc) return HX.locators.openMenu(loc, e.clientX, e.clientY);
      openGridMenu(e.clientX, e.clientY);
    });
    topCv.addEventListener('dblclick', (e) => {
      const rect = topCv.getBoundingClientRect();
      const x = e.clientX - rect.left, y = e.clientY - rect.top;
      if (loopHit(x, y)) {
        e.preventDefault();
        e.stopPropagation();
        if (typeof HX.toggleLoop === 'function') HX.toggleLoop();
        A.dirty = true;
      }
    });
    topCv.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      const rect = topCv.getBoundingClientRect();
      const x = e.clientX - rect.left, y = e.clientY - rect.top;
      if (topCv.setPointerCapture) { try { topCv.setPointerCapture(e.pointerId); } catch (_) {} }
      if (y < TOP_OVW) {
        /* Overview Bar: horizontal drag pans AND vertical drag zooms smoothly (Ableton Live parity) */
        const L = S.session.lengthBeats, w = Math.max(1, rect.width);
        const startY = e.clientY;
        const baseZoom = S.ui.zoom;
        const anchorBeat = (x / w) * L;
        const go = (cx, cy) => {
          const dy = cy - startY;
          if (Math.abs(dy) > 3) {
            S.ui.zoom = HX.clamp(baseZoom * Math.pow(1.015, dy), TV.ZOOM_MIN, TV.ZOOM_MAX);
          }
          const targetBeat = Math.abs(dy) > 3 ? anchorBeat : (cx / w) * L;
          S.ui.scrollX = targetBeat - (w / S.ui.zoom) / 2;
          clampScroll();
          A.pauseFollow();
          A.dirty = true;
          HX.peaks && HX.peaks.hold && HX.peaks.hold();
        };
        go(x, startY);
        const mv = (ev) => go(ev.clientX - rect.left, ev.clientY);
        const endOv = () => { topCv.removeEventListener('pointermove', mv); topCv.removeEventListener('pointerup', endOv); topCv.removeEventListener('pointercancel', endOv); };
        topCv.addEventListener('pointermove', mv);
        topCv.addEventListener('pointerup', endOv);
        topCv.addEventListener('pointercancel', endOv);
        return;
      }
      if (e.shiftKey) { /* shift-drag sets the loop */
        const s0 = snap(B(x));
        const loop0 = { start: S.session.loop.start, end: S.session.loop.end, on: S.session.loop.on, len: S.session.lengthBeats };
        const mv = (ev) => {
          const s1 = snap(B(ev.clientX - rect.left));
          const ls = Math.min(s0, s1);
          /* never a loop with no length (the pointer still on the grid line it started on): one bar from there, in
             the meter of that bar */
          const barScale = barLenAt(ls) / 4;               // 1 in 4/4, 0.75 in 3/4 and 6/8, 0.875 in 7/8
          const le = Math.max(s0, s1) > ls ? Math.max(s0, s1) : ls + 4 * barScale;
          const Lp = S.session.loop;
          if (Lp.on && Lp.start === ls && Lp.end === le) return;       // the same grid step: nothing changed
          Lp.start = ls; Lp.end = le;
          if (Lp.end + 16 > S.session.lengthBeats) S.session.lengthBeats = Math.ceil((Lp.end + 16) / 4) * 4;
          Lp.on = true; A.dirty = true; emitLoopSoon();
        };
        const offLp = () => { topCv.removeEventListener('pointermove', mv); topCv.removeEventListener('pointerup', endLp); topCv.removeEventListener('pointercancel', cancelLp); };
        const endLp = () => { offLp(); flushLoopEmit(); if (S.session.loop.on) HX.setLoopRange(S.session.loop.start, S.session.loop.end, true); };
        /* a cancelled pointer: the loop is what it was before the drag, nothing is sent to the engine */
        const cancelLp = () => {
          offLp();
          const Lp = S.session.loop;
          Lp.start = loop0.start; Lp.end = loop0.end; Lp.on = loop0.on; S.session.lengthBeats = loop0.len;
          A.dirty = true; emitLoopSoon(); flushLoopEmit();
        };
        topCv.addEventListener('pointermove', mv);
        topCv.addEventListener('pointerup', endLp);
        topCv.addEventListener('pointercancel', cancelLp);
        return;
      }
      const lh = loopHit(x, y);
      if (lh) {
        /* Like Live, the brace is not held inside the song: it can go past the last clip, the timeline grows with it
           (S.session.lengthBeats) and the view scrolls while the pointer is held at either edge. */
        const Lp = S.session.loop, origStart = Lp.start, origEnd = Lp.end, grabBeat = B(x), minLen = 0.25;
        let moved = false, lastEv = null, edgeTimer = null;
        const grow = (beat) => { if (beat + 16 > S.session.lengthBeats) S.session.lengthBeats = Math.ceil((beat + 16) / 4) * 4; };
        const apply = (ev) => {
          const cur = B(ev.clientX - rect.left);
          const free = ev.metaKey || ev.ctrlKey || ev.altKey;
          const sn = (b) => (free ? b : snap(b));
          if (lh === 'loopL') {
            Lp.start = HX.clamp(sn(cur), 0, origEnd - minLen);
          } else if (lh === 'loopR') {
            Lp.end = Math.max(sn(cur), origStart + minLen);
            grow(Lp.end);
          } else {
            const len = origEnd - origStart;
            const ns = Math.max(0, sn(origStart + (cur - grabBeat)));
            Lp.start = ns; Lp.end = ns + len;
            grow(Lp.end);
          }
          moved = true; A.dirty = true; emitLoopSoon();
        };
        const edgeStep = () => {
          edgeTimer = null;
          if (!lastEv) return;
          const px = lastEv.clientX - rect.left, edge = 24;
          const dir = px > rect.width - edge ? 1 : px < edge ? -1 : 0;
          if (!dir) return;
          const step = (40 / S.ui.zoom) * dir;
          if (dir > 0) grow(B(rect.width) + step);
          S.ui.scrollX = Math.max(0, S.ui.scrollX + step); clampScroll(); A.pauseFollow && A.pauseFollow();
          apply(lastEv);
          edgeTimer = setTimeout(edgeStep, 40);
        };
        const mv = (ev) => {
          /* a few pixels of hand shake during a click is still a click (it places the playhead) */
          if (!moved && Math.abs(ev.clientX - rect.left - x) < 3) return;
          lastEv = ev;
          apply(ev);
          if (!edgeTimer) edgeStep();
        };
        const origLen = S.session.lengthBeats;
        const off = () => {
          clearTimeout(edgeTimer); edgeTimer = null; lastEv = null;
          topCv.removeEventListener('pointermove', mv);
          topCv.removeEventListener('pointerup', up);
          topCv.removeEventListener('pointercancel', cancel);
        };
        const up = () => {
          off();
          flushLoopEmit();
          if (moved && (Lp.start !== origStart || Lp.end !== origEnd)) HX.setLoopRange(Lp.start, Lp.end);
          else if (!moved) HX.locate(snap(grabBeat));
        };
        /* a cancelled pointer puts the brace back and neither sets the loop nor moves the playhead (it used to do
           one or the other, as if the button had been released) */
        const cancel = () => {
          off();
          if (moved) { Lp.start = origStart; Lp.end = origEnd; S.session.lengthBeats = origLen; A.dirty = true; emitLoopSoon(); }
          flushLoopEmit();
        };
        topCv.addEventListener('pointermove', mv);
        topCv.addEventListener('pointerup', up);
        topCv.addEventListener('pointercancel', cancel);
        return;
      }
      if (y < TOP_OVW + TOP_SEC) {
        const loc = HX.locators && HX.locators.hitAt(x, y, X, TOP_OVW, TOP_SEC);
        if (loc) return HX.locators.jumpTo(loc.id);
        const s = S.session.sections.find((s) => B(x) >= s.start && B(x) < s.start + s.len);
        if (s) return HX.locate(s.start);
      }
      HX.locate(snap(B(x)));
    });
    const LOOP_CUR = { loopL: 'w-resize', loopR: 'e-resize', loopBody: 'grab' };
    topCv.addEventListener('mousemove', (e) => {
      const rect = topCv.getBoundingClientRect();
      const x = e.clientX - rect.left, y = e.clientY - rect.top;
      const lh = loopHit(x, y);
      topCv.style.cursor = lh ? LOOP_CUR[lh] : '';
      HX.info(lh ? 'Loop brace · drag either end to resize or the middle to move' : y < TOP_OVW ? 'Overview · click or drag to move the view' : y < TOP_OVW + TOP_SEC ? 'Sections (locators) · click to jump' : 'Ruler · click to place the playhead · shift-drag to set the loop · pinch or ⌘-scroll to zoom · right-click for grid');
    });
  }

  /* Scroll the arrangement body so the Master track channel is in view (used by DJ Mode peek strip) */
  HX.scrollArrangeToMaster = function () {
    if (!body) return;
    body.scrollTop = Math.max(0, body.scrollHeight - body.clientHeight);
    A.dirty = true;
  };

  /* ── per frame (zero per-frame heap allocations & zero redundant layout reads) ── */
  const meterCtx = new WeakMap();      // keyed by the canvas: a re-built header takes its context with it
  const SILENT_METER = Object.freeze({ l: -100, r: -100, pk: -100, pkL: -100, pkR: -100, clip: false });
  const _mCv = [], _mH = [], _mData = [];
  let _cachedLanesW = 0;
  const _invLanesW = () => { _cachedLanesW = 0; };
  if (typeof window !== 'undefined' && window.addEventListener) window.addEventListener('resize', _invLanesW);
  HX.on('scale', _invLanesW);
  HX.on('view', _invLanesW);
  HX.on('emulator', _invLanesW);
  HX.on('layoutMode', _invLanesW);
  HX.onFrame((beat) => {
    if (typeof document !== 'undefined' && document.hidden) return;
    const djPeekArrange = S.ui.view === 'dj' && HX.djState && HX.djState.peek === 'arrange';
    if ((S.ui.view !== 'arrange' && !djPeekArrange) || !lanesWrap) return;
    if (A.dirty || !_cachedLanesW) _cachedLanesW = lanesWrap.clientWidth || 0;
    const w = _cachedLanesW;
    if (w <= 0) return;
    if (A.isFollowing() && HX.T.playing) {
      const next = A.pageScroll(beat, S.ui.scrollX, S.ui.zoom, w, S.session.lengthBeats);
      if (next !== S.ui.scrollX) { S.ui.scrollX = next; A.dirty = true; }
    }
    if (A.dirty) {
      A.dirty = false;
      draw();
      if (zoomSliderEl && document.activeElement !== zoomSliderEl) {
        const len = Math.max(32, (S.session && S.session.lengthBeats) || 320);
        const zMin = Math.max(0.2, Math.min(1.2, ((w - 16) / len) * 0.85));
        const z = HX.clamp(S.ui.zoom || 18, zMin, 120);
        zoomSliderEl.value = String(Math.round(Math.log(z / zMin) / Math.log(120 / zMin) * 100));
      }
      if (hScrollEl && document.activeElement !== hScrollEl) {
        const maxScroll = Math.max(0, (S.session.lengthBeats || 64) - w / Math.max(1, S.ui.zoom) + 8);
        hScrollEl.disabled = maxScroll <= 0.01;
        hScrollEl.value = maxScroll > 0.01 ? String(Math.round(HX.clamp(S.ui.scrollX / maxScroll, 0, 1) * 1000)) : '0';
      }
    }
    // Read visible header meter heights BEFORE mutating playhead styles (prevents 60fps synchronous reflow)
    let mCount = 0;
    for (const id in hdrRefs) {
      const r = hdrRefs[id], cv = r.meter;
      if (!HX.isVisible(cv)) continue;                 // scrolled out of view: nothing to draw
      const t = HX.track(id); if (!t) continue;
      const mh = r._mh || (r._mh = cv.clientHeight);
      if (mh > 0) {
        _mCv[mCount] = cv;
        _mH[mCount] = mh;
        _mData[mCount] = t.mute ? SILENT_METER : t.meter;
        mCount++;
      }
    }
    const x = X(beat);
    const vis = x >= 0 && x <= w;
    if (ph._vis !== vis) {
      ph._vis = vis;
      ph.style.visibility = phTop.style.visibility = vis ? '' : 'hidden';
    }
    const tx = 'translateX(' + x.toFixed(2) + 'px)';
    if (ph._tx !== tx) {
      ph._tx = tx;
      ph.style.transform = phTop.style.transform = tx;
    }
    if (insEl) {
      const ib = S.ui && typeof S.ui.insertBeat === 'number' ? S.ui.insertBeat : null;
      const ix = ib != null ? X(ib) : -1;
      const ivis = ib != null && ix >= 0 && ix <= w;
      if (insEl._vis !== ivis) { insEl._vis = ivis; insEl.style.visibility = ivis ? 'visible' : 'hidden'; }
      if (ivis) {
        const itx = 'translateX(' + ix.toFixed(2) + 'px)';
        if (insEl._tx !== itx) { insEl._tx = itx; insEl.style.transform = itx; }
      }
    }
    // header meters
    for (let i = 0; i < mCount; i++) {
      const cv = _mCv[i], mh = _mH[i], m = _mData[i];
      let ctx = meterCtx.get(cv);
      if (!ctx || cv._h !== mh) { ctx = HX.fitCanvas(cv, 6, mh); meterCtx.set(cv, ctx); cv._h = mh; cv._ep = -1; }
      HX.drawMeterIfChanged(cv, ctx, 6, mh, m, { noTicks: true });
    }
    for (let i = mCount; i < _mCv.length; i++) { _mCv[i] = null; _mData[i] = null; }
    if (videoState.open && videoState.srcUrl) {
      syncVideoTime(beat, !!(HX.T && HX.T.playing));
      if (videoPanelEl && videoPanelEl._tcEl) {
        const sec = Math.max(0, (HX.beatsToSec ? HX.beatsToSec(beat) : (beat * 60) / ((S.session && S.session.tempo) || 120)) + (videoState.offsetSec || 0));
        const m = Math.floor(sec / 60), s = sec - m * 60;
        videoPanelEl._tcEl.textContent = m + ':' + (s < 10 ? '0' : '') + s.toFixed(1);
      }
    }
  });

  let wasPlaying = false;
  HX.on('session', () => { S.ui.followPaused = false; if (root) { loadViewState(); renderHeaders(); HX.zoomFit(); syncFollow(); } });
  const SR_IGNORE_PARAMS = new Set(['fader', 'pan', 'panMode', 'panWidth', 'panL', 'panR', 'mute', 'solo', 'rec', 'send', 'dev', 'devOn', 'delay', 'crossfader', 'crossfaderCurve']);
  HX.on('history', () => {
    A.dirty = true;
    const last = S.history && S.history.length ? S.history[S.history.length - 1] : null;
    const ops = last && Array.isArray(last.ops) ? last.ops : null;
    if (!ops || !ops.length || ops.some((o) => !o || !SR_IGNORE_PARAMS.has(o.param))) scheduleSrClipMirror();
    if (S.ui.arrangeMixerOpen && arrMixerEl && !arrMixerEl.hidden) renderArrangeMixer();
  });
  HX.on('transport', () => {
    if (HX.T.playing && !wasPlaying) A.resumeFollow();
    wasPlaying = !!HX.T.playing;
    if (videoState.open && videoState.srcUrl) syncVideoTime(HX.pos ? HX.pos() : 0, wasPlaying);
    A.dirty = true;
  });
  let headersDirty = false;
  function isArrangeShown() {
    return S.ui.view === 'arrange' || (S.ui.view === 'dj' && HX.djState && HX.djState.peek === 'arrange');
  }
  HX.on('view', () => {
    if (headersDirty && root && isArrangeShown()) {
      headersDirty = false;
      renderHeaders();
    }
    A.dirty = true;
  });
  HX.on('dj-peek', () => {
    if (headersDirty && root && isArrangeShown()) {
      headersDirty = false;
      renderHeaders();
      A.dirty = true;
    }
  });
  HX.on('scale', () => { if (root) { renderHeaders(); syncHeights(); syncFoldBtn(); A.dirty = true; } });
  HX.on('emulator', () => {
    if (!root) return;
    if (isArrangeShown()) { headersDirty = false; renderHeaders(); }
    else { headersDirty = true; }
    A.dirty = true;
  });
})();
