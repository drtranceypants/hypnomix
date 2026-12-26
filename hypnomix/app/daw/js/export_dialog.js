/* Hypnomix · Export Audio dialog (⇧⌘R / Export… button).
   Supports Master bounce (session_export_mix) and All / Selected Track stems (stems_export)
   on the live engine, plus a mock export summary in Demo mode, with live progress feedback,
   Escape-to-close, and keyboard focus trapping. */
(function () {
  'use strict';
  const HX = window.HX, h = HX.h;

  const SAMPLE_RATES = [44100, 48000, 96000];
  const BIT_DEPTHS = [16, 24, 32];
  const DITHERS = [
    { value: 'none', label: 'None' },
    { value: 'triangular', label: 'Triangular' },
    { value: 'shaped', label: 'Shaped' },
    { value: 'rectangular', label: 'Rectangular' },
  ];
  const PROJECT_FORMATS = [
    { value: 'als', label: 'Ableton Live (.als)' },
    { value: 'dawproject', label: 'DAWproject (.dawproject)' },
    { value: 'rpp', label: 'REAPER (.rpp)' },
  ];
  const FORMATS = [
    { value: 'wav', label: 'WAV' },
    { value: 'flac', label: 'FLAC' },
    { value: 'mp3', label: 'MP3' },
  ];
  const TRACK_MODES = [
    { value: 'master', label: 'Master' },
    { value: 'all', label: 'All Individual Tracks' },
    { value: 'selected', label: 'Selected Tracks' },
  ];
  const LUFS_TARGETS = [
    { value: 'off', label: 'Off (Keep Mix Level)' },
    { value: '-14', label: '-14 LUFS · Spotify / YouTube' },
    { value: '-16', label: '-16 LUFS · Apple Music' },
    { value: '-9', label: '-9 LUFS · Club / EDM Master' },
    { value: '-23', label: '-23 LUFS · Broadcast (EBU R128)' },
  ];
  const TRUE_PEAK_CEILINGS = [
    { value: '-1.0', label: '-1.0 dBTP' },
    { value: '-0.5', label: '-0.5 dBTP' },
    { value: '-0.1', label: '-0.1 dBTP' },
  ];

  let prevFocus = null;
  let running = false;
  let pollTimer = null;
  let demoTimer = null;
  let unsubExport = null;
  let els = null;
  let openedAt = 0;
  let backdropDown = false;

  function beatsPerBar() {
    const s = HX.S && HX.S.session;
    const ts = s && (s.meter || s.sig || s.timeSig);
    return (ts && ts[0] > 0) ? ts[0] : 4;
  }

  /* bars as the ruler counts them (js/tempogrid.js): with a tempo map they are not all equally long */
  const barOf = (beat) => (HX.barOf ? HX.barOf(beat) : beat / beatsPerBar() + 1);
  const barStart = (bar) => (HX.barStart ? HX.barStart(bar) : (bar - 1) * beatsPerBar());

  function sanitizeName(raw) {
    return String(raw || 'Untitled').trim().replace(/[^\w\s.-]+/g, '_').replace(/\s+/g, ' ') || 'Untitled';
  }

  function defaultRange() {
    const s = (HX.S && HX.S.session) || {};
    const bpb = beatsPerBar();
    const lp = s.loop;
    if (lp && (lp.on || lp.enabled) && Number.isFinite(lp.start) && Number.isFinite(lp.end) && lp.end > lp.start) {
      return { startBeat: Math.max(0, lp.start), lengthBeats: lp.end - lp.start, source: 'loop' };
    }
    /* The song ends where its last clip ends, not where the Arrange view stops scrolling (that is four bars and more
       further on, and every export ended in that silence). One bar more, so reverbs and long notes can ring out. */
    const songEnd = HX.timeOps && typeof HX.timeOps.songEndBeats === 'function' ? HX.timeOps.songEndBeats() : 0;
    if (Number.isFinite(songEnd) && songEnd > 0) {
      return { startBeat: 0, lengthBeats: barStart(Math.ceil(barOf(songEnd) - 1e-3) + 1), source: 'song' };
    }
    const sessLen = (HX.timeOps && typeof HX.timeOps.sessionLengthBeats === 'function')
      ? HX.timeOps.sessionLengthBeats()
      : s.lengthBeats;
    const len = Number.isFinite(sessLen) && sessLen > 0 ? sessLen : bpb * 8;
    return { startBeat: 0, lengthBeats: len, source: 'song' };
  }

  function selectedTracks() {
    const S = HX.S || {};
    const all = (HX.allTracks ? HX.allTracks() : (S.tracks || [])).filter((t) => t && !t.isMaster);
    const ids = new Set();
    if (HX.selectedTrackIds) {
      (HX.selectedTrackIds() || []).forEach((id) => ids.add(id));
    }
    if (S.ui && Array.isArray(S.ui.selectedTracks)) {
      S.ui.selectedTracks.forEach((id) => ids.add(id));
    }
    if (S.ui && S.ui.trackId) ids.add(S.ui.trackId);
    return all.filter((t) => ids.has(t.id));
  }

  function allExportableTracks() {
    const S = HX.S || {};
    return (HX.allTracks ? HX.allTracks() : (S.tracks || [])).filter((t) => t && !t.isMaster);
  }

  function beatsToSec(beats) {
    if (HX.beatsToSec) return HX.beatsToSec(beats);
    const bpm = (HX.S && HX.S.session && (HX.S.session.tempo || HX.S.session.bpm)) || 120;
    return (beats * 60) / bpm;
  }

  function fmtDur(sec) {
    const s = Math.max(0, Number(sec) || 0);
    const m = Math.floor(s / 60);
    const r = (s % 60).toFixed(1).padStart(4, '0');
    return m + ':' + r;
  }

  function isLive() {
    return !!(HX.mcp && HX.mcp.connected && ((HX.liveEngine && HX.liveEngine.on !== false) || (HX.live && HX.live.on)));
  }

  function ensureOverlay() {
    let o = HX.$('#exportOverlay');
    if (!o) {
      o = h('div.overlay', { id: 'exportOverlay', hidden: true });
      document.body.append(o);
    }
    return o;
  }

  function clearTimers(keepJob) {
    /* keepJob: an export is running and only the dialog closes — its poll / demo timer must still fire */
    if (!keepJob && pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
    if (!keepJob && demoTimer) { clearTimeout(demoTimer); demoTimer = null; }
    if (unsubExport) { unsubExport(); unsubExport = null; }
  }

  function trapFocus(o, dialog, e) {
    if (e.key !== 'Tab') return;
    e.preventDefault();
    e.stopPropagation();
    const f = [...o.querySelectorAll('button, input, select, textarea, a[href], [tabindex]')].filter(
      (x) => x !== dialog && !x.disabled && x.tabIndex >= 0 && !x.hidden
    );
    if (!f.length) { dialog.focus(); return; }
    const i = f.indexOf(document.activeElement);
    const next = i < 0 ? (e.shiftKey ? f.length - 1 : 0) : (i + (e.shiftKey ? -1 : 1) + f.length) % f.length;
    f[next].focus();
  }

  function readOptions() {
    if (!els) return null;
    const startBar = Math.max(1, Number(els.startBar.value) || 1);
    const lengthBars = Math.max(0.25, Number(els.lengthBars.value) || 1);
    const startBeat = barStart(startBar);
    const lengthBeats = barStart(startBar + lengthBars) - startBeat;
    const renderedTrack = els.renderedTrack.value;
    const sampleRate = Number(els.sampleRate.value) || 48000;
    const bitDepth = Number(els.bitDepth.value) || 24;
    const dither = bitDepth === 32 ? 'none' : els.dither.value;
    const normalize = !!els.normalize.checked;
    const rawLufs = els.lufsTarget ? els.lufsTarget.value : 'off';
    const targetLufs = rawLufs && rawLufs !== 'off' ? Number(rawLufs) : null;
    const truePeakDb = els.truePeak ? Number(els.truePeak.value) : -1.0;
    const metadata = {};
    if (els.metaTitle && els.metaTitle.value.trim()) metadata.title = els.metaTitle.value.trim();
    if (els.metaArtist && els.metaArtist.value.trim()) metadata.artist = els.metaArtist.value.trim();
    if (els.metaAlbum && els.metaAlbum.value.trim()) metadata.album = els.metaAlbum.value.trim();
    if (els.metaBpm && els.metaBpm.value.trim()) metadata.bpm = els.metaBpm.value.trim();
    if (els.metaKey && els.metaKey.value.trim()) metadata.key = els.metaKey.value.trim();
    if (els.metaIsrc && els.metaIsrc.value.trim()) metadata.isrc = els.metaIsrc.value.trim();
    const convertMono = !!(els.convertMono && els.convertMono.checked);
    const realtime = !!(els.realtime && els.realtime.checked);
    const includeMasterChain = !!(els.includeMasterChain && els.includeMasterChain.checked);
    const tailSeconds = Math.max(0, Math.min(30, Number(els.tailSeconds && els.tailSeconds.value) || 0));
    const format = els.format.value || 'wav';
    const projectFormat = (els.projectFormat && els.projectFormat.value) || 'als';
    const exportLyricsTxt = !!(els.exportLyricsTxt && els.exportLyricsTxt.checked);
    const lyricsTimestamps = !!(els.lyricsTimestamps && els.lyricsTimestamps.checked);
    const lyricsText = els.lyricsText ? String(els.lyricsText.value || '') : '';
    const folder = (els.folder.value || '').trim() || '~/Music/HypnoMix Exports';
    const name = sanitizeName(els.name.value);
    const tracks = renderedTrack === 'selected' ? selectedTracks()
      : renderedTrack === 'all' ? allExportableTracks() : [];
    return {
      renderedTrack,
      startBar,
      lengthBars,
      startBeat,
      lengthBeats,
      sampleRate,
      bitDepth,
      dither,
      normalize,
      targetLufs,
      truePeakDb,
      metadata,
      convertMono,
      realtime,
      includeMasterChain,
      tailSeconds,
      format,
      projectFormat,
      exportLyricsTxt,
      lyricsTimestamps,
      lyricsText,
      folder,
      name,
      tracks,
      trackIds: tracks.map((t) => t.id),
    };
  }

  function buildPayload(opts) {
    const o = opts || readOptions();
    const startSec = beatsToSec(o.startBeat);
    const endSec = beatsToSec(o.startBeat + o.lengthBeats);
    /* Always compute start_samples / end_samples in the SESSION sample rate (not target output sampleRate) */
    const sessSr = Number(HX.S && HX.S.session && HX.S.session.sampleRate) || o.sampleRate || 48000;
    const startSample = Math.max(0, Math.round(startSec * sessSr));
    const endSample = Math.max(startSample + 1, Math.round(endSec * sessSr));
    const baseFolder = o.folder.replace(/[\\/]+$/, '');
    const sep = (baseFolder.includes('\\') || /^[A-Za-z]:/.test(baseFolder)) ? '\\' : '/';
    const ext = '.' + o.format;

    if (o.renderedTrack === 'master') {
      const filename = o.name.toLowerCase().endsWith(ext) ? o.name : (o.name + ext);
      const args = {
        path: baseFolder + sep + filename,
        sample_rate: o.sampleRate,
        bit_depth: o.bitDepth,
        dither: o.dither,
        normalize: o.normalize,
        format: o.format,
        /* Engine schema names (plural): the singular forms were silently ignored, exporting the whole song. */
        start_samples: startSample,
        /* the engine has a tail only for stems: a mix with one ends that much later */
        end_samples: endSample + Math.round((o.tailSeconds || 0) * sessSr),
      };
      if (o.convertMono) args.mono = true;
      if (o.realtime) args.realtime = true;
      return {
        tool: 'session_export_mix',
        args,
      };
    }

    /* stems_export's schema is strict (additionalProperties false): keep default args strictly within its schema.
       It writes WAV stems named by name_pattern (FLAC / MP3 / Mono / Normalize post-processing happens in /api/daw/export-finalize);
       the dialog's scope/prefix/options stay in `meta` for summary and post-processing. */
    const STEM_DITHER = { none: 'none', triangular: 'tri', shaped: 'shaped', rectangular: 'rect' };
    const stemArgs = {
      tracks: o.trackIds,
      folder: baseFolder,
      name_pattern: o.name + '_{name}',
      sample_rate: o.sampleRate,
      bit_depth: o.bitDepth,
      dither: STEM_DITHER[o.dither] || 'none',
      start_samples: startSample,
      end_samples: endSample,
    };
    if (o.includeMasterChain) stemArgs.include_master_chain = true;
    if (o.tailSeconds > 0) stemArgs.tail_seconds = o.tailSeconds;
    return {
      tool: 'stems_export',
      meta: {
        scope: o.renderedTrack === 'selected' ? 'selected' : 'all',
        prefix: o.name,
        directory: baseFolder,
        normalize: !!o.normalize,
        mono: !!o.convertMono,
        realtime: !!o.realtime,
        via_master: !!o.includeMasterChain,
        include_master_chain: !!o.includeMasterChain,
        tail_seconds: o.tailSeconds || 0,
      },
      args: stemArgs,
    };
  }

  function estimateExportSizeBytes(o, lenSec) {
    const totalSec = Math.max(0.1, (Number(lenSec) || 0) + (Number(o.tailSeconds) || 0));
    const channels = o.convertMono ? 1 : 2;
    const count = o.renderedTrack === 'master' ? 1 : Math.max(0, o.tracks ? o.tracks.length : 0);
    if (!count) return 0;
    const sr = Number(o.sampleRate) || 48000;
    const bytesPerSample = Math.max(2, Math.round((Number(o.bitDepth) || 24) / 8));
    let perTrack = sr * channels * bytesPerSample * totalSec;
    if (o.format === 'flac') perTrack *= 0.58;
    else if (o.format === 'mp3') perTrack = (320000 / 8) * totalSec * (channels === 1 ? 0.65 : 1.0);
    return perTrack * count;
  }

  /* what the written file is: an MP3 has a bit rate and no bit depth, a FLAC holds at most 24 bits (_encode_cmd in daw.py) */
  function formatLine(o) {
    const start = o.format.toUpperCase() + ' · ' + o.sampleRate + ' Hz · ';
    if (o.format === 'mp3') return start + '320 kbps';
    const bits = o.format === 'flac' ? Math.min(24, o.bitDepth) : o.bitDepth;
    return start + bits + '-bit' + (bits === 32 ? ' float' : '') + (o.dither && o.dither !== 'none' ? ' · Dither: ' + o.dither : '');
  }

  function fmtSize(bytes) {
    if (!bytes || bytes <= 0) return '';
    if (bytes >= 1024 * 1024 * 1024) return '~' + (bytes / (1024 * 1024 * 1024)).toFixed(2) + ' GB';
    if (bytes >= 1024 * 1024) return '~' + (bytes / (1024 * 1024)).toFixed(1) + ' MB';
    return '~' + Math.max(1, Math.round(bytes / 1024)) + ' KB';
  }

  function updateDerived() {
    if (!els) return;
    const o = readOptions();
    const startSec = beatsToSec(o.startBeat);
    const lenSec = beatsToSec(o.lengthBeats);
    if (els.rangeHint) {
      const est = fmtSize(estimateExportSizeBytes(o, lenSec));
      const tailNote = o.tailSeconds > 0 ? (' +' + o.tailSeconds + 's tail') : '';
      els.rangeHint.textContent = fmtDur(startSec) + ' → ' + fmtDur(startSec + lenSec) + ' (' + fmtDur(lenSec) + tailNote + (est ? ' · ' + est : '') + ')';
    }
    if (els.dither) {
      const isFloat = o.bitDepth === 32;
      els.dither.disabled = running || isFloat;
      if (isFloat) els.dither.value = 'none';
    }
    if (els.includeMasterChain) {
      els.includeMasterChain.disabled = running || o.renderedTrack === 'master';
    }
    if (els.lufsTarget) {
      const isMaster = o.renderedTrack === 'master';
      els.lufsTarget.disabled = running || !isMaster;
      if (!isMaster) els.lufsTarget.value = 'off';
      els.lufsTarget.title = isMaster
        ? 'Target integrated loudness for Master export'
        : 'Loudness target applies to Master export only so stem balance stays intact';
    }
    if (els.truePeak) {
      els.truePeak.disabled = running || o.renderedTrack !== 'master' || o.targetLufs == null;
    }
    if (els.trackHint) {
      if (o.renderedTrack === 'master') {
        els.trackHint.textContent = o.convertMono ? 'Mono master output' : 'Stereo master output';
      } else if (o.renderedTrack === 'all') {
        els.trackHint.textContent = o.tracks.length + ' individual track' + (o.tracks.length === 1 ? '' : 's');
      } else {
        els.trackHint.textContent = o.tracks.length
          ? o.tracks.length + ' selected (' + o.tracks.map((t) => t.name).slice(0, 3).join(', ') + (o.tracks.length > 3 ? '…' : '') + ')'
          : 'No non-master tracks selected';
      }
    }
  }

  // The progress and the place of the finished file stand at the end of a dialog taller than most screens.
  function showTheEnd() {
    if (els && els.dialog) els.dialog.scrollTop = els.dialog.scrollHeight;
  }

  function setProgress(pct, label, kind) {
    if (!els) return;
    const clamped = Math.max(0, Math.min(100, Math.round(pct)));
    const first = els.progWrap.hidden;
    els.progWrap.hidden = false;
    els.progBar.style.width = clamped + '%';
    els.progBar.setAttribute('aria-valuenow', String(clamped));
    els.progText.textContent = label || (clamped + '%');
    els.progWrap.classList.toggle('err', kind === 'err');
    els.progWrap.classList.toggle('done', kind === 'done');
    if (running && (first || kind)) showTheEnd();
  }

  function setBusy(on) {
    running = !!on;
    if (!els) return;
    els.exportBtn.disabled = running;
    els.exportBtn.textContent = running ? 'Exporting…' : 'Export';
    if (els.closeBtn) {
      els.closeBtn.textContent = running ? 'Hide' : 'Cancel';
      els.closeBtn.title = running ? 'Hide this window: the export keeps running and a message says when it is done' : '';
    }
    [els.renderedTrack, els.startBar, els.lengthBars, els.sampleRate, els.bitDepth, els.dither, els.normalize, els.lufsTarget, els.truePeak, els.convertMono, els.realtime, els.includeMasterChain, els.tailSeconds, els.format, els.folder, els.folderBrowse, els.name, els.metaTitle, els.metaArtist, els.metaAlbum, els.metaBpm, els.metaKey, els.metaIsrc, els.projectFormat, els.projectExportBtn, els.exportLyricsTxt, els.lyricsTimestamps, els.lyricsText, els.lyricsScanBtn, els.lyricsExportBtn, els.lyricsEditorBtn].forEach((el) => {
      if (el) el.disabled = running;
    });
    if (!running) updateDerived();
  }

  function formatExportError(err) {
    const raw = (err && typeof err === 'object' && err.message != null) ? String(err.message) : String(err || '');
    const first = raw.split(/\r?\n/)[0].trim();
    if (!first || /^(undefined|null|nan|error)$/i.test(first)) {
      return 'Could not complete the export. Check the output folder and engine connection, then try again.';
    }
    if (/traceback|file\s+"|internal server error|http\s+5\d\d/i.test(raw)) {
      return 'The audio engine ran into a server error while exporting. Check the output folder and try again.';
    }
    if (/failed to fetch|networkerror|load failed|econnrefused/i.test(raw)) {
      return 'Could not reach the audio engine. Make sure HypnoDAW is running and try again.';
    }
    return first.replace(/\bundefined\b|\bNaN\b/g, 'unknown');
  }

  function showSummary(lines) {
    if (!els) return;
    els.summary.replaceChildren(...lines.map((line) => h('div.exp-sum-line', null, line)));
    els.summary.hidden = false;
    showTheEnd();
  }

  async function runExport() {
    if (running || !els) return;
    const opts = readOptions();
    if (opts.renderedTrack === 'selected' && !opts.trackIds.length) {
      setProgress(0, 'Select at least one track before exporting Selected Tracks.', 'err');
      return;
    }
    const payload = buildPayload(opts);
    els.summary.hidden = true;
    setBusy(true);

    if (!isLive()) {
      /* Demo mode: simulate brief progress then show mock export summary */
      setProgress(25, 'Demo mode · preparing mock export…');
      await new Promise((resolve) => { demoTimer = setTimeout(resolve, 120); });
      if (!api.isOpen()) { setBusy(false); return; }
      setProgress(100, 'Demo export complete (no audio written)', 'done');
      const targetLabel = opts.renderedTrack === 'master'
        ? 'Master (' + payload.args.path + ')'
        : (opts.renderedTrack === 'all' ? 'All Individual Tracks' : 'Selected Tracks') +
          ' (' + opts.tracks.length + ' stem' + (opts.tracks.length === 1 ? '' : 's') + ' → ' + opts.folder + ')';
      let demoLyricNote = '';
      if (opts.exportLyricsTxt && HX.lyrics && typeof HX.lyrics.exportTxt === 'function') {
        const ltxt = (opts.lyricsText || '').trim() || (HX.lyrics.getText ? HX.lyrics.getText(opts.lyricsTimestamps) : '');
        if (ltxt) {
          try {
            const lres = await HX.lyrics.exportTxt({
              folder: opts.folder,
              name: opts.name + '_lyrics.txt',
              text: ltxt,
              includeTimestamps: opts.lyricsTimestamps,
              title: (opts.metadata && opts.metadata.title) || '',
              save: true,
            });
            demoLyricNote = 'Lyrics (.txt): ' + (lres && lres.filename ? lres.filename : (opts.name + '_lyrics.txt'));
          } catch (e) {
            demoLyricNote = 'Lyrics (.txt) skipped: ' + formatExportError(e);
          }
        }
      }
      showSummary([
        'Demo mode summary — no files were written to disk.',
        'Source: ' + targetLabel,
        'Format: ' + formatLine(opts)
          + (opts.targetLufs != null ? ' · Target ' + opts.targetLufs + ' LUFS (' + opts.truePeakDb + ' dBTP)' : (opts.normalize ? ' · Normalized' : ''))
          + (opts.convertMono ? ' · Mono' : '')
          + (opts.realtime ? ' · Real-Time' : '')
          + (opts.includeMasterChain && opts.renderedTrack !== 'master' ? ' · Via Master FX' : '')
          + (opts.tailSeconds > 0 ? ' · Tail ' + opts.tailSeconds + 's' : '')
          + (Object.keys(opts.metadata || {}).length ? ' · Tagged (' + Object.keys(opts.metadata).join(', ') + ')' : ''),
        'Range: Bar ' + opts.startBar + ', length ' + opts.lengthBars + ' bars (' + fmtDur(beatsToSec(opts.lengthBeats)) + ')',
      ].concat(demoLyricNote ? [demoLyricNote] : []));
      if (HX.toast) HX.toast('Demo export summary ready', 2400);
      setBusy(false);
      return;
    }

    /* Live engine mode */
    setProgress(5, 'Starting the export…');
    try {
      let rpcArgs = Object.assign({}, payload.args);
      let prep = null;
      if (HX.api && HX.api.inApp && typeof HX.api.post === 'function') {
        prep = await HX.api.post('/api/daw/export-prepare', {
          folder: opts.folder,
          name: opts.name,
          format: opts.format,
          mode: opts.renderedTrack,
          dither: opts.dither,
          mono: opts.convertMono,
          realtime: opts.realtime,
          normalize: opts.normalize,
          include_master_chain: opts.includeMasterChain,
          via_master: opts.includeMasterChain,
          tail_seconds: opts.tailSeconds,
        });
        if (prep && prep.folder) {
          if (els && els.folder) els.folder.value = prep.folder;
          if (HX.prefs && HX.prefs.set) HX.prefs.set('exportFolder', prep.folder);
        }
        if (opts.renderedTrack === 'master' && prep && prep.wav_path) {
          rpcArgs = Object.assign({}, rpcArgs, { path: prep.wav_path, format: 'wav' });
        } else if (prep && (prep.stems_folder || prep.folder)) {
          /* FLAC / MP3 stems: the engine writes WAVs into a hidden folder of their own, encoded below */
          rpcArgs = Object.assign({}, rpcArgs, { folder: prep.stems_folder || prep.folder });
        }
      }
      let res;
      try {
        res = await HX.mcp.call(payload.tool, rpcArgs);
      } catch (rpcErr) {
        const msg = String((rpcErr && rpcErr.message) || rpcErr || '');
        if (/-32602|unknown argument|unexpected|additional/i.test(msg)) {
          const fallbackArgs = Object.assign({}, rpcArgs);
          delete fallbackArgs.mono;
          delete fallbackArgs.realtime;
          delete fallbackArgs.tail_seconds;
          delete fallbackArgs.via_master;
          res = await HX.mcp.call(payload.tool, fallbackArgs);
        } else {
          throw rpcErr;
        }
      }
      const jobId = res && (res.jobId || res.job_id);
      let lastJob = res || null;
      if (HX.liveEngine && HX.liveEngine.readExport) HX.liveEngine.readExport();
      else if (HX.live && HX.live.readExport) HX.live.readExport();

      if (jobId && HX.mcp.has && HX.mcp.has('export_status')) {
        await new Promise((resolve, reject) => {
          /* keeps polling when the dialog is hidden mid-export: resolving early finalized (transcoded / loudness-
             matched) a WAV the engine was still writing and said "Export finished"; and close() clearing this timer
             left the export hanging forever */
          const poll = async () => {
            pollTimer = null;
            try {
              const st = await HX.mcp.call('export_status', { job_id: jobId }, { quiet: true });
              const job = (st && st.jobs && st.jobs.find((j) => j.jobId === jobId || j.job_id === jobId)) || st || {};
              const pct = Math.round(((job.progress != null ? job.progress : 0) * 100));
              if (job.state === 'running') {
                setProgress(Math.max(5, pct), 'Exporting… ' + pct + '%');
                pollTimer = setTimeout(poll, 600);
              } else if (job.state === 'error' || job.state === 'failed') {
                reject(new Error(job.error || 'Export failed'));
              } else {
                lastJob = job;
                resolve(job);
              }
            } catch (err) {
              reject(err);
            }
          };
          pollTimer = setTimeout(poll, 300);
        });
      }

      const stemsDir = (prep && prep.folder) || rpcArgs.folder;
      let finalDest = opts.renderedTrack === 'master'
        ? ((prep && prep.final_path) || rpcArgs.path)
        : (stemsDir + '/' + opts.name + '_*.' + (prep && prep.stems_folder ? opts.format : 'wav'));
      /* a MIDI track with no instrument is left out by the engine (stems_export "skipped"), not a failed export */
      const skipped = (lastJob && Array.isArray(lastJob.skipped)) ? lastJob.skipped : [];
      let encodeNote = '';
      const hasMeta = Object.keys(opts.metadata || {}).length > 0;
      const needStemPost = (prep && prep.stems_folder) || opts.convertMono || opts.normalize || opts.targetLufs != null || hasMeta;
      if (opts.renderedTrack !== 'master' && needStemPost && HX.api && HX.api.inApp) {
        const wavs = ((lastJob && lastJob.stems) || []).filter((st) => st.state === 'done' && st.path).map((st) => st.path);
        if (wavs.length) {
          setProgress(95, 'Finalizing ' + wavs.length + ' stem' + (wavs.length === 1 ? '' : 's') + '…');
          const fin = await HX.api.post('/api/daw/export-finalize', {
            wav_paths: wavs,
            format: opts.format,
            bit_depth: opts.bitDepth,
            sample_rate: opts.sampleRate,
            mono: opts.convertMono,
            normalize: opts.normalize,
            target_lufs: opts.targetLufs,
            true_peak_db: opts.truePeakDb,
            metadata: opts.metadata,
          });
          if (fin && Array.isArray(fin.failed) && fin.failed.length) encodeNote = 'Not finalized: ' + fin.failed.join('; ');
        }
      }
      let loudnessNote = '';
      const needMasterPost = (prep && prep.needs_transcode) || ((opts.convertMono || opts.targetLufs != null || hasMeta) && prep && prep.wav_path);
      if (opts.renderedTrack === 'master' && needMasterPost && HX.api && HX.api.inApp) {
        setProgress(95, 'Finalizing ' + opts.format.toUpperCase() + '…');
        const fin = await HX.api.post('/api/daw/export-finalize', {
          wav_path: prep.wav_path,
          final_path: prep.final_path,
          format: opts.format,
          bit_depth: opts.bitDepth,
          sample_rate: opts.sampleRate,
          mono: opts.convertMono,
          normalize: opts.normalize,
          target_lufs: opts.targetLufs,
          true_peak_db: opts.truePeakDb,
          metadata: opts.metadata,
        });
        if (fin && fin.path) finalDest = fin.path;
        if (fin && fin.loudness) {
          loudnessNote = 'Loudness: ' + fin.loudness.output_lufs + ' LUFS (from ' + fin.loudness.measured_lufs + ' LUFS) · Peak ' + fin.loudness.true_peak_db + ' dBTP';
        }
      }
      let lyricsNote = '';
      if (opts.exportLyricsTxt && HX.lyrics && typeof HX.lyrics.exportTxt === 'function') {
        const ltxt = (opts.lyricsText || '').trim() || (HX.lyrics.getText ? HX.lyrics.getText(opts.lyricsTimestamps) : '');
        if (ltxt) {
          try {
            const lres = await HX.lyrics.exportTxt({
              folder: (prep && prep.folder) || opts.folder,
              name: opts.name + '_lyrics.txt',
              text: ltxt,
              includeTimestamps: opts.lyricsTimestamps,
              title: (opts.metadata && opts.metadata.title) || '',
              save: true,
            });
            lyricsNote = 'Lyrics (.txt): ' + (lres && lres.path ? lres.path : (opts.name + '_lyrics.txt'));
          } catch (lerr) {
            lyricsNote = 'Lyrics (.txt) failed: ' + formatExportError(lerr);
          }
        }
      }
      setProgress(100, 'Export complete', 'done');

      const written = Math.max(0, opts.tracks.length - skipped.length);
      showSummary([
        'Exported: ' + (opts.renderedTrack === 'master' ? 'the whole mix' : written + (written === 1 ? ' track' : ' tracks')),
        'Destination: ' + finalDest,
        'Format: ' + formatLine(opts)
          + (opts.targetLufs != null ? ' · Target ' + opts.targetLufs + ' LUFS' : (opts.normalize ? ' · Normalized' : '')),
      ].concat(loudnessNote ? [loudnessNote] : [])
        .concat(lyricsNote ? [lyricsNote] : [])
        .concat(skipped.map((sk) => 'Left out: ' + (sk.trackName || 'a track') + ' (' + (sk.reason || 'nothing to export') + ')' ))
        .concat(encodeNote ? [encodeNote] : []));
      if (HX.toast) HX.toast('Export finished', 2600);
    } catch (err) {
      setProgress(0, 'Export failed: ' + formatExportError(err), 'err');
      if (HX.toast) HX.toast('Export failed', 3000);
    } finally {
      clearTimers();
      setBusy(false);
    }
  }

  async function exportProject(formatOverride, extraOpts) {
    if (running) return null;
    const o = els ? readOptions() : null;
    const fmt = String(formatOverride || (o && o.projectFormat) || 'als').toLowerCase().replace(/^\./, '');
    const folder = (extraOpts && extraOpts.folder) || (o && o.folder) || '~/Music/HypnoMix Exports';
    const name = sanitizeName((extraOpts && extraOpts.name) || (o && o.name) || (HX.S && HX.S.session && HX.S.session.name) || 'Untitled');
    if (els) { els.summary.hidden = true; setBusy(true); setProgress(15, 'Exporting project (.' + fmt + ')…'); }
    try {
      if (!HX.api || typeof HX.api.post !== 'function' || !isLive()) {
        const sep = (folder.includes('\\') || /^[A-Za-z]:/.test(folder)) ? '\\' : '/';
        const dest = folder.replace(/[\\/]+$/, '') + sep + name + '.' + fmt;
        if (els) {
          setProgress(100, 'Demo project export ready (.' + fmt + ')', 'done');
          showSummary([
            'Demo mode summary — no project file was written to disk.',
            'Project format: .' + fmt.toUpperCase(),
            'Target path: ' + dest,
            'Endpoint: POST /api/daw/export-project',
          ]);
        }
        return { ok: true, demo: true, format: fmt, path: dest };
      }
      const res = await HX.api.post('/api/daw/export-project', { format: fmt, folder, name });
      if (els) {
        setProgress(100, 'Project export complete', 'done');
        showSummary([
          'Exported project (.' + fmt + ')',
          'Destination: ' + (res && res.path ? res.path : folder),
          (res && res.summary ? 'Summary: ' + res.summary : ''),
          (res && res.report ? 'Report: ' + res.report : ''),
        ].filter(Boolean));
      }
      if (HX.toast) HX.toast('Exported .' + fmt + ' project', 2800);
      return res;
    } catch (err) {
      if (els) setProgress(0, 'Project export failed: ' + formatExportError(err), 'err');
      if (HX.toast) HX.toast('Project export failed', 3000);
      throw err;
    } finally {
      if (els) setBusy(false);
    }
  }

  async function exportLyrics(extraOpts) {
    if (running) return null;
    const o = els ? readOptions() : null;
    const folder = (extraOpts && extraOpts.folder) || (o && o.folder) || '~/Music/HypnoMix Exports';
    const name = sanitizeName((extraOpts && extraOpts.name) || (o && o.name) || (HX.S && HX.S.session && HX.S.session.name) || 'Untitled');
    const includeTimestamps = (extraOpts && extraOpts.includeTimestamps !== undefined)
      ? !!extraOpts.includeTimestamps
      : !!(o && o.lyricsTimestamps);
    const rawText = (extraOpts && typeof extraOpts.text === 'string')
      ? extraOpts.text
      : (o ? o.lyricsText : (HX.lyrics && HX.lyrics.getText ? HX.lyrics.getText(includeTimestamps) : ''));
    const title = (o && o.metadata && o.metadata.title) || '';
    if (els) { els.summary.hidden = true; setBusy(true); setProgress(30, 'Exporting lyrics (.txt)…'); }
    try {
      if (!HX.lyrics || typeof HX.lyrics.exportTxt !== 'function') {
        throw new Error('Lyrics module is not loaded.');
      }
      const res = await HX.lyrics.exportTxt({
        folder,
        name: name + '_lyrics.txt',
        text: rawText,
        includeTimestamps,
        title,
        save: true,
      });
      if (els) {
        setProgress(100, 'Lyrics exported (.txt)', 'done');
        showSummary([
          'Exported lyrics (.txt)',
          'Destination: ' + (res && res.path ? res.path : (folder + '/' + name + '_lyrics.txt')),
          (res && res.line_count ? 'Lines: ' + res.line_count : ''),
        ].filter(Boolean));
      }
      if (HX.toast) HX.toast('Exported ' + (res && res.filename ? res.filename : (name + '_lyrics.txt')), 2400);
      return res;
    } catch (err) {
      if (els) setProgress(0, 'Lyrics export failed: ' + formatExportError(err), 'err');
      if (HX.toast) HX.toast('Lyrics export failed', 2800);
      throw err;
    } finally {
      if (els) setBusy(false);
    }
  }

  function close() {
    const o = HX.$('#exportOverlay');
    if (!o || o.hidden) return;
    clearTimers(running);   /* a running export finishes in the background (runExport's finally clears `running`) */
    backdropDown = false;
    o.onclick = null;
    o.hidden = true;
    els = null;
    const back = prevFocus;
    prevFocus = null;
    try { if (back && back.focus) back.focus(); } catch (e) {}
  }

  function open(overrides) {
    const o = ensureOverlay();
    if (!o.hidden) return;
    prevFocus = document.activeElement;

    const s = (HX.S && HX.S.session) || {};
    const defRange = defaultRange();
    const firstBar = barOf(defRange.startBeat);
    const initSr = SAMPLE_RATES.includes(Number(s.sampleRate)) ? Number(s.sampleRate) : 48000;
    const initName = sanitizeName(s.name || 'Untitled');

    const renderedTrack = h('select', { id: 'expRenderedTrack', 'aria-label': 'Rendered Track', onchange: updateDerived },
      ...TRACK_MODES.map((m) => h('option', { value: m.value }, m.label)));
    const trackHint = h('span.exp-hint', { id: 'expTrackHint' });

    const startBar = h('input', {
      id: 'expStartBar', type: 'number', min: '1', step: '0.25',
      value: String(Math.round(firstBar * 100) / 100),
      'aria-label': 'Render Start (bar)', oninput: updateDerived,
    });
    const lengthBars = h('input', {
      id: 'expLengthBars', type: 'number', min: '0.25', step: '0.25',
      value: String(Math.round((barOf(defRange.startBeat + defRange.lengthBeats) - firstBar) * 100) / 100),
      'aria-label': 'Render Length (bars)', oninput: updateDerived,
    });
    const rangeHint = h('span.exp-hint', { id: 'expRangeHint' });

    const sampleRate = h('select', { id: 'expSampleRate', 'aria-label': 'Sample Rate', onchange: updateDerived },
      ...SAMPLE_RATES.map((r) => h('option', { value: String(r) }, r + ' Hz')));
    sampleRate.value = String(initSr);

    const bitDepth = h('select', { id: 'expBitDepth', 'aria-label': 'Bit Depth', onchange: updateDerived },
      ...BIT_DEPTHS.map((b) => h('option', { value: String(b) }, b + '-bit' + (b === 32 ? ' float' : ''))));
    bitDepth.value = '24';

    const dither = h('select', { id: 'expDither', 'aria-label': 'Dither', onchange: updateDerived },
      ...DITHERS.map((d) => h('option', { value: d.value }, d.label)));
    dither.value = 'none';

    const normalize = h('input', { id: 'expNormalize', type: 'checkbox', 'aria-label': 'Normalize' });
    const lufsTarget = h('select', { id: 'expLufsTarget', 'aria-label': 'Loudness Target (LUFS)', style: { flex: '1 1 0', minWidth: '0' }, onchange: updateDerived },
      ...LUFS_TARGETS.map((t) => h('option', { value: t.value }, t.label)));
    lufsTarget.value = 'off';
    const truePeak = h('select', { id: 'expTruePeak', 'aria-label': 'True-Peak Ceiling', style: { flex: '0 0 auto', width: '112px' }, onchange: updateDerived },
      ...TRUE_PEAK_CEILINGS.map((c) => h('option', { value: c.value }, c.label)));
    truePeak.value = '-1.0';
    const initBpm = s.tempo || s.bpm ? String(Math.round(Number(s.tempo || s.bpm))) : '';
    const initKey = String(s.key || '');
    const metaTitle = h('input', { id: 'expMetaTitle', type: 'text', value: initName, placeholder: 'Track Title', 'aria-label': 'Metadata Title' });
    const metaArtist = h('input', { id: 'expMetaArtist', type: 'text', value: '', placeholder: 'Artist Name', 'aria-label': 'Metadata Artist' });
    const metaAlbum = h('input', { id: 'expMetaAlbum', type: 'text', value: '', placeholder: 'Album / EP', 'aria-label': 'Metadata Album' });
    const metaBpm = h('input', { id: 'expMetaBpm', type: 'text', value: initBpm, placeholder: '128', 'aria-label': 'Metadata BPM' });
    const metaKey = h('input', { id: 'expMetaKey', type: 'text', value: initKey, placeholder: 'F minor', 'aria-label': 'Metadata Key' });
    const metaIsrc = h('input', { id: 'expMetaIsrc', type: 'text', value: '', placeholder: 'US-XXX-26-00001', 'aria-label': 'Metadata ISRC' });
    const convertMono = h('input', { id: 'expMono', type: 'checkbox', 'aria-label': 'Convert to Mono', onchange: updateDerived });
    const realtime = h('input', { id: 'expRealtime', type: 'checkbox', 'aria-label': 'Real-Time Export' });
    const includeMasterChain = h('input', { id: 'expIncludeMaster', type: 'checkbox', 'aria-label': 'Include Return and Master FX' });
    const tailSeconds = h('input', {
      id: 'expTailSec', type: 'number', min: '0', max: '30', step: '0.5', value: '0',
      'aria-label': 'Tail Seconds', title: 'So many seconds more after the end, for reverbs and echoes to ring out. Clips after the end are heard in it too.', oninput: updateDerived,
    });

    const format = h('select', { id: 'expFormat', 'aria-label': 'Format', onchange: updateDerived },
      ...FORMATS.map((f) => h('option', { value: f.value }, f.label)));
    format.value = 'wav';

    const projectFormat = h('select', { id: 'expProjectFormat', 'aria-label': 'Project Export Format' },
      ...PROJECT_FORMATS.map((f) => h('option', { value: f.value }, f.label)));
    projectFormat.value = 'als';
    const projectExportBtn = h('button.btn', {
      type: 'button',
      id: 'expProjectBtn',
      onclick: () => exportProject(projectFormat.value).catch(() => {}),
    }, 'Export Project');

    const savedFolder = (HX.prefs && HX.prefs.get && HX.prefs.get('exportFolder', '')) || '';
    const folder = h('input', {
      id: 'expFolder', type: 'text', value: savedFolder || '~/Music/HypnoMix Exports',
      'aria-label': 'Output Folder',
      title: 'Click to choose export folder in Finder (or type a path)',
      style: { cursor: 'pointer' },
    });
    let pickingFolder = false;
    const chooseExportFolder = async () => {
      if (running || pickingFolder || typeof HX.pickPath !== 'function') return;
      pickingFolder = true;
      try {
        const chosen = await HX.pickPath('folder');
        if (chosen) {
          folder.value = chosen;
          if (HX.prefs && HX.prefs.set) HX.prefs.set('exportFolder', chosen);
          updateDerived();
        }
      } finally {
        pickingFolder = false;
      }
    };
    folder.addEventListener('click', (e) => {
      if (e && e.altKey) return;   /* Alt+click allows direct text cursor placement without opening Finder */
      chooseExportFolder();
    });
    const folderBrowse = h('button.btn', {
      type: 'button',
      id: 'expFolderBrowse',
      'aria-label': 'Choose Output Folder in Finder',
      title: 'Choose Output Folder in Finder',
      onclick: chooseExportFolder,
    }, 'Browse…');
    if (!savedFolder && !(overrides && overrides.folder) && HX.api && HX.api.inApp && typeof HX.api.post === 'function') {
      HX.api.post('/api/daw/export-prepare', { action: 'default' }).then((r) => {
        if (r && r.folder && els && els.folder === folder && (folder.value === '~/Music/HypnoMix Exports' || !folder.value.trim())) {
          folder.value = r.folder;
        }
      }).catch(() => {});
    }
    const name = h('input', {
      id: 'expName', type: 'text', value: initName,
      'aria-label': 'Output Name',
    });

    const progBar = h('div.exp-prog-fill', { role: 'progressbar', 'aria-valuemin': '0', 'aria-valuemax': '100', 'aria-valuenow': '0' });
    const progText = h('div.exp-prog-text', { id: 'expProgText' }, '');
    const progWrap = h('div.exp-prog', { id: 'expProg', hidden: true }, h('div.exp-prog-track', null, progBar), progText);
    const summary = h('div.exp-summary', { id: 'expSummary', hidden: true });

    const closeBtn = h('button.btn', { type: 'button', id: 'expCancelBtn', onclick: close }, 'Cancel');
    const exportBtn = h('button.btn.primary', { type: 'button', id: 'expRunBtn', onclick: runExport }, 'Export');

    const modeBadge = h('span.exp-mode', null, isLive() ? 'Engine connected' : 'Demo mode');

    const form = h('div.exp-grid', null,
      h('label', { for: 'expRenderedTrack' }, 'Rendered Track'),
      h('div.exp-field', null, renderedTrack, trackHint),

      h('label', { for: 'expStartBar' }, 'Render Start (bar)'),
      h('div.exp-field.exp-range', null,
        startBar,
        h('span.exp-sep', null, 'Length (bars)'),
        lengthBars,
        rangeHint),

      h('label', { for: 'expSampleRate' }, 'Sample Rate'),
      h('div.exp-field', null, sampleRate),

      h('label', { for: 'expBitDepth' }, 'Bit Depth'),
      h('div.exp-field', null, bitDepth),

      h('label', { for: 'expDither' }, 'Dither'),
      h('div.exp-field', null, dither),

      h('label', { for: 'expNormalize' }, 'Normalize'),
      h('div.exp-field', null, h('label.exp-chk', null, normalize, h('span', null, 'Normalize peak to 0 dBFS (Master & Stems)'))),

      h('label', { for: 'expLufsTarget' }, 'Loudness Target'),
      h('div.exp-field.exp-folder-row', null, lufsTarget, truePeak),

      h('label', { for: 'expMono' }, 'Channels & Mode'),
      h('div.exp-field', null,
        h('label.exp-chk', null, convertMono, h('span', null, 'Convert to Mono')),
        h('label.exp-chk', null, realtime, h('span', null, 'Real-Time Export'))),

      h('label', { for: 'expIncludeMaster' }, 'Stems FX & Tail'),
      h('div.exp-field', null,
        h('label.exp-chk', null, includeMasterChain, h('span', null, 'Include Return & Master FX')),
        h('span.exp-sep', null, 'Tail (s)'),
        tailSeconds),

      h('label', { for: 'expFormat' }, 'Format'),
      h('div.exp-field', null, format),

      h('label', { for: 'expFolder' }, 'Output Folder'),
      h('div.exp-field.exp-folder-row', null, folder, folderBrowse),

      h('label', { for: 'expName' }, 'Output Name'),
      h('div.exp-field', null, name),

      h('label', { for: 'expProjectFormat' }, 'Project Export'),
      h('div.exp-field.exp-folder-row', null, projectFormat, projectExportBtn),
    );

    const metaDetails = h('details.exp-meta-details', { id: 'expMetaDetails' },
      h('summary.exp-meta-summary', null, 'Release Metadata (Title, Artist, Album; full tags on FLAC/MP3)'),
      h('div.exp-meta-grid', null,
        h('label', { for: 'expMetaTitle' }, 'Title'), metaTitle,
        h('label', { for: 'expMetaArtist' }, 'Artist'), metaArtist,
        h('label', { for: 'expMetaAlbum' }, 'Album'), metaAlbum,
        h('label', { for: 'expMetaBpm' }, 'BPM'), metaBpm,
        h('label', { for: 'expMetaKey' }, 'Key'), metaKey,
        h('label', { for: 'expMetaIsrc' }, 'ISRC'), metaIsrc,
      ),
    );

    const hasInitLyrics = !!(HX.lyrics && Array.isArray(HX.lyrics.lines) && HX.lyrics.lines.length > 0);
    const exportLyricsTxt = h('input', {
      id: 'expLyricsTxt',
      type: 'checkbox',
      checked: hasInitLyrics,
      'aria-label': 'Also export lyrics as .txt',
    });
    const lyricsTimestamps = h('input', {
      id: 'expLyricsTimestamps',
      type: 'checkbox',
      'aria-label': 'Include timestamps and bar numbers in lyrics .txt',
      onchange: () => {
        if (HX.lyrics && HX.lyrics.getText && HX.lyrics.lines && HX.lyrics.lines.length) {
          lyricsText.value = HX.lyrics.getText(!!lyricsTimestamps.checked);
        }
      },
    });
    const lyricsText = h('textarea.exp-lyrics-editor', {
      id: 'expLyricsText',
      'aria-label': 'Editable lyrics for .txt export',
      placeholder: 'Scan your song or type/edit lyrics here to export as a .txt file…',
      oninput: () => {
        if (HX.lyrics && typeof HX.lyrics.setText === 'function') {
          HX.lyrics.setText(lyricsText.value);
        }
      },
    });
    lyricsText.value = (HX.lyrics && HX.lyrics.getText) ? HX.lyrics.getText(false) : '';

    const lyricsScanBtn = h('button.btn.sm', {
      type: 'button',
      id: 'expLyricsScanBtn',
      onclick: async () => {
        if (!HX.lyrics || typeof HX.lyrics.scan !== 'function') return;
        try {
          setProgress(25, 'Scanning vocal audio for lyrics…');
          await HX.lyrics.scan();
          lyricsText.value = HX.lyrics.getText(!!lyricsTimestamps.checked);
          exportLyricsTxt.checked = true;
          setProgress(100, 'Lyrics scanned — review or edit below before exporting', 'done');
        } catch (err) {
          setProgress(0, 'Lyric scan failed: ' + formatExportError(err), 'err');
        }
      },
    }, 'Scan Audio');

    const lyricsExportBtn = h('button.btn.sm', {
      type: 'button',
      id: 'expLyricsExportBtn',
      onclick: () => exportLyrics().catch(() => {}),
    }, 'Export Lyrics (.txt)');

    const lyricsEditorBtn = h('button.btn.sm', {
      type: 'button',
      id: 'expLyricsEditorBtn',
      onclick: () => {
        if (HX.lyrics && typeof HX.lyrics.open === 'function') {
          if (lyricsText.value.trim() && HX.lyrics.setText) HX.lyrics.setText(lyricsText.value);
          close();
          HX.lyrics.open();
        }
      },
    }, 'Full Editor…');

    const lyricsDetails = h('details.exp-meta-details', { id: 'expLyricsDetails', open: hasInitLyrics },
      h('summary.exp-meta-summary', null, 'Lyrics (.txt Export & Editor)'),
      h('div.exp-lyrics-box', null,
        h('div.exp-lyrics-controls', null,
          h('label.exp-chk', null, exportLyricsTxt, h('span', null, 'Export Lyrics (.txt) with audio')),
          h('label.exp-chk', null, lyricsTimestamps, h('span', null, 'Include timestamps & bars')),
          lyricsScanBtn,
          lyricsExportBtn,
          lyricsEditorBtn),
        lyricsText),
    );

    const EXPORT_PRESETS = [
      { id: 'streaming', label: 'Streaming (-14 LUFS)', tip: 'Master · 48 kHz · 24-bit WAV · -14 LUFS · -1.0 dBTP', renderedTrack: 'master', sampleRate: '48000', bitDepth: '24', dither: 'none', format: 'wav', normalize: false, lufsTarget: '-14', truePeak: '-1.0', convertMono: false, includeMasterChain: false },
      { id: 'club', label: 'Club (-9 LUFS)', tip: 'Master · 48 kHz · 24-bit WAV · -9 LUFS · -0.5 dBTP', renderedTrack: 'master', sampleRate: '48000', bitDepth: '24', dither: 'none', format: 'wav', normalize: false, lufsTarget: '-9', truePeak: '-0.5', convertMono: false, includeMasterChain: false },
      { id: 'cd', label: 'CD Master', tip: 'Master · 44.1 kHz · 16-bit WAV · Shaped dither', renderedTrack: 'master', sampleRate: '44100', bitDepth: '16', dither: 'shaped', format: 'wav', normalize: false, lufsTarget: 'off', truePeak: '-1.0', convertMono: false, includeMasterChain: false },
      { id: 'mp3', label: 'MP3 Demo', tip: 'Master · 44.1 kHz · MP3 at 320 kbps · -14 LUFS', renderedTrack: 'master', sampleRate: '44100', bitDepth: '24', dither: 'none', format: 'mp3', normalize: false, lufsTarget: '-14', truePeak: '-1.0', convertMono: false, includeMasterChain: false },
      { id: 'stems', label: 'All Stems', tip: 'All Individual Tracks · 48 kHz · 24-bit WAV · 2s tail', renderedTrack: 'all', sampleRate: '48000', bitDepth: '24', dither: 'none', format: 'wav', normalize: false, lufsTarget: 'off', truePeak: '-1.0', convertMono: false, includeMasterChain: true, tailSeconds: '2' },
    ];
    const presetBtns = EXPORT_PRESETS.map((p) => h('button.btn.sm.exp-preset-btn', {
      type: 'button',
      'data-exp-preset': p.id,
      title: p.tip,
      onclick: () => {
        if (running) return;
        renderedTrack.value = p.renderedTrack;
        sampleRate.value = p.sampleRate;
        bitDepth.value = p.bitDepth;
        dither.value = p.dither;
        format.value = p.format;
        normalize.checked = !!p.normalize;
        if (p.lufsTarget !== undefined) lufsTarget.value = p.lufsTarget;
        if (p.truePeak !== undefined) truePeak.value = p.truePeak;
        convertMono.checked = !!p.convertMono;
        includeMasterChain.checked = !!p.includeMasterChain;
        if (p.tailSeconds !== undefined) tailSeconds.value = p.tailSeconds;
        presetBtns.forEach((b) => { if (b.classList) b.classList.toggle('on', b.getAttribute && b.getAttribute('data-exp-preset') === p.id); });
        updateDerived();
        if (HX.toast) HX.toast('Export preset: ' + p.label, 1600);
      },
    }, p.label));
    const presetsRow = h('div.exp-presets', { role: 'group', 'aria-label': 'Quick Export Presets' },
      h('span.exp-presets-lbl', null, 'Quick Presets'),
      ...presetBtns);

    const readinessBar = h('div.exp-readiness', { id: 'expReadiness', style: 'display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 10px;border-radius:7px;background:var(--bg0,#0f1217);border:1px solid var(--line,#283140);font-size:11.5px;margin-bottom:8px;' });
    function refreshReadiness() {
      const trs = (HX.allTracks ? HX.allTracks() : ((HX.S && HX.S.tracks) || [])).filter((t) => t && !t.isMaster);
      const soloed = trs.filter((t) => t.solo);
      const muted = trs.filter((t) => t.mute);
      if (soloed.length > 0) {
        if (readinessBar.style) readinessBar.style.borderColor = 'var(--warn, #f5a623)';
        readinessBar.replaceChildren(
          h('span', { style: 'color:var(--warn,#f5a623);font-weight:700;' },
            'Solo active on ' + soloed.length + ' track' + (soloed.length === 1 ? '' : 's') + ' (' + soloed.slice(0, 2).map((t) => t.name).join(', ') + (soloed.length > 2 ? '…' : '') + ') — bounce will only include soloed audio'),
          h('button.btn.sm', {
            type: 'button',
            id: 'expClearSolosBtn',
            onclick: () => {
              soloed.forEach((t) => {
                if (typeof HX.edit === 'function') HX.edit({ trackId: t.id, param: 'solo' }, false, 'Clear solo before export');
                else t.solo = false;
              });
              refreshReadiness();
            },
          }, 'Clear Solos'),
        );
      } else {
        if (readinessBar.style) readinessBar.style.borderColor = 'var(--line, #283140)';
        const parts = ['No accidental solos'];
        if (muted.length > 0) parts.push(muted.length + ' muted track' + (muted.length === 1 ? '' : 's'));
        readinessBar.replaceChildren(h('span', { style: 'color:var(--tx2,#9ca7b8);' }, 'Pre-Bounce Check: ' + parts.join(' · ')));
      }
    }
    refreshReadiness();

    const dialog = h('div.export-dlg', {
      role: 'dialog',
      'aria-modal': 'true',
      'aria-label': 'Export Audio',
      tabindex: '-1',
    },
      h('h3', null, 'Export Audio', modeBadge, h('small', null, '⇧⌘R · Esc to close')),
      readinessBar,
      presetsRow,
      form,
      metaDetails,
      lyricsDetails,
      progWrap,
      summary,
      h('div.exp-actions', null, closeBtn, exportBtn),
    );

    els = {
      renderedTrack, trackHint, startBar, lengthBars, rangeHint,
      sampleRate, bitDepth, dither, normalize, lufsTarget, truePeak, convertMono, realtime, includeMasterChain, tailSeconds,
      format, projectFormat, projectExportBtn, folder, folderBrowse, name,
      metaTitle, metaArtist, metaAlbum, metaBpm, metaKey, metaIsrc,
      exportLyricsTxt, lyricsTimestamps, lyricsText, lyricsScanBtn, lyricsExportBtn, lyricsEditorBtn,
      progWrap, progBar, progText, summary, closeBtn, exportBtn, dialog,
    };

    if (overrides && typeof overrides === 'object') {
      if (overrides.renderedTrack) renderedTrack.value = overrides.renderedTrack;
      if (overrides.sampleRate) sampleRate.value = String(overrides.sampleRate);
      if (overrides.bitDepth) bitDepth.value = String(overrides.bitDepth);
      if (overrides.dither) dither.value = overrides.dither;
      if (overrides.normalize !== undefined) normalize.checked = !!overrides.normalize;
      if (overrides.convertMono !== undefined) convertMono.checked = !!overrides.convertMono;
      if (overrides.realtime !== undefined) realtime.checked = !!overrides.realtime;
      if (overrides.includeMasterChain !== undefined) includeMasterChain.checked = !!overrides.includeMasterChain;
      if (overrides.tailSeconds !== undefined) tailSeconds.value = String(overrides.tailSeconds);
      if (overrides.format) format.value = overrides.format;
      if (overrides.projectFormat) projectFormat.value = overrides.projectFormat;
      if (overrides.folder) folder.value = overrides.folder;
      if (overrides.name) name.value = overrides.name;
    }
    if ((folder.value.startsWith('~') || !folder.value.trim()) && HX.api && HX.api.inApp && typeof HX.api.post === 'function') {
      const prevVal = folder.value;
      HX.api.post('/api/daw/export-prepare', { action: 'default', folder: prevVal }).then((r) => {
        if (r && r.folder && els && els.folder === folder && folder.value === prevVal) {
          folder.value = r.folder;
          updateDerived();
        }
      }).catch(() => {});
    }

    updateDerived();
    o.replaceChildren(dialog);
    o.hidden = false;

    openedAt = Date.now();
    backdropDown = false;
    if (!o._hxBackdropBound) {
      o._hxBackdropBound = true;
      const onBackdropDown = (e) => {
        if (!e || e.target !== o) { backdropDown = false; return; }
        backdropDown = (Date.now() - openedAt) >= 350;
      };
      o.addEventListener('pointerdown', onBackdropDown);
      o.addEventListener('mousedown', onBackdropDown);
    }
    o.onclick = (e) => {
      const ok = backdropDown && e && e.target === o && !running && (Date.now() - openedAt) >= 350;
      backdropDown = false;
      if (ok) close();
    };
    o.onkeydown = (e) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        if (!running) close();
        return;
      }
      trapFocus(o, dialog, e);
    };

    if (HX.on) {
      unsubExport = HX.on('exporting', (st) => {
        if (!running || !st) return;
        const pct = Math.round((st.progress || 0) * 100);
        setProgress(Math.max(5, pct), 'Exporting… ' + pct + '%');
      });
    }

    if (running) {   /* reopened while an earlier export still runs: show it busy, not a second Export button */
      setBusy(true);
      setProgress(5, 'An export is still running…');
    }

    try { renderedTrack.focus(); } catch (e) {}
  }

  const api = {
    open,
    close,
    isOpen: () => { const o = HX.$('#exportOverlay'); return !!(o && !o.hidden); },
    getOptions: readOptions,
    buildPayload,
    run: runExport,
    exportProject,
    exportLyrics,
  };

  HX.exportDialog = api;

  /* Wire top-bar Export… button if present */
  const btn = HX.$('#btnExport');
  if (btn) btn.addEventListener('click', () => api.open());
})();
