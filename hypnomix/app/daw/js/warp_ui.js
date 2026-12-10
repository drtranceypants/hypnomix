/* HypnoMix · Ableton Live 12 On-Clip Warp Markers UI & Warp Modes (HX.warp).
   Extends HX.warp (js/warp.js) with:
   - Warp toggle, + Marker and Complex Pro's Formants % and Envelope in the Clip Inspector (devices.js); the Live 12
     Warp Mode (Beats, Tones, Texture, Re-Pitch, Complex, Complex Pro) is picked in the warp rows (js/warpctl.js).
   - Yellow warp marker model on clips (clip.warpMarkers = [{ sourceBeat, targetBeat }]):
     addMarker, moveMarker, removeMarker with monotonic clamping so markers never cross.
   - Single reversible undo steps via HX.commit (wired to region_set_warp / region_clear_warp when connected, mock in
     Demo mode). The anchors sent are seconds into the ORIGINAL file (the region's own offset in it added, from
     HX.warp.sourceOffset) and the mode is the engine's (HX.warpctl.engineMode of the Live name).
   - The Live mode name lives in clip.abletonWarpMode; clip.warpMode is only ever the engine's mode (js/warpctl.js
     owns the one Mode select and its engine step). Formants / Envelope are kept with the clip for Complex Pro but
     not sent: the engine plays Complex Pro with its smooth mode, and formants only matter when the pitch moves.
   - Yellow warp marker flags drawn on warped audio clips in Arrangement (arrange.js). */
