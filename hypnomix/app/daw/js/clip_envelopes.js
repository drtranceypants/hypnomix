/* HypnoDAW · Ableton Live 12 style Clip Envelopes / Per-Clip Modulation.
   Per-clip envelope data model:
     clip.envelopes[target] = { linked: true, lengthBeats: 4, shape: 's_curve'|'linear', points: [{ beat, value }] }
   Supports built-in targets (gain, pan, transpose), extra clip targets (filter, modulation),
   and track device parameters (dev:<deviceIndex>:<paramIndex>), Linked vs. Unlinked independent loop length,
   S-curve default interpolation for Gain/Volume (Linear selectable), full Ableton range (-48 to +12 dB),
   breakpoint add/move/delete/clear, evalAt(env, beat), and single-step undo via HX.commit
   (wiring gain envelopes to region_set_envelope when the engine is connected). */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX) return;

  const BUILTIN_TARGETS = [
    { id: 'gain',      label: 'Clip Gain',  short: 'Gain',  min: -48, max: 12,  def: 0, unit: 'dB', step: 0.1 },
    { id: 'pan',       label: 'Clip Pan',   short: 'Pan',   min: -1,  max: 1,   def: 0, unit: '',   step: 0.01 },
    { id: 'transpose', label: 'Transpose',  short: 'Trans', min: -24, max: 24,  def: 0, unit: 'st', step: 1 },
  ];

  const EXTRA_TARGETS = [
    { id: 'filter',     label: 'Filter Cutoff', short: 'Filter', min: 20, max: 20000, def: 12000, unit: 'Hz', step: 10 },
    { id: 'modulation', label: 'Modulation',    short: 'Mod',    min: 0,  max: 100,   def: 0,     unit: '%',  step: 1 },
  ];

  const MIN_LEN = 0.25;
  const MAX_LEN = 256;
  const SILENCE_DB = -47.9;
  const PREVIEW_ONLY_LABEL = 'Preview only: you will not hear this one';

  function hasTool(name) {
    if (!HX.mcp || !HX.mcp.connected) return false;
    if (typeof HX.mcp.has === 'function') return !!HX.mcp.has(name);
    if (Array.isArray(HX.mcp.tools)) return HX.mcp.tools.includes(name);
    return false;
  }

  function isLegacySub060() {
    if (!HX.mcp || !HX.mcp.connected) return false;
    const hasExplicitTools = typeof HX.mcp.has === 'function' || Array.isArray(HX.mcp.tools);
    if (!hasExplicitTools) return false;
    if (hasTool('region_set_pitch') || hasTool('region_detect_transients') || hasTool('mod_add') || hasTool('rack_add_chain')) {
      return false;
    }
    const ver = (HX.mcp.serverInfo && HX.mcp.serverInfo.version) || '';
    if (/^(?:0\.[6-9]|[1-9]\d*\.)/.test(String(ver))) return false;
    return true;
  }

  function maxGainDb() {
    return isLegacySub060() ? 6 : 12;
  }

  function maxLinearGain() {
    return isLegacySub060() ? 2.0 : 4.0;
  }

  function canWriteAutomation() {
    return !!(HX.mcp && HX.mcp.connected && typeof HX.mcp.has === 'function'
      && (HX.mcp.has('region_set_clip_envelope') || HX.mcp.has('automation_write')));
  }

  function canWriteTranspose() {
    return !!(HX.mcp && HX.mcp.connected && typeof HX.mcp.has === 'function'
      && (HX.mcp.has('region_set_clip_envelope') || HX.mcp.has('region_set_pitch')));
  }

  function isEngineBacked(targetId) {
    if (targetId === 'gain') return true;
    if (targetId === 'pan' || (typeof targetId === 'string' && targetId.indexOf('dev:') === 0)) {
      return canWriteAutomation();
    }
    if (targetId === 'transpose') return canWriteTranspose();
    if (HX.mcp && HX.mcp.connected && typeof HX.mcp.has === 'function' && HX.mcp.has('region_set_clip_envelope')) {
      return true;
    }
    return false;
  }

  function engineCapabilityLabel(targetId) {
    if (targetId === 'gain') {
      return isLegacySub060()
        ? 'Engine-backed (Gain · +6 dB max on Engine <0.6.0)'
        : 'Engine-backed (Gain · -48..+12 dB)';
    }
    if (targetId === 'pan' || (typeof targetId === 'string' && targetId.indexOf('dev:') === 0)) {
      return canWriteAutomation() ? 'Engine-backed (Clip-scoped automation)' : PREVIEW_ONLY_LABEL;
    }
    if (targetId === 'transpose') {
      return canWriteTranspose() ? 'Engine-backed (Clip pitch)' : PREVIEW_ONLY_LABEL;
    }
    return isEngineBacked(targetId) ? 'Engine-backed (Clip envelope)' : PREVIEW_ONLY_LABEL;
  }

  function automationControlFor(track, targetId) {
    if (targetId === 'pan') return 'pan_azimuth';
    if (typeof targetId === 'string' && targetId.indexOf('dev:') === 0) {
      const parts = targetId.split(':');
      const di = parseInt(parts[1], 10);
      const pi = parseInt(parts[2], 10);
      const d = track && Array.isArray(track.devices) ? track.devices[di] : null;
      const p = d && Array.isArray(d.params) ? d.params[pi] : null;
      if (d && p) {
        const plugIdx = d.index != null ? d.index : di;
        const paramIdx = p.realIndex != null ? p.realIndex : pi;
        return 'plugin:' + plugIdx + ':' + paramIdx;
      }
    }
    return null;
  }

  function clamp(v, lo, hi) {
    return Math.max(lo, Math.min(hi, v));
  }

  function clipLenBeats(clip) {
    const n = clip && Number(clip.len);
    return Number.isFinite(n) && n >= MIN_LEN ? n : 4;
  }

  function defaultShapeFor(targetId) {
    return targetId === 'gain' ? 's_curve' : 'linear';
  }

  function clonePoints(pts) {
    return Array.isArray(pts)
      ? pts.filter((p) => p && typeof p === 'object').map((p) => ({ beat: Number(p.beat) || 0, value: Number(p.value) || 0 }))
      : [];
  }

  function cloneEnv(env) {
    if (!env) return null;
    const out = {
      linked: env.linked !== false,
      lengthBeats: clamp(Number(env.lengthBeats) || 4, MIN_LEN, MAX_LEN),
      /* sorted: the editor draws handles from sorted points, so move/delete by index must use the same order
         (an imported envelope stored out of order used to drag or delete the wrong point) */
      points: sortPoints(env.points),
    };
    if (env.shape === 's_curve' || env.shape === 'linear') out.shape = env.shape;
    return out;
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

  function uiTargetsFor(track, clip) {
    const base = BUILTIN_TARGETS.map((t) => Object.assign({}, t));
    const extra = EXTRA_TARGETS.map((t) => Object.assign({}, t));
    const devs = targetsFor(track, clip).slice(BUILTIN_TARGETS.length);
    const all = base.concat(extra, devs);
    /* a clip of the open song: only what this engine really plays, and an envelope drawn earlier, so it can be seen and cleared */
    if (!(HX.mcp && HX.mcp.connected && clip && clip.real)) return all;
    return all.filter((x) => { const e = get(clip, x.id); return isEngineBacked(x.id) || !!(e && e.points && e.points.length); });
  }

  function targetSpec(track, clip, targetId) {
    const all = uiTargetsFor(track, clip);
    return all.find((x) => x.id === targetId) || BUILTIN_TARGETS[0];
  }

  function get(clip, targetId) {
    if (!clip || !clip.envelopes || !targetId) return null;
    return clip.envelopes[targetId] || null;
  }

  function ensure(clip, targetId) {
    if (!clip) return { linked: true, lengthBeats: 4, shape: defaultShapeFor(targetId), points: [] };
    if (!clip.envelopes || typeof clip.envelopes !== 'object') clip.envelopes = {};
    if (!clip.envelopes[targetId]) {
      clip.envelopes[targetId] = {
        linked: true,
        lengthBeats: clipLenBeats(clip),
        shape: defaultShapeFor(targetId),
        points: [],
      };
    }
    return clip.envelopes[targetId];
  }

  function effectiveShape(env, targetId) {
    if (env && (env.shape === 's_curve' || env.shape === 'linear')) return env.shape;
    return defaultShapeFor(targetId);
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

  function setShape(env, shape, clip) {
    const next = cloneEnv(env) || { linked: true, lengthBeats: clipLenBeats(clip), points: [] };
    next.shape = shape === 'linear' ? 'linear' : 's_curve';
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

  /* Evaluate envelope at beat. Unlinked envelopes wrap beat modulo lengthBeats.
     Uses smooth raised-cosine S-curve when env.shape === 's_curve', linear otherwise. */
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
    const useSCurve = env.shape === 's_curve';
    for (let i = 0; i < pts.length - 1; i++) {
      const a = pts[i], c = pts[i + 1];
      if (b >= a.beat && b <= c.beat) {
        const span = c.beat - a.beat;
        if (span <= 1e-9) return c.value;
        const frac = (b - a.beat) / span;
        const shaped = useSCurve ? (1 - Math.cos(Math.PI * frac)) / 2 : frac;
        return a.value + (c.value - a.value) * shaped;
      }
    }
    return last.value;
  }

  /* Convert a gain clip envelope to engine region_set_envelope points: [[sample, linearGain], ...].
     Supports full -48..+12 dB (0..4.0 linear) on Engine 0.6.0; safely clamps to +6 dB (2.0 linear) on <0.6.0 engines. */
  function toEnginePoints(env, clip) {
    if (!env || !Array.isArray(env.points) || !env.points.length) return [];
    const sr = (HX.S && HX.S.session && HX.S.session.sampleRate) || 48000;
    const beatsToSec = HX.beatsToSec || ((b) => (b * 60) / ((HX.S && HX.S.session && HX.S.session.tempo) || 120));
    const dbToGain = HX.dbToGain || ((db) => Math.pow(10, db / 20));
    const maxLin = maxLinearGain();
    const gainOf = (db) => (db <= SILENCE_DB ? 0 : Math.min(maxLin, Math.round(dbToGain(db) * 1000000) / 1000000));
    const len = clipLenBeats(clip);
    const pts = sortPoints(env.points);
    if (env.linked !== false) {
      return pts.map((p) => [
        Math.max(0, Math.round(beatsToSec(clamp(p.beat, 0, len)) * sr)),
        gainOf(p.value),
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
          gainOf(pts[i].value),
        ]);
      }
    }
    return out;
  }

  /* Convert a non-gain clip envelope into clip-scoped session-time points for automation_write */
  function toSessionAutomationPoints(env, clip, targetId) {
    if (!env || !Array.isArray(env.points) || !env.points.length || !clip) return [];
    const beatsToSec = HX.beatsToSec || ((b) => (b * 60) / ((HX.S && HX.S.session && HX.S.session.tempo) || 120));
    const startBeat = Number(clip.start) || 0;
    const len = clipLenBeats(clip);
    const pts = sortPoints(env.points);
    const mapVal = (val) => {
      /* pan_azimuth in engine automation_write uses 0..1 (0 = L, 0.5 = C, 1 = R) */
      if (targetId === 'pan') return Math.round(((clamp(val, -1, 1) + 1) * 0.5) * 10000) / 10000;
      return val;
    };
    if (env.linked !== false) {
      return pts.map((p) => ({
        time: Math.max(0, Math.round(beatsToSec(startBeat + clamp(p.beat, 0, len)) * 10000) / 10000),
        value: mapVal(p.value),
      }));
    }
    const L = effectiveLength(env, clip);
    const out = [];
    const reps = Math.max(1, Math.ceil(len / L));
    for (let r = 0; r < reps; r++) {
      const off = r * L;
      for (let i = 0; i < pts.length; i++) {
        const b = off + pts[i].beat;
        if (b > len + 1e-6) break;
        out.push({
          time: Math.max(0, Math.round(beatsToSec(startBeat + clamp(b, 0, len)) * 10000) / 10000),
          value: mapVal(pts[i].value),
        });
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
      const f = HX.findClip && HX.findClip(op.key);
      const clip = f && f.clip;
      const track = f && f.track;
      if (op.target === 'gain') {
        if (!HX.mcp || !HX.mcp.connected || !clip || !clip.real) {
          if (HX.log) HX.log('mock', 'region_set_envelope ' + JSON.stringify({ region_id: op.key, target: op.target, points: toEnginePoints(v, clip) }));
          return Promise.resolve();
        }
        if (HX.mcp.has && !HX.mcp.has('region_set_envelope')) return Promise.resolve();
        return HX.mcp.call('region_set_envelope', {
          region_id: op.key,
          points: toEnginePoints(v, clip),
        });
      }
      /* Non-gain clip envelopes on Engine 0.6.0+ (gated on explicit HX.mcp.has capability) */
      if (!HX.mcp || !HX.mcp.connected || !clip || !clip.real || typeof HX.mcp.has !== 'function') {
        return Promise.resolve();
      }
      if (HX.mcp.has('region_set_clip_envelope')) {
        return HX.mcp.call('region_set_clip_envelope', {
          region_id: op.key,
          target: op.target,
          linked: v ? v.linked !== false : true,
          length_beats: v ? effectiveLength(v, clip) : clipLenBeats(clip),
          shape: effectiveShape(v, op.target),
          points: (v && Array.isArray(v.points)) ? v.points : [],
        });
      }
      if (op.target === 'transpose' && HX.mcp.has('region_set_pitch')) {
        const pts = (v && Array.isArray(v.points)) ? v.points : [];
        const avgSt = pts.length ? (pts.reduce((s, p) => s + Number(p.value || 0), 0) / pts.length) : 0;
        const st = clamp(Math.round(avgSt), -48, 48);
        const ct = clamp(Math.round((avgSt - st) * 100), -50, 50);
        return HX.mcp.call('region_set_pitch', { region_id: op.key, semitones: st, cents: ct });
      }
      const ctrl = automationControlFor(track, op.target);
      if (ctrl && track && track.id && HX.mcp.has('automation_write')) {
        const beatsToSec = HX.beatsToSec || ((b) => (b * 60) / ((HX.S && HX.S.session && HX.S.session.tempo) || 120));
        const startSec = Math.max(0, beatsToSec(Number(clip.start) || 0));
        const endSec = Math.max(startSec + 0.01, beatsToSec((Number(clip.start) || 0) + clipLenBeats(clip)));
        const pts = toSessionAutomationPoints(v, clip, op.target);
        return HX.mcp.call('automation_write', {
          track_id: String(track.id),
          control: ctrl,
          mode: 'replace-range',
          start: startSec,
          end: endSec,
          guard: true,
          curve: effectiveShape(v, op.target) === 's_curve' ? 's_curve' : 'linear',
          points: pts,
        });
      }
      return Promise.resolve();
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
    if (spec && spec.id === 'gain' && n <= SILENCE_DB) return '-∞ dB';
    const s = Math.abs(spec.step) >= 1 ? String(Math.round(n)) : n.toFixed(1);
    const signed = (spec && spec.id === 'gain' && n > 0) ? ('+' + s) : s;
    return spec.unit ? (signed + ' ' + spec.unit) : signed;
  }

  function fmtBeatBbt(b, c) {
    const beats = Math.max(0, Number(b) || 0);
    if (HX.bbtInClip) return HX.bbtInClip(c && c.start, beats);
    const bar = Math.floor(beats / 4) + 1;
    const rem = beats - Math.floor(beats / 4) * 4;
    const beat = Math.floor(rem) + 1;
    const sixt = Math.floor((rem - Math.floor(rem)) * 4) + 1;
    return bar + '.' + beat + '.' + sixt;
  }

  function presetPoints(kind, spec, len) {
    const lo = spec.id === 'gain' ? spec.min : spec.min;
    const mid = spec.def;
    const hi = spec.id === 'gain' ? 0 : spec.max;
    if (kind === 'fade_in') {
      const end = clamp(Math.min(2, len * 0.35), 0.25, Math.max(0.25, len * 0.8));
      return [{ beat: 0, value: lo }, { beat: Math.round(end * 100) / 100, value: hi }, { beat: len, value: hi }];
    }
    if (kind === 'fade_out') {
      const start = clamp(len - Math.min(2, len * 0.35), 0.1, Math.max(0.1, len - 0.25));
      return [{ beat: 0, value: hi }, { beat: Math.round(start * 100) / 100, value: hi }, { beat: len, value: lo }];
    }
    if (kind === 'pump') {
      const dip = spec.id === 'gain' ? -18 : spec.min;
      const top = spec.id === 'gain' ? 0 : spec.max;
      const pts = [];
      const beats = Math.min(16, Math.max(1, Math.ceil(len)));
      for (let i = 0; i < beats; i++) {
        if (i >= len - 0.05) break;
        pts.push({ beat: i, value: dip });
        const rise = Math.min(len, i + 0.65);
        if (rise > i + 0.05) pts.push({ beat: Math.round(rise * 100) / 100, value: top });
      }
      if (!pts.length || pts[pts.length - 1].beat < len - 0.02) pts.push({ beat: len, value: top });
      return pts;
    }
    if (kind === 'sine') {
      const pts = [];
      const steps = 16;
      const amp = (hi - lo) * 0.4;
      const center = spec.id === 'gain' ? -6 : mid;
      for (let i = 0; i <= steps; i++) {
        const b = Math.round(((i / steps) * len) * 1000) / 1000;
        const v = clamp(center + Math.sin((i / steps) * Math.PI * 2) * amp, spec.min, spec.max);
        pts.push({ beat: b, value: Math.round(v * 1000) / 1000 });
      }
      return pts;
    }
    if (kind === 'tri') {
      const lowV = spec.id === 'gain' ? -18 : lo;
      return [
        { beat: 0, value: lowV },
        { beat: Math.round((len * 0.5) * 1000) / 1000, value: hi },
        { beat: len, value: lowV },
      ];
    }
    if (kind === 'ramp_up') {
      const lowV = spec.id === 'gain' ? -24 : lo;
      return [{ beat: 0, value: lowV }, { beat: len, value: hi }];
    }
    if (kind === 'ramp_down') {
      const lowV = spec.id === 'gain' ? -24 : lo;
      return [{ beat: 0, value: hi }, { beat: len, value: lowV }];
    }
    if (kind === 'step') {
      const lowV = spec.id === 'gain' ? -18 : lo;
      const beats = Math.min(16, Math.max(2, Math.round(len * 2)));
      const pts = [];
      for (let i = 0; i < beats; i++) {
        const b0 = Math.round(((i / beats) * len) * 1000) / 1000;
        const b1 = Math.round((((i + 0.96) / beats) * len) * 1000) / 1000;
        const val = (i % 2 === 0) ? hi : lowV;
        pts.push({ beat: b0, value: val });
        if (b1 > b0 && b1 <= len) pts.push({ beat: b1, value: val });
      }
      return pts;
    }
    return [{ beat: 0, value: mid }, { beat: len, value: mid }];
  }

  let _clipEnvClipboard = null;

  /* ── Ableton-style Clip Envelope UI section in Clip Inspector Env tab ── */
  function mount(container, track, clip) {
    if (!container || !clip || typeof document === 'undefined') return null;
    const h = HX.h;
    const targets = uiTargetsFor(track, clip);
    let activeTarget = selectedTargetByClip[clip.id] || 'gain';
    if (!targets.some((x) => x.id === activeTarget)) activeTarget = targets[0].id;
    selectedTargetByClip[clip.id] = activeTarget;
    let snapBeatOn = false;

    const SVG_NS = 'http://www.w3.org/2000/svg';
    const W = 280, H = 96, PAD_X = 8, PAD_Y = 8;

    const sec = h('div.clip-env-sec', {
      'aria-label': 'Clip envelopes',
      'data-clip-id': clip.id,
      'data-engine-backed': isEngineBacked(activeTarget) ? 'true' : 'false',
    });

    /* Quick Ableton-style target pills: Gain / Pan / Trans / Filter / Mod */
    const quickIds = ['gain', 'pan', 'transpose', 'filter', 'modulation'];
    const pillBtns = [];
    const pillRow = h('div.clip-env-pills', { role: 'tablist', 'aria-label': 'Clip envelope target quick buttons' },
      ...quickIds.map((id) => {
        const tg = targets.find((x) => x.id === id);
        if (!tg) return null;
        const backed = isEngineBacked(id);
        const b = h('button.btn.sm.clip-env-pill' + (activeTarget === id ? '.on' : ''), {
          type: 'button',
          role: 'tab',
          'data-env-target': id,
          'data-engine-backed': backed ? 'true' : 'false',
          title: backed ? tg.label : PREVIEW_ONLY_LABEL,
          'aria-selected': String(activeTarget === id),
          onclick: () => {
            activeTarget = id;
            selectedTargetByClip[clip.id] = id;
            sel.value = id;
            renderEditor();
          },
        }, tg.short || tg.label);
        pillBtns.push(b);
        return b;
      }));

    const engineBadge = h('span.clip-env-badge', {
      role: 'status',
      'data-engine-backed': isEngineBacked(activeTarget) ? 'true' : 'false',
      hidden: isEngineBacked(activeTarget),
      title: PREVIEW_ONLY_LABEL,
    }, PREVIEW_ONLY_LABEL);

    const sel = h('select.clip-env-target', {
      'aria-label': 'Clip envelope target',
      'data-info': 'Choose what the line you draw changes while this clip plays: its volume, its pan, its pitch or a control of an effect on the track',
      onchange: (e) => {
        activeTarget = e.target.value;
        selectedTargetByClip[clip.id] = activeTarget;
        renderEditor();
      },
    }, ...targets.map((tg) => h('option', {
      value: tg.id,
      selected: tg.id === activeTarget,
      'data-engine-backed': isEngineBacked(tg.id) ? 'true' : 'false',
    }, tg.label)));

    const setCurveShape = (sh) => {
      const cur = ensure(clip, activeTarget);
      const next = setShape(cur, sh, clip);
      commit(track, clip, activeTarget, next, 'Set clip envelope curve (' + (sh === 's_curve' ? 'S-curve' : 'Linear') + ') · ' + clip.name);
      renderEditor();
    };

    const sCurveBtn = h('button.btn.sm.clip-env-shape.on', {
      type: 'button',
      'aria-pressed': 'true',
      'data-info': 'Smooth S-curve interpolation (default for musical Volume/Gain transitions)',
      onclick: () => setCurveShape('s_curve'),
    }, 'S-curve');

    const linBtn = h('button.btn.sm.clip-env-linear', {
      type: 'button',
      'aria-pressed': 'false',
      'data-info': 'Linear straight-line interpolation between breakpoints',
      onclick: () => setCurveShape('linear'),
    }, 'Linear');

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

    const snapBtn = h('button.btn.sm.clip-env-snap', {
      type: 'button',
      'aria-pressed': 'false',
      'data-info': 'Snap envelope breakpoints to 1/4-beat grid',
      onclick: () => {
        snapBeatOn = !snapBeatOn;
        snapBtn.classList.toggle('on', snapBeatOn);
        snapBtn.setAttribute('aria-pressed', String(snapBeatOn));
      },
    }, 'Snap');

    const lenInput = h('input.clip-env-len', {
      type: 'number',
      min: String(MIN_LEN),
      max: String(MAX_LEN),
      step: '0.25',
      'aria-label': 'Unlinked envelope length in beats',
      'data-info': 'Independent envelope loop length in beats (when Unlinked)',
      onchange: (e) => {
        const cur = ensure(clip, activeTarget);
        const want = parseFloat(e.target.value);
        /* a cleared field used to collapse the loop to the minimum and squash every point into it */
        if (!Number.isFinite(want) || want <= 0) { renderEditor(); return; }
        const next = setLengthBeats(cur, want);
        commit(track, clip, activeTarget, next, 'Set clip envelope length · ' + clip.name);
        renderEditor();
      },
    });
    const lenWrap = h('label.clip-env-len-wrap', null, 'Len ', lenInput, ' bt');

    const applyPreset = (kind, label) => {
      const spec = targetSpec(track, clip, activeTarget);
      const cur = ensure(clip, activeTarget);
      const len = effectiveLength(cur, clip);
      const next = cloneEnv(cur);
      next.shape = effectiveShape(cur, activeTarget);
      next.points = presetPoints(kind, spec, len);
      commit(track, clip, activeTarget, next, label + ' · ' + clip.name);
      renderEditor();
    };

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

    const copyBtn = h('button.btn.sm.clip-env-copy', {
      type: 'button',
      'data-info': 'Copy current clip envelope points to clipboard',
      onclick: () => {
        const cur = get(clip, activeTarget);
        if (!cur || !cur.points || !cur.points.length) {
          HX.toast && HX.toast('No envelope points to copy');
          return;
        }
        _clipEnvClipboard = cloneEnv(cur);
        HX.toast && HX.toast('Copied ' + activeTarget + ' envelope (' + cur.points.length + ' pts)');
      },
    }, 'Copy');

    const pasteBtn = h('button.btn.sm.clip-env-paste', {
      type: 'button',
      'data-info': 'Paste copied clip envelope into this clip & target (undoable)',
      onclick: () => {
        if (!_clipEnvClipboard || !_clipEnvClipboard.points || !_clipEnvClipboard.points.length) {
          HX.toast && HX.toast('Copy a clip envelope first');
          return;
        }
        const spec = targetSpec(track, clip, activeTarget);
        const cur = ensure(clip, activeTarget);
        const len = effectiveLength(cur, clip);
        const next = cloneEnv(cur);
        next.shape = _clipEnvClipboard.shape || cur.shape || 'linear';
        next.points = sortPoints((_clipEnvClipboard.points || []).map((pt) => {
          const rawB = Number(pt.beat);
          const rawV = Number(pt.value);
          return {
            beat: clamp(Number.isFinite(rawB) ? rawB : 0, 0, len),
            value: clamp(Number.isFinite(rawV) ? rawV : spec.def, spec.min, spec.max),
          };
        }));
        commit(track, clip, activeTarget, next, 'Paste clip envelope · ' + clip.name);
        renderEditor();
        HX.toast && HX.toast('Pasted envelope (' + next.points.length + ' pts)');
      },
    }, 'Paste');

    const controls = h('div.clip-env-ctrls', null, sel, sCurveBtn, linBtn, snapBtn, linkBtn, lenWrap);
    const presetRow = h('div.clip-env-ctrls.clip-env-presets', null,
      h('button.btn.sm', { type: 'button', onclick: () => applyPreset('fade_in', 'Fade In envelope') }, 'Fade In'),
      h('button.btn.sm', { type: 'button', onclick: () => applyPreset('fade_out', 'Fade Out envelope') }, 'Fade Out'),
      h('button.btn.sm', { type: 'button', onclick: () => applyPreset('pump', 'Pump 1/4 envelope') }, 'Pump 1/4'),
      h('button.btn.sm', { type: 'button', onclick: () => applyPreset('sine', 'Sine wave envelope') }, 'Sine'),
      h('button.btn.sm', { type: 'button', onclick: () => applyPreset('tri', 'Triangle envelope') }, 'Tri'),
      h('button.btn.sm', { type: 'button', onclick: () => applyPreset('ramp_up', 'Ramp Up envelope') }, 'Ramp ↑'),
      h('button.btn.sm', { type: 'button', onclick: () => applyPreset('ramp_down', 'Ramp Down envelope') }, 'Ramp ↓'),
      h('button.btn.sm', { type: 'button', onclick: () => applyPreset('step', 'Step gate envelope') }, 'Step'),
      copyBtn,
      pasteBtn,
      clearBtn);

    const svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('class', 'clip-env-svg');
    svg.setAttribute('viewBox', '0 0 ' + W + ' ' + H);
    svg.setAttribute('width', String(W));
    svg.setAttribute('height', String(H));
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', 'Clip envelope editor (click or double-click to add breakpoint, drag to move, Shift-drag for fine precision, double-click a point to delete)');

    const readout = h('div.clip-env-readout.mono', null, '');
    sec.append(pillRow, engineBadge, controls, svg, presetRow, readout);
    container.append(sec);

    let dragState = null;
    let activeDragCleanup = null;
    let suppressNextClick = false;

    function beatToX(b, len) {
      return PAD_X + (clamp(b, 0, len) / len) * (W - PAD_X * 2);
    }
    function xToBeat(x, len, bypassSnap) {
      const raw = clamp((x - PAD_X) / (W - PAD_X * 2), 0, 1) * len;
      if (!snapBeatOn || bypassSnap) return raw;
      return clamp(Math.round(raw / 0.25) * 0.25, 0, len);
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

    function buildCurveCoords(pts, len, spec, useSCurve) {
      const coords = [];
      if (!pts.length) return coords;
      coords.push([beatToX(0, len), valToY(pts[0].value, spec)]);
      coords.push([beatToX(pts[0].beat, len), valToY(pts[0].value, spec)]);
      for (let i = 0; i < pts.length - 1; i++) {
        const a = pts[i], b = pts[i + 1];
        if (useSCurve && Math.abs(b.value - a.value) > 1e-6 && b.beat > a.beat + 1e-6) {
          const steps = 14;
          for (let k = 1; k <= steps; k++) {
            const f = k / steps;
            const beat = a.beat + (b.beat - a.beat) * f;
            const val = a.value + (b.value - a.value) * (1 - Math.cos(Math.PI * f)) / 2;
            coords.push([beatToX(beat, len), valToY(val, spec)]);
          }
        } else {
          coords.push([beatToX(b.beat, len), valToY(b.value, spec)]);
        }
      }
      coords.push([beatToX(len, len), valToY(pts[pts.length - 1].value, spec)]);
      return coords;
    }

    function renderEditor(previewEnv, activePt) {
      const spec = targetSpec(track, clip, activeTarget);
      const env = previewEnv || get(clip, activeTarget) || { linked: true, lengthBeats: clipLenBeats(clip), shape: defaultShapeFor(activeTarget), points: [] };
      const shape = effectiveShape(env, activeTarget);
      const isSCurve = shape === 's_curve';
      const len = effectiveLength(env, clip);
      const pts = sortPoints(env.points);

      const backed = isEngineBacked(activeTarget);
      const capLabel = engineCapabilityLabel(activeTarget);
      sec.setAttribute('data-engine-backed', backed ? 'true' : 'false');
      sec.setAttribute('data-gain-cap', String(maxGainDb()));
      engineBadge.setAttribute('data-engine-backed', backed ? 'true' : 'false');
      engineBadge.classList.toggle('is-preview', !backed);
      engineBadge.hidden = backed;
      engineBadge.textContent = capLabel;
      engineBadge.setAttribute('title', capLabel);

      pillBtns.forEach((b) => {
        const on = b.dataset.envTarget === activeTarget;
        b.classList.toggle('on', on);
        b.setAttribute('aria-selected', String(on));
      });
      sCurveBtn.classList.toggle('on', isSCurve);
      sCurveBtn.setAttribute('aria-pressed', String(isSCurve));
      linBtn.classList.toggle('on', !isSCurve);
      linBtn.setAttribute('aria-pressed', String(!isSCurve));

      linkBtn.textContent = env.linked !== false ? 'Linked' : 'Unlinked';
      linkBtn.classList.toggle('on', env.linked === false);
      linkBtn.setAttribute('aria-pressed', String(env.linked === false));
      lenInput.value = String(Math.round(len * 100) / 100);
      lenInput.disabled = env.linked !== false;
      lenWrap.style.opacity = env.linked !== false ? '0.55' : '1';
      clearBtn.disabled = !pts.length;
      if (activePt) {
        readout.textContent = fmtVal(activePt.value, spec) + ' · ' + fmtBeatBbt(activePt.beat, clip);
      } else {
        readout.textContent = pts.length
          ? (pts.length + ' pt' + (pts.length === 1 ? '' : 's') + ' · ' + (isSCurve ? 'S-curve' : 'Linear') + ' · ' + (env.linked !== false ? 'Linked' : ('Loop ' + len + ' bt')))
          : 'Click graph to add points · Shift-drag fine · dbl-click point to delete';
      }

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

      /* Curve + subtle fill */
      if (pts.length) {
        const coords = buildCurveCoords(pts, len, spec, isSCurve);
        const polyStr = coords.map((c) => c[0].toFixed(1) + ',' + c[1].toFixed(1)).join(' ');
        const fillPts = (PAD_X + ',' + (H - PAD_Y) + ' ') + polyStr + (' ' + (W - PAD_X) + ',' + (H - PAD_Y));
        svg.appendChild(elSvg('polygon', { points: fillPts, class: 'clip-env-fill' }));
        svg.appendChild(elSvg('polyline', { points: polyStr, class: 'clip-env-line', fill: 'none' }));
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
        title.textContent = fmtBeatBbt(p.beat, clip) + ' · ' + fmtVal(p.value, spec);
        dot.appendChild(title);

        dot.addEventListener('pointerdown', (e) => {
          e.stopPropagation();
          if (activeDragCleanup) activeDragCleanup();
          const baseEnv = cloneEnv(env);
          baseEnv.shape = shape;
          dragState = {
            idx,
            env: baseEnv,
            preview: cloneEnv(baseEnv),
            startY: svgCoords(e).y,
            startVal: p.value,
            moved: false,
          };
          const onMove = (ev) => {
            if (!dragState) return;
            ev.stopPropagation();
            const pt = svgCoords(ev);
            const nb = xToBeat(pt.x, len, ev.metaKey || ev.ctrlKey || ev.altKey);
            let nv;
            if (ev.shiftKey) {
              const dy = dragState.startY - pt.y;
              const range = spec.max - spec.min;
              nv = clamp(dragState.startVal + (dy / ((H - PAD_Y * 2) * 5)) * range, spec.min, spec.max);
            } else {
              nv = yToVal(pt.y, spec);
            }
            dragState.moved = true;
            dragState.preview = movePoint(dragState.env, dragState.idx, nb, nv, spec, clip);
            renderEditor(dragState.preview, { beat: nb, value: nv });
          };
          const cleanup = () => {
            window.removeEventListener('pointermove', onMove);
            window.removeEventListener('pointerup', onUp);
            window.removeEventListener('pointercancel', onCancel);
            activeDragCleanup = null;
          };
          const onUp = (ev) => {
            cleanup();
            if (!dragState) return;
            ev.stopPropagation();
            const moved = dragState.moved;
            const finalEnv = dragState.preview;
            dragState = null;
            /* a plain click (no move) must not rebuild the handles: replacing the dot under the cursor
               broke double-click-to-delete and let the click land on the canvas as a new point */
            if (!moved) return;
            suppressNextClick = true;
            setTimeout(() => { suppressNextClick = false; }, 0);
            commit(track, clip, activeTarget, finalEnv, 'Move clip envelope point · ' + clip.name);
            renderEditor();
          };
          const onCancel = () => {
            cleanup();
            if (!dragState) return;
            const moved = dragState.moved;
            dragState = null;
            if (moved) renderEditor();   /* drop the preview, back to the committed envelope */
          };
          activeDragCleanup = cleanup;
          window.addEventListener('pointermove', onMove);
          window.addEventListener('pointerup', onUp);
          window.addEventListener('pointercancel', onCancel);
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
      if (suppressNextClick) { suppressNextClick = false; return; }
      if (e.target && e.target.getAttribute && e.target.getAttribute('data-idx') !== null) return;
      const spec = targetSpec(track, clip, activeTarget);
      const cur = ensure(clip, activeTarget);
      const len = effectiveLength(cur, clip);
      const pt = svgCoords(e);
      const b = xToBeat(pt.x, len, e.metaKey || e.ctrlKey || e.altKey);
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
    EXTRA_TARGETS,
    isEngineBacked,
    isLegacySub060,
    maxGainDb,
    maxLinearGain,
    engineCapabilityLabel,
    automationControlFor,
    targetsFor,
    uiTargetsFor,
    targetSpec,
    get,
    ensure,
    cloneEnv,
    effectiveLength,
    effectiveShape,
    setLinked,
    setShape,
    setLengthBeats,
    addPoint,
    movePoint,
    deletePoint,
    clear,
    evalAt,
    toEnginePoints,
    toSessionAutomationPoints,
    commit,
    mount,
  };
})();
