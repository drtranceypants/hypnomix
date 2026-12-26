/* HypnoMix · 128-Pad Drum Rack & MPE Sampler UI (8 banks × 16 pads, C-2..G8, default GM C1–D#2) in the Device panel.
   Renders a 4×4 MPC-style pad grid + 8-bank selector + per-pad Choke Group / Gain / Pan / Tune / Mute / Solo
   wired directly to hx-sampler zone properties (urn:hypnomix:sampler:zones), plus Extract Pad to Track. */
(function () {
  'use strict';
  const HX = window.HX;
  const h = HX.h;

  const FLASH_MS = 140;
  const DEFAULT_VELOCITY = 112;
  const DRUM_CHANNEL = 10;
  const PREVIEW_DURATION_MS = 240;
  const TOTAL_PADS = 128;
  const BANK_COUNT = 8;
  const PADS_PER_BANK = 16;
  const SAMPLER_ZONES_URI = 'urn:hypnomix:sampler:zones';
  const NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];

  /* 8 banks × 16 pads = 128 pads spanning C-2 (0) .. G8 (127) */
  const PAD_BANKS = Array.from({ length: BANK_COUNT }, (_, idx) => {
    const start = idx * PADS_PER_BANK;
    const end = start + PADS_PER_BANK - 1;
    return {
      index: idx,
      start,
      end,
      label: NOTE_NAMES[start % 12] + (Math.floor(start / 12) - 2) + '–' + NOTE_NAMES[end % 12] + (Math.floor(end / 12) - 2),
      shortLabel: 'B' + (idx + 1),
    };
  });

  /* 16-pad GM drum map (C1–D#2, MIDI 36–51) */
  const GM_PADS = [
    { note: 36, label: 'C1',  name: 'Kick' },
    { note: 37, label: 'C#1', name: 'Side Stick' },
    { note: 38, label: 'D1',  name: 'Snare' },
    { note: 39, label: 'D#1', name: 'Clap' },
    { note: 40, label: 'E1',  name: 'Elec Snare' },
    { note: 41, label: 'F1',  name: 'Low Tom' },
    { note: 42, label: 'F#1', name: 'Closed Hat' },
    { note: 43, label: 'G1',  name: 'Floor Tom' },
    { note: 44, label: 'G#1', name: 'Pedal Hat' },
    { note: 45, label: 'A1',  name: 'Mid Tom' },
    { note: 46, label: 'A#1', name: 'Open Hat' },
    { note: 47, label: 'B1',  name: 'Mid-Hi Tom' },
    { note: 48, label: 'C2',  name: 'High Tom' },
    { note: 49, label: 'C#2', name: 'Crash' },
    { note: 50, label: 'D2',  name: 'Hi-Tom 2' },
    { note: 51, label: 'D#2', name: 'Ride' },
  ];

  /* 4×4 MPC-style display order: top row C2–D#2 (48–51), bottom row C1–D#1 (36–39) */
  const GRID_ORDER = [
    48, 49, 50, 51,
    44, 45, 46, 47,
    40, 41, 42, 43,
    36, 37, 38, 39,
  ];
  const PAD_BY_NOTE = new Map(GM_PADS.map((p) => [p.note, p]));

  /* per-track rack state (bank, selected pad, mute/solo, per-pad gain/pan/tune/choke/sample) */
  const trackStates = new Map();
  const mountedRacks = new Set();
  const activeVoicesByChoke = new Map(); /* key: trackId:chokeGroup -> Set<{ stop, padEl, note }> */
  let hadPlayingHits = false;
  let audioCtx = null;
  let noiseBuf = null;
  let extractSeq = 0;

  /* NaN-safe: Math.max/min propagate NaN, so a NaN note (bad MIDI/descriptor) used to key a pad config under
     NaN and send note: NaN to the engine. Non-finite values fall back to the low bound. */
  function clamp(v, lo, hi) { return Number.isFinite(v) ? Math.max(lo, Math.min(hi, v)) : lo; }

  function midiNoteLabel(pitch) {
    const p = clamp(Math.round(pitch), 0, 127);
    const oct = Math.floor(p / 12) - 2;
    return NOTE_NAMES[p % 12] + oct;
  }

  function defaultPadName(note) {
    const gm = PAD_BY_NOTE.get(note);
    return gm ? gm.name : ('Pad ' + (note + 1));
  }

  function getState(trackId) {
    const key = String(trackId);
    let st = trackStates.get(key);
    if (!st) {
      st = {
        muted: new Set(),
        soloed: new Set(),
        bank: -1, /* -1 = GM C1–D#2 (36..51); 0..7 = 8 banks covering 0..127 */
        selectedNote: 36,
        padCfg: new Map(), /* note -> { gainDb, pan, tuneCents, chokeGroup, path, name } */
      };
      trackStates.set(key, st);
    }
    return st;
  }

  function getPadConfig(trackId, note) {
    const st = getState(trackId);
    const n = clamp(Math.round(note), 0, 127);
    let cfg = st.padCfg.get(n);
    if (!cfg) {
      cfg = {
        note: n,
        gainDb: 0,
        pan: 0,
        tuneCents: 0,
        chokeGroup: 0,
        path: '',
        name: defaultPadName(n),
      };
      st.padCfg.set(n, cfg);
    }
    return cfg;
  }

  function findSamplerDevice(t) {
    if (!t || !Array.isArray(t.devices)) return null;
    for (let i = 0; i < t.devices.length; i++) {
      const d = t.devices[i];
      if (!d) continue;
      const text = [d.name || '', d.uid || '', d.uri || '', d.id || ''].join(' ');
      if (/\b(hx-sampler|hypnomix\s+sampler|urn:hypnomix:sampler)\b/i.test(text)) return d;
    }
    return null;
  }

  function serializePadZoneRow(z) {
    return [
      String(z.path || '').replace(/[\r\n|]/g, ''),
      clamp(Math.round(z.loKey), 0, 127),
      clamp(Math.round(z.hiKey), 0, 127),
      clamp(Math.round(z.rootKey), 0, 127),
      clamp(Math.round(z.loVel != null ? z.loVel : 0), 0, 127),
      clamp(Math.round(z.hiVel != null ? z.hiVel : 127), 0, 127),
      clamp(Math.round(z.rrGroup != null ? z.rrGroup : 0), 0, 16),
      clamp(Math.round(z.rrIdx != null ? z.rrIdx : 0), 0, 15),
      Math.round(clamp(Number(z.gainDb) || 0, -60, 24) * 100) / 100,
      Math.round(clamp(Number(z.pan) || 0, -1, 1) * 1000) / 1000,
      Math.round(clamp(Number(z.tuneCents) || 0, -4800, 4800) * 10) / 10,
      Math.round(clamp(Number(z.start != null ? z.start : 0), 0, 1) * 10000) / 10000,
      Math.round(clamp(Number(z.end != null ? z.end : 1), 0.001, 1) * 10000) / 10000,
      z.loop != null ? Number(z.loop) : 0,
    ].join('|');
  }

  /* Push real per-pad Gain/Pan/Tune/Mute/Solo/Choke to hx-sampler zone properties in Engine 0.6.0 */
  function syncSamplerZonesForTrack(t) {
    const d = findSamplerDevice(t);
    if (!d) return Promise.resolve(false);
    const wait = zonesReady(t);
    if (wait) return wait.then((ok) => (ok ? syncSamplerZonesForTrack(t) : false));
    const st = getState(t.id);
    const anySolo = st.soloed.size > 0;
    const zones = Array.isArray(d.zones) ? d.zones.slice() : [];
    const isKit = zones.length > 0;
    const byNote = new Map();
    zones.forEach((z, idx) => {
      if (z && z.loKey === z.hiKey) byNote.set(z.loKey, idx);
    });

    /* Collect all notes touched by padCfg, mute, solo, or existing single-note zones */
    const touched = new Set();
    st.padCfg.forEach((_, n) => touched.add(n));
    st.muted.forEach((n) => touched.add(n));
    st.soloed.forEach((n) => touched.add(n));
    zones.forEach((z) => { if (z && z.loKey === z.hiKey) touched.add(z.loKey); });

    touched.forEach((note) => {
      const cfg = getPadConfig(t.id, note);
      const audible = !st.muted.has(note) && (!anySolo || st.soloed.has(note));
      const effectiveGainDb = audible ? cfg.gainDb : -60;
      const idx = byNote.has(note) ? byNote.get(note) : -1;
      if (idx >= 0) {
        const cur = zones[idx];
        zones[idx] = Object.assign({}, cur, {
          path: cfg.path || cur.path || d.samplePath || '',
          loKey: note,
          hiKey: note,
          rootKey: note,
          gainDb: effectiveGainDb,
          pan: cfg.pan,
          tuneCents: cfg.tuneCents,
          chokeGroup: cfg.chokeGroup,
          muted: !audible,
        });
      } else if (!isKit || cfg.path) {     /* an empty pad of a kit stays empty: it was only looked at */
        const newZone = {
          path: cfg.path || d.samplePath || '',
          loKey: note,
          hiKey: note,
          rootKey: note,
          loVel: 0,
          hiVel: 127,
          rrGroup: 0,
          rrIdx: 0,
          gainDb: effectiveGainDb,
          pan: cfg.pan,
          tuneCents: cfg.tuneCents,
          start: 0,
          end: 1,
          loop: 0,
          chokeGroup: cfg.chokeGroup,
          muted: !audible,
        };
        if (zones.length < 64) {
          byNote.set(note, zones.length);
          zones.push(newZone);
        }
      }
    });

    return sendZones(t, d, zones);
  }

  function sendZones(t, d, zones) {
    d.zones = zones;
    const serialized = (HX.samplerUI && typeof HX.samplerUI.serializeZones === 'function')
      ? HX.samplerUI.serializeZones(zones)
      : zones.slice(0, 64).map(serializePadZoneRow).join('\n');

    const hasSetProp = HX.mcp && HX.mcp.connected && (
      typeof HX.mcp.has === 'function'
        ? HX.mcp.has('plugin_set_property')
        : Array.isArray(HX.mcp.tools) && HX.mcp.tools.includes('plugin_set_property')
    );
    if (hasSetProp && t.real !== false && d.real !== false) {
      return HX.mcp.call('plugin_set_property', {
        id: String(t.id),
        pluginIndex: d.index != null ? d.index : (t.devices || []).indexOf(d),
        propertyUri: SAMPLER_ZONES_URI,
        value: serialized || '\n',
        valueType: 'string',
      }, { quiet: true }).then(() => true).catch(() => false);
    }
    return Promise.resolve(true);
  }

  /* The zones of a real sampler that this page has not seen yet (a song opened again, or an effect was added beside it):
     a promise of true once they are here, of false when they cannot be read; null when there is nothing to wait for. */
  function zonesReady(t) {
    const d = findSamplerDevice(t);
    if (!d || Array.isArray(d.zones) || !t.real || d.real === false) return null;
    if (!HX.samplerUI || typeof HX.samplerUI.readZones !== 'function') return null;
    return HX.samplerUI.readZones(t, d).then(() => {
      if (!Array.isArray(d.zones)) return false;
      const st = getState(t.id);
      if (!st.soloed.size) d.zones.forEach((z) => { if (z && z.loKey === z.hiKey && Number(z.gainDb) <= -59.5) st.muted.add(z.loKey); });
      hydratePadConfigsFromSampler(t);
      return true;
    }).catch(() => {
      if (HX.toast) HX.toast('Could not read the sounds of this sampler, so nothing was changed.', 4000);
      return false;
    });
  }

  /* what a pad is called: its own name, or for the slices of a recording their number */
  function nameKitPads(t, zones) {
    const own = (t.drumRack && Array.isArray(t.drumRack.pads)) ? t.drumRack.pads : [];
    const one = zones.filter((z) => z && z.loKey === z.hiKey).sort((a, b) => a.loKey - b.loKey);
    const cut = one.length > 1 && one.every((z) => z.path && z.path === one[0].path) && new Set(one.map((z) => z.start)).size === one.length;
    one.forEach((z, i) => {
      const cfg = getPadConfig(t.id, z.loKey);
      if (cfg.name !== defaultPadName(z.loKey)) return;
      const pad = own.find((p) => p && Number(p.note != null ? p.note : p.pitch) === z.loKey);
      const file = /(?:^|[\\/])slice[_ -]?(\d+)\.\w+$/i.exec(z.path || '');
      if (pad && pad.name) cfg.name = String(pad.name);
      else if (file) cfg.name = 'Slice ' + Number(file[1]);
      else if (cut) cfg.name = 'Slice ' + (i + 1);
    });
  }

  function hydratePadConfigsFromSampler(t) {
    const d = findSamplerDevice(t);
    if (!d || !Array.isArray(d.zones)) return;
    nameKitPads(t, d.zones);
    d.zones.forEach((z) => {
      if (!z || z.loKey !== z.hiKey) return;
      const cfg = getPadConfig(t.id, z.loKey);
      if (z.path && !cfg.path) cfg.path = z.path;
      if (Number.isFinite(Number(z.gainDb)) && Number(z.gainDb) > -59.5) cfg.gainDb = Number(z.gainDb);
      if (Number.isFinite(Number(z.pan))) cfg.pan = Number(z.pan);
      if (Number.isFinite(Number(z.tuneCents))) cfg.tuneCents = Number(z.tuneCents);
      if (Number.isFinite(Number(z.chokeGroup))) cfg.chokeGroup = clamp(Math.round(Number(z.chokeGroup)), 0, 16);
    });
  }

  function setPadParam(t, note, patch) {
    if (!t) return null;
    const cfg = getPadConfig(t.id, note);
    const wait = zonesReady(t);
    if (wait) {                               /* the kit first, then this change to it */
      wait.then((ok) => { if (ok) setPadParam(t, note, patch); });
      return cfg;
    }
    if (patch && typeof patch === 'object') {
      if (patch.gainDb != null) cfg.gainDb = clamp(Number(patch.gainDb) || 0, -36, 12);
      if (patch.pan != null) cfg.pan = clamp(Number(patch.pan) || 0, -1, 1);
      if (patch.tuneCents != null) cfg.tuneCents = clamp(Number(patch.tuneCents) || 0, -2400, 2400);
      if (patch.chokeGroup != null) cfg.chokeGroup = clamp(Math.round(Number(patch.chokeGroup) || 0), 0, 16);
      if (patch.path != null) cfg.path = String(patch.path);
      if (patch.name != null) cfg.name = String(patch.name);
    }
    syncSamplerZonesForTrack(t);
    return cfg;
  }

  function setBank(trackId, bankIndex) {
    const st = getState(trackId);
    st.bank = bankIndex === -1 ? -1 : clamp(Math.round(Number(bankIndex) || 0), 0, BANK_COUNT - 1);
    return st.bank;
  }

  function isAudible(trackId, note) {
    const st = getState(trackId);
    if (st.muted.has(note)) return false;
    if (st.soloed.size > 0 && !st.soloed.has(note)) return false;
    return true;
  }

  function toggleMute(trackId, note, trackObj) {
    const st = getState(trackId);
    if (st.muted.has(note)) st.muted.delete(note);
    else st.muted.add(note);
    const t = trackObj || (HX.track && HX.track(trackId)) || null;
    if (t && findSamplerDevice(t)) syncSamplerZonesForTrack(t);
    return st.muted.has(note);
  }

  function toggleSolo(trackId, note, trackObj) {
    const st = getState(trackId);
    if (st.soloed.has(note)) st.soloed.delete(note);
    else st.soloed.add(note);
    const t = trackObj || (HX.track && HX.track(trackId)) || null;
    if (t && findSamplerDevice(t)) syncSamplerZonesForTrack(t);
    return st.soloed.has(note);
  }

  /* What a person changes on one pad (Mute, Solo, Choke, Gain, Pan, Tune) is one entry of the undo list; a drag is one
     entry, made when the mouse is let go. */
  const PAD_FIELDS = ['gainDb', 'pan', 'tuneCents', 'chokeGroup'];
  function padNow(t, note) {
    const st = getState(t.id), cfg = getPadConfig(t.id, note), d = findSamplerDevice(t), out = { zones: d ? d.zones : null };
    PAD_FIELDS.forEach((k) => { out[k] = cfg[k]; });
    return Object.assign(out, { muted: st.muted.has(note), soloed: st.soloed.has(note) });
  }
  const refreshPads = (trackId) => mountedRacks.forEach((r) => { if (r.refresh && String(r.track.id) === String(trackId)) r.refresh(); });
  function padBlocked() {
    const why = HX.editBlocked && HX.editBlocked();
    if (why && HX.toast) HX.toast(why, 3600);
    return !!why;
  }
  async function putPad(track, note, from, to) {
    const t = (HX.track && HX.track(track.id)) || track, st = getState(t.id), cfg = getPadConfig(t.id, note), d = findSamplerDevice(t);
    const set = (a, b) => {
      PAD_FIELDS.forEach((k) => { if (a[k] !== b[k]) cfg[k] = b[k]; });
      [['muted', st.muted], ['soloed', st.soloed]].forEach(([k, on]) => { if (a[k] !== b[k]) { if (b[k]) on.add(note); else on.delete(note); } });
    };
    set(from, to);
    /* nothing else touched the sounds since: exactly the ones from before, also when this change had made the pads */
    const had = d && d.zones, same = !!d && had === from.zones;
    const ok = !d || await (same ? sendZones(t, d, to.zones || []) : syncSamplerZonesForTrack(t));
    if (same && ok) to.zones = d.zones;
    if (!ok) { set(to, from); d.zones = had; }
    refreshPads(t.id);
    if (!ok) throw new Error('the sampler did not take it');
  }
  function recordPad(t, note, label, was) {
    const now = padNow(t, note);
    if (!HX.commitUndoable || !['muted', 'soloed', ...PAD_FIELDS].some((k) => was[k] !== now[k])) return;
    HX.commitUndoable((t.name ? t.name + ' · ' : '') + label, { alreadyApplied: true,
      undo: () => putPad(t, note, now, was), redo: () => putPad(t, note, was, now) });
  }
  function padStep(t, note, label, change) {
    if (padBlocked()) return null;
    const wait = zonesReady(t);
    if (wait) return wait.then((ok) => (ok ? padStep(t, note, label, change) : null));
    const was = padNow(t, note);
    change();
    recordPad(t, note, label, was);
    refreshPads(t.id);
    return null;
  }

  function chokePeers(t, note, padEl) {
    if (!t) return;
    const cfg = getPadConfig(t.id, note);
    if (!cfg.chokeGroup) return;
    const key = String(t.id) + ':' + cfg.chokeGroup;
    const active = activeVoicesByChoke.get(key);
    if (active) {
      active.forEach((v) => {
        if (v.note === note) return;
        try { if (v.stop) v.stop(); } catch (_) {}
        if (v.padEl && v.padEl.classList) {
          v.padEl.classList.remove('hit');
          v.padEl.classList.remove('playing-hit');
        }
      });
      active.clear();
    }
    const bucket = active || new Set();
    bucket.add({ note, padEl, stop: null });
    activeVoicesByChoke.set(key, bucket);
  }

  /* Extract a single drum pad (its MIDI notes + sample path) onto its own new MIDI track */
  async function extractPadToTrack(t, note, opts) {
    if (!t) return null;
    const n = clamp(Math.round(note), 0, 127);
    const o = opts || {};
    const move = o.move !== false;
    const cfg = getPadConfig(t.id, n);
    const padLabel = cfg.name || defaultPadName(n);
    const newName = (t.name || 'Drums') + ' · ' + padLabel + ' (' + midiNoteLabel(n) + ')';
    const extractedClips = [];

    (t.clips || []).forEach((c) => {
      if (!c || c.kind !== 'midi' || !Array.isArray(c.notes)) return;
      const matching = c.notes.filter((ev) => Math.round(ev.pitch != null ? ev.pitch : ev.note) === n);
      if (!matching.length) return;
      extractedClips.push({
        id: 'extract-clip-' + (++extractSeq),
        name: (c.name || padLabel) + ' · ' + padLabel,
        kind: 'midi',
        start: Number(c.start) || 0,
        len: Math.max(0.5, Number(c.len) || 4),
        fadeIn: 0,
        fadeOut: 0,
        gainDb: 0,
        muted: false,
        real: false,
        notes: matching.map((ev, idx) => Object.assign({}, ev, { noteId: 'ex-' + extractSeq + '-' + idx })),
        notesLoaded: true,
      });
      if (move) {
        c.notes = c.notes.filter((ev) => Math.round(ev.pitch != null ? ev.pitch : ev.note) !== n);
      }
    });

    if (!extractedClips.length) {
      extractedClips.push({
        id: 'extract-clip-' + (++extractSeq),
        name: padLabel,
        kind: 'midi',
        start: 0,
        len: 4,
        fadeIn: 0,
        fadeOut: 0,
        gainDb: 0,
        muted: false,
        real: false,
        notes: [],
        notesLoaded: true,
      });
    }

    const samplerDev = {
      name: 'HypnoMix Simpler',
      uid: 'urn:hypnomix:simpler',
      pluginId: 'lv2:urn:hypnomix:simpler',
      kind: 'instrument',
      isInstrument: true,
      on: true,
      real: false,
      index: 0,
      samplePath: cfg.path || '',
      params: [
        { n: 'Mode', symbol: 'mode', v: 1, min: 0, max: 2 },
        { n: 'Start', symbol: 'start', v: 0, min: 0, max: 1 },
        { n: 'End', symbol: 'end', v: 1, min: 0, max: 1 },
        { n: 'Transpose', symbol: 'transpose', v: Math.round((cfg.tuneCents || 0) / 100), min: -48, max: 48 },
        { n: 'Detune', symbol: 'detune', v: Math.round((cfg.tuneCents || 0) % 100), min: -50, max: 50 },
      ],
    };

    const newTrack = {
      id: 'pad-track-' + (++extractSeq),
      name: newName,
      color: t.color || '#e0895d',
      kind: 'midi',
      isBus: false,
      real: false,
      clips: extractedClips,
      devices: [samplerDev],
      sends: [],
      faderDb: cfg.gainDb || 0,
      pan: cfg.pan || 0,
      mute: false,
      solo: false,
      arm: false,
      height: 64,
      extractedFrom: { trackId: t.id, note: n, padName: padLabel },
      meter: { l: -100, r: -100, pk: -100, pkT: 0, clip: false },
    };

    if (HX.S && HX.S.session && Array.isArray(HX.S.session.tracks)) {
      HX.S.session.tracks.push(newTrack);
    }

    if (HX.mcp && HX.mcp.connected) {
      const hasTool = (name) => (typeof HX.mcp.has === 'function' ? HX.mcp.has(name) : (Array.isArray(HX.mcp.tools) && HX.mcp.tools.includes(name)));
      if (hasTool('tracks_add')) {
        try {
          const res = await HX.mcp.call('tracks_add', { type: 'midi', count: 1, name: newName });
          const made = res && ((res.created && res.created.routes && res.created.routes[0]) || res.route || res.track);
          const id = res && (res.id || res.trackId || res.routeId || (res.ids && res.ids[0]) || (made && made.id));
          if (id) {
            newTrack.id = String(id);
            newTrack.real = true;
            if (hasTool('plugin_add_by_unique_id')) {
              const pRes = await HX.mcp.call('plugin_add_by_unique_id', { id: newTrack.id, uniqueId: 'urn:hypnomix:simpler', position: 0 });
              samplerDev.real = true;
              if (pRes && Number.isFinite(Number(pRes.pluginIndex))) samplerDev.index = Number(pRes.pluginIndex);
            } else if (hasTool('plugin_add_by_plugin_id')) {
              const pRes = await HX.mcp.call('plugin_add_by_plugin_id', { id: newTrack.id, pluginId: 'lv2:urn:hypnomix:simpler', position: 0 });
              samplerDev.real = true;
              if (pRes && Number.isFinite(Number(pRes.pluginIndex))) samplerDev.index = Number(pRes.pluginIndex);
            }
            if (cfg.path && hasTool('plugin_set_file')) {
              await HX.mcp.call('plugin_set_file', {
                id: newTrack.id,
                pluginIndex: samplerDev.index,
                property: 'urn:hypnomix:simpler:sample',
                path: cfg.path,
              });
            }
          }
        } catch (e) {
          if (HX.log) HX.log('err', 'extractPadToTrack · ' + (e && e.message ? e.message : String(e)));
        }
      }
    }

    if (HX.select) HX.select(newTrack.id, extractedClips[0] ? extractedClips[0].id : null);
    if (HX.emit) HX.emit('session-light');
    if (HX.toast) HX.toast('Extracted ' + padLabel + ' (' + midiNoteLabel(n) + ') to new track', 2600);
    return newTrack;
  }

  const DRUM_DEVICE_RE = /\b(a-fluidsynth|fluidsynth|sfizz|hx-sampler|mpe\s*sampler|kit\s*samples|\d+\/\d+\s*pads|drum\s*rack|drum\s*kit|drumkit)\b/i;
  const DRUM_TRACK_RE = /(^|[^a-z])(drums?|kit|kick|snare|hats?|hi-?hat|claps?|perc(ussion)?|toms?|cymbals?|beat|808)([^a-z]|$)/i;

  function isDrumDevice(d) {
    if (!d) return false;
    if (d.kind === 'drum_rack') return true;
    const text = [d.name || '', d.uid || '', d.uri || '', d.id || ''].join(' ');
    return DRUM_DEVICE_RE.test(text);
  }

  function isDrumTrack(t) {
    if (!t || t.kind !== 'midi') return false;
    if ((t.devices || []).some(isDrumDevice)) return true;
    if (t.role === 'drums' || t.drumRack) return true;
    if (HX.drumKit && typeof HX.drumKit.isDrums === 'function' && HX.drumKit.isDrums(t)) return true;
    return DRUM_TRACK_RE.test(t.name || '');
  }

  function velocityFromClick(e, el) {
    if (!e || !el || typeof e.clientY !== 'number' || typeof el.getBoundingClientRect !== 'function') {
      return DEFAULT_VELOCITY;
    }
    const r = el.getBoundingClientRect();
    if (!r || !(r.height > 0)) return DEFAULT_VELOCITY;
    const frac = 1 - Math.max(0, Math.min(1, (e.clientY - r.top) / r.height));
    return Math.max(1, Math.min(127, Math.round(24 + frac * 103)));
  }

  function getAudioContext() {
    if (typeof window === 'undefined') return null;
    const Ctor = window.AudioContext || window.webkitAudioContext;
    if (!Ctor) return null;
    // A closed context can never play again: drop it and build a fresh one.
    if (audioCtx && audioCtx.state === 'closed') audioCtx = null;
    if (!audioCtx) {
      try { audioCtx = new Ctor(); } catch (err) { return null; }
    }
    // Safari/iOS (15.6) reports 'interrupted' after a call, Siri or another app grabs audio; it needs
    // resume() just like 'suspended' or pad previews stay silent until reload.
    if (audioCtx && (audioCtx.state === 'suspended' || audioCtx.state === 'interrupted') && typeof audioCtx.resume === 'function') {
      try {
        const pr = audioCtx.resume();
        if (pr && typeof pr.catch === 'function') pr.catch(() => {});
      } catch (_) {}
    }
    return audioCtx;
  }

  function getNoiseBuffer(ctx) {
    if (noiseBuf && noiseBuf.sampleRate === ctx.sampleRate) return noiseBuf;
    const len = Math.floor(ctx.sampleRate * 0.5);
    const buf = ctx.createBuffer(1, len, ctx.sampleRate);
    const ch = buf.getChannelData(0);
    for (let i = 0; i < len; i++) ch[i] = Math.random() * 2 - 1;
    noiseBuf = buf;
    return buf;
  }

  /* Crisp zero-latency WebAudio drum/sample preview used when disconnected OR when the MIDI track is muted
     in favor of a rendered drum stem so clicking pads always produces immediate audible feedback. */
  function playWebAudioPad(pitch, velocity, padName) {
    const ctx = getAudioContext();
    if (!ctx) return false;
    const now = ctx.currentTime;
    const gainScale = Math.max(0.08, Math.min(1, (velocity || DEFAULT_VELOCITY) / 127)) * 0.42;
    const name = String(padName || '').toLowerCase();
    const gmSlot = 36 + (((Math.round(pitch) - 36) % 16 + 16) % 16);

    const out = ctx.createGain();
    out.gain.setValueAtTime(gainScale, now);
    out.connect(ctx.destination);

    if (/kick|bd|808/.test(name) || gmSlot === 36) {
      const osc = ctx.createOscillator();
      const env = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.setValueAtTime(155, now);
      osc.frequency.exponentialRampToValueAtTime(44, now + 0.11);
      env.gain.setValueAtTime(1, now);
      env.gain.exponentialRampToValueAtTime(0.001, now + 0.26);
      osc.connect(env); env.connect(out);
      osc.start(now); osc.stop(now + 0.27);
    } else if (/snare|sd/.test(name) || gmSlot === 38 || gmSlot === 40) {
      const osc = ctx.createOscillator();
      const oEnv = ctx.createGain();
      osc.type = 'triangle';
      osc.frequency.setValueAtTime(gmSlot === 40 ? 225 : 190, now);
      osc.frequency.exponentialRampToValueAtTime(110, now + 0.08);
      oEnv.gain.setValueAtTime(0.65, now);
      oEnv.gain.exponentialRampToValueAtTime(0.001, now + 0.14);
      osc.connect(oEnv); oEnv.connect(out);
      osc.start(now); osc.stop(now + 0.15);

      const nSrc = ctx.createBufferSource();
      nSrc.buffer = getNoiseBuffer(ctx);
      const hp = ctx.createBiquadFilter();
      hp.type = 'highpass';
      hp.frequency.setValueAtTime(1400, now);
      const nEnv = ctx.createGain();
      nEnv.gain.setValueAtTime(0.75, now);
      nEnv.gain.exponentialRampToValueAtTime(0.001, now + 0.19);
      nSrc.connect(hp); hp.connect(nEnv); nEnv.connect(out);
      nSrc.start(now); nSrc.stop(now + 0.2);
    } else if (/clap|cp/.test(name) || gmSlot === 39) {
      const nSrc = ctx.createBufferSource();
      nSrc.buffer = getNoiseBuffer(ctx);
      const bp = ctx.createBiquadFilter();
      bp.type = 'bandpass';
      bp.frequency.setValueAtTime(1350, now);
      bp.Q.setValueAtTime(2.0, now);
      const nEnv = ctx.createGain();
      nEnv.gain.setValueAtTime(0.85, now);
      nEnv.gain.setValueAtTime(0.25, now + 0.01);
      nEnv.gain.setValueAtTime(0.8, now + 0.014);
      nEnv.gain.setValueAtTime(0.25, now + 0.024);
      nEnv.gain.setValueAtTime(0.75, now + 0.028);
      nEnv.gain.exponentialRampToValueAtTime(0.001, now + 0.19);
      nSrc.connect(bp); bp.connect(nEnv); nEnv.connect(out);
      nSrc.start(now); nSrc.stop(now + 0.2);
    } else if (/hat|hh|cymbal|crash|ride/.test(name) || gmSlot === 42 || gmSlot === 44 || gmSlot === 46 || gmSlot === 49 || gmSlot === 51) {
      const isLong = /open|crash|ride/.test(name) || gmSlot === 46 || gmSlot === 49 || gmSlot === 51;
      const dur = (gmSlot === 49 || gmSlot === 51 || /crash|ride/.test(name)) ? 0.38 : (isLong ? 0.26 : 0.065);
      const nSrc = ctx.createBufferSource();
      nSrc.buffer = getNoiseBuffer(ctx);
      const hp = ctx.createBiquadFilter();
      hp.type = 'highpass';
      hp.frequency.setValueAtTime(isLong ? 5600 : 7400, now);
      const nEnv = ctx.createGain();
      nEnv.gain.setValueAtTime(0.7, now);
      nEnv.gain.exponentialRampToValueAtTime(0.001, now + dur);
      nSrc.connect(hp); hp.connect(nEnv); nEnv.connect(out);
      nSrc.start(now); nSrc.stop(now + dur + 0.01);
    } else if (/stick|rim|clave/.test(name) || gmSlot === 37) {
      const osc = ctx.createOscillator();
      const env = ctx.createGain();
      osc.type = 'triangle';
      osc.frequency.setValueAtTime(880, now);
      osc.frequency.exponentialRampToValueAtTime(390, now + 0.03);
      env.gain.setValueAtTime(0.85, now);
      env.gain.exponentialRampToValueAtTime(0.001, now + 0.065);
      osc.connect(env); env.connect(out);
      osc.start(now); osc.stop(now + 0.07);
    } else if (/tom/.test(name) || gmSlot === 41 || gmSlot === 43 || gmSlot === 45 || gmSlot === 47 || gmSlot === 48 || gmSlot === 50) {
      const baseFreq = 85 + Math.max(0, gmSlot - 41) * 16;
      const osc = ctx.createOscillator();
      const env = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.setValueAtTime(baseFreq * 1.45, now);
      osc.frequency.exponentialRampToValueAtTime(baseFreq, now + 0.11);
      env.gain.setValueAtTime(0.9, now);
      env.gain.exponentialRampToValueAtTime(0.001, now + 0.22);
      osc.connect(env); env.connect(out);
      osc.start(now); osc.stop(now + 0.23);
    } else {
      const freq = 440 * Math.pow(2, (Math.max(24, Math.min(96, pitch)) - 69) / 12);
      const osc = ctx.createOscillator();
      const env = ctx.createGain();
      osc.type = 'triangle';
      osc.frequency.setValueAtTime(freq, now);
      env.gain.setValueAtTime(0.75, now);
      env.gain.exponentialRampToValueAtTime(0.001, now + 0.22);
      osc.connect(env); env.connect(out);
      osc.start(now); osc.stop(now + 0.23);
    }
    return true;
  }

  function isTrackSilencedInEngine(t) {
    if (!t) return false;
    if (t.mute) return true;
    const list = (HX.allTracks && HX.allTracks()) || (HX.S && HX.S.session && HX.S.session.tracks) || [];
    if (!t.solo && Array.isArray(list) && list.some((x) => x && x.id !== t.id && !x.isMaster && x.solo)) {
      return true;
    }
    return false;
  }

  function previewPad(trackId, note, velocity, trackObj, padName) {
    if (!Number.isFinite(Number(note))) return Promise.resolve(null);   // missing pad / bad descriptor: nothing to play
    const clampedNote = clamp(Math.round(Number(note)), 0, 127);
    const vel = clamp(Math.round(velocity == null ? DEFAULT_VELOCITY : Number(velocity)), 1, 127) || DEFAULT_VELOCITY;
    const args = {
      track_id: String(trackId),
      note: clampedNote,
      velocity: vel,
      duration_ms: PREVIEW_DURATION_MS,
      channel: DRUM_CHANNEL,
    };
    const t = trackObj || (HX.track && HX.track(trackId)) || null;
    if (HX.mcp && HX.mcp.connected) {
      const hasPreview = typeof HX.mcp.has === 'function'
        ? HX.mcp.has('midi_note_preview')
        : Array.isArray(HX.mcp.tools) && HX.mcp.tools.includes('midi_note_preview');
      if (hasPreview) {
        if ((t && t.real === false) || isTrackSilencedInEngine(t)) {
          playWebAudioPad(clampedNote, vel, padName);
        }
        return HX.mcp.call('midi_note_preview', args, { quiet: true }).catch(() => {
          playWebAudioPad(clampedNote, vel, padName);
          return null;
        });
      }
      playWebAudioPad(clampedNote, vel, padName);
      return Promise.resolve(null);
    }
    playWebAudioPad(clampedNote, vel, padName);
    if (HX.log) HX.log('mock', 'midi_note_preview ' + JSON.stringify(args));
    return Promise.resolve(args);
  }

  function triggerPad(t, note, velocity, padEl, padName) {
    if (!t || !Number.isFinite(Number(note))) return Promise.resolve(null);
    const velRaw = Math.round(velocity == null ? DEFAULT_VELOCITY : Number(velocity));
    const vel = Number.isFinite(velRaw) ? Math.max(1, Math.min(127, velRaw)) : DEFAULT_VELOCITY;
    chokePeers(t, note, padEl);
    if (padEl) {
      padEl.classList.add('hit');
      if (padEl.style && typeof padEl.style.setProperty === 'function') {
        padEl.style.setProperty('--vel', (vel / 127).toFixed(2));
      }
      clearTimeout(padEl._flashTimer);
      padEl._flashTimer = setTimeout(() => {
        padEl.classList.remove('hit');
      }, FLASH_MS);
    }
    if (!isAudible(t.id, note)) return Promise.resolve(null);
    const info = PAD_BY_NOTE.get(note);
    return previewPad(t.id, note, vel, t, padName || (info && info.name) || '');
  }

  function collectTrackClipPitches(t) {
    const pitches = new Set();
    if (!t || !Array.isArray(t.clips)) return [];
    t.clips.forEach((c) => {
      if (!c || c.mute || !Array.isArray(c.notes)) return;
      c.notes.forEach((n) => {
        if (!n) return;
        const p = Math.round(n.pitch != null ? n.pitch : (n.note != null ? n.note : -1));
        if (p >= 0 && p <= 127) pitches.add(p);
      });
    });
    return Array.from(pitches).sort((a, b) => a - b);
  }

  /* Maps 16 MPC-order slots (top row base+12..base+15, bottom row base..base+3) to { note, label, name }.
     When st.bank is 0..7, displays that 16-pad bank out of the 128-pad (C-2..G8) grid.
     When st.bank is -1 (default), displays GM 36..51 (or custom/clip octave mapping). */
  function computePadDescriptors(t) {
    const st = t ? getState(t.id) : { bank: -1 };
    if (st.bank >= 0 && st.bank < BANK_COUNT) {
      const base = st.bank * PADS_PER_BANK;
      const mpcOffsets = [12, 13, 14, 15, 8, 9, 10, 11, 4, 5, 6, 7, 0, 1, 2, 3];
      return mpcOffsets.map((off) => {
        const pitch = base + off;
        const cfg = t ? getPadConfig(t.id, pitch) : null;
        const gm = PAD_BY_NOTE.get(pitch);
        return {
          note: pitch,
          label: midiNoteLabel(pitch),
          name: (cfg && cfg.name) || (gm && gm.name) || ('Pad ' + (pitch + 1)),
        };
      });
    }
    if (t && t.drumRack && Array.isArray(t.drumRack.pads) && t.drumRack.pads.length) {
      const customBySlot = new Map();
      t.drumRack.pads.slice(0, 16).forEach((cp, idx) => {
        const gmBase = 36 + idx;
        const pitch = Math.max(0, Math.min(127, Math.round(cp.pitch != null ? cp.pitch : (cp.note != null ? cp.note : gmBase))));
        customBySlot.set(gmBase, {
          note: pitch,
          label: cp.label || midiNoteLabel(pitch),
          name: cp.name || (PAD_BY_NOTE.get(gmBase) || {}).name || ('Pad ' + (idx + 1)),
        });
      });
      return GRID_ORDER.map((gmNote) => customBySlot.get(gmNote) || Object.assign({}, PAD_BY_NOTE.get(gmNote)));
    }
    const distinct = collectTrackClipPitches(t);
    const anyInGm = distinct.some((p) => p >= 36 && p <= 51);
    if (!distinct.length || anyInGm) {
      return GRID_ORDER.map((gmNote) => {
        const cfg = st.padCfg && st.padCfg.get(gmNote);      /* a kit's own name, known once its sounds are read */
        return Object.assign({}, PAD_BY_NOTE.get(gmNote), cfg && cfg.name ? { name: cfg.name } : null);
      });
    }
    const minP = distinct[0];
    const bankBase = Math.max(0, Math.min(112, Math.floor(minP / 12) * 12));
    const slotMap = new Map();
    for (let i = 0; i < 16; i++) {
      const gmNote = 36 + i;
      const pitch = bankBase + i;
      const gmInfo = PAD_BY_NOTE.get(gmNote);
      slotMap.set(gmNote, {
        note: pitch,
        label: midiNoteLabel(pitch),
        name: gmInfo ? gmInfo.name : ('Sample ' + (i + 1)),
      });
    }
    /* Ensure any out-of-window distinct pitches on the track also get a dedicated pad */
    const mappedPitches = new Set(Array.from(slotMap.values()).map((v) => v.note));
    const extras = distinct.filter((p) => !mappedPitches.has(p));
    if (extras.length) {
      let ei = 0;
      for (let i = 0; i < 16 && ei < extras.length; i++) {
        const gmNote = 36 + i;
        const cur = slotMap.get(gmNote);
        if (!distinct.includes(cur.note)) {
          const p = extras[ei++];
          slotMap.set(gmNote, { note: p, label: midiNoteLabel(p), name: cur.name });
        }
      }
    }
    return GRID_ORDER.map((gmNote) => slotMap.get(gmNote));
  }

  function ensureTrackMidiNotesLoaded(t, onLoaded) {
    if (!t || !Array.isArray(t.clips) || typeof HX.loadClipNotes !== 'function') return;
    const pending = [];
    t.clips.forEach((c) => {
      if (c && c.real && c.kind === 'midi' && !c.notesLoaded && !c.loading) {
        const pr = HX.loadClipNotes(c);
        if (pr && typeof pr.then === 'function') pending.push(pr);
      }
    });
    if (pending.length && typeof onLoaded === 'function') {
      Promise.all(pending).then(() => onLoaded()).catch(() => {});
    }
  }

  function buildGrid(t) {
    hydratePadConfigsFromSampler(t);
    const wrap = h('div.drum-rack', { 'data-track-id': String(t.id), 'aria-label': 'Drum Rack 128-pad 8-bank grid' });
    const grid = h('div.dr-grid');
    const slots = [];
    const byPitch = new Map();
    const st = getState(t.id);

    /* ── 8-Bank Selector (128 pads C-2..G8 + GM quick view) ── */
    const bankBtns = [];
    const bankBar = h('div.dr-banks', {
      style: { display: 'flex', flexWrap: 'wrap', gap: '3px', marginBottom: '4px', alignItems: 'center' },
      'aria-label': 'Drum Rack 8-bank selector (128 pads)',
    });
    function syncBankBtns() {
      bankBtns.forEach((b) => {
        const on = b._bankIdx === st.bank;
        b.classList.toggle('on', on);
        b.setAttribute('aria-pressed', String(on));
      });
    }
    const gmBtn = h('button.dr-bank-btn', {
      type: 'button',
      'data-bank': 'gm',
      'aria-pressed': String(st.bank === -1),
      'data-info': 'GM Drum Map (C1–D#2, MIDI 36–51)',
      style: { fontSize: '9.5px', padding: '1px 5px', borderRadius: '3px', cursor: 'pointer' },
      onclick: (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        setBank(t.id, -1);
        syncBankBtns();
        refreshDescriptorsInPlace();
      },
    }, 'GM');
    gmBtn._bankIdx = -1;
    bankBtns.push(gmBtn);
    bankBar.append(gmBtn);
    PAD_BANKS.forEach((bk) => {
      const b = h('button.dr-bank-btn', {
        type: 'button',
        'data-bank': String(bk.index),
        'aria-pressed': String(st.bank === bk.index),
        'data-info': 'Bank ' + (bk.index + 1) + ' (' + bk.label + ', MIDI ' + bk.start + '–' + bk.end + ')',
        style: { fontSize: '9.5px', padding: '1px 4px', borderRadius: '3px', cursor: 'pointer' },
        onclick: (e) => {
          if (e && e.stopPropagation) e.stopPropagation();
          setBank(t.id, bk.index);
          syncBankBtns();
          refreshDescriptorsInPlace();
        },
      }, bk.shortLabel);
      b._bankIdx = bk.index;
      bankBtns.push(b);
      bankBar.append(b);
    });
    syncBankBtns();

    /* ── Selected-Pad Inspector (Choke Group 1..16, Gain dB, Pan, Tune, Extract Pad → Track) ── */
    const inspTitle = h('span.dr-insp-title', { style: { fontWeight: '600', fontSize: '10px' } }, '');
    const chokeSel = h('select.dr-insp-choke', {
      'aria-label': 'Pad Choke Group',
      'data-info': 'Choke Group (Off, 1–16): triggering any pad cuts other pads in the same group',
      style: { fontSize: '10px', padding: '1px 3px' },
    },
      h('option', { value: '0' }, 'Choke: Off'),
      ...Array.from({ length: 16 }, (_, i) => h('option', { value: String(i + 1) }, 'Choke ' + (i + 1))));
    const gainInp = h('input.dr-insp-gain', {
      type: 'range', min: '-36', max: '12', step: '0.5', value: '0',
      'aria-label': 'Pad Gain dB',
      style: { width: '56px' },
    });
    const gainVal = h('span.mono', { style: { fontSize: '9.5px', minWidth: '34px' } }, '0 dB');
    const panInp = h('input.dr-insp-pan', {
      type: 'range', min: '-1', max: '1', step: '0.05', value: '0',
      'aria-label': 'Pad Pan',
      style: { width: '48px' },
    });
    const panVal = h('span.mono', { style: { fontSize: '9.5px', minWidth: '24px' } }, 'C');
    const tuneInp = h('input.dr-insp-tune', {
      type: 'range', min: '-2400', max: '2400', step: '10', value: '0',
      'aria-label': 'Pad Tune cents',
      style: { width: '52px' },
    });
    const tuneVal = h('span.mono', { style: { fontSize: '9.5px', minWidth: '34px' } }, '0 ct');
    const extractBtn = h('button.dr-extract-btn', {
      type: 'button',
      'data-info': 'Extract selected pad notes & sample to a dedicated MIDI track',
      style: { fontSize: '9.5px', padding: '1px 6px', borderRadius: '3px', cursor: 'pointer' },
      onclick: (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        extractPadToTrack(t, st.selectedNote);
      },
    }, 'Extract → Track');

    function syncInspector() {
      const cfg = getPadConfig(t.id, st.selectedNote);
      inspTitle.textContent = (cfg.name || defaultPadName(st.selectedNote)) + ' (' + midiNoteLabel(st.selectedNote) + ')';
      chokeSel.value = String(cfg.chokeGroup || 0);
      gainInp.value = String(cfg.gainDb || 0);
      gainVal.textContent = (cfg.gainDb >= 0 ? '+' : '') + Number(cfg.gainDb || 0).toFixed(1) + ' dB';
      panInp.value = String(cfg.pan || 0);
      panVal.textContent = Math.abs(cfg.pan || 0) < 0.03 ? 'C' : (cfg.pan < 0 ? 'L' + Math.round(-cfg.pan * 100) : 'R' + Math.round(cfg.pan * 100));
      tuneInp.value = String(cfg.tuneCents || 0);
      tuneVal.textContent = (cfg.tuneCents >= 0 ? '+' : '') + Math.round(cfg.tuneCents || 0) + ' ct';
    }
    const padName = () => getPadConfig(t.id, st.selectedNote).name || defaultPadName(st.selectedNote);
    chokeSel.addEventListener('change', () => {
      const note = st.selectedNote, chokeGroup = Number(chokeSel.value) || 0;
      padStep(t, note, padName() + ' choke group', () => setPadParam(t, note, { chokeGroup }));
      syncInspector();
    });
    [[gainInp, 'gainDb', ' gain'], [panInp, 'pan', ' pan'], [tuneInp, 'tuneCents', ' tune']].forEach(([inp, field, word]) => {
      let held = null;                                   /* the pad as it was when the drag began */
      inp.addEventListener('input', () => {
        if (padBlocked()) return syncInspector();
        const note = st.selectedNote;
        if (!held && !zonesReady(t)) held = { note, was: padNow(t, note) };
        setPadParam(t, note, { [field]: Number(inp.value) || 0 });
        syncInspector();
      });
      inp.addEventListener('change', () => {
        if (held) recordPad(t, held.note, padName() + word, held.was);
        held = null;
      });
    });
    const inspBar = h('div.dr-insp', {
      style: { display: 'flex', flexWrap: 'wrap', gap: '5px', alignItems: 'center', marginTop: '5px', padding: '4px 5px', borderRadius: '4px', background: 'rgba(15,17,22,0.5)', fontSize: '10px' },
    },
      inspTitle,
      chokeSel,
      h('span', null, 'Gain'), gainInp, gainVal,
      h('span', null, 'Pan'), panInp, panVal,
      h('span', null, 'Tune'), tuneInp, tuneVal,
      extractBtn);

    function syncPadClasses() {
      const curSt = getState(t.id);
      const anySolo = curSt.soloed.size > 0;
      slots.forEach((refs) => {
        const note = refs.info.note;
        const muted = curSt.muted.has(note);
        const soloed = curSt.soloed.has(note);
        const dim = muted || (anySolo && !soloed);
        refs.pad.classList.toggle('muted', muted);
        refs.pad.classList.toggle('soloed', soloed);
        refs.pad.classList.toggle('dim', dim);
        refs.pad.classList.toggle('selected', curSt.selectedNote === note);
        refs.mBtn.classList.toggle('on', muted);
        refs.mBtn.setAttribute('aria-pressed', String(muted));
        refs.sBtn.classList.toggle('on', soloed);
        refs.sBtn.setAttribute('aria-pressed', String(soloed));
      });
    }

    function rebuildPitchIndex() {
      byPitch.clear();
      slots.forEach((refs) => {
        byPitch.set(refs.info.note, refs);
      });
    }

    function resolvePadForPitch(pitch) {
      const exact = byPitch.get(pitch);
      if (exact) return exact;
      if (!slots.length) return null;
      /* Octave-fold fallback into the mounted 16-pad bank so any MIDI note lights up a pad */
      let minNote = 127;
      slots.forEach((s) => { if (s.info.note < minNote) minNote = s.info.note; });
      const folded = minNote + (((pitch - minNote) % 16 + 16) % 16);
      if (byPitch.has(folded)) return byPitch.get(folded);
      const octFolded = minNote + (((pitch - minNote) % 12 + 12) % 12);
      return byPitch.get(octFolded) || slots[pitch % slots.length] || null;
    }

    const descriptors = computePadDescriptors(t);
    descriptors.forEach((info) => {
      const slotRef = { info: Object.assign({}, info), pad: null, mBtn: null, sBtn: null, noteSpan: null, nameEl: null };
      const noteSpan = h('span.dr-note', null, slotRef.info.label);
      const nameEl = h('div.dr-name', null, slotRef.info.name);
      const mBtn = h('button.dr-btn.dr-m', {
        type: 'button',
        'aria-label': 'Mute ' + slotRef.info.name,
        'aria-pressed': 'false',
        'data-info': 'Mute ' + slotRef.info.name + ' (' + slotRef.info.label + ')',
        onclick: (e) => {
          if (e && e.stopPropagation) e.stopPropagation();
          const note = slotRef.info.note, off = getState(t.id).muted.has(note);
          padStep(t, note, (off ? 'Unmute ' : 'Mute ') + slotRef.info.name, () => toggleMute(t.id, note, t));
          syncPadClasses();
        },
      }, 'M');
      mBtn.addEventListener('pointerdown', (e) => { if (e && e.stopPropagation) e.stopPropagation(); });

      const sBtn = h('button.dr-btn.dr-s', {
        type: 'button',
        'aria-label': 'Solo ' + slotRef.info.name,
        'aria-pressed': 'false',
        'data-info': 'Solo ' + slotRef.info.name + ' (' + slotRef.info.label + ')',
        onclick: (e) => {
          if (e && e.stopPropagation) e.stopPropagation();
          const note = slotRef.info.note, off = getState(t.id).soloed.has(note);
          padStep(t, note, (off ? 'Unsolo ' : 'Solo ') + slotRef.info.name, () => toggleSolo(t.id, note, t));
          syncPadClasses();
        },
      }, 'S');
      sBtn.addEventListener('pointerdown', (e) => { if (e && e.stopPropagation) e.stopPropagation(); });

      const pad = h('div.dr-pad', {
        role: 'button',
        tabindex: '0',
        'data-note': String(slotRef.info.note),
        'data-pitch': String(slotRef.info.note),
        'aria-label': slotRef.info.name + ' (' + slotRef.info.label + ')',
        'data-info': slotRef.info.name + ' · ' + slotRef.info.label + ' (MIDI ' + slotRef.info.note + ') · click higher for louder, lower for softer',
      },
        h('div.dr-pad-top', null, noteSpan, h('div.dr-ctl', null, mBtn, sBtn)),
        nameEl);

      function selectAndTrigger(e, velOverride) {
        st.selectedNote = slotRef.info.note;
        syncPadClasses();
        syncInspector();
        const vel = velOverride != null ? velOverride : velocityFromClick(e, pad);
        triggerPad(t, slotRef.info.note, vel, pad, slotRef.info.name);
      }

      pad.addEventListener('pointerdown', (e) => {
        if (e && typeof e.button === 'number' && e.button !== 0) return;
        if (e && e.target && typeof e.target.closest === 'function' && e.target.closest('.dr-btn')) return;
        pad._lastPointerTriggerAt = Date.now();
        selectAndTrigger(e);
      });
      pad.addEventListener('click', (e) => {
        if (e && e.target && typeof e.target.closest === 'function' && e.target.closest('.dr-btn')) return;
        if (pad._lastPointerTriggerAt && (Date.now() - pad._lastPointerTriggerAt) < 450) {
          pad._lastPointerTriggerAt = 0;
          return;
        }
        selectAndTrigger(e);
      });
      pad.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          selectAndTrigger(e, DEFAULT_VELOCITY);
        }
      });

      slotRef.pad = pad;
      slotRef.mBtn = mBtn;
      slotRef.sBtn = sBtn;
      slotRef.noteSpan = noteSpan;
      slotRef.nameEl = nameEl;
      slots.push(slotRef);
      grid.append(pad);
    });

    function refreshDescriptorsInPlace() {
      const updated = computePadDescriptors(t);
      let changed = false;
      updated.forEach((nextInfo, i) => {
        const ref = slots[i];
        if (!ref || !nextInfo) return;
        if (ref.info.note === nextInfo.note && ref.info.label === nextInfo.label && ref.info.name === nextInfo.name) return;
        ref.info = Object.assign({}, nextInfo);
        ref.pad.setAttribute('data-note', String(nextInfo.note));
        ref.pad.setAttribute('data-pitch', String(nextInfo.note));
        ref.pad.setAttribute('aria-label', nextInfo.name + ' (' + nextInfo.label + ')');
        ref.pad.setAttribute('data-info', nextInfo.name + ' · ' + nextInfo.label + ' (MIDI ' + nextInfo.note + ') · click higher for louder, lower for softer');
        [[ref.mBtn, 'Mute '], [ref.sBtn, 'Solo ']].forEach(([b, does]) => {
          if (!b) return;
          b.setAttribute('aria-label', does + nextInfo.name);
          b.setAttribute('data-info', does + nextInfo.name + ' (' + nextInfo.label + ')');
        });
        if (ref.noteSpan) ref.noteSpan.textContent = nextInfo.label;
        if (ref.nameEl) ref.nameEl.textContent = nextInfo.name;
        changed = true;
      });
      if (changed) {
        rebuildPitchIndex();
        syncPadClasses();
        syncInspector();
      }
    }

    rebuildPitchIndex();
    syncPadClasses();
    syncInspector();
    wrap.append(bankBar, grid, inspBar);

    const rackEntry = {
      wrap,
      track: t,
      slots,
      resolvePadForPitch,
      refreshDescriptorsInPlace,
      refresh: () => { syncPadClasses(); syncInspector(); },
    };
    mountedRacks.forEach((old) => {
      if (old.wrap && old.wrap.isConnected === false) mountedRacks.delete(old);
    });
    mountedRacks.add(rackEntry);
    ensureTrackMidiNotesLoaded(t, refreshDescriptorsInPlace);
    const wait = zonesReady(t);
    if (wait) wait.then((ok) => { if (ok) { refreshDescriptorsInPlace(); syncPadClasses(); syncInspector(); } });

    return wrap;
  }

  function clearAllPlayingHits() {
    if (!hadPlayingHits) return;
    mountedRacks.forEach((entry) => {
      if (entry.wrap && entry.wrap.isConnected === false) {
        mountedRacks.delete(entry);
        return;
      }
      entry.slots.forEach((ref) => {
        if (ref.pad.classList.contains('playing-hit')) {
          ref.pad.classList.remove('playing-hit');
          if (ref.pad.style && typeof ref.pad.style.removeProperty === 'function') {
            ref.pad.style.removeProperty('--hit-vel');
          }
        }
      });
    });
    hadPlayingHits = false;
  }

  function syncPlaybackFrame() {
    if (!mountedRacks.size) return;
    const playing = !!(HX.T && HX.T.playing);
    if (!playing) {
      clearAllPlayingHits();
      return;
    }
    if (HX.S && HX.S.ui) {
      if (HX.S.ui.bottom && HX.S.ui.bottom !== 'devices') {
        clearAllPlayingHits();
        return;
      }
      if (HX.S.ui.view && HX.S.ui.view !== 'arrange' && HX.S.ui.view !== 'daw') {
        clearAllPlayingHits();
        return;
      }
    }
    const pos = typeof HX.pos === 'function' ? HX.pos() : (HX.T && typeof HX.T.beat === 'number' ? HX.T.beat : 0);
    let anyActive = false;

    mountedRacks.forEach((entry) => {
      if (entry.wrap && entry.wrap.isConnected === false) {
        mountedRacks.delete(entry);
        return;
      }
      const t = entry.track;
      if (!t || !Array.isArray(t.clips)) return;
      const activePads = new Map();

      for (let ci = 0; ci < t.clips.length; ci++) {
        const c = t.clips[ci];
        if (!c || c.mute || c.disabled) continue;
        if (c.real && c.kind === 'midi' && !c.notesLoaded && !c.loading && typeof HX.loadClipNotes === 'function') {
          HX.loadClipNotes(c).then(() => entry.refreshDescriptorsInPlace()).catch(() => {});
          continue;
        }
        const notes = c.notes;
        if (!Array.isArray(notes) || !notes.length) continue;
        const start = Number(c.start) || 0;
        const len = Number(c.len) || 0;
        if (pos < start) continue;
        if (len > 0 && pos >= start + len) continue;
        let rel = pos - start;
        const loopSpan = Number(c.loopLen) || (c.loop && Number(c.srcLen) > 0 ? Number(c.srcLen) : 0);
        if (c.loop && loopSpan > 0) {
          rel = ((rel % loopSpan) + loopSpan) % loopSpan;
        }
        for (let ni = 0; ni < notes.length; ni++) {
          const n = notes[ni];
          if (!n || n.muted) continue;
          const nb = n.t != null ? Number(n.t) : (n.b != null ? Number(n.b) : Number(n.startRegionBeats));
          if (!Number.isFinite(nb)) continue;
          const rawDur = n.len != null ? Number(n.len) : (n.d != null ? Number(n.d) : Number(n.lengthBeats));
          const nd = Math.max(0.08, Number.isFinite(rawDur) && rawDur > 0 ? rawDur : 0.12);
          if (rel >= nb && rel < nb + nd) {
            const pitch = Math.round(n.pitch != null ? n.pitch : (n.note != null ? n.note : -1));
            if (pitch < 0 || pitch > 127) continue;
            const slotRef = entry.resolvePadForPitch(pitch);
            if (!slotRef || !isAudible(t.id, slotRef.info.note)) continue;
            const vel = Math.max(1, Math.min(127, Math.round(n.vel != null ? n.vel : (n.velocity != null ? n.velocity : 100))));
            const prev = activePads.get(slotRef.pad) || 0;
            if (vel > prev) activePads.set(slotRef.pad, vel);
          }
        }
      }

      for (let si = 0; si < entry.slots.length; si++) {
        const padEl = entry.slots[si].pad;
        const hitVel = activePads.get(padEl);
        if (hitVel) {
          anyActive = true;
          if (!padEl.classList.contains('playing-hit')) padEl.classList.add('playing-hit');
          if (padEl.style && typeof padEl.style.setProperty === 'function') {
            padEl.style.setProperty('--hit-vel', (hitVel / 127).toFixed(2));
          }
        } else if (padEl.classList.contains('playing-hit')) {
          padEl.classList.remove('playing-hit');
          if (padEl.style && typeof padEl.style.removeProperty === 'function') {
            padEl.style.removeProperty('--hit-vel');
          }
        }
      }
    });

    hadPlayingHits = anyActive;
  }

  if (typeof HX.onFrame === 'function') {
    HX.onFrame(syncPlaybackFrame);
  }
  if (typeof HX.on === 'function') {
    HX.on('transport', () => {
      if (!(HX.T && HX.T.playing)) clearAllPlayingHits();
    });
    HX.on('midiNotes', () => {
      mountedRacks.forEach((entry) => {
        if (entry.wrap && entry.wrap.isConnected === false) mountedRacks.delete(entry);
        else entry.refreshDescriptorsInPlace();
      });
    });
  }

  function decorate(t, d, body) {
    if (!t || !body || t.kind !== 'midi' || !isDrumDevice(d)) return null;
    const grid = buildGrid(t);
    if (typeof body.prepend === 'function') body.prepend(grid);
    else body.append(grid);
    return grid;
  }

  function buildCard(t) {
    const el = h('div.dev.drum-rack-dev', { 'data-drum-rack': String(t.id) });
    const title = h('div.dev-t', null,
      h('b', null, 'Drum Rack'),
      h('small', null, '128 Pads · C-2–G8'));
    const body = h('div.dev-b');
    body.append(buildGrid(t));
    el.append(title, body);
    return el;
  }

  HX.drumRack = {
    GM_PADS,
    GRID_ORDER,
    PAD_BANKS,
    TOTAL_PADS,
    BANK_COUNT,
    PADS_PER_BANK,
    SAMPLER_ZONES_URI,
    FLASH_MS,
    DRUM_CHANNEL,
    midiNoteLabel,
    isDrumDevice,
    isDrumTrack,
    getState,
    getPadConfig,
    setPadParam,
    setBank,
    isAudible,
    toggleMute,
    toggleSolo,
    syncSamplerZonesForTrack,
    zonesChanged: (t) => { hydratePadConfigsFromSampler(t); refreshPads(t.id); },
    extractPadToTrack,
    velocityFromClick,
    previewPad,
    triggerPad,
    syncPlaybackFrame,
    buildGrid,
    buildCard,
    decorate,
  };
})();
