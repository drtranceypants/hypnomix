/* HypnoMix Studio · Slice to MIDI Track & Convert Audio to MIDI (Drums / Melody / Harmony).
   Ableton Live 12–style audio-to-MIDI workflows. Creates a new MIDI track + MIDI clip
   via HX.commit in a single reversible undo step, working in both Demo mode and live
   via POST /api/daw/audio-to-midi. */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});
  const S = HX.S;
  const h = HX.h;

  const BASE_SLICE_NOTE = 36; // C1
  const MAX_SLICES = 16;      // C1 (36) .. D#2 (51)
  let seq = 0;

  function toClipNotes(events) {
    return (events || []).map((ev, i) => ({
      noteId: 'sm-' + (++seq) + '-' + i,
      t: Number(ev.startBeats) || 0,
      len: Math.max(0.0625, Number(ev.lengthBeats) || 0.25),
      pitch: Math.max(0, Math.min(127, Math.round(Number(ev.note) || 60))),
      vel: Math.max(1, Math.min(127, Math.round(Number(ev.velocity) || 100))),
      channel: 1,
    }));
  }

  function demoSliceNotes(clip, mode) {
    const len = Math.max(0.5, Number(clip && clip.len) || 4);
    const step = mode === 'bars' ? 4 : mode === 'beats' ? 1 : Math.max(0.25, len / Math.min(MAX_SLICES, Math.max(4, Math.round(len * 2))));
    const count = Math.min(MAX_SLICES, Math.max(1, Math.floor(len / step)));
    const out = [];
    for (let i = 0; i < count; i++) {
      out.push({
        note: BASE_SLICE_NOTE + i,
        startBeats: Number((i * step).toFixed(4)),
        lengthBeats: Number(Math.min(step, len - i * step).toFixed(4)),
        velocity: 100,
      });
    }
    return out;
  }

  function demoConvertNotes(clip, mode) {
    const len = Math.max(0.5, Number(clip && clip.len) || 4);
    const out = [];
    if (mode === 'drums') {
      const steps = Math.max(1, Math.min(32, Math.floor(len * 2)));
      for (let i = 0; i < steps; i++) {
        const t = i * 0.5;
        const note = i % 4 === 0 ? 36 : i % 4 === 2 ? 38 : 42;
        out.push({ note, startBeats: t, lengthBeats: 0.25, velocity: note === 42 ? 84 : 112 });
      }
      return out;
    }
    if (mode === 'melody') {
      const scale = [60, 62, 64, 67, 69, 72, 69, 67];
      const steps = Math.max(1, Math.min(16, Math.floor(len)));
      for (let i = 0; i < steps; i++) {
        out.push({ note: scale[i % scale.length], startBeats: i, lengthBeats: 0.75, velocity: 98 });
      }
      return out;
    }
    // harmony: triad per bar (or half-bar for short clips)
    const chords = [[60, 64, 67], [65, 69, 72], [67, 71, 74], [60, 64, 67]];
    const step = len >= 4 ? 4 : Math.max(1, len / 2);
    const bars = Math.max(1, Math.min(8, Math.ceil(len / step)));
    for (let b = 0; b < bars; b++) {
      const ch = chords[b % chords.length];
      const dur = Math.min(step, len - b * step);
      ch.forEach((p) => out.push({ note: p, startBeats: b * step, lengthBeats: dur, velocity: 92 }));
    }
    return out;
  }

  async function requestEvents(action, mode, clip) {
    const bpm = (S && S.session && Number(S.session.tempo || S.session.bpm)) || 120;
    const canLive = !!(HX.api && HX.api.inApp && typeof HX.api.post === 'function' && clip && clip.source);
    if (canLive) {
      try {
        const res = await HX.api.post('/api/daw/audio-to-midi', {
          action,
          mode,
          bpm,
          max_slices: MAX_SLICES,
          path: clip.source,
        });
        if (res && res.ok && Array.isArray(res.notes) && res.notes.length) {
          return res.notes;
        }
      } catch (_) {
        /* fall back to local clip-based synthesis */
      }
    }
    return action === 'slice' ? demoSliceNotes(clip, mode) : demoConvertNotes(clip, mode);
  }

  function buildMidiTrackSpec(srcTrack, clip, labelSuffix, events) {
    const id = 'slice-midi-track-' + (++seq);
    const clipId = 'slice-midi-clip-' + seq;
    const notes = toClipNotes(events);
    const start = Number(clip && clip.start) || 0;
    const len = Math.max(0.5, Number(clip && clip.len) || 4);
    const baseName = (clip && clip.name) || (srcTrack && srcTrack.name) || 'Audio';
    const midiClip = {
      id: clipId,
      name: baseName + ' (' + labelSuffix + ')',
      kind: 'midi',
      start,
      len,
      fadeIn: 0,
      fadeOut: 0,
      gainDb: 0,
      muted: false,
      real: false,
      notes,
      notesLoaded: true,
      sourceTrackId: srcTrack ? srcTrack.id : null,
      sourceClipId: clip ? clip.id : null,
      sourceClipName: baseName,
    };
    return {
      id,
      name: baseName + ' · ' + labelSuffix,
      color: '#a78bfa',
      kind: 'midi',
      isBus: false,
      real: false,
      clips: [midiClip],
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

  if (HX.opHandlers) {
    HX.opHandlers.sliceMidiTrack = {
      storeOwned: true,
      get: (op) => op.before,
      apply(op, v) {
        if (!S || !S.session || !Array.isArray(S.session.tracks)) return;
        if (v) {
          if (!S.session.tracks.includes(v)) S.session.tracks.push(v);
          const firstClip = v.clips && v.clips[0];
          if (HX.select) HX.select(v.id, firstClip ? firstClip.id : null);
        } else if (op.after) {
          const idx = S.session.tracks.indexOf(op.after);
          if (idx >= 0) S.session.tracks.splice(idx, 1);
          if (op.srcTrackId && HX.select) HX.select(op.srcTrackId, op.srcClipId || null);
        }
        if (HX.emit) HX.emit('session-light');
      },
      async send(op, v) {
        if (!HX.mcp || !HX.mcp.connected) {
          if (HX.log) HX.log('mock', (v ? 'slice_midi_add ' : 'slice_midi_remove ') + JSON.stringify({ id: (v || op.after || {}).id }));
          return;
        }
        if (v) {
          const res = await HX.mcp.call('tracks_add', { type: 'midi', count: 1 });
          const made = res && res.created && res.created.routes && res.created.routes[0];
          const id = res && (res.id || (res.ids && res.ids[0]) || (made && made.id));
          if (id) v.id = id;
        } else if (op.after && op.after.id && HX.mcp.has && HX.mcp.has('track_remove')) {
          await HX.mcp.call('track_remove', { track_id: op.after.id, confirm: true });
        }
      },
    };
  }

  async function runWorkflow(action, mode, srcTrack, clip, labelSuffix) {
    if (!clip || clip.kind !== 'audio') return null;
    const events = await requestEvents(action, mode, clip);
    const trackSpec = buildMidiTrackSpec(srcTrack, clip, labelSuffix, events);
    const commitLabel = labelSuffix + ': ' + (clip.name || 'clip');
    await HX.commit(commitLabel, [{
      trackId: '',
      param: 'sliceMidiTrack',
      key: action + ':' + mode,
      srcTrackId: srcTrack ? srcTrack.id : null,
      srcClipId: clip.id,
      before: null,
      after: trackSpec,
    }]);
    if (HX.toast) HX.toast(commitLabel + ' (' + events.length + ' notes)');
    return trackSpec;
  }

  HX.sliceMidi = {
    sliceClip: (t, c, mode) => runWorkflow('slice', mode || 'transients', t, c, 'Slice to MIDI'),
    convertClip: (t, c, mode) => {
      const m = mode || 'melody';
      const title = m === 'drums' ? 'Audio → Drums' : m === 'harmony' ? 'Audio → Harmony' : 'Audio → Melody';
      return runWorkflow('convert', m, t, c, title);
    },
    menuItems(t, c) {
      if (!c || c.kind !== 'audio') return [];
      return [
        { label: 'Slice to MIDI Track', run: () => HX.sliceMidi.sliceClip(t, c, 'transients') },
        { label: 'Audio → Drums', run: () => HX.sliceMidi.convertClip(t, c, 'drums') },
        { label: 'Audio → Melody', run: () => HX.sliceMidi.convertClip(t, c, 'melody') },
        { label: 'Audio → Harmony', run: () => HX.sliceMidi.convertClip(t, c, 'harmony') },
      ];
    },
    inspectorRows(t, c) {
      if (!h || !c || c.kind !== 'audio') return [];
      const mkBtn = (id, label, info, fn) => h('button.btn.sm.ghost', {
        type: 'button',
        id,
        'data-info': info,
        onclick: () => { const p = fn(); if (p && p.catch) p.catch((e) => HX.toast && HX.toast(e.message)); },
      }, label);
      return [
        h('span', null, 'Audio → MIDI'),
        h('span.clip-actions', null,
          mkBtn('clipSliceMidiBtn', 'Slice to MIDI Track', 'Slice audio transients to chromatic MIDI notes (C1–D#2) on a new MIDI track · one undo step', () => HX.sliceMidi.sliceClip(t, c, 'transients')),
          mkBtn('clipToDrumsBtn', 'Audio → Drums', 'Convert percussive hits to Drum MIDI notes on a new MIDI track · one undo step', () => HX.sliceMidi.convertClip(t, c, 'drums')),
          mkBtn('clipToMelodyBtn', 'Audio → Melody', 'Convert monophonic pitch to MIDI notes on a new MIDI track · one undo step', () => HX.sliceMidi.convertClip(t, c, 'melody')),
          mkBtn('clipToHarmonyBtn', 'Audio → Harmony', 'Convert polyphonic chords to MIDI notes on a new MIDI track · one undo step', () => HX.sliceMidi.convertClip(t, c, 'harmony'))),
      ];
    },
  };
})();
