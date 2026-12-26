/* HypnoDAW · Lyric Scanner, Editor, Timeline Lane & .txt Export (HX.lyrics).
   Scans the song's vocal track (or selected audio clip) for lyrical content with bar/second timestamps,
   lets users edit lines or paste/align full lyrics, click any line to jump the playhead or reference it
   in the AI Assistant when pointing out fixes, toggle a synced Lyrics lane in Arrangement, and export
   the edited lyrics to a .txt file. */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX) return;
  const S = HX.S || {};
  const h = HX.h;

  const LANE_H = 30;
  const SHOWN_KEY = 'hx.lyrics.shown';
  const T = { id: '__lyricstrack', name: 'Lyrics', kind: 'lyrics', devices: [], sends: [], isLyricsTrack: true };

  const DEMO_LINES = [
    { id: 'lydemo1', start_sec: 0.0, end_sec: 3.8, start_beat: 0, end_beat: 7.6, bar: 1, section: 'Verse 1', text: 'Midnight static on the bedroom floor' },
    { id: 'lydemo2', start_sec: 4.0, end_sec: 7.8, start_beat: 8, end_beat: 15.6, bar: 3, section: 'Verse 1', text: 'Counting echoes behind the door' },
    { id: 'lydemo3', start_sec: 8.0, end_sec: 11.8, start_beat: 16, end_beat: 23.6, bar: 5, section: 'Chorus', text: 'Never let go of the signal tonight' },
    { id: 'lydemo4', start_sec: 12.0, end_sec: 15.8, start_beat: 24, end_beat: 31.6, bar: 7, section: 'Chorus', text: 'Pull the melody into the light' },
  ];

  const LY = {
    lines: [],
    source: 'none',
    language: 'en',
    audioFile: '',
    shown: false,
    sel: null,
    under: null,
    busy: false,
    lastLoaded: '',
    saveTimer: 0,
    subEl: null,
    subBase: 'empty',
    includeTimestamps: false,
    tab: 'lines', // 'lines' | 'raw'
    query: '',
  };

  let dlgEls = null;
  let prevFocus = null;

  const clone = (x) => JSON.parse(JSON.stringify(x));
  const tempo = () => Number((HX.S && HX.S.session && (HX.S.session.tempo || HX.S.session.bpm)) || 120) || 120;
  const bpb = () => {
    const s = HX.S && HX.S.session;
    const ts = s && (s.meter || s.sig || s.timeSig);
    return (ts && ts[0] > 0) ? Number(ts[0]) * 4 / (Number(ts[1]) || 4) : 4;      // in quarter notes, as every beat here
  };
  const secToBeat = (sec) => Math.round(Math.max(0, Number(sec) || 0) * (tempo() / 60) * 1000) / 1000;
  const beatToSec = (beat) => Math.round(Math.max(0, Number(beat) || 0) * (60 / tempo()) * 1000) / 1000;
  /* bars as the ruler counts them (js/tempogrid.js): with a tempo map they are not all equally long */
  const barPos = (beat) => { const b = Math.max(0, Number(beat) || 0); return HX.barOf ? HX.barOf(b) : b / bpb() + 1; };
  const beatToBar = (beat) => Math.floor(barPos(beat));
  const barToBeat = (bar) => (HX.barStart ? HX.barStart(bar) : Math.max(0, (Number(bar) || 1) - 1) * bpb());
  /* one bar on from a place in the song */
  const barAfter = (beat) => (HX.barStart && HX.barOf ? Math.max(beat + 0.25, HX.barStart(barPos(beat) + 1)) : beat + bpb());
  const fmtTs = (sec) => {
    const s = Math.max(0, Number(sec) || 0);
    const m = Math.floor(s / 60);
    const r = (s % 60).toFixed(1).padStart(4, '0');
    return m + ':' + r;
  };
  const newId = () => 'ly' + Math.random().toString(36).slice(2, 9);
  const plainErr = (e) => String((e && e.message) || e || 'Something went wrong').replace(/^Error:\s*/, '');
  const touch = () => { if (HX.arrange) HX.arrange.dirty = true; };
  const rerenderLane = () => {
    touch();
    if (HX.renderArrangeHeaders) HX.renderArrangeHeaders();
  };

  async function apiPost(url, body) {
    if (HX.api && typeof HX.api.post === 'function') return HX.api.post(url, body || {});
    const r = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Hypnomix': window.HX_TOKEN || '' },
      body: JSON.stringify(body || {}),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error((j && (j.error || j.message)) || 'HTTP ' + r.status);
    return j;
  }

  function sessionDirSync() {
    const sess = (HX.S && HX.S.session) || {};
    const direct = sess.dir || sess.folder || sess.sessionDir || sess.session_dir;
    if (typeof direct === 'string' && direct.trim()) return direct.trim().replace(/[\\/]+$/, '');
    const raw = String(sess.path || sess.sessionPath || HX.engineSessionPath || (HX.engineState && HX.engineState.session) || '').trim();
    if (!raw || /^~/.test(raw) || raw.indexOf('/mock') === 0) return '';
    const s = raw.replace(/[\\/]+$/, '');
    return /[\\/][^\\/]+\.[A-Za-z]{3,8}$/.test(s) ? s.replace(/[\\/][^\\/]+$/, '') : s;
  }

  function isLive() {
    return !!(HX.api && HX.api.inApp);
  }

  function normalizeClientLines(list) {
    if (!Array.isArray(list)) return [];
    const out = [];
    for (let i = 0; i < list.length; i++) {
      const r = list[i];
      if (!r) continue;
      const text = String(r.text || '').trim();
      if (!text) continue;
      const startBeat = Number.isFinite(Number(r.start_beat)) ? Math.max(0, Number(r.start_beat)) : secToBeat(r.start_sec || 0);
      const endBeat = Number.isFinite(Number(r.end_beat)) ? Math.max(startBeat + 0.25, Number(r.end_beat)) : Math.max(startBeat + 0.5, secToBeat(r.end_sec || (beatToSec(startBeat) + 2)));
      const startSec = Number.isFinite(Number(r.start_sec)) ? Math.max(0, Number(r.start_sec)) : beatToSec(startBeat);
      const endSec = Number.isFinite(Number(r.end_sec)) ? Math.max(startSec + 0.1, Number(r.end_sec)) : beatToSec(endBeat);
      out.push({
        id: String(r.id || newId()),
        start_sec: Math.round(startSec * 1000) / 1000,
        end_sec: Math.round(endSec * 1000) / 1000,
        start_beat: Math.round(startBeat * 1000) / 1000,
        end_beat: Math.round(endBeat * 1000) / 1000,
        bar: beatToBar(startBeat),
        section: String(r.section || '').trim(),
        text,
        words: Array.isArray(r.words) ? r.words : [],
      });
    }
    out.sort((a, b) => a.start_beat - b.start_beat || a.start_sec - b.start_sec);
    return out;
  }

  function formatTxt(lines, includeTs, title) {
    const arr = lines || LY.lines || [];
    const out = [];
    if (title && String(title).trim()) {
      out.push(String(title).trim(), '');
    }
    let lastSec = '';
    for (let i = 0; i < arr.length; i++) {
      const ln = arr[i];
      const txt = String((ln && ln.text) || '').trim();
      if (!txt) continue;
      const sec = String((ln && ln.section) || '').trim();
      if (sec && sec !== lastSec) {
        if (out.length && out[out.length - 1] !== '') out.push('');
        out.push('[' + sec + ']');
        lastSec = sec;
      }
      if (includeTs) {
        out.push('[' + fmtTs(ln.start_sec) + ' | Bar ' + (ln.bar || beatToBar(ln.start_beat)) + '] ' + txt);
      } else {
        out.push(txt);
      }
    }
    return out.length ? out.join('\n') + '\n' : '';
  }

  function parseRawText(raw) {
    const lines = String(raw || '').split(/\r?\n/);
    const out = [];
    let curSection = '';
    const secRe = /^\[([^\[\]]{1,48})\]$/;
    const tsRe = /^\s*\[(\d+):(\d+(?:\.\d+)?)(?:\s*[|·\-–]\s*(?:Bar|bar)\s*(\d+(?:\.\d+)?))?\]\s*(.+?)\s*$/;
    let cursorBeat = 0;
    for (let i = 0; i < lines.length; i++) {
      const s = lines[i].trim();
      if (!s) continue;
      const sm = secRe.exec(s);
      if (sm) { curSection = sm[1].trim(); continue; }
      const tm = tsRe.exec(s);
      if (tm) {
        const s0 = parseInt(tm[1], 10) * 60 + parseFloat(tm[2]);
        const b0 = secToBeat(s0);
        out.push({
          id: newId(),
          start_sec: s0,
          end_sec: beatToSec(barAfter(b0)),
          start_beat: b0,
          end_beat: barAfter(b0),
          bar: beatToBar(b0),
          section: curSection,
          text: tm[4].trim(),
        });
        cursorBeat = barAfter(b0);
      } else {
        const b0 = cursorBeat;
        const b1 = barAfter(b0);
        out.push({
          id: newId(),
          start_sec: beatToSec(b0),
          end_sec: beatToSec(b1),
          start_beat: b0,
          end_beat: b1,
          bar: beatToBar(b0),
          section: curSection,
          text: s,
        });
        cursorBeat = b1;
      }
    }
    // Trim end_sec/end_beat so consecutive lines don't overlap
    for (let i = 0; i < out.length - 1; i++) {
      if (out[i].end_beat > out[i + 1].start_beat) {
        out[i].end_beat = Math.max(out[i].start_beat + 0.5, out[i + 1].start_beat - 0.1);
        out[i].end_sec = beatToSec(out[i].end_beat);
      }
    }
    return normalizeClientLines(out);
  }

  /* the clip that is sung: the selected audio clip, else the first one on a vocal track, else the only audio clip there is */
  function vocalClip() {
    const id = HX.S && HX.S.ui && HX.S.ui.clipId;
    const hit = id && HX.findClip ? HX.findClip(id) : null;
    if (hit && hit.clip && hit.clip.kind === 'audio') return hit.clip;
    const tracks = ((HX.S && HX.S.session && HX.S.session.tracks) || []).filter((t) => t && !t.isMaster && !t.isReturn);
    const audio = (t) => (t.clips || []).filter((c) => c && c.kind === 'audio');
    const voxRe = /\b(vox|vocals?|lead|sing(?:er|ing)?|rap|voice|lyrics?)\b/i;
    const sung = tracks.find((t) => voxRe.test(String(t.name || '')) && audio(t).length);
    if (sung) return audio(sung).slice().sort((a, b) => (Number(a.start) || 0) - (Number(b.start) || 0))[0];
    const all = tracks.reduce((o, t) => o.concat(audio(t)), []);
    return all.length === 1 ? all[0] : null;
  }
  /* → { path, atS }: the file with exactly what that clip plays, and where in the song it starts (seconds) */
  async function vocalAudio() {
    const c = vocalClip();
    if (!c) return { path: '', atS: 0 };
    const atS = beatToSec(Number(c.start) || 0);
    if (isLive() && HX.stemSeparate && HX.stemSeparate.clipFile) return { path: (await HX.stemSeparate.clipFile(c)).path, atS };
    return { path: String(c.path || c.sourcePath || ''), atS };
  }

  function emitChanged() {
    rerenderLane();
    if (HX.emit) HX.emit('lyrics', { lines: clone(LY.lines), source: LY.source });
  }

  async function load() {
    const dir = sessionDirSync();
    if (!dir || !isLive()) return LY.lines;
    LY.lastLoaded = dir;
    try {
      const res = await apiPost('/api/daw/lyrics/get', { session: dir });
      if (res && Array.isArray(res.lines)) {
        LY.lines = normalizeClientLines(res.lines);
        LY.source = res.source || 'manual';
        LY.audioFile = res.audio_file || '';
        emitChanged();
        if (dlgEls) renderDialogBody();
      }
    } catch (e) {}
    return LY.lines;
  }

  function scheduleSave() {
    clearTimeout(LY.saveTimer);
    LY.saveTimer = setTimeout(() => { save().catch(() => {}); }, 350);
  }

  async function save(explicitLines) {
    if (explicitLines) LY.lines = normalizeClientLines(explicitLines);
    emitChanged();
    const dir = sessionDirSync();
    if (!dir || !isLive()) return { ok: true, demo: true, lines: clone(LY.lines) };
    const res = await apiPost('/api/daw/lyrics/save', {
      session: dir,
      lines: LY.lines,
      bpm: tempo(),
      beats_per_bar: bpb(),
      source: LY.source || 'manual',
      language: LY.language || 'en',
      audio_file: LY.audioFile || '',
    });
    if (res && Array.isArray(res.lines)) LY.lines = normalizeClientLines(res.lines);
    return res;
  }

  function setStatus(msg, kind) {
    if (!dlgEls || !dlgEls.status) return;
    dlgEls.status.textContent = msg;
    dlgEls.status.className = 'ly-status' + (kind ? ' ' + kind : '');
  }

  async function scanAudio(opts) {
    const o = opts || {};
    LY.busy = true;
    rerenderLane();
    setStatus('Scanning song audio for lyrics…', '');
    try {
      const dir = sessionDirSync();
      const heard = o.path ? { path: o.path, atS: 0 } : await vocalAudio();
      const clipPath = heard.path;
      if (!isLive() || (!dir && !clipPath)) {
        LY.lines = normalizeClientLines(DEMO_LINES);
        LY.source = 'demo';
        LY.shown = true;
        try { localStorage.setItem(SHOWN_KEY, '1'); } catch (e) {}
        emitChanged();
        if (dlgEls) renderDialogBody();
        setStatus('Demo mode · loaded 4 timestamped lyric lines. Edit any line or export as .txt.', 'ok');
        if (HX.toast) HX.toast('Lyrics scanned (Demo mode)', 2000);
        return { ok: true, demo: true, lines: clone(LY.lines) };
      }
      const payload = {
        bpm: tempo(),
        beats_per_bar: bpb(),
        language: o.language || LY.language || 'en',
        save: true,
      };
      if (dir) payload.session = dir;
      if (clipPath) { payload.path = clipPath; payload.at_s = heard.atS; }
      if (o.lyricsText) payload.lyrics_text = o.lyricsText;
      const res = await apiPost('/api/daw/lyrics/scan', payload);
      LY.lines = normalizeClientLines((res && res.lines) || []);
      LY.source = (res && res.source) || 'scan';
      LY.audioFile = (res && res.audio_file) || '';
      if (LY.lines.length) {
        LY.shown = true;
        try { localStorage.setItem(SHOWN_KEY, '1'); } catch (e) {}
      }
      emitChanged();
      if (dlgEls) renderDialogBody();
      const note = (res && res.note) || ('Scanned ' + LY.lines.length + ' lyric line' + (LY.lines.length === 1 ? '' : 's') + '.');
      setStatus(note, LY.lines.length ? 'ok' : '');
      if (HX.toast) HX.toast('Lyrics scanned (' + LY.lines.length + ' lines)', 2200);
      return res;
    } catch (err) {
      setStatus('Scan failed: ' + plainErr(err), 'err');
      if (HX.toast) HX.toast('Lyric scan failed', 2600);
      throw err;
    } finally {
      LY.busy = false;
      rerenderLane();
    }
  }

  async function alignRawText(rawText) {
    LY.busy = true;
    setStatus('Aligning lyrics to vocal audio…', '');
    try {
      const dir = sessionDirSync();
      const heard = await vocalAudio();
      const clipPath = heard.path;
      if (!isLive() || (!dir && !clipPath)) {
        LY.lines = parseRawText(rawText);
        LY.source = 'manual';
        emitChanged();
        if (dlgEls) renderDialogBody();
        setStatus('Updated ' + LY.lines.length + ' lyric line' + (LY.lines.length === 1 ? '' : 's') + '.', 'ok');
        return { ok: true, lines: clone(LY.lines) };
      }
      const payload = {
        text: rawText,
        bpm: tempo(),
        beats_per_bar: bpb(),
        save: true,
      };
      if (dir) payload.session = dir;
      if (clipPath) { payload.path = clipPath; payload.at_s = heard.atS; }
      const res = await apiPost('/api/daw/lyrics/align', payload);
      LY.lines = normalizeClientLines((res && res.lines) || []);
      LY.source = (res && res.source) || 'aligned';
      emitChanged();
      if (dlgEls) renderDialogBody();
      setStatus('Aligned ' + LY.lines.length + ' lyric line' + (LY.lines.length === 1 ? '' : 's') + ' to vocal phrases.', 'ok');
      return res;
    } catch (err) {
      setStatus('Align failed: ' + plainErr(err), 'err');
      throw err;
    } finally {
      LY.busy = false;
    }
  }

  function triggerBrowserDownload(filename, text) {
    try {
      const blob = new Blob([text], { type: 'text/plain;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      setTimeout(() => {
        try { URL.revokeObjectURL(url); } catch (e) {}
        try { a.remove(); } catch (e) {}
      }, 250);
      return true;
    } catch (e) {
      return false;
    }
  }

  async function exportTxt(opts) {
    const o = opts || {};
    const sessName = String((HX.S && HX.S.session && HX.S.session.name) || 'Untitled').trim() || 'Untitled';
    const rawName = String(o.name || (sessName + '_lyrics.txt')).trim();
    const filename = /\.txt$/i.test(rawName) ? rawName : (rawName + '.txt');
    const folder = String(o.folder || (HX.prefs && HX.prefs.get && HX.prefs.get('exportFolder', '')) || '~/Music/HypnoMix Exports').trim();
    const includeTs = o.includeTimestamps !== undefined ? !!o.includeTimestamps : !!LY.includeTimestamps;
    const text = (typeof o.text === 'string') ? o.text : formatTxt(o.lines || LY.lines, includeTs, o.title || '');
    if (!text.trim()) {
      throw new Error('No lyrics to export yet — scan audio or type lyrics first.');
    }
    if (o.save !== false && typeof o.text === 'string' && o.syncLines !== false) {
      const parsed = parseRawText(o.text);
      if (parsed.length) {
        LY.lines = parsed;
        save().catch(() => {});
      }
    }
    if (!isLive()) {
      triggerBrowserDownload(filename, text);
      return { ok: true, demo: true, filename, path: folder + '/' + filename, text };
    }
    const dir = sessionDirSync();
    return apiPost('/api/daw/lyrics/export', {
      session: dir || undefined,
      folder,
      name: filename,
      text,
      include_timestamps: includeTs,
      title: o.title || '',
      bpm: tempo(),
      beats_per_bar: bpb(),
      save: !!o.save,
    });
  }

  function seekToLine(ln) {
    if (!ln) return;
    LY.sel = ln.id;
    const beat = Number(ln.start_beat) || secToBeat(ln.start_sec || 0);
    if (HX.seek) HX.seek(beat);
    else if (HX.T && HX.T.seek) HX.T.seek(beat);
    if (HX.scrollToBeat) HX.scrollToBeat(Math.max(0, beat - 1));
    touch();
  }

  function askAiAboutLine(ln) {
    if (!ln) return;
    const bar = ln.bar || beatToBar(ln.start_beat);
    const prompt = 'At bar ' + bar + ' (' + fmtTs(ln.start_sec) + '–' + fmtTs(ln.end_sec) + '), on the lyric "' + ln.text + '": ';
    close();
    const input = document.querySelector('#chatInput, #aiInput, .assistant-input textarea, textarea[data-chat-input]');
    if (HX.ui && typeof HX.ui.showAssistant === 'function') HX.ui.showAssistant(true);
    if (input) {
      input.value = prompt;
      input.dispatchEvent(new Event('input', { bubbles: true }));
      try { input.focus(); input.setSelectionRange(prompt.length, prompt.length); } catch (e) {}
    } else if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(prompt).catch(() => {});
    }
    if (HX.toast) HX.toast('Lyric reference added to Assistant prompt', 2000);
  }

  /* ── Lyrics Editor & Scanner Dialog ── */
  function ensureOverlay() {
    let o = HX.$ && HX.$('#lyricsOverlay');
    if (!o) {
      o = h('div.overlay', { id: 'lyricsOverlay', hidden: true });
      document.body.append(o);
    }
    return o;
  }

  function renderDialogBody() {
    if (!dlgEls) return;
    const body = dlgEls.body;
    dlgEls.tabLines.classList.toggle('on', LY.tab === 'lines');
    dlgEls.tabRaw.classList.toggle('on', LY.tab === 'raw');
    dlgEls.alignBtn.hidden = LY.tab !== 'raw';
    dlgEls.addLineBtn.hidden = LY.tab !== 'lines';

    if (LY.tab === 'raw') {
      const area = h('textarea.ly-raw-area', {
        id: 'lyRawTextarea',
        'aria-label': 'Editable lyrics text',
        placeholder: 'Paste or type lyrics here...\n\n[Verse 1]\nLine one of your song\nLine two of your song',
      });
      area.value = formatTxt(LY.lines, LY.includeTimestamps);
      dlgEls.rawArea = area;
      body.replaceChildren(area);
      return;
    }

    dlgEls.rawArea = null;
    const q = (LY.query || '').trim().toLowerCase();
    const filtered = LY.lines.filter((ln) => !q || String(ln.text || '').toLowerCase().includes(q) || String(ln.section || '').toLowerCase().includes(q));
    if (!filtered.length) {
      body.replaceChildren(h('div.ly-empty', null,
        LY.lines.length
          ? 'No lyric lines match "' + LY.query + '".'
          : 'No lyrics yet. Click "Scan Audio for Lyrics" to transcribe your vocal track, or switch to "Edit Raw Text" to paste lyrics and align them.'));
      return;
    }

    const rows = filtered.map((ln) => {
      const timeBtn = h('button.ly-time-btn', {
        type: 'button',
        title: 'Click to jump playhead to Bar ' + (ln.bar || beatToBar(ln.start_beat)) + ' (' + fmtTs(ln.start_sec) + ')',
        onclick: () => seekToLine(ln),
      }, 'Bar ' + (ln.bar || beatToBar(ln.start_beat)) + ' · ' + fmtTs(ln.start_sec));

      const startBarIn = h('input.ly-bar-in', {
        type: 'number',
        step: '0.25',
        min: '1',
        value: String(Math.round(barPos(ln.start_beat) * 100) / 100),
        'aria-label': 'Start bar',
        title: 'Start bar',
        onchange: (e) => {
          const b0 = barToBeat(e.target.value);
          ln.start_beat = b0;
          ln.start_sec = beatToSec(b0);
          ln.bar = beatToBar(b0);
          if (ln.end_beat <= b0) { ln.end_beat = b0 + 2; ln.end_sec = beatToSec(ln.end_beat); }
          timeBtn.textContent = 'Bar ' + ln.bar + ' · ' + fmtTs(ln.start_sec);
          scheduleSave();
        },
      });

      const endBarIn = h('input.ly-bar-in', {
        type: 'number',
        step: '0.25',
        min: '1',
        value: String(Math.round(barPos(ln.end_beat) * 100) / 100),
        'aria-label': 'End bar',
        title: 'End bar',
        onchange: (e) => {
          const b1 = Math.max(ln.start_beat + 0.25, barToBeat(e.target.value));
          ln.end_beat = b1;
          ln.end_sec = beatToSec(b1);
          scheduleSave();
        },
      });

      const txtIn = h('input.ly-text-in', {
        type: 'text',
        value: ln.text,
        'aria-label': 'Lyric line text',
        oninput: (e) => {
          ln.text = e.target.value;
          scheduleSave();
        },
      });

      const askBtn = h('button.btn.sm', {
        type: 'button',
        title: 'Reference this lyric line in the AI Assistant to point out a fix',
        onclick: () => askAiAboutLine(ln),
      }, 'Ask AI');

      const delBtn = h('button.btn.sm', {
        type: 'button',
        'aria-label': 'Delete lyric line',
        title: 'Delete line',
        onclick: () => {
          LY.lines = LY.lines.filter((x) => x.id !== ln.id);
          scheduleSave();
          renderDialogBody();
        },
      }, '×');

      return h('div.ly-row' + (LY.sel === ln.id ? '.active' : ''), { 'data-ly-id': ln.id },
        timeBtn, startBarIn, endBarIn, txtIn, h('div.ly-row-acts', null, askBtn, delBtn));
    });

    body.replaceChildren(...rows);
  }

  function close() {
    const o = HX.$ && HX.$('#lyricsOverlay');
    if (!o || o.hidden) return;
    o.hidden = true;
    o.onclick = null;
    dlgEls = null;
    const back = prevFocus;
    prevFocus = null;
    try { if (back && back.focus) back.focus(); } catch (e) {}
  }

  function open(opts) {
    const o = ensureOverlay();
    if (!o.hidden) return;
    prevFocus = document.activeElement;
    if (opts && opts.tab) LY.tab = opts.tab;

    const scanBtn = h('button.btn.primary', {
      type: 'button',
      id: 'lyScanBtn',
      onclick: () => scanAudio().catch(() => {}),
    }, 'Scan Audio for Lyrics');

    const searchIn = h('input.ly-search', {
      id: 'lySearchInput',
      type: 'search',
      placeholder: 'Search lyrics to jump to bar or point out a fix…',
      value: LY.query,
      oninput: (e) => { LY.query = e.target.value; if (LY.tab === 'lines') renderDialogBody(); },
    });

    const tabLines = h('button.btn.sm', {
      type: 'button',
      id: 'lyTabLines',
      onclick: () => {
        if (LY.tab === 'raw' && dlgEls && dlgEls.rawArea) {
          LY.lines = parseRawText(dlgEls.rawArea.value);
          scheduleSave();
        }
        LY.tab = 'lines';
        renderDialogBody();
      },
    }, 'Timed Lines');

    const tabRaw = h('button.btn.sm', {
      type: 'button',
      id: 'lyTabRaw',
      onclick: () => { LY.tab = 'raw'; renderDialogBody(); },
    }, 'Edit Raw Text');

    const alignBtn = h('button.btn.sm', {
      type: 'button',
      id: 'lyAlignBtn',
      onclick: () => {
        const raw = dlgEls && dlgEls.rawArea ? dlgEls.rawArea.value : formatTxt(LY.lines, false);
        alignRawText(raw).catch(() => {});
      },
    }, 'Auto-Align to Vocal');

    const addLineBtn = h('button.btn.sm', {
      type: 'button',
      id: 'lyAddLineBtn',
      onclick: () => {
        const last = LY.lines[LY.lines.length - 1];
        const b0 = last ? last.end_beat + 0.5 : (HX.pos ? HX.pos() : 0);
        const b1 = barAfter(b0);
        const item = {
          id: newId(),
          start_sec: beatToSec(b0),
          end_sec: beatToSec(b1),
          start_beat: b0,
          end_beat: b1,
          bar: beatToBar(b0),
          section: last ? last.section : '',
          text: 'New lyric line',
        };
        LY.lines.push(item);
        LY.sel = item.id;
        scheduleSave();
        renderDialogBody();
      },
    }, '+ Add Line');

    const status = h('div.ly-status', { id: 'lyStatus' },
      LY.lines.length
        ? LY.lines.length + ' lyric line' + (LY.lines.length === 1 ? '' : 's') + ' loaded · click any Bar/Time to jump playhead, or Ask AI to point out a fix.'
        : 'Click "Scan Audio for Lyrics" to scan your vocal track, or paste lyrics in "Edit Raw Text".');

    const body = h('div.ly-body', { id: 'lyBody' });

    const showLaneChk = h('input', {
      type: 'checkbox',
      id: 'lyShowLaneChk',
      checked: LY.shown,
      onchange: (e) => setShown(!!e.target.checked),
    });

    const tsChk = h('input', {
      type: 'checkbox',
      id: 'lyExportTsChk',
      checked: LY.includeTimestamps,
      onchange: (e) => {
        LY.includeTimestamps = !!e.target.checked;
        if (LY.tab === 'raw' && dlgEls && dlgEls.rawArea) {
          dlgEls.rawArea.value = formatTxt(LY.lines, LY.includeTimestamps);
        }
      },
    });

    const exportBtn = h('button.btn', {
      type: 'button',
      id: 'lyExportTxtBtn',
      onclick: async () => {
        try {
          const text = (LY.tab === 'raw' && dlgEls && dlgEls.rawArea)
            ? dlgEls.rawArea.value
            : formatTxt(LY.lines, LY.includeTimestamps);
          const res = await exportTxt({ text, includeTimestamps: LY.includeTimestamps, save: true });
          setStatus('Exported lyrics to ' + (res.path || res.filename), 'ok');
          if (HX.toast) HX.toast('Exported ' + (res.filename || 'lyrics.txt'), 2200);
        } catch (err) {
          setStatus(plainErr(err), 'err');
        }
      },
    }, 'Export Lyrics (.txt)');

    const saveCloseBtn = h('button.btn.primary', {
      type: 'button',
      id: 'lySaveCloseBtn',
      onclick: async () => {
        if (LY.tab === 'raw' && dlgEls && dlgEls.rawArea) {
          LY.lines = parseRawText(dlgEls.rawArea.value);
        }
        await save().catch(() => {});
        close();
      },
    }, 'Done');

    const dialog = h('div.lyrics-dlg', {
      role: 'dialog',
      'aria-modal': 'true',
      'aria-label': 'Lyrics Scanner and Editor',
      tabindex: '-1',
    },
      h('h3', null, 'Lyrics Scanner & Editor', h('small', null, 'Esc to close')),
      h('div.ly-toolbar', null, scanBtn, searchIn),
      h('div.ly-tabs', null, tabLines, tabRaw, addLineBtn, alignBtn),
      status,
      body,
      h('div.ly-footer', null,
        h('div.ly-footer-group', null,
          h('label.ly-chk', null, showLaneChk, h('span', null, 'Show Lyrics Lane on Timeline')),
          h('label.ly-chk', null, tsChk, h('span', null, 'Include Timestamps in .txt'))),
        h('div.ly-footer-group', null, exportBtn, saveCloseBtn)),
    );

    dlgEls = { dialog, status, body, tabLines, tabRaw, alignBtn, addLineBtn, rawArea: null };
    renderDialogBody();
    o.replaceChildren(dialog);
    o.hidden = false;

    o.onclick = (e) => { if (e && e.target === o) close(); };
    o.onkeydown = (e) => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); }
    };
    try { dialog.focus(); } catch (e) {}
  }

  /* ── Arrangement Timeline Lyrics Lane (mirrors HX.chordTrack) ── */
  function setShown(on) {
    LY.shown = !!on;
    try { localStorage.setItem(SHOWN_KEY, LY.shown ? '1' : '0'); } catch (e) {}
    if (LY.shown && !LY.lines.length) load();
    rerenderLane();
    return LY.shown;
  }

  function lineAt(beat) {
    for (let i = 0; i < LY.lines.length; i++) {
      const ln = LY.lines[i];
      if (beat >= ln.start_beat && beat <= ln.end_beat) return ln;
    }
    return null;
  }

  function rows() {
    return LY.shown ? [{ t: T, y: 0, hgt: LANE_H, lyricsLane: true }] : [];
  }

  function header() {
    if (!LY.shown) return [];
    const n = LY.lines.length;
    const sub = LY.busy ? 'scanning…' : (n ? n + (n === 1 ? ' line' : ' lines') : 'no lyrics');
    LY.subBase = sub;
    const editBtn = h('button.ct-menu-btn', {
      type: 'button',
      'aria-label': 'Open Lyrics Scanner and Editor',
      title: 'Scan, edit, or export lyrics',
      onclick: (e) => { e.stopPropagation(); open(); },
    }, '✎');
    const el = h('div.th.lyrics', {
      style: { height: LANE_H + 'px' },
      role: 'group',
      tabindex: '0',
      'aria-label': 'Lyrics Track: ' + sub,
      'data-info': 'Lyrics Track · click a lyric to jump playhead, double-click to edit or scan lyrics',
    },
      h('i.chip', { style: { background: '#56b986' } }),
      h('div.th-name', null, h('b', null, 'Lyrics'), (LY.subEl = h('small', null, sub))),
      editBtn);
    el.addEventListener('dblclick', () => open());
    return [el];
  }

  function draw(ctx, r, env) {
    if (!ctx || !r || !env) return;
    const X = env.X, w = env.w;
    ctx.save();
    ctx.fillStyle = 'rgba(20, 26, 36, 0.72)';
    ctx.fillRect(0, r.y, w, r.hgt);
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.08)';
    ctx.beginPath();
    ctx.moveTo(0, r.y + r.hgt - 0.5);
    ctx.lineTo(w, r.y + r.hgt - 0.5);
    ctx.stroke();

    ctx.font = '11px system-ui, -apple-system, sans-serif';
    ctx.textBaseline = 'middle';
    const midY = r.y + r.hgt / 2;
    for (let i = 0; i < LY.lines.length; i++) {
      const ln = LY.lines[i];
      const x0 = X(ln.start_beat);
      const x1 = Math.max(x0 + 28, X(ln.end_beat));
      if (x1 < 0 || x0 > w) continue;
      const bw = Math.max(24, x1 - x0 - 2);
      const active = LY.sel === ln.id || LY.under === ln.id;
      ctx.fillStyle = active ? 'rgba(86, 185, 134, 0.34)' : 'rgba(86, 185, 134, 0.16)';
      ctx.strokeStyle = active ? '#56b986' : 'rgba(86, 185, 134, 0.45)';
      ctx.fillRect(x0 + 1, r.y + 3, bw, r.hgt - 6);
      ctx.strokeRect(x0 + 1, r.y + 3, bw, r.hgt - 6);

      ctx.save();
      ctx.beginPath();
      ctx.rect(x0 + 4, r.y + 2, Math.max(0, bw - 8), r.hgt - 4);
      ctx.clip();
      ctx.fillStyle = '#e9eef7';
      ctx.fillText(ln.text, x0 + 6, midY);
      ctx.restore();
    }
    ctx.restore();
  }

  function pointerDown(e, hit) {
    if (!hit) return;
    const ln = lineAt(hit.beat);
    if (ln) seekToLine(ln);
  }

  function dblclick(hit) {
    const ln = hit && lineAt(hit.beat);
    if (ln) LY.sel = ln.id;
    open({ tab: 'lines' });
  }

  function info(hit) {
    const ln = hit && lineAt(hit.beat);
    if (ln) return 'Lyrics · Bar ' + (ln.bar || beatToBar(ln.start_beat)) + ' (' + fmtTs(ln.start_sec) + '): "' + ln.text + '" · double-click to edit';
    return 'Lyrics Track · double-click to scan or edit lyrics';
  }

  HX.lyrics = {
    open,
    close,
    isOpen: () => { const o = HX.$ && HX.$('#lyricsOverlay'); return !!(o && !o.hidden); },
    scan: scanAudio,
    align: alignRawText,
    save,
    load,
    exportTxt,
    formatTxt,
    parseRawText,
    getText: (includeTs) => formatTxt(LY.lines, includeTs !== undefined ? includeTs : LY.includeTimestamps),
    setText: (raw) => { LY.lines = parseRawText(raw); emitChanged(); scheduleSave(); return clone(LY.lines); },
    get lines() { return clone(LY.lines); },
    setLines: (arr) => { LY.lines = normalizeClientLines(arr); emitChanged(); scheduleSave(); return clone(LY.lines); },
    rows,
    header,
    draw,
    pointerDown,
    dblclick,
    info,
    toggle: () => setShown(!LY.shown),
    show: (on) => setShown(on),
    isShown: () => LY.shown,
    laneHeight: LANE_H,
  };

  try { LY.shown = localStorage.getItem(SHOWN_KEY) === '1'; } catch (e) {}
  const btn = HX.$ && HX.$('#btnViewLyrics');
  if (btn) btn.addEventListener('click', () => open());
  if (HX.on) HX.on('session', () => { const d = sessionDirSync(); if (d && d !== LY.lastLoaded) load(); });
  load();
})();
