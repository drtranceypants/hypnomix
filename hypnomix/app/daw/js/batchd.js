/* HypnoMix · Studio batch D controls:
   1. Click and count-in (transport_set_click, transport_set_count_in, transport_get_state).
   2. Piano roll note add (midi_note_edit with add list) and key/note preview (midi_note_preview).
   3. Audio region reverse (region_reverse) and slip (region_slip) in the region menu and clip detail.
   4. Session templates: Save as template (session_save_template) and New from template (session_list_templates + /api/daw/new).
   Every control is gated on its engine tool in HX.mcp.tools (hidden on an older 0.2.0 engine; shown in the mock). */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;
  const H = (HX.opHandlers = HX.opHandlers || {});
  const B = (HX.batchd = {});

  B.hasTool = (name) => (HX.mcp.connected ? HX.mcp.tools.includes(name) : true);
  B.canClick = () => B.hasTool('transport_set_click');
  B.canCountIn = () => B.hasTool('transport_set_count_in');
  B.canAddNotes = () => B.hasTool('midi_note_edit') && B.hasTool('midi_note_preview');
  B.canPreviewNote = () => B.hasTool('midi_note_preview');
  B.canReverse = () => B.hasTool('region_reverse');
  B.canSlip = () => B.hasTool('region_slip');
  B.canSaveTemplate = () => B.hasTool('session_save_template');
  B.canListTemplates = () => B.hasTool('session_list_templates');

  /* ── 1. Click and count-in ── */
  const T = HX.T || (HX.T = {});
  if (T.clickGainDb == null) T.clickGainDb = -12;
  if (T.clickRecordOnly == null) T.clickRecordOnly = false;
  if (T.clickEmphasis == null) T.clickEmphasis = true;
  if (T.countInBars == null) T.countInBars = 0;

  let clickPop = null, countSel = null, topCountSel = null, clickBtn = null;
  const closeClickPop = () => { if (clickPop) { clickPop.remove(); clickPop = null; } };

  B.applyTransportState = function (s) {
    if (!s || typeof s !== 'object') return;
    let changed = false;
    if (typeof s.clickEnabled === 'boolean' && s.clickEnabled !== T.metro) { T.metro = s.clickEnabled; changed = true; }
    if (typeof s.clickGainDb === 'number' && isFinite(s.clickGainDb) && s.clickGainDb !== T.clickGainDb) { T.clickGainDb = s.clickGainDb; changed = true; }
    if (typeof s.clickRecordOnly === 'boolean' && s.clickRecordOnly !== T.clickRecordOnly) { T.clickRecordOnly = s.clickRecordOnly; changed = true; }
    if (typeof s.clickEmphasis === 'boolean' && s.clickEmphasis !== T.clickEmphasis) { T.clickEmphasis = s.clickEmphasis; changed = true; }
    if (typeof s.countInBars === 'number' && isFinite(s.countInBars) && s.countInBars >= 0 && s.countInBars !== T.countInBars) { T.countInBars = s.countInBars; changed = true; }
    B.syncTransport();
    if (changed && HX.emit) HX.emit('transport');
  };

  /* a click or count-in setting the engine refused (or never answered) goes back to what it was: with the meter poll
     on, nothing else reads these back, so the button used to stay lit over a click that is off. Only a value this
     call set is put back, so a newer change made meanwhile is kept. */
  function putBack(before, set) {
    let any = false;
    Object.keys(set).forEach((k) => { if (T[k] === set[k] && T[k] !== before[k]) { T[k] = before[k]; any = true; } });
    if (any) { if (HX.emit) HX.emit('transport'); B.syncTransport(); }
    return any;
  }

  B.setClick = async function (patch) {
    const before = { metro: T.metro, clickGainDb: T.clickGainDb, clickRecordOnly: T.clickRecordOnly, clickEmphasis: T.clickEmphasis };
    const args = {};
    if (typeof patch.enabled === 'boolean') { args.enabled = patch.enabled; T.metro = patch.enabled; }
    if (typeof patch.gain_db === 'number' && isFinite(patch.gain_db)) {
      const g = Math.max(-40, Math.min(6, Math.round(patch.gain_db * 10) / 10));
      args.gain_db = g; T.clickGainDb = g;
    }
    if (typeof patch.record_only === 'boolean') { args.record_only = patch.record_only; T.clickRecordOnly = patch.record_only; }
    if (typeof patch.emphasis === 'boolean') { args.emphasis = patch.emphasis; T.clickEmphasis = patch.emphasis; }
    if (!Object.keys(args).length) return null;
    if (HX.emit) HX.emit('transport');
    B.syncTransport();
    if (HX.mcp.connected) {
      if (!B.canClick()) return null;
      const set = { metro: T.metro, clickGainDb: T.clickGainDb, clickRecordOnly: T.clickRecordOnly, clickEmphasis: T.clickEmphasis };
      let r;
      try { r = await HX.mcp.call('transport_set_click', args); }
      catch (e) { putBack(before, set); throw e; }
      B.applyTransportState(r);
      return r;
    }
    if (HX.log) HX.log('mock', 'transport_set_click ' + JSON.stringify(args));
    return args;
  };

  B.setCountIn = async function (bars) {
    const n = Number(bars);
    if (![0, 1, 2, 4].includes(n)) return null;
    const before = { countInBars: T.countInBars };
    T.countInBars = n;
    try { localStorage.setItem('hx_count_in', String(n)); } catch (_) {}
    B.syncTransport();
    if (HX.mcp.connected) {
      if (!B.canCountIn()) return null;
      let r;
      try { r = await HX.mcp.call('transport_set_count_in', { bars: n }); }
      catch (e) {
        if (putBack(before, { countInBars: n })) { try { localStorage.setItem('hx_count_in', String(T.countInBars)); } catch (_) {} }
        throw e;
      }
      B.applyTransportState(r);
      return r;
    }
    if (HX.log) HX.log('mock', 'transport_set_count_in ' + JSON.stringify({ bars: n }));
    return { countInBars: n };
  };

  B.syncTransport = function () {
    /* the metronome button stays on every engine: one without transport_set_click keeps the app's own click */
    const metro = HX.$ && HX.$('#btnMetro');
    if (metro) metro.hidden = false;
    if (clickBtn) clickBtn.hidden = !B.canClick();
    if (topCountSel) {
      topCountSel.hidden = !B.canCountIn();
      topCountSel.value = String(T.countInBars || 0);
    }
    if (countSel) {
      countSel.hidden = topCountSel ? true : !B.canCountIn();
      countSel.value = String(T.countInBars || 0);
    }
  };

  function openClickPop() {
    if (clickPop) { closeClickPop(); return; }
    if (!B.canClick() || !clickBtn) return;
    const r = clickBtn.getBoundingClientRect ? clickBtn.getBoundingClientRect() : { bottom: 40, left: 200 };
    const en = h('input', { type: 'checkbox', 'aria-label': 'Click enabled' });
    en.checked = !!T.metro;
    en.addEventListener('change', () => B.setClick({ enabled: en.checked }).catch((e) => HX.toast && HX.toast(e.message)));
    const curGainDb = (typeof T.clickGainDb === 'number' && isFinite(T.clickGainDb)) ? T.clickGainDb : -12;
    const dbVal = h('span.num', { text: curGainDb.toFixed(1) + ' dB' });
    const lvl = h('input', { type: 'range', min: '-40', max: '6', step: '0.5', value: String(curGainDb), 'aria-label': 'Click level (dB)' });
    lvl.addEventListener('input', () => { dbVal.textContent = Number(lvl.value).toFixed(1) + ' dB'; });
    lvl.addEventListener('change', () => B.setClick({ gain_db: Number(lvl.value) }).catch((e) => HX.toast && HX.toast(e.message)));
    const rec = h('input', { type: 'checkbox', 'aria-label': 'Click only while recording' });
    rec.checked = !!T.clickRecordOnly;
    rec.addEventListener('change', () => B.setClick({ record_only: rec.checked }).catch((e) => HX.toast && HX.toast(e.message)));
    const emp = h('input', { type: 'checkbox', 'aria-label': 'Emphasize downbeat' });
    emp.checked = T.clickEmphasis !== false;
    emp.addEventListener('change', () => B.setClick({ emphasis: emp.checked }).catch((e) => HX.toast && HX.toast(e.message)));
    clickPop = h('div.connect-pop.click-pop', { role: 'dialog', 'aria-label': 'Click settings',
      style: { top: (r.bottom + 6) + 'px', left: Math.max(8, r.left - 80) + 'px', width: '240px' } },
      h('b', { style: { color: 'var(--tx0)' } }, 'Metronome click'),
      h('label.row.left', null, en, ' Click on'),
      h('div.row.left', null, h('span', null, 'Level'), lvl, dbVal),
      h('label.row.left', null, rec, ' Record only'),
      h('label.row.left', null, emp, ' Downbeat emphasis'),
      h('div.row', null, h('button.btn', { type: 'button', onclick: closeClickPop }, 'Close')));
    document.body.append(clickPop);
  }

  B.mountTransport = function () {
    clickBtn = HX.$ && HX.$('#btnClickOpts');
    topCountSel = HX.$ && HX.$('#topCountIn');
    countSel = HX.$ && HX.$('#countInSel');
    try {
      const saved = localStorage.getItem('hx_count_in');
      if (saved != null) {
        const n = Number(saved);
        if ([0, 1, 2, 4].includes(n)) T.countInBars = n;
      }
    } catch (_) {}
    if (clickBtn) clickBtn.addEventListener('click', openClickPop);
    if (topCountSel && !topCountSel.onchange) topCountSel.addEventListener('change', () => B.setCountIn(Number(topCountSel.value)).catch((e) => HX.toast && HX.toast(e.message)));
    if (countSel) countSel.addEventListener('change', () => B.setCountIn(Number(countSel.value)).catch((e) => HX.toast && HX.toast(e.message)));
    B.syncTransport();
  };

  /* ── 2. MIDI piano roll: add note + preview ── */
  const NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  const noteName = (p) => NOTE_NAMES[((p % 12) + 12) % 12] + (Math.floor(p / 12) - 1);

  B.previewNote = function (trackId, note, velocity, durationMs, channel) {
    if (!B.canPreviewNote()) return Promise.resolve(null);
    const args = {
      track_id: String(trackId),
      note: Math.max(0, Math.min(127, Math.round(note))),
      velocity: Math.max(0, Math.min(127, Math.round(velocity == null ? 100 : velocity))),
      duration_ms: Math.max(50, Math.min(2000, Math.round(durationMs == null ? 250 : durationMs))),
      channel: Math.max(1, Math.min(16, Math.round(channel == null ? 1 : channel))),
    };
    if (HX.mcp.connected) return HX.mcp.call('midi_note_preview', args, { quiet: true });
    if (HX.log) HX.log('mock', 'midi_note_preview ' + JSON.stringify(args));
    return Promise.resolve(args);
  };

  /* an added note is one history entry, so the app's undo takes it back with the engine's own step
     ("edit midi notes", session_undo); before = null (no note), after = the note */
  let addSeq = 0;
  const findNoteClip = (id) => { const f = HX.findClip && HX.findClip(id); return f ? f.clip : null; };
  H.midiNoteAdd = {
    undo: 'edit midi notes',
    get: (op) => { const c = findNoteClip(op.key), id = op.after && op.after.addId; return (c && (c.notes || []).find((n) => n.addId === id)) || null; },
    apply(op, v) {
      const c = findNoteClip(op.key); if (!c) return;
      const id = op.after && op.after.addId;
      c.notes = (c.notes || []).filter((n) => n.addId !== id);
      if (v) c.notes.push(Object.assign({}, v));
    },
    done(op, v) { H.midiNoteAdd.apply(op, v); },   /* after the engine's undo or redo: the local note list follows */
    call: (op, v) => (v ? { tool: 'midi_note_edit', args: { regionId: op.key,
      add: [{ note: v.pitch, velocity: v.vel, channel: v.ch, startBeats: v.t, lengthBeats: v.len }] } } : null),
  };

  B.addNote = async function (t, c, spec) {
    if (!B.canAddNotes() || !t || !c || c.kind !== 'midi') return null;
    const note = {
      pitch: Math.max(0, Math.min(127, Math.round(spec.note))),
      vel: Math.max(1, Math.min(127, Math.round(spec.velocity == null ? 100 : spec.velocity))),
      ch: Math.max(1, Math.min(16, Math.round(spec.channel == null ? 1 : spec.channel))),
      t: Math.max(0, Number(spec.startBeats || 0)),
      len: Math.max(0.0625, Number(spec.lengthBeats || 0.5)),
      addId: 'add' + (++addSeq) + '.' + Date.now(),
    };
    const op = { trackId: t.id, param: 'midiNoteAdd', key: c.id, before: null, after: note };
    await HX.commit('Add note ' + noteName(note.pitch) + ' to ' + (c.name || 'clip'), [op]);
    if (op.failed) return null;       // the engine refused it: no note was added, so none is reported or played
    if (HX.arrange) HX.arrange.dirty = true;
    if (B.canPreviewNote()) B.previewNote(t.id, note.pitch, note.vel, 250, note.ch).catch(() => {});
    return H.midiNoteAdd.call(op, note).args;
  };

  B.midiRoll = function (t, c) {
    if (!c || c.kind !== 'midi' || (!B.canAddNotes() && !B.canPreviewNote())) return null;
    const pitches = [72, 71, 69, 67, 65, 64, 62, 60];
    const keys = h('div.pr-keys', { role: 'group', 'aria-label': 'Piano roll keys' },
      pitches.map((p) => {
        const k = h('button.btn.ghost.pr-key', { type: 'button', 'data-note': String(p), 'aria-label': 'Preview ' + noteName(p),
          'data-info': 'Click to preview ' + noteName(p) + ' on ' + t.name }, noteName(p));
        k.addEventListener('click', () => { B.previewNote(t.id, p, 100, 250, 1).catch((e) => HX.toast && HX.toast(e.message)); });
        return k;
      }));
    const pitchSel = h('select.pr-pitch', { 'aria-label': 'New note pitch' },
      pitches.map((p) => h('option', { value: String(p), text: noteName(p) })));
    pitchSel.value = '60';
    const beatIn = h('input.pr-beat', { type: 'number', min: '0', step: '0.25', value: '0', 'aria-label': 'Start beat' });
    const lenIn = h('input.pr-len', { type: 'number', min: '0.25', step: '0.25', value: '0.5', 'aria-label': 'Length in beats' });
    const addBtn = h('button.btn.pr-add', { type: 'button', 'aria-label': 'Add note',
      'data-info': 'Add a MIDI note to ' + c.name + ' in one undo step and preview it' }, 'Add note');
    addBtn.addEventListener('click', () => {
      B.addNote(t, c, { note: Number(pitchSel.value), startBeats: Number(beatIn.value), lengthBeats: Number(lenIn.value), velocity: 100, channel: 1 })
        .catch((e) => HX.toast && HX.toast(e.message));
    });
    const controls = B.canAddNotes()
      ? h('div.pr-add-row', null, pitchSel, h('span', null, 'Beat'), beatIn, h('span', null, 'Len'), lenIn, addBtn)
      : null;
    return h('div.pr-wrap', { 'data-info': 'Piano roll: click a key to preview, or add a note' }, keys, controls);
  };

  /* ── 3. Region reverse and slip ── */
  const findC = (id) => { const f = HX.findClip && HX.findClip(id); return f ? f.clip : null; };
  H.regionReverse = {
    undo: 'reverse region',
    get: (op) => { const c = findC(op.key) || (op._reversedNewId && findC(op._reversedNewId)); return !!(c && c.reversed); },
    apply(op, v) {
      const c = findC(op.key) || (op._reversedNewId && findC(op._reversedNewId));
      if (c) { c.reversed = !!v; if (HX.arrange) HX.arrange.dirty = true; }
    },
    call: (op) => ({ tool: 'region_reverse', args: { region_id: op.key } }),
    done(op, v, res) {
      const newId = res && (res.newRegionId || res.new_region_id || res.regionId || res.region_id || res.id);
      const effectiveNewId = newId || (!res && op && op._reversedNewId && !!v === !!op.after ? op._reversedNewId : null);
      if (typeof HX._recordReverseLineage === 'function') {
        HX._recordReverseLineage(op, !!v, effectiveNewId);
      } else if (effectiveNewId && effectiveNewId !== op.key) {
        const c = findC(op.key);
        if (c) {
          c.id = effectiveNewId;
          c.reversed = !!v;
          if (HX.S && HX.S.ui && HX.S.ui.clipId === op.key) HX.S.ui.clipId = effectiveNewId;
          if (HX.arrange) HX.arrange.dirty = true;
        }
        op._reversedNewId = effectiveNewId;
      } else if (!res && op && op._reversedNewId && !!v === !!op.before) {
        const c = findC(op._reversedNewId) || findC(op.key);
        if (c) {
          c.id = op.key;
          c.reversed = !!v;
          if (HX.S && HX.S.ui && HX.S.ui.clipId === op._reversedNewId) HX.S.ui.clipId = op.key;
          if (HX.arrange) HX.arrange.dirty = true;
        }
      }
    },
  };
  H.regionSlip = {
    undo: 'slip region',
    /* before / after = the slip so far (samples); the engine is sent the difference, so an undo or redo that
       re-sends a value (the demo, with no engine) moves it back or forth by the same amount */
    get: (op) => { const c = findC(op.key); return (c && c.slipSamples) || 0; },
    apply(op, v) { const c = findC(op.key); if (c) c.slipSamples = Math.round(v || 0); },
    call: (op, v) => ({ tool: 'region_slip', args: { region_id: op.key,
      delta_samples: Math.round((v || 0) - (v === op.after ? (op.before || 0) : (op.after || 0))) } }),
  };

  B.reverseRegion = function (t, c) {
    if (!B.canReverse() || !t || !c || c.kind !== 'audio') return null;
    return HX.commit('Reverse ' + c.name, [{ trackId: t.id, param: 'regionReverse', key: c.id, before: !!c.reversed, after: !c.reversed }]);
  };
  B.slipRegion = function (t, c, deltaSamples) {
    if (!B.canSlip() || !t || !c || c.kind !== 'audio') return null;
    const d = Math.round(Number(deltaSamples) || 0);
    if (!d) return null;
    const from = c.slipSamples || 0;
    return HX.commit('Slip ' + c.name + ' (' + d + ' samples)', [{ trackId: t.id, param: 'regionSlip', key: c.id, before: from, after: from + d }]);
  };

  /* beats the person typed (positive = the audio plays later) -> the engine's delta_samples: region_slip adds the
     delta to the region's start in its source, so a positive delta makes the audio play EARLIER; hence the minus */
  B.slipDelta = function (beats, clip) {
    const sr = (S.session && S.session.sampleRate) || 48000;
    const bpm = (S.session && (clip && HX.tempoOf ? HX.tempoOf(clip.start, clip.len) : S.session.tempo)) || 120;
    return -Math.round(Number(beats) * (sr * 60 / bpm));
  };

  /* the same two edits as rows of the clip detail, so the keyboard reaches them (Tab, then Space or Return) */
  B.regionRows = function (t, c) {
    if (!c || c.kind !== 'audio' || (!B.canReverse() && !B.canSlip())) return [];
    const rows = [];
    if (B.canReverse()) {
      const rv = h('button.btn.ghost.reg-reverse', { type: 'button', 'aria-label': 'Reverse region',
        'data-info': 'Replace this audio region with a reversed copy · one undo step' }, 'Reverse');
      rv.addEventListener('click', () => { const p = B.reverseRegion(t, c); if (p && p.catch) p.catch((e) => HX.toast && HX.toast(e.message)); });
      rows.push(h('span', null, 'Reverse'), h('span', null, rv));
    }
    if (B.canSlip()) {
      const beats = h('input.reg-slip-beats', { type: 'number', step: '0.25', value: '0.25', 'aria-label': 'Slip by beats (positive = later, negative = earlier)' });
      const go = h('button.btn.ghost.reg-slip', { type: 'button', 'aria-label': 'Slip audio',
        'data-info': 'Shift the audio inside this region without moving the region or changing its length · one undo step' }, 'Slip');
      go.addEventListener('click', () => {
        const n = Number(beats.value);
        if (!isFinite(n) || n === 0) return;
        const p = B.slipRegion(t, c, B.slipDelta(n, c));
        if (p && p.catch) p.catch((e) => HX.toast && HX.toast(e.message));
      });
      rows.push(h('span', null, 'Slip (beats)'), h('span', null, beats, go));
    }
    return rows;
  };

  let regPop = null;
  const closeRegMenu = () => { if (regPop) { regPop.remove(); regPop = null; } };
  B.regionMenu = function (e, t, c) {
    closeRegMenu();
    if (!t || !c) return null;
    const items = [];
    const add = (label, fn, info) => items.push(h('button.btn.ghost', { type: 'button', 'data-info': info, onclick: () => {
      closeRegMenu();
      /* an item whose edit fails says so (it used to be an unhandled rejection: nothing on screen) */
      try { const p = fn(); if (p && typeof p.catch === 'function') p.catch((err) => { if (HX.toast) HX.toast(err && err.message ? err.message : String(err), 3600); }); }
      catch (err) { if (HX.toast) HX.toast(err && err.message ? err.message : String(err), 3600); }
    } }, label));
    add(c.muted ? 'Unmute region' : 'Mute region', () => HX.commit((c.muted ? 'Unmute ' : 'Mute ') + c.name, [{ trackId: t.id, param: 'regionMute', key: c.id, before: !!c.muted, after: !c.muted }]), 'Mute or unmute this region · 0');
    if (c.kind === 'audio' && B.canReverse()) {
      add('Reverse region', () => B.reverseRegion(t, c), 'Replace this audio region with a reversed copy in one undo step');
    }
    if (c.kind === 'audio' && B.canSlip()) {
      add('Slip audio…', async () => {
        const ans = typeof HX.promptDialog === 'function'
          ? await HX.promptDialog({ title: 'Slip Audio Inside Clip', label: 'Slip audio inside ' + c.name + ' by beats (positive = later, negative = earlier):', value: '0.25', confirmLabel: 'Slip' })
          : (typeof prompt === 'function' ? prompt('Slip audio inside ' + c.name + ' by beats (positive = later, negative = earlier):', '0.25') : null);
        if (ans == null) return;
        const beats = Number(ans);
        if (!isFinite(beats) || beats === 0) return;
        B.slipRegion(t, c, B.slipDelta(beats, c));
      }, 'Shift the audio inside this region without moving the region or changing its length');
    }
    add('Delete region', () => HX.commit('Delete ' + c.name, [{ trackId: t.id, param: 'regionRemove', key: c.id, before: { clip: Object.assign({}, c), index: t.clips.indexOf(c) }, after: null }]), 'Delete this region · ⌫');
    regPop = h('div.connect-pop.region-menu', { role: 'menu', 'aria-label': 'Region menu',
      style: { top: (e && e.clientY ? e.clientY : 80) + 'px', left: (e && e.clientX ? e.clientX : 80) + 'px', width: '190px' } }, items);
    regPop.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); closeRegMenu(); } });
    document.body.append(regPop);
    if (items[0] && items[0].focus) items[0].focus();
    return regPop;
  };

  /* ── 4. Session templates ── */
  B.saveTemplate = function (name, description, overwrite) {
    if (!B.canSaveTemplate()) return Promise.resolve(null);
    const args = { name: String(name || '').trim() };
    if (description) args.description = String(description).trim();
    if (overwrite) args.overwrite = true;
    if (HX.mcp.connected) return HX.mcp.call('session_save_template', args);
    if (HX.log) HX.log('mock', 'session_save_template ' + JSON.stringify(args));
    return Promise.resolve({ name: args.name, description: args.description || '', path: args.name, overwritten: !!overwrite });
  };
  B.listTemplates = function () {
    if (!B.canListTemplates()) return Promise.resolve({ templates: [], count: 0 });
    if (HX.mcp.connected) return HX.mcp.call('session_list_templates', {}, { quiet: true });
    if (HX.log) HX.log('mock', 'session_list_templates {}');
    return Promise.resolve({ templates: [{ name: 'Basic Band', description: 'Drums, bass, guitar, vocals', path: 'Basic Band' }], count: 1 });
  };
  B.newFromTemplate = function (folder, name, template) {
    if (!B.canListTemplates()) return Promise.resolve(null);
    const body = { folder: String(folder || '.'), name: String(name || '').trim(), template: String(template || '').trim() };
    if (HX.api && HX.api.inApp && HX.guardedPost) {
      return HX.guardedPost('/api/daw/new', body, 'Making a new session from template closes this one.');
    }
    if (HX.log) HX.log('mock', 'new_from_template ' + JSON.stringify(body));
    return Promise.resolve(body);
  };

  B.templateButtons = function (sessInput, act, closePop) {
    const out = [];
    if (B.canSaveTemplate()) {
      out.push(h('button.btn', { type: 'button', 'data-info': 'Save the open session as a reusable template',
        onclick: async () => {
          const name = typeof HX.promptDialog === 'function'
            ? await HX.promptDialog({ title: 'Save Session Template', label: 'Template name:', value: (S.session && S.session.name) || '', confirmLabel: 'Save' })
            : (typeof prompt === 'function' ? prompt('Template name:', (S.session && S.session.name) || '') : '');
          if (!name || !name.trim()) return;
          try { await B.saveTemplate(name.trim()); if (HX.toast) HX.toast('Saved template ' + name.trim()); }
          catch (e) { if (HX.toast) HX.toast('Could not save template: ' + e.message, 5000); }
        } }, 'Save as template'));
    }
    if (B.canListTemplates()) {
      out.push(h('button.btn', { type: 'button', 'data-info': 'Create a new session from a saved template',
        onclick: async () => {
          try {
            const res = await B.listTemplates();
            const list = (res && res.templates) || [];
            if (!list.length) { if (HX.toast) HX.toast('No saved templates yet'); return; }
            const names = list.map((x) => x.name).join(', ');
            const chosen = typeof HX.promptDialog === 'function'
              ? await HX.promptDialog({ title: 'New From Template', label: 'Template (' + names + '):', value: list[0].name, confirmLabel: 'Create' })
              : (typeof prompt === 'function' ? prompt('Template (' + names + '):', list[0].name) : '');
            if (!chosen || !chosen.trim()) return;
            const f = HX.splitNewPath(sessInput ? sessInput.value : '');
            if (!f.name) { if (HX.toast) HX.toast('Type the new session path first, e.g. ~/Music/New Song', 4000); return; }
            if (act) await act(() => B.newFromTemplate(f.folder, f.name, chosen.trim()));
            if (closePop) closePop();
          } catch (e) { if (HX.toast) HX.toast('Could not start from template: ' + e.message, 5000); }
        } }, 'New from template'));
    }
    return out;
  };

  if (typeof document !== 'undefined' && document.addEventListener) {
    document.addEventListener('pointerdown', (e) => {
      if (clickPop && !clickPop.contains(e.target) && e.target !== clickBtn) closeClickPop();
      if (regPop && !regPop.contains(e.target)) closeRegMenu();
    });
  }
  if (HX.on) {
    HX.on('live', B.syncTransport);
    HX.on('session', B.syncTransport);
  }
})();
