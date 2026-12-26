/* HypnoMix Simpler & HypnoMix Sampler: the device panel's sample section.
   A real waveform of the loaded file (its outline comes from the app: POST /api/daw/sounds/peaks), a Load sample button,
   a file dropped from the Browser or the desktop, start / end markers you drag, the loop region, slice lines and a mode
   selector (Simpler). The values are the plug-in's own parameters (Start, End, Loop, Mode, Slice Count, Slice Base Note),
   changed through the normal device-parameter path, so one drag is one undo step. The sample itself is an LV2 file
   property: plugin_set_file writes it, plugin_get_files reads it back when the panel opens. */
(function () {
  'use strict';
  const HX = window.HX, h = HX.h;

  const SIMPLER_URI = 'urn:hypnomix:simpler:sample';
  const SIMPLER_SLICES_URI = 'urn:hypnomix:simpler:slices';
  const SAMPLER_URI = 'urn:hypnomix:sampler:sample';
  const SAMPLER_ZONES_URI = 'urn:hypnomix:sampler:zones';
  const MAX_ZONES = 64;
  const DROP_TYPE = 'application/x-hypnomix-audio';      /* a Browser sound row (js/browser.js) */
  const W = 360, H = 84, GRAB = 9, MIN_GAP = 0.005;
  const MODES = ['Classic', 'One-Shot', 'Slice'];
  const LFO_TARGETS = ['Pitch', 'Filter', 'Volume', 'Pan'];
  const NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  const ZONE_COLORS = ['#e0895d', '#5cc8d8', '#8ad27a', '#b69bf5', '#f0c365', '#e87898'];
  const BLACK_PCS = { 1: 1, 3: 1, 6: 1, 8: 1, 10: 1 };

  /* Engine 0.6.0 hx-simpler.lv2 appended control ports (indices 22..33) */
  const SIMPLER_EXT_PORTS = [
    { symbol: 'transpose', names: ['Transpose', 'transpose'], label: 'Transpose', unit: 'st', min: -48, max: 48, step: 1, def: 0 },
    { symbol: 'detune', names: ['Detune', 'detune'], label: 'Detune', unit: 'ct', min: -50, max: 50, step: 1, def: 0 },
    { symbol: 'vel_vol', names: ['Vel > Vol', 'Vel>Vol', 'Vel Vol', 'vel_vol'], label: 'Vel > Vol', unit: '%', min: 0, max: 100, step: 1, def: 35 },
    { symbol: 'filter_drive', names: ['Filter Drive', 'filter_drive'], label: 'Flt Drive', unit: 'dB', min: 0, max: 24, step: 0.5, def: 0 },
    { symbol: 'lfo_rate', names: ['LFO Rate', 'lfo_rate'], label: 'LFO Rate', unit: 'Hz', min: 0.05, max: 30, step: 0.05, def: 2 },
    { symbol: 'lfo_depth', names: ['LFO Depth', 'lfo_depth'], label: 'LFO Depth', unit: '', min: 0, max: 1, step: 0.01, def: 0 },
    { symbol: 'lfo_target', names: ['LFO Target', 'lfo_target'], label: 'LFO Target', kind: 'enum', options: LFO_TARGETS, min: 0, max: 3, step: 1, def: 0 },
    { symbol: 'pitch_env_amt', names: ['Pitch Env Amount', 'Pitch Env Amt', 'pitch_env_amt'], label: 'Pitch Env', unit: 'st', min: -48, max: 48, step: 1, def: 0 },
    { symbol: 'pitch_env_decay', names: ['Pitch Env Decay', 'pitch_env_decay'], label: 'P.Env Dec', unit: 's', min: 0.005, max: 5, step: 0.01, def: 0.1 },
    { symbol: 'oneshot_fade_in', names: ['One-Shot Fade In', 'oneshot_fade_in'], label: 'Fade In', unit: 's', min: 0, max: 5, step: 0.01, def: 0 },
    { symbol: 'oneshot_fade_out', names: ['One-Shot Fade Out', 'oneshot_fade_out'], label: 'Fade Out', unit: 's', min: 0, max: 5, step: 0.01, def: 0.02 },
    { symbol: 'snap', names: ['Snap Zero-Cross', 'Snap', 'snap'], label: 'Snap 0-Cross', kind: 'toggle', min: 0, max: 1, step: 1, def: 0 },
  ];

  function isSimpler(d) { return !!d && (/hypnomix\s+simpler/i.test(d.name || '') || /urn:hypnomix:simpler\b/i.test(d.uid || d.uri || '')); }
  function isSampler(d) { return !!d && (/hypnomix\s+sampler/i.test(d.name || '') || /urn:hypnomix:sampler\b/i.test(d.uid || d.uri || '')); }
  function noteName(n) { n = Math.max(0, Math.min(127, Math.round(n))); return NOTE_NAMES[n % 12] + (Math.floor(n / 12) - 2); }
  function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }

  /* the parameter called `name` ("Start"), and its index in the device */
  function find(d, name) {
    const ps = d.params || [];
    const esc = String(name || '').replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const re = new RegExp('^' + esc + '$', 'i');
    for (let i = 0; i < ps.length; i++) {
      const n = String(ps[i].n || '').trim();
      const sym = String(ps[i].symbol || '').trim();
      if (re.test(n) || (sym && re.test(sym))) return { p: ps[i], pi: i };
    }
    return null;
  }
  function findAny(d, names) {
    for (let i = 0; i < (names || []).length; i++) {
      const f = find(d, names[i]);
      if (f) return f;
    }
    return null;
  }
  function val(d, name, dflt) { const f = find(d, name); return f && isFinite(Number(f.p.v)) ? Number(f.p.v) : dflt; }

  /* ── 64-Zone Multi-Sample Serialization (exact hx-sampler.c 14-field pipe format) ──
     Format per line:
     path|lo_key|hi_key|root_key|lo_vel|hi_vel|rr_group|rr_idx|gain_db|pan|tune_cents|start|end|loop */
  function createDefaultZone(overrides) {
    const o = overrides || {};
    const loKey = clamp(Math.round(o.loKey != null ? o.loKey : (o.lo_key != null ? o.lo_key : 0)), 0, 127);
    const hiKey = clamp(Math.round(o.hiKey != null ? o.hiKey : (o.hi_key != null ? o.hi_key : 127)), loKey, 127);
    const rootKey = clamp(Math.round(o.rootKey != null ? o.rootKey : (o.root_key != null ? o.root_key : 60)), 0, 127);
    const loVel = clamp(Math.round(o.loVel != null ? o.loVel : (o.lo_vel != null ? o.lo_vel : 0)), 0, 127);
    const hiVel = clamp(Math.round(o.hiVel != null ? o.hiVel : (o.hi_vel != null ? o.hi_vel : 127)), loVel, 127);
    const rrGroup = clamp(Math.round(o.rrGroup != null ? o.rrGroup : (o.rr_group != null ? o.rr_group : 0)), 0, 16);
    const rrIdx = clamp(Math.round(o.rrIdx != null ? o.rrIdx : (o.rr_idx != null ? o.rr_idx : 0)), 0, 15);
    const gainDb = clamp(Number(o.gainDb != null ? o.gainDb : (o.gain_db != null ? o.gain_db : 0)) || 0, -60, 24);
    const pan = clamp(Number(o.pan != null ? o.pan : 0) || 0, -1, 1);
    const tuneCents = clamp(Number(o.tuneCents != null ? o.tuneCents : (o.tune_cents != null ? o.tune_cents : 0)) || 0, -4800, 4800);
    const start = clamp(Number(o.start != null ? o.start : 0) || 0, 0, 1);
    const end = clamp(Number(o.end != null ? o.end : 1) || 1, Math.min(1, start + 1e-5), 1);
    let loop = o.loop != null ? Number(o.loop) : 0;
    if (typeof o.loop === 'boolean') loop = o.loop ? 1 : 0;
    loop = loop < 0 ? -1 : (loop > 0 ? 1 : 0);
    return {
      path: String(o.path || '').replace(/[\r\n|]/g, '').trim(),
      loKey,
      hiKey,
      rootKey,
      loVel,
      hiVel,
      rrGroup,
      rrIdx,
      gainDb: Math.round(gainDb * 100) / 100,
      pan: Math.round(pan * 1000) / 1000,
      tuneCents: Math.round(tuneCents * 10) / 10,
      start: Math.round(start * 1e6) / 1e6,
      end: Math.round(end * 1e6) / 1e6,
      loop,
      muted: !!o.muted,
      chokeGroup: clamp(Math.round(Number(o.chokeGroup || 0)), 0, 16),
    };
  }

  function parseZones(text) {
    const raw = String(text || '');
    if (!raw.trim()) return [];
    const lines = raw.split(/\r?\n/);
    const out = [];
    for (let i = 0; i < lines.length && out.length < MAX_ZONES; i++) {
      const line = lines[i].trim();
      if (!line || line.startsWith('#')) continue;
      const parts = line.split('|');
      if (parts.length < 1) continue;
      const num = (idx, def) => {
        if (idx >= parts.length || parts[idx] === '') return def;
        const n = Number(parts[idx]);
        return Number.isFinite(n) ? n : def;
      };
      out.push(createDefaultZone({
        path: parts[0],
        loKey: num(1, 0),
        hiKey: num(2, 127),
        rootKey: num(3, 60),
        loVel: num(4, 0),
        hiVel: num(5, 127),
        rrGroup: num(6, 0),
        rrIdx: num(7, 0),
        gainDb: num(8, 0),
        pan: num(9, 0),
        tuneCents: num(10, 0),
        start: num(11, 0),
        end: num(12, 1),
        loop: num(13, -1),
      }));
    }
    return out;
  }

  function serializeZones(zones) {
    return (Array.isArray(zones) ? zones : []).slice(0, MAX_ZONES).map((raw) => {
      const z = createDefaultZone(raw);
      const gainOut = z.muted ? -60 : z.gainDb;
      return [
        z.path,
        z.loKey,
        z.hiKey,
        z.rootKey,
        z.loVel,
        z.hiVel,
        z.rrGroup,
        z.rrIdx,
        gainOut,
        z.pan,
        z.tuneCents,
        z.start,
        z.end,
        z.loop,
      ].join('|');
    }).join('\n');
  }

  function canSetProperty() {
    if (!HX.mcp || !HX.mcp.connected) return false;
    if (typeof HX.mcp.has === 'function') return !!HX.mcp.has('plugin_set_property');
    if (Array.isArray(HX.mcp.tools)) return HX.mcp.tools.includes('plugin_set_property');
    return true;
  }

  async function readZones(t, d) {
    if (!d) return [];
    if (Array.isArray(d.zones)) return d.zones;
    /* The engine takes the zones and never gives them back. The app knows them: what was written since the song was
       opened, or else what the song's file has. Without that a reopened kit looked empty, and the next change to one pad
       wrote a list with only that pad. Throws when the app cannot say: then nothing may be written. */
    if (!engineDev(t, d) || !isSampler(d) || !(HX.api && typeof HX.api.post === 'function')) { d.zones = []; return d.zones; }
    if (!d._zonesAsked) {
      d._zonesAsked = (async () => {
        const ours = (t.devices || []).filter((x) => isSampler(x));
        const f = await HX.mcp.call('plugin_get_files', { id: String(t.id), pluginIndex: d.index }, { quiet: true }).catch(() => null);
        const sample = (((f && f.files) || []).find((x) => x && x.uri === fileUri(d)) || {}).value || '';
        const r = await HX.api.post('/api/daw/slice-sampler/zones', { track_id: String(t.id), plugin_index: d.index, only: ours.length < 2, sample });
        if (!Array.isArray(d.zones)) d.zones = r && r.zones_text ? parseZones(r.zones_text) : [];
        return d.zones;
      })();
      d._zonesAsked.catch(() => { d._zonesAsked = null; });
    }
    return d._zonesAsked;
  }

  /* before a change: the zones that are there now, or null (and a word about it) when they cannot be read */
  async function zonesNow(t, d) {
    try { return (await readZones(t, d)).slice(); }
    catch (e) { toast('Could not read the sounds of this sampler, so nothing was changed.', 4000); return null; }
  }

  async function writeZones(t, d, zones) {
    if (!d) return false;
    const clean = (Array.isArray(zones) ? zones : []).slice(0, MAX_ZONES).filter((z) => z && typeof z === 'object').map(createDefaultZone);
    const serialized = serializeZones(clean);
    if (engineDev(t, d)) {
      if (!canSetProperty()) {
        toast('Multi-sample zones require Engine 0.6.0+', 3400);
        return false;
      }
      try {
        await HX.mcp.call('plugin_set_property', {
          id: String(t.id),
          pluginIndex: d.index,
          propertyUri: SAMPLER_ZONES_URI,
          value: serialized || '\n',
          valueType: 'string',
        });
      } catch (e) {
        toast('Could not write sampler zones: ' + (e && e.message ? e.message : e), 4000);
        return false;
      }
    }
    /* only after the engine accepted it: setting d.zones first left the editor showing zones the engine
       never got when the write failed (or the engine was too old) */
    d.zones = clean;
    if (HX.log) HX.log(engineDev(t, d) ? 'mcp' : 'mock', 'sampler_zones · ' + d.name + ' · ' + clean.length + ' zones');
    const fn = mounted.get(d);
    if (fn) fn();
    return true;
  }

  /* a change of the zones that the undo list can take back */
  async function changeZones(t, d, before, after, label) {
    const nth = (t.devices || []).filter(isSampler).indexOf(d);
    const put = async (zones) => {
      const nt = (HX.track && HX.track(t.id)) || t, nd = (nt.devices || []).filter(isSampler)[nth] || d;
      if (!await writeZones(nt, nd, zones)) throw new Error('the sampler did not take it');
      if (HX.drumRack && HX.drumRack.zonesChanged) HX.drumRack.zonesChanged(nt);
    };
    try { await put(after); } catch (e) { return false; }          /* writeZones has said why */
    if (HX.commitUndoable) HX.commitUndoable(t.name + ' · ' + d.name + ' ' + label, { alreadyApplied: true, undo: () => put(before), redo: () => put(after) });
    return true;
  }

  async function addZone(t, d, zone) {
    const cur = await zonesNow(t, d);
    if (!cur) return null;
    if (cur.length >= MAX_ZONES) {
      toast('Maximum ' + MAX_ZONES + ' zones reached', 2800);
      return null;
    }
    const z = createDefaultZone(Object.assign({ path: (d && d.samplePath) || '' }, zone || {}));
    await changeZones(t, d, cur, cur.concat([z]), 'add zone');
    return z;
  }

  async function removeZone(t, d, idx) {
    const cur = await zonesNow(t, d);
    if (!cur || idx < 0 || idx >= cur.length) return false;
    return changeZones(t, d, cur, cur.filter((_, i) => i !== idx), 'remove zone ' + (idx + 1));
  }

  async function updateZone(t, d, idx, patch) {
    const cur = await zonesNow(t, d);
    if (!cur || idx < 0 || idx >= cur.length) return false;
    const next = cur.slice();
    next[idx] = createDefaultZone(Object.assign({}, cur[idx], patch || {}));
    return changeZones(t, d, cur, next, 'zone ' + (idx + 1));
  }

  function drawZoneKeyboard(cv, zones, selectedIdx) {
    if (!cv) return;
    const ctx = cv.getContext && cv.getContext('2d');
    if (!ctx) return;
    const w = cv.width = Math.max(240, Math.round(cv.clientWidth || W));
    const hh = cv.height = 44;
    const keyH = 18;
    const zoneTop = 0;
    const zoneH = hh - keyH;
    ctx.clearRect(0, 0, w, hh);
    ctx.fillStyle = 'rgba(14,17,24,0.94)';
    ctx.fillRect(0, 0, w, hh);

    const kw = w / 128;
    /* Piano strip at bottom (C-2 .. G8) */
    for (let k = 0; k < 128; k++) {
      const x = k * kw;
      const isBlack = !!BLACK_PCS[k % 12];
      ctx.fillStyle = isBlack ? '#1a1d24' : '#d6dae2';
      ctx.fillRect(x, zoneH, Math.max(1, kw - 0.3), isBlack ? keyH * 0.62 : keyH);
      if (k % 12 === 0) {
        ctx.fillStyle = 'rgba(224,137,93,0.45)';
        ctx.fillRect(x, zoneH, 1, keyH);
      }
    }

    /* Key-zone bars above piano strip */
    const list = Array.isArray(zones) ? zones : [];
    const lanes = Math.min(4, Math.max(1, list.length));
    const barH = Math.max(4, Math.floor((zoneH - 2) / lanes));
    list.forEach((z, idx) => {
      const x0 = clamp(z.loKey, 0, 127) * kw;
      const x1 = (clamp(z.hiKey, z.loKey, 127) + 1) * kw;
      const lane = idx % lanes;
      const y = zoneTop + 1 + lane * barH;
      const col = ZONE_COLORS[idx % ZONE_COLORS.length];
      ctx.fillStyle = col;
      ctx.globalAlpha = idx === selectedIdx ? 0.92 : 0.45;
      ctx.fillRect(x0, y, Math.max(2, x1 - x0), Math.max(3, barH - 1));
      /* Root key marker */
      const rx = (clamp(z.rootKey, 0, 127) + 0.5) * kw;
      ctx.globalAlpha = 1;
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(rx - 1, y, 2, Math.max(3, barH - 1));
    });
    ctx.globalAlpha = 1;
  }

  /* what the waveform shows, from the device's own parameters */
  function layout(d) {
    const s0 = clamp(val(d, 'Start', 0), 0, 1);
    const s1 = clamp(val(d, 'End', 1), s0, 1);
    const simp = isSimpler(d);
    const mode = simp ? Math.round(val(d, 'Mode', 0)) : 0;
    const loop = val(d, 'Loop', 0) >= 0.5 && (!simp || mode === 0);
    const n = clamp(Math.round(val(d, 'Slice Count', 8)), 2, 64);
    const slices = simp && mode === 2 ? Array.from({ length: n }, (_, i) => s0 + ((s1 - s0) * i) / n) : [];
    return { start: s0, end: s1, mode, loop, slices };
  }

  /* per device, not saved with the session: the outline, whether the file was asked for, a busy flag */
  const info = new WeakMap();
  const mounted = new Map();                  /* device -> redraw, for the param event */
  function st(d) { let s = info.get(d); if (!s) { s = { peaks: null, seconds: 0, peaksPath: '', asked: false, busy: false, err: '' }; info.set(d, s); } return s; }
  const baseName = (p) => String(p || '').split(/[\\/]/).pop();
  const toast = (m, ms) => { if (HX.toast) HX.toast(m, ms || 3600); };
  const fileUri = (d) => (isSampler(d) ? SAMPLER_URI : SIMPLER_URI);
  const engineDev = (t, d) => !!(t && d && t.real && d.real && HX.mcp && HX.mcp.connected);
  const apiOk = () => !!(HX.api && HX.api.inApp && typeof HX.api.post === 'function');

  function opFor(t, d, pi) {
    const p = d.params[pi], di = (t.devices || []).indexOf(d);
    return Object.assign({ trackId: t.id, param: 'devParam', key: [di, pi], realIndex: p.realIndex }, d.real ? { pluginIndex: d.index } : null);
  }

  function drawWave(cv, d) {
    if (!cv) return;
    if (cv.style) { cv.style.width = '100%'; cv.style.height = ''; }
    const w = Math.max(120, Math.round(cv.clientWidth || W));
    const ht = Math.max(48, Math.round(cv.clientHeight || H));
    const ctx = typeof HX.fitCanvas === 'function' ? HX.fitCanvas(cv, w, ht) : (cv.getContext && cv.getContext('2d'));
    if (cv.style) { cv.style.width = '100%'; cv.style.height = ''; }
    if (!ctx) return;
    if (typeof HX.fitCanvas !== 'function') { cv.width = w; cv.height = ht; }
    const s = st(d), L = layout(d);
    ctx.clearRect(0, 0, w, ht);
    ctx.fillStyle = 'rgba(18,22,30,0.9)';
    ctx.fillRect(0, 0, w, ht);
    if (L.loop) { ctx.fillStyle = 'rgba(90,220,150,0.18)'; ctx.fillRect(L.start * w, 0, (L.end - L.start) * w, ht); }
    else { ctx.fillStyle = 'rgba(90,175,255,0.12)'; ctx.fillRect(L.start * w, 0, (L.end - L.start) * w, ht); }
    const pk = s.peaks;
    if (pk && pk.length) {
      ctx.strokeStyle = 'rgba(120,210,255,0.85)'; ctx.lineWidth = 1;
      ctx.beginPath();
      for (let x = 0; x < w; x++) {
        const q = pk[Math.min(pk.length - 1, Math.floor((x / w) * pk.length))];
        ctx.moveTo(x + 0.5, ht / 2 - clamp(q[1], -1, 1) * (ht / 2 - 3));
        ctx.lineTo(x + 0.5, ht / 2 - clamp(q[0], -1, 1) * (ht / 2 - 3) + 1);
      }
      ctx.stroke();
    } else {
      ctx.fillStyle = 'rgba(174,184,204,0.8)'; ctx.font = '11px sans-serif'; ctx.textAlign = 'center';
      ctx.fillText(s.busy ? 'Loading…' : 'No sample: Load sample, or drop a file here', w / 2, ht / 2 + 4);
    }
    if (L.slices.length) {
      ctx.strokeStyle = 'rgba(255,195,75,0.85)'; ctx.setLineDash([2, 2]);
      L.slices.forEach((x) => { ctx.beginPath(); ctx.moveTo(Math.round(x * w) + 0.5, 0); ctx.lineTo(Math.round(x * w) + 0.5, ht); ctx.stroke(); });
      ctx.setLineDash([]);
    }
    ctx.strokeStyle = '#5ad8ff'; ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(L.start * w, 0); ctx.lineTo(L.start * w, ht);
    ctx.moveTo(Math.min(w - 1, L.end * w), 0); ctx.lineTo(Math.min(w - 1, L.end * w), ht);
    ctx.stroke();
  }

  function drawMpeCurve(cv, d) {
    const ctx = cv.getContext && cv.getContext('2d');
    if (!ctx) return;
    const w = cv.width = 110, hh = cv.height = 46;
    ctx.clearRect(0, 0, w, hh);
    ctx.fillStyle = 'rgba(18,22,30,0.85)'; ctx.fillRect(0, 0, w, hh);
    const curve = val(d, 'MPE Pressure Curve', 0), dz = val(d, 'MPE Deadzone', 0);
    ctx.strokeStyle = '#ff9d5c'; ctx.lineWidth = 1.6; ctx.beginPath();
    for (let i = 0; i <= 40; i++) {
      const x = i / 40;
      let y = 0;
      if (x > dz) { const u = (x - dz) / (1 - dz); y = Math.abs(curve) < 1e-4 ? u : Math.pow(u, Math.pow(3, -curve)); }
      const px = 4 + x * (w - 8), py = (hh - 4) - y * (hh - 8);
      if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
    }
    ctx.stroke();
  }

  /* the outline of the loaded file, from the app (it reads the file; the page never gets more than the outline) */
  async function loadPeaks(d, path, redraw) {
    const s = st(d);
    if (!path || !apiOk()) { s.peaks = null; s.err = path && !apiOk() ? 'The waveform needs HypnoDAW' : ''; redraw(); return; }
    if (s.peaksPath === path && s.peaks) { redraw(); return; }
    s.busy = true; redraw();
    try {
      const r = await HX.api.post('/api/daw/sounds/peaks', { path, width: W });
      if (d.samplePath !== path) return;                         /* another file was loaded meanwhile */
      s.peaks = r.peaks || null; s.seconds = r.seconds || 0; s.peaksPath = path; s.err = '';
    } catch (e) { s.peaks = null; s.err = e.message || 'cannot draw'; }
    s.busy = false; redraw();
  }

  function fileUriToPath(rawUri) {
    const s = String(rawUri || '').trim();
    if (!/^file:\/\//i.test(s)) return '';
    let p = s.replace(/^file:\/\//i, '');
    if (/^localhost(?=\/|$)/i.test(p)) p = p.slice('localhost'.length);
    else if (p && !p.startsWith('/') && !/^[A-Za-z](?::|%3a)/i.test(p)) p = '//' + p;
    p = p.replace(/(?:%[0-9A-Fa-f]{2})+/g, (m) => { try { return decodeURIComponent(m); } catch (e) { return m; } });
    if (/^\/+[A-Za-z]:[\\/]/.test(p)) p = p.replace(/^\/+/, '');
    if (/^\/{3,}/.test(p)) p = '//' + p.replace(/^\/+/, '');
    return p;
  }

  /* a path from a drop: a file from the desktop, or a sound row from the Browser (the app gets that one ready) */
  async function droppedPath(dt) {
    if (!dt) return '';
    const it = HX.browserDropFile ? HX.browserDropFile(dt) : null;
    if (it && apiOk()) {
      const S = HX.S || {};
      const r = await HX.api.post('/api/daw/sounds/place', { id: it.id, bpm: S.session && S.session.tempo, rate: S.session && S.session.sampleRate });
      return (r && r.path) || '';
    }
    const files = dt.files && dt.files.length ? Array.from(dt.files) : [];
    for (const f of files) if (f && typeof f.path === 'string' && f.path.trim()) return f.path.trim();
    const raw = (dt.getData && (dt.getData('text/uri-list') || dt.getData('text/plain'))) || '';
    const first = (raw.split(/\r?\n/).find((l) => l && !l.startsWith('#')) || '').trim();
    if (/^file:\/\//i.test(first)) return fileUriToPath(first);
    return /^\/|^[A-Za-z]:[\\/]|^\\\\/.test(first) ? first : '';
  }

  /* put a file in the plug-in: a real change to the session (plugin_set_file counts as one, so Save lights up) */
  async function setSample(t, d, path, redraw, nameEl) {
    if (!path) return false;
    const s = st(d);
    try {
      if (engineDev(t, d)) {
        s.busy = true; redraw();
        await HX.mcp.call('plugin_set_file', { id: t.id, pluginIndex: d.index, property: fileUri(d), path });
      }
      d.samplePath = path; s.peaks = null; s.peaksPath = ''; s.busy = false;
      if (nameEl) nameEl.textContent = baseName(path);
      if (HX.log) HX.log('mcp', 'sample · ' + d.name + ' · ' + baseName(path));
      await loadPeaks(d, path, redraw);
      return true;
    } catch (e) {
      s.busy = false; redraw();
      toast('Sample not loaded: ' + (e && e.message ? e.message : e), 4200);
      return false;
    }
  }

  async function readSample(t, d, redraw, nameEl) {
    const s = st(d);
    if (s.asked) return;
    s.asked = true;
    if (engineDev(t, d)) {
      try {
        const r = await HX.mcp.call('plugin_get_files', { id: t.id, pluginIndex: d.index });
        const f = ((r && r.files) || []).find((x) => x && x.uri === fileUri(d));
        if (f && f.value) d.samplePath = String(f.value);
      } catch (e) { /* the panel still works; it just does not know the file */ }
      if (isSampler(d)) {
        await readZones(t, d).catch(() => null);
        const fn = mounted.get(d);
        if (fn) fn();
      }
    }
    if (nameEl) nameEl.textContent = d.samplePath ? baseName(d.samplePath) : 'No sample';
    if (d.samplePath) await loadPeaks(d, d.samplePath, redraw); else redraw();
  }

  function ensureSamplerStyles() {
    if (typeof document === 'undefined' || !document.head || typeof document.createElement !== 'function') return;
    if (document.getElementById && document.getElementById('hxSamplerStyles')) return;
    const stEl = document.createElement('style');
    stEl.id = 'hxSamplerStyles';
    stEl.textContent = [
      '.hx-sampler-panel { min-width: 0; max-width: 100%; box-sizing: border-box; }',
      '.hx-sampler-panel button, .hx-sampler-panel .hx-zbtn { display: inline-flex; align-items: center; justify-content: center; background: var(--bg2, #27272d); color: var(--tx1, #d4d4d8); border: 1px solid var(--line2, #3a3a44); border-radius: 4px; padding: 2px 7px; font-size: 10.5px; font-weight: 500; cursor: pointer; user-select: none; line-height: 1.3; }',
      '.hx-sampler-panel button:hover, .hx-sampler-panel .hx-zbtn:hover { border-color: var(--acc, #e0895d); color: var(--tx0, #f4f4f5); }',
      '.hx-sampler-panel button.on, .hx-sampler-panel .hx-zbtn.on { background: var(--acc, #e0895d); border-color: var(--acc, #e0895d); color: var(--acc-ink, #140d02); font-weight: 600; }',
      '.hx-simpler-ext { display: grid; grid-template-columns: repeat(auto-fill, minmax(112px, 1fr)); gap: 5px 8px; padding: 6px; border-radius: 4px; background: rgba(15,17,22,0.55); border: 1px solid var(--line1, #262934); }',
      '.hx-simpler-ext-item { display: flex; flex-direction: column; gap: 2px; font-size: 10px; color: var(--tx2, #aeb8cc); min-width: 0; }',
      '.hx-simpler-ext-item input[type="range"] { width: 100%; accent-color: var(--acc, #e0895d); }',
      '.hx-simpler-ext-item select { background: var(--bg2, #27272d); color: var(--tx0, #f4f4f5); border: 1px solid var(--line2, #3a3a44); border-radius: 3px; font-size: 10px; padding: 1px 4px; }',
      '.hx-zone-editor { display: flex; flex-direction: column; gap: 5px; padding: 6px; border-radius: 4px; background: rgba(15,17,22,0.55); border: 1px solid var(--line1, #262934); }',
      '.hx-zone-list { display: flex; flex-direction: column; gap: 4px; max-height: 168px; overflow-y: auto; }',
      '.hx-zone-row { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; padding: 4px 5px; border-radius: 4px; background: rgba(255,255,255,0.03); border: 1px solid rgba(255,255,255,0.06); font-size: 10px; }',
      '.hx-zone-row.sel { border-color: var(--acc, #e0895d); background: rgba(224,137,93,0.08); }',
      '.hx-zone-row input[type="number"] { width: 42px; background: var(--bg1, #191b22); color: var(--tx0, #f4f4f5); border: 1px solid var(--line2, #3a3a44); border-radius: 3px; font-size: 10px; padding: 1px 3px; }',
    ].join('\n');
    document.head.appendChild(stEl);
  }

  function makeActionSpan(label, attrs, onActivate) {
    const el = h('span.hx-zbtn', Object.assign({ role: 'button', tabindex: '0' }, attrs || {}), label);
    el.addEventListener('click', (e) => {
      if (e && e.stopPropagation) e.stopPropagation();
      onActivate(e);
    });
    el.addEventListener('keydown', (e) => {
      if (e && (e.key === 'Enter' || e.key === ' ')) {
        if (e.preventDefault) e.preventDefault();
        onActivate(e);
      }
    });
    return el;
  }

  function buildSimplerExtControls(t, d, onChange) {
    const entries = [];
    for (let i = 0; i < SIMPLER_EXT_PORTS.length; i++) {
      const spec = SIMPLER_EXT_PORTS[i];
      const found = findAny(d, spec.names);
      if (found) entries.push({ spec, found });
    }
    if (!entries.length) return null;

    const grid = h('div.hx-simpler-ext', { 'data-simpler-ext': 'true' });
    const syncFns = [];

    entries.forEach(({ spec, found }) => {
      const p = found.p;
      const pMin = Number.isFinite(Number(p.min)) ? Number(p.min) : spec.min;
      const pMax = Number.isFinite(Number(p.max)) ? Number(p.max) : spec.max;
      const fmtVal = (v) => {
        if (spec.kind === 'enum') return spec.options[clamp(Math.round(v), 0, spec.options.length - 1)] || String(v);
        if (spec.kind === 'toggle') return v >= 0.5 ? 'On' : 'Off';
        const n = Number(v);
        const s = spec.step >= 1 ? String(Math.round(n)) : (spec.step >= 0.1 ? n.toFixed(1) : n.toFixed(2));
        return spec.unit ? s + ' ' + spec.unit : s;
      };
      const valSpan = h('span.mono', { style: { color: 'var(--tx0, #f4f4f5)' } }, fmtVal(p.v));
      const head = h('div', { style: { display: 'flex', justifyContent: 'space-between', gap: '4px' } },
        h('span', null, spec.label),
        valSpan);

      if (spec.kind === 'enum') {
        const sel = h('select', { 'aria-label': spec.label, 'data-simpler-port': spec.symbol },
          ...spec.options.map((opt, idx) => h('option', { value: String(idx), selected: Math.round(p.v) === idx }, opt)));
        sel.addEventListener('change', () => {
          const next = clamp(Math.round(Number(sel.value) || 0), pMin, pMax);
          if (HX.edit) HX.edit(opFor(t, d, found.pi), next, t.name + ' · ' + d.name + ' ' + spec.label);
          else p.v = next;
          valSpan.textContent = fmtVal(next);
          if (onChange) onChange();
        });
        syncFns.push(() => { sel.value = String(clamp(Math.round(p.v), pMin, pMax)); valSpan.textContent = fmtVal(p.v); });
        grid.append(h('div.hx-simpler-ext-item', null, head, sel));
      } else if (spec.kind === 'toggle') {
        const chk = h('input', { type: 'checkbox', checked: p.v >= 0.5, 'aria-label': spec.label, 'data-simpler-port': spec.symbol });
        chk.addEventListener('change', () => {
          const next = chk.checked ? 1 : 0;
          if (HX.edit) HX.edit(opFor(t, d, found.pi), next, t.name + ' · ' + d.name + ' ' + spec.label);
          else p.v = next;
          valSpan.textContent = fmtVal(next);
          if (onChange) onChange();
        });
        syncFns.push(() => { chk.checked = p.v >= 0.5; valSpan.textContent = fmtVal(p.v); });
        grid.append(h('label.hx-simpler-ext-item', { style: { flexDirection: 'row', alignItems: 'center', gap: '5px', cursor: 'pointer' } }, chk, h('span', null, spec.label)));
      } else {
        let before = Number(p.v);
        const rng = h('input', {
          type: 'range',
          min: String(pMin),
          max: String(pMax),
          step: String(spec.step),
          value: String(p.v),
          'aria-label': spec.label,
          'data-simpler-port': spec.symbol,
        });
        rng.addEventListener('pointerdown', () => { before = Number(p.v); });
        rng.addEventListener('input', () => {
          const next = clamp(Number(rng.value), pMin, pMax);
          if (HX.live) HX.live(opFor(t, d, found.pi), next);
          else p.v = next;
          valSpan.textContent = fmtVal(next);
          if (onChange) onChange();
        });
        rng.addEventListener('change', () => {
          const next = clamp(Number(rng.value), pMin, pMax);
          if (next !== before && HX.commit) {
            HX.commit(t.name + ' · ' + d.name + ' ' + spec.label, [Object.assign({}, opFor(t, d, found.pi), { before, after: next })]);
          } else if (HX.edit) {
            HX.edit(opFor(t, d, found.pi), next, t.name + ' · ' + d.name + ' ' + spec.label);
          }
          before = next;
          valSpan.textContent = fmtVal(next);
          if (onChange) onChange();
        });
        syncFns.push(() => { rng.value = String(p.v); valSpan.textContent = fmtVal(p.v); });
        grid.append(h('div.hx-simpler-ext-item', null, head, rng));
      }
    });

    return { el: grid, sync: () => syncFns.forEach((fn) => fn()) };
  }

  function buildZoneEditor(t, d) {
    let selectedIdx = 0;

    const countSpan = h('span', { style: { fontWeight: '600', fontSize: '11px', color: 'var(--tx0, #f4f4f5)' } }, '');
    const addBtn = makeActionSpan('+ Add Zone', {
      'data-zone-action': 'add',
      'aria-label': 'Add multi-sample zone',
      'data-info': 'Add a new key/velocity/round-robin zone (up to 64 zones)',
    }, async () => {
      if (HX.editBlocked && HX.editBlocked()) { toast(HX.editBlocked(), 3200); return; }
      const z = await addZone(t, d, { path: d.samplePath || '', loKey: 0, hiKey: 127, rootKey: 60 });
      if (z) {
        selectedIdx = Math.max(0, (d.zones || []).length - 1);
        renderZones();
      }
    });

    const kbdCv = h('canvas.hx-zone-kbd', {
      width: W,
      height: 44,
      style: { width: '100%', maxWidth: W + 'px', height: '44px', borderRadius: '4px', display: 'block', cursor: 'pointer' },
      'aria-label': 'Key-zone piano keyboard strip (C-2 to G8)',
      'data-info': 'Visual key-zone map across C-2..G8 · click a key to select its zone',
    });
    kbdCv.addEventListener('pointerdown', (e) => {
      const r = kbdCv.getBoundingClientRect ? kbdCv.getBoundingClientRect() : { left: 0, width: W };
      const key = clamp(Math.floor(((e.clientX - r.left) / Math.max(1, r.width || W)) * 128), 0, 127);
      const list = d.zones || [];
      const hit = list.findIndex((z) => key >= z.loKey && key <= z.hiKey);
      if (hit >= 0) {
        selectedIdx = hit;
        renderZones();
      }
    });

    const listEl = h('div.hx-zone-list');
    const editorEl = h('div.hx-zone-editor', { 'data-zone-editor': 'true' },
      h('div', { style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '6px' } }, countSpan, addBtn),
      kbdCv,
      listEl);

    function numInput(label, value, min, max, step, field, idx) {
      const inp = h('input', {
        type: 'number',
        min: String(min),
        max: String(max),
        step: String(step),
        value: String(value),
        'aria-label': 'Zone ' + (idx + 1) + ' ' + label,
        'data-zone-field': field,
      });
      inp.addEventListener('change', () => {
        const v = Number(inp.value);
        if (!Number.isFinite(v)) return;
        const patch = {};
        patch[field] = clamp(v, min, max);
        updateZone(t, d, idx, patch).then(() => renderZones());
      });
      return h('label', { style: { display: 'inline-flex', alignItems: 'center', gap: '2px' } },
        h('span', { style: { opacity: '0.75' } }, label),
        inp);
    }

    function renderZones() {
      const zones = Array.isArray(d.zones) ? d.zones : [];
      if (selectedIdx >= zones.length) selectedIdx = Math.max(0, zones.length - 1);
      countSpan.textContent = 'Multi-Sample Zones (' + zones.length + '/' + MAX_ZONES + ')';
      drawZoneKeyboard(kbdCv, zones, selectedIdx);
      listEl.textContent = '';
      if (Array.isArray(listEl.kids)) listEl.kids.length = 0;

      if (!zones.length) {
        listEl.append(h('div', { style: { fontSize: '10.5px', color: 'var(--tx3, #8b93a8)', padding: '2px 0' } },
          'Single-sample mode · click + Add Zone to layer up to 64 key/velocity/round-robin zones'));
        return;
      }

      zones.forEach((z, idx) => {
        const swatch = h('span', {
          style: { width: '7px', height: '7px', borderRadius: '50%', background: ZONE_COLORS[idx % ZONE_COLORS.length], flexShrink: '0' },
        });
        const sampleLbl = h('span', {
          style: { flex: '1 1 88px', minWidth: '64px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', color: 'var(--tx0, #f4f4f5)' },
          title: z.path || 'No sample',
        }, z.path ? baseName(z.path) : '(no file)');
        const pickBtn = makeActionSpan('File', {
          'data-zone-action': 'sample',
          'data-zone-idx': String(idx),
          'aria-label': 'Choose sample file for zone ' + (idx + 1),
        }, async () => {
          const p = HX.pickPath ? await HX.pickPath('open') : '';
          if (p) {
            await updateZone(t, d, idx, { path: p });
            renderZones();
          }
        });
        const loopOn = z.loop > 0;
        const loopBtn = makeActionSpan('Loop', {
          class: 'hx-zbtn' + (loopOn ? ' on' : ''),
          'data-zone-action': 'loop',
          'data-zone-idx': String(idx),
          'aria-pressed': String(loopOn),
          'aria-label': 'Toggle loop for zone ' + (idx + 1),
        }, async () => {
          await updateZone(t, d, idx, { loop: loopOn ? 0 : 1 });
          renderZones();
        });
        if (loopOn && loopBtn.classList) loopBtn.classList.add('on');
        const rmBtn = makeActionSpan('×', {
          'data-zone-action': 'remove',
          'data-zone-idx': String(idx),
          'aria-label': 'Remove zone ' + (idx + 1),
        }, async () => {
          await removeZone(t, d, idx);
          renderZones();
        });

        const row = h('div.hx-zone-row' + (idx === selectedIdx ? '.sel' : ''), {
          'data-zone-row': String(idx),
        },
          swatch,
          sampleLbl,
          pickBtn,
          numInput('Lo', z.loKey, 0, 127, 1, 'loKey', idx),
          numInput('Hi', z.hiKey, 0, 127, 1, 'hiKey', idx),
          numInput('Root', z.rootKey, 0, 127, 1, 'rootKey', idx),
          numInput('VLo', z.loVel, 0, 127, 1, 'loVel', idx),
          numInput('VHi', z.hiVel, 0, 127, 1, 'hiVel', idx),
          numInput('RRg', z.rrGroup, 0, 16, 1, 'rrGroup', idx),
          numInput('RRi', z.rrIdx, 0, 15, 1, 'rrIdx', idx),
          numInput('dB', z.gainDb, -60, 24, 0.5, 'gainDb', idx),
          numInput('Pan', z.pan, -1, 1, 0.05, 'pan', idx),
          numInput('Ct', z.tuneCents, -4800, 4800, 1, 'tuneCents', idx),
          loopBtn,
          rmBtn);

        row.addEventListener('click', () => {
          if (selectedIdx !== idx) {
            selectedIdx = idx;
            renderZones();
          }
        });
        row.addEventListener('dragover', (e) => { if (e.preventDefault) e.preventDefault(); if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy'; });
        row.addEventListener('drop', async (e) => {
          if (e.preventDefault) e.preventDefault();
          if (e.stopPropagation) e.stopPropagation();
          if (HX.editBlocked && HX.editBlocked()) { toast(HX.editBlocked(), 3200); return; }   // same guard as the panel drop
          let p = '';
          try { p = await droppedPath(e.dataTransfer); } catch (err) { toast('Not loaded: ' + ((err && err.message) || err), 4200); return; }
          if (p) {
            await updateZone(t, d, idx, { path: p });
            renderZones();
          }
        });
        listEl.append(row);
      });
    }

    renderZones();
    return { el: editorEl, sync: renderZones };
  }

  function syncModeBtn(b, on) {
    if (!b) return;
    b.classList.toggle('on', on);
    b.setAttribute('aria-pressed', String(on));
    if (b.style) {
      b.style.background = on ? 'var(--acc, #e0895d)' : 'var(--bg2, #27272d)';
      b.style.borderColor = on ? 'var(--acc, #e0895d)' : 'var(--line2, #3a3a44)';
      b.style.color = on ? 'var(--acc-ink, #140d02)' : 'var(--tx1, #d4d4d8)';
      b.style.fontWeight = on ? '600' : '500';
    }
  }

  function decorate(t, d, body) {
    const simp = isSimpler(d), samp = isSampler(d);
    if (!t || !body || (!simp && !samp)) return null;
    ensureSamplerStyles();

    const nameEl = h('span', { style: { flex: '1', minWidth: '0', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', fontSize: '12px' } },
      d.samplePath ? baseName(d.samplePath) : 'No sample');
    const loadBtn = h('button', {
      type: 'button',
      style: { flexShrink: '0', whiteSpace: 'nowrap', padding: '2px 8px', borderRadius: '4px', border: '1px solid var(--line2, #3a3a44)', background: 'var(--bg2, #27272d)', color: 'var(--tx0, #f4f4f5)', fontSize: '11px', cursor: 'pointer' },
      'data-info': 'Choose an audio file for ' + d.name + ' (or drop one on the waveform)',
    }, 'Load sample');
    const cv = h('canvas', {
      width: W, height: H,
      style: { width: '100%', maxWidth: W + 'px', height: H + 'px', borderRadius: '4px', display: 'block', touchAction: 'none', cursor: 'ew-resize' },
      'data-info': d.name + ' · drag the two markers to set where the sample starts and ends · drop an audio file to load it',
    });
    const note = h('div', { style: { fontSize: '11px', color: 'var(--tx2, #aeb8cc)' } });
    let simpExt = null;
    const redraw = () => {
      drawWave(cv, d);
      const L = layout(d), s = st(d);
      note.textContent = s.err ? s.err
        : simp && L.mode === 2 ? 'Slices play from ' + noteName(val(d, 'Slice Base Note', 36)) + ' upward, one note each (' + L.slices.length + ' slices)'
          : '';
      if (modeBtns) modeBtns.forEach((b, i) => syncModeBtn(b, i === L.mode));
      if (simpExt) simpExt.sync();
    };

    let modeBtns = null, modeRow = null;
    if (simp) {
      const initMode = layout(d).mode;
      modeBtns = MODES.map((label, i) => {
        const b = h('button', {
          type: 'button',
          'aria-pressed': String(i === initMode),
          'data-info': d.name + ' · mode: ' + label,
          style: { padding: '2px 8px', borderRadius: '4px', border: '1px solid var(--line2, #3a3a44)', background: 'var(--bg2, #27272d)', color: 'var(--tx1, #d4d4d8)', fontSize: '11px', fontWeight: '500', cursor: 'pointer' },
        }, label);
        syncModeBtn(b, i === initMode);
        b.addEventListener('click', () => {
          const f = find(d, 'Mode');
          if (f && HX.edit) HX.edit(opFor(t, d, f.pi), i, t.name + ' · ' + d.name + ' mode ' + label);
          redraw();
        });
        return b;
      });
      modeRow = h('div', { style: { display: 'flex', flexWrap: 'wrap', gap: '4px', minWidth: '0' } }, ...modeBtns);
    }

    /* markers: drag the one nearest the pointer; the value follows live, one undo step on release */
    let drag = null;
    const xOf = (e) => {
      const r = cv.getBoundingClientRect ? cv.getBoundingClientRect() : { left: 0, width: W };
      return clamp((e.clientX - r.left) / (r.width || W), 0, 1);
    };
    let endDragWin = null;
    cv.addEventListener('pointerdown', (e) => {
      if (e && typeof e.button === 'number' && e.button !== 0) return;   // right-click must not grab a marker
      const L = layout(d), x = xOf(e), r = cv.getBoundingClientRect ? cv.getBoundingClientRect() : { width: W };
      const px = (r.width || W) / W;
      const dS = Math.abs(x - L.start) * W * px, dE = Math.abs(x - L.end) * W * px;
      const which = dS <= dE ? 'Start' : 'End';
      if (Math.min(dS, dE) > GRAB * 2) return;
      const f = find(d, which);
      if (!f) return;
      if (e.preventDefault) e.preventDefault();
      if (cv.setPointerCapture && e.pointerId !== undefined) { try { cv.setPointerCapture(e.pointerId); } catch (_) {} }
      drag = { which, f, op: opFor(t, d, f.pi), before: f.p.v, last: f.p.v };
      HX.dragging = true;
      /* If the panel re-renders mid-drag the canvas is detached and never sees pointerup, which left
         HX.dragging stuck true app-wide; a one-shot window listener always ends the drag. */
      if (typeof window !== 'undefined' && window.addEventListener && !endDragWin) {
        endDragWin = () => release();
        window.addEventListener('pointerup', endDragWin, true);
        window.addEventListener('pointercancel', endDragWin, true);
        window.addEventListener('blur', endDragWin, true);
      }
    });
    cv.addEventListener('pointermove', (e) => {
      if (!drag) return;
      const L = layout(d), x = xOf(e);
      const v = Math.round((drag.which === 'Start' ? clamp(x, 0, L.end - MIN_GAP) : clamp(x, L.start + MIN_GAP, 1)) * 10000) / 10000;
      if (v === drag.last) return;
      drag.last = v;
      HX.live(drag.op, v);
      redraw();
    });
    const release = () => {
      if (endDragWin && typeof window !== 'undefined' && window.removeEventListener) {
        window.removeEventListener('pointerup', endDragWin, true);
        window.removeEventListener('pointercancel', endDragWin, true);
        window.removeEventListener('blur', endDragWin, true);
        endDragWin = null;
      }
      if (!drag) return;
      const g = drag; drag = null; HX.dragging = false;
      if (g.last !== g.before && HX.commit) HX.commit(t.name + ' · ' + d.name + ' ' + g.which.toLowerCase() + ' ' + g.last.toFixed(3), [Object.assign({}, g.op, { before: g.before, after: g.last })]);
      redraw();
    };
    cv.addEventListener('pointerup', release);
    cv.addEventListener('pointercancel', release);
    cv.addEventListener('lostpointercapture', release);

    loadBtn.addEventListener('click', async () => {
      if (HX.editBlocked && HX.editBlocked()) { toast(HX.editBlocked(), 3200); return; }
      const p = HX.pickPath ? await HX.pickPath('open') : '';
      if (!p) { if (!apiOk()) toast('Choosing a file needs HypnoDAW: drop a file on the waveform instead'); return; }
      await setSample(t, d, p, redraw, nameEl);
    });

    const wrap = h('div.hx-sampler-panel', { style: { display: 'flex', flexDirection: 'column', gap: '6px', width: '100%', minWidth: '0', maxWidth: '100%', padding: '6px 0', borderTop: '1px solid var(--bd, #2a3140)' } });
    wrap.addEventListener('dragover', (e) => { if (e.preventDefault) e.preventDefault(); if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy'; });
    wrap.addEventListener('drop', async (e) => {
      if (e.preventDefault) e.preventDefault();
      if (HX.editBlocked && HX.editBlocked()) { toast(HX.editBlocked(), 3200); return; }
      let p = '';
      try { p = await droppedPath(e.dataTransfer); } catch (err) { toast('Not loaded: ' + err.message, 4200); return; }
      if (p) await setSample(t, d, p, redraw, nameEl);
    });
    wrap.append(h('div', { style: { display: 'flex', alignItems: 'center', gap: '8px', minWidth: '0' } }, nameEl, loadBtn));
    if (modeRow) wrap.append(modeRow);
    wrap.append(cv, note);

    if (simp) {
      simpExt = buildSimplerExtControls(t, d, () => drawWave(cv, d));
      if (simpExt) wrap.append(simpExt.el);
      mounted.set(d, redraw);
    } else if (samp) {
      const mcv = h('canvas', { width: 110, height: 46, style: { width: '110px', height: '46px', borderRadius: '4px', flexShrink: '0' }, 'data-info': 'Pressure response: the curve and deadzone settings, drawn roughly' });
      const bend = val(d, 'MPE Bend Range', 48);
      wrap.append(h('div', { style: { display: 'flex', alignItems: 'center', gap: '8px', minWidth: '0', flexWrap: 'wrap', fontSize: '11px', color: 'var(--tx2, #aeb8cc)' } },
        mcv,
        h('div', { style: { minWidth: '0', flex: '1 1 120px' } },
          h('b', { style: { color: '#ff9d5c' } }, 'MPE'),
          h('div', null, 'Bend ±' + Math.round(bend) + ' st · pressure · slide · strike · lift'),
          h('div', { style: { opacity: '0.8' } }, 'Each one can drive filter, drive, LFO or effects'))));
      const zoneEd = buildZoneEditor(t, d);
      wrap.append(zoneEd.el);
      const drawM = () => drawMpeCurve(mcv, d);
      const prev = redraw;
      mounted.set(d, () => { prev(); drawM(); zoneEd.sync(); });
      if (typeof requestAnimationFrame === 'function') requestAnimationFrame(drawM); else drawM();
    }

    wrap._redraw = mounted.get(d);
    body.prepend(wrap);
    if (typeof requestAnimationFrame === 'function') requestAnimationFrame(redraw); else redraw();
    readSample(t, d, mounted.get(d), nameEl);
    return wrap;
  }

  if (HX.on) HX.on('param', (op) => {
    if (!op || op.param !== 'devParam') return;
    const t = HX.track && HX.track(op.trackId), d = t && t.devices && t.devices[op.key[0]];
    const fn = d && mounted.get(d);
    if (fn) fn();
  });

  HX.samplerUI = {
    decorate,
    layout,
    isSimpler,
    isSampler,
    noteName,
    fileUriToPath,
    SIMPLER_URI,
    SIMPLER_SLICES_URI,
    SAMPLER_URI,
    SAMPLER_ZONES_URI,
    MAX_ZONES,
    SIMPLER_EXT_PORTS,
    createDefaultZone,
    parseZones,
    serializeZones,
    readZones,
    writeZones,
    addZone,
    removeZone,
    updateZone,
    drawZoneKeyboard,
  };
})();
