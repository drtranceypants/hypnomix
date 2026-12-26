/* HypnoDAW · Chord Track (a lane at the top of the Arrangement, as in other full-featured DAWs).
   The song's chords as blocks on the timeline: click to select, double-click to pick the chord, drag to move,
   drag an edge to resize, Delete removes, ⌘/Ctrl+D duplicates. The lane's ⋯ menu starts from a genre, reads
   chords from a selected audio clip, sends the chords to a new MIDI track (Send to MIDI… picks voicing, pattern, octave, velocity and a gentle humanise) or clears them.
   Chords are kept with the session by /api/daw/chord-track/save (debounced) and read back on session open.
   Every edit is one step in Studio Undo History (HX.commitUndoable). Lane hooks live in js/arrange.js. */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX) return;
  const S = HX.S;
  const h = HX.h;

  const LANE_H = 36;
  const MIN_BEATS = 0.25;
  const EDGE_PX = 6;
  const SHOWN_KEY = 'hx.chordtrack.shown';
  const T = { id: '__chordtrack', name: 'Chord Track', kind: 'chord', devices: [], sends: [], isChordTrack: true };

  const SUFFIX = { maj: '', min: 'm', '7': '7', maj7: 'maj7', m7: 'm7', sus2: 'sus2', sus4: 'sus4', dim: 'dim', aug: 'aug', add9: 'add9', '5': '5', dim7: 'dim7', m7b5: 'm7b5' };
  const QUALITY_NAMES = [
    ['maj', 'Major'], ['min', 'Minor'], ['7', 'Dominant 7th'], ['maj7', 'Major 7th'], ['m7', 'Minor 7th'],
    ['sus2', 'Suspended 2nd'], ['sus4', 'Suspended 4th'], ['dim', 'Diminished'], ['aug', 'Augmented'],
    ['add9', 'Add 9'], ['5', 'Power chord (5)'], ['dim7', 'Diminished 7th'], ['m7b5', 'Half-diminished (m7♭5)'],
  ];
  const ROOTS = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B'];
  const SHARP = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  const PCS = { C: 0, 'B#': 0, 'C#': 1, Db: 1, D: 2, 'D#': 3, Eb: 3, Fb: 4, E: 4, 'E#': 5, F: 5, 'F#': 6, Gb: 6, G: 7, 'G#': 8, Ab: 8, A: 9, 'A#': 10, Bb: 10, B: 11, Cb: 11 };
  const FLATN = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B'];
  const pcOf = (n) => (n in PCS ? PCS[n] : -1);                                  // flat and sharp spellings alike
  const samePc = (a, b) => pcOf(a) >= 0 && pcOf(a) === pcOf(b);
  const stdName = (n) => (pcOf(n) < 0 ? n : ROOTS[pcOf(n)]);   // C, Db, D, Eb, E, F, F#, G, Ab, A, Bb, B
  const pretty = (n) => String(n || '').replace('#', '♯').replace(/^([A-G])b/, '$1♭');

  const CT = { chords: [], key: null, genre: null, shown: false, sel: null, dir: '', drag: null, busy: false, tried: false, genres: null, lastLoaded: '', saveTimer: 0, pending: null, subEl: null, warned: false, under: null };
  let pop = null;

  /* ── helpers ── */
  const clone = (x) => JSON.parse(JSON.stringify(x));
  const sorted = (l) => l.sort((a, b) => a.start_beat - b.start_beat);
  const labelOf = (c) => c.root + (SUFFIX[c.quality] || '') + (c.bass ? '/' + c.bass : '');
  const touch = () => { if (HX.arrange) HX.arrange.dirty = true; };
  const rerender = () => {
    touch();
    const ae = document.activeElement;
    const had = !!(ae && ae.closest && ae.closest('.th.chord')) && !(ae.classList && ae.classList.contains('ct-menu-btn'));
    if (HX.renderArrangeHeaders) HX.renderArrangeHeaders();
    if (had) { const el = document.querySelector('.th.chord'); if (el) el.focus(); }
  };
  const newId = () => 'cd' + Math.random().toString(36).slice(2, 9);
  const fix = (c) => { c.label = labelOf(c); return c; };
  const tempo = () => Number(S.session && (S.session.tempo || S.session.bpm)) || 120;
  const esc = (s) => String(s);
  async function api(method, url, body) {
    if (HX.api && method === 'GET' && HX.api.get) return HX.api.get(url);
    if (HX.api && method === 'POST' && HX.api.post) return HX.api.post(url, body || {});
    const r = await fetch(url, { method, headers: { 'Content-Type': 'application/json', 'X-Hypnomix': window.HX_TOKEN || '' }, body: method === 'POST' ? JSON.stringify(body || {}) : undefined });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error((j && (j.error || j.message)) || 'HTTP ' + r.status);
    return j;
  }
  const plain = (e) => String((e && e.message) || e || 'something went wrong').replace(/^Error:\s*/, '');

  function sessionDirSync() {
    const sess = (S && S.session) || {};
    const direct = sess.dir || sess.folder || sess.sessionDir || sess.session_dir;
    if (typeof direct === 'string' && direct.trim()) return direct.trim().replace(/[\\/]+$/, '');
    const raw = String(sess.path || sess.sessionPath || HX.engineSessionPath || (HX.engineState && HX.engineState.session) || '').trim();
    if (!raw || /^~/.test(raw) || raw.indexOf('/mock') === 0) return '';
    const s = raw.replace(/[\\/]+$/, '');
    return /[\\/][^\\/]+\.[A-Za-z]{3,8}$/.test(s) ? s.replace(/[\\/][^\\/]+$/, '') : s;
  }
  async function sessionDir() {
    const d = sessionDirSync();
    if (d) return d;
    if (!(HX.api && HX.api.inApp)) return '';
    try {
      const st = await api('GET', '/api/daw/state');
      const raw = String((st && (st.sessionDir || st.session_dir || st.dir || st.session || st.sessionPath)) || '').trim();
      if (!raw || /^~/.test(raw)) return '';
      return /\.ardour$/i.test(raw) ? raw.replace(/[\\/][^\\/]+$/, '') : raw.replace(/[\\/]+$/, '');
    } catch (e) { return ''; }
  }

  /* the key of the song as {tonic, mode}: from the session when it knows one */
  function songKey() {
    const sess = (S && S.session) || {};
    const k = sess._keyDefault && CT.key ? '' : String(sess.key || '').trim();   /* a stand-in song key gives way to the Chord Track's own */
    const sc = String(sess.scale || '').toLowerCase();
    const m = /^([A-Ga-g])([#b♯♭]?)/.exec(k);
    if (m) {
      const name = m[1].toUpperCase() + m[2].replace('♯', '#').replace('♭', 'b');
      const minor = /min|aeolian/.test(sc) || /\bm(in(or)?)?$/i.test(k.slice(m[0].length).trim());
      return { tonic: stdName(name), mode: minor ? 'minor' : 'major' };
    }
    if (CT.key) {
      const m2 = /^([A-G][#b]?)\s*(.*)$/.exec(CT.key);
      if (m2) return { tonic: stdName(m2[1]), mode: /^m(in)?/i.test(m2[2]) ? 'minor' : 'major' };
    }
    return { tonic: 'C', mode: 'major' };
  }

  /* ── hearing a chord: the engine's note preview on the selected MIDI track when there is one, else a short soft tone ── */
  const QI = { maj: [0, 4, 7], min: [0, 3, 7], '7': [0, 4, 7, 10], maj7: [0, 4, 7, 11], m7: [0, 3, 7, 10], sus2: [0, 2, 7], sus4: [0, 5, 7], dim: [0, 3, 6], aug: [0, 4, 8], add9: [0, 4, 7, 14], '5': [0, 7], dim7: [0, 3, 6, 9], m7b5: [0, 3, 6, 10] };
  function chordMidi(c) {
    const pc = Math.max(0, pcOf(c.root));
    const out = (QI[c.quality] || QI.maj).map((i) => 48 + pc + i);
    if (c.bass && pcOf(c.bass) >= 0) out.unshift(36 + pcOf(c.bass));
    return out;
  }
  let audCtx = null, audIdle = 0, audSleeping = false;
  /* a running AudioContext keeps the sound device and its render thread awake even in silence, so the preview
     context is put to sleep a moment after the last chord rings out and woken for the next one */
  function restAudition() {
    clearTimeout(audIdle);
    audIdle = setTimeout(() => {
      audIdle = 0;
      if (!(audCtx && audCtx.state === 'running' && audCtx.suspend)) return;
      try {
        audSleeping = true;
        const p = audCtx.suspend(), woke = () => { audSleeping = false; };
        if (p && p.then) p.then(woke, woke); else woke();
      } catch (e) { audSleeping = false; }
    }, 2500);
  }
  function audition(c) {
    if (!c) return;
    const notes = chordMidi(c);
    try {
      const B = HX.batchd, tr = HX.track && S.ui && S.ui.trackId ? HX.track(S.ui.trackId) : null;
      if (B && B.canPreviewNote && B.canPreviewNote() && HX.mcp && HX.mcp.connected && tr && tr.kind === 'midi') {
        notes.forEach((n) => B.previewNote(tr.id, n, 90, 700, 1).catch(() => {}));
        return;
      }
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      if (!audCtx) audCtx = new AC();
      /* Safari reports "interrupted" (not "suspended") after another app or a sleep took the sound device */
      if ((audCtx.state !== 'running' || audSleeping) && audCtx.state !== 'closed' && audCtx.resume) { const p = audCtx.resume(); if (p && p.catch) p.catch(() => {}); }
      restAudition();
      const now = audCtx.currentTime, amp = 0.25 / notes.length;       // all notes together peak near -12 dBFS
      notes.forEach((n) => {
        const f = 440 * Math.pow(2, (n - 69) / 12);
        const g = audCtx.createGain(), o1 = audCtx.createOscillator(), o2 = audCtx.createOscillator(), g2 = audCtx.createGain();
        o1.type = 'triangle'; o1.frequency.value = f; o2.type = 'sine'; o2.frequency.value = f * 2; g2.gain.value = 0.2;
        g.gain.setValueAtTime(0.0001, now); g.gain.linearRampToValueAtTime(amp, now + 0.01); g.gain.exponentialRampToValueAtTime(0.0001, now + 0.9);
        o1.connect(g); o2.connect(g2); g2.connect(g); g.connect(audCtx.destination);
        o1.start(now); o2.start(now); o1.stop(now + 0.95); o2.stop(now + 0.95);
      });
    } catch (e) {}
  }
  /* the seven in-key chords for the session key: I ii iii IV V vi vii° (or i ii° III iv v VI VII in a minor key) */
  function diatonic() {
    const k = songKey(), t = pcOf(k.tonic), flats = /b/.test(k.tonic) || (k.mode === 'major' ? ['F'].indexOf(k.tonic) >= 0 : ['D', 'G', 'C', 'F'].indexOf(k.tonic) >= 0);
    const major = k.mode === 'major';
    const steps = major ? [0, 2, 4, 5, 7, 9, 11] : [0, 2, 3, 5, 7, 8, 10];
    const q = major ? ['maj', 'min', 'min', 'maj', 'maj', 'min', 'dim'] : ['min', 'dim', 'maj', 'min', 'min', 'maj', 'maj'];
    const nums = major ? ['I', 'ii', 'iii', 'IV', 'V', 'vi', 'vii°'] : ['i', 'ii°', 'III', 'iv', 'v', 'VI', 'VII'];
    return steps.map((st, i) => ({ num: nums[i], root: (flats ? FLATN : ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'])[(t + st) % 12], quality: q[i] }));
  }

  /* the Chord Track's key becomes the song key (top bar, Piano Roll) when it is set, or when the song names none */
  function shareKey(k, onlyIfUnset) {
    const m = /^([A-Ga-g])([#b\u266F\u266D]?)\s*(.*)$/.exec(String(k || '').trim());
    if (!m || !HX.setSongKey) return;
    if (onlyIfUnset && !(S && S.session && S.session._keyDefault)) return;
    const root = ({ C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 }[m[1].toUpperCase()] + (/[#\u266F]/.test(m[2]) ? 1 : /[b\u266D]/.test(m[2]) ? 11 : 0)) % 12;
    HX.setSongKey(root, /^m(?!aj)|min|aeolian/i.test(m[3]) ? 'minor' : 'major');
  }

  /* ── state changes, each one undoable ── */
  function apply(list) {
    CT.chords = sorted(clone(list)).map(fix);
    if (CT.sel && !CT.chords.some((c) => c.id === CT.sel)) CT.sel = null;
    scheduleSave();
    rerender();
    if (HX.emit) HX.emit('chords');
  }
  function edit(label, after, extra) {
    const before = clone(CT.chords);
    const next = clone(after);
    const keyBefore = CT.key, genreBefore = CT.genre;
    const fn = extra || {};
    return HX.commitUndoable(label, {
      do: () => { if ('key' in fn) { CT.key = fn.key; shareKey(fn.key); } if ('genre' in fn) CT.genre = fn.genre; apply(next); },
      undo: () => { CT.key = keyBefore; CT.genre = genreBefore; apply(before); },
      redo: () => { if ('key' in fn) { CT.key = fn.key; shareKey(fn.key); } if ('genre' in fn) CT.genre = fn.genre; apply(next); },
    });
  }

  /* what is saved is a snapshot taken when the edit was made, so a session switch can never write one song's chords into another */
  function scheduleSave() {
    clearTimeout(CT.saveTimer);
    CT.editGen = (CT.editGen || 0) + 1;
    CT.pending = { dir: CT.dir || sessionDirSync(), chords: clone(CT.chords), key: CT.key, bpm: tempo(), genre: CT.genre };
    CT.saveTimer = setTimeout(save, 600);
  }
  async function save(keepalive) {
    clearTimeout(CT.saveTimer);
    const snap = CT.pending; CT.pending = null;
    if (!snap || !snap.dir) return;         // demo or unsaved session: the chords stay on this page only
    const body = { session: snap.dir, chords: snap.chords, key: snap.key, bpm: snap.bpm, genre: snap.genre };
    try {
      if (keepalive === true) {
        fetch('/api/daw/chord-track/save', { method: 'POST', keepalive: true, headers: { 'Content-Type': 'application/json', 'X-Hypnomix': window.HX_TOKEN || '' }, body: JSON.stringify(body) }).catch(() => {});
        return;
      }
      await api('POST', '/api/daw/chord-track/save', body);
      CT.warned = false;
    } catch (e) {
      if (!CT.warned) { CT.warned = true; HX.toast && HX.toast('The Chord Track could not be saved with the session: ' + plain(e) + ' Your chords are still here.', 5200); }
    }
  }
  const flush = () => (CT.pending ? save() : Promise.resolve());
  window.addEventListener('pagehide', () => { if (CT.pending) save(true); });
  async function load() {
    const dir = await sessionDir();
    if (!dir || dir === CT.lastLoaded) return;
    await flush();                          // the song we are leaving keeps its last edit
    CT.lastLoaded = dir; CT.dir = dir;
    const gen = CT.editGen || 0;
    try {
      const d = await api('POST', '/api/daw/chord-track/get', { session: dir });
      if (CT.lastLoaded !== dir || (CT.editGen || 0) !== gen) return;    // another song was opened or edited while this one was being read
      CT.chords = sorted(((d && d.chords) || []).map(fix));
      CT.key = (d && d.key) || null; CT.genre = (d && d.genre) || null; CT.sel = null;
      if (CT.key) shareKey(CT.key, true);
      if (CT.chords.length) { CT.shown = true; }
      rerender();
      if (HX.emit) HX.emit('chords');
    } catch (e) {
      if (CT.lastLoaded === dir) CT.lastLoaded = '';      // not read: showing the lane again, or reopening the song, tries once more
      HX.toast && HX.toast('Could not read the saved Chord Track: ' + plain(e), 4200);
    }
  }

  /* ── the music's beats ──
     A chord lies on the view's axis, like a clip. Where the tempo changes, a beat of the music is longer or shorter
     there (js/tempogrid.js), so what is counted in beats is put on the bars here, and counted in beats again for MIDI. */
  const asLaidOut = (list, from) => (HX.grid && HX.grid.map ? list.map((c) => {
    const a = HX.grid.view(from + c.start_beat);
    return Object.assign({}, c, { start_beat: a, duration_beats: HX.grid.view(from + c.start_beat + c.duration_beats) - a });
  }) : list);
  const asCounted = (list) => (HX.grid && HX.grid.map ? list.map((c) => {
    const a = HX.grid.music(c.start_beat);
    return Object.assign({}, c, { start_beat: Math.round(a * 1e4) / 1e4, duration_beats: Math.round((HX.grid.music(c.start_beat + c.duration_beats) - a) * 1e4) / 1e4 });
  }) : list);
  const firstBar = () => (HX.grid && HX.grid.map && HX.grid.pickup && HX.grid.pickup() ? HX.grid.get().barToBeat(2) : 0);
  /* where to listen for a new chord: at every bar line, and in the middle of a bar of four or more. Answers view beats. */
  function listenAt(from, to) {
    const tm = HX.grid && HX.grid.get && HX.grid.get();
    if (!tm || !HX.grid.music) return null;
    const m0 = HX.grid.music(from), m1 = HX.grid.music(to), at = [];
    for (let bar = Math.max(1, Math.floor(tm.beatToBar(m0) + 1e-6)); at.length < 20000; bar++) {
      const b = tm.barToBeat(bar), len = tm.barToBeat(bar + 1) - b, n = tm.meterAtBar(bar).divisionsPerBar;
      if (b >= m1 - 1e-6 || !(len > 0)) break;
      at.push(b);
      if (len >= 3 - 1e-6 && n >= 4 && n % 2 === 0) at.push(b + len / 2);
    }
    const inside = at.filter((b) => b > m0 + 0.05 && b < m1 - 0.05).map((b) => HX.grid.view(b));
    return [from, ...inside, to];
  }

  /* ── geometry ── */
  function chordAt(beat) { return CT.chords.find((c) => beat >= c.start_beat && beat < c.start_beat + c.duration_beats) || null; }
  function neighbours(c) {
    const i = CT.chords.indexOf(c);
    const prev = i > 0 ? CT.chords[i - 1] : null;
    const next = i >= 0 && i + 1 < CT.chords.length ? CT.chords[i + 1] : null;
    return { lo: prev ? prev.start_beat + prev.duration_beats : 0, hi: next ? next.start_beat : Infinity };
  }
  function freeGapAt(beat) {
    let lo = 0, hi = Infinity;
    CT.chords.forEach((c) => {
      const e = c.start_beat + c.duration_beats;
      if (e <= beat + 1e-6) lo = Math.max(lo, e);
      else if (c.start_beat >= beat - 1e-6) hi = Math.min(hi, c.start_beat);
    });
    return { lo, hi };
  }

  /* ── drawing (called from the Arrangement's canvas loop) ── */
  function draw(ctx, r, g) {
    const { X, w, colors } = g;
    ctx.fillStyle = colors['--bg1']; ctx.fillRect(0, r.y, w, r.hgt);
    const font = '600 12px ' + (colors['--ui'] || 'sans-serif');
    ctx.font = font; ctx.textBaseline = 'middle';
    const list = CT.drag && CT.drag.preview ? CT.drag.preview : CT.chords;
    const pos = HX.pos ? HX.pos() : -1;
    if (!CT.drag) markUnder(pos, true);
    if (!list.length) {
      ctx.fillStyle = colors['--tx3'];
      ctx.fillText('Double-click to add a chord, or use the ⋯ menu to start from a genre', 10, r.y + r.hgt / 2);
    }
    /* neighbours with the same chord read as one block (a four-bar Am is one Am); the lane stays readable zoomed out */
    const runs = [];
    list.forEach((c) => {
      const last = runs[runs.length - 1];
      if (last && last.label === c.label && Math.abs(last.end - c.start_beat) < 1e-6) { last.end = c.start_beat + c.duration_beats; last.ids.push(c.id); last.cuts.push(c.start_beat); }
      else runs.push({ label: c.label, root: c.root, quality: c.quality, start: c.start_beat, end: c.start_beat + c.duration_beats, ids: [c.id], cuts: [] });
    });
    const y = r.y + 4, bh = r.hgt - 9;
    const tw = (t) => ctx.measureText(t).width;
    runs.forEach((k) => { k.x0 = Math.round(X(k.start)) + 1; k.bw = Math.max(2, Math.round(X(k.end)) - 1 - k.x0); });
    runs.forEach((k) => {
      const x0 = Math.round(X(k.start)) + 1, x1 = Math.round(X(k.end)) - 1;
      if (x1 < 0 || x0 > w) return;
      const bw = Math.max(2, x1 - x0);
      const selHere = k.ids.indexOf(CT.sel) >= 0, sel = selHere && k.ids.length === 1, under = pos >= k.start && pos < k.end;
      ctx.save();
      ctx.beginPath();
      if (bw > 6 && ctx.roundRect) ctx.roundRect(x0, y, bw, bh, 2); else ctx.rect(x0, y, bw, bh);
      ctx.fillStyle = colors['--acc']; ctx.globalAlpha = sel ? 0.5 : under ? 0.34 : 0.2; ctx.fill();
      ctx.globalAlpha = sel || under ? 1 : 0.75; ctx.lineWidth = sel ? 2 : 1; ctx.strokeStyle = colors['--acc']; ctx.stroke();
      ctx.restore();
      if (selHere && !sel) {
        const m = list.find((c) => c.id === CT.sel), sx0 = Math.round(X(m.start_beat)) + 1, sx1 = Math.round(X(m.start_beat + m.duration_beats)) - 1;
        ctx.save(); ctx.fillStyle = colors['--acc']; ctx.globalAlpha = 0.3; ctx.fillRect(sx0, y, Math.max(2, sx1 - sx0), bh);
        ctx.globalAlpha = 1; ctx.lineWidth = 2; ctx.strokeStyle = colors['--acc']; ctx.strokeRect(sx0, y, Math.max(2, sx1 - sx0), bh); ctx.restore();
      }
      if (bw >= 8) k.cuts.forEach((b) => { const cx = Math.round(X(b)); ctx.fillStyle = colors['--acc']; ctx.globalAlpha = 0.35; ctx.fillRect(cx, y + 3, 1, bh - 6); ctx.globalAlpha = 1; });
      /* the name goes inside its own block, and only when it fits there; a block that is too narrow shows nothing of its own */
      const inner = bw - 8;
      ctx.font = font; ctx.fillStyle = colors['--tx0'];
      if (bw >= 14) {
        const pick = [k.label, k.label.split('/')[0], k.root].find((t) => tw(t) <= inner);
        if (pick) ctx.fillText(pick, x0 + 5, y + bh / 2 + 0.5);
      }
    });
    /* a stretch of narrow blocks that repeats one phrase says so once ("C–G–Am–F ×24"); a stretch with no repeat stays unlabelled
       (hover it, or watch the header, for the chord) rather than showing chords that are not there */
    for (let i = 0; i < runs.length;) {
      if (!(runs[i].bw < 14)) { i++; continue; }
      let j = i;
      while (j < runs.length && runs[j].bw < 14) j++;
      const grp = runs.slice(i, j), seq = grp.map((k) => k.label);
      let period = 0;
      for (let p2 = 1; p2 <= 8 && p2 * 2 <= seq.length && !period; p2++) if (seq.every((l, n) => l === seq[n % p2])) period = p2;
      if (period) {
        const phrase = seq.slice(0, period).join('–'), cnt = seq.length / period;
        const text = Number.isInteger(cnt) ? phrase + ' ×' + cnt : phrase + ' …';
        const gx0 = Math.max(0, grp[0].x0), gx1 = Math.min(w, grp[grp.length - 1].x0 + grp[grp.length - 1].bw);
        const t2 = [text, phrase].find((t) => tw(t) + 12 <= gx1 - gx0);
        if (t2) {
          ctx.fillStyle = colors['--bg1']; ctx.globalAlpha = 0.88; ctx.fillRect(gx0 + 3, y + 3, tw(t2) + 10, bh - 6); ctx.globalAlpha = 1;
          ctx.fillStyle = colors['--tx0']; ctx.fillText(t2, gx0 + 8, y + bh / 2 + 0.5);
        }
      }
      i = j;
    }
    ctx.fillStyle = colors['--line']; ctx.fillRect(0, r.y + r.hgt - 1, w, 1);
  }

  /* ── pointer: select, move, resize ── */
  function zoneOf(c, x, X) {
    const x0 = X(c.start_beat), x1 = X(c.start_beat + c.duration_beats), wpx = x1 - x0;
    const edge = Math.min(EDGE_PX, wpx / 3);
    if (x <= x0 + edge) return 'L';
    if (x >= x1 - edge) return 'R';
    return 'M';
  }
  function pointerDown(e, hit, g) {
    const { rect, B, X, lanesWrap } = g;
    const x = e.clientX - rect.left;
    const beat = B(x);
    const c = chordAt(beat);
    closePop();
    if (!c) { CT.sel = null; touch(); if (HX.locate) HX.locate(Math.max(0, HX.snapBeat ? HX.snapBeat(beat, e) : beat)); return; }
    CT.sel = c.id; touch(); audition(c);
    const zone = zoneOf(c, x, X);
    const { lo, hi } = neighbours(c);
    const orig = { start: c.start_beat, dur: c.duration_beats };
    const startX = e.clientX;
    CT.drag = { id: c.id, preview: null, moved: false };
    const snapB = (b, ev) => Math.max(0, HX.snapBeat ? HX.snapBeat(b, ev) : b);
    const move = (ev) => {
      if (!CT.drag) return;
      if (!CT.drag.moved && Math.abs(ev.clientX - startX) < 3) return;
      CT.drag.moved = true;
      const d = (ev.clientX - startX) / S.ui.zoom;
      let s = orig.start, du = orig.dur;
      if (zone === 'M') { s = snapB(orig.start + d, ev); s = Math.max(lo, Math.min(s, hi - orig.dur)); if (hi === Infinity) s = Math.max(lo, s); }
      else if (zone === 'L') { const end = orig.start + orig.dur; s = snapB(orig.start + d, ev); s = Math.max(lo, Math.min(s, end - MIN_BEATS)); du = end - s; }
      else { let end = snapB(orig.start + orig.dur + d, ev); end = Math.min(hi, Math.max(orig.start + MIN_BEATS, end)); du = end - orig.start; }
      CT.drag.preview = CT.chords.map((k) => (k.id === c.id ? Object.assign({}, k, { start_beat: s, duration_beats: du }) : k));
      lanesWrap.style.cursor = zone === 'M' ? 'grabbing' : 'ew-resize';
      touch();
    };
    const up = (ev) => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', up);
      window.removeEventListener('pointercancel', up);
      const d = CT.drag; CT.drag = null; lanesWrap.style.cursor = '';
      if (d && d.moved && d.preview && !(ev && ev.type === 'pointercancel')) {
        const label = zone === 'M' ? 'Move chord ' + c.label : 'Resize chord ' + c.label;
        edit(label, d.preview);
      }
      touch();
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up);
    window.addEventListener('pointercancel', up);
  }

  function dblclick(hit, e, g) {
    const c = chordAt(hit.beat);
    if (c) { CT.sel = c.id; touch(); openPicker(c, e.clientX, e.clientY); return true; }
    const at = Math.max(0, HX.snapBeat ? HX.snapBeat(hit.beat, e) : hit.beat);
    addChordAt(at, e.clientX, e.clientY);
    return true;
  }
  function addChordAt(at, px, py) {
    const gap = freeGapAt(at);
    const room = Math.min(HX.noteToView ? HX.noteToView(at, 4) : 4, gap.hi - at);
    if (room < MIN_BEATS - 1e-6) { HX.toast && HX.toast('There is no room for a chord here. Make the next chord shorter first.', 3600); return null; }
    const k = songKey();
    const c = fix({ id: newId(), start_beat: at, duration_beats: room, root: k.tonic, quality: k.mode === 'minor' ? 'min' : 'maj', bass: null, label: '' });
    edit('Add chord ' + labelOf(c), CT.chords.concat([c]));
    CT.sel = c.id;
    setTimeout(() => { const cur = CT.chords.find((x) => x.id === c.id); if (cur && px != null) openPicker(cur, px, py); }, 30);
    return c;
  }

  /* ── picker: root, quality, bass note ── */
  function closePop() {
    if (!pop) return;
    document.removeEventListener('pointerdown', pop._down, true);
    document.removeEventListener('keydown', pop._key, true);
    const prev = pop._prev; pop.remove(); pop = null;
    try { prev && prev.focus && prev.focus(); } catch (e) {}
  }
  function placePop(el, x, y) {
    el.style.left = '8px'; el.style.top = '8px';
    document.body.append(el);
    const r = el.getBoundingClientRect();
    el.style.left = Math.max(8, Math.min(x, (window.innerWidth || 1280) - r.width - 8)) + 'px';
    el.style.top = Math.max(8, Math.min(y + 12, (window.innerHeight || 800) - r.height - 8)) + 'px';
  }
  function select(opts, value, label) {
    const s = h('select.ct-sel', { 'aria-label': label });
    opts.forEach(([v, t]) => s.append(h('option', { value: v }, t)));
    s.value = value;
    return s;
  }
  function openPicker(chord, x, y) {
    closePop();
    const id = chord.id;
    const cur = () => CT.chords.find((c) => c.id === id);
    const rootOpts = ROOTS.slice();
    if (rootOpts.indexOf(chord.root) < 0) rootOpts.unshift(chord.root);
    const rootSel = select(rootOpts.map((r) => [r, pretty(r)]), chord.root, 'Chord root');
    const qualSel = select(QUALITY_NAMES, chord.quality, 'Chord quality');
    const bassOpts = [['', 'Same as root']].concat(ROOTS.map((r) => [r, pretty(r)]));
    if (chord.bass && ROOTS.indexOf(chord.bass) < 0) bassOpts.push([chord.bass, pretty(chord.bass)]);
    const bassSel = select(bassOpts, chord.bass || '', 'Bass note');
    const big = h('div.ct-pop-name', { 'aria-live': 'polite' }, chord.label);
    const pal = h('div.ct-pal', { role: 'group', 'aria-label': 'Chords in the key of the song' }, diatonic().map((d) => {
      const lbl = d.root + (SUFFIX[d.quality] || '');
      return h('button.ct-pal-btn', { type: 'button', title: lbl, 'aria-label': d.num + ', ' + lbl,
        onclick: () => { rootSel.value = d.root; if (!Array.from(rootSel.options).some((o) => o.value === d.root)) { rootSel.prepend(h('option', { value: d.root }, pretty(d.root))); rootSel.value = d.root; } qualSel.value = d.quality; bassSel.value = ''; change(); } },
      h('b', null, d.num), h('small', null, lbl));
    }));
    const refresh = () => { const c = cur(); if (c) big.textContent = c.label; };
    const change = () => {
      const c = cur(); if (!c) return;
      const n = Object.assign({}, c, { root: rootSel.value, quality: qualSel.value, bass: bassSel.value || null });
      if (n.bass && samePc(n.bass, n.root)) n.bass = null;
      fix(n);
      audition(n);
      edit('Change chord to ' + n.label, CT.chords.map((k) => (k.id === id ? n : k))).then(refresh);
    };
    [rootSel, qualSel, bassSel].forEach((s) => s.addEventListener('change', change));
    const del = h('button.btn.sm.ct-del', { type: 'button', onclick: () => { closePop(); removeSelected(); } }, 'Delete chord');
    const done = h('button.btn.sm.primary', { type: 'button', onclick: closePop }, 'Done');
    const el = h('div.ct-pop', { role: 'dialog', 'aria-label': 'Choose chord' },
      big, pal,
      h('label.ct-row', null, h('span', null, 'Root'), rootSel),
      h('label.ct-row', null, h('span', null, 'Quality'), qualSel),
      h('label.ct-row', { 'data-info': 'A different bass note makes a slash chord, like F/A' }, h('span', null, 'Bass note'), bassSel),
      h('div.ct-pop-actions', null, del, done));
    el._prev = document.activeElement;
    el._down = (ev) => { if (!el.contains(ev.target)) closePop(); };
    el._key = (ev) => {
      if (ev.key === 'Escape' || (ev.key === 'Enter' && ev.target.tagName !== 'SELECT')) { ev.preventDefault(); ev.stopPropagation(); closePop(); return; }
      /* a plain key pressed on one of the picker's buttons belongs to the picker: Delete or a letter there used to
         run the Arrangement's shortcut on the clip behind it. ⌘/Ctrl shortcuts (Undo) still reach the app. */
      if (el.contains(ev.target) && !ev.metaKey && !ev.ctrlKey && ev.key !== 'Tab') {
        if (ev.key === 'Backspace' && !typesText(ev.target)) ev.preventDefault();
        ev.stopPropagation();
      }
    };
    pop = el;
    placePop(el, x, y);
    document.addEventListener('pointerdown', el._down, true);
    document.addEventListener('keydown', el._key, true);
    rootSel.focus();
  }

  /* ── keyboard: Delete, ⌘/Ctrl+D ── */
  function removeSelected() {
    const c = CT.chords.find((k) => k.id === CT.sel);
    if (!c) return false;
    edit('Delete chord ' + c.label, CT.chords.filter((k) => k !== c));
    return true;
  }
  function duplicateSelected() {
    const c = CT.chords.find((k) => k.id === CT.sel);
    if (!c) return false;
    const start = c.start_beat + c.duration_beats;
    const gap = freeGapAt(start);
    const room = Math.min(c.duration_beats, gap.hi - start);
    if (room < MIN_BEATS - 1e-6) { HX.toast && HX.toast('There is no room after this chord. Make the next chord shorter first.', 3600); return true; }
    const n = Object.assign({}, c, { id: newId(), start_beat: start, duration_beats: room });
    edit('Duplicate chord ' + c.label, CT.chords.concat([n]));
    CT.sel = n.id;
    return true;
  }
  document.addEventListener('keydown', (e) => {
    if (!CT.shown || !CT.sel || e.defaultPrevented) return;
    if ((HX.modalOpen && HX.modalOpen()) || (HX.noEngineScreen && HX.noEngineScreen())) return;
    const t = e.target, tag = t && t.tagName;
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (t && t.isContentEditable)) return;
    if (pop || dlg) return;
    let handled = false;
    if ((e.key === 'Delete' || e.key === 'Backspace') && !e.metaKey && !e.ctrlKey && !e.altKey) handled = removeSelected();
    else if ((e.metaKey || e.ctrlKey) && !e.shiftKey && !e.altKey && (e.key === 'd' || e.key === 'D')) handled = duplicateSelected();
    if (handled) { e.preventDefault(); e.stopPropagation(); }
  }, true);
  if (HX.on) HX.on('select', () => { if (CT.sel) { CT.sel = null; touch(); } });

  /* ── lane menu ── */
  function menuItems() {
    const has = CT.chords.length > 0;
    return [
      { header: 'Chord Track' },
      { label: 'Start from a genre…', run: openGenreDialog },
      { label: 'Detect from selected audio clip', run: detectFromClip },
      { label: 'Transpose…', disabled: !has, run: openTransposeDialog },
      { label: 'Send to MIDI…', disabled: !has, run: openMidiDialog },
      { sep: true },
      { label: 'Clear', danger: true, disabled: !has, run: () => { edit('Clear Chord Track', [], { genre: null }); } },
      { sep: true },
      { label: 'Hide Chord Track', run: () => setShown(false) },
    ];
  }
  function openMenu(x, y) { if (HX.openContextMenu) HX.openContextMenu(x, y, menuItems(), 'Chord Track menu'); }

  async function detectFromClip() {
    const ids = HX.selectedClipIds ? HX.selectedClipIds() : (S.ui && S.ui.clipId ? [S.ui.clipId] : []);
    const found = ids.length && HX.findClip ? HX.findClip(ids[0]) : null;
    const clip = found && found.clip;
    if (!clip || clip.kind === 'midi') { HX.toast && HX.toast('Select an audio clip in the Arrangement first, then choose Detect.', 3800); return; }
    let path = clip.path || clip.sourcePath || clip.source, fromClip = false;
    if (HX.api && HX.api.inApp && HX.stemSeparate && HX.stemSeparate.clipFile) {
      try { const f = await HX.stemSeparate.clipFile(clip); if (f.path && f.offsetS != null) { path = f.path; fromClip = true; } }   // exactly what the clip plays: beat 0 is the file's start
      catch (e) { HX.toast && HX.toast('Could not read chords from that clip: ' + plain(e), 4800); return; }
    }
    if (!path || !(HX.api && HX.api.inApp)) { HX.toast && HX.toast('Chord detection needs the audio file of that clip. Open a saved song in HypnoDAW.', 4200); return; }
    const bpm = tempo();
    const k = songKey();
    CT.busy = true; rerender();
    HX.toast && HX.toast('Listening for chords…', 2400);
    try {
      const edges = listenAt(clip.start, clip.start + clip.len);
      const r = await api('POST', '/api/daw/chord-track/detect', { path, bpm, beats_per_chord: 2, edges: edges ? edges.map((b) => b - clip.start) : undefined, offset_s: fromClip ? 0 : (Number(clip.offs) || 0) * 60 / bpm, key: k.tonic + (k.mode === 'minor' ? ' minor' : ' major') });
      const spanEnd = clip.start + clip.len;
      const found2 = ((r && r.chords) || []).map((c) => Object.assign({}, c, { start_beat: clip.start + c.start_beat })).filter((c) => c.start_beat < spanEnd - 1e-6);
      found2.forEach((c) => { if (c.start_beat + c.duration_beats > spanEnd) c.duration_beats = spanEnd - c.start_beat; delete c.confidence; delete c.numeral; });
      if (!found2.length) { HX.toast && HX.toast('No clear chords were found in that clip.', 3600); return; }
      const kept = CT.chords.filter((c) => c.start_beat + c.duration_beats <= clip.start + 1e-6 || c.start_beat >= spanEnd - 1e-6);
      setShown(true, true);
      await edit('Detect chords from ' + (clip.name || 'clip'), kept.concat(found2));
      HX.toast && HX.toast('Found ' + found2.length + (found2.length === 1 ? ' chord' : ' chords') + '. Double-click any block to change it.', 3600);
    } catch (e) {
      HX.toast && HX.toast('Could not read chords from that clip: ' + plain(e), 4800);
    } finally { CT.busy = false; rerender(); }
  }

  /* ── Send to MIDI: how the chords become notes ── */
  const MIDI_KEY = 'hx.chordtrack.midi';
  const MIDI_DEFAULT = { voicing: 'smooth', pattern: 'block', rate: '1/8', comp_style: 'pop', octave: 0, velocity: 90, humanise: true };
  const VOICINGS = [['smooth', 'Smooth voice-leading'], ['close', 'Close'], ['root', 'Root position'], ['open', 'Open (spread)']];
  const VOICING_HINT = {
    smooth: 'Each chord uses the inversion closest to the one before, so the top notes barely move.',
    close: 'Every chord stacked tightly from its root.',
    root: 'Every chord from its root, with a low bass note under it.',
    open: 'Chord tones spread over two octaves for a wide, airy sound.',
  };
  const PATTERNS = [['block', 'Block chords'], ['pad', 'Pad (held, legato)'], ['strum', 'Strum'], ['arp_up', 'Arpeggio up'], ['arp_updown', 'Arpeggio up and down'], ['comp', 'Rhythmic comp']];
  const PATTERN_HINT = {
    block: 'All the notes together for the whole chord.',
    pad: 'Notes held and joined into the next chord, for a smooth pad.',
    strum: 'The notes land a few thousandths of a second apart, low to high, like a guitar.',
    arp_up: 'One note at a time, low to high, then around again.',
    arp_updown: 'One note at a time, up and then back down.',
    comp: 'Short chords on a rhythm, like a keyboard or guitar accompaniment.',
  };
  const COMP_STYLES = [['pop', 'Pop'], ['reggae', 'Reggae skank'], ['house', 'House stabs'], ['bossa', 'Bossa nova']];
  const OCTAVES = [['-2', 'Down 2 octaves'], ['-1', 'Down 1 octave'], ['0', 'As written'], ['1', 'Up 1 octave'], ['2', 'Up 2 octaves']];
  function midiOptions() {
    let o = {};
    try { o = JSON.parse(localStorage.getItem(MIDI_KEY) || '{}') || {}; } catch (e) {}
    const m = Object.assign({}, MIDI_DEFAULT);
    if (VOICINGS.some((v) => v[0] === o.voicing)) m.voicing = o.voicing;
    if (PATTERNS.some((v) => v[0] === o.pattern)) m.pattern = o.pattern;
    if (o.rate === '1/8' || o.rate === '1/16') m.rate = o.rate;
    if (COMP_STYLES.some((v) => v[0] === o.comp_style)) m.comp_style = o.comp_style;
    if (Number.isInteger(o.octave) && o.octave >= -2 && o.octave <= 2) m.octave = o.octave;
    if (Number(o.velocity) >= 1 && Number(o.velocity) <= 127) m.velocity = Math.round(Number(o.velocity));
    if (typeof o.humanise === 'boolean') m.humanise = o.humanise;
    return m;
  }

  function openMidiDialog() {
    if (!CT.chords.length) return;
    closeDlg(); closePop();
    const m = midiOptions();
    const voicingSel = select(VOICINGS, m.voicing, 'Voicing');
    const patternSel = select(PATTERNS, m.pattern, 'Pattern');
    const rateSel = select([['1/8', 'Eighth notes (1/8)'], ['1/16', 'Sixteenth notes (1/16)']], m.rate, 'Arpeggio speed');
    const styleSel = select(COMP_STYLES, m.comp_style, 'Comping rhythm');
    const octSel = select(OCTAVES, String(m.octave), 'Octave');
    const velIn = h('input.ct-range', { type: 'range', min: '1', max: '127', step: '1', value: String(m.velocity), 'aria-label': 'Velocity' });
    const velOut = h('span.ct-val', null, String(m.velocity));
    velIn.addEventListener('input', () => { velOut.textContent = velIn.value; });
    const humIn = h('input', { type: 'checkbox', id: 'ctHumanise' });
    humIn.checked = m.humanise;
    const rateRow = h('label.ct-row', null, h('span', null, 'Speed'), rateSel);
    const styleRow = h('label.ct-row', null, h('span', null, 'Rhythm'), styleSel);
    const hint = h('div.ct-hint');
    const sync = () => {
      const p = patternSel.value;
      rateRow.hidden = !(p === 'arp_up' || p === 'arp_updown');
      styleRow.hidden = p !== 'comp';
      hint.textContent = (VOICING_HINT[voicingSel.value] || '') + ' ' + (PATTERN_HINT[p] || '');
    };
    [voicingSel, patternSel].forEach((x) => x.addEventListener('change', sync));
    sync();
    const read = () => ({ voicing: voicingSel.value, pattern: patternSel.value, rate: rateSel.value, comp_style: styleSel.value, octave: Number(octSel.value), velocity: Number(velIn.value), humanise: humIn.checked });
    const go = h('button.btn.sm.primary', { type: 'button' }, 'Send to MIDI');
    go.addEventListener('click', async () => {
      const o = read();
      try { localStorage.setItem(MIDI_KEY, JSON.stringify(o)); } catch (e) {}
      go.disabled = true;
      const ok = await sendToMidi(o);
      if (ok) closeDlg(); else go.disabled = false;
    });
    const el = h('div.ct-dlg-back', null, h('div.ct-dlg', { role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Send the Chord Track to a MIDI track' },
      h('h3', null, 'Send to MIDI'),
      h('p.ct-sub', null, 'Makes a new MIDI track with the chords as notes, ready for any instrument. The Chord Track stays as it is.'),
      h('label.ct-row', null, h('span', null, 'Voicing'), voicingSel),
      h('label.ct-row', null, h('span', null, 'Pattern'), patternSel),
      rateRow, styleRow,
      h('label.ct-row', null, h('span', null, 'Octave'), octSel),
      h('label.ct-row', null, h('span', null, 'Velocity'), h('span.ct-range-wrap', null, velIn, velOut)),
      h('label.ct-row', { 'data-info': 'Moves each note by a few thousandths of a second and a few velocity steps, so it does not sound machine-made' }, h('span', null, 'Humanise'), h('span.ct-check', null, humIn, h('span', null, 'Gentle timing and velocity variation'))),
      hint,
      h('div.ct-pop-actions', null, h('button.btn.sm', { type: 'button', onclick: closeDlg }, 'Cancel'), go)));
    showDlg(el, voicingSel);
  }

  /* the track and its clip are one entry of the undo list */
  async function sendLive(notes, len) {
    const why = HX.editBlocked && HX.editBlocked();
    if (why) throw new Error(why);
    const sr = Number(S.session.sampleRate) || 48000, midi = HX.songParts.noteImport(notes.map((n) => ({ t: n.t, len: n.len, note: n.pitch, vel: n.vel })), { channel: 1 });
    let id = '';
    const put = async (E) => {
      const made = await E.call('tracks_add', { type: 'midi', count: 1 });
      const route = made && made.created && made.created.routes && made.created.routes[0];
      if (!route) throw new Error('no new track');
      id = String(route.id);
      await E.call('midi_note_import_json_to_new_region_samples', { trackId: id, name: 'Chord Track', startSample: 0, endSample: Math.round(len * 60 / tempo() * sr), midi });
    };
    const show = () => {
      const t = HX.track(id), c = t && t.clips && t.clips[0];
      if (c && HX.select) HX.select(id, c.id);
      return t;
    };
    await HX.serial(async () => {
      const job = await HX.engineJob.begin();
      try { await put(job); } catch (e) { await job.drop(); throw e; }
      await job.finish('Send chords to MIDI', { redo: put, redone: show });
    });
    const t = show();
    S.ui.bottom = 'clip';
    HX.emit('bottom');
    if (HX.toast) HX.toast('The chords are on ' + ((t && t.name) || 'a new MIDI track'), 3200);
    return true;
  }

  async function sendToMidi(opts) {
    if (!CT.chords.length) return false;
    const o = Object.assign({}, MIDI_DEFAULT, opts || midiOptions());
    try {
      const r = await api('POST', '/api/daw/chord-track/midi', { chords: asCounted(CT.chords), bpm: HX.tempoOf ? HX.tempoOf(CT.chords[0].start_beat, CT.chords.reduce((m, c) => Math.max(m, c.start_beat + c.duration_beats), 0) - CT.chords[0].start_beat) : tempo(), voicing: o.voicing, pattern: o.pattern, rate: o.rate, comp_style: o.comp_style, octave: o.octave, velocity: o.velocity, humanise: o.humanise });
      const notes = ((r && r.notes) || []).map((n, i) => ({ noteId: 'chord-' + i, t: n.start_beat, len: n.duration_beats, pitch: n.pitch, vel: n.velocity }));
      if (!notes.length) { HX.toast && HX.toast('There are no notes to send.', 3000); return false; }
      const end = CT.chords.reduce((m, c) => Math.max(m, c.start_beat + c.duration_beats), 0);
      /* the clip ends on a bar line of the song */
      const len = HX.grid && HX.grid.many && HX.grid.many() ? HX.barStart(Math.max(2, Math.ceil(HX.barOf(end) - 1e-3))) : Math.max(4, Math.ceil(end / 4) * 4);
      if (HX.engineJob && HX.engineJob.able() && HX.songParts) return await sendLive(notes, len);
      await HX.addTrack('midi');
      let tr = HX.track && S.ui && S.ui.trackId ? HX.track(S.ui.trackId) : null;
      if (!tr || tr.kind !== 'midi') tr = (S.session.tracks || []).filter((t) => t.kind === 'midi').pop();
      if (!tr) { HX.toast && HX.toast('Could not make a MIDI track. Add one yourself and try again.', 4200); return false; }
      HX.insertEmptyMidiClip({ trackId: tr.id, start: 0, len, name: 'Chord Track', notes });
      return true;
    } catch (e) {
      HX.toast && HX.toast('Could not send the chords to a MIDI track: ' + plain(e), 4800);
      return false;
    }
  }

  /* ── "Start from a genre" dialog ── */
  async function genreList() {
    if (CT.genres) return CT.genres;
    const r = await api('GET', '/api/daw/chord-track/genres');
    CT.genres = (r && r.genres) || [];
    return CT.genres;
  }
  let dlg = null;
  function closeDlg() {
    if (!dlg) return;
    document.removeEventListener('keydown', dlg._key, true);
    const prev = dlg._prev; dlg.remove(); dlg = null;
    try { prev && prev.focus && prev.focus(); } catch (e) {}
  }
  /* The lane's dialogs are modal: Escape closes, Tab stays inside, and no key reaches the page behind. Without
     this the app's own shortcuts still ran under the dialog whenever a button in it had focus (Delete removed the
     selected clip or chord, letters switched tools). */
  /* Backspace outside a text field goes back a page in Safari's engine (the Mac app's window): the app's own
     shortcut used to swallow it, so a dialog that keeps keys from the page behind has to swallow it too. */
  const typesText = (n) => !!(n && (n.isContentEditable || /^(TEXTAREA|SELECT)$/i.test(n.tagName || '')
    || (/^INPUT$/i.test(n.tagName || '') && !/^(button|checkbox|radio|range|submit|reset|file|color)$/i.test(n.type || ''))));
  function showDlg(el, first) {
    closeDlg();
    el.addEventListener('pointerdown', (ev) => { if (ev.target === el) closeDlg(); });
    el._prev = document.activeElement;
    el._key = (ev) => {
      if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); closeDlg(); return; }
      if (ev.key === 'Tab') {
        const stops = Array.from(el.querySelectorAll('button, select, input, [tabindex]')).filter((n) => !n.disabled && !n.hidden && n.tabIndex >= 0 && n.getClientRects().length);
        /* the dialog moves focus itself: Safari's engine skips buttons on Tab, so left to the browser the next
           stop after the last list was a control on the page behind, and Cancel could not be reached at all */
        if (stops.length) {
          const i0 = stops.indexOf(document.activeElement), n = stops.length;
          ev.preventDefault();
          stops[ev.shiftKey ? (i0 <= 0 ? n - 1 : i0 - 1) : (i0 < 0 || i0 === n - 1 ? 0 : i0 + 1)].focus();
        }
      }
      if (ev.key === 'Backspace' && !typesText(ev.target)) ev.preventDefault();
      ev.stopPropagation();
    };
    dlg = el;
    document.body.append(el);
    document.addEventListener('keydown', el._key, true);
    if (first && first.focus) first.focus();
  }
  let genreOpening = false;
  async function openGenreDialog() {
    if (genreOpening) return;            // the list is still loading from the first click
    closeDlg(); closePop();
    let genres;
    genreOpening = true;
    try { genres = await genreList(); } catch (e) { HX.toast && HX.toast('Could not load the genre list: ' + plain(e), 4200); return; } finally { genreOpening = false; }
    if (!genres.length) { HX.toast && HX.toast('No genre starters are available.', 3200); return; }
    const k = songKey();
    const genreSel = select(genres.map((g) => [g.id, g.name]), CT.genre && genres.some((g) => g.id === CT.genre) ? CT.genre : genres[0].id, 'Genre');
    const rootSel = select(ROOTS.map((r) => [r, pretty(r)]), stdName(k.tonic), 'Key');
    const modeSel = select([['major', 'Major'], ['minor', 'Minor']], k.mode, 'Major or minor');
    const lenSel = select([['4', 'One bar'], ['2', 'Half a bar'], ['8', 'Two bars']], '4', 'How long each chord lasts');
    const repSel = select([['1', 'Once'], ['2', 'Twice'], ['4', '4 times'], ['8', '8 times'], ['16', '16 times'], ['32', '32 times']], '2', 'How many times to repeat');
    let repTouched = false;
    repSel.addEventListener('change', () => { repTouched = true; });
    const hint = h('div.ct-hint');
    const showHint = () => { const g = genres.find((x) => x.id === genreSel.value); hint.textContent = g ? g.numerals.join('  ·  ') + '  (typical tempo ' + g.bpm + ' BPM; your session stays at ' + Math.round(tempo()) + ')' : ''; };
    /* until you choose, the loop repeats just enough times to cover the song */
    const songEnd = () => (S.session.tracks || []).reduce((m, t) => (t.clips || []).reduce((mm, c) => Math.max(mm, c.start + c.len), m), 0);
    const fitReps = () => {
      if (repTouched) return;
      const g = genres.find((x) => x.id === genreSel.value);
      const per = Math.max(1, (g ? g.numerals.length : 4)) * Number(lenSel.value);
      const need = Math.ceil(songEnd() / per);
      const n = Math.max(1, Math.min(64, need));
      if (!Array.from(repSel.options).some((o) => o.value === String(n))) {
        const o = h('option', { value: String(n) }, n + ' times');
        const after = Array.from(repSel.options).find((x) => Number(x.value) > n);
        repSel.insertBefore(o, after || null);
      }
      repSel.value = String(n);
    };
    genreSel.addEventListener('change', () => { showHint(); fitReps(); });
    lenSel.addEventListener('change', fitReps);
    showHint(); fitReps();
    const go = h('button.btn.sm.primary', { type: 'button' }, 'Create chords');
    go.addEventListener('click', async () => {
      go.disabled = true;
      try {
        const key = rootSel.value + ' ' + modeSel.value;
        const r = await api('POST', '/api/daw/chord-track/starter', { genre: genreSel.value, key, beats_per_chord: Number(lenSel.value), start_beat: 0, repeats: Number(repSel.value) });
        const chords = asLaidOut(((r && r.chords) || []).map((c) => { const n = Object.assign({}, c); delete n.numeral; return n; }), firstBar());
        closeDlg(); setShown(true, true);
        await edit('Start Chord Track from ' + ((r && r.info && r.info.name) || 'a genre'), chords, { key, genre: genreSel.value });
      } catch (e) { go.disabled = false; HX.toast && HX.toast('Could not make the chords: ' + plain(e), 4800); }
    });
    const el = h('div.ct-dlg-back', null, h('div.ct-dlg', { role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Start the Chord Track from a genre' },
      h('h3', null, 'Start from a genre'),
      h('p.ct-sub', null, 'Fills the Chord Track with a typical progression for the style, in your key. It replaces the chords on the track, and you can undo it.'),
      h('label.ct-row', null, h('span', null, 'Genre'), genreSel),
      h('label.ct-row', null, h('span', null, 'Key'), h('span.ct-pair', null, rootSel, modeSel)),
      h('label.ct-row', null, h('span', null, 'Each chord lasts'), lenSel),
      h('label.ct-row', null, h('span', null, 'Play the loop'), repSel),
      hint,
      h('div.ct-pop-actions', null, h('button.btn.sm', { type: 'button', onclick: closeDlg }, 'Cancel'), go)));
    showDlg(el, genreSel);
  }

  function openTransposeDialog() {
    closeDlg(); closePop();
    const opts = [];
    for (let n = -12; n <= 12; n++) if (n) opts.push([String(n), (n > 0 ? 'Up ' : 'Down ') + Math.abs(n) + (Math.abs(n) === 1 ? ' semitone' : ' semitones')]);
    const sel = select(opts, '2', 'How far to transpose');
    const go = h('button.btn.sm.primary', { type: 'button' }, 'Transpose');
    go.addEventListener('click', async () => {
      go.disabled = true;
      try {
        const semi = Number(sel.value);
        const r = await api('POST', '/api/daw/chord-track/transpose', { chords: CT.chords, semitones: semi, key: CT.key || null });
        closeDlg();
        const extra = r && r.key ? { key: r.key } : {};
        await edit('Transpose chords ' + (semi > 0 ? 'up ' : 'down ') + Math.abs(semi), (r && r.chords) || CT.chords, extra);
      } catch (e) { go.disabled = false; HX.toast && HX.toast('Could not transpose the chords: ' + plain(e), 4800); }
    });
    const el = h('div.ct-dlg-back', null, h('div.ct-dlg', { role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Transpose the Chord Track' },
      h('h3', null, 'Transpose chords'),
      h('p.ct-sub', null, 'Moves every chord up or down together, keeping their lengths. You can undo it.'),
      h('label.ct-row', null, h('span', null, 'Move'), sel),
      h('div.ct-pop-actions', null, h('button.btn.sm', { type: 'button', onclick: closeDlg }, 'Cancel'), go)));
    showDlg(el, sel);
  }

  /* ── show / hide ── */
  function setShown(on, quiet) {
    CT.shown = !!on;
    try { localStorage.setItem(SHOWN_KEY, CT.shown ? '1' : '0'); } catch (e) {}
    if (CT.shown) load();
    rerender();
    syncPoll();
    return CT.shown;
  }

  /* ── hooks used by js/arrange.js ── */
  function rows() { return CT.shown ? [{ t: T, y: 0, hgt: LANE_H, chordLane: true }] : []; }
  function header() {
    if (!CT.shown) return [];
    const n = CT.chords.length;
    const sub = CT.busy ? 'listening…' : n ? n + (n === 1 ? ' chord' : ' chords') + (CT.key ? ' · ' + CT.key : '') : 'empty';
    const names = CT.chords.slice(0, 8).map((c) => c.label).join(', ');
    const menuBtn = h('button.ct-menu-btn', { type: 'button', 'aria-label': 'Chord Track menu', 'aria-haspopup': 'menu', 'data-info': 'Start from a genre, detect chords from audio, send chords to a MIDI track, or clear' }, '⋯');
    menuBtn.addEventListener('click', (e) => { e.stopPropagation(); const r = menuBtn.getBoundingClientRect(); openMenu(r.left, r.bottom + 4); });
    CT.subBase = sub;
    const el = h('div.th.chord', { style: { height: LANE_H + 'px' }, role: 'group', tabindex: '0', 'data-hk': 'chord',
      'aria-label': 'Chord Track: ' + (n ? names : 'no chords yet'), 'data-info': 'Chord Track · double-click the lane to add a chord, drag to move, drag an edge to resize, Delete removes' },
    h('i.chip', { style: { background: 'var(--acc)' } }), h('div.th-name', null, h('b', null, 'Chords'), (CT.subEl = h('small', null, sub))), menuBtn);
    el.addEventListener('contextmenu', (e) => { e.preventDefault(); openMenu(e.clientX, e.clientY); });
    el.addEventListener('keydown', (e) => {
      if (e.target !== el || e.metaKey || e.ctrlKey || e.altKey) return;
      const i = CT.chords.findIndex((c) => c.id === CT.sel);
      const go = (n) => { const c = CT.chords[n]; if (!c) return; CT.sel = c.id; touch(); audition(c); const vw = (document.querySelector('.arr-lanes') || {}).clientWidth || 800; if (c.start_beat < S.ui.scrollX || c.start_beat + c.duration_beats > S.ui.scrollX + vw / S.ui.zoom) HX.scrollToBeat && HX.scrollToBeat(Math.max(0, c.start_beat - 1)); };
      if (e.key === 'ArrowRight') { e.preventDefault(); if (CT.chords.length) go(i < 0 ? 0 : Math.min(CT.chords.length - 1, i + 1)); }
      else if (e.key === 'ArrowLeft') { e.preventDefault(); if (CT.chords.length) go(i < 0 ? CT.chords.length - 1 : Math.max(0, i - 1)); }
      else if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault(); const r = el.getBoundingClientRect();
        if (i >= 0) openPicker(CT.chords[i], r.right, r.top); else openMenu(r.left + 12, r.bottom + 4);
      } else if (e.key === 'a' || e.key === 'A') { e.preventDefault(); const at = Math.max(0, HX.snapBeat ? HX.snapBeat(HX.pos ? HX.pos() : 0) : 0); const r = el.getBoundingClientRect(); addChordAt(at, r.right, r.top); }
    });
    return [el];
  }
  function info(hit) {
    const c = hit && chordAt(hit.beat);
    if (c) return 'Chord Track · ' + c.label + ' · ' + c.duration_beats + (c.duration_beats === 1 ? ' beat' : ' beats') + ' · click to hear it, double-click to change, drag to move, drag an edge to resize';
    return 'Chord Track · double-click to add or change a chord · drag to move · drag an edge to resize · ⌫ deletes · ⌘D duplicates · right-click for more';
  }

  /* a chord under the playhead lights up.
     The 4 Hz check runs only while the song is playing with the lane on screen (Arrangement showing, tab in
     front). Stopped, the playhead moves only through a 'transport' event (locate, scrub, stop) or a repaint of the
     lane, and both mark the chord once, so an idle page or another view runs no timer at all. */
  let pollTimer = 0;
  function laneOnScreen() {
    if (!CT.shown || !CT.chords.length) return false;
    if (typeof document !== 'undefined' && document.hidden) return false;
    const ui = (S && S.ui) || {};
    return ui.view === 'arrange' || (ui.view === 'dj' && !!HX.djState && HX.djState.peek === 'arrange');
  }
  function markUnder(pos, painting) {
    const p = pos == null ? (HX.pos ? HX.pos() : -1) : pos;
    const c = CT.chords.length ? chordAt(p) : null, id = c ? c.id : null;
    if (id !== CT.under) { CT.under = id; if (!painting) touch(); }
    const want = c ? 'now: ' + c.label : CT.subBase;
    if (CT.subEl && CT.subEl.isConnected && want != null && CT.subEl.textContent !== want) CT.subEl.textContent = want;
  }
  function pollTick() {
    if (!laneOnScreen() || !(HX.T && HX.T.playing)) { syncPoll(); return; }
    markUnder();
  }
  function syncPoll() {
    const on = laneOnScreen();
    if (on) markUnder();
    const want = on && !!(HX.T && HX.T.playing);
    if (want && !pollTimer) pollTimer = setInterval(pollTick, 250);
    else if (!want && pollTimer) { clearInterval(pollTimer); pollTimer = 0; }
    return !!pollTimer;
  }
  if (HX.on) ['transport', 'view', 'dj-peek', 'chords'].forEach((ev) => HX.on(ev, syncPoll));
  if (typeof document !== 'undefined') document.addEventListener('visibilitychange', syncPoll);

  /* chord tones for the Piano Roll's chord follow: [{start, end, root, label, pcs}] and the key's scale pitch classes */
  const IV = { maj: [0, 4, 7], min: [0, 3, 7], '7': [0, 4, 7, 10], maj7: [0, 4, 7, 11], m7: [0, 3, 7, 10], sus2: [0, 2, 7], sus4: [0, 5, 7], dim: [0, 3, 6], aug: [0, 4, 8], add9: [0, 4, 7, 2], '5': [0, 7], dim7: [0, 3, 6, 9], m7b5: [0, 3, 6, 10] };
  function toneList() {
    return CT.chords.map((c) => {
      const r = pcOf(c.root);
      const pcs = (IV[c.quality] || IV.maj).map((i) => (r + i) % 12);
      if (c.bass && pcOf(c.bass) >= 0 && !pcs.includes(pcOf(c.bass))) pcs.push(pcOf(c.bass));
      return { start: c.start_beat, end: c.start_beat + c.duration_beats, root: r, label: c.label, pcs };
    });
  }
  function keyPcs() {
    const sess = (S && S.session) || {};
    if (!String(sess.key || '').trim() && !CT.key) return null;
    const k = songKey(), t = pcOf(k.tonic);
    if (t < 0) return null;
    return (k.mode === 'minor' ? [0, 2, 3, 5, 7, 8, 10] : [0, 2, 4, 5, 7, 9, 11]).map((i) => (t + i) % 12);
  }

  HX.chordTrack = {
    toneList, keyPcs,
    rows, header, draw, pointerDown, dblclick, info,
    contextMenu: (x, y, beat) => { const c = chordAt(beat); if (c) CT.sel = c.id; touch(); openMenu(x, y); },
    toggle: () => setShown(!CT.shown),
    show: (on) => setShown(on),
    isShown: () => CT.shown,
    pollActive: () => !!pollTimer,          // true only while playing with the lane on screen
    get chords() { return clone(CT.chords); },
    get selected() { return CT.sel; },
    laneHeight: LANE_H,
    reload: () => { CT.lastLoaded = ''; return load(); },
    openGenreDialog, openMidiDialog, sendToMidi, detectFromClip, midiOptions,
    addAt: (beat) => addChordAt(beat),
  };

  try { CT.shown = localStorage.getItem(SHOWN_KEY) === '1'; } catch (e) {}
  const btn = HX.$ && HX.$('#btnViewChordTrack');
  if (btn) btn.addEventListener('click', () => setShown(!CT.shown));
  if (HX.on) HX.on('session', () => { const d = sessionDirSync(); if (d && d !== CT.lastLoaded) load(); });
  load();
})();
