/* HypnoMix Studio · Ableton Live 12 style Clip Envelopes / Per-Clip Modulation.
   Per-clip envelope data model:
     clip.envelopes[target] = { linked: true, lengthBeats: 4, points: [{ beat, value }] }
   Supports built-in targets (gain, pan, transpose) and track device parameters
   (dev:<deviceIndex>:<paramIndex>), Linked vs. Unlinked independent loop length,
   breakpoint add/move/delete/clear, evalAt(env, beat), and single-step undo via HX.commit
   (wiring gain envelopes to region_set_envelope when the engine is connected). */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX) return;

  const BUILTIN_TARGETS = [
    { id: 'gain',      label: 'Clip Gain',  min: -24, max: 12,  def: 0, unit: 'dB', step: 0.1 },
    { id: 'pan',       label: 'Clip Pan',   min: -1,  max: 1,   def: 0, unit: '',   step: 0.01 },
    { id: 'transpose', label: 'Transpose',  min: -24, max: 24,  def: 0, unit: 'st', step: 1 },
  ];

  const MIN_LEN = 0.25;
  const MAX_LEN = 256;

  function clamp(v, lo, hi) {
    return Math.max(lo, Math.min(hi, v));
  }

  function clipLenBeats(clip) {
    const n = clip && Number(clip.len);
    return Number.isFinite(n) && n >= MIN_LEN ? n : 4;
  }

  function clonePoints(pts) {
    return Array.isArray(pts)
      ? pts.map((p) => ({ beat: Number(p.beat) || 0, value: Number(p.value) || 0 }))
      : [];
  }

  function cloneEnv(env) {
    if (!env) return null;
    return {
      linked: env.linked !== false,
      lengthBeats: clamp(Number(env.lengthBeats) || 4, MIN_LEN, MAX_LEN),
      points: clonePoints(env.points),
    };
  }

  function sortPoints(pts) {
    return clonePoints(pts).sort((a, b) => a.beat - b.beat);
  }

  function targetsFor(track, clip) {
    const out = BUILTIN_TARGETS.map((t) => Object.assign({}, t));
    const devs = (track && Array.isArray(track.devices)) ? track.devices : [];
    devs.forEach((d, di) => {
      const params = (d && Array.isArray(d.params)) ? d.params : [];
      params.forEach((p, pi) => {
        const min = Number.isFinite(Number(p.min)) ? Number(p.min) : 0;
        const max = Number.isFinite(Number(p.max)) ? Number(p.max) : 1;
        const def = Number.isFinite(Number(p.v)) ? Number(p.v) : (min + max) / 2;
        out.push({
          id: 'dev:' + di + ':' + pi,
          label: (d.name || ('Device ' + (di + 1))) + ' · ' + (p.n || ('Param ' + (pi + 1))),
          min,
          max: max > min ? max : min + 1,
          def: clamp(def, min, max > min ? max : min + 1),
          unit: p.unit || '',
          step: (max - min) > 0 ? (max - min) / 100 : 0.01,
        });
      });
    });
    return out;
  }

  function targetSpec(track, clip, targetId) {
    const all = targetsFor(track, clip);
    return all.find((x) => x.id === targetId) || BUILTIN_TARGETS[0];
  }

  function get(clip, targetId) {
    if (!clip || !clip.envelopes || !targetId) return null;
    return clip.envelopes[targetId] || null;
  }

  function ensure(clip, targetId) {
    if (!clip) return { linked: true, lengthBeats: 4, points: [] };
    if (!clip.envelopes || typeof clip.envelopes !== 'object') clip.envelopes = {};
    if (!clip.envelopes[targetId]) {
      clip.envelopes[targetId] = {
        linked: true,
        lengthBeats: clipLenBeats(clip),
        points: [],
      };
    }
    return clip.envelopes[targetId];
  }

  function effectiveLength(env, clip) {
    if (env && env.linked === false) {
      const n = Number(env.lengthBeats);
      return Number.isFinite(n) && n >= MIN_LEN ? clamp(n, MIN_LEN, MAX_LEN) : clipLenBeats(clip);
    }
    return clipLenBeats(clip);
  }

  function setLinked(env, linked, clip) {
    const next = cloneEnv(env) || { linked: true, lengthBeats: clipLenBeats(clip), points: [] };
    next.linked = !!linked;
    if (!next.linked && (!Number.isFinite(next.lengthBeats) || next.lengthBeats < MIN_LEN)) {
      next.lengthBeats = clipLenBeats(clip);
    }
    return next;
  }

  function setLengthBeats(env, lengthBeats) {
    const next = cloneEnv(env) || { linked: false, lengthBeats: 4, points: [] };
    const len = clamp(Number(lengthBeats) || MIN_LEN, MIN_LEN, MAX_LEN);
    next.lengthBeats = Math.round(len * 1000) / 1000;
    next.points = sortPoints(next.points.map((p) => ({
      beat: clamp(p.beat, 0, next.lengthBeats),
      value: p.value,
    })));
    return next;
  }

  function addPoint(env, beat, value, spec, clip) {
    const next = cloneEnv(env) || { linked: true, lengthBeats: clipLenBeats(clip), points: [] };
    const len = effectiveLength(next, clip);
    const b = Math.round(clamp(Number(beat) || 0, 0, len) * 1000) / 1000;
    let v = Number(value);
    if (!Number.isFinite(v)) v = spec ? spec.def : 0;
    if (spec) v = clamp(v, spec.min, spec.max);
    v = Math.round(v * 10000) / 10000;
    next.points.push({ beat: b, value: v });
    next.points = sortPoints(next.points);
    return next;
  }

  function movePoint(env, index, beat, value, spec, clip) {
    const next = cloneEnv(env);
    if (!next || index < 0 || index >= next.points.length) return next;
    const len = effectiveLength(next, clip);
    const b = Math.round(clamp(Number(beat) || 0, 0, len) * 1000) / 1000;
    let v = Number(value);
    if (!Number.isFinite(v)) v = next.points[index].value;
    if (spec) v = clamp(v, spec.min, spec.max);
    v = Math.round(v * 10000) / 10000;
    next.points[index] = { beat: b, value: v };
    next.points = sortPoints(next.points);
    return next;
  }

  function deletePoint(env, index) {
    const next = cloneEnv(env);
    if (!next || index < 0 || index >= next.points.length) return next;
    next.points.splice(index, 1);
    return next;
  }

  function clear(env) {
    const next = cloneEnv(env) || { linked: true, lengthBeats: 4, points: [] };
    next.points = [];
    return next;
  }

  /* Evaluate envelope at beat. Unlinked envelopes wrap beat modulo lengthBeats. */
  function evalAt(env, beat, defaultVal) {
    const def = defaultVal !== undefined ? defaultVal : 0;
    if (!env || !Array.isArray(env.points) || !env.points.length) return def;
    const pts = sortPoints(env.points);
    let b = Number(beat) || 0;
    if (env.linked === false) {
      const L = clamp(Number(env.lengthBeats) || 4, MIN_LEN, MAX_LEN);
      b = ((b % L) + L) % L;
    }
    if (pts.length === 1 || b <= pts[0].beat) return pts[0].value;
    const last = pts[pts.length - 1];
    if (b >= last.beat) return last.value;
    for (let i = 0; i < pts.length - 1; i++) {
      const a = pts[i], c = pts[i + 1];
      if (b >= a.beat && b <= c.beat) {
        const span = c.beat - a.beat;
        if (span <= 1e-9) return c.value;
        const frac = (b - a.beat) / span;
        return a.value + (c.value - a.value) * frac;
      }
    }
    return last.value;
  }

  /* Convert a gain clip envelope to engine region_set_envelope points: [[sample, linearGain], ...]. */
  function toEnginePoints(env, clip) {
    if (!env || !Array.isArray(env.points) || !env.points.length) return [];
    const sr = (HX.S && HX.S.session && HX.S.session.sampleRate) || 48000;
    const beatsToSec = HX.beatsToSec || ((b) => (b * 60) / ((HX.S && HX.S.session && HX.S.session.tempo) || 120));
    const dbToGain = HX.dbToGain || ((db) => Math.pow(10, db / 20));
    const len = clipLenBeats(clip);
    const pts = sortPoints(env.points);
    if (env.linked !== false) {
      return pts.map((p) => [
        Math.max(0, Math.round(beatsToSec(clamp(p.beat, 0, len)) * sr)),
        Math.round(dbToGain(p.value) * 1000000) / 1000000,
      ]);
    }
    /* Unlinked: tile the independent loop across the clip's duration for the engine */
    const L = effectiveLength(env, clip);
    const out = [];
    const reps = Math.max(1, Math.ceil(len / L));
    for (let r = 0; r < reps; r++) {
      const off = r * L;
      for (let i = 0; i < pts.length; i++) {
        const b = off + pts[i].beat;
        if (b > len + 1e-6) break;
        out.push([
          Math.max(0, Math.round(beatsToSec(clamp(b, 0, len)) * sr)),
          Math.round(dbToGain(pts[i].value) * 1000000) / 1000000,
        ]);
      }
    }
    return out;
  }

  /* Register HX.opHandlers.clipEnvelope for single-step reversible undo via HX.commit */
  HX.opHandlers = HX.opHandlers || {};
  HX.opHandlers.clipEnvelope = {
    get(op) {
      const f = HX.findClip && HX.findClip(op.key);
      if (!f || !f.clip) return null;
      return cloneEnv(get(f.clip, op.target));
    },
    apply(op, v) {
      const f = HX.findClip && HX.findClip(op.key);
      if (!f || !f.clip) return;
      if (!f.clip.envelopes || typeof f.clip.envelopes !== 'object') f.clip.envelopes = {};
      if (v === null || v === undefined) {
        delete f.clip.envelopes[op.target];
      } else {
        f.clip.envelopes[op.target] = cloneEnv(v);
      }
    },
    send(op, v) {
      if (op.target !== 'gain') return Promise.resolve();
      const f = HX.findClip && HX.findClip(op.key);
      const clip = f && f.clip;
      if (!HX.mcp || !HX.mcp.connected || !clip || !clip.real) {
        if (HX.log) HX.log('mock', 'region_set_envelope ' + JSON.stringify({ region_id: op.key, target: op.target, points: toEnginePoints(v, clip) }));
        return Promise.resolve();
      }
      if (HX.mcp.hasTool && !HX.mcp.hasTool('region_set_envelope')) return Promise.resolve();
      return HX.mcp.call('region_set_envelope', {
        region_id: op.key,
        points: toEnginePoints(v, clip),
      });
    },
  };

  function commit(track, clip, targetId, nextEnv, label) {
    if (!clip || !targetId) return Promise.resolve();
    const before = cloneEnv(get(clip, targetId));
    const after = cloneEnv(nextEnv);
    const op = {
      trackId: track ? track.id : undefined,
      param: 'clipEnvelope',
      key: clip.id,
      target: targetId,
      before,
      after,
    };
    const lbl = label || ('Clip envelope (' + targetId + ') · ' + (clip.name || clip.id));
    if (HX.commit) return HX.commit(lbl, [op]);
    HX.opHandlers.clipEnvelope.apply(op, after);
    return Promise.resolve();
  }

  /* Track selected target per clip across re-renders */
  const selectedTargetByClip = Object.create(null);

  function fmtVal(v, spec) {
    const n = Number(v) || 0;
    const s = Math.abs(spec.step) >= 1 ? String(Math.round(n)) : n.toFixed(2);
    return spec.unit ? (s + ' ' + spec.unit) : s;
  }

  /* ── Compact Clip Envelope UI section in Clip Inspector ── */
  function mount(container, track, clip) {
    if (!container || !clip || typeof document === 'undefined') return null;
    const h = HX.h;
    const targets = targetsFor(track, clip);
    let activeTarget = selectedTargetByClip[clip.id] || 'gain';
    if (!targets.some((x) => x.id === activeTarget)) activeTarget = targets[0].id;
    selectedTargetByClip[clip.id] = activeTarget;

    const SVG_NS = 'http://www.w3.org/2000/svg';
    const W = 280, H = 76, PAD_X = 8, PAD_Y = 8;

    const sec = h('div.clip-env-sec', { 'aria-label': 'Clip envelopes', 'data-clip-id': clip.id });
    const head = h('div.clip-env-head', null, h('b', null, 'Clip Envelopes'));

    const sel = h('select.clip-env-target', {
      'aria-label': 'Clip envelope target',
      'data-info': 'Choose which parameter this clip envelope modulates (gain, pan, transpose, or device parameter)',
      onchange: (e) => {
        activeTarget = e.target.value;
        selectedTargetByClip[clip.id] = activeTarget;
        renderEditor();
      },
    }, ...targets.map((tg) => h('option', { value: tg.id, selected: tg.id === activeTarget }, tg.label)));

    const linkBtn = h('button.btn.sm.clip-env-link', {
      type: 'button',
      'data-info': 'Linked matches clip length; Unlinked loops independently at its own beat length',
      onclick: () => {
        const cur = ensure(clip, activeTarget);
        const next = setLinked(cur, !cur.linked, clip);
        commit(track, clip, activeTarget, next, (next.linked ? 'Link' : 'Unlink') + ' clip envelope · ' + clip.name);
        renderEditor();
      },
    }, 'Linked');

    const lenInput = h('input.clip-env-len', {
      type: 'number',
      min: String(MIN_LEN),
      max: String(MAX_LEN),
      step: '0.25',
      'aria-label': 'Unlinked envelope length in beats',
      'data-info': 'Independent envelope loop length in beats (when Unlinked)',
      onchange: (e) => {
        const cur = ensure(clip, activeTarget);
        const next = setLengthBeats(cur, parseFloat(e.target.value));
        commit(track, clip, activeTarget, next, 'Set clip envelope length · ' + clip.name);
        renderEditor();
      },
    });
    const lenWrap = h('label.clip-env-len-wrap', null, 'Len ', lenInput, ' bt');

    const clearBtn = h('button.btn.sm.clip-env-clear', {
      type: 'button',
      'data-info': 'Clear all breakpoints on this clip envelope',
      onclick: () => {
        const cur = get(clip, activeTarget);
        if (!cur || !cur.points || !cur.points.length) return;
        const next = clear(cur);
        commit(track, clip, activeTarget, next, 'Clear clip envelope · ' + clip.name);
        renderEditor();
      },
    }, 'Clear');

    const controls = h('div.clip-env-ctrls', null, sel, linkBtn, lenWrap, clearBtn);

    const svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('class', 'clip-env-svg');
    svg.setAttribute('viewBox', '0 0 ' + W + ' ' + H);
    svg.setAttribute('width', String(W));
    svg.setAttribute('height', String(H));
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', 'Clip envelope editor (click to add breakpoint, drag to move, double-click to delete)');

    const readout = h('div.clip-env-readout', null, '');
    sec.append(head, controls, svg, readout);
    container.append(sec);

    let dragState = null;

    function beatToX(b, len) {
      return PAD_X + (clamp(b, 0, len) / len) * (W - PAD_X * 2);
    }
    function xToBeat(x, len) {
      return clamp((x - PAD_X) / (W - PAD_X * 2), 0, 1) * len;
    }
    function valToY(v, spec) {
      const norm = (clamp(v, spec.min, spec.max) - spec.min) / (spec.max - spec.min);
      return PAD_Y + (1 - norm) * (H - PAD_Y * 2);
    }
    function yToVal(y, spec) {
      const norm = 1 - clamp((y - PAD_Y) / (H - PAD_Y * 2), 0, 1);
      return spec.min + norm * (spec.max - spec.min);
    }

    function svgCoords(e) {
      const r = svg.getBoundingClientRect ? svg.getBoundingClientRect() : { left: 0, top: 0, width: W, height: H };
      const sx = r.width > 0 ? W / r.width : 1;
      const sy = r.height > 0 ? H / r.height : 1;
      return { x: (e.clientX - r.left) * sx, y: (e.clientY - r.top) * sy };
    }

    function elSvg(tag, attrs) {
      const el = document.createElementNS(SVG_NS, tag);
      if (attrs) Object.keys(attrs).forEach((k) => el.setAttribute(k, String(attrs[k])));
      return el;
    }

    function renderEditor(previewEnv) {
      const spec = targetSpec(track, clip, activeTarget);
      const env = previewEnv || get(clip, activeTarget) || { linked: true, lengthBeats: clipLenBeats(clip), points: [] };
      const len = effectiveLength(env, clip);
      const pts = sortPoints(env.points);

      linkBtn.textContent = env.linked !== false ? 'Linked' : 'Unlinked';
      linkBtn.classList.toggle('on', env.linked === false);
      linkBtn.setAttribute('aria-pressed', String(env.linked === false));
      lenInput.value = String(Math.round(len * 100) / 100);
      lenInput.disabled = env.linked !== false;
      lenWrap.style.opacity = env.linked !== false ? '0.55' : '1';
      clearBtn.disabled = !pts.length;
      readout.textContent = pts.length
        ? (pts.length + ' pt' + (pts.length === 1 ? '' : 's') + ' · ' + (env.linked !== false ? 'Linked' : ('Loop ' + len + ' bt')))
        : 'Click graph to add breakpoints · double-click a point to delete';

      while (svg.firstChild) svg.removeChild(svg.firstChild);

      /* Background */
      svg.appendChild(elSvg('rect', { x: 0, y: 0, width: W, height: H, rx: 3, class: 'clip-env-bg' }));

      /* Beat grid lines */
      const step = len > 16 ? 4 : (len > 8 ? 2 : 1);
      for (let b = 0; b <= len + 1e-6; b += step) {
        const x = beatToX(b, len);
        svg.appendChild(elSvg('line', { x1: x, y1: PAD_Y, x2: x, y2: H - PAD_Y, class: 'clip-env-grid' }));
      }

      /* Default / zero reference line */
      const defY = valToY(spec.def, spec);
      svg.appendChild(elSvg('line', { x1: PAD_X, y1: defY, x2: W - PAD_X, y2: defY, class: 'clip-env-ref' }));

      /* Polyline curve */
      if (pts.length) {
        const polyPts = [];
        polyPts.push(beatToX(0, len) + ',' + valToY(pts[0].value, spec));
        pts.forEach((p) => polyPts.push(beatToX(p.beat, len) + ',' + valToY(p.value, spec)));
        polyPts.push(beatToX(len, len) + ',' + valToY(pts[pts.length - 1].value, spec));
        svg.appendChild(elSvg('polyline', { points: polyPts.join(' '), class: 'clip-env-line', fill: 'none' }));
      }

      /* Breakpoint handles */
      pts.forEach((p, idx) => {
        const cx = beatToX(p.beat, len);
        const cy = valToY(p.value, spec);
        const dot = elSvg('circle', {
          cx, cy, r: 4.5,
          class: 'clip-env-pt',
          'data-idx': idx,
        });
        const title = elSvg('title');
        title.textContent = 'Beat ' + p.beat.toFixed(2) + ' · ' + fmtVal(p.value, spec);
        dot.appendChild(title);

        dot.addEventListener('pointerdown', (e) => {
          e.stopPropagation();
          dragState = { idx, env: cloneEnv(env), preview: cloneEnv(env) };
          if (dot.setPointerCapture && e.pointerId !== undefined) {
            try { dot.setPointerCapture(e.pointerId); } catch (_) {}
          }
        });
        dot.addEventListener('pointermove', (e) => {
          if (!dragState) return;
          e.stopPropagation();
          const pt = svgCoords(e);
          const nb = xToBeat(pt.x, len);
          const nv = yToVal(pt.y, spec);
          dragState.preview = movePoint(dragState.env, dragState.idx, nb, nv, spec, clip);
          renderEditor(dragState.preview);
        });
        dot.addEventListener('pointerup', (e) => {
          if (!dragState) return;
          e.stopPropagation();
          const finalEnv = dragState.preview;
          dragState = null;
          commit(track, clip, activeTarget, finalEnv, 'Move clip envelope point · ' + clip.name);
          renderEditor();
        });
        dot.addEventListener('dblclick', (e) => {
          e.stopPropagation();
          const cur = ensure(clip, activeTarget);
          const next = deletePoint(cur, idx);
          commit(track, clip, activeTarget, next, 'Delete clip envelope point · ' + clip.name);
          renderEditor();
        });
        dot.addEventListener('contextmenu', (e) => {
          e.preventDefault();
          e.stopPropagation();
          const cur = ensure(clip, activeTarget);
          const next = deletePoint(cur, idx);
          commit(track, clip, activeTarget, next, 'Delete clip envelope point · ' + clip.name);
          renderEditor();
        });
        svg.appendChild(dot);
      });
    }

    svg.addEventListener('click', (e) => {
      if (e.target && e.target.getAttribute && e.target.getAttribute('data-idx') !== null) return;
      const spec = targetSpec(track, clip, activeTarget);
      const cur = ensure(clip, activeTarget);
      const len = effectiveLength(cur, clip);
      const pt = svgCoords(e);
      const b = xToBeat(pt.x, len);
      const v = yToVal(pt.y, spec);
      const next = addPoint(cur, b, v, spec, clip);
      commit(track, clip, activeTarget, next, 'Add clip envelope point · ' + clip.name);
      renderEditor();
    });

    renderEditor();
    sec._renderEditor = renderEditor;
    return sec;
  }

  HX.clipEnv = {
    TARGETS: BUILTIN_TARGETS,
    targetsFor,
    targetSpec,
    get,
    ensure,
    cloneEnv,
    effectiveLength,
    setLinked,
    setLengthBeats,
    addPoint,
    movePoint,
    deletePoint,
    clear,
    evalAt,
    toEnginePoints,
    commit,
    mount,
  };
})();
