/* HypnoMix · Ableton Live 12 On-Clip Warp Markers UI & Warp Modes (HX.warp).
   Extends HX.warp (js/warp.js) with:
   - Warp toggle + Live 12 Warp Mode selector (Beats, Tones, Texture, Re-Pitch, Complex, Complex Pro
     with Formants % and Envelope controls) in the Clip Inspector (devices.js).
   - Yellow warp marker model on clips (clip.warpMarkers = [{ sourceBeat, targetBeat }]):
     addMarker, moveMarker, removeMarker with monotonic clamping so markers never cross.
   - Single reversible undo steps via HX.commit (wired to region_set_warp when connected, mock in Demo mode).
   - Yellow warp marker flags drawn on warped audio clips in Arrangement (arrange.js). */
(function () {
  'use strict';
  const HX = window.HX, h = HX.h;
  const W = (HX.warp = HX.warp || {});
  const H = (HX.opHandlers = HX.opHandlers || {});

  const WARP_MODES = ['Beats', 'Tones', 'Texture', 'Re-Pitch', 'Complex', 'Complex Pro'];
  const MARKER_EPS = 0.01; /* minimum beat separation so markers stay strictly monotonic */
  const WARP_YELLOW = '#f2c94c';
  const WARP_YELLOW_STROKE = '#b88c14';

  const clipOf = (id) => {
    const f = HX.findClip && HX.findClip(id);
    return f && f.clip;
  };
  const trackIdOf = (clip) => {
    if (!clip) return '';
    const f = HX.findClip && HX.findClip(clip.id);
    return (f && f.track && f.track.id) || clip.trackId || '';
  };

  function clampNum(v, lo, hi) {
    const n = Number(v);
    if (!Number.isFinite(n)) return lo;
    return Math.max(lo, Math.min(hi, n));
  }

  function cloneMarkers(list) {
    return (list || []).map((m) => ({
      sourceBeat: Number(m.sourceBeat),
      targetBeat: Number(m.targetBeat),
    }));
  }

  function ensureWarpState(clip) {
    if (!clip) return null;
    if (typeof clip.warped !== 'boolean') clip.warped = false;
    if (!WARP_MODES.includes(clip.warpMode)) clip.warpMode = 'Beats';
    if (typeof clip.warpFormants !== 'number' || !Number.isFinite(clip.warpFormants)) clip.warpFormants = 100;
    if (typeof clip.warpEnvelope !== 'number' || !Number.isFinite(clip.warpEnvelope)) clip.warpEnvelope = 128;
    if (!Array.isArray(clip.warpMarkers)) clip.warpMarkers = [];
    return clip;
  }

  function markersToAnchors(clip, markers) {
    const start = (clip && clip.start) || 0;
    const toSec = (b) => (HX.beatsToSec ? HX.beatsToSec(b) : b * 0.5);
    return (markers || []).map((m) => ({
      source_time: toSec(m.sourceBeat),
      timeline_time: toSec(start + m.targetBeat),
    }));
  }

  function normalizeMarkers(list, clipLen) {
    const maxBeat = typeof clipLen === 'number' && clipLen > 0 ? clipLen : Infinity;
    const cleaned = (list || [])
      .map((m) => ({
        sourceBeat: Number(m.sourceBeat),
        targetBeat: Number(m.targetBeat),
      }))
      .filter((m) => Number.isFinite(m.sourceBeat) && Number.isFinite(m.targetBeat))
      .sort((a, b) => a.sourceBeat - b.sourceBeat);
    const out = [];
    for (let i = 0; i < cleaned.length; i++) {
      let s = Math.max(0, cleaned[i].sourceBeat);
      let t = clampNum(cleaned[i].targetBeat, 0, maxBeat);
      if (out.length > 0) {
        const prev = out[out.length - 1];
        if (s < prev.sourceBeat + MARKER_EPS) s = prev.sourceBeat + MARKER_EPS;
        if (t < prev.targetBeat + MARKER_EPS) t = Math.min(maxBeat, prev.targetBeat + MARKER_EPS);
        if (t <= prev.targetBeat) continue;
      }
      out.push({ sourceBeat: Math.round(s * 1000) / 1000, targetBeat: Math.round(t * 1000) / 1000 });
    }
    return out;
  }

  /* Add a yellow warp marker to clip.warpMarkers, clamped monotonically so markers never cross */
  function addMarker(clip, sourceBeat, targetBeat) {
    if (!clip) return { ok: false, reason: 'no clip' };
    ensureWarpState(clip);
    const s = Number(sourceBeat);
    const tRaw = targetBeat === undefined ? s : Number(targetBeat);
    if (!Number.isFinite(s) || !Number.isFinite(tRaw)) return { ok: false, reason: 'invalid beat' };
    const maxBeat = typeof clip.len === 'number' && clip.len > 0 ? clip.len : Infinity;
    const before = cloneMarkers(clip.warpMarkers);
    const sorted = before.slice().sort((a, b) => a.sourceBeat - b.sourceBeat);

    /* find insertion slot by sourceBeat and clamp targetBeat between neighbours */
    let idx = sorted.findIndex((m) => m.sourceBeat > s);
    if (idx === -1) idx = sorted.length;
    if (idx > 0 && Math.abs(s - sorted[idx - 1].sourceBeat) < MARKER_EPS) {
      return { ok: false, reason: 'marker too close' };
    }
    if (idx < sorted.length && Math.abs(sorted[idx].sourceBeat - s) < MARKER_EPS) {
      return { ok: false, reason: 'marker too close' };
    }
    const lo = idx > 0 ? sorted[idx - 1].targetBeat + MARKER_EPS : 0;
    const hi = idx < sorted.length ? sorted[idx].targetBeat - MARKER_EPS : maxBeat;
    if (lo > hi) return { ok: false, reason: 'no monotonic room' };

    const tClamped = Math.round(clampNum(tRaw, lo, hi) * 1000) / 1000;
    const sClean = Math.round(Math.max(0, s) * 1000) / 1000;
    const after = sorted.slice();
    after.splice(idx, 0, { sourceBeat: sClean, targetBeat: tClamped });

    const ops = [{ trackId: trackIdOf(clip), param: 'warpMarkers', key: clip.id, before, after }];
    if (!clip.warped) {
      ops.unshift({ trackId: trackIdOf(clip), param: 'warpToggle', key: clip.id, before: false, after: true });
    }
    HX.commit('Add warp marker: ' + (clip.name || clip.id), ops);
    return { ok: true, index: idx, marker: after[idx], markers: after };
  }

  /* Move marker at index to newTargetBeat, clamped monotonically between neighbours */
  function moveMarker(clip, index, newTargetBeat) {
    if (!clip) return { ok: false, reason: 'no clip' };
    ensureWarpState(clip);
    const before = cloneMarkers(clip.warpMarkers);
    if (index < 0 || index >= before.length) return { ok: false, reason: 'invalid index' };
    const tRaw = Number(newTargetBeat);
    if (!Number.isFinite(tRaw)) return { ok: false, reason: 'invalid beat' };
    const maxBeat = typeof clip.len === 'number' && clip.len > 0 ? clip.len : Infinity;
    const lo = index > 0 ? before[index - 1].targetBeat + MARKER_EPS : 0;
    const hi = index < before.length - 1 ? before[index + 1].targetBeat - MARKER_EPS : maxBeat;
    const clamped = Math.round(clampNum(tRaw, lo, hi) * 1000) / 1000;
    if (Math.abs(clamped - before[index].targetBeat) < 1e-6) {
      return { ok: true, targetBeat: clamped, markers: before, unchanged: true };
    }
    const after = cloneMarkers(before);
    after[index].targetBeat = clamped;
    HX.commit('Move warp marker: ' + (clip.name || clip.id), [
      { trackId: trackIdOf(clip), param: 'warpMarkers', key: clip.id, before, after },
    ]);
    return { ok: true, targetBeat: clamped, markers: after };
  }

  /* Remove marker at index as a single reversible undo step */
  function removeMarker(clip, index) {
    if (!clip) return { ok: false, reason: 'no clip' };
    ensureWarpState(clip);
    const before = cloneMarkers(clip.warpMarkers);
    if (index < 0 || index >= before.length) return { ok: false, reason: 'invalid index' };
    const after = before.filter((_, i) => i !== index);
    HX.commit('Remove warp marker: ' + (clip.name || clip.id), [
      { trackId: trackIdOf(clip), param: 'warpMarkers', key: clip.id, before, after },
    ]);
    return { ok: true, markers: after };
  }

  function setWarped(clip, warped) {
    if (!clip) return;
    ensureWarpState(clip);
    const next = !!warped;
    if (clip.warped === next) return;
    return HX.commit((next ? 'Enable warp: ' : 'Disable warp: ') + (clip.name || clip.id), [
      { trackId: trackIdOf(clip), param: 'warpToggle', key: clip.id, before: clip.warped, after: next },
    ]);
  }

  function setMode(clip, mode) {
    if (!clip || !WARP_MODES.includes(mode)) return;
    ensureWarpState(clip);
    const before = clip.warpMode;
    if (before === mode) return;
    return HX.commit('Warp mode ' + mode + ': ' + (clip.name || clip.id), [
      { trackId: trackIdOf(clip), param: 'warpUiMode', key: clip.id, before, after: mode },
    ]);
  }

  function setComplexProParams(clip, params) {
    if (!clip || !params) return;
    ensureWarpState(clip);
    const before = { formants: clip.warpFormants, envelope: clip.warpEnvelope };
    const after = {
      formants: params.formants !== undefined ? Math.round(clampNum(params.formants, 0, 100)) : before.formants,
      envelope: params.envelope !== undefined ? Math.round(clampNum(params.envelope, 8, 256)) : before.envelope,
    };
    if (before.formants === after.formants && before.envelope === after.envelope) return;
    return HX.commit('Complex Pro params: ' + (clip.name || clip.id), [
      { trackId: trackIdOf(clip), param: 'warpComplexPro', key: clip.id, before, after },
    ]);
  }

  /* ── opHandlers for HX.commit undo/redo + MCP region_set_warp ── */
  H.warpToggle = {
    undo: (op, v) => (v ? 'enable warp' : 'disable warp'),
    get: (op) => { const c = clipOf(op.key); return !!(c && c.warped); },
    apply(op, v) {
      const c = clipOf(op.key);
      if (!c) return;
      ensureWarpState(c);
      c.warped = !!v;
      if (HX.arrange) HX.arrange.dirty = true;
      syncInspector(c);
    },
    call: (op, v) => {
      const c = clipOf(op.key);
      return {
        tool: 'region_set_warp',
        args: {
          region_id: op.key,
          warped: !!v,
          warp_mode: (c && c.warpMode) || 'Beats',
          anchors: v && c ? markersToAnchors(c, c.warpMarkers) : [],
        },
      };
    },
  };

  H.warpUiMode = {
    undo: 'warp mode',
    get: (op) => { const c = clipOf(op.key); return (c && c.warpMode) || 'Beats'; },
    apply(op, v) {
      const c = clipOf(op.key);
      if (!c) return;
      ensureWarpState(c);
      c.warpMode = WARP_MODES.includes(v) ? v : 'Beats';
      syncInspector(c);
    },
    call: (op, v) => {
      const c = clipOf(op.key);
      return {
        tool: 'region_set_warp',
        args: {
          region_id: op.key,
          warped: !!(c && c.warped),
          warp_mode: v,
          formants: c ? c.warpFormants : 100,
          envelope: c ? c.warpEnvelope : 128,
          anchors: c ? markersToAnchors(c, c.warpMarkers) : [],
        },
      };
    },
  };

  H.warpComplexPro = {
    undo: 'Complex Pro parameters',
    get: (op) => {
      const c = clipOf(op.key);
      return { formants: (c && c.warpFormants) ?? 100, envelope: (c && c.warpEnvelope) ?? 128 };
    },
    apply(op, v) {
      const c = clipOf(op.key);
      if (!c || !v) return;
      ensureWarpState(c);
      c.warpFormants = clampNum(v.formants, 0, 100);
      c.warpEnvelope = clampNum(v.envelope, 8, 256);
      syncInspector(c);
    },
    call: (op, v) => {
      const c = clipOf(op.key);
      return {
        tool: 'region_set_warp',
        args: {
          region_id: op.key,
          warped: !!(c && c.warped),
          warp_mode: (c && c.warpMode) || 'Complex Pro',
          formants: v.formants,
          envelope: v.envelope,
          anchors: c ? markersToAnchors(c, c.warpMarkers) : [],
        },
      };
    },
  };

  H.warpMarkers = {
    undo: 'warp markers',
    get: (op) => { const c = clipOf(op.key); return cloneMarkers(c && c.warpMarkers); },
    apply(op, v) {
      const c = clipOf(op.key);
      if (!c) return;
      ensureWarpState(c);
      c.warpMarkers = cloneMarkers(v);
      if (HX.arrange) HX.arrange.dirty = true;
      syncInspector(c);
    },
    call: (op, v) => {
      const c = clipOf(op.key);
      return {
        tool: 'region_set_warp',
        args: {
          region_id: op.key,
          warped: !!(c && c.warped),
          warp_mode: (c && c.warpMode) || 'Beats',
          anchors: markersToAnchors(c, v),
        },
      };
    },
  };

  /* ── Clip Inspector UI (devices.js) ── */
  let ui = null;

  function syncInspector(c) {
    if (!ui || ui.clip !== c) return;
    ensureWarpState(c);
    ui.toggle.textContent = c.warped ? 'Warp On' : 'Warp Off';
    ui.toggle.setAttribute('aria-pressed', c.warped ? 'true' : 'false');
    ui.toggle.classList.toggle('on', c.warped);
    ui.modeSel.value = c.warpMode;
    ui.modeSel.disabled = !c.warped;
    const isComplexPro = c.warped && c.warpMode === 'Complex Pro';
    ui.cproBox.hidden = !isComplexPro;
    ui.formantsIn.value = String(c.warpFormants);
    ui.formantsVal.textContent = Math.round(c.warpFormants) + '%';
    ui.envelopeIn.value = String(c.warpEnvelope);
    ui.envelopeVal.textContent = String(Math.round(c.warpEnvelope));
    ui.markerList.textContent = '';
    c.warpMarkers.forEach((m, idx) => {
      const chip = h('span.warp-marker-chip', { style: { display: 'inline-flex', alignItems: 'center', gap: '3px', padding: '1px 5px', borderRadius: '3px', background: 'rgba(242,201,76,0.18)', border: '1px solid ' + WARP_YELLOW, color: WARP_YELLOW, fontSize: '11px', marginRight: '4px' } },
        h('span', null, m.targetBeat.toFixed(2) + 'b'),
        h('button.btn.ghost', {
          type: 'button',
          'aria-label': 'Remove warp marker ' + (idx + 1),
          style: { padding: '0 2px', minWidth: 'auto', lineHeight: '1', color: WARP_YELLOW },
          onclick: () => removeMarker(c, idx),
        }, '×'));
      ui.markerList.append(chip);
    });
  }

  function inspectorRows(t, c) {
    ui = null;
    if (!c || c.kind !== 'audio') return [];
    ensureWarpState(c);
    const toggle = h('button.btn.ghost.warp-ui-toggle', {
      type: 'button',
      'aria-label': 'Warp clip',
      'data-info': 'Toggle clip warping (one undo step)',
      onclick: () => setWarped(c, !c.warped),
    });
    const modeSel = h('select.warp-ui-mode', {
      'aria-label': 'Clip warp mode',
      'data-info': 'Ableton Live 12 warp algorithm: Beats, Tones, Texture, Re-Pitch, Complex, Complex Pro',
      onchange: () => setMode(c, modeSel.value),
    }, WARP_MODES.map((m) => h('option', { value: m, text: m })));

    const formantsVal = h('span.warp-cpro-val', null, c.warpFormants + '%');
    const formantsIn = h('input.warp-cpro-formants', {
      type: 'range', min: '0', max: '100', step: '1', value: String(c.warpFormants),
      'aria-label': 'Formants %',
      oninput: () => { formantsVal.textContent = formantsIn.value + '%'; },
      onchange: () => setComplexProParams(c, { formants: Number(formantsIn.value) }),
    });
    const envelopeVal = h('span.warp-cpro-val', null, String(c.warpEnvelope));
    const envelopeIn = h('input.warp-cpro-envelope', {
      type: 'range', min: '8', max: '256', step: '1', value: String(c.warpEnvelope),
      'aria-label': 'Envelope',
      oninput: () => { envelopeVal.textContent = envelopeIn.value; },
      onchange: () => setComplexProParams(c, { envelope: Number(envelopeIn.value) }),
    });
    const cproBox = h('div.warp-complex-pro', { hidden: !(c.warped && c.warpMode === 'Complex Pro') },
      h('label', null, 'Formants ', formantsIn, ' ', formantsVal),
      h('label', null, 'Envelope ', envelopeIn, ' ', envelopeVal));

    const markerList = h('span.warp-marker-list');
    const addBtn = h('button.btn.ghost.sm.warp-add-marker', {
      type: 'button',
      'aria-label': 'Add warp marker',
      'data-info': 'Add a yellow warp marker to this clip',
      onclick: () => {
        const len = c.len || 4;
        const last = c.warpMarkers.length ? c.warpMarkers[c.warpMarkers.length - 1].targetBeat : 0;
        const nextBeat = Math.min(len - MARKER_EPS, last + Math.max(0.5, len / 4));
        addMarker(c, nextBeat, nextBeat);
      },
    }, '+ Marker');

    const ctrlWrap = h('div.warp-ui-controls', { style: { display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '6px' } },
      toggle, modeSel, addBtn, cproBox, markerList);

    ui = { clip: c, toggle, modeSel, cproBox, formantsIn, formantsVal, envelopeIn, envelopeVal, markerList };
    syncInspector(c);
    return [h('span', null, 'Live Warp'), ctrlWrap];
  }

  /* ── Arrangement yellow warp marker flags (arrange.js) ── */
  function drawArrangeFlags(ctx, c, x, y, w, hgt) {
    if (!c || c.kind !== 'audio') return;
    if (!c.warped && !(c.warpMarkers && c.warpMarkers.length)) return;
    const markers = c.warpMarkers || [];
    if (!markers.length) return;
    const len = c.len > 0 ? c.len : 1;
    ctx.save();
    markers.forEach((m) => {
      const frac = m.targetBeat / len;
      if (frac < 0 || frac > 1) return;
      const mx = Math.round(x + frac * w) + 0.5;
      /* vertical yellow warp line */
      ctx.strokeStyle = WARP_YELLOW;
      ctx.globalAlpha = 0.9;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(mx, y);
      ctx.lineTo(mx, y + hgt);
      ctx.stroke();
      /* yellow warp marker flag at top of clip */
      ctx.fillStyle = WARP_YELLOW;
      ctx.strokeStyle = WARP_YELLOW_STROKE;
      ctx.globalAlpha = 1;
      ctx.beginPath();
      ctx.moveTo(mx - 4, y);
      ctx.lineTo(mx + 4, y);
      ctx.lineTo(mx, y + 6);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
    });
    ctx.restore();
  }

  Object.assign(W, {
    WARP_MODES,
    MARKER_EPS,
    WARP_YELLOW,
    ensureWarpState,
    normalizeMarkers,
    addMarker,
    moveMarker,
    removeMarker,
    setWarped,
    setMode,
    setComplexProParams,
    inspectorRows,
    drawArrangeFlags,
  });
})();
