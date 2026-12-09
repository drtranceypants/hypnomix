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
  const SAMPLER_URI = 'urn:hypnomix:sampler:sample';
  const DROP_TYPE = 'application/x-hypnomix-audio';      /* a Browser sound row (js/browser.js) */
  const W = 360, H = 84, GRAB = 9, MIN_GAP = 0.005;
  const MODES = ['Classic', 'One-Shot', 'Slice'];
  const NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];

  function isSimpler(d) { return !!d && /hypnomix\s+simpler/i.test(d.name || ''); }
  function isSampler(d) { return !!d && /hypnomix\s+sampler/i.test(d.name || ''); }
  function noteName(n) { n = Math.max(0, Math.min(127, Math.round(n))); return NOTE_NAMES[n % 12] + (Math.floor(n / 12) - 2); }
  function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }

  /* the parameter called `name` ("Start"), and its index in the device */
  function find(d, name) {
    const ps = d.params || [];
    const re = new RegExp('^' + name + '$', 'i');
    for (let i = 0; i < ps.length; i++) if (re.test(String(ps[i].n || ps[i].symbol || '').trim())) return { p: ps[i], pi: i };
    return null;
  }
  function val(d, name, dflt) { const f = find(d, name); return f && isFinite(Number(f.p.v)) ? Number(f.p.v) : dflt; }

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
    if (!path || !apiOk()) { s.peaks = null; s.err = path && !apiOk() ? 'The waveform needs the HypnoMix app' : ''; redraw(); return; }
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
      '.hx-sampler-panel button { background: var(--bg2, #27272d); color: var(--tx1, #d4d4d8); border: 1px solid var(--line2, #3a3a44); border-radius: 4px; padding: 2px 8px; font-size: 11px; font-weight: 500; cursor: pointer; }',
      '.hx-sampler-panel button:hover { border-color: var(--acc, #e0895d); color: var(--tx0, #f4f4f5); }',
      '.hx-sampler-panel button.on { background: var(--acc, #e0895d); border-color: var(--acc, #e0895d); color: var(--acc-ink, #140d02); font-weight: 600; }',
    ].join('\n');
    document.head.appendChild(stEl);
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
    const redraw = () => {
      drawWave(cv, d);
      const L = layout(d), s = st(d);
      note.textContent = s.err ? s.err
        : simp && L.mode === 2 ? 'Slices play from ' + noteName(val(d, 'Slice Base Note', 36)) + ' upward, one note each (' + L.slices.length + ' slices)'
          : '';
      if (modeBtns) modeBtns.forEach((b, i) => syncModeBtn(b, i === L.mode));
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
    cv.addEventListener('pointerdown', (e) => {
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
      if (!drag) return;
      const g = drag; drag = null; HX.dragging = false;
      if (g.last !== g.before && HX.commit) HX.commit(t.name + ' · ' + d.name + ' ' + g.which.toLowerCase() + ' ' + g.last.toFixed(3), [Object.assign({}, g.op, { before: g.before, after: g.last })]);
      redraw();
    };
    cv.addEventListener('pointerup', release);
    cv.addEventListener('pointercancel', release);

    loadBtn.addEventListener('click', async () => {
      if (HX.editBlocked && HX.editBlocked()) { toast(HX.editBlocked(), 3200); return; }
      const p = HX.pickPath ? await HX.pickPath('open') : '';
      if (!p) { if (!apiOk()) toast('Choosing a file needs the HypnoMix app: drop a file on the waveform instead'); return; }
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

    if (samp) {
      const mcv = h('canvas', { width: 110, height: 46, style: { width: '110px', height: '46px', borderRadius: '4px', flexShrink: '0' }, 'data-info': 'Pressure response: the curve and deadzone settings, drawn roughly' });
      const bend = val(d, 'MPE Bend Range', 48);
      wrap.append(h('div', { style: { display: 'flex', alignItems: 'center', gap: '8px', minWidth: '0', flexWrap: 'wrap', fontSize: '11px', color: 'var(--tx2, #aeb8cc)' } },
        mcv,
        h('div', { style: { minWidth: '0', flex: '1 1 120px' } },
          h('b', { style: { color: '#ff9d5c' } }, 'MPE'),
          h('div', null, 'Bend ±' + Math.round(bend) + ' st · pressure · slide · strike · lift'),
          h('div', { style: { opacity: '0.8' } }, 'Each one can drive filter, drive, LFO or effects'))));
      const drawM = () => drawMpeCurve(mcv, d);
      const prev = redraw;
      mounted.set(d, () => { prev(); drawM(); });
      if (typeof requestAnimationFrame === 'function') requestAnimationFrame(drawM); else drawM();
    } else mounted.set(d, redraw);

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

  HX.samplerUI = { decorate, layout, isSimpler, isSampler, noteName, fileUriToPath, SIMPLER_URI, SAMPLER_URI };
})();
