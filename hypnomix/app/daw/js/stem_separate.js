/* HypnoDAW · 1-Click In-Timeline AI Stem Separation.
   Splits an audio clip into color-coded stem audio tracks aligned to clip.start
   in a single reversible undo step via HX.commit. Works both live through
   POST /api/daw/separate-stems + polling GET /api/daw/separate-stems/status
   and, outside the app only, with sample stems on the demo page. Inside the app
   a clip without a readable audio file is said so: sample stems never stand in for it. */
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
    fission_fast: {
      id: 'fission_fast',
      stage: 1,
      backend: 'stem-fission',
      label: 'Stem Fission Fast — 4 Stems, MIT',
      shortLabel: 'Stem Fission Fast — 4 Stems, MIT',
      description: 'Meta Stem Fission v1-Small (~1.8 GB, 4 GB VRAM, ~40x faster): 4-stem MIT split into Drums, Bass, Vocals, and Other.',
      roles: [
        { role: 'drums', label: 'Drums', color: '#e05a54' },
        { role: 'bass', label: 'Bass', color: '#56a6cf' },
        { role: 'vocals', label: 'Vocals', color: '#cf72b2' },
        { role: 'other', label: 'Other', color: '#56b986' },
      ],
    },
    fission_studio: {
      id: 'fission_studio',
      stage: 1,
      backend: 'stem-fission',
      label: 'Stem Fission Studio — 4 Stems, MIT',
      shortLabel: 'Stem Fission Studio — 4 Stems, MIT',
      description: 'Meta Stem Fission v1-Large (~4.1 GB, 7 GB VRAM): studio-grade 4-stem MIT split into Drums, Bass, Vocals, and Other.',
      roles: [
        { role: 'drums', label: 'Drums', color: '#e05a54' },
        { role: 'bass', label: 'Bass', color: '#56a6cf' },
        { role: 'vocals', label: 'Vocals', color: '#cf72b2' },
        { role: 'other', label: 'Other', color: '#56b986' },
      ],
    },
    fission_dereverb: {
      id: 'fission_dereverb',
      stage: 2,
      backend: 'stem-fission',
      cascadeFrom: 'vocals',
      stage1Role: 'vocals',
      label: 'Vocal De-Reverb (Stem Fission, MIT)',
      shortLabel: 'Vocal De-Reverb (Stem Fission, MIT)',
      description: 'Meta Stem Fission dereverb-v1-Large (~3.6 GB, MIT): strips room reverb from an isolated vocal into Dry Vocal and Room.',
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
      isSeparatedStem: true,          /* the slice sampler builds from the person's own audio: it must know */
      sourceKind: 'separated_stem',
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
      isSeparatedStem: true,
      sourceKind: 'separated_stem',
      stemPath: stemPath || null,
      stemMode: (stemInfo && stemInfo.mode) || null,
      groupParentId: srcTrack ? srcTrack.id : null,
      stemGroup: baseName,
      nonDestructiveParent: true,
      isLiveStem: !!isLive,
      clips: [stemClip],
      devices: [],
      sends: [],
      faderDb: srcTrack && Number.isFinite(srcTrack.faderDb) ? srcTrack.faderDb : 0,   /* it takes the original's place in the mix */
      pan: srcTrack && Number.isFinite(srcTrack.pan) ? srcTrack.pan : 0,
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

  /* What goes quiet under the new tracks: the clip that was split, and nothing else of its track. An engine that can't
     mute a clip mutes the track. */
  function muteOriginal(op, value) {
    return op.clipOnly
      ? HX.mcp.call('region_mute', { region_id: op.srcClipId, muted: !!value })
      : HX.mcp.call('track_set_mute', { id: op.srcTrackId, value: !!value });
  }

  function clipOf(track, id) {
    return (id && track && track.clips || []).find(function (c) { return c && c.id === id; }) || null;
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
          if (op.prevSrcMute === undefined) {
            op.prevSrcMute = !!srcTrack.mute;
            op.clipOnly = !!clipOf(srcTrack, op.srcClipId) && (!(HX.mcp && HX.mcp.connected) || mcpAccepts('region_mute'));
            if (op.clipOnly) op.prevClipMute = !!clipOf(srcTrack, op.srcClipId).muted;
          }
          const srcClip = op.clipOnly ? clipOf(srcTrack, op.srcClipId) : null;
          if (srcClip) srcClip.muted = true;
          else if (!op.clipOnly) srcTrack.mute = true;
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
          const srcClip = op.clipOnly ? clipOf(srcTrack, op.srcClipId) : null;
          if (srcClip) srcClip.muted = !!op.prevClipMute;
          else if (srcTrack && !op.clipOnly) srcTrack.mute = !!op.prevSrcMute;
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
        const wantMute = !!op.srcTrackId && op.preserveParent !== false && (op.clipOnly ? op.prevClipMute : op.prevSrcMute) === false;
        op.srcMuteSent = false;
        if (wantMute && mcpAccepts(op.clipOnly ? 'region_mute' : 'track_set_mute')) {
          await muteOriginal(op, true);
          op.srcMuteSent = true;
        } else if (wantMute) {
          const src = findTrack(op.srcTrackId);
          if (src) src.mute = false;
          if (typeof HX.toast === 'function') HX.toast('The original track could not be muted by this engine: mute it to hear only the new tracks', 6000);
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
            try { await muteOriginal(op, false); op.srcMuteSent = false; } catch (_) {}
          }
          await reloadTracks();
          throw e;
        }
        await reloadTracks();
        retagStemTracks(v, op.srcTrackId);
        selectStemTracks(v);
      } else if (Array.isArray(op.after) && op.after.length) {
        if (!mcpAccepts('track_remove')) throw new Error('this engine cannot remove the added tracks');
        const unmuted = !!op.srcMuteSent;
        if (unmuted) await muteOriginal(op, false);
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
            try { await muteOriginal(op, true); } catch (_) {}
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
      if (createdId && tr.faderDb && mcpHasTool('track_set_fader_db')) {
        try { await HX.mcp.call('track_set_fader_db', { id: createdId, db: Math.max(-193, tr.faderDb) }); } catch (_) {}
      }
      if (createdId && tr.pan && mcpHasTool('track_set_pan')) {
        try { await HX.mcp.call('track_set_pan', { id: createdId, position: (1 - tr.pan) / 2 }); } catch (_) {}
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

  function stemFail(msg, ms, opts) {
    if (typeof HX.toast === 'function') HX.toast(msg, ms || 5500, opts);
    if (typeof HX.log === 'function') HX.log('err', 'separate_stems · ' + msg);
    return null;
  }

  /* ---- where a clip's sound lives ---- */
  const NO_CLIP_MESSAGE = 'Open a song and select an audio clip first to split stems';

  function hasFolder(p) {
    return /[\\/]/.test(p);
  }

  function cachedNames(clip) {
    return [clip.path, clip.sourcePath, clip.source].map(function (p) {
      return typeof p === 'string' ? p.trim() : '';
    }).filter(Boolean);
  }

  function engineIsOn() {
    return !!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function');
  }

  /* The files a region plays. An imported stereo file is one mono file per channel. */
  function regionFiles(info) {
    if (!info || typeof info !== 'object') return [];
    const list = Array.isArray(info.sourceFiles) ? info.sourceFiles : [];
    const one = info.sourcePath || info.filePath || info.path ||
      (info.audio && (info.audio.sourcePath || info.audio.filePath)) || '';
    return (list.filter(Boolean).length ? list : [one])
      .map(function (f) { return typeof f === 'string' ? f.trim() : ''; })
      .filter(Boolean)
      .slice(0, 2);
  }

  /* The file or files behind a clip, and which part of them it plays. After a song is opened again the page knows
     a clip's id but not its file (at most a bare name), so the engine is asked first.
     Resolves to { path, paths, offsetS, lengthS, gainDb, warped }: path is '' when nothing is known, offsetS and
     lengthS are null when only the page's own note of the file could be used. */
  async function clipSource(clip) {
    const out = { path: '', paths: [], offsetS: null, lengthS: null, gainDb: 0, warped: false };
    if (!clip || clip.kind !== 'audio') return out;
    out.gainDb = Number(clip.gainDb) || 0;
    out.warped = !!clip.warped;
    const names = cachedNames(clip);
    const full = names.find(hasFolder) || '';
    let info = null;
    if ((clip.real || !full) && clip.id != null && engineIsOn() && mcpAccepts('region_get_info')) {
      try {
        info = await HX.mcp.call('region_get_info', { regionId: String(clip.id) }, { quiet: true });
      } catch (_) {
        info = null;
      }
    }
    const files = regionFiles(info);
    if (files.length && (files.every(hasFolder) || !full)) {
      const S = getS();
      const sess = (S && S.session) || {};
      const sr = Number(sess.sampleRate || sess.sr) || 48000;
      const from = Number(info.sourceStartSamples);
      const len = Number(info.lengthSamples);
      out.paths = files;
      out.offsetS = Number.isFinite(from) && from > 0 ? from / sr : 0;
      out.lengthS = Number.isFinite(len) && len > 0 ? len / sr : null;
      out.warped = out.warped || !!info.warped;
    } else if (full || names.length) {
      out.paths = [full || names[0]];   /* a bare name: the app looks for it inside the song's own folder */
    }
    out.path = out.paths[0] || '';
    return out;
  }

  /* One audio file with exactly what the clip plays: the recording itself when all of it is played, else a copy of
     that part (both sides of a stereo recording), written by the app into the song's folder. Tools that listen to a clip
     (slices, notes, lyrics, a new voice…) read this file, so a cut clip gives its own part and nothing of the rest.
     Resolves to clipSource's answer with { path, whole, separated, folder }: path is '' when the clip's file is not known,
     `separated` says why when the audio is a separated stem, `folder` is the song's place for files made from clips. Rejects with the app's sentence when the file can't be read. */
  async function clipFile(clip) {
    const out = Object.assign(await clipSource(clip), { whole: true, separated: '', folder: '' });
    if (!out.path || out.offsetS == null || !HX.api || !HX.api.inApp || typeof HX.api.post !== 'function') return out;
    const r = await HX.api.post('/api/daw/clip-file', { paths: out.paths, offset_s: out.offsetS, length_s: out.lengthS });
    if (r && typeof r.path === 'string' && r.path) {
      out.path = r.path;
      out.whole = r.whole !== false;
      out.separated = typeof r.separated === 'string' ? r.separated : '';
      out.folder = typeof r.folder === 'string' ? r.folder : '';
    } else if (r && r.error) {
      throw new Error(String(r.error));
    }
    return out;
  }
  const NO_CLIP_FILE = 'The audio file of this clip was not found. Save the song and open it again, then try once more.';

  async function runLiveSeparation(track, clip, mode, opts) {
    const startedInSession = sessionKey();
    const flightKey = (clip.id != null ? 'clip:' + clip.id : cachedNames(clip)[0] || '') + '|' + mode;
    if (liveJobsInFlight.has(flightKey)) {
      if (typeof HX.toast === 'function') {
        HX.toast('This clip is already being separated — the stem tracks appear when it finishes', 3600);
      }
      return null;
    }
    liveJobsInFlight.add(flightKey);
    try {
      const source = await clipSource(clip);
      if (!source.path || (!hasFolder(source.path) && !currentSessionDir())) {
        return stemFail(currentSessionDir()
          ? 'The audio file behind "' + (clip.name || 'this clip') + '" could not be found, so nothing was split. Select another audio clip and try again.'
          : NO_CLIP_MESSAGE);
      }
      return await runLiveSeparationJob(track, clip, mode, opts, source, startedInSession);
    } finally {
      liveJobsInFlight.delete(flightKey);
    }
  }

  async function runLiveSeparationJob(track, clip, mode, opts, source, startedInSession) {
    const modeSpec = STEM_MODES[mode];
    const sdir = currentSessionDir();
    const pollIntervalMs = (opts && Number(opts.pollIntervalMs) > 0) ? Number(opts.pollIntervalMs) : 500;
    const maxPolls = (opts && Number(opts.maxPolls) > 0) ? Number(opts.maxPolls) : 720;

    if (typeof HX.toast === 'function') {
      HX.toast('Separating stems (' + modeSpec.label + ')…', 4000);
    }

    const payload = {
      path: source.path,
      mode: mode,
      clip_name: clip.name || (track && track.name) || 'Audio',
    };
    /* the part of the file this clip plays, so the stems line up with a trimmed clip (a warped clip's file runs at
       another speed: it is sent whole) */
    if (source.paths.length > 1) payload.paths = source.paths;
    if (!source.warped && source.offsetS != null) payload.source_offset_s = source.offsetS;
    if (!source.warped && source.lengthS != null) payload.length_s = source.lengthS;
    if (sdir) payload.session_dir = sdir;
    if (opts && opts.skipStage1) payload.skip_stage1 = true;
    if (opts && opts.includeCompanionStems) payload.include_companion_stems = true;
    if (opts && Array.isArray(opts.stems) && opts.stems.length) payload.stems = opts.stems.slice();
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
        /* a step can take minutes (the first time it downloads its model): the message stays until the next one,
           unless another message is on the screen */
        const box = typeof document !== 'undefined' && document.getElementById ? document.getElementById('toast') : null;
        if (pct !== lastPct || !box || box.hidden || /^Separating stems/.test(box.textContent)) {
          lastPct = pct;
          HX.toast('Separating stems (' + modeSpec.label + ') · ' + pct + '%. The first time takes longer, and you can keep working.', pollIntervalMs + 4000);
        }
      }
    }

    if (!job || typeof job !== 'object' || job.status === 'error' || (job.error && job.status !== 'done')) {
      const extra = job && job.missing_ml && typeof window.openSetup === 'function';
      return stemFail((job && job.error) || 'Stem separation failed', extra ? 12000 : 6000,
        extra ? { action: { label: 'Open Extras', onClick: function () { window.openSetup('extras'); } } } : null);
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
    if (canPutIn(track, clip)) {
      const now = await putStemsIn(track, clip, trackSpecs, 'Separate Stems (' + modeSpec.label + '): ' + baseName);
      return now && saidSo(now, baseName, modeSpec, mode);
    }
    const added = await commitNewTracks(track, clip, trackSpecs, 'Separate Stems (' + modeSpec.label + '): ' + baseName, mode);
    if (!added) return null;   /* the engine refused and everything was put back: HX.commit has said so */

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

  /* With the engine, one clip comes in exactly as many do (stem_batch.js): a folded group that has the track's effects,
     sends, fader and pan, and stems that have the clip's gain, fades and warp. Only the clip that was split goes quiet. */
  function canPutIn(track, clip) {
    return !!(HX.stemBatch && HX.trackCopy && HX.engineJob && HX.engineJob.able && HX.engineJob.able() && track && track.id && clip && clip.id != null
      && ['region_mute', 'group_create', 'session_import_audio', 'tracks_add'].every(mcpAccepts));
  }

  async function putStemsIn(track, clip, specs, label) {
    const hit = typeof HX.findClip === 'function' ? HX.findClip(clip.id) : null;   /* it may have moved while this was made */
    const at = hit || { track: track, clip: clip };
    let r;
    try {
      r = await HX.stemBatch.putIn([{
        name: clip.name || track.name || 'clip', after: String(at.track.id), at: [beatsToSamples(Number(at.clip.start) || 0)],
        from: [hit ? String(clip.id) : ''], items: ['1'], clips: hit ? [String(clip.id)] : [],
        stems: specs.map(function (t) { return { path: t.stemPath, name: t.name, label: t.name, role: t.stemRole, color: t.color }; }),
      }], null, label);
    } catch (e) { return stemFail('The stems could not be added: ' + ((e && e.message) || e)); }
    if (r.failed.length) return stemFail('The stems could not be added: ' + r.failed[0]);
    const made = r.ids.map(function (id) { return findTrack(id); }).filter(Boolean);
    made.left = r.left;
    return made;
  }

  function saidSo(made, baseName, modeSpec, mode) {
    if (typeof HX.toast === 'function') {
      HX.toast('Separated ' + baseName + ' into ' + made.length + ' stem tracks, in a folded group' + HX.stemBatch.notSame(made.left), made.left.length ? 9000 : 4000);
    }
    if (HX.timeTravel && typeof HX.timeTravel.autoSnapshot === 'function') {
      HX.timeTravel.autoSnapshot('stem_separate', 'Separated ' + baseName + ' (' + modeSpec.shortLabel + ')', { mode: mode, stemCount: made.length });
    }
    return made;
  }

  /* Add new tracks under the clip's own track and mute the original, as one undoable step.
     false when the engine refused: everything is back as it was, and HX.commit has said why. */
  async function commitNewTracks(track, clip, trackSpecs, label, mode) {
    const op = {
      trackId: track ? track.id : '',
      param: 'separateStemsTracks',
      key: mode + ':' + (clip.id || clip.name || ''),
      mode: mode,
      srcTrackId: track ? track.id : null,
      srcClipId: clip.id || null,
      startBeat: Number(clip.start) || 0,
      before: null,
      after: trackSpecs,
    };
    if (typeof HX.commit === 'function') {
      await HX.commit(label, [op]);
      return !op.failed;
    }
    HX.opHandlers.separateStemsTracks.apply(op, trackSpecs);
    await HX.opHandlers.separateStemsTracks.send(op, trackSpecs);
    return true;
  }

  /* One finished WAV as a companion of its clip: a new track beside the original, at the same place and with everything
     the original has (effects, sends, fader, pan; fades and gain line of the clip), with the original clip muted. Undo
     removes the track and lets the original play again. Used by Amp & Tone Studio's print and Voice Convert.
     file: { path, name (the track), label (the clip's note), color, gainIn (the clip's gain is in the file) }.
     Resolves to the new track, or null. */
  async function addCompanionTrack(track, clip, file, commitLabel) {
    if (!track || !clip || !file || !file.path) return null;
    if (canPutIn(track, clip)) return putCompanionIn(track, clip, file, commitLabel);
    const spec = buildStemTrackSpec(track, clip, {
      role: 'print', label: file.label, name: file.name, color: file.color, path: file.path, mode: 'print',
    }, true);
    spec.stemRole = '';               /* a print is not a stem: it must never skip a later split's first step */
    spec.clips[0].stemRole = '';
    return (await commitNewTracks(track, clip, [spec], commitLabel, 'print')) ? spec : null;
  }

  function putCompanionIn(track, clip, file, label) {
    const M = HX.mcp, quiet = { quiet: true };
    const run = async function () {
      let id = '', left = [];
      const fill = async function (job) {
        const made = await job.call('tracks_add', { type: 'audio', count: 1, name: file.name, insert: 'after', relativeToId: String(track.id) }, quiet);
        id = extractCreatedTrackId(made);
        if (!id) throw new Error('the engine made no track');
        if (file.color) await job.call('track_set_color', { track_id: id, color: file.color }, quiet).catch(function () {});
        let r;
        M._importing = (M._importing || 0) + 1;
        try {
          r = await M.call('session_import_audio', { paths: [file.path], mode: 'to_track', track_id: id, position_samples: beatsToSamples(Number(clip.start) || 0) }, { timeoutMs: 600000, quiet: true });
        } finally { M._importing = Math.max(0, M._importing - 1); }
        const no = ((r && r.failed) || [])[0], got = ((r && r.imported) || [])[0];
        if (no || !got) throw new Error((no && (no.error || no.reason)) || 'the new sound could not be read');
        left = await HX.trackCopy.clip(job.call, clip.id, String(got.regionId), { gainIn: !!file.gainIn, part: true });
        left = left.concat(await HX.trackCopy.strip(M.call.bind(M), track.id, id));
        const was = await M.call('region_get_info', { regionId: String(clip.id) }, quiet);
        if (!was.muted) await job.call('region_mute', { region_id: String(clip.id), muted: true }, quiet);
      };
      const job = await HX.engineJob.begin();
      if (!job) return null;
      try { await fill(job); } catch (e) {
        await job.drop();
        return stemFail('The new track could not be added: ' + ((e && e.message) || e));
      }
      await job.finish(label, { redo: fill });
      if (left.length && typeof HX.toast === 'function') HX.toast('The new track is in the song' + HX.stemBatch.notSame(left), 7000);
      return findTrack(id) || { id: id, name: file.name };
    };
    return typeof HX.serial === 'function' ? HX.serial(run) : run();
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
    await commitNewTracks(track, clip, trackSpecs, 'Separate Stems (' + modeSpec.label + '): ' + baseName, mode);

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
    const inApp = !!(HX.api && HX.api.inApp);
    if (!inApp && !engineIsOn()) return runDemoSeparation(track, clip, chosenMode);   /* the demo page on the website */
    if (HX.userMock) return stemFail(NO_CLIP_MESSAGE);                                /* the sample song has no audio files */
    if (!inApp || typeof HX.api.post !== 'function' || typeof HX.api.get !== 'function') {
      return stemFail('Splitting stems needs HypnoDAW. Open this song there and try again.');
    }
    return runLiveSeparation(track, clip, chosenMode, opts);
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

  function fissionMenuItems(track, clip) {
    if (!clip || clip.kind !== 'audio') return [];
    const role = inferClipRole(track, clip);
    return [
      {
        label: 'Stem Fission Fast — 4 Stems, MIT',
        mode: 'fission_fast',
        stage: 1,
        run: function () { return separateClip(track, clip, 'fission_fast'); },
      },
      {
        label: 'Stem Fission Studio — 4 Stems, MIT',
        mode: 'fission_studio',
        stage: 1,
        run: function () { return separateClip(track, clip, 'fission_studio'); },
      },
      {
        label: 'Vocal De-Reverb (Stem Fission, MIT)',
        mode: 'fission_dereverb',
        stage: 2,
        run: function () { return separateClip(track, clip, 'fission_dereverb', { skipStage1: role === 'vocals' }); },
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
      return base.concat([{ sep: true }], deepMenuItems(track, clip), [{ sep: true }], fissionMenuItems(track, clip));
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
  let pickerFrom = null;                             /* what had the focus before: it gets it back */

  /* Escape closes the picker, and so does a click anywhere else: it must not stay over the song or another view */
  function onPickerKey(e) {
    if (e.key !== 'Escape' || !pickerEl || (HX.topMenuOpen && HX.topMenuOpen())) return;
    e.preventDefault();
    e.stopPropagation();
    closeModeSelector();
  }

  function onPickerOutside(e) {
    if (pickerEl && !pickerEl.contains(e.target)) closeModeSelector();
  }

  function closeModeSelector() {
    const from = pickerFrom;
    const had = !!(pickerEl && pickerEl.contains && pickerEl.contains(document.activeElement));
    if (pickerEl && pickerEl.parentNode) {
      pickerEl.parentNode.removeChild(pickerEl);
    }
    pickerEl = null;
    pickerFrom = null;
    if (document.removeEventListener) {
      document.removeEventListener('keydown', onPickerKey, true);
      document.removeEventListener('pointerdown', onPickerOutside, true);
    }
    if (had && from && from.isConnected && typeof from.focus === 'function') from.focus();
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
    title.textContent = 'Separate Stems (the original clip is kept, muted)';
    wrap.appendChild(title);

    function makeModeButton(modeId) {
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
      badge.textContent = spec.stage === 2
        ? 'Deep Split'
        : (spec.backend === 'stem-fission' ? 'MIT · Fission' : 'Quick Split');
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
      return btn;
    }

    const list = document.createElement('div');
    list.className = 'hx-stem-sel-list';
    const fissionModes = [];
    Object.keys(STEM_MODES).forEach(function (modeId) {
      if (STEM_MODES[modeId].backend === 'stem-fission') {
        fissionModes.push(modeId);
        return;
      }
      list.appendChild(makeModeButton(modeId));
    });
    wrap.appendChild(list);

    if (fissionModes.length) {
      const fissionWrap = document.createElement('div');
      fissionWrap.className = 'hx-stem-fission-section';
      const fissionTitle = document.createElement('div');
      fissionTitle.className = 'hx-stem-sel-title';
      fissionTitle.textContent = 'Meta Stem Fission (MIT · Optional Extra)';
      fissionWrap.appendChild(fissionTitle);
      const fissionList = document.createElement('div');
      fissionList.className = 'hx-stem-sel-list hx-stem-fission-list';
      fissionModes.forEach(function (modeId) {
        fissionList.appendChild(makeModeButton(modeId));
      });
      fissionWrap.appendChild(fissionList);
      wrap.appendChild(fissionWrap);
    }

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
    pickerFrom = document.activeElement || null;
    document.body.appendChild(modal);
    pickerEl = modal;
    if (document.addEventListener) {
      document.addEventListener('keydown', onPickerKey, true);
      document.addEventListener('pointerdown', onPickerOutside, true);
    }
    const first = modal.querySelector ? modal.querySelector('.hx-stem-sel-item.active') : null;
    if (first && typeof first.focus === 'function') first.focus();
    return modal;
  }

  HX.stemSeparate = {
    separateClip: separateClip,
    clipSource: clipSource,
    clipFile: clipFile,
    NO_CLIP_FILE: NO_CLIP_FILE,
    addCompanionTrack: addCompanionTrack,
    menuItems: menuItems,
    deepMenuItems: deepMenuItems,
    fissionMenuItems: fissionMenuItems,
    clipContextActions: clipContextActions,
    renderModeSelector: renderModeSelector,
    openModeSelector: openModeSelector,
    closeModeSelector: closeModeSelector,
    inferClipRole: inferClipRole,
    STEM_MODES: STEM_MODES,
  };
})();
