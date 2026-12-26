/* HypnoDAW · Tune & Align: a gentle pitch and level editor for one audio clip (usually a vocal).
   Opens as a bottom panel. The app listens to the clip (POST /api/daw/tune-align/analyze), draws every note on a pitch
   grid with a suggested move, lets you accept or skip each one, plays the original and the tuned version, and writes
   "<clip> (tuned).wav" next to the original (POST /api/daw/tune-align/apply). The original file is never changed:
   the tuned file is imported as a new track and the original clip is muted, both undoable.
   The limits come from the app and are shown, never exceeded: only notes more than 20 cents off are moved, 35% of the
   way, at most 25 cents; level evening at most 4 dB. Notes that clash with the chord, or are far off, are asked, never moved. */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});
  const h = (...a) => HX.h(...a);
  const SVGNS = 'http://www.w3.org/2000/svg';

  const LIM = { minOff: 20, maxShift: 25, bigShift: 100, flag: 45, levelMax: 4, nudgeMs: 80, minNoteS: 0.03, joinGapS: 0.15, alignNearMs: 60 };
  const MODES = [{ id: 'gentle', label: 'Gentle', frac: 0.25, tip: 'Moves a note 25% of the way to in tune' },
    { id: 'natural', label: 'Natural', frac: 0.35, tip: 'Moves a note 35% of the way to in tune (recommended)' }];
  const NAMES = ['C', 'C♯', 'D', 'E♭', 'E', 'F', 'F♯', 'G', 'A♭', 'A', 'B♭', 'B'];
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const r1 = (v) => Math.round(v * 10) / 10;
  const fmtT = (s) => { const m = Math.floor(s / 60); return m + ':' + (s - m * 60).toFixed(1).padStart(4, '0'); };
  const SHARPS = ['C', 'C♯', 'D', 'D♯', 'E', 'F', 'F♯', 'G', 'G♯', 'A', 'A♯', 'B'];
  const FLATS = ['C', 'D♭', 'D', 'E♭', 'E', 'F', 'G♭', 'G', 'A♭', 'A', 'B♭', 'B'];
  /* note names follow the song key: flats in F, B♭, E♭, A♭, D♭ major (and D, G, C, F, B♭ minor), sharps elsewhere */
  function keyNames() {
    const k = HX.getSongKey && HX.getSongKey();
    const sess = HX.S && HX.S.session;
    if (!k || typeof k.root !== 'number' || k.scaleId === 'none' || (sess && sess._keyDefault)) return NAMES;
    const minor = /minor|aeolian|dorian|phrygian|locrian/.test(String(k.scaleId || ''));
    const major = ((k.root + (minor ? 3 : 0)) % 12 + 12) % 12;
    return [5, 10, 3, 8, 1].includes(major) ? FLATS : SHARPS;
  }
  const midiName = (m) => keyNames()[((Math.round(m) % 12) + 12) % 12] + (Math.floor(Math.round(m) / 12) - 1);
  const svg = (tag, attrs, ...kids) => {
    const el = document.createElementNS(SVGNS, tag);
    for (const k in (attrs || {})) if (attrs[k] != null && attrs[k] !== false) el.setAttribute(k, attrs[k]);
    kids.flat().forEach((k) => { if (k) el.append(k.nodeType ? k : document.createTextNode(k)); });
    return el;
  };

  let root = null, ui = null, st = null, audio = null;
  const urlCache = new Map();
  /* how far this note's start can move: 80 ms, less when the note is short (it keeps 30 ms) or when little room lies in
     front of it (the note before, or the clip's start): the same rule the app checks, so a nudge is never silently dropped */
  function spanStart() { const bpm = Number((HX.S.session && HX.S.session.tempo) || 120), c = st.clip; return c && c.len > 0 ? Math.max(0, st.offs * 60 / bpm) : 0; }
  const FULL_PATH = /^([A-Za-z]:)?[\\/]/;
  /* → { path, offs, folder } of a clip: in the app the file with exactly what the clip plays (it starts where the clip
     starts: offs 0), else the page's own note of the whole file and how many beats into it the clip begins */
  async function clipAudio(clip) {
    const known = clip.sourcePath || clip.path || '';
    if (clip.id != null && HX.api && HX.api.inApp && HX.mcp && HX.mcp.connected && HX.stemSeparate && HX.stemSeparate.clipFile) {
      const f = await HX.stemSeparate.clipFile(clip);
      if (f.path && f.offsetS != null) return { path: f.path, offs: 0, folder: f.folder || '' };
    }
    return { path: known || clip.source || '', offs: Number(clip.offs) || 0, folder: '' };
  }
  function guardFor(n) {
    const ps = st.data.notes.filter((x) => x.centre != null), i = ps.indexOf(n);
    return Math.max(i > 0 ? ps[i - 1].t1 : 0, spanStart());
  }
  function msRange(n) {
    const lead = n.t0 - guardFor(n);
    const hi = lead >= 0.0105 ? Math.min(LIM.nudgeMs, Math.floor((n.t1 - n.t0 - LIM.minNoteS) * 1000)) : 0;
    const lo = lead >= 0.15 ? LIM.nudgeMs : Math.max(0, Math.floor((lead - 0.0105) * 1000));
    return [-Math.min(LIM.nudgeMs, lo), Math.max(0, hi)];
  }
  function limitMs(n, ms, announce) {
    const [lo, hi] = msRange(n), v = r1(clamp(ms, lo, hi));
    if (announce && v !== r1(clamp(ms, -LIM.nudgeMs, LIM.nudgeMs)) && st) {
      say(lo === 0 && hi === 0 ? 'This note can’t be nudged: it is too close to the note before it, or too short.'
        : 'Nudged as far as it can go (' + fmtMs(v) + '): a note keeps at least 30 ms and needs room in front of it.', true);
    }
    return Math.abs(v) < 1 ? 0 : v;
  }
  const maxShift = () => (st && st.big ? LIM.bigShift : LIM.maxShift);   // 25 cents, or 100 only when "Allow bigger moves" is on

  function sessionDir() {
    const S = HX.S || {};
    const p = (S.session && (S.session.dir || S.session.path)) || HX.engineSessionPath || '';
    if (!p) return '';
    return /\.[A-Za-z0-9]{2,8}$/.test(p.split(/[\\/]/).pop()) ? p.replace(/[\\/][^\\/]*$/, '') : p;
  }
  const api = (url, body, opts) => HX.api.post(url, body, Object.assign({ timeoutMs: 600000 }, opts || {}));

  /* ── the chord track: chords in seconds of the audio file, and the song's key ── */
  async function chordInfo(clip, dur, offs) {
    const dir = sessionDir();
    if (!dir) return { chords: null, key: null };
    try {
      const ct = await api('/api/daw/chord-track/get', { session: dir });
      const S = HX.S || {};
      const bpm = Number(ct.bpm) || Number(S.session && S.session.tempo) || 120;
      const fileStart = (clip.start || 0) - (offs || 0);
      const chords = (ct.chords || []).map((c) => ({
        t0: (c.start_beat - fileStart) * 60 / bpm, t1: (c.start_beat + c.duration_beats - fileStart) * 60 / bpm, name: c.label,
      })).filter((c) => c.t1 > 0 && c.t0 < dur);
      return { chords: chords.length ? chords : null, key: ct.key || null };
    } catch (e) { return { chords: null, key: null }; }
  }

  /* ── what the person has decided ── */
  function gentleCents(n, frac) {
    if (typeof n.suggested_cents === 'number' && Number.isFinite(n.suggested_cents) && n.suggested_cents !== 0) {
      const baseMode = MODES.find((m) => m.id === (st && st.data && st.data.mode)) || MODES[1];
      const ratio = baseMode && baseMode.frac ? (frac / baseMode.frac) : 1;
      const base = (typeof n.raw_cents === 'number' && Number.isFinite(n.raw_cents)) ? n.raw_cents : n.suggested_cents;
      return r1(clamp(base * ratio, -maxShift(), maxShift()));   /* scale the unclipped move, clamp last */
    }
    return r1(clamp(-n.cents_off * frac, -maxShift(), maxShift()));
  }
  function formatReviewReason(reason) {
    const raw = String(reason || '').trim();
    if (!raw) return '';
    const m = raw.match(/\(([^)]+)\)/);
    const detail = m ? ' (' + m[1].replace(/_/g, ' ') + ')' : '';
    if (raw.startsWith('half_step_ambiguity')) return 'Sits on a half-step boundary between two chord/scale notes' + detail + ' — left untouched so you can choose.';
    if (raw.startsWith('avoid_tension_guard')) return 'Sits near a tense non-chord tone' + detail + ' — left untouched so you can choose.';
    if (raw.startsWith('large_deviation_guard')) return 'More than 62 cents from the nearest chord/scale anchor' + detail + ' — left untouched for your call.';
    return raw.replace(/_/g, ' ');
  }
  function initDecisions() {
    const frac = (MODES.find((m) => m.id === st.mode) || MODES[1]).frac;
    st.dec = {};
    st.data.notes.forEach((n) => {
      const d = { skip: false, cents: 0, db: n.level_even_db || 0, ms: 0 };
      if (n.action === 'fix') d.cents = gentleCents(n, frac);
      st.dec[n.id] = d;
    });
  }
  /* a gentle move toward a chosen neighbour note (MIDI number): 35% of the way, never more than 25 cents */
  function nudgeToward(n, targetMidi) {
    const dist = Math.abs(targetMidi - n.centre) * 100;
    return r1((targetMidi > n.centre ? 1 : -1) * Math.min(maxShift(), dist * 0.35));
  }
  function neighbours(n) {                 // the two notes the sung pitch sits between, lower first
    const r = Math.round(n.centre), other = r + (n.centre > r ? 1 : -1);
    return [Math.min(r, other), Math.max(r, other)];
  }
  const nudgeTowardChord = (n) => { const nb = neighbours(n); return nudgeToward(n, n.cents_off > 0 ? nb[1] : nb[0]); };
  function effectiveEdits() {
    const out = [];
    if (!st || !st.data || !Array.isArray(st.data.notes)) return out;   /* nothing analysed yet, or the analysis failed */
    st.data.notes.forEach((n) => {
      const d = st.dec[n.id];
      if (!d || d.skip || n.is_breath_or_sibilance) return;
      const shift = st.fixPitch ? clamp(d.cents, -maxShift(), maxShift()) : 0;
      const gain = st.fixLevel ? clamp(d.db, -LIM.levelMax, LIM.levelMax) : 0;
      const ms = limitMs(n, d.ms || 0, false);
      if (shift || gain || ms) out.push({ t0: n.t0, t1: n.t1, shift_cents: shift, gain_db: gain, nudge_ms: ms, guard_t: guardFor(n) });
    });
    return out;
  }
  function counts() {
    const c = { fix: 0, ask: 0, flag: 0, fine: 0 };
    st.data.notes.forEach((n) => {
      if (n.action === 'fix') c.fix++;
      else if (n.action === 'ask') c.ask++;
      else if (n.action === 'flag') c.flag++;
      else c.fine++;
    });
    const ed = effectiveEdits();
    c.moving = ed.filter((e) => e.shift_cents).length;
    c.timing = ed.filter((e) => e.nudge_ms).length;
    return c;
  }
  /* one undo step: the choices as text, and the notes as text. The notes only change on a split or a join, so every
     step in between holds the SAME piece of text (up to 100 steps used to hold a full copy of every note each) */
  const snap = () => {
    const notes = JSON.stringify(st.data.notes);
    if (st.notesText !== notes) st.notesText = notes;
    return { s: JSON.stringify({ dec: st.dec, fixPitch: st.fixPitch, fixLevel: st.fixLevel, mode: st.mode, big: st.big }), notes: st.notesText };
  };
  function pushUndo() {
    st.undo.push(snap());
    if (st.undo.length > 100) st.undo.shift();
    st.redo = [];
  }
  function restore(step) {
    const o = JSON.parse(step.s);
    st.dec = o.dec; st.fixPitch = o.fixPitch; st.fixLevel = o.fixLevel; st.mode = o.mode || st.mode;
    if (step.notes) st.data.notes = JSON.parse(step.notes);
    st.big = !!o.big;
    if (!st.data.notes.some((x) => x.id === st.sel)) st.sel = null;
    st.sel2 = null;
    syncSegs();
  }
  function undo(redo) {
    const from = redo ? st.redo : st.undo, to = redo ? st.undo : st.redo;
    if (!from.length) return;
    to.push(snap());
    restore(from.pop());
    drawAll();
  }
  function setDec(n, patch) {
    if (!n) return;
    pushUndo();
    st.dec[n.id] = Object.assign(st.dec[n.id] || { skip: false, cents: 0, db: 0, ms: 0 }, patch);
    drawAll();
  }

  /* ── drawing ── */
  function plotGeom() {
    /* a loop, not Math.min(...): a long take has thousands of notes; a NaN pitch or missing length never makes a NaN-wide plot */
    let lo = Infinity, hi = -Infinity;
    for (const n of st.data.notes) { const c = n.centre; if (c != null && isFinite(c)) { if (c < lo) lo = c; if (c > hi) hi = c; } }
    if (lo === Infinity) { lo = 57; hi = 72; } else { lo = Math.floor(lo) - 2; hi = Math.ceil(hi) + 2; }
    if (hi - lo < 9) { const m = Math.round((hi + lo) / 2); lo = m - 5; hi = m + 5; }
    const dur = isFinite(+st.data.duration) && +st.data.duration > 0 ? +st.data.duration : 1;
    const wrapW = ui.plot.clientWidth || 700;
    const pps = clamp((wrapW - 56) / Math.max(1, dur), 60, 320);
    const rowH = clamp(Math.floor(190 / (hi - lo)), 11, 22);
    return { lo, hi, pps, rowH, G: 44, T: 22, W: Math.round(44 + dur * pps + 12), H: 22 + (hi - lo) * rowH + 22 };
  }
  function drawAll() {
    if (!st || !st.data) return;
    const ae = document.activeElement;      // redraws replace the elements: put the keyboard focus back on the same control
    let back = null;
    if (ae && ae.closest) {
      if (ae.closest('[data-note]')) back = '[data-note="' + ae.closest('[data-note]').dataset.note + '"]';
      else if (ui.side.contains(ae)) back = ['side', Array.from(ui.side.querySelectorAll('button,input')).indexOf(ae)];
    }
    drawPlot();
    drawSummary();
    drawInspector();
    if (typeof back === 'string') { const el = ui.plot.querySelector(back); if (el && el.focus) el.focus({ preventScroll: true }); }
    else if (back && back[1] >= 0) { const el = ui.side.querySelectorAll('button,input')[back[1]]; if (el && el.focus) el.focus({ preventScroll: true }); }
    ui.fixPitch.checked = st.fixPitch;
    ui.fixLevel.checked = st.fixLevel;
    ui.big.checked = !!st.big;
    ui.joinBtn.disabled = !st.sel;
    ui.splitBtn.disabled = !st.sel;
    ui.applyBtn.disabled = st.busy || !effectiveEdits().length;
    ui.undoBtn.disabled = !st.undo.length;
  }
  function drawPlot() {
    const g = st.g = plotGeom();
    const s = svg('svg', { class: 'ta-svg', width: g.W, height: g.H, viewBox: '0 0 ' + g.W + ' ' + g.H, role: 'img',
      'aria-label': 'Notes of the clip on a pitch grid' });
    const X = (t) => g.G + t * g.pps, Y = (m) => g.T + (g.hi - m) * g.rowH;
    // pitch rows
    for (let m = g.lo; m <= g.hi; m++) {
      const pc = ((m % 12) + 12) % 12, black = [1, 3, 6, 8, 10].includes(pc);
      s.append(svg('rect', { x: g.G, y: Y(m + 0.5), width: g.W - g.G, height: g.rowH, class: 'ta-row' + (black ? ' blk' : '') }));
      if (pc === 0 || g.rowH >= 14 || pc % 2 === 0) s.append(svg('text', { x: g.G - 6, y: Y(m) + 3.5, class: 'ta-rowlbl', 'text-anchor': 'end' }, midiName(m)));
    }
    // seconds
    const dur = st.data.duration > 0 && isFinite(st.data.duration) ? st.data.duration : 0;   /* an empty clip: one tick at 0, never an endless ruler */
    for (let t = 0; t <= dur + 0.01; t += dur > 30 ? 5 : 1) {
      s.append(svg('path', { d: 'M' + X(t) + ' ' + g.T + ' V' + (g.H - 22), class: 'ta-tick' }));
      s.append(svg('text', { x: X(t) + 3, y: g.H - 8, class: 'ta-tlbl' }, fmtT(t)));
    }
    // chords
    (st.chords || []).forEach((c) => {
      const x0 = Math.max(g.G, X(c.t0)), x1 = Math.min(g.W, X(c.t1));
      if (x1 - x0 < 4) return;
      s.append(svg('rect', { x: x0 + 1, y: 2, width: x1 - x0 - 2, height: 16, rx: 4, class: 'ta-chord' }));
      if (x1 - x0 > 30) s.append(svg('text', { x: x0 + 6, y: 14, class: 'ta-chordlbl' }, c.name));
    });
    // pitch curve
    let d = '', pen = false;
    const step = st.data.pitch_step || 0.02;
    (st.data.pitch_curve || []).forEach((v, i) => {
      if (v == null || !isFinite(v) || v < g.lo - 1 || v > g.hi + 1) { pen = false; return; }
      d += (pen ? ' L' : ' M') + X(i * step).toFixed(1) + ' ' + Y(v).toFixed(1); pen = true;
    });
    s.append(svg('path', { d: d.trim(), class: 'ta-curve' }));
    // notes
    const nh = clamp(g.rowH * 0.72, 9, 15), labels = [];
    st.data.notes.forEach((n) => {
      const x0 = X(n.t0), w = Math.max(6, X(n.t1) - x0);
      const dd = st.dec[n.id] || {};
      if (n.centre == null) {                       // breath or sibilant: a small marker at the bottom, left alone
        s.append(svg('rect', { x: x0, y: g.H - 30, width: w, height: 4, rx: 2, class: 'ta-breath' }, svg('title', null, 'Breath or consonant: left alone')));
        return;
      }
      const y = Y(n.centre);
      const moving = !dd.skip && st.fixPitch && dd.cents;
      const nudged = !dd.skip && dd.ms;
      const kind = n.action === 'fix' || moving || nudged ? 'fix' : n.action;
      const grp = svg('g', { class: 'ta-note ta-n-' + kind + (dd.skip ? ' skipped' : '') + (st.sel === n.id ? ' sel' : '') + (st.sel2 === n.id ? ' sel sel2' : ''), tabindex: 0, role: 'button',
        'data-note': n.id, 'aria-label': noteLabel(n) });
      grp.append(svg('rect', { x: x0, y: y - nh / 2, width: w, height: nh, rx: nh / 2, class: 'ta-blob' }));
      if (moving) {                                  // where the note will sit after the fix: a bright line
        const ty = Y(n.centre + dd.cents / 100);
        grp.append(svg('path', { d: 'M' + x0 + ' ' + ty.toFixed(1) + ' H' + (x0 + w), class: 'ta-target' }));
      }
      if (nudged) {                                  // where the note will start after the nudge: a bright tick and a dashed lead
        const nx = x0 + dd.ms / 1000 * g.pps;
        grp.append(svg('path', { d: 'M' + x0 + ' ' + y.toFixed(1) + ' H' + nx.toFixed(1), class: 'ta-lead' }),
          svg('path', { d: 'M' + nx.toFixed(1) + ' ' + (y - nh / 2 - 2).toFixed(1) + ' V' + (y + nh / 2 + 2).toFixed(1), class: 'ta-target' }));
      }
      if (n.action === 'ask') grp.append(svg('text', { x: x0 + 4, y: y + 3.5, class: 'ta-q' }, '?'));
      if (n.action === 'flag') grp.append(svg('text', { x: x0 + 4, y: y + 3.5, class: 'ta-q' }, '!'));
      if (w > 34 && ((n.action !== 'ok' && n.action !== 'alone') || moving || nudged)) {
        let lab = n.action === 'fix' || moving ? (dd.cents > 0 ? '+' : '') + Math.round(dd.cents) + ' c' : (n.action === 'ask' ? 'chord?' : 'check');
        if (nudged) lab = (n.action === 'fix' || moving ? lab + ' · ' : '') + (dd.ms > 0 ? '+' : '') + Math.round(dd.ms) + ' ms';
        labels.push(svg('text', { x: x0 + w / 2, y: y - nh / 2 - 4, 'text-anchor': 'middle', class: 'ta-nl' }, lab));
      }
      const pick = (ev) => {
        if (st.noClick) return;                       // the click that ends a drag is not a selection
        if (ev && ev.shiftKey && st.sel && st.sel !== n.id) { st.sel2 = n.id; drawAll(); return; }
        st.sel2 = null;
        select(n.id);
      };
      grp.addEventListener('click', pick);
      grp.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); e.stopPropagation(); pick(); } });
      s.append(grp);
    });
    labels.forEach((l) => s.append(l));
    st.playhead = svg('path', { d: 'M0 ' + g.T + ' V' + (g.H - 22), class: 'ta-play', visibility: 'hidden' });
    s.append(st.playhead);
    ui.plot.replaceChildren(s);
  }
  function noteLabel(n) {
    if (n.centre == null) return 'Breath or consonant at ' + fmtT(n.t0) + ', left alone';
    return n.note + ' at ' + fmtT(n.t0) + ', ' + (Math.abs(n.cents_off) < 0.5 ? 'dead on pitch' : plural(Math.round(Math.abs(n.cents_off)) || 1, 'cent') + ' ' + (n.cents_off > 0 ? 'sharp' : 'flat')) + ': ' +
      ({ ok: 'in tune', alone: 'left alone', fix: 'gentle fix suggested', ask: 'clashes with the chord, your call', flag: 'far off, your call' }[n.action] || '');
  }
  function drawSummary() {
    const c = counts();
    const total = st.data.notes.filter((n) => n.centre != null).length;
    ui.summary.replaceChildren(...[
      h('span.ta-sum-main', null, total + ' notes · ' + c.moving + ' gentle fix' + (c.moving === 1 ? '' : 'es') + ' ready' + (c.timing ? ' · ' + c.timing + ' timing nudge' + (c.timing === 1 ? '' : 's') : '')),
      c.ask + c.flag ? h('span.ta-pill.ask', { 'data-info': 'Notes that clash with the chord, or are far off: you decide, nothing moves until you say so' }, (c.ask + c.flag) + ' to decide') : null,
      h('span.ta-pill.fine', null, c.fine + ' left as sung')].filter(Boolean));
  }
  function drawInspector() {
    const box = ui.side;
    const n = st.data.notes.find((x) => x.id === st.sel);
    box.replaceChildren();
    if (!n) {
      box.append(h('div.ta-ins-empty', null, 'Click a note to see what the app heard and what it suggests.'),
        h('p.ta-hint', null, 'Drag a note up or down to move its pitch, left or right to nudge its start (hold Shift for fine). Double-click to split it.'),
        h('p.ta-hint', null, 'Amber notes get a gentle fix. A yellow ? clashes with the chord and a red ! is far off: those wait for your decision.'));
      return;
    }
    const d = st.dec[n.id];
    if (n.centre == null) {
      box.append(h('div.ta-ins-title', null, 'Breath or consonant'), h('p', null, 'Not a sung note, so it is always left alone.'));
      return;
    }
    const off = Math.abs(n.cents_off) < 0.5 ? 'Dead on pitch' : plural(Math.round(Math.abs(n.cents_off)) || 1, 'cent') + ' ' + (n.cents_off > 0 ? 'sharp' : 'flat');
    box.append(h('div.ta-ins-title', null, n.note, h('small', null, ' · ' + fmtT(n.t0) + '–' + fmtT(n.t1))),
      h('div.ta-ins-sub', null, n.action === 'alone' ? 'Short ornament: left alone' : off + (n.chord_at_note ? ' · chord ' + n.chord_at_note : '')));
    if (n.action === 'ok') box.append(h('p', null, 'Within ' + LIM.minOff + ' cents of the note, so it is left as sung. That is the human feel.'));
    if (n.action === 'alone') box.append(h('p', null, 'Very short notes and slides are never moved.'));
    if (n.action === 'ask') {
      const reasonTxt = formatReviewReason(n.human_review_reason);
      box.append(h('div.ta-callout.ask', null, h('b', null, reasonTxt ? 'Your call (harmonic guard). ' : 'Clashes with the chord. '),
        reasonTxt || ((n.chord_at_note || 'The chord') + ' is playing and ' + n.note + ' is not in it. ' + n.suggest + ' is. Move it, or leave it as you sang it.')));
    }
    if (n.action === 'flag') {
      const reasonTxt = formatReviewReason(n.human_review_reason);
      box.append(h('div.ta-callout.flag', null, h('b', null, 'Far off. '),
        reasonTxt || ('More than ' + LIM.flag + ' cents from ' + n.note + ': maybe ' + n.suggest + ' was meant. Pick a direction below. Moves are capped at ' + LIM.maxShift + ' cents, so the note only goes partway.')));
    }
    if (n.action === 'fix' && n.harmonic_target && n.chord_at_note) {
      box.append(h('p.ta-keep', null, '✓ Chord-aware target: ' + n.harmonic_target + ' (fits ' + n.chord_at_note + ').'));
    }
    const row = h('div.ta-btnrow');
    if (n.action === 'fix') {
      row.append(h('button.btn.sm' + (!d.skip ? '.primary' : ''), { type: 'button', 'aria-pressed': String(!d.skip), 'data-info': 'Use the suggested gentle fix for this note',
        onclick: () => setDec(n, { skip: false, cents: d.cents || gentleCents(n, MODES.find((m) => m.id === st.mode).frac) }) }, 'Accept fix'));
    } else if (n.action === 'ask' || n.action === 'flag') {
      const nb = neighbours(n);
      const targets = n.action === 'flag' ? nb : [n.cents_off > 0 ? nb[1] : nb[0]];
      targets.forEach((m) => {
        const to = nudgeToward(n, m), acc = !d.skip && d.cents !== 0 && Math.sign(d.cents) === Math.sign(to);
        row.append(h('button.btn.sm' + (acc ? '.primary' : ''), { type: 'button', 'aria-pressed': String(acc), 'data-target': String(m),
          'data-info': 'Move this note partway toward ' + midiName(m) + ' (gentle: never more than ' + LIM.maxShift + ' cents)',
          onclick: () => setDec(n, { skip: false, cents: to }) }, 'Nudge toward ' + midiName(m) + ' (partway)'));
      });
    }
    if ((n.action === 'ok' || n.action === 'alone') && !d.skip && (d.cents || d.ms || (d.db && n.level_even_db !== d.db))) {
      row.append(h('button.btn.sm', { type: 'button', 'data-info': 'Put this note back exactly as sung: removes the pitch move and the start nudge',
        onclick: () => setDec(n, { skip: false, cents: 0, ms: 0 }) }, 'Reset to as sung'));
    }
    if (n.action !== 'ok' && n.action !== 'alone') {
      const left = d.skip || (d.cents === 0 && !d.ms && n.action !== 'fix');
      row.append(h('button.btn.sm' + (left ? '.on' : ''), { type: 'button', 'aria-pressed': String(left), 'data-info': 'Leave this note exactly as sung (Backspace)',
        onclick: () => setDec(n, { skip: true, cents: n.action === 'fix' ? d.cents : 0 }) }, 'Leave as sung'));
    }
    box.append(row);
    {
      const mx = maxShift();
      const sl = h('input', { type: 'range', min: -mx, max: mx, step: 1, value: clamp(d.cents, -mx, mx), 'aria-label': 'Pitch move in cents',
        oninput: (e) => { ui.centsVal.textContent = fmtC(+e.target.value); },
        onchange: (e) => setDec(n, { skip: false, cents: clamp(+e.target.value, -mx, mx) }) });
      ui.centsVal = h('b', null, fmtC(d.cents));
      box.append(h('label.ta-field', null, h('span', null, 'Pitch move ', ui.centsVal), sl, h('small', null, 'Up to ' + mx + ' cents: a gentle move keeps the human feel. Drag the note, or use ↑ ↓.')));
      const [mlo, mhi] = msRange(n);
      const ts = h('input', { type: 'range', min: mlo, max: mhi, step: 1, disabled: mlo === 0 && mhi === 0, value: d.ms || 0, 'aria-label': 'Start time nudge in milliseconds',
        oninput: (e) => { ui.msVal.textContent = fmtMs(+e.target.value); },
        onchange: (e) => setDec(n, { skip: false, ms: limitMs(n, +e.target.value, true) }) });
      ui.msVal = h('b', null, fmtMs(d.ms || 0));
      box.append(h('label.ta-field', null, h('span', null, 'Start time ', ui.msVal), ts, h('small', null, mlo === 0 && mhi === 0 ? 'This note is too close to its neighbour, or too short, to move its start.' : 'Up to ' + LIM.nudgeMs + ' ms earlier or later, less for a short note or little room. Drag sideways, or use Alt + ← →.')));
    }
    if (n.level_even_db) {
      const sl = h('input', { type: 'range', min: -LIM.levelMax, max: LIM.levelMax, step: 0.5, value: d.db, 'aria-label': 'Level change in dB',
        oninput: (e) => { ui.dbVal.textContent = fmtDb(+e.target.value); },
        onchange: (e) => setDec(n, { db: clamp(+e.target.value, -LIM.levelMax, LIM.levelMax) }) });
      ui.dbVal = h('b', null, fmtDb(d.db));
      box.append(h('label.ta-field', null, h('span', null, 'Level ', ui.dbVal), sl, h('small', null, 'This note is ' + Math.abs(n.level_even_db * 2).toFixed(0) + ' dB ' + (n.level_even_db > 0 ? 'quieter' : 'louder') + ' than the rest. Up to ' + LIM.levelMax + ' dB.')));
    }
    if (n.vibrato_depth_cents >= 10) box.append(h('p.ta-keep', null, '✓ Your vibrato (' + Math.round(n.vibrato_depth_cents) + ' cents) is kept.'));
    box.append(h('div.ta-btnrow', null,
      h('button.btn.sm', { type: 'button', 'data-info': 'Hear this note as sung', onclick: () => playRange('original', n.t0 - 0.25, n.t1 + 0.25) }, '▶ As sung'),
      h('button.btn.sm', { type: 'button', 'data-info': 'Hear this note with your fixes', onclick: () => playRange('tuned', n.t0 - 0.25, n.t1 + 0.25) }, '▶ With fixes')));
  }
  const plural = (v, w) => v + ' ' + w + (v === 1 ? '' : 's');
  const fmtC = (v) => (v > 0 ? '+' : '') + plural(Math.round(v), 'cent');
  const fmtMs = (v) => (v > 0 ? '+' : '') + Math.round(v) + ' ms';
  const fmtDb = (v) => (v > 0 ? '+' : '') + v.toFixed(1) + ' dB';

  function select(id) {
    st.sel = id;
    drawAll();
    const el = ui.plot.querySelector('[data-note="' + id + '"]');
    if (el && el.scrollIntoView && ui.plotWrap.scrollWidth > ui.plotWrap.clientWidth) {
      const g = st.g, n = st.data.notes.find((x) => x.id === id);
      const x = g.G + n.t0 * g.pps;
      if (x < ui.plotWrap.scrollLeft + 20 || x > ui.plotWrap.scrollLeft + ui.plotWrap.clientWidth - 60) ui.plotWrap.scrollLeft = Math.max(0, x - 80);
    }
    if (el && el.focus) el.focus({ preventScroll: true });
  }
  function stepSel(dir) {
    const ns = st.data.notes.filter((n) => n.centre != null);
    if (!ns.length) return;
    let i = ns.findIndex((n) => n.id === st.sel);
    i = i < 0 ? (dir > 0 ? 0 : ns.length - 1) : clamp(i + dir, 0, ns.length - 1);
    select(ns[i].id);
  }

  /* ── editing the notes themselves: drag (pitch up/down, start time sideways), split, join, align to a guide ── */
  const pitched = () => st.data.notes.filter((n) => n.centre != null);
  const svgEl = () => ui.plot.querySelector('svg');
  const timeAt = (clientX) => { const r = svgEl().getBoundingClientRect(); return (clientX - r.left - st.g.G) / st.g.pps; };
  const noteById = (id) => st.data.notes.find((x) => x.id === id);

  function onPlotDown(e) {
    if (e.button !== 0 || !st || !st.data || st.busy || st.drag) return;   /* not while the tuned copy is written, and one drag at a time */
    const grp = e.target.closest && e.target.closest('[data-note]');
    const n = grp && noteById(grp.dataset.note);
    if (!n || n.centre == null) return;
    const d = st.dec[n.id];
    const now = Date.now(), ld = st.lastDown;
    st.lastDown = { t: now, x: e.clientX, y: e.clientY, id: n.id };
    const dbl = !!(ld && ld.id === n.id && now - ld.t < 450 && Math.hypot(e.clientX - ld.x, e.clientY - ld.y) < 6);   // a double-click (no drag) splits where it lands
    st.drag = { n, d, x0: e.clientX, y0: e.clientY, c0: d.cents || 0, m0: d.ms || 0, mode: null, cents: d.cents || 0, ms: d.ms || 0, grp, dbl, atX: e.clientX, pid: e.pointerId };
    document.addEventListener('pointermove', onDragMove);
    document.addEventListener('pointerup', onDragEnd);
    document.addEventListener('pointercancel', onDragCancel);
    window.addEventListener('blur', onDragCancel);          /* another app or window took the pointer: no pointerup will come */
  }
  function endDragListeners() {
    document.removeEventListener('pointermove', onDragMove);
    document.removeEventListener('pointerup', onDragEnd);
    document.removeEventListener('pointercancel', onDragCancel);
    window.removeEventListener('blur', onDragCancel);
  }
  /* a second pointer (another finger, a pen beside the mouse) never moves or ends the first one's drag */
  const otherPointer = (D, e) => !!(D && e && D.pid != null && e.pointerId != null && e.pointerId !== D.pid);
  function onDragMove(e) {
    const D = st && st.drag;
    if (!D || otherPointer(D, e)) return;
    if (e.pointerType === 'mouse' && e.buttons === 0) return onDragEnd(e);   /* the button came up where the page could not see it */
    if (!D.grp.isConnected) {                 /* the plot was drawn again under the drag (a reply came back): find the note again */
      const again = ui.plot.querySelector('[data-note="' + D.n.id + '"]');
      if (!again) return onDragCancel();
      D.grp = again;
    }
    const dx = e.clientX - D.x0, dy = e.clientY - D.y0;
    if (!D.mode) {
      if (Math.hypot(dx, dy) < 4) return;
      D.mode = Math.abs(dy) >= Math.abs(dx) ? 'pitch' : 'time';
    }
    const fine = e.shiftKey ? 0.2 : 1;
    const g = st.g, n = D.n, nh = clamp(g.rowH * 0.72, 9, 15), y = g.T + (g.hi - n.centre) * g.rowH, x0 = g.G + n.t0 * g.pps;
    if (D.mode === 'pitch') {                 // 2 cents a pixel, a fifth of that with Shift; never past the limit, never snapped
      D.cents = r1(clamp(D.c0 - dy * 2 * fine, -maxShift(), maxShift()));
      let t = D.grp.querySelector('.ta-target');
      if (!t) { t = svg('path', { class: 'ta-target' }); D.grp.append(t); }
      const ty = g.T + (g.hi - (n.centre + D.cents / 100)) * g.rowH;
      t.setAttribute('d', 'M' + x0 + ' ' + ty.toFixed(1) + ' H' + (x0 + Math.max(6, (n.t1 - n.t0) * g.pps)));
      const capped = Math.abs(D.c0 - dy * 2 * fine) > maxShift();
      say(n.note + ': ' + fmtC(D.cents) + (capped ? ' (the most; turn on “Allow bigger moves” to go further)' : ''));
    } else {                                  // 1 pixel of drag is 1 pixel of time (a fifth with Shift), at most 80 ms
      const want = D.m0 + dx / g.pps * 1000 * fine;
      D.ms = limitMs(n, want, false);
      const stopped = Math.abs(D.ms - r1(clamp(want, -LIM.nudgeMs, LIM.nudgeMs))) >= 1;
      let t = D.grp.querySelector('.ta-target');
      if (!t) { t = svg('path', { class: 'ta-target' }); D.grp.append(t); }
      const nx = x0 + D.ms / 1000 * g.pps;
      t.setAttribute('d', 'M' + nx.toFixed(1) + ' ' + (y - nh / 2 - 2).toFixed(1) + ' V' + (y + nh / 2 + 2).toFixed(1));
      say(n.note + ': start ' + fmtMs(D.ms) + (stopped ? ' (as far as it can go: a note needs room in front of it and keeps 30 ms)' : ''), stopped);
    }
  }
  function onDragEnd(e) {
    const D = st && st.drag;
    if (otherPointer(D, e)) return;
    endDragListeners();
    if (!D) return;
    st.drag = null;
    if (!D.mode) {
      if (D.dbl) {
        st.lastDown = null; st.noClick = true;
        setTimeout(() => { if (st) st.noClick = false; }, 0);
        st.sel = D.n.id; st.sel2 = null;
        splitNote(D.n, timeAt(D.atX));
      }
      return;
    }
    st.noClick = true;
    setTimeout(() => { if (st) st.noClick = false; }, 0);
    const patch = { skip: false };
    if (D.mode === 'pitch') patch.cents = D.cents; else patch.ms = D.ms;
    if ((D.mode === 'pitch' && D.cents === D.c0 && !D.d.skip) || (D.mode === 'time' && D.ms === D.m0 && !D.d.skip)) { drawAll(); return; }
    st.sel = D.n.id; st.sel2 = null;
    setDec(D.n, patch);
    const el = ui.plot.querySelector('[data-note="' + D.n.id + '"]');
    if (el && el.focus) el.focus({ preventScroll: true });
    audition(D.n);
  }
  function onDragCancel(e) {
    if (otherPointer(st && st.drag, e)) return;
    endDragListeners();
    if (st) { const had = !!(st.drag && st.drag.mode); st.drag = null; if (st.data) drawAll(); if (had) say('The drag was cancelled: nothing changed.'); }
  }
  /* the one-note listen: only [note - 0.25 s, note + 0.25 s] is rendered, so it answers quickly */
  function audition(n) { if (!st || st.busy) return; playRange('tuned', Math.max(0, n.t0 - 0.25), n.t1 + 0.25); }

  /* keyboard: ↑ ↓ move pitch 5 cents (Shift 1), Alt + ← → move the start 5 ms (Shift 1) */
  function bump(n, kind, dir, fine) {
    const d = st.dec[n.id], step = fine ? 1 : 5;
    if (kind === 'pitch') setDec(n, { skip: false, cents: r1(clamp((d.cents || 0) + dir * step, -maxShift(), maxShift())) });
    else setDec(n, { skip: false, ms: limitMs(n, (d.ms || 0) + dir * step, true) });
  }

  function splitNote(n, at) {
    if (!n || n.centre == null) { say('Select a sung note to split.', true); return; }
    const t = r4(at);
    if (t - n.t0 < LIM.minNoteS || n.t1 - t < LIM.minNoteS) { say('Too close to the edge: a note can’t be shorter than 30 ms. Pick a spot nearer the middle.', true); return; }
    pushUndo();
    const b = JSON.parse(JSON.stringify(n));
    b.id = 's' + (++st.seq) + '-' + n.id; b.t0 = t; b.t1 = n.t1;
    n.t1 = t;
    st.dec[b.id] = Object.assign({}, st.dec[n.id], { ms: 0 });
    st.data.notes.splice(st.data.notes.indexOf(n) + 1, 0, b);
    st.sel = n.id; st.sel2 = null;
    fitNudges();
    say('Split at ' + fmtT(t) + '. Drag either half, or press J to join them again. The later half can’t start earlier: it touches the first.');
    drawAll();
  }
  const r4 = (v) => Math.round(v * 10000) / 10000;
  function fitNudges() { pitched().forEach((n) => { const d = st.dec[n.id]; if (d && d.ms) d.ms = limitMs(n, d.ms, false); }); }
  function splitSelected() {
    const n = noteById(st.sel);
    if (!n) { say('Click a note first, then split it (S, or double-click where to cut).', true); return; }
    const t = st.ptrT != null && st.ptrT > n.t0 && st.ptrT < n.t1 ? st.ptrT : (n.t0 + n.t1) / 2;
    splitNote(n, t);
  }
  const RANK = { alone: 0, ok: 1, fix: 2, ask: 3, flag: 4 };
  function joinNotes(a, b) {
    const ps = pitched(), ia = ps.indexOf(a), ib = ps.indexOf(b);
    if (ia < 0 || ib < 0 || Math.abs(ia - ib) !== 1) { say('Pick two notes next to each other to join them.', true); return; }
    if (ia > ib) { const t = a; a = b; b = t; }
    if (b.t0 - a.t1 > LIM.joinGapS) { say('These two notes are ' + Math.round((b.t0 - a.t1) * 1000) + ' ms apart (a breath or a rest): joining would bridge it. Join only notes that touch or nearly touch.', true); return; }
    pushUndo();
    const none = { skip: false, cents: 0, db: 0, ms: 0 };
    let la = Math.max(0, a.t1 - a.t0), lb = Math.max(0, b.t1 - b.t0);
    if (!(la + lb > 0)) { la = 1; lb = 1; }               // two zero-length notes: weigh them equally, never divide by 0
    const da = st.dec[a.id] || none, db = st.dec[b.id] || none;
    const keep = (RANK[b.action] > RANK[a.action]) ? b : a;
    const centre = (a.centre * la + b.centre * lb) / (la + lb);
    const j = Object.assign({}, JSON.parse(JSON.stringify(keep)), { id: a.id, t0: a.t0, t1: b.t1, centre: r4(centre) });
    j.note = midiName(centre);
    j.cents_off = r1((centre - Math.round(centre)) * 100); j.abs_cents = Math.abs(j.cents_off);
    st.dec[a.id] = { skip: da.skip && db.skip, cents: r1(clamp((da.cents * la + db.cents * lb) / (la + lb), -maxShift(), maxShift())),
      db: r1((da.db * la + db.db * lb) / (la + lb)), ms: da.ms || 0 };
    delete st.dec[b.id];
    const L = st.data.notes;
    L.splice(L.indexOf(a), 1, j);
    L.splice(L.indexOf(b), 1);
    st.sel = j.id; st.sel2 = null;
    fitNudges();
    say('Joined into one note, ' + fmtT(j.t0) + '–' + fmtT(j.t1) + '.');
    drawAll();
  }
  function joinSelected() {
    const a = noteById(st.sel);
    let b = noteById(st.sel2);
    if (a && !b) {                              // one note picked: join it with the next one
      const ps = pitched(), i = ps.indexOf(a);
      b = ps[i + 1];
      if (!b) { say('Select two neighbouring notes (Shift-click the second), then press J.', true); return; }
    }
    if (!a || !b) { say('Select two neighbouring notes (Shift-click the second), then press J.', true); return; }
    joinNotes(a, b);
  }
  function extendSel(dir) {
    const ps = pitched();
    const cur = noteById(st.sel2) || noteById(st.sel);
    if (!cur) return;
    const i = ps.indexOf(cur) + dir;
    if (i < 0 || i >= ps.length) return;
    if (!st.sel) st.sel = ps[i].id; else st.sel2 = ps[i].id === st.sel ? null : ps[i].id;
    drawAll();
  }

  /* right-click menu on a note */
  function closeMenu() { if (ui.menu) { ui.menu.remove(); ui.menu = null; } }
  function onPlotMenu(e) {
    const grp = e.target.closest && e.target.closest('[data-note]');
    const n = grp && noteById(grp.dataset.note);
    if (!n || n.centre == null) return;
    e.preventDefault();
    st.sel = n.id; st.sel2 = null;
    st.ptrT = timeAt(e.clientX);
    const at = clamp(st.ptrT, n.t0, n.t1);
    drawAll();
    closeMenu();
    const ps = pitched(), i = ps.indexOf(n);
    const item = (label, key, fn, off) => h('button.ta-mi', { type: 'button', role: 'menuitem', disabled: !!off, onclick: () => { closeMenu(); fn(); } }, h('span', null, label), key ? h('kbd', null, key) : null);
    ui.menu = h('div.ta-menu', { role: 'menu', 'aria-label': 'Note actions' },
      item('Split here', 'S', () => splitNote(noteById(n.id), at)),
      item('Join with next note', 'J', () => { const nx = pitched()[pitched().indexOf(noteById(n.id)) + 1]; if (nx) joinNotes(noteById(n.id), nx); }, !ps[i + 1]),
      item('Leave as sung', '⌫', () => setDec(noteById(n.id), { skip: true })));
    ui.menu.style.left = Math.min(e.clientX, innerWidth - 190) + 'px';
    ui.menu.style.top = Math.min(e.clientY, innerHeight - 120) + 'px';
    root.append(ui.menu);
    const f = ui.menu.querySelector('button:not([disabled])');
    if (f) f.focus();
  }
  function onMenuKey(e) {
    if (!ui.menu || !ui.menu.contains(e.target)) return false;
    const items = Array.from(ui.menu.querySelectorAll('button:not([disabled])')), i = items.indexOf(document.activeElement);
    if (e.key === 'ArrowDown') { e.preventDefault(); items[(i + 1) % items.length].focus(); return true; }
    if (e.key === 'ArrowUp') { e.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); return true; }
    return false;
  }

  /* "Allow bigger moves": off by default. Turning it off puts every move back within 25 cents. */
  function setBig(on) {
    pushUndo();
    st.big = !!on;
    if (!on) Object.keys(st.dec).forEach((k) => { st.dec[k].cents = clamp(st.dec[k].cents || 0, -LIM.maxShift, LIM.maxShift); });
    ui.big.checked = st.big;
    say(on ? 'Bigger moves are on: up to ' + LIM.bigShift + ' cents a note. The human feel is yours to protect.' : 'Back to the gentle limit: ' + LIM.maxShift + ' cents a note.');
    drawAll();
  }

  /* "Align to…": pull note starts part of the way toward another clip's onsets */
  function guideClips() {
    const out = [], tr = (HX.S && HX.S.session && HX.S.session.tracks) || [];
    tr.forEach((t) => (t.clips || []).forEach((c) => {
      if (c.kind !== 'audio' || c.id === st.clip.id) return;
      if (c.real || FULL_PATH.test(c.sourcePath || c.path || '')) out.push({ track: t, clip: c });   // a clip of the engine always has a file: it is asked for when chosen
    }));
    return out;
  }
  function offsetFor(g, offs) {
    const bpm = Number((HX.S.session && HX.S.session.tempo) || 120);
    return ((g.start || 0) - (offs || 0) - ((st.clip.start || 0) - st.offs)) * 60 / bpm;   // seconds to add to a guide time to get this clip's file time
  }
  async function alignToClip(g) {
    if (!st || !st.data || st.busy) return;
    closeMenu();
    const mine = st;
    try {
      const a = await clipAudio(g.clip);
      if (st !== mine) return;
      if (!FULL_PATH.test(a.path)) throw new Error((HX.stemSeparate && HX.stemSeparate.NO_CLIP_FILE) || 'The audio file of that clip was not found.');
      await alignTo(a.path, offsetFor(g.clip, a.offs), g.clip.name || g.track.name);
    } catch (e) { if (st === mine) say(HX.cleanEngineError ? HX.cleanEngineError(e.message || e) : (e.message || String(e)), true); }
  }
  async function alignTo(guidePath, offsetS, label) {
    if (!st || !st.data || st.busy) return;
    closeMenu();
    busy('Listening to “' + (label || 'the guide') + '”…');
    const mine = st;
    try {
      const notes = pitched().filter((n) => !st.dec[n.id].skip).map((n) => ({ id: n.id, t0: n.t0 }));
      const r = await api('/api/daw/tune-align/align', { guide: guidePath, notes, offset_s: offsetS || 0 });
      if (st !== mine) return;
      busy(null);
      if (!r.suggestions.length) { say('No note starts within ' + LIM.alignNearMs + ' ms of that clip, so nothing moved. Align only pulls starts that are already close.'); drawAll(); return; }
      pushUndo();
      let pulled = 0;
      r.suggestions.forEach((x) => { const d = st.dec[x.id], n = noteById(x.id); if (d && n) { d.ms = limitMs(n, x.nudge_ms, false); d.skip = false; if (d.ms) pulled++; } });
      if (!pulled) { say('Those starts have no room to move (too close to the note before, or too short), so nothing moved.'); drawAll(); return; }
      say('Pulled ' + pulled + ' note start' + (pulled === 1 ? '' : 's') + ' halfway toward ' + (label || 'the guide') + '. Nothing is snapped: Undo or drag any note to adjust.');
      drawAll();
    } catch (e) {
      if (st !== mine) return;
      busy(null);
      say(HX.cleanEngineError ? HX.cleanEngineError(e.message || e) : (e.message || String(e)), true);
    }
  }
  function openAlignMenu() {
    closeMenu();
    const gs = guideClips();
    const r = ui.alignBtn.getBoundingClientRect();
    ui.menu = h('div.ta-menu', { role: 'menu', 'aria-label': 'Align to' },
      h('div.ta-mh', null, 'Pull note starts toward…'),
      gs.length ? gs.map((g) => h('button.ta-mi', { type: 'button', role: 'menuitem', onclick: () => alignToClip(g) },
        h('span', null, (g.track.name || 'Track') + ' · ' + (g.clip.name || 'clip'))))
        : h('div.ta-mn', null, 'No other audio clip with a file in this session. Add the clip to follow (a lead vocal or drums), then try again.'),
      h('div.ta-mn', null, 'Only starts within ' + LIM.alignNearMs + ' ms are pulled, halfway. Nothing snaps to a grid.'));
    ui.menu.style.left = Math.min(r.left, innerWidth - 290) + 'px';
    ui.menu.style.bottom = (innerHeight - r.top + 4) + 'px';
    ui.menu.style.top = 'auto';
    root.append(ui.menu);
    const f = ui.menu.querySelector('button');
    if (f) f.focus(); else ui.alignBtn.focus();
  }

  /* ── listening: a rendered preview of the original or the tuned clip ── */
  async function previewUrl(which, t0, t1) {
    const edits = which === 'tuned' ? effectiveEdits() : [];
    const path = st.path, keep = st.formants;
    const key = JSON.stringify([path, edits, keep, st.big, t0 == null ? null : r1(t0), t1 == null ? null : r1(t1)]);
    if (urlCache.has(key)) return urlCache.get(key);
    const rep = await api('/api/daw/tune-align/preview', { path, edits, keep_formants: keep, allow_bigger: st.big, t0: t0 == null ? undefined : Math.max(0, t0), t1: t1 == null ? undefined : t1 });
    const r = await fetch('/api/daw/tune-align/audio?f=' + encodeURIComponent(rep.out), { headers: { 'X-Hypnomix': window.HX_TOKEN || '' }, cache: 'no-store' });
    if (!r.ok) throw new Error('the preview could not be played: press Play again');
    const url = URL.createObjectURL(await r.blob());
    urlCache.set(key, url);
    if (urlCache.size > 24) { const k = urlCache.keys().next().value; URL.revokeObjectURL(urlCache.get(k)); urlCache.delete(k); }
    return url;
  }
  function stopPlay(keepMix) {
    if (audio) { audio.pause(); audio = null; }
    if (st) { cancelAnimationFrame(st.raf); st.rid = (st.rid || 0) + 1; if (st.playhead) st.playhead.setAttribute('visibility', 'hidden'); }
    if (ui) { ui.playBtn.textContent = '▶ Play'; ui.playBtn.setAttribute('aria-pressed', 'false'); }
    if (!keepMix) endMix();
  }
  /* "Play with mix": the session plays from the note while the tuned preview is heard, the original clip muted for the
     time being (put back when it stops). Needs the engine; roughly in time, set by ear. */
  function mixPossible() { return !!(HX.mcp && HX.mcp.connected && st && st.clip && st.clip.real && HX.play && HX.locate); }
  async function startMix(fileT) {
    const bpm = Number((HX.S.session && HX.S.session.tempo) || 120);
    const beat = Math.max(0, (st.clip.start || 0) + (fileT - st.offs * 60 / bpm) * bpm / 60);
    if (!st.mixMuted) {
      await HX.mcp.call('region_mute', { region_id: st.clip.id, muted: true });
      st.mixMuted = true;
    }
    HX.locate(beat);
    await HX.play(beat);
  }
  async function endMix() {
    if (!st || !st.mixMuted) return;
    const id = st.clip.id, was = !!st.clipWasMuted;
    st.mixMuted = false;
    try { await HX.stop(); } catch (e) { /* the transport may already be stopped */ }
    try { await HX.mcp.call('region_mute', { region_id: id, muted: was }); } catch (e) { if (ui) say('Could not unmute the original clip: unmute it by hand.', true); }
  }
  /* resume: seconds into the rendered audio to start from (an Original / Tuned switch keeps its place) */
  async function playRange(which, t0, t1, resume) {
    stopPlay(true);
    const mine = st, rid = st.rid;
    ui.playBtn.textContent = 'Rendering…';
    try {
      const url = await previewUrl(which, t0, t1);
      if (st !== mine || st.rid !== rid) return;             // closed, or a newer Play replaced this one
      const base = t0 == null ? 0 : Math.max(0, t0);
      const a = new Audio(url);
      audio = a;
      st.which = which; st.playT0 = t0; st.playT1 = t1;
      if (resume > 0) a.currentTime = resume;
      ui.playBtn.textContent = '■ Stop'; ui.playBtn.setAttribute('aria-pressed', 'true');
      a.addEventListener('ended', () => { if (audio === a) stopPlay(); });
      a.addEventListener('error', () => { if (audio === a) { stopPlay(); if (st === mine) say('The preview could not be played: press Play again.', true); } });
      /* paused by the system, not by you (another app took the sound output, the window was put away): the button says
         Play again and the session is put back, never a Stop button over silence */
      a.addEventListener('pause', () => { if (audio === a && !a.ended) { stopPlay(); if (st === mine) say('Playback was interrupted: press Play to hear it again.'); } });
      const tick = () => {
        if (audio !== a || !st || !st.g || !st.playhead) return;
        const x = st.g.G + (base + a.currentTime) * st.g.pps;
        st.playhead.setAttribute('transform', 'translate(' + x + ' 0)');
        st.playhead.setAttribute('visibility', 'visible');
        st.raf = requestAnimationFrame(tick);
      };
      await a.play();
      if (audio !== a || st !== mine) return;
      tick();
      if (st.mixOn && which === 'tuned' && mixPossible() && !st.mixMuted) {
        st.clipWasMuted = !!st.clip.muted;
        await startMix(base + (resume || 0));
      }
    } catch (e) {
      if (e && e.name === 'AbortError') return;          // a newer Play replaced this one
      if (st !== mine) return;
      stopPlay();
      /* the render took longer than the click is good for, so the system would not start the sound: it is kept, and the
         next press plays at once */
      if (e && e.name === 'NotAllowedError') { say('The preview is ready: press Play again to hear it.'); return; }
      say(HX.cleanEngineError ? HX.cleanEngineError(e.message || e) : (e.message || String(e)), true);
    }
  }
  function say(msg, bad) {
    ui.status.textContent = msg;
    ui.status.classList.toggle('bad', !!bad);
  }

  /* ── apply: write the tuned file, import it as a new track, mute the original ── */
  function tunedPath() {
    const dir = st.folder || st.path.replace(/[\\/][^\\/]*$/, '');
    const sep = st.path.includes('\\') && !st.path.includes('/') ? '\\' : '/';
    const base = String(st.clip.name || 'Clip').replace(/\s*\(tuned(?: \d+)?\)$/i, '').replace(/[\\/:*?"<>|]+/g, '-').trim() || 'Clip';
    return dir + sep + base + ' (tuned).wav';       // the app picks "(tuned 2)", "(tuned 3)"... when that name is taken
  }
  /* the part of the file the clip plays, in seconds of the file */
  function clipSpan() {
    const bpm = Number((HX.S.session && HX.S.session.tempo) || 120), c = st.clip;
    if (!(c.len > 0)) return null;
    const a = Math.max(0, st.offs * 60 / bpm);
    return [a, a + c.len * 60 / bpm];
  }
  /* import + mute as ONE undo step: the two history entries the existing helpers make are joined (import first, so
     undo mutes back first, then removes the track) */
  function joinLastTwo(label) {
    const H = HX.S.history, n = H.length;
    if (n < 2 || !/^Import /.test(H[n - 2].label) || !/^Mute /.test(H[n - 1].label)) return false;
    const e = { label, ops: H[n - 2].ops.concat(H[n - 1].ops), source: 'you', t: Date.now() };
    H.splice(n - 2, 2, e);
    HX.emit('history');
    return true;
  }
  async function apply() {
    const edits = effectiveEdits();
    if (!edits.length || st.busy) return;
    if (HX.editBlocked && HX.editBlocked()) { say(HX.editBlocked(), true); return; }
    stopPlay();
    busy('Writing the tuned copy…');
    const mine = st, clip = st.clip, here = () => st === mine;   /* the editor may be closed, or opened on another clip, before this ends */
    try {
      const span = clipSpan();
      const rep = await api('/api/daw/tune-align/apply', { path: st.path, out: tunedPath(), edits, keep_formants: st.formants, allow_bigger: st.big, preserve_vibrato: true, span_s: span || undefined });
      const out = rep.out;
      let placed = false, one = false;
      const f = HX.findClip && HX.findClip(clip.id);
      if (HX.importAudio && HX.mcp && HX.mcp.connected) {
        if (here()) busy('Adding it to your session…');
        await HX.importAudio([out], { beat: Math.max(0, (clip.start || 0) - (span ? 0 : mine.offs)) });   // a rendered span starts where the clip starts
        if (f && f.clip) {
          await HX.commit('Mute ' + f.clip.name + ' (replaced by Tune & Align)', [{ trackId: f.track.id, param: 'regionMute', key: f.clip.id, before: !!f.clip.muted, after: true }]);
          one = joinLastTwo('Tune & Align ' + f.clip.name);
        }
        placed = true;
      }
      const verdict = rep.ok === false ? ' Heads-up: the check found ' + (rep.clicks ? rep.clicks + ' click(s)' : 'a changed vibrato') + '; listen before you keep it.' : ' Checked: no clicks, vibrato kept.';
      const name = out.split(/[\\/]/).pop();
      const msg = placed ? 'Added “' + name + '” as a new track and muted the original. ' + (one ? '⌘Z undoes both in one step.' : '⌘Z steps back through both changes.') + verdict
        : 'Tuned copy saved next to the original (' + name + '). Connect the engine to place it in the session.' + verdict;
      HX.toast && HX.toast(msg, 6000);
      if (here()) { say(msg, rep.ok === false); busy(null); if (placed) close(); }
    } catch (e) {
      const why = HX.cleanEngineError ? HX.cleanEngineError(e.message || e) : (e.message || String(e));
      if (here()) { busy(null); say(why, true); }
      else if (HX.toast) HX.toast('Tune & Align could not finish “' + (clip.name || 'the clip') + '”: ' + why, 6000);   /* the editor is gone: the failure still reaches you */
    }
  }
  function busy(msg) {
    if (!st || !ui) return;
    st.busy = !!msg;
    ui.busy.hidden = !msg;
    ui.busyMsg.textContent = msg || '';
    if (ui.applyBtn) ui.applyBtn.disabled = !!msg || !effectiveEdits().length;
  }

  /* ── open / close ── */
  function build() {
    ui = {};
    ui.title = h('span.ta-title', null, 'Tune & Align');
    ui.clipChip = h('span.ta-chip');
    ui.keyChip = h('span.ta-chip', { hidden: true });
    ui.modes = h('div.seg', { role: 'group', 'aria-label': 'How far each note is moved' }, MODES.map((m) =>
      h('button', { type: 'button', 'data-mode': m.id, 'data-info': m.tip, onclick: () => setMode(m.id) }, m.label)));
    ui.ab = h('div.seg', { role: 'group', 'aria-label': 'Which version to hear' },
      h('button', { type: 'button', 'data-ab': 'original', 'data-info': 'Hear the clip as sung', onclick: () => setAB('original') }, 'Original'),
      h('button', { type: 'button', 'data-ab': 'tuned', 'data-info': 'Hear the clip with your fixes', onclick: () => setAB('tuned') }, 'Tuned'));
    ui.playBtn = h('button.btn.sm#taPlay', { type: 'button', 'aria-pressed': 'false', 'data-info': 'Play the clip (Space). Switch Original and Tuned to compare', onclick: () => (audio ? stopPlay() : playRange(st.ab)) }, '▶ Play');
    ui.fixPitch = h('input', { type: 'checkbox', id: 'taFixPitch', onchange: (e) => { pushUndo(); st.fixPitch = e.target.checked; drawAll(); } });
    ui.fixLevel = h('input', { type: 'checkbox', id: 'taFixLevel', onchange: (e) => { pushUndo(); st.fixLevel = e.target.checked; drawAll(); } });
    ui.formants = h('input', { type: 'checkbox', id: 'taFormants', checked: true, onchange: (e) => { st.formants = e.target.checked; } });   /* previews are kept per setting (it is part of each one's key), so switching back is instant */
    ui.mixBtn = h('button.btn.sm#taMix', { type: 'button', 'aria-pressed': 'false', onclick: () => { if (!mixPossible()) return; st.mixOn = !st.mixOn; syncMix(); } }, '♫ Play with mix');
    ui.undoBtn = h('button.btn.sm', { type: 'button', 'data-info': 'Undo your last choice in this editor (⌘Z)', onclick: () => undo(false) }, '↶ Undo');
    ui.applyBtn = h('button.btn.sm.primary#taApply', { type: 'button', 'data-info': 'Write "<clip> (tuned).wav" next to the original and add it as a new track. The original is never changed', onclick: apply }, 'Apply gentle fixes');
    ui.closeBtn = h('button.btn.sm.ta-x', { type: 'button', 'aria-label': 'Close Tune & Align', 'data-info': 'Close (Esc)', onclick: close }, '✕');
    ui.splitBtn = h('button.btn.sm', { type: 'button', 'data-info': 'Cut the selected note in two where the pointer is (S), or double-click the note where you want the cut', onclick: splitSelected }, 'Split ', h('kbd', null, 'S'));
    ui.joinBtn = h('button.btn.sm', { type: 'button', 'data-info': 'Join the selected note with its neighbour: Shift-click the second note, then press J', onclick: joinSelected }, 'Join ', h('kbd', null, 'J'));
    ui.alignBtn = h('button.btn.sm#taAlign', { type: 'button', 'aria-haspopup': 'menu', 'data-info': 'Pull note starts part of the way toward another clip (a lead vocal or drums). Gentle: only starts within 60 ms, halfway', onclick: openAlignMenu }, 'Align to…');
    ui.big = h('input', { type: 'checkbox', id: 'taBig', onchange: (e) => setBig(e.target.checked) });
    ui.tools = h('div.ta-tools', { role: 'toolbar', 'aria-label': 'Edit notes' },
      h('div.seg', { role: 'group', 'aria-label': 'Cut and join' }, ui.splitBtn, ui.joinBtn),
      ui.alignBtn,
      h('label', { 'data-info': 'Off: a note moves 25 cents at most, the gentle limit. On: up to 100 cents when you drag or set it yourself' }, ui.big, 'Allow bigger moves'),
      h('span.ta-sp'),
      h('span.ta-tip', null, 'Drag a note up or down for pitch, sideways for its start. Shift = fine.'));
    ui.summary = h('div.ta-summary', { 'aria-live': 'polite' });
    ui.plot = h('div.ta-plot');
    ui.plotWrap = h('div.ta-plotwrap', null, ui.plot);
    ui.side = h('aside.ta-side', { 'aria-label': 'Selected note' });
    ui.status = h('span.ta-status', { role: 'status' });
    ui.busyMsg = h('b');
    ui.busy = h('div.ta-busy', { hidden: true, role: 'status' }, h('div.ta-spin'), ui.busyMsg, h('div.ta-bar', null, h('i')));
    const opts = h('div.ta-opts', null,
      h('label', { 'data-info': 'Fix notes that are more than 20 cents out of tune' }, ui.fixPitch, 'Fix out-of-tune notes gently'),
      h('label', { 'data-info': 'Even out notes that are clearly louder or quieter than the rest, by 4 dB at most' }, ui.fixLevel, 'Even out levels gently'),
      h('label', { 'data-info': 'Keep the singer’s tone when a note is moved (needs Rubber Band; otherwise a gentle shift is used)' }, ui.formants, 'Keep voice character'));
    root = h('section.ta-panel#taPanel', { role: 'region', 'aria-label': 'Tune & Align', tabindex: '-1', hidden: true },
      h('div.ta-head', null, ui.title, ui.clipChip, ui.keyChip, ui.modes, h('span.ta-sp'), ui.ab, ui.playBtn, ui.mixBtn, ui.undoBtn, ui.applyBtn, ui.closeBtn),
      h('div.ta-sub', null, ui.summary, opts),
      ui.tools,
      h('div.ta-body', null, ui.plotWrap, ui.side),
      h('div.ta-foot', null, h('span.ta-limits', null, 'Gentle by design: only notes more than ' + LIM.minOff + ' cents out are moved, part of the way, by ' + LIM.maxShift +
        ' cents at most. Level changes stay within ' + LIM.levelMax + ' dB. Vibrato and slides are kept. Nothing is snapped to a grid.'), ui.status),
      ui.busy);
    root.prepend(grip());
    root.addEventListener('keydown', onKey);
    ui.plot.addEventListener('pointerdown', onPlotDown);
    ui.plot.addEventListener('pointermove', (e) => { if (st && st.g && svgEl()) st.ptrT = timeAt(e.clientX); });
    ui.plot.addEventListener('contextmenu', onPlotMenu);
    root.addEventListener('pointerdown', (e) => { if (ui.menu && !ui.menu.contains(e.target) && e.target !== ui.alignBtn) closeMenu(); });
    document.body.append(root);
  }
  /* the panel's height: drag its top edge (or arrow keys on it); remembered; double-click goes back to the default */
  function setHeight(px) {
    const de = document.documentElement;
    if (!px) { de.style.removeProperty('--ta-h'); try { localStorage.removeItem('hx_ta_height'); } catch (e) {} return; }
    const v = Math.round(Math.max(240, Math.min(window.innerHeight - 140, px)));
    de.style.setProperty('--ta-h', v + 'px');
    try { localStorage.setItem('hx_ta_height', String(v)); } catch (e) {}
  }
  function grip() {
    try { const v = parseInt(localStorage.getItem('hx_ta_height') || '', 10); if (v > 0) setHeight(v); } catch (e) {}
    const g = h('div.ta-grip', { role: 'separator', 'aria-orientation': 'horizontal', 'aria-label': 'Panel height', tabindex: '0',
      'data-info': 'Drag to make the Tune & Align panel taller or shorter · double-click: default height' });
    g.addEventListener('pointerdown', (e) => {
      e.preventDefault(); g.setPointerCapture(e.pointerId);
      const y0 = e.clientY, h0 = root.getBoundingClientRect().height;
      const mv = (ev) => setHeight(h0 + (y0 - ev.clientY));
      const up = () => { g.removeEventListener('pointermove', mv); g.removeEventListener('pointerup', up); g.removeEventListener('pointercancel', up); };
      g.addEventListener('pointermove', mv); g.addEventListener('pointerup', up); g.addEventListener('pointercancel', up);
    });
    g.addEventListener('dblclick', () => setHeight(0));
    g.addEventListener('keydown', (e) => {
      if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return;
      e.preventDefault(); e.stopPropagation();
      setHeight(root.getBoundingClientRect().height + (e.key === 'ArrowUp' ? 24 : -24));
    });
    return g;
  }
  function onKey(e) {
    if (!st || e.target.matches('input[type=text],input[type=number]')) return;
    if (HX.modalOpen && HX.modalOpen()) return;          /* a dialog is open over the editor: its keys are its own (Esc closes it, not this) */
    const k = e.key;
    if (k === 'Escape') {
      e.preventDefault(); e.stopPropagation();
      if (st.drag) { onDragCancel(); return; }
      if (ui.menu) { closeMenu(); return; }
      close(); return;
    }
    if (onMenuKey(e)) return;
    if ((e.metaKey || e.ctrlKey) && (k === 'z' || k === 'Z')) { e.preventDefault(); e.stopPropagation(); undo(e.shiftKey); return; }
    if (e.metaKey || e.ctrlKey) return;
    /* the editor's keys stay in the editor. Left to travel on, S also soloed the selected track, the arrows also moved
       the track selection and the playhead, Space also started the song and Enter also went back to the start */
    const own = e.altKey ? (k === 'ArrowLeft' || k === 'ArrowRight')
      : (k === ' ' || k === 'Enter' || k === 'Backspace' || k === 'Delete' || k === 'ArrowUp' || k === 'ArrowDown' || k === 'ArrowLeft' || k === 'ArrowRight' || k === 's' || k === 'S' || k === 'j' || k === 'J');
    if (own) e.stopPropagation();
    if (!st.data) return;
    const inControl = e.target.matches('button,[role=button],input,select,summary,a[href]');
    /* still writing the tuned copy, or a note is being dragged: no edit lands in between (a focused control keeps its own keys) */
    if (st.busy || st.drag) { if (own && !inControl) e.preventDefault(); return; }
    /* a held key cuts, joins, skips or starts playback once, not many times a second */
    if (e.repeat && (k === 's' || k === 'S' || k === 'j' || k === 'J' || k === 'Enter' || k === ' ' || k === 'Backspace' || k === 'Delete')) { if (!inControl) e.preventDefault(); return; }
    const sn = st.data.notes.find((x) => x.id === st.sel);
    if (e.altKey && (k === 'ArrowLeft' || k === 'ArrowRight') && sn && sn.centre != null && !e.target.matches('input[type=range]')) {
      e.preventDefault(); bump(sn, 'time', k === 'ArrowRight' ? 1 : -1, e.shiftKey); return;
    }
    if (e.altKey) return;
    if (e.target.matches('input[type=range],input[type=checkbox]') && (k === ' ')) return;
    const n = sn;
    if ((k === 'ArrowUp' || k === 'ArrowDown') && n && n.centre != null && !e.target.matches('input[type=range],select')) {
      e.preventDefault(); bump(n, 'pitch', k === 'ArrowUp' ? 1 : -1, e.shiftKey);
    }
    else if (k === 's' || k === 'S') { if (!e.target.matches('input')) { e.preventDefault(); splitSelected(); } }
    else if (k === 'j' || k === 'J') { if (!e.target.matches('input')) { e.preventDefault(); joinSelected(); } }
    else if (e.shiftKey && (k === 'ArrowRight' || k === 'ArrowLeft')) { e.preventDefault(); extendSel(k === 'ArrowRight' ? 1 : -1); }
    else if (k === 'ArrowRight') { e.preventDefault(); st.sel2 = null; stepSel(1); }
    else if (k === 'ArrowLeft') { e.preventDefault(); st.sel2 = null; stepSel(-1); }
    else if (k === ' ' && !e.target.matches('button')) { e.preventDefault(); audio ? stopPlay() : playRange(st.ab); }
    else if ((k === 'Backspace' || k === 'Delete') && n && n.centre != null) { e.preventDefault(); setDec(n, { skip: true }); }
    else if (k === 'Enter' && n && n.centre != null && !e.target.matches('button,[role=button]')) {
      e.preventDefault();
      const d = st.dec[n.id];
      setDec(n, { skip: false, cents: d.cents || (n.action === 'ask' ? nudgeTowardChord(n) : gentleCents(n, MODES.find((m) => m.id === st.mode).frac)) });
    }
  }
  function setMode(id) {
    if (st.mode === id) return;
    pushUndo();
    st.mode = id;
    const frac = MODES.find((m) => m.id === id).frac;
    st.data.notes.forEach((n) => { if (n.action === 'fix' && !st.dec[n.id].skip) st.dec[n.id].cents = gentleCents(n, frac); });
    syncSegs(); drawAll();
  }
  function setAB(v) {
    st.ab = v; syncSegs();
    if (audio) { const pos = audio.currentTime; playRange(v, st.playT0, st.playT1, pos); }   // same place, other version
  }
  function syncMix() {
    const ok = mixPossible();
    ui.mixBtn.disabled = !ok;
    ui.mixBtn.classList.toggle('on', !!(st && st.mixOn && ok));
    ui.mixBtn.setAttribute('aria-pressed', String(!!(st && st.mixOn && ok)));
    ui.mixBtn.dataset.info = ok ? 'Hear the tuned clip with the rest of the song playing, from the note you are on. The original clip is muted while you listen, then put back'
      : 'Needs the audio engine and a clip from your session: connect the engine to hear the tuned clip with the mix';
    ui.mixBtn.title = ui.mixBtn.dataset.info;
  }
  function syncSegs() {
    syncMix();
    ui.modes.querySelectorAll('button').forEach((b) => b.classList.toggle('on', b.dataset.mode === st.mode));
    ui.ab.querySelectorAll('button').forEach((b) => { b.classList.toggle('on', b.dataset.ab === st.ab); b.setAttribute('aria-pressed', String(b.dataset.ab === st.ab)); });
    ui.modes.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.mode === st.mode)));
  }
  function close() {
    if (!root || root.hidden) return;
    stopPlay();
    root.hidden = true;
    document.documentElement.classList.remove('ta-open');
    urlCache.forEach((u) => URL.revokeObjectURL(u));
    urlCache.clear();
    closeMenu();
    if (st) endDragListeners();
    const back = st && st.opener;
    st = null;
    if (back && back.focus && document.contains(back)) back.focus();
  }

  /* the analysis as the editor needs it. A silent, very short or damaged file can come back with a missing length, pitch
     curve or note time: none of that reaches the drawing (NaN positions), the limits or the edits sent to the app */
  function sanitize(data) {
    const fin = (v) => typeof v === 'number' && isFinite(v);
    data.notes = data.notes.filter((n) => n && fin(n.t0) && fin(n.t1) && n.t1 >= n.t0);
    data.notes.forEach((n, i) => {
      if (n.id == null) n.id = 'n' + i;
      if (!fin(n.centre)) n.centre = null;                  // no pitch: drawn as a breath, never dragged or tuned
      if (!fin(n.cents_off)) n.cents_off = 0;
      if (n.level_even_db != null && !fin(n.level_even_db)) n.level_even_db = 0;
    });
    data.pitch_curve = Array.isArray(data.pitch_curve) ? data.pitch_curve : [];
    if (!(fin(data.duration) && data.duration > 0)) data.duration = data.notes.length ? data.notes[data.notes.length - 1].t1 : 0;
    return data;
  }

  /* spec: { path, name, start, offs, id } (a clip, or just a file for the tests). Opens the panel and listens to the audio. */
  async function openFile(clip, opener) {
    if (!(HX.api && HX.api.inApp)) { HX.toast && HX.toast('Tune & Align needs the HypnoMix app: open Studio from the app.', 4500); return; }
    let audioFile;
    try { audioFile = await clipAudio(clip); }
    catch (e) { HX.toast && HX.toast('Tune & Align could not open this clip: ' + (HX.cleanEngineError ? HX.cleanEngineError(e.message || e) : (e.message || String(e))), 5500); return; }
    const path = audioFile.path;
    /* a full path, or the file's name alone (the server finds it in the open session's audio folders) */
    if (!FULL_PATH.test(path) && !/^[^\\/]+\.(wav|aiff?|flac|mp3|ogg|m4a)$/i.test(path)) { HX.toast && HX.toast('This clip’s audio file is not available here. Import the audio file, then try again.', 4500); return; }
    if (!root) build();
    if (st) stopPlay();
    st = { clip, path, offs: audioFile.offs, folder: audioFile.folder, mode: 'natural', ab: 'tuned', data: null, dec: {}, undo: [], redo: [], sel: null, fixPitch: true, fixLevel: true,
      formants: true, big: false, sel2: null, seq: 0, drag: null, noClick: false, ptrT: null, busy: false, opener: opener || document.activeElement, chords: null };
    ui.clipChip.textContent = clip.name || path.split(/[\\/]/).pop();
    ui.keyChip.hidden = true;
    ui.plot.replaceChildren(); ui.summary.replaceChildren(); ui.side.replaceChildren(); say('');
    ui.applyBtn.disabled = true;
    root.hidden = false;
    document.documentElement.classList.add('ta-open');
    syncSegs();
    busy('Listening to the notes…');
    const mine = st;
    try {
      const ci = await chordInfo(clip, 1e9, mine.offs);
      const data = await api('/api/daw/tune-align/analyze', { path, key: ci.key || undefined, chords: ci.chords || undefined, mode: 'natural' });
      if (st !== mine) return;
      if (!data || !Array.isArray(data.notes)) throw new Error('The note analysis came back empty. Try opening the clip again.');
      sanitize(data);
      st.data = data;
      st.chords = ci.chords;
      if (ci.key) { ui.keyChip.textContent = 'Key: ' + ci.key; ui.keyChip.hidden = false; }
      initDecisions();
      st.mode = 'natural';
      busy(null);
      syncSegs();
      drawAll();
      const first = data.notes.find((n) => n.action === 'ask' || n.action === 'flag') || data.notes.find((n) => n.action === 'fix');
      if (first) select(first.id);
      if (!data.notes.length) say('No sung notes were found in this clip.', true);
      else if (!counts().moving && !counts().ask && !counts().flag) say('Everything is in tune. Nothing to fix.');
      root.focus({ preventScroll: true });
    } catch (e) {
      if (st !== mine) return;
      busy(null);
      say((HX.cleanEngineError ? HX.cleanEngineError(e.message || e) : (e.message || String(e))), true);
    }
  }
  function open(track, clip, opener) {
    const c = clip || (HX.findClip && S0().ui && HX.findClip(S0().ui.clipId) || {}).clip;
    if (!c || c.kind !== 'audio') { HX.toast && HX.toast('Select an audio clip first.'); return; }
    return openFile(c, opener);
  }
  const S0 = () => HX.S || {};

  /* the clip right-click menu and the Clip tab ask for these */
  function menuItems(t, c) {
    if (!c || c.kind !== 'audio') return [];
    return [{ sep: true }, { label: 'Tune & Align…', run: () => open(t, c) }];
  }
  function button(c) {
    if (!c || c.kind !== 'audio') return null;
    return h('button.btn.sm#clipTuneBtn', { type: 'button', 'data-info': 'Gently fix out-of-tune notes and uneven levels in this clip, with a before/after listen. The original is never changed',
      onclick: (e) => open(null, c, e.currentTarget) }, 'Tune…');
  }
  HX.tuneAlign = { open, openFile, close, menuItems, button, limits: LIM, alignTo, edits: effectiveEdits, notes: () => (st && st.data ? st.data.notes : []), splitNote: (id, t) => splitNote(noteById(id), t), isOpen: () => !!(root && !root.hidden) };
})();
