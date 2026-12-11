/* HypnoMix Studio · Live Non-Destructive Groove Pool (v1.4.0).
   Global Groove Amount (0–130%), per-clip Groove selector, per-groove Base/Quantize/Timing/Random/Velocity sliders,
   Extract Groove from Clip (MIDI or Audio), and Commit Groove (undoable write to MIDI notes or Audio warp markers). */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});
  const S = HX.S || {};
  const h = HX.h;

  const BASE_TO_BEATS = { '1/4': 1, '1/8': 0.5, '1/16': 0.25, '1/32': 0.125 };
  const MIN_LEN = 1 / 64;
  const STORAGE_KEY = 'hx_groove_pool_v1';

  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

  function swingSteps(nSteps, stepBeats, swingPct, accent, offVel) {
    const shiftFrac = clamp((swingPct - 50) / 50, -0.5, 0.75);
    const offShift = shiftFrac * stepBeats * 0.5;
    const out = [];
    for (let i = 0; i < nSteps; i++) {
      const isOff = (i % 2) === 1;
      const vScale = i % 4 === 0 ? (1 + (accent || 0)) : (isOff ? (1 + (offVel || 0)) : 1);
      out.push({
        step: i,
        timing_beats: Number((isOff ? offShift : 0).toFixed(6)),
        velocity_scale: Number(clamp(vScale, 0.25, 1.5).toFixed(4)),
      });
    }
    return out;
  }

  function customSteps(stepBeats, pairs) {
    return pairs.map((pair, idx) => ({
      step: idx,
      timing_beats: Number((pair[0] * stepBeats).toFixed(6)),
      velocity_scale: Number(clamp(pair[1], 0.25, 1.5).toFixed(4)),
    }));
  }

  function buildLibrary() {
    const lib = [];
    [50, 54, 58, 62, 66, 71, 75].forEach((pct) => {
      lib.push({
        id: 'mpc_16_' + pct,
        name: 'MPC 16 Swing ' + pct + '%',
        category: 'MPC',
        base: '1/16',
        bars: 1,
        quantize: 0,
        timing: 100,
        random: 0,
        velocity: pct > 50 ? 20 : 0,
        builtin: true,
        steps: swingSteps(16, 0.25, pct, 0.06, -0.08),
      });
    });
    lib.push(
      { id: 'sp1200_16_56', name: 'SP-1200 16th 56%', category: 'SP-1200', base: '1/16', bars: 1, quantize: 0, timing: 100, random: 4, velocity: 35, builtin: true, steps: swingSteps(16, 0.25, 56, 0.12, -0.12) },
      { id: 'sp1200_16_62', name: 'SP-1200 16th 62% Crunchy', category: 'SP-1200', base: '1/16', bars: 1, quantize: 0, timing: 100, random: 6, velocity: 40, builtin: true, steps: swingSteps(16, 0.25, 62, 0.14, -0.14) },
      { id: 'logic_16_b', name: 'Logic 1/16 Swing B (55%)', category: 'Logic Swing', base: '1/16', bars: 1, quantize: 0, timing: 100, random: 0, velocity: 15, builtin: true, steps: swingSteps(16, 0.25, 55, 0.05, -0.06) },
      { id: 'logic_16_c', name: 'Logic 1/16 Swing C (60%)', category: 'Logic Swing', base: '1/16', bars: 1, quantize: 0, timing: 100, random: 0, velocity: 15, builtin: true, steps: swingSteps(16, 0.25, 60, 0.05, -0.06) },
      { id: 'logic_16_d', name: 'Logic 1/16 Swing D (65%)', category: 'Logic Swing', base: '1/16', bars: 1, quantize: 0, timing: 100, random: 0, velocity: 15, builtin: true, steps: swingSteps(16, 0.25, 65, 0.05, -0.06) },
      { id: 'logic_8_c', name: 'Logic 1/8 Swing C (60%)', category: 'Logic Swing', base: '1/8', bars: 1, quantize: 0, timing: 100, random: 0, velocity: 15, builtin: true, steps: swingSteps(8, 0.5, 60, 0.05, -0.06) },
      {
        id: 'latin_son_clave_32', name: 'Latin Son Clave 3-2', category: 'Latin / Clave', base: '1/16', bars: 1, quantize: 0, timing: 100, random: 0, velocity: 45, builtin: true,
        steps: customSteps(0.25, [
          [0, 1.15], [0.04, 0.8], [-0.02, 0.85], [0.06, 1.12],
          [0.02, 0.82], [0.05, 0.85], [0.08, 1.1], [0.03, 0.78],
          [0, 0.9], [0.04, 0.82], [0.06, 1.14], [0.03, 0.8],
          [0.04, 1.12], [0.05, 0.8], [0.02, 0.84], [0.06, 0.82],
        ]),
      },
      {
        id: 'reggaeton_dembow', name: 'Reggaeton Dembow Bounce', category: 'Reggaeton', base: '1/16', bars: 1, quantize: 0, timing: 100, random: 0, velocity: 40, builtin: true,
        steps: customSteps(0.25, [
          [0, 1.18], [0.03, 0.76], [0.01, 0.82], [-0.06, 1.12],
          [0, 1.14], [0.04, 0.78], [0.07, 1.08], [0.03, 0.75],
          [0, 1.16], [0.03, 0.76], [0.01, 0.82], [-0.06, 1.12],
          [0, 1.14], [0.04, 0.78], [0.07, 1.08], [0.04, 0.78],
        ]),
      },
      {
        id: 'pocket_laid_back', name: 'Pull Pocket (Laid-Back Neo-Soul)', category: 'Push / Pull Pocket', base: '1/16', bars: 1, quantize: 0, timing: 100, random: 5, velocity: 30, builtin: true,
        steps: customSteps(0.25, [
          [0.02, 1.08], [0.14, 0.78], [0.06, 0.9], [0.16, 0.82],
          [0.10, 1.1], [0.15, 0.76], [0.07, 0.88], [0.18, 0.8],
          [0.02, 1.05], [0.14, 0.78], [0.06, 0.9], [0.16, 0.82],
          [0.11, 1.12], [0.15, 0.76], [0.07, 0.86], [0.19, 0.78],
        ]),
      },
      {
        id: 'pocket_push_ahead', name: 'Push Pocket (Ahead of the Beat)', category: 'Push / Pull Pocket', base: '1/16', bars: 1, quantize: 0, timing: 100, random: 2, velocity: 25, builtin: true,
        steps: customSteps(0.25, [
          [-0.04, 1.1], [-0.02, 0.88], [-0.05, 0.94], [-0.03, 0.86],
          [-0.07, 1.12], [-0.02, 0.86], [-0.04, 0.92], [-0.03, 0.88],
          [-0.04, 1.08], [-0.02, 0.88], [-0.05, 0.94], [-0.03, 0.86],
          [-0.07, 1.12], [-0.02, 0.86], [-0.04, 0.92], [-0.02, 0.9],
        ]),
      },
      {
        id: 'funk_16_pocket', name: 'Funk 16ths Classic Pocket', category: 'Funk 16ths', base: '1/16', bars: 1, quantize: 0, timing: 100, random: 3, velocity: 50, builtin: true,
        steps: customSteps(0.25, [
          [0, 1.2], [0.10, 0.62], [0.02, 0.92], [0.12, 0.68],
          [0.04, 1.16], [0.11, 0.6], [0.03, 0.96], [0.13, 0.72],
          [0, 1.14], [0.10, 0.64], [0.02, 0.98], [0.12, 0.66],
          [0.05, 1.18], [0.11, 0.62], [0.02, 0.9], [0.14, 0.7],
        ]),
      }
    );
    return lib;
  }

  function mulberry32(seed) {
    let a = (seed >>> 0) || 1;
    return function () {
      a = (a + 0x6D2B79F5) >>> 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  const state = {
    globalAmount: 100,
    library: buildLibrary(),
    pool: [],
    panelEl: null,
    open: false,
  };

  function cloneGroove(g) {
    return Object.assign({}, g, {
      steps: Array.isArray(g.steps) ? g.steps.map((s) => Object.assign({}, s)) : [],
    });
  }

  function initPoolDefaults() {
    if (state.pool.length) return;
    const defaults = ['mpc_16_58', 'sp1200_16_56', 'funk_16_pocket'];
    defaults.forEach((id) => {
      const found = state.library.find((g) => g.id === id);
      if (found) state.pool.push(cloneGroove(found));
    });
  }

  function persistPool() {
    try {
      if (typeof localStorage === 'undefined') return;
      localStorage.setItem(STORAGE_KEY, JSON.stringify({
        globalAmount: state.globalAmount,
        pool: state.pool,
      }));
    } catch (_) {}
  }

  function restorePool() {
    try {
      if (typeof localStorage === 'undefined') { initPoolDefaults(); return; }
      const raw = localStorage.getItem(STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === 'object') {
          if (typeof parsed.globalAmount === 'number') state.globalAmount = clamp(parsed.globalAmount, 0, 130);
          if (Array.isArray(parsed.pool) && parsed.pool.length) {
            state.pool = parsed.pool.map(cloneGroove);
            return;
          }
        }
      }
    } catch (_) {}
    initPoolDefaults();
  }
  restorePool();

  function getPoolGroove(id) {
    return state.pool.find((g) => g.id === id) || state.library.find((g) => g.id === id) || null;
  }

  function addToPool(grooveOrId) {
    const src = typeof grooveOrId === 'string'
      ? state.library.find((g) => g.id === grooveOrId)
      : grooveOrId;
    if (!src) return null;
    const existing = state.pool.find((g) => g.id === src.id);
    if (existing) return existing;
    const copy = cloneGroove(src);
    state.pool.push(copy);
    persistPool();
    if (HX.emit) HX.emit('groove-pool');
    renderPanel();
    return copy;
  }

  function removeFromPool(grooveId) {
    const idx = state.pool.findIndex((g) => g.id === grooveId);
    if (idx < 0) return false;
    state.pool.splice(idx, 1);
    persistPool();
    if (HX.emit) HX.emit('groove-pool');
    renderPanel();
    return true;
  }

  function setGlobalAmount(pct) {
    state.globalAmount = clamp(Math.round(Number(pct)), 0, 130);
    if (S && S.session) S.session.grooveAmount = state.globalAmount;
    persistPool();
    if (HX.emit) HX.emit('groove-pool', { globalAmount: state.globalAmount });
    return state.globalAmount;
  }

  function updatePoolGroove(grooveId, patch) {
    const g = state.pool.find((x) => x.id === grooveId);
    if (!g || !patch) return null;
    if (patch.base && BASE_TO_BEATS[patch.base]) g.base = patch.base;
    if (patch.quantize != null) g.quantize = clamp(Number(patch.quantize), 0, 100);
    if (patch.timing != null) g.timing = clamp(Number(patch.timing), 0, 100);
    if (patch.random != null) g.random = clamp(Number(patch.random), 0, 100);
    if (patch.velocity != null) g.velocity = clamp(Number(patch.velocity), -100, 100);
    persistPool();
    if (HX.emit) HX.emit('groove-pool', { grooveId });
    return g;
  }

  /* ── Pure JS Groove Apply & Extract (works in Demo/Mock + syncs to Engine/Server) ── */
  function applyGrooveToNotes(notes, groove, opts) {
    const g = typeof groove === 'string' ? getPoolGroove(groove) : groove;
    if (!g) return { notes: (notes || []).slice(), edits: [] };
    const o = opts || {};
    const stepBeats = BASE_TO_BEATS[g.base] || 0.25;
    const steps = Array.isArray(g.steps) && g.steps.length ? g.steps : [{ step: 0, timing_beats: 0, velocity_scale: 1 }];
    const gAmt = clamp(Number(o.globalAmount != null ? o.globalAmount : state.globalAmount), 0, 130) / 100;
    const qAmt = clamp(Number(g.quantize || 0), 0, 100) / 100;
    const tAmt = (clamp(Number(g.timing != null ? g.timing : 100), 0, 100) / 100) * gAmt;
    const rAmt = (clamp(Number(g.random || 0), 0, 100) / 100) * gAmt;
    const vAmt = (clamp(Number(g.velocity || 0), -100, 100) / 100) * gAmt;
    const rng = mulberry32(o.seed != null ? o.seed : 140);

    const out = [];
    const edits = [];
    (notes || []).forEach((n) => {
      const item = Object.assign({}, n);
      const origT = Number(item.t) || 0;
      const origV = clamp(Math.round(item.vel != null ? Number(item.vel) : 100), 1, 127);
      const idx = Math.round(origT / stepBeats);
      const gridT = idx * stepBeats;
      const slot = steps[((idx % steps.length) + steps.length) % steps.length];

      const tQ = origT + (gridT - origT) * qAmt;
      const tShift = (Number(slot.timing_beats) || 0) * tAmt;
      const tRand = rAmt > 0 ? (rng() * 2 - 1) * (stepBeats * 0.20) * rAmt : 0;
      const newT = Number(Math.max(0, tQ + tShift + tRand).toFixed(6));

      const vScale = Number(slot.velocity_scale != null ? slot.velocity_scale : 1);
      const effScale = vAmt >= 0 ? (1 + (vScale - 1) * vAmt) : (1 - (vScale - 1) * Math.abs(vAmt));
      const newV = clamp(Math.round(origV * effScale), 1, 127);

      item.t = newT;
      item.vel = newV;
      out.push(item);

      if (item.noteId != null && item.noteId !== '') {
        const ed = { noteId: String(item.noteId) };
        let ch = false;
        if (Math.abs(newT - origT) > 1e-6) { ed.startBeats = newT; ch = true; }
        if (newV !== origV) { ed.velocity = newV; ch = true; }
        if (ch) edits.push(ed);
      }
    });
    return { notes: out, edits, grooveId: g.id };
  }

  function computeAudioWarpMarkers(clip, groove, opts) {
    const g = typeof groove === 'string' ? getPoolGroove(groove) : groove;
    if (!clip || !g) return [];
    const o = opts || {};
    const stepBeats = BASE_TO_BEATS[g.base] || 0.25;
    const steps = Array.isArray(g.steps) && g.steps.length ? g.steps : [{ step: 0, timing_beats: 0 }];
    const gAmt = clamp(Number(o.globalAmount != null ? o.globalAmount : state.globalAmount), 0, 130) / 100;
    const tAmt = (clamp(Number(g.timing != null ? g.timing : 100), 0, 100) / 100) * gAmt;
    const sr = (S && S.session && S.session.sampleRate) || 48000;
    const bpm = (S && S.session && S.session.tempo) || 120;
    const spb = (60 / bpm) * sr;
    const lenBeats = Math.max(0.25, Number(clip.len) || 4);
    const nSteps = Math.max(1, Math.ceil(lenBeats / stepBeats));
    const markers = [];
    let prevTarget = -1;
    for (let i = 0; i <= nSteps; i++) {
      const srcBeat = Number((i * stepBeats).toFixed(6));
      if (srcBeat > lenBeats + 1e-6) break;
      const slot = (i > 0 && i < nSteps) ? steps[i % steps.length] : { timing_beats: 0 };
      const shift = (i > 0 && i < nSteps) ? (Number(slot.timing_beats) || 0) * tAmt : 0;
      const tgtBeat = Number(Math.max(prevTarget + MIN_LEN, srcBeat + shift).toFixed(6));
      prevTarget = tgtBeat;
      markers.push({
        source_sample: Math.round(srcBeat * spb),
        source_beat: srcBeat,
        target_beat: tgtBeat,
        target_sample: Math.round(tgtBeat * spb),
      });
    }
    return markers;
  }

  function extractGrooveFromMidiNotes(notes, opts) {
    const o = opts || {};
    const base = BASE_TO_BEATS[o.base] ? o.base : '1/16';
    const bars = clamp(Math.round(Number(o.bars) || 1), 1, 4);
    const stepBeats = BASE_TO_BEATS[base];
    const totalSteps = Math.round(4 / stepBeats) * bars;
    const loopBeats = totalSteps * stepBeats;
    const offBuckets = Array.from({ length: totalSteps }, () => []);
    const velBuckets = Array.from({ length: totalSteps }, () => []);
    (notes || []).forEach((n) => {
      const t = Number(n.t) || 0;
      const v = clamp(Number(n.vel != null ? n.vel : 100), 1, 127);
      const wrapped = ((t % loopBeats) + loopBeats) % loopBeats;
      const idx = Math.round(wrapped / stepBeats) % totalSteps;
      let delta = wrapped - idx * stepBeats;
      if (delta > loopBeats * 0.5) delta -= loopBeats;
      else if (delta < -loopBeats * 0.5) delta += loopBeats;
      if (Math.abs(delta) <= stepBeats * 0.48) {
        offBuckets[idx].push(delta);
        velBuckets[idx].push(v);
      }
    });
    const allV = [].concat(...velBuckets);
    const meanV = allV.length ? (allV.reduce((a, b) => a + b, 0) / allV.length) : 100;
    const steps = [];
    for (let i = 0; i < totalSteps; i++) {
      const avgOff = offBuckets[i].length ? (offBuckets[i].reduce((a, b) => a + b, 0) / offBuckets[i].length) : 0;
      const avgV = velBuckets[i].length ? (velBuckets[i].reduce((a, b) => a + b, 0) / velBuckets[i].length) : meanV;
      steps.push({
        step: i,
        timing_beats: Number(clamp(avgOff, -stepBeats * 0.45, stepBeats * 0.45).toFixed(6)),
        velocity_scale: Number(clamp(avgV / Math.max(1, meanV), 0.3, 1.5).toFixed(4)),
      });
    }
    const label = String(o.name || 'Extracted Groove').trim().slice(0, 60);
    return {
      id: 'ext_' + label.toLowerCase().replace(/[^a-z0-9]+/g, '_').slice(0, 20) + '_' + (Date.now() % 100000),
      name: label,
      category: 'Extracted',
      base,
      bars,
      quantize: 0,
      timing: 100,
      random: 0,
      velocity: 50,
      builtin: false,
      steps,
    };
  }

  async function extractGrooveFromClip(clipId) {
    const id = clipId || (S && S.ui && S.ui.clipId);
    const hit = id && HX.findClip && HX.findClip(id);
    if (!hit || !hit.clip) {
      if (HX.toast) HX.toast('Select a clip to extract its groove');
      return null;
    }
    const c = hit.clip;
    let extracted = null;
    if (c.kind === 'midi') {
      extracted = extractGrooveFromMidiNotes(c.notes || [], { name: 'Groove · ' + (c.name || hit.track.name || 'MIDI') });
    } else if (c.sourcePath && HX.api && HX.api.post) {
      try {
        const res = await HX.api.post('/api/daw/groove/extract', {
          audio_path: c.sourcePath,
          bpm: (S && S.session && S.session.tempo) || 120,
          base: '1/16',
          bars: 1,
          name: 'Groove · ' + (c.name || 'Audio'),
          save: true,
        });
        extracted = res && res.groove;
      } catch (_) {}
    }
    if (!extracted && c.real && HX.mcp && HX.mcp.connected && HX.mcp.has && HX.mcp.has('region_detect_transients')) {
      try {
        const trRes = await HX.mcp.call('region_detect_transients', { region_id: c.id, sensitivity: 0.5 }, { quiet: true });
        const bpm = (S && S.session && Number(S.session.tempo)) || 120;
        const sr = (S && S.session && Number(S.session.sampleRate)) || 48000;
        const rawTrans = (trRes && (trRes.transients || trRes.onsets || trRes.times)) || [];
        if (Array.isArray(rawTrans) && rawTrans.length) {
          const pseudo = rawTrans.map((item) => {
            const sec = typeof item === 'number'
              ? item
              : (typeof item.time === 'number' ? item.time : (typeof item.sample === 'number' ? item.sample / sr : 0));
            const beat = typeof item === 'object' && typeof item.beat === 'number' ? item.beat : (sec * bpm / 60);
            const strength = (typeof item === 'object' && typeof item.strength === 'number') ? item.strength : 0.8;
            return { t: Math.max(0, beat), vel: clamp(Math.round(50 + strength * 75), 20, 127) };
          });
          extracted = extractGrooveFromMidiNotes(pseudo, { name: 'Groove · ' + (c.name || 'Transients') });
        }
      } catch (_) {}
    }
    if (!extracted) {
      /* Audio clip fallback: extract groove rhythm from warpMarkers or cached waveform peak onsets */
      const pseudo = [];
      if (Array.isArray(c.warpMarkers) && c.warpMarkers.length > 1) {
        c.warpMarkers.forEach((m) => {
          const bt = typeof m.target_beat === 'number' ? m.target_beat : (typeof m.source_beat === 'number' ? m.source_beat : null);
          if (bt != null) pseudo.push({ t: Math.max(0, bt), vel: 100 });
        });
      } else {
        const pk = (HX.peaks && typeof HX.peaks.get === 'function' ? HX.peaks.get(c.id) : null) || c.peaks;
        const arr = pk && (pk.max || pk.data || (Array.isArray(pk) ? pk : null));
        if (arr && arr.length > 8) {
          const lenB = Math.max(1, Number(c.len) || 4);
          for (let i = 1; i < arr.length - 1; i++) {
            const v = Math.abs(arr[i] || 0);
            if (v > 0.18 && v >= Math.abs(arr[i - 1] || 0) * 1.28 && v >= Math.abs(arr[i + 1] || 0)) {
              pseudo.push({ t: (i / arr.length) * lenB, vel: clamp(Math.round(40 + v * 85), 20, 127) });
            }
          }
        }
      }
      extracted = extractGrooveFromMidiNotes(pseudo, { name: 'Groove · ' + (c.name || 'Clip') });
    }
    addToPool(extracted);
    if (HX.toast) HX.toast('Extracted groove: ' + extracted.name, 2800);
    return extracted;
  }

  function getPreviewNotes(clip) {
    if (!clip || clip.kind !== 'midi') return null;
    const notes = Array.isArray(clip.notes) ? clip.notes : [];
    if (!clip.grooveId) return notes;
    const g = getPoolGroove(clip.grooveId);
    if (!g) return notes;
    return applyGrooveToNotes(notes, g, { globalAmount: state.globalAmount }).notes;
  }

  function getPreviewWarpMarkers(clip) {
    if (!clip || clip.kind === 'midi' || !clip.grooveId) return null;
    const g = getPoolGroove(clip.grooveId);
    if (!g) return null;
    return computeAudioWarpMarkers(clip, g, { globalAmount: state.globalAmount });
  }

  function assignClipGroove(clipId, grooveId) {
    const hit = clipId && HX.findClip && HX.findClip(clipId);
    if (!hit || !hit.clip) return false;
    const c = hit.clip;
    if (!grooveId) {
      delete c.grooveId;
      delete c._groovePreviewNotes;
      delete c._groovePreviewWarp;
      if (HX.arrange) HX.arrange.dirty = true;
      if (HX.emit) HX.emit('groove-pool', { clipId: c.id, grooveId: null });
      return true;
    }
    const g = addToPool(grooveId) || getPoolGroove(grooveId);
    if (!g) return false;
    c.grooveId = g.id;
    if (c.kind === 'midi') c._groovePreviewNotes = getPreviewNotes(c);
    else c._groovePreviewWarp = getPreviewWarpMarkers(c);
    if (HX.arrange) HX.arrange.dirty = true;
    if (HX.emit) HX.emit('groove-pool', { clipId: c.id, grooveId: g.id });
    return true;
  }

  function refreshActiveGroovePreviews() {
    if (!S || !S.session || !Array.isArray(S.session.tracks)) return;
    let touched = false;
    S.session.tracks.forEach((tr) => {
      (tr.clips || []).forEach((c) => {
        if (!c || !c.grooveId) return;
        touched = true;
        if (c.kind === 'midi') c._groovePreviewNotes = getPreviewNotes(c);
        else c._groovePreviewWarp = getPreviewWarpMarkers(c);
      });
    });
    if (touched && HX.arrange) HX.arrange.dirty = true;
  }

  async function commitGrooveToClip(clipId) {
    const id = clipId || (S && S.ui && S.ui.clipId);
    const hit = id && HX.findClip && HX.findClip(id);
    if (!hit || !hit.clip) return null;
    const t = hit.track, c = hit.clip;
    const g = c.grooveId ? getPoolGroove(c.grooveId) : null;
    if (!g) {
      if (HX.toast) HX.toast('Assign a groove to this clip first');
      return null;
    }
    if (c.kind === 'midi') {
      const before = (c.notes || []).map((n) => Object.assign({}, n));
      const res = applyGrooveToNotes(before, g, { globalAmount: state.globalAmount });
      delete c.grooveId;
      delete c._groovePreviewNotes;
      if (!res.edits.length && c.real) {
        if (HX.toast) HX.toast('Groove produced no timing/velocity changes');
        return res;
      }
      if (HX.pianoRoll && HX.pianoRoll.commitGesture) {
        const p = HX.pianoRoll.commitGesture(t, c, 'Commit groove: ' + g.name, before, {
          edits: res.edits.length ? res.edits : [{ noteId: (before[0] && before[0].noteId) || 'n0', startBeats: (res.notes[0] && res.notes[0].t) || 0 }],
          afterNotes: res.notes,
        });
        if (HX.toast) HX.toast('Committed groove "' + g.name + '" to ' + (c.name || 'MIDI clip'));
        return p;
      }
      c.notes = res.notes;
      if (HX.emit) HX.emit('midiNotes', c.id);
      return res;
    }
    /* Audio clip: write warp anchors via HX.commit('regionWarp') / Engine 0.6.0 { source_time, timeline_time } seconds */
    const markers = computeAudioWarpMarkers(c, g, { globalAmount: state.globalAmount });
    const bpm = (S && S.session && Number(S.session.tempo)) || 120;
    const anchorsSec = markers.map((m) => ({
      source_time: Number(((Number(m.source_beat) || 0) * 60 / bpm).toFixed(6)),
      timeline_time: Number(((Number(m.target_beat) || 0) * 60 / bpm).toFixed(6)),
    }));
    const prevMarkers = Array.isArray(c.warpMarkers) ? c.warpMarkers.slice() : [];
    const prevAnchors = prevMarkers.map((m) => ({
      source_time: typeof m.source_time === 'number' ? m.source_time : Number(((Number(m.source_beat) || 0) * 60 / bpm).toFixed(6)),
      timeline_time: typeof m.timeline_time === 'number' ? m.timeline_time : Number(((Number(m.target_beat) || 0) * 60 / bpm).toFixed(6)),
    }));
    c.warpMarkers = markers;
    c.warped = true;
    delete c.grooveId;
    delete c._groovePreviewWarp;
    if (typeof HX.commit === 'function' && HX.opHandlers && HX.opHandlers.regionWarp) {
      HX.commit('Commit groove: ' + g.name, [{
        trackId: t.id,
        param: 'regionWarp',
        key: c.id,
        before: prevAnchors,
        after: anchorsSec,
      }]);
    } else if (c.real && HX.mcp && HX.mcp.connected && HX.mcp.has && HX.mcp.has('region_set_warp')) {
      try {
        await HX.mcp.call('region_set_warp', {
          region_id: c.id,
          anchors: anchorsSec,
        });
      } catch (err) {
        if (HX.toast) HX.toast('Could not write warp markers: ' + ((err && err.message) || err), 3200);
      }
    }
    if (HX.emit) HX.emit('groove-pool', { clipId: c.id, committed: true, markers, anchors: anchorsSec, prevMarkers });
    if (HX.toast) HX.toast('Committed groove warp markers to ' + (c.name || 'audio clip'));
    return { markers, anchors: anchorsSec };
  }

  /* ── Groove Pool UI Panel & Clip Groove Controls ── */
  function renderPanel() {
    const el = state.panelEl;
    if (!el || !h) return;
    el.innerHTML = '';
    const gVal = h('span.gp-gval', null, state.globalAmount + '%');
    const gSlider = h('input.gp-gslider', {
      type: 'range', min: '0', max: '130', step: '1', value: String(state.globalAmount),
      'aria-label': 'Global Groove Amount (0–130%)',
      oninput: (e) => { setGlobalAmount(e.target.value); gVal.textContent = state.globalAmount + '%'; refreshActiveGroovePreviews(); },
    });
    const addSel = h('select.gp-add-sel', {
      'aria-label': 'Add groove from library',
      onchange: (e) => {
        if (e.target.value) { addToPool(e.target.value); e.target.value = ''; }
      },
    }, h('option', { value: '' }, '+ Add Groove…'), ...state.library.map((g) => h('option', { value: g.id }, g.category + ' · ' + g.name)));

    const hdr = h('div.gp-hdr', null,
      h('strong', null, 'Groove Pool'),
      h('div.gp-global', null, h('span', null, 'Global'), gSlider, gVal),
      addSel,
      h('button.btn.sm', { type: 'button', title: 'Extract Groove from selected clip', onclick: () => extractGrooveFromClip() }, 'Extract'),
      h('button.btn.sm', { type: 'button', 'aria-label': 'Close Groove Pool', onclick: closePanel }, '×'));

    const rows = state.pool.map((g) => {
      const baseSel = h('select.gp-base', {
        'aria-label': 'Groove Base for ' + g.name,
        onchange: (e) => updatePoolGroove(g.id, { base: e.target.value }),
      }, ...Object.keys(BASE_TO_BEATS).map((k) => h('option', { value: k }, k)));
      baseSel.value = g.base || '1/16';

      const mkSlider = (field, lbl, min, max) => {
        const valEl = h('span.gp-sval', null, Math.round(g[field] || 0) + '%');
        const inp = h('input', {
          type: 'range', min: String(min), max: String(max), step: '1', value: String(Math.round(g[field] || 0)),
          'aria-label': lbl + ' for ' + g.name,
          oninput: (e) => {
            const v = Number(e.target.value);
            updatePoolGroove(g.id, { [field]: v });
            valEl.textContent = Math.round(v) + '%';
            refreshActiveGroovePreviews();
          },
        });
        return h('label.gp-ctl', null, h('span', null, lbl), inp, valEl);
      };

      return h('div.gp-row', { 'data-groove-id': g.id },
        h('div.gp-row-top', null,
          h('span.gp-name', null, g.name),
          baseSel,
          h('button.btn.sm', { type: 'button', title: 'Assign to selected clip (live preview)', onclick: () => { if (S && S.ui && S.ui.clipId) { assignClipGroove(S.ui.clipId, g.id); if (HX.toast) HX.toast('Assigned ' + g.name + ' (live preview)'); } } }, 'Use'),
          h('button.btn.sm', { type: 'button', title: 'Commit groove to selected clip (undoable)', onclick: () => { if (S && S.ui && S.ui.clipId) { assignClipGroove(S.ui.clipId, g.id); commitGrooveToClip(S.ui.clipId); } } }, 'Commit'),
          h('button.btn.sm', { type: 'button', 'aria-label': 'Remove ' + g.name, onclick: () => removeFromPool(g.id) }, '×')),
        h('div.gp-row-sliders', null,
          mkSlider('quantize', 'Quant', 0, 100),
          mkSlider('timing', 'Time', 0, 100),
          mkSlider('random', 'Rand', 0, 100),
          mkSlider('velocity', 'Vel', -100, 100)));
    });

    el.append(hdr, h('div.gp-list', null, ...(rows.length ? rows : [h('div.gp-empty', null, 'No grooves in pool. Add from Library or Extract from a clip.')])));
  }

  function openPanel() {
    if (typeof document === 'undefined' || !document.body) return null;
    if (!state.panelEl) {
      state.panelEl = h('aside.hx-groove-pool-panel', { role: 'dialog', 'aria-label': 'Groove Pool' });
      document.body.appendChild(state.panelEl);
    }
    state.open = true;
    state.panelEl.hidden = false;
    renderPanel();
    return state.panelEl;
  }

  function closePanel() {
    state.open = false;
    if (state.panelEl) state.panelEl.hidden = true;
  }

  function togglePanel() {
    return state.open ? (closePanel(), false) : (openPanel(), true);
  }

  function renderClipGrooveControls(container, clip) {
    if (!container || !clip || !h) return null;
    const sel = h('select.gp-clip-sel', {
      'aria-label': 'Clip groove',
      onchange: (e) => assignClipGroove(clip.id, e.target.value || null),
    },
      h('option', { value: '' }, 'Groove: None'),
      ...state.pool.map((g) => h('option', { value: g.id }, g.name)));
    sel.value = clip.grooveId || '';
    const commitBtn = h('button.btn.sm', { type: 'button', title: 'Commit Groove destructively (undoable)', onclick: () => commitGrooveToClip(clip.id) }, 'Commit');
    const extractBtn = h('button.btn.sm', { type: 'button', title: 'Extract Groove from this clip', onclick: () => extractGrooveFromClip(clip.id) }, 'Extract');
    const poolBtn = h('button.btn.sm', { type: 'button', title: 'Open Groove Pool', onclick: () => togglePanel() }, 'Pool');
    const row = h('div.gp-clip-bar', null, sel, commitBtn, extractBtn, poolBtn);
    container.append(row);
    return row;
  }

  /* Sync library from server when running inside the HypnoMix app */
  async function syncFromServer() {
    if (!HX.api || !HX.api.post || !HX.api.inApp) return state.library;
    try {
      const res = await HX.api.post('/api/daw/groove/library', {});
      if (res && Array.isArray(res.grooves) && res.grooves.length) {
        state.library = res.grooves;
        renderPanel();
      }
    } catch (_) {}
    return state.library;
  }

  HX.groovePool = {
    state,
    BASE_TO_BEATS,
    getPoolGroove,
    addToPool,
    removeFromPool,
    setGlobalAmount,
    updatePoolGroove,
    applyGrooveToNotes,
    computeAudioWarpMarkers,
    extractGrooveFromMidiNotes,
    extractGrooveFromClip,
    getPreviewNotes,
    getPreviewWarpMarkers,
    refreshActiveGroovePreviews,
    assignClipGroove,
    commitGrooveToClip,
    openPanel,
    closePanel,
    togglePanel,
    open: openPanel,
    close: closePanel,
    toggle: togglePanel,
    list: () => state.pool.slice(),
    renderPanel,
    renderClipGrooveControls,
    syncFromServer,
  };
})();
