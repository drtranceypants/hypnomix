/* Hypnomix · the Arrangement's view sizes: how tall each track is and how far the timeline is zoomed.
   Nothing here draws and nothing here reaches the engine: js/arrange.js asks these functions what a height, a wheel
   turn or a pinch means, so the sums can be tested without a page.

   Track heights: MIN is the smallest row that still holds a header's name and its M / S / record buttons on one line;
   a header drops lines as its row gets shorter (tier): 'l' shows the name, the line under it and the volume / pan row,
   'm' the name and the volume / pan row, 's' the name alone. Heights are remembered per session in this browser (a
   convenience only, like which tracks show their takes). */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S;
  const TV = (HX.tv = { MINI: 20, MIN: 24, MASTER_DEF: 38, DEF: 60, MAX: 240, STEP: 12, T_M: 44, T_L: 60, ZOOM_MIN: 0.25, ZOOM_MAX: 96, ZOOM_STEP: 1.4 });
  TV.isMutedMiniDefault = (t) => !!(
    t && !t.isMaster && !t.isReturn && !t.isGroup &&
    (t.mute || (Array.isArray(t.clips) && t.clips.length > 0 && t.clips.every((c) => c && c.muted)))
  );
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

  TV.clampH = (v) => clamp(v == null || v === '' || !isFinite(+v) ? TV.DEF : Math.round(+v), TV.MIN, TV.MAX);   // 0 is a height (the smallest), not a missing one
  TV.scaledMinH = () => {
    const sc = HX.getUiScaleValue ? HX.getUiScaleValue() : 1;
    return Math.round(TV.MIN * Math.min(1.4, Math.max(0.95, sc)));
  };
  TV.tier = (v) => (v >= TV.T_L ? 'l' : v >= TV.T_M ? 'm' : 's');
  TV.defaultH = (t) => (t && t.isMaster ? TV.MASTER_DEF : (t && t.isReturn ? TV.MIN : TV.DEF));

  /* ── remembered heights ── */
  const KEY = 'hx.track.heights';
  /* session name -> { track id -> height }, in objects with no prototype: a session or track called "constructor" or "__proto__" is a name like any other */
  const own = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  const dict = (src) => { const d = Object.create(null); if (src && typeof src === 'object') Object.keys(src).forEach((k) => { d[k] = src[k]; }); return d; };
  const memo = (() => {
    const m = Object.create(null);
    try { const j = JSON.parse(localStorage.getItem(KEY) || '{}'); if (j && typeof j === 'object') Object.keys(j).forEach((k) => { m[k] = dict(j[k]); }); } catch (e) { /* unreadable: start empty */ }
    return m;
  })();
  const sessKey = () => (S.session && S.session.name) || '';
  /* a session still being built (no returns list yet) has no heights to set there, never a throw */
  const tracks = () => (S.session ? [...(S.session.tracks || []), ...(S.session.returns || []), S.session.master].filter(Boolean) : []);
  TV.tracks = tracks;
  TV.save = function () {
    const m = dict();
    tracks().forEach((t) => { if (t.height !== TV.defaultH(t)) m[t.id] = t.height; });
    if (Object.keys(m).length) memo[sessKey()] = m; else delete memo[sessKey()];
    try { localStorage.setItem(KEY, JSON.stringify(memo)); } catch (e) { /* private window or blocked storage: this visit still works */ }
  };
  /* a session arrived (or was read again): every track gets the height it was left at, or its default (returns start minimized) */
  TV.restore = function () {
    const m = memo[sessKey()] || dict();
    tracks().forEach((t) => {
      if (own(m, t.id) && m[t.id] != null) {
        t.miniMuted = false;
        t.height = TV.clampH(m[t.id]);
      } else if (TV.isMutedMiniDefault(t)) {
        t.miniMuted = true;
        t.height = TV.MIN;
      } else {
        t.miniMuted = false;
        t.height = TV.clampH(TV.defaultH(t));
      }
    });
  };
  HX.on('session', TV.restore);      /* this file loads before js/arrange.js, so the headers are drawn at these heights */

  /* ── changing heights (the caller redraws) ── */
  TV.set = function (t, v) { const n = TV.clampH(v); if (!t || t.height === n) return false; t.height = n; return true; };
  TV.setAll = function (v) { let ch = false; tracks().forEach((t) => { ch = TV.set(t, v) || ch; }); return ch; };
  /* every track one step taller (dir 1) or shorter (-1): each keeps its difference from the others until it meets the limit */
  TV.nudgeAll = function (dir, step) { let ch = false; tracks().forEach((t) => { ch = TV.set(t, t.height + dir * (step || TV.STEP)) || ch; }); return ch; };
  TV.reset = (t) => TV.set(t, TV.defaultH(t));
  /* the keys of a focused resize handle: what height they ask for, or null when the key is not one of them */
  TV.keyHeight = function (key, cur, fine) {
    const st = fine ? 2 : TV.STEP;
    if (key === 'ArrowDown') return TV.clampH(cur + st);
    if (key === 'ArrowUp') return TV.clampH(cur - st);
    if (key === 'Home') return TV.MIN;
    if (key === 'End') return TV.MAX;
    if (key === 'Enter') return TV.DEF;
    return null;
  };

  /* ── zoom in time ── */
  /* zoom by a factor and keep the beat under anchorX (px from the left edge of the lanes) where it is */
  const fin = (v, d) => (typeof v === 'number' && isFinite(v) ? v : d);
  TV.zoomAt = function (zoom, scrollX, factor, anchorX) {
    /* a zoom of 0 or a factor/anchor that is not a number (a wheel event with no delta) would make the view NaN or
       Infinity and blank the timeline: the zoom stays put */
    const z0 = fin(zoom, 0) > 0 ? zoom : TV.ZOOM_MIN;
    const ax = fin(anchorX, 0), sx = fin(scrollX, 0), f = fin(factor, 1) > 0 ? fin(factor, 1) : 1;
    const beat = ax / z0 + sx;
    const z = clamp(z0 * f, TV.ZOOM_MIN, TV.ZOOM_MAX);
    return { zoom: z, scrollX: beat - ax / z };
  };
  TV.fit = (width, lengthBeats) => clamp((fin(width, 0) - 8) / Math.max(1, fin(lengthBeats, 1)), TV.ZOOM_MIN, TV.ZOOM_MAX);
  /* where the buttons and the + / − keys zoom around: the playhead when it is in view, else the middle */
  TV.anchor = function (playheadX, width) { return playheadX >= 0 && playheadX <= width ? playheadX : width / 2; };

  /* what a wheel turn over the lanes or the ruler means. A pinch on a trackpad arrives as a wheel turn with ctrl held
     (Chrome, Firefox); ⌘ or ctrl + wheel is the same zoom, at the pointer. ⌥ + wheel makes every track taller or
     shorter (as in Live). Sideways, or with shift, it moves in time. Up and down alone is left to the page (it scrolls
     the tracks). */
  TV.wheel = function (e) {
    const unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 400 : 1;
    const dy = (e.deltaY || 0) * unit, dx0 = (e.deltaX || 0) * unit;
    if (e.ctrlKey || e.metaKey) return dy ? { kind: 'zoom', factor: Math.exp(-clamp(dy, -120, 120) * 0.01) } : null;
    if (e.altKey) { const d = dy || dx0; return d ? { kind: 'height', dir: d < 0 ? 1 : -1 } : null; }
    const dx = e.shiftKey ? (dy || dx0) : dx0;
    return Math.abs(dx) > 0.5 ? { kind: 'scroll', dx } : null;
  };
  /* a pinch in Safari and in the HypnoMix app's own window arrives as gesture events with a running scale: the factor
     since the last one */
  TV.pinch = function (prevScale, scale) { return prevScale > 0 && scale > 0 ? clamp(scale / prevScale, 0.5, 2) : 1; };
})();