(function () {
  'use strict';
  const HX = window.HX, h = HX.h;
  const W = (HX.warp = HX.warp || {});
  const H = (HX.opHandlers = HX.opHandlers || {});

  const WARP_MODES = ['Beats', 'Tones', 'Texture', 'Re-Pitch', 'Complex', 'Complex Pro'];
  const ENGINE_WARP_MODES = [
    { id: 'crisp',   label: 'Crisp',    live: 'Beats',       desc: 'drums & transients' },
    { id: 'mixed',   label: 'Mixed',    live: 'Tones',       desc: 'guitars, keys & bass' },
    { id: 'smooth',  label: 'Smooth',   live: 'Complex Pro', desc: 'vocals, pads & mixes' },
    { id: 'repitch', label: 'Re-Pitch', live: 'Re-Pitch',    desc: 'varispeed: pitch follows speed' },
  ];
  const UNBACKED_CPRO_TITLE = 'Not supported by current engine warp mode';
  const modeSupportsFormants = () => false;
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

  /* the Live name this clip shows (clip.abletonWarpMode, kept in step with the engine's mode by js/warpctl.js) */
  const liveName = (c) => (HX.warpctl && HX.warpctl.liveName ? HX.warpctl.liveName(c)
    : (c && WARP_MODES.includes(c.abletonWarpMode) ? c.abletonWarpMode : 'Beats'));
  const engineMode = (name) => (HX.warpctl && HX.warpctl.engineMode ? HX.warpctl.engineMode(name) : null) || 'smooth';

  function ensureWarpState(clip) {
    if (!clip) return null;
    if (typeof clip.warped !== 'boolean') clip.warped = false;
    if (WARP_MODES.includes(clip.warpMode)) {           /* an older page kept the Live name here: move it */
      clip.abletonWarpMode = clip.warpMode;
      clip.warpMode = engineMode(clip.warpMode);
    }
    if (typeof clip.warpFormants !== 'number' || !Number.isFinite(clip.warpFormants)) clip.warpFormants = 100;
    if (typeof clip.warpEnvelope !== 'number' || !Number.isFinite(clip.warpEnvelope)) clip.warpEnvelope = 128;
    if (!Array.isArray(clip.warpMarkers)) clip.warpMarkers = [];
    return clip;
  }

  const toSec = (b) => (HX.beatsToSec ? HX.beatsToSec(b) : b * 0.5);
  const toBeats = (s) => (HX.secToBeats ? HX.secToBeats(s) : (s * ((HX.S && HX.S.session && HX.S.session.tempo) || 120)) / 60);

  /* engine anchors: source_time is seconds into the ORIGINAL file (the region's offset in it plus the marker's beat
     in the clip), timeline_time session seconds. No markers: an unmoved anchor at each end (warped, nothing moved) */
  function markersToAnchors(clip, markers) {
    const start = (clip && clip.start) || 0;
    const rawOff = HX.warp && HX.warp.sourceOffset ? HX.warp.sourceOffset(clip) : 0;
    const off = typeof rawOff === 'number' && Number.isFinite(rawOff) ? rawOff : 0;
    const t0 = toSec(start);
    const list = (markers || []).length ? markers
      : [{ sourceBeat: 0, targetBeat: 0 }, { sourceBeat: (clip && clip.len) || 0, targetBeat: (clip && clip.len) || 0 }];
    return list.map((m) => ({
      source_time: Math.max(0, off + (toSec(start + m.sourceBeat) - t0)),
      timeline_time: toSec(start + m.targetBeat),
    }));
  }
  function anchorsToMarkers(clip, anchors) {
    if (!clip || !Array.isArray(anchors) || !anchors.length) return [];
    const start = clip.start || 0;
    const rawOff = HX.warp && HX.warp.sourceOffset ? HX.warp.sourceOffset(clip) : 0;
    const off = typeof rawOff === 'number' && Number.isFinite(rawOff) ? rawOff : 0;
    const t0 = toSec(start);
    return anchors
      .map((a) => ({
        sourceBeat: Math.round(Math.max(0, toBeats(t0 + (Number(a.source_time) - off)) - start) * 1000) / 1000,
        targetBeat: Math.round((toBeats(Number(a.timeline_time)) - start) * 1000) / 1000,
      }))
      .filter((m) => Number.isFinite(m.sourceBeat) && Number.isFinite(m.targetBeat))
      .sort((a, b) => a.sourceBeat - b.sourceBeat);
  }
  function syncClipFromAnchors(rid, anchors, opts) {
    const c = clipOf(rid);
    if (!c || c.kind !== 'audio') return;
    ensureWarpState(c);
    const list = Array.isArray(anchors) ? anchors : [];
    c.warpMarkers = anchorsToMarkers(c, list);
    if (list.length > 0) {
      c.warped = true;
    } else {
      if (opts && opts.clearFollow) c.followTempo = false;
      if (!c.followTempo && c.warpEngine !== 'render') {
        c.warped = false;
        if (!c.real) c.warpEngine = null;
      }
    }
    if (HX.arrange) HX.arrange.dirty = true;
    syncInspector(c);
    if (HX.warpctl && HX.warpctl.sync) HX.warpctl.sync(c);
  }
  function warpCall(op, c, anchorsFrom) {
    return { tool: 'region_set_warp', args: { region_id: op.key, mode: engineMode(liveName(c)), anchors: markersToAnchors(c, anchorsFrom) } };
  }
  /* after an engine step: the shared warp state read back (warp.js handles, warpctl rows, clip.warpMarkers) */
  async function readBack(op, v, r) {
    const id = (r && (r.regionId || r.region_id)) || op.key;
    const c = clipOf(id) || clipOf(op.key);
    if (r && Array.isArray(r.anchors)) {
      if (HX.warp && HX.warp.setCached) HX.warp.setCached(id, r.anchors);
    } else if (c && HX.warp && HX.warp.load) {
      await HX.warp.load(c, { force: true }).catch(() => {});
    } else if (HX.warp && HX.warp.setCached) {
      const fallback = typeof v === 'boolean' ? (v ? markersToAnchors(c, c && c.warpMarkers) : []) : (v && v.length ? markersToAnchors(c, v) : []);
      HX.warp.setCached(id, fallback);
    }
    if (c && HX.warpctl && HX.warpctl.read) { c.warpRead = false; await HX.warpctl.read(c).catch(() => {}); if (HX.warpctl.sync) HX.warpctl.sync(c); }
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
    const markersBefore = cloneMarkers(clip.warpMarkers);
    return HX.commit((next ? 'Enable warp: ' : 'Disable warp: ') + (clip.name || clip.id), [
      { trackId: trackIdOf(clip), param: 'warpToggle', key: clip.id, before: clip.warped, after: next, markersBefore },
    ]);
  }

  /* a Live name: through js/warpctl.js (the engine's region_set_warp_mode, one step) when the clip is warped live;
     otherwise only the name the clip keeps (the engine mode follows when the clip is warped) */
  function setMode(clip, mode) {
    if (!clip || !WARP_MODES.includes(mode)) return;
    ensureWarpState(clip);
    const before = liveName(clip);
    if (before === mode) return;
    const f = HX.findClip && HX.findClip(clip.id);
    if (HX.warpctl && HX.warpctl.setMode && f && (clip.warped || clip.followTempo || clip.warpEngine === 'live')
        && clip.warpEngine !== 'render') { const r = HX.warpctl.setMode(f.track, clip, mode); syncInspector(clip); return r; }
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
      let anchors = [];
      if (c.warped) {
        if (!c.warpMarkers.length && Array.isArray(op.markersBefore) && op.markersBefore.length) {
          c.warpMarkers = cloneMarkers(op.markersBefore);
        }
        anchors = markersToAnchors(c, c.warpMarkers);
        if (!c.warpMarkers.length && anchors.length) {
          c.warpMarkers = anchorsToMarkers(c, anchors);
        }
      } else {
        if (op.markersBefore === undefined && c.warpMarkers.length) op.markersBefore = cloneMarkers(c.warpMarkers);
        c.warpMarkers = [];
      }
      if (W.setCached) W.setCached(op.key, anchors, { skipClipSync: true });
      if (HX.mockWarp && (!HX.mcp || !HX.mcp.connected)) {
        if (anchors.length) HX.mockWarp.region_set_warp({ region_id: op.key, anchors });
        else HX.mockWarp.region_clear_warp({ region_id: op.key });
      }
      if (HX.arrange) HX.arrange.dirty = true;
      syncInspector(c);
      if (HX.warpctl && HX.warpctl.sync) HX.warpctl.sync(c);
    },
    call: (op, v) => {
      const c = clipOf(op.key);
      return v ? warpCall(op, c, c && c.warpMarkers) : { tool: 'region_clear_warp', args: { region_id: op.key } };
    },
    done: readBack,
  };

  /* the Live name of a clip that is not warped live (no engine step: the app's own history) */
  H.warpUiMode = {
    get: (op) => liveName(clipOf(op.key)),
    apply(op, v) {
      const c = clipOf(op.key);
      if (!c) return;
      ensureWarpState(c);
      c.abletonWarpMode = WARP_MODES.includes(v) ? v : 'Beats';
      if (!c.real || !(HX.mcp && HX.mcp.connected)) c.warpMode = engineMode(c.abletonWarpMode);
      syncInspector(c);
      if (HX.warpctl && HX.warpctl.sync) HX.warpctl.sync(c);
    },
    call: () => null,
  };

  /* kept with the clip (Live round trips); the engine has no formant or envelope setting: app history only */
  H.warpComplexPro = {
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
    call: () => null,
  };

  H.warpMarkers = {
    undo: 'warp markers',
    get: (op) => { const c = clipOf(op.key); return cloneMarkers(c && c.warpMarkers); },
    apply(op, v) {
      const c = clipOf(op.key);
      if (!c) return;
      ensureWarpState(c);
      c.warpMarkers = cloneMarkers(v);
      const anchors = c.warpMarkers.length ? markersToAnchors(c, c.warpMarkers) : [];
      if (!anchors.length && !c.followTempo && c.warpEngine !== 'render') {
        c.warped = false;
        if (!c.real) c.warpEngine = null;
      } else if (anchors.length) {
        c.warped = true;
      }
      if (W.setCached) W.setCached(op.key, anchors, { skipClipSync: true });
      if (HX.mockWarp && (!HX.mcp || !HX.mcp.connected)) {
        if (anchors.length) HX.mockWarp.region_set_warp({ region_id: op.key, anchors });
        else HX.mockWarp.region_clear_warp({ region_id: op.key });
      }
      if (HX.arrange) HX.arrange.dirty = true;
      syncInspector(c);
      if (HX.warpctl && HX.warpctl.sync) HX.warpctl.sync(c);
    },
    call: (op, v) => {
      const c = clipOf(op.key);
      if (!v || !v.length) {
        return { tool: 'region_set_warp', args: { region_id: op.key, mode: engineMode(liveName(c)), anchors: [] } };
      }
      return warpCall(op, c, v);
    },
    done: readBack,
  };

  /* ── Clip Inspector UI (devices.js) ── */
  let ui = null;

  function syncInspector(c) {
    if (c && c._warpReadSyncPending && c.warpRead && HX.mcp && HX.mcp.connected && c.real && W.load) {
      c._warpReadSyncPending = false;
      W.load(c, { force: true });
    }
    if (!ui || ui.clip !== c) return;
    ensureWarpState(c);
    ui.toggle.textContent = c.warped ? 'Warp On' : 'Warp Off';
    ui.toggle.setAttribute('aria-pressed', c.warped ? 'true' : 'false');
    ui.toggle.classList.toggle('on', c.warped);
    const isComplexPro = c.warped && liveName(c) === 'Complex Pro';
    const curEngMode = engineMode(liveName(c));
    const hasFormants = modeSupportsFormants(curEngMode);
    ui.cproBox.hidden = !isComplexPro;
    ui.cproBox.setAttribute('data-engine-backed', hasFormants ? 'true' : 'false');
    ui.formantsIn.disabled = !hasFormants;
    ui.envelopeIn.disabled = !hasFormants;
    ui.formantsIn.setAttribute('data-engine-backed', hasFormants ? 'true' : 'false');
    ui.envelopeIn.setAttribute('data-engine-backed', hasFormants ? 'true' : 'false');
    ui.formantsIn.setAttribute('title', hasFormants ? 'Formants %' : UNBACKED_CPRO_TITLE);
    ui.envelopeIn.setAttribute('title', hasFormants ? 'Envelope' : UNBACKED_CPRO_TITLE);
    ui.formantsIn.value = String(c.warpFormants);
    ui.formantsVal.textContent = Math.round(c.warpFormants) + '%';
    ui.envelopeIn.value = String(c.warpEnvelope);
    ui.envelopeVal.textContent = String(Math.round(c.warpEnvelope));
    if (ui.modeBtns) {
      const rendered = c.warpEngine === 'render';
      ui.modeBtns.forEach((item) => {
        const active = curEngMode === item.mode.id;
        item.btn.classList.toggle('on', active);
        item.btn.setAttribute('aria-pressed', active ? 'true' : 'false');
        item.btn.disabled = rendered;
      });
    }
    ui.markerList.textContent = '';
    const curTheme = (typeof document !== 'undefined' && document.documentElement && document.documentElement.dataset && document.documentElement.dataset.theme) || 'dark';
    const isLightTheme = curTheme === 'light' || curTheme === 'paper' || curTheme === 'session-classic';
    const chipInk = isLightTheme ? '#5c4100' : WARP_YELLOW;
    const chipBg = isLightTheme ? 'rgba(242,201,76,0.34)' : 'rgba(242,201,76,0.18)';
    const chipBorder = isLightTheme ? '#9a6b00' : WARP_YELLOW;
    c.warpMarkers.forEach((m, idx) => {
      const chip = h('span.warp-marker-chip', { style: { display: 'inline-flex', alignItems: 'center', gap: '3px', padding: '1px 5px', borderRadius: '3px', background: chipBg, border: '1px solid ' + chipBorder, color: chipInk, fontSize: '11px', marginRight: '4px' } },
        h('span', null, m.targetBeat.toFixed(2) + 'b'),
        h('button.btn.ghost', {
          type: 'button',
          'aria-label': 'Remove warp marker ' + (idx + 1),
          style: { padding: '0 2px', minWidth: 'auto', lineHeight: '1', color: chipInk },
          onclick: () => removeMarker(c, idx),
        }, '×'));
      ui.markerList.append(chip);
    });
  }

  function nextMarkerPair(c) {
    const len = Math.max(MARKER_EPS * 4, Number(c && c.len) || 4);
    const sorted = (c.warpMarkers || []).slice().sort((a, b) => a.sourceBeat - b.sourceBeat);
    const last = sorted.length ? sorted[sorted.length - 1].targetBeat : 0;
    const step = Math.max(0.5, len / 4);
    const cand = Math.min(len - MARKER_EPS, last + step);
    const tol = MARKER_EPS + 1e-4;
    const collides = (b) => sorted.some((m) => Math.abs(m.sourceBeat - b) < tol || Math.abs(m.targetBeat - b) < tol);
    if (cand > MARKER_EPS && cand < len - MARKER_EPS + 1e-6 && !collides(cand)) {
      const b = Math.round(cand * 1000) / 1000;
      return [b, b];
    }
    const srcPts = [0].concat(sorted.map((m) => m.sourceBeat), [len]);
    const tgtPts = [0].concat(sorted.map((m) => m.targetBeat), [len]);
    let bestI = 0, bestSpan = -1;
    for (let i = 0; i < tgtPts.length - 1; i++) {
      const span = Math.min(tgtPts[i + 1] - tgtPts[i], srcPts[i + 1] - srcPts[i]);
      if (span > bestSpan) { bestSpan = span; bestI = i; }
    }
    const s = Math.round(clampNum((srcPts[bestI] + srcPts[bestI + 1]) / 2, MARKER_EPS, len - MARKER_EPS) * 1000) / 1000;
    const tg = Math.round(clampNum((tgtPts[bestI] + tgtPts[bestI + 1]) / 2, MARKER_EPS, len - MARKER_EPS) * 1000) / 1000;
    return [s, tg];
  }

  function inspectorRows(t, c) {
    ui = null;
    if (!c || c.kind !== 'audio') return [];
    ensureWarpState(c);
    if (W.cache && W.cache.has && W.cache.has(c.id)) {
      const cached = W.getCached(c.id);
      c.warpMarkers = anchorsToMarkers(c, cached.anchors);
      if (cached.anchors.length) c.warped = true;
    } else if (c.warpMarkers.length && !c.real && W.setCached) {
      W.setCached(c.id, markersToAnchors(c, c.warpMarkers), { skipClipSync: true });
    }
    if (c.real && HX.warp && HX.warp.sourceOffset && HX.warp.sourceOffset(c) === null && HX.warp.readSourceOffset) HX.warp.readSourceOffset(c);
    const toggle = h('button.btn.ghost.warp-ui-toggle', {
      type: 'button',
      'aria-label': 'Warp clip',
      'data-info': 'Toggle clip warping (one undo step)',
      onclick: () => setWarped(c, !c.warped),
    });
    /* the mode is the one Mode select of the warp rows (js/warpctl.js); setMode() here goes through it */

    const formantsVal = h('span.warp-cpro-val', null, c.warpFormants + '%');
    const formantsIn = h('input.warp-cpro-formants', {
      type: 'range', min: '0', max: '100', step: '1', value: String(c.warpFormants),
      'aria-label': 'Formants %',
      'data-engine-backed': 'false',
      title: UNBACKED_CPRO_TITLE,
      disabled: !modeSupportsFormants(engineMode(liveName(c))),
      oninput: () => { formantsVal.textContent = formantsIn.value + '%'; },
      onchange: () => setComplexProParams(c, { formants: Number(formantsIn.value) }),
    });
    const envelopeVal = h('span.warp-cpro-val', null, String(c.warpEnvelope));
    const envelopeIn = h('input.warp-cpro-envelope', {
      type: 'range', min: '8', max: '256', step: '1', value: String(c.warpEnvelope),
      'aria-label': 'Envelope',
      'data-engine-backed': 'false',
      title: UNBACKED_CPRO_TITLE,
      disabled: !modeSupportsFormants(engineMode(liveName(c))),
      oninput: () => { envelopeVal.textContent = envelopeIn.value; },
      onchange: () => setComplexProParams(c, { envelope: Number(envelopeIn.value) }),
    });
    const cproBadge = h('span.warp-cpro-badge', {
      'data-engine-backed': 'false',
      title: UNBACKED_CPRO_TITLE,
    }, UNBACKED_CPRO_TITLE);
    const cproBox = h('div.warp-complex-pro', { hidden: !(c.warped && liveName(c) === 'Complex Pro'),
      'data-engine-backed': 'false',
      title: UNBACKED_CPRO_TITLE,
      'data-info': 'Complex Pro · Formants and Envelope are not supported by current engine warp mode (HypnoMix Studio plays Complex Pro with its Smooth engine mode)' },
      h('label', { title: UNBACKED_CPRO_TITLE }, 'Formants ', formantsIn, ' ', formantsVal),
      h('label', { title: UNBACKED_CPRO_TITLE }, 'Envelope ', envelopeIn, ' ', envelopeVal),
      cproBadge);

    const markerList = h('span.warp-marker-list');
    const addBtn = h('button.btn.ghost.sm.warp-add-marker', {
      type: 'button',
      'aria-label': 'Add warp marker',
      'data-info': 'Add a yellow warp marker to this clip',
      onclick: () => {
        const [sb, tb] = nextMarkerPair(c);
        addMarker(c, sb, tb);
      },
    }, '+ Marker');

    const modeBtns = ENGINE_WARP_MODES.map((m) => {
      const btn = h('button.btn.ghost.sm.warp-engine-mode-btn', {
        type: 'button',
        'data-engine-mode': m.id,
        'data-engine-backed': 'true',
        'aria-pressed': 'false',
        title: 'Engine warp mode: ' + m.label + ' (' + m.desc + ')',
        onclick: () => setMode(c, m.live),
      }, m.label);
      return { mode: m, btn };
    });
    const engineModesWrap = h('div.warp-engine-modes', {
      role: 'group',
      'aria-label': 'Engine warp modes',
      'data-engine-backed': 'true',
      style: { display: 'inline-flex', alignItems: 'center', gap: '3px' },
    }, ...modeBtns.map((x) => x.btn));

    const ctrlWrap = h('div.warp-ui-controls', { style: { display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '6px' } },
      toggle, addBtn, cproBox, markerList, engineModesWrap);

    ui = { clip: c, toggle, cproBox, formantsIn, formantsVal, envelopeIn, envelopeVal, markerList, modeBtns };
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

  if (HX.on) {
    HX.on('param', (op) => {
      if (!op || op.param !== 'regionFollow') return;
      const c = clipOf(op.key);
      if (!c || c.kind !== 'audio') return;
      ensureWarpState(c);
      if (HX.mcp && HX.mcp.connected && c.real) {
        c._warpReadSyncPending = true;
      } else {
        if (!c.warped && !c.followTempo) {
          c.warpMarkers = [];
          if (W.setCached) W.setCached(c.id, [], { skipClipSync: true });
          if (HX.mockWarp) HX.mockWarp.region_clear_warp({ region_id: c.id });
        } else if (W.cache && W.cache.has && W.cache.has(c.id)) {
          c.warpMarkers = anchorsToMarkers(c, W.getCached(c.id).anchors);
        } else if (c.warpMarkers.length && W.setCached) {
          W.setCached(c.id, markersToAnchors(c, c.warpMarkers), { skipClipSync: true });
        }
        syncInspector(c);
      }
    });
  }

  Object.assign(W, {
    WARP_MODES,
    ENGINE_WARP_MODES,
    modeSupportsFormants,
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
    syncInspector,
    markersToAnchors,
    anchorsToMarkers,
    _syncClipFromAnchors: syncClipFromAnchors,
    drawArrangeFlags,
  });
})();
