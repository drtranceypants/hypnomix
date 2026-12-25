/* HypnoMix Studio · 1-Click In-Timeline AI Stem Separation.
   Splits an audio clip into color-coded stem audio tracks aligned to clip.start
   in a single reversible undo step via HX.commit. Works both live through
   POST /api/daw/separate-stems + polling GET /api/daw/separate-stems/status
   and offline in Demo mode. */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});

  const STEM_MODES = {
    '4stem': {
      id: '4stem',
      stage: 1,
      label: '4-Stem: Drums/Bass/Vocals/Other',
      shortLabel: '4-Stem Split',
      description: 'Split a full mix into Drums, Bass, Vocals, and Other.',
      roles: [
        { role: 'drums', label: 'Drums', color: '#e05a54' },
        { role: 'bass', label: 'Bass', color: '#56a6cf' },
        { role: 'vocals', label: 'Vocals', color: '#cf72b2' },
        { role: 'other', label: 'Other', color: '#56b986' },
      ],
    },
    '6stem': {
      id: '6stem',
      stage: 1,
      label: '6-Stem: +Guitar/Piano',
      shortLabel: '6-Stem Split',
      description: 'Split a full mix into Drums, Bass, Vocals, Guitar, Piano, and Other.',
      roles: [
        { role: 'drums', label: 'Drums', color: '#e05a54' },
        { role: 'bass', label: 'Bass', color: '#56a6cf' },
        { role: 'vocals', label: 'Vocals', color: '#cf72b2' },
        { role: 'guitar', label: 'Guitar', color: '#de9b52' },
        { role: 'piano', label: 'Piano', color: '#8578de' },
        { role: 'other', label: 'Other', color: '#56b986' },
      ],
    },
    vocals: {
      id: 'vocals',
      stage: 1,
      label: 'Vocals / Instrumental',
      shortLabel: 'Vocals & Instrumental',
      description: 'Isolate vocals cleanly from the backing instrumental.',
      roles: [
        { role: 'vocals', label: 'Vocals', color: '#cf72b2' },
        { role: 'instrumental', label: 'Instrumental', color: '#4fb3a9' },
      ],
    },
    drum_explode: {
      id: 'drum_explode',
      stage: 2,
      cascadeFrom: '4stem',
      stage1Role: 'drums',
      label: 'Explode Drums (Kick / Snare / Toms / Hi-Hat / Crash / Ride)',
      shortLabel: 'Explode Drums',
      description: 'Break drums into individual kit tracks (Kick, Snare, Toms, Hi-Hat, Crash, Ride).',
      roles: [
        { role: 'kick', label: 'Kick', color: '#d94841' },
        { role: 'snare', label: 'Snare', color: '#ea7a47' },
        { role: 'toms', label: 'Toms', color: '#d99f41' },
        { role: 'hihat', label: 'Hi-Hat', color: '#e8c547' },
        { role: 'crash', label: 'Crash', color: '#f0a360' },
        { role: 'ride', label: 'Ride', color: '#c9884f' },
      ],
    },
    vocal_split: {
      id: 'vocal_split',
      stage: 2,
      cascadeFrom: 'vocals',
      stage1Role: 'vocals',
      label: 'Split Vocals (Lead Vocal / Backing Vocals)',
      shortLabel: 'Lead & Backing Vocals',
      description: 'Separate the main lead vocal from harmonies and backing vocals.',
      roles: [
        { role: 'lead_vocal', label: 'Lead Vocal', color: '#cf72b2' },
        { role: 'backing_vocals', label: 'Backing Vocals', color: '#a678de' },
      ],
    },
    de_reverb: {
      id: 'de_reverb',
      stage: 2,
      cascadeFrom: 'vocals',
      stage1Role: 'vocals',
      label: 'Remove Room Reverb (Dry Vocal / Room)',
      shortLabel: 'Remove Room Reverb',
      description: 'Tighten a wet vocal or recording into a Dry Vocal track and a separate Room track.',
      roles: [
        { role: 'dry_vocal', label: 'Dry Vocal', color: '#cf72b2' },
        { role: 'room', label: 'Room', color: '#6b8fa8' },
      ],
    },
  };

  const ROLE_COLORS = {
    drums: '#e05a54',
    bass: '#56a6cf',
    vocals: '#cf72b2',
    guitar: '#de9b52',
    piano: '#8578de',
    other: '#56b986',
    instrumental: '#4fb3a9',
    kick: '#d94841',
    snare: '#ea7a47',
    toms: '#d99f41',
    hihat: '#e8c547',
    crash: '#f0a360',
    ride: '#c9884f',
    lead_vocal: '#cf72b2',
    backing_vocals: '#a678de',
    dry_vocal: '#cf72b2',
    room: '#6b8fa8',
  };

  const ROLE_LABELS = {
    drums: 'Drums',
    bass: 'Bass',
    vocals: 'Vocals',
    guitar: 'Guitar',
    piano: 'Piano',
    other: 'Other',
    instrumental: 'Instrumental',
    kick: 'Kick',
    snare: 'Snare',
    toms: 'Toms',
    hihat: 'Hi-Hat',
    crash: 'Crash',
    ride: 'Ride',
    lead_vocal: 'Lead Vocal',
    backing_vocals: 'Backing Vocals',
    dry_vocal: 'Dry Vocal',
    room: 'Room',
  };

  let seq = 0;

  function getS() {
    return HX.S || null;
  }

  function fileBaseName(p) {
    if (!p) return '';
    const parts = String(p).split(/[\\/]/);
    return parts[parts.length - 1] || '';
  }

  function hashSeed(str) {
    let h = 2166136261;
    const s = String(str || 'stem');
    for (let i = 0; i < s.length; i++) {
      h ^= s.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    return h >>> 0;
  }

  function demoPeaksForRole(lenBeats, role, seedStr) {
    const res = Number(HX.PEAK_RES) || 48;
    const n = Math.max(16, Math.min(24000, Math.ceil(Math.max(0.5, lenBeats) * res)));
    const out = new Float32Array(n);
    let st = hashSeed(seedStr + ':' + role) || 1;
    const rnd = function () {
      st = (Math.imul(st, 1664525) + 1013904223) >>> 0;
      return st / 4294967296;
    };
    for (let i = 0; i < n; i++) {
      const beat = i / res;
      const frac = beat - Math.floor(beat);
      let v = 0.08 + rnd() * 0.06;
      if (role === 'drums' || role === 'kick' || role === 'snare' || role === 'toms') {
        const hit = frac < 0.08 ? 0.92 : (Math.abs(frac - 0.5) < 0.06 ? 0.64 : 0.0);
        v = Math.max(v, hit * Math.exp(-(frac % 0.5) * 8) + rnd() * 0.08);
      } else if (role === 'hihat' || role === 'crash' || role === 'ride') {
        const tick = (frac * 4) - Math.floor(frac * 4);
        v = 0.14 + 0.52 * Math.exp(-tick * 9) + rnd() * 0.1;
      } else if (role === 'bass') {
        v = 0.36 + 0.34 * Math.abs(Math.sin(beat * 0.85)) + rnd() * 0.08;
      } else if (role === 'vocals' || role === 'lead_vocal' || role === 'backing_vocals' || role === 'dry_vocal') {
        const phrase = Math.sin(beat * 0.45) > -0.25 ? 1 : 0.15;
        v = phrase * (0.28 + 0.48 * Math.abs(Math.sin(beat * 2.1 + rnd() * 0.4)));
      } else if (role === 'room') {
        v = 0.12 + 0.24 * Math.abs(Math.sin(beat * 0.7)) + rnd() * 0.06;
      } else if (role === 'guitar' || role === 'piano') {
        const strum = Math.exp(-frac * 3.2);
        v = 0.18 + 0.52 * strum * (0.7 + rnd() * 0.3);
      } else {
        v = 0.22 + 0.38 * Math.abs(Math.sin(beat * 1.2 + 0.6)) + rnd() * 0.12;
      }
      out[i] = Math.max(0.01, Math.min(0.98, v));
    }
    return out;
  }

  function beatsToSamples(beats) {
    if (typeof HX.beatsToSamples === 'function') {
      return HX.beatsToSamples(beats);
    }
    const S = getS();
    const sr = (S && S.session && Number(S.session.sampleRate)) || 48000;
    const bpm = (S && S.session && Number(S.session.tempo || S.session.bpm)) || 120;
    return Math.max(0, Math.round((Number(beats) || 0) * (sr * 60) / bpm));
  }

  function currentSessionDir() {
    const S = getS();
    const sess = S && S.session;
    const raw = (sess && (sess.dir || sess.folder || sess.path)) || HX.engineSessionPath || '';
    return raw ? String(raw).trim() : '';
  }

  function sleep(ms) {
    return new Promise(function (resolve) {
      setTimeout(resolve, Math.max(1, Number(ms) || 1));
    });
  }

  function buildStemTrackSpec(srcTrack, clip, stemInfo, isLive) {
    const idx = ++seq;
    const role = String((stemInfo && stemInfo.role) || 'other').toLowerCase();
    const roleLabel = (stemInfo && stemInfo.label) || ROLE_LABELS[role] || (role.charAt(0).toUpperCase() + role.slice(1));
    const color = (stemInfo && stemInfo.color) || ROLE_COLORS[role] || '#56b986';
    const baseName = (clip && clip.name) || (srcTrack && srcTrack.name) || 'Audio';
    const trackName = (stemInfo && stemInfo.name) || (baseName + ' · ' + roleLabel);
    const start = Number(clip && clip.start) || 0;
    const len = Math.max(0.5, Number(clip && clip.len) || 4);
    const stemPath = (stemInfo && stemInfo.path) ? String(stemInfo.path) : '';

    const trackId = 'stem-track-' + role + '-' + idx;
    const clipId = 'stem-clip-' + role + '-' + idx;

    const stemClip = {
      id: clipId,
      name: baseName + ' (' + roleLabel + ')',
      kind: 'audio',
      start: start,
      len: len,
      color: color,
      fadeIn: 0,
      fadeOut: 0,
      gainDb: 0,
      muted: false,
      real: false,
      seed: hashSeed(clipId),
      peaks: demoPeaksForRole(len, role, clipId),
      pres: Number(HX.PEAK_RES) || 48,
      source: stemPath ? fileBaseName(stemPath) : (roleLabel + ' (Demo Stem)'),
      path: stemPath || undefined,
      stemRole: role,
      sourceTrackId: srcTrack ? srcTrack.id : null,
      sourceClipId: clip ? clip.id : null,
      sourceClipName: baseName,
    };

    return {
      id: trackId,
      name: trackName,
      color: color,
      kind: 'audio',
      isBus: false,
      real: false,
      stemRole: role,
      stemPath: stemPath || null,
      stemMode: (stemInfo && stemInfo.mode) || null,
      groupParentId: srcTrack ? srcTrack.id : null,
      stemGroup: baseName,
      nonDestructiveParent: true,
      isLiveStem: !!isLive,
      clips: [stemClip],
      devices: [],
      sends: [],
      faderDb: 0,
      pan: 0,
      mute: false,
      solo: false,
      arm: false,
      height: 64,
      meter: { l: -100, r: -100, pk: -100, pkT: 0, clip: false },
    };
  }

  function selectStemTracks(tracks) {
    const S = getS();
    const list = Array.isArray(tracks) ? tracks.filter(Boolean) : [];
    if (!list.length) return;
    const resolved = list.map(function (tr) {
      return (typeof HX.track === 'function' && tr && tr.id && HX.track(tr.id)) || tr;
    });
    const first = resolved[0];
    const firstClip = first && first.clips && first.clips[0];
    if (typeof HX.select === 'function') {
      HX.select(first.id, firstClip ? firstClip.id : null);
    }
    if (S && S.ui) {
      S.ui.trackId = first.id;
      S.ui.trackSel = resolved.map(function (tr) { return tr.id; });
      S.ui.selAnchor = first.id;
      const clipIds = resolved.map(function (tr) {
        return tr && tr.clips && tr.clips[0] ? tr.clips[0].id : null;
      }).filter(Boolean);
      S.ui.clipId = clipIds[0] || null;
      S.ui.clipSel = clipIds;
    }
    if (typeof HX.emit === 'function') HX.emit('select');
  }

  function mcpHasTool(toolName) {
    if (!HX.mcp) return false;
    if (Array.isArray(HX.mcp.tools) && HX.mcp.tools.length) {
      return HX.mcp.tools.indexOf(toolName) >= 0;
    }
    return false;
  }

  /* true when the engine takes this call: its list names the tool, or it gave no list to check */
  function mcpAccepts(toolName) {
    return !!HX.mcp && (!Array.isArray(HX.mcp.tools) || !HX.mcp.tools.length || mcpHasTool(toolName));
  }

  function findTrack(id) {
    const S = getS();
    const tracks = (S && S.session && S.session.tracks) || [];
    return tracks.find(function (t) { return t && t.id === id; }) || null;
  }

  function setEngineMute(id, value) {
    return HX.mcp.call('track_set_mute', { id: id, value: !!value });
  }

  async function reloadTracks() {
    if (typeof HX.reloadKeepingHistory !== 'function') return;
    try { await HX.reloadKeepingHistory(); } catch (_) {}
  }

  /* Reading the session again makes new track objects from what the engine knows. What only this page knows
     (which stem a track is, and which track it came from) is put back on them. */
  function retagStemTracks(list, srcTrackId) {
    list.forEach(function (tr) {
      const live = tr && tr.id ? findTrack(tr.id) : null;
      if (!live || live === tr) return;
      ['stemRole', 'stemPath', 'stemMode', 'groupParentId', 'stemGroup', 'nonDestructiveParent', 'isLiveStem'].forEach(function (k) {
        live[k] = tr[k];
      });
    });
    const src = srcTrackId ? findTrack(srcTrackId) : null;
    if (src) src.stemStackOpen = true;
  }

  function pickImportTool() {
    if (mcpHasTool('session_import_audio')) return 'session_import_audio';
    if (mcpHasTool('import_audio')) return 'import_audio';
    if (mcpHasTool('region_import')) return 'region_import';
    return 'session_import_audio';
  }

  function extractCreatedTrackId(res) {
    if (!res || typeof res !== 'object') return null;
    const made = (res.created && res.created.routes && res.created.routes[0]) ||
      (res.created && res.created.route) ||
      res.route || res.track || null;
    const id = res.id || res.trackId || res.track_id ||
      res.routeId || res.route_id ||
      (Array.isArray(res.ids) && res.ids[0]) ||
      (made && (made.id || made.routeId || made.route_id)) || null;
    return id != null ? String(id) : null;
  }

  HX.opHandlers = HX.opHandlers || {};
  HX.opHandlers.separateStemsTracks = {
    storeOwned: true,
    get: function (op) {
      return op.before;
    },
    apply: function (op, v) {
      const S = getS();
      if (!S || !S.session || !Array.isArray(S.session.tracks)) return;
      const tracks = S.session.tracks;
      if (Array.isArray(v) && v.length) {
        let insertAt = tracks.length;
        let srcTrack = null;
        if (op.srcTrackId) {
          const srcIdx = tracks.findIndex(function (t) { return t && t.id === op.srcTrackId; });
          if (srcIdx >= 0) {
            insertAt = srcIdx + 1;
            srcTrack = tracks[srcIdx];
          }
        }
        /* Non-destructive workflow: keep the original human track intact and muted above its stem stack */
        if (srcTrack && op.preserveParent !== false) {
          if (op.prevSrcMute === undefined) op.prevSrcMute = !!srcTrack.mute;
          srcTrack.mute = true;
          srcTrack.stemStackOpen = true;
        }
        const toInsert = v.filter(function (tr) {
          return tr && !tr.engineGone && tracks.indexOf(tr) < 0 && !tracks.some(function (ex) { return ex && ex.id === tr.id; });
        });
        if (toInsert.length) {
          tracks.splice.apply(tracks, [insertAt, 0].concat(toInsert));
        }
        selectStemTracks(v);
      } else if (Array.isArray(op.after) && op.after.length) {
        const dropIds = new Set(op.after.map(function (tr) { return tr && tr.id; }).filter(Boolean));
        for (let i = tracks.length - 1; i >= 0; i--) {
          const t = tracks[i];
          if (op.after.indexOf(t) >= 0 || (t && dropIds.has(t.id))) {
            tracks.splice(i, 1);
          }
        }
        if (op.srcTrackId && op.prevSrcMute !== undefined) {
          const srcTrack = tracks.find(function (t) { return t && t.id === op.srcTrackId; });
          if (srcTrack) srcTrack.mute = !!op.prevSrcMute;
        }
        if (op.srcTrackId && typeof HX.select === 'function') {
          HX.select(op.srcTrackId, op.srcClipId || null);
        }
      }
      if (HX.arrange) HX.arrange.dirty = true;
      if (typeof HX.emit === 'function') HX.emit('session-light');
    },
    send: async function (op, v) {
      if (!HX.mcp || !HX.mcp.connected || typeof HX.mcp.call !== 'function') {
        if (typeof HX.log === 'function') {
          const list = Array.isArray(v) ? v : (Array.isArray(op.after) ? op.after : []);
          HX.log('mock', (v ? 'separate_stems_add ' : 'separate_stems_remove ') + JSON.stringify({
            mode: op.mode || '4stem',
            tracks: list.map(function (tr) { return { id: tr.id, name: tr.name, role: tr.stemRole }; }),
          }));
        }
        return;
      }

      const startBeat = Number(op.startBeat) || 0;
      const posSamples = beatsToSamples(startBeat);

      if (Array.isArray(v) && v.length) {
        /* The original is muted in the engine first: the stems never play on top of it, and reading the session
           again keeps it muted. A track that was muted already is left alone, now and on Undo. */
        const wantMute = !!op.srcTrackId && op.preserveParent !== false && op.prevSrcMute === false;
        op.srcMuteSent = false;
        if (wantMute && mcpAccepts('track_set_mute')) {
          await setEngineMute(op.srcTrackId, true);
          op.srcMuteSent = true;
        } else if (wantMute) {
          const src = findTrack(op.srcTrackId);
          if (src) src.mute = false;
          if (typeof HX.toast === 'function') HX.toast('The original track could not be muted by this engine: mute it to hear only the stems', 6000);
        }
        const createdIds = [];
        try {
          await addStemTracks(v, posSamples, startBeat, createdIds);
        } catch (e) {
          /* half a split is no split: take back what was added and let the original play again */
          for (let i = createdIds.length - 1; i >= 0; i--) {
            try { await HX.mcp.call('track_remove', { track_id: createdIds[i], confirm: true }); } catch (_) {}
          }
          if (op.srcMuteSent) {
            try { await setEngineMute(op.srcTrackId, false); op.srcMuteSent = false; } catch (_) {}
          }
          await reloadTracks();
          throw e;
        }
        await reloadTracks();
        retagStemTracks(v, op.srcTrackId);
        selectStemTracks(v);
      } else if (Array.isArray(op.after) && op.after.length) {
        if (!mcpAccepts('track_remove')) throw new Error('this engine cannot remove the stem tracks');
        const unmuted = !!op.srcMuteSent;
        if (unmuted) await setEngineMute(op.srcTrackId, false);
        try {
          for (let i = op.after.length - 1; i >= 0; i--) {
            const tr = op.after[i];
            if (tr && tr.id && !tr.engineGone) {
              await HX.mcp.call('track_remove', { track_id: tr.id, confirm: true });
              tr.engineGone = true;
            }
          }
        } catch (e) {
          /* some stems are still there, so this is not undone: the original stays muted under them */
          if (unmuted) {
            try { await setEngineMute(op.srcTrackId, true); } catch (_) {}
          }
          await reloadTracks();
          throw e;
        }
        op.after.forEach(function (tr) { if (tr) tr.engineGone = false; });   /* a Redo adds them all again */
        await reloadTracks();
      }
    },
  };

  /* Make one engine track per stem and put its file on it. Each new track's id goes into createdIds at once,
     so a failure part-way knows what to take back. */
  async function addStemTracks(v, posSamples, startBeat, createdIds) {
    const importTool = pickImportTool();
    for (let i = 0; i < v.length; i++) {
      const tr = v[i];
      const prevId = tr.id;
      const addRes = await HX.mcp.call('tracks_add', {
        type: 'audio',
        count: 1,
        name: tr.name,
      });
      const createdId = extractCreatedTrackId(addRes);
      if (createdId) {
        createdIds.push(createdId);
        tr.id = createdId;
        tr.real = true;
        const S = getS();
        if (S && S.ui) {
          if (S.ui.trackId === prevId) S.ui.trackId = createdId;
          if (Array.isArray(S.ui.trackSel)) {
            S.ui.trackSel = S.ui.trackSel.map(function (id) { return id === prevId ? createdId : id; });
          }
        }
      }
      if (createdId && mcpHasTool('track_rename')) {
        try { await HX.mcp.call('track_rename', { id: createdId, newName: tr.name }); } catch (_) {}
      }
      if (createdId && tr.color && mcpHasTool('track_set_color')) {
        try { await HX.mcp.call('track_set_color', { track_id: createdId, color: tr.color }); } catch (_) {}
      }
      if (tr.stemPath) {
        const M = HX.mcp;
        if (importTool === 'session_import_audio') {
          const args = createdId
            ? { paths: [tr.stemPath], mode: 'to_track', track_id: createdId, position_samples: posSamples }
            : { paths: [tr.stemPath], mode: 'new_tracks', position_samples: posSamples };
          M._importing = (M._importing || 0) + 1;
          try {
            await M.call('session_import_audio', args, { timeoutMs: 600000 });
          } finally {
            M._importing = Math.max(0, (M._importing || 1) - 1);
          }
        } else {
          await M.call(importTool, {
            path: tr.stemPath,
            track_id: tr.id,
            position_samples: posSamples,
            start_beats: startBeat,
          });
        }
      }
    }
  }

  /* clips being separated right now (source file + mode): a second request for the same one would start a
     second long job and add every stem track twice */
  const liveJobsInFlight = new Set();
  const MAX_POLL_ERRORS = 5;

  function sessionKey() {
    const S = getS();
    const sess = S && S.session;
    return currentSessionDir() + '|' + ((sess && sess.name) || '');
  }

  function isPendingJob(j) {
    return !!j && (j.status === 'queued' || j.status === 'running');
  }

  /* The app can report "done" a moment before it attaches the list of stem files: ask again, briefly. */
  function isDoneWithoutStems(j) {
    return !!j && j.status === 'done' && !j.error && !(Array.isArray(j.stems) && j.stems.length);
  }

  function stemFail(msg, ms) {
    if (typeof HX.toast === 'function') HX.toast(msg, ms || 5500);
    if (typeof HX.log === 'function') HX.log('err', 'separate_stems · ' + msg);
    return null;
  }

  async function runLiveSeparation(track, clip, mode, opts) {
    const clipPath = String(clip.path || clip.sourcePath || clip.source || '').trim();
    const flightKey = clipPath + '|' + mode;
    if (liveJobsInFlight.has(flightKey)) {
      if (typeof HX.toast === 'function') {
        HX.toast('This clip is already being separated — the stem tracks appear when it finishes', 3600);
      }
      return null;
    }
    liveJobsInFlight.add(flightKey);
    try {
      return await runLiveSeparationJob(track, clip, mode, opts, clipPath);
    } finally {
      liveJobsInFlight.delete(flightKey);
    }
  }

  async function runLiveSeparationJob(track, clip, mode, opts, clipPath) {
    const modeSpec = STEM_MODES[mode];
    const sdir = currentSessionDir();
    const startedInSession = sessionKey();
    const pollIntervalMs = (opts && Number(opts.pollIntervalMs) > 0) ? Number(opts.pollIntervalMs) : 500;
    const maxPolls = (opts && Number(opts.maxPolls) > 0) ? Number(opts.maxPolls) : 720;

    if (typeof HX.toast === 'function') {
      HX.toast('Separating stems (' + modeSpec.label + ')…', 4000);
    }

    const payload = {
      path: clipPath,
      mode: mode,
      clip_name: clip.name || (track && track.name) || 'Audio',
    };
    if (sdir) payload.session_dir = sdir;
    if (opts && opts.skipStage1) payload.skip_stage1 = true;
    if (opts && opts.includeCompanionStems) payload.include_companion_stems = true;
    /* the app skips the first split for a clip whose role says it is that part already: not when the person said no */
    const stemRole = inferClipRole(track, clip);
    if (stemRole && !(opts && opts.skipStage1 === false)) payload.clip_role = stemRole;

    let job;
    try {
      job = await HX.api.post('/api/daw/separate-stems', payload);
    } catch (e) {
      return stemFail((e && e.message) ? e.message : 'Stem separation request failed');
    }

    const jobId = job && job.job_id;
    const statusUrl = '/api/daw/separate-stems/status?job_id=' + encodeURIComponent(String(jobId || ''));
    let polls = 0;
    let pollErrors = 0;
    let emptyDonePolls = 0;
    let lastPct = -1;
    while (jobId && polls < maxPolls && (isPendingJob(job) || (isDoneWithoutStems(job) && emptyDonePolls < 4))) {
      if (isDoneWithoutStems(job)) emptyDonePolls++;
      polls++;
      /* after a failed check, wait a little longer each time (up to 4 seconds) before asking again */
      await sleep(pollErrors ? Math.min(4000, pollIntervalMs * Math.pow(2, pollErrors)) : pollIntervalMs);
      let next = null;
      let pollErr = null;
      try {
        next = await HX.api.get(statusUrl);
      } catch (e) {
        pollErr = e || new Error('Failed to poll stem separation status');
      }
      if (pollErr || !next || typeof next !== 'object') {
        /* One missed status check (a network blip, the computer waking from sleep, a slow reply) must not
           throw away a separation that is still running and can take minutes: keep asking a few more times. */
        const code = pollErr && pollErr.status;
        if (code === 404 || code === 400) {
          return stemFail('Stem separation was interrupted (the app no longer has this job). Run Separate Stems again.');
        }
        pollErrors++;
        if (pollErrors >= MAX_POLL_ERRORS) {
          return stemFail((pollErr && pollErr.message) ? pollErr.message : 'Failed to poll stem separation status');
        }
        if (typeof HX.log === 'function') {
          HX.log('warn', 'separate_stems · status check failed (' + pollErrors + ' of ' + MAX_POLL_ERRORS + '), trying again');
        }
        continue;
      }
      pollErrors = 0;
      job = next;
      if (isPendingJob(job) && typeof HX.toast === 'function') {
        const pct = Math.max(0, Math.min(100, Math.round((Number(job.progress) || 0) * 100)));
        if (pct !== lastPct) {
          lastPct = pct;
          HX.toast('Separating stems (' + modeSpec.label + ') · ' + pct + '%', 2500);
        }
      }
    }

    if (!job || typeof job !== 'object' || job.status === 'error' || (job.error && job.status !== 'done')) {
      return stemFail((job && job.error) || 'Stem separation failed', 6000);
    }

    if (job.status !== 'done') {
      return stemFail(isPendingJob(job)
        ? 'Stem separation timed out before finishing'
        : 'Stem separation stopped without finishing. Run Separate Stems again.');
    }

    /* keep only stems that name a real file: a stem with no file would add an empty track */
    const returnedStems = (Array.isArray(job.stems) ? job.stems : [])
      .map(function (st) { return typeof st === 'string' ? { path: st } : st; })
      .filter(function (st) { return !!st && typeof st === 'object' && String(st.path || '').trim() !== ''; });
    if (!returnedStems.length) {
      if (typeof HX.toast === 'function') HX.toast('Stem separation produced no audio files', 4500);
      return null;
    }

    /* A long job can finish after another song was opened: never add this song's stems to that one. */
    if (sessionKey() !== startedInSession) {
      return stemFail('Stems are ready, but a different song is open now. Reopen the first song and run Separate Stems again.', 6500);
    }

    const trackSpecs = returnedStems.map(function (st) {
      return buildStemTrackSpec(track, clip, Object.assign({}, st, { mode: mode }), true);
    });
    const baseName = clip.name || (track && track.name) || 'clip';
    const commitLabel = 'Separate Stems (' + modeSpec.label + '): ' + baseName;
    const op = {
      trackId: track ? track.id : '',
      param: 'separateStemsTracks',
      key: mode + ':' + (clip.id || baseName),
      mode: mode,
      srcTrackId: track ? track.id : null,
      srcClipId: clip.id || null,
      startBeat: Number(clip.start) || 0,
      before: null,
      after: trackSpecs,
    };

    if (typeof HX.commit === 'function') {
      await HX.commit(commitLabel, [op]);
      if (op.failed) return null;   /* the engine refused and everything was put back: HX.commit has said so */
    } else {
      HX.opHandlers.separateStemsTracks.apply(op, trackSpecs);
      await HX.opHandlers.separateStemsTracks.send(op, trackSpecs);
    }

    if (typeof HX.toast === 'function') {
      HX.toast('Separated ' + baseName + ' into ' + trackSpecs.length + ' stem tracks', 4000);
    }
    if (HX.timeTravel && typeof HX.timeTravel.autoSnapshot === 'function') {
      HX.timeTravel.autoSnapshot('stem_separate', 'Separated ' + baseName + ' (' + modeSpec.shortLabel + ')', {
        mode: mode,
        stemCount: trackSpecs.length,
      });
    }
    return trackSpecs;
  }

  async function runDemoSeparation(track, clip, mode) {
    const modeSpec = STEM_MODES[mode];
    const baseName = clip.name || (track && track.name) || 'clip';
    const trackSpecs = modeSpec.roles.map(function (roleSpec) {
      return buildStemTrackSpec(track, clip, {
        role: roleSpec.role,
        label: roleSpec.label,
        name: baseName + ' · ' + roleSpec.label,
        color: roleSpec.color,
        mode: mode,
      }, false);
    });
    const commitLabel = 'Separate Stems (' + modeSpec.label + '): ' + baseName;
    const op = {
      trackId: track ? track.id : '',
      param: 'separateStemsTracks',
      key: mode + ':' + (clip.id || baseName),
      mode: mode,
      srcTrackId: track ? track.id : null,
      srcClipId: clip.id || null,
      startBeat: Number(clip.start) || 0,
      before: null,
      after: trackSpecs,
    };

    if (typeof HX.commit === 'function') {
      await HX.commit(commitLabel, [op]);
    } else {
      HX.opHandlers.separateStemsTracks.apply(op, trackSpecs);
    }

    if (typeof HX.toast === 'function') {
      HX.toast('Separated ' + baseName + ' into ' + trackSpecs.length + ' stem tracks (' + modeSpec.label + ')', 3600);
    }
    if (HX.timeTravel && typeof HX.timeTravel.autoSnapshot === 'function') {
      HX.timeTravel.autoSnapshot('stem_separate', 'Separated ' + baseName + ' (' + modeSpec.shortLabel + ')', {
        mode: mode,
        stemCount: trackSpecs.length,
      });
    }
    return trackSpecs;
  }

  /* The stem role an earlier split gave this clip or track, or ''. Never a guess from its name: "Lead Guitar" is
     not a vocal, and a wrong guess would skip the split that isolates the part. */
  function inferClipRole(track, clip) {
    return String((clip && clip.stemRole) || (track && track.stemRole) || '').trim().toLowerCase();
  }

  async function separateClip(track, clip, mode, opts) {
    if (!clip || clip.kind !== 'audio') return null;
    const chosenMode = STEM_MODES[mode] ? mode : '4stem';
    const clipPath = (clip.path || clip.sourcePath || clip.source) ? String(clip.path || clip.sourcePath || clip.source).trim() : '';
    const canLive = !!(
      HX.api &&
      HX.api.inApp &&
      typeof HX.api.post === 'function' &&
      typeof HX.api.get === 'function' &&
      clipPath
    );
    if (canLive) {
      return runLiveSeparation(track, clip, chosenMode, opts);
    }
    return runDemoSeparation(track, clip, chosenMode);
  }

  function deepMenuItems(track, clip) {
    if (!clip || clip.kind !== 'audio') return [];
    const role = inferClipRole(track, clip);
    return [
      {
        label: 'Explode Drums (Kick, Snare, Toms, Hi-Hat, Crash, Ride)',
        mode: 'drum_explode',
        stage: 2,
        run: function () { return separateClip(track, clip, 'drum_explode', { skipStage1: role === 'drums' }); },
      },
      {
        label: 'Split Vocals (Lead Vocal & Backing Vocals)',
        mode: 'vocal_split',
        stage: 2,
        run: function () { return separateClip(track, clip, 'vocal_split', { skipStage1: role === 'vocals' }); },
      },
      {
        label: 'Remove Room Reverb (Dry Vocal & Room)',
        mode: 'de_reverb',
        stage: 2,
        run: function () { return separateClip(track, clip, 'de_reverb', { skipStage1: role === 'vocals' }); },
      },
    ];
  }

  function menuItems(track, clip, opts) {
    if (!clip || clip.kind !== 'audio') return [];
    const base = [
      { label: 'Separate Stems (4-Stem: Drums/Bass/Vocals/Other)', run: function () { return separateClip(track, clip, '4stem'); } },
      { label: 'Separate Stems (6-Stem: +Guitar/Piano)', run: function () { return separateClip(track, clip, '6stem'); } },
      { label: 'Separate Stems (Vocals / Instrumental)', run: function () { return separateClip(track, clip, 'vocals'); } },
    ];
    if (opts && opts.includeDeep) {
      return base.concat([{ sep: true }], deepMenuItems(track, clip));
    }
    return base;
  }

  function clipContextActions(track, clip) {
    if (!clip || clip.kind !== 'audio') return [];
    return menuItems(track, clip, { includeDeep: true }).concat([
      { sep: true },
      {
        label: 'Stem Separation Options…',
        run: function () { return openModeSelector(track, clip); },
      },
    ]);
  }

  let pickerEl = null;

  function closeModeSelector() {
    if (pickerEl && pickerEl.parentNode) {
      pickerEl.parentNode.removeChild(pickerEl);
    }
    pickerEl = null;
  }

  function renderModeSelector(containerEl, opts) {
    if (!containerEl || typeof document === 'undefined') return null;
    const o = opts || {};
    const selectedMode = STEM_MODES[o.initialMode] ? o.initialMode : '4stem';
    const track = o.track || null;
    const clip = o.clip || null;
    const onSelect = typeof o.onSelect === 'function' ? o.onSelect : null;

    /* Deep Split first takes the drums or the vocals out of the clip. A clip that is already only that part can
       go straight to the second step: known from an earlier split, or ticked here by the person. */
    const role = inferClipRole(track, clip);
    let soloTouched = false;
    const soloBox = document.createElement('input');
    soloBox.type = 'checkbox';
    soloBox.checked = role === 'drums' || role === 'vocals';
    soloBox.setAttribute('data-action', 'stem-skip-first');
    soloBox.addEventListener('change', function () { soloTouched = true; });

    const wrap = document.createElement('div');
    wrap.className = 'hx-stem-selector';
    wrap.setAttribute('role', 'region');
    wrap.setAttribute('aria-label', 'Stem Separation Mode');

    const title = document.createElement('div');
    title.className = 'hx-stem-sel-title';
    title.textContent = 'Separate Stems (Original Track Kept Muted & Safe)';
    wrap.appendChild(title);

    const list = document.createElement('div');
    list.className = 'hx-stem-sel-list';
    Object.keys(STEM_MODES).forEach(function (modeId) {
      const spec = STEM_MODES[modeId];
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'hx-stem-sel-item' + (modeId === selectedMode ? ' active' : '');
      btn.setAttribute('data-mode', modeId);
      btn.setAttribute('aria-pressed', String(modeId === selectedMode));

      const nameEl = document.createElement('strong');
      nameEl.textContent = spec.shortLabel || spec.label;
      btn.appendChild(nameEl);

      const badge = document.createElement('span');
      badge.className = 'hx-stem-sel-stage';
      badge.textContent = spec.stage === 2 ? 'Deep Split' : 'Quick Split';
      btn.appendChild(badge);

      const desc = document.createElement('small');
      desc.textContent = spec.description || spec.label;
      btn.appendChild(desc);

      btn.addEventListener('click', function () {
        const skip1 = !!spec.stage1Role && (soloTouched ? !!soloBox.checked : role === spec.stage1Role);
        if (onSelect) {
          onSelect(modeId, spec, skip1);
        } else if (track && clip) {
          separateClip(track, clip, modeId, { skipStage1: skip1 });
        }
      });
      list.appendChild(btn);
    });
    wrap.appendChild(list);

    const soloRow = document.createElement('label');
    soloRow.className = 'hx-stem-sel-solo';
    const soloText = document.createElement('span');
    soloText.textContent = 'This clip is already only drums or only vocals (makes a Deep Split faster)';
    soloRow.appendChild(soloBox);
    soloRow.appendChild(soloText);
    wrap.appendChild(soloRow);

    containerEl.innerHTML = '';
    containerEl.appendChild(wrap);
    return wrap;
  }

  function openModeSelector(track, clip, opts) {
    if (typeof document === 'undefined' || !document.body) return null;
    closeModeSelector();
    const modal = document.createElement('div');
    modal.id = 'hxStemModePicker';
    modal.className = 'hx-stem-picker-popover';
    modal.setAttribute('role', 'dialog');
    modal.setAttribute('aria-label', 'Choose Stem Separation Mode');

    const head = document.createElement('div');
    head.className = 'hx-stem-picker-head';
    const heading = document.createElement('strong');
    heading.textContent = 'Separate Stems: ' + ((clip && clip.name) || (track && track.name) || 'Audio Clip');
    const closeBtn = document.createElement('button');
    closeBtn.type = 'button';
    closeBtn.className = 'btn ghost sm';
    closeBtn.setAttribute('aria-label', 'Close Stem Separation Picker');
    closeBtn.textContent = '×';
    closeBtn.addEventListener('click', closeModeSelector);
    head.appendChild(heading);
    head.appendChild(closeBtn);
    modal.appendChild(head);

    const body = document.createElement('div');
    renderModeSelector(body, Object.assign({}, opts, {
      track: track,
      clip: clip,
      onSelect: function (modeId, spec, skip1) {
        closeModeSelector();
        separateClip(track, clip, modeId, { skipStage1: skip1 });
      },
    }));
    modal.appendChild(body);
    document.body.appendChild(modal);
    pickerEl = modal;
    return modal;
  }

  HX.stemSeparate = {
    separateClip: separateClip,
    menuItems: menuItems,
    deepMenuItems: deepMenuItems,
    clipContextActions: clipContextActions,
    renderModeSelector: renderModeSelector,
    openModeSelector: openModeSelector,
    closeModeSelector: closeModeSelector,
    inferClipRole: inferClipRole,
    STEM_MODES: STEM_MODES,
  };
})();
