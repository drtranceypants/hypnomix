/* HypnoDAW · Custom MIDI Instrument & FX Device Builder UI (window.HX.customDeviceBuilder)
 *
 * Lets any producer click "+ Custom AI Device" (or run via Command Palette / AI Assistant) to:
 *   1. Pick MIDI Instrument or FX Device + describe the sound in plain English (or click a starter chip)
 *   2. Prioritize Sonic Quality (with live free Store upgrade offers that can be
 *      installed in 1 click OR declined for immediate offline built-in building)
 *   3. Review & edit the 8 Macro Knobs that wrap the custom device
 *   4. Build it on HypnoDAW's engine (an instrument on a new MIDI track, an effect on the selected track), audition a
 *      2-bar riff, and refine with AI. "Built" is shown only when the engine says every device loaded and all 8 knobs
 *      are connected; a failed build shows the engine's plain reason and leaves nothing behind (the server removes it).
 *   5. Save a wavetable script for the free synth Surge XT (1.4.0 or newer): a file in its own wavetable folder, written
 *      only by the Save button. The page sends a style and a name, never Lua or a folder.
 *   Controller auto-mapping is NOT in this release: it never reached the engine's macros (review 2026-12-21, B3).
 *
 * Zero network calls at app start: only queries local /api/daw/custom-device/* when opened.
 * Strict CSP safe: DOM created solely via HX.h / createElement / createElementNS.
 */
(function () {
  'use strict';

  const root = typeof window !== 'undefined' ? window : globalThis;
  const HX = (root.HX = root.HX || {});

  const QUICK_CHIPS = [
    { id: 'dubstep_growl',        kind: 'instrument_rack', label: 'Dubstep Growl Bass',   prompt: 'Heavy talking dubstep growl wobble bass' },
    { id: 'classic_analog_synth', kind: 'instrument_rack', label: 'Classic Analog Synth', prompt: 'Warm classic 80s analog poly synth' },
    { id: 'warm_chorus_pad',      kind: 'instrument_rack', label: 'Warm Chorus Pad',      prompt: 'Lush dreamy analog chorus synth pad' },
    { id: 'acid_303_bass',        kind: 'instrument_rack', label: 'Acid 303 Bass',        prompt: 'Squelchy resonant acid 303 bassline' },
    { id: 'reese_neuro_bass',     kind: 'instrument_rack', label: 'Reese / Neuro Bass',   prompt: 'Dark moving Reese neuro bass' },
    { id: 'trance_supersaw',      kind: 'instrument_rack', label: 'Trance Supersaw',      prompt: 'Wide euphoric trance supersaw lead' },
    { id: 'fm_electric_keys',     kind: 'instrument_rack', label: 'FM Electric Keys',     prompt: 'Glassy FM electric piano keys' },
    { id: 'lofi_tape_keys',       kind: 'instrument_rack', label: 'Lo-Fi Tape Keys',      prompt: 'Dusty warm lo-fi cassette keys' },
    { id: 'sub_808_bass',         kind: 'instrument_rack', label: 'Trap 808 Sub',         prompt: 'Punchy distorted trap 808 sub bass' },
    { id: 'dubstep_fx_rack',      kind: 'fx_rack',         label: 'Dubstep Wobble FX',    prompt: 'Dubstep wobble and vowel growl FX rack' },
    { id: 'vocal_space_fx_rack',  kind: 'fx_rack',         label: 'Lush Vocal Space FX',  prompt: 'Lush vocal shimmer reverb and delay FX rack' },
    { id: 'lofi_tape_fx_rack',    kind: 'fx_rack',         label: 'Lo-Fi Tape FX Rack',   prompt: 'Vintage warm lo-fi tape FX rack' },
  ];

  const FALLBACK_MACROS = [
    { index: 0, name: 'Filter Cutoff' }, { index: 1, name: 'Resonance' },
    { index: 2, name: 'Drive / Grit' },  { index: 3, name: 'Sub Weight' },
    { index: 4, name: 'Tone / Air' },    { index: 5, name: 'Modulation' },
    { index: 6, name: 'Delay Mix' },     { index: 7, name: 'Space Reverb' },
  ];

  function el(tag, attrs, ...children) {
    if (typeof HX.h === 'function') return HX.h(tag, attrs, ...children);
    const node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach((k) => {
        const v = attrs[k];
        if (v == null || v === false) return;
        if (k === 'class') node.className = v;
        else if (k.startsWith('on') && typeof v === 'function') node.addEventListener(k.slice(2), v);
        else node.setAttribute(k, v === true ? '' : String(v));
      });
    }
    children.flat().forEach((c) => {
      if (c == null || c === false) return;
      node.appendChild(typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c);
    });
    return node;
  }

  function makeSvg(paths, size) {
    const ns = 'http://www.w3.org/2000/svg';
    const s = document.createElementNS(ns, 'svg');
    const sz = String(size || 15);
    s.setAttribute('width', sz);
    s.setAttribute('height', sz);
    s.setAttribute('viewBox', '0 0 16 16');
    s.setAttribute('fill', 'none');
    s.setAttribute('stroke', 'currentColor');
    s.setAttribute('stroke-width', '1.5');
    s.setAttribute('stroke-linecap', 'round');
    s.setAttribute('stroke-linejoin', 'round');
    s.setAttribute('aria-hidden', 'true');
    paths.forEach((d) => {
      const p = document.createElementNS(ns, 'path');
      p.setAttribute('d', d);
      s.appendChild(p);
    });
    return s;
  }

  const st = {
    open: false,
    kind: 'instrument_rack',
    qualityPriority: 'quality',
    prompt: 'Heavy talking dubstep growl wobble bass',
    archetypeId: 'dubstep_growl',
    plan: null,
    planning: false,
    building: false,
    installingStoreId: '',
    storeDeclined: false,
    builtResult: null,
    statusText: '',
    statusKind: '',
    wtOpen: false,
    wtBusy: false,
    wtNote: '',
    wtNoteKind: '',
  };

  let backdrop = null;
  let prevFocus = null;
  let onKey = null;
  let lastFocusId = '';

  function apiPost(url, body) {
    if (HX.api && typeof HX.api.post === 'function') return HX.api.post(url, body);
    const tok = (window.HX_TOKEN && !/^__/.test(window.HX_TOKEN)) ? window.HX_TOKEN : '';
    return fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Hypnomix': tok },
      body: JSON.stringify(body || {}),
    }).then((r) => r.json().then((j) => {
      if (!r.ok) { const e = new Error((j && j.error) || 'Request failed'); e.status = r.status; e.body = j; throw e; }
      return j;
    }));
  }

  function sessionTempo() {
    const t = HX.S && HX.S.session && Number(HX.S.session.tempo);
    return Number.isFinite(t) && t >= 40 && t <= 240 ? t : 128;
  }

  function sessionKey() {
    return (HX.S && HX.S.session && HX.S.session.key) || 'C minor';
  }

  function installedPluginNames() {
    const list = (HX.liveEngine && Array.isArray(HX.liveEngine.plugins)) ? HX.liveEngine.plugins : [];
    return list.map((p) => p && p.name).filter(Boolean);
  }

  /* the engine spells two of its plug-ins with a small m; the screen always says HypnoMix */
  function shownName(n) {
    return String(n || '').replace(/^Hypno[m]ix\b/, 'HypnoMix');
  }

  /* shown only when HypnoMix did not answer: a preview that can never be built (runBuild refuses it) */
  function buildFallbackPlan() {
    const chip = QUICK_CHIPS.find((c) => c.id === st.archetypeId) || QUICK_CHIPS[0];
    return {
      ok: true,
      fallback: true,
      name: chip ? chip.label : 'Custom Synth Instrument',
      kind: st.kind,
      archetype_id: st.archetypeId || 'dubstep_growl',
      description: 'Preview only: HypnoDAW did not answer, so nothing can be built yet.',
      devices: st.kind === 'fx_rack'
        ? [{ name: 'HypnoMix Filter', role: 'fx' }, { name: 'HypnoMix Drive', role: 'fx' }, { name: 'ACE EQ', role: 'fx' }]
        : [{ name: 'HypnoMix Synth', role: 'instrument' }, { name: 'HypnoMix Filter', role: 'fx' }, { name: 'ACE EQ', role: 'fx' }],
      macros: FALLBACK_MACROS.map((m) => Object.assign({}, m)),
      audition_notes: [],
      store_upgrade: { prompt_user: false, offers: [], already_installed: [] },
    };
  }

  async function refreshPlan() {
    st.planning = true;
    st.builtResult = null;
    st.wtNote = '';
    st.statusText = st.qualityPriority === 'fast'
      ? 'Designing custom patch with built-in tools…'
      : 'Designing custom patch & checking free Store tools we recommend…';
    st.statusKind = '';
    render();
    try {
      const res = await apiPost('/api/daw/custom-device/plan', {
        prompt: st.prompt,
        kind: st.kind,
        archetype_id: st.archetypeId || null,
        installed_plugins: installedPluginNames(),
        quality_priority: st.qualityPriority,
        bpm: sessionTempo(),
        key: sessionKey(),
      });
      if (res && res.ok) {
        st.plan = res;
        const alts = Array.isArray(res.installed_instrument_options) ? res.installed_instrument_options : [];
        st.statusText = 'Ready to build: check the 8 knobs below.' + (alts.length
          ? (' You also have ' + alts.slice(0, 2).join(' and ') + '; this build uses HypnoMix Synth so all 8 knobs work.')
          : '');
        st.statusKind = 'ok';
      } else {
        st.plan = buildFallbackPlan();
        st.statusText = 'HypnoDAW did not answer, so this is only a preview. Click Design Patch to try again.';
        st.statusKind = 'err';
      }
    } catch (_) {
      st.plan = buildFallbackPlan();
      st.statusText = 'HypnoDAW did not answer, so this is only a preview. Click Design Patch to try again.';
      st.statusKind = 'err';
    }
    st.planning = false;
    render();
  }

  async function installStoreOffer(offer) {
    if (!offer || !offer.id || st.installingStoreId || offer.installable === false) return;
    st.installingStoreId = offer.id;
    st.statusText = 'Installing ' + offer.name + ' from the Store…';
    st.statusKind = '';
    render();
    const SI = HX.storeInstall;
    const later = ' You can still build with the built-in tools.';
    try {
      let r = await SI.start(offer, { quiet: true });
      const said = {};
      while (r && r.kind === 'ask' && !said[r.want]) {   // a download nobody can check, or a copy that is already there: the person decides
        const yes = HX.confirm && await HX.confirm('Install ' + offer.name + '?', r.text, r.want === 'replace' ? 'Replace it' : 'Install anyway');
        if (!yes) { SI.forget(offer.id); break; }
        said[r.want] = true;
        r = await SI.start(offer, { quiet: true, unverified: !!said.unverified, replace: !!said.replace });
      }
      st.statusText = !r || r.kind === 'ask' ? offer.name + ' was not installed.' + later
        : r.kind === 'err' ? offer.name + ' was not installed. ' + r.text + later
          : r.kind === 'pkg' ? offer.name + ': ' + r.text : offer.name + ' is installed. Click Design Patch to use it here.';
      st.statusKind = r && (r.kind === 'ok' || r.kind === 'pkg') ? 'ok' : 'err';
    } catch (e) {
      st.statusText = 'Store install could not start: ' + ((e && e.message) || e) + '.' + later;
      st.statusKind = 'err';
    }
    st.installingStoreId = '';
    render();
  }

  /* the Surge XT wavetable that goes with this patch: another style only redraws the preview, Save writes the file */
  async function surgeScript(style, save) {
    const plan = st.plan;
    const wt = plan && plan.surge_wtscript;
    if (!wt || st.wtBusy) return;
    st.wtBusy = true;
    st.wtNote = save ? 'Saving…' : '';
    st.wtNoteKind = '';
    render();
    try {
      const res = await apiPost('/api/daw/custom-device/wtscript', {
        prompt: st.prompt, name: plan.name, style: style, save: save,
      });
      plan.surge_wtscript = Object.assign({}, wt, res);
      if (save) {
        st.wtNote = res.summary;
        st.wtNoteKind = 'ok';
        if (HX.toast) HX.toast('Saved ' + res.filename + ' for Surge XT', 3200);
      }
    } catch (e) {
      const why = (e && e.body && e.body.surge) || null;
      if (why) plan.surge_wtscript = Object.assign({}, wt, { surge: why });
      st.wtNote = why ? '' : 'Nothing was saved: ' + ((e && e.message) || 'HypnoDAW did not answer.');
      st.wtNoteKind = 'err';
      if (HX.toast) HX.toast((e && e.message) || 'HypnoDAW did not answer.', 3200);
    }
    st.wtBusy = false;
    render();
  }

  function surgeCard(wt) {
    const surge = wt.surge || {};
    const head = el('div.cdb-card-title', null,
      el('span', null, 'Wavetable for Surge XT'),
      surge.usable ? el('span.cdb-sub', null, wt.frames + ' frames of ' + wt.sample_count + ' samples') : null);
    if (!surge.usable) {
      return el('div.cdb-card', { id: 'cdbWtscriptCard' }, head,
        el('div.cdb-wt-row', null,
          el('p.cdb-sub.cdb-wt-grow', null, surge.note + (wt.store_install_supported
            ? '' : ' It is free from its makers at surge-synthesizer.github.io.')),
          wt.store_install_supported ? el('button.cdb-btn.primary', {
            type: 'button',
            id: 'cdbBtnWtStore',
            disabled: !!st.installingStoreId,
            onclick: () => installStoreOffer({ id: surge.store_id, name: 'Surge XT' }),
          }, st.installingStoreId === surge.store_id ? 'Installing…'
            : (surge.state === 'old' ? 'Update Surge XT' : 'Get Surge XT')) : null));
    }
    return el('div.cdb-card', { id: 'cdbWtscriptCard' }, head,
      surge.note ? el('p.cdb-sub', null, surge.note) : null,
      el('div.cdb-wt-row', null,
        el('select.cdb-wt-select', {
          id: 'cdbWtStyle',
          'aria-label': 'Wavetable style',
          'aria-describedby': 'cdbWtAbout',
          disabled: st.wtBusy,
          onchange: (e) => surgeScript(e.target.value, false),
        }, ...(wt.styles || []).map((s) => el('option', { value: s.id, selected: s.id === wt.style }, s.name))),
        el('p.cdb-sub.cdb-wt-grow', { id: 'cdbWtAbout' }, wt.description),
        el('button.cdb-btn', {
          type: 'button',
          id: 'cdbBtnWtPreview',
          'aria-expanded': String(st.wtOpen),
          'aria-controls': 'cdbWtLuaPreview',
          onclick: () => { st.wtOpen = !st.wtOpen; render(); },
        }, st.wtOpen ? 'Hide Script' : 'Show Script'),
        el('button.cdb-btn.primary', {
          type: 'button',
          id: 'cdbBtnWtSave',
          title: 'Save the wavetable script in Surge XT’s own wavetable folder',
          disabled: st.wtBusy || st.planning,
          onclick: () => surgeScript(wt.style, true),
        }, 'Save for Surge XT')),
      el('p.cdb-status' + (st.wtNoteKind ? '.' + st.wtNoteKind : '') + '.cdb-wt-note', { id: 'cdbWtNote', hidden: !st.wtNote }, st.wtNote),
      el('pre.cdb-wt-lua', {
        id: 'cdbWtLuaPreview',
        tabindex: '0',
        role: 'region',
        'aria-label': 'Lua script, read only',
        hidden: !st.wtOpen,
      }, wt.lua));
  }

  /* the engine id of the selected track, or '' (an effect is only ever built on a track the user picked) */
  function selectedTrackId() {
    const id = HX.S && HX.S.ui && HX.S.ui.trackId;
    if (id == null || id === '') return '';
    const t = typeof HX.track === 'function' ? HX.track(id) : null;
    if (t && t.real === false) return '';
    return String(id);
  }

  async function runBuild() {
    if (st.building) return;
    const plan = st.plan;
    if (!plan || plan.fallback) {
      st.statusText = 'Nothing to build yet: HypnoDAW did not answer. Click Design Patch to try again.';
      st.statusKind = 'err';
      render();
      return;
    }
    const trackId = st.kind === 'fx_rack' ? selectedTrackId() : '';
    if (st.kind === 'fx_rack' && !trackId) {
      st.statusText = 'Pick the track for this effect first (click its name), then build it again.';
      st.statusKind = 'err';
      render();
      return;
    }
    st.building = true;
    st.statusText = 'Building "' + plan.name + '" on HypnoDAW’s engine…';
    st.statusKind = '';
    render();
    try {
      let first = true;                                      // a redo builds it again and does not save it a second time
      const build = async () => {
        const got = await apiPost('/api/daw/custom-device/build', {
          plan: plan,
          name: plan.name,
          macros: plan.macros,
          track_id: trackId,
          save_to_library: first,
        });
        first = false;
        return got;
      };
      const live = !!(HX.mcp && HX.mcp.connected && HX.engineJob && HX.engineJob.around);
      const res = live
        ? await HX.engineJob.around('Build ' + plan.name, build, { tracks: trackId ? [trackId] : [], done: (r) => !!(r && r.built) })
        : await build();
      st.builtResult = res || null;
      if (res && res.built) {
        st.statusText = 'Built "' + plan.name + '": ' + res.summary + '. ' +
          (res.library_note ? res.library_note : (res.saved_chain ? 'Saved to your Library.' : ''));
        st.statusKind = 'ok';
        if (HX.toast) HX.toast('Built "' + plan.name + '"', 3200);
        if (!live && typeof HX.loadFromEngine === 'function') { try { await (HX.reloadKeepingHistory || HX.loadFromEngine)(); } catch (_) {} }
      } else {
        st.statusText = (res && res.offline_note) || ('Saved "' + plan.name + '" to your Library. It is not on a track.');
        st.statusKind = 'err';
      }
    } catch (e) {
      st.builtResult = null;
      st.statusText = (e && e.body && e.body.error) || ('Not built: ' + ((e && e.message) || e) + '. Nothing was saved.');
      st.statusKind = 'err';
    }
    st.building = false;
    render();
  }

  function auditionRiff() {
    const plan = (st.builtResult && st.builtResult.plan) || st.plan || buildFallbackPlan();
    const notes = Array.isArray(plan.audition_notes) && plan.audition_notes.length ? plan.audition_notes : [
      { pitch: 36, beat: 0, duration: 0.75, velocity: 112 },
      { pitch: 43, beat: 1, duration: 0.75, velocity: 108 },
      { pitch: 48, beat: 2, duration: 1.5, velocity: 116 },
    ];
    const synth = HX.mpeSynth;
    const msPerBeat = 60000 / sessionTempo();
    if (synth && typeof synth.noteOn === 'function' && typeof synth.noteOff === 'function') {
      if (typeof synth.ensureAudio === 'function') {
        try { synth.ensureAudio(); } catch (_) {}
      }
      notes.forEach((n, idx) => {
        const startMs = Math.max(0, Math.round((n.beat || 0) * msPerBeat));
        const durMs = Math.max(120, Math.round((n.duration || 0.5) * msPerBeat));
        const voiceKey = 'cdb-' + idx + '-' + Date.now();
        setTimeout(() => {
          try { synth.noteOn(voiceKey, n.pitch || 48, (n.velocity || 100) / 127); } catch (_) {}
          setTimeout(() => {
            try { synth.noteOff(voiceKey); } catch (_) {}
          }, durMs);
        }, startMs);
      });
      if (HX.toast) HX.toast('Auditioning 2-bar riff for ' + plan.name + '…', 2400);
      return;
    }
    if (HX.toast) HX.toast('Preview ready — play MIDI keys or arm the track in HypnoDAW to hear ' + plan.name, 2600);
  }

  function askAiToTweak() {
    const plan = (st.builtResult && st.builtResult.plan) || st.plan;
    close();
    const prompt = 'Tweak my custom device "' + (plan ? plan.name : 'Custom Synth') + '" — ';
    if (HX.assistant && typeof HX.assistant.prefill === 'function') {
      HX.assistant.prefill(prompt);
    } else {
      const box = document.querySelector('#chatInput, #assistantInput, textarea[data-assistant]');
      if (box) { box.value = prompt; box.focus(); }
    }
  }

  function licenceSummary(o) {
    const parts = [];
    if (o.paid) parts.push('Paid');
    else if (o.open_source) parts.push('Open-source (' + (o.licence || 'Free') + ')');
    else parts.push(o.licence ? ('Free (' + o.licence + ')') : 'Free');
    if (o.size) parts.push(o.size);
    if (o.availability_note) parts.push(o.availability_note);
    else if (o.fit_reason) parts.push(o.fit_reason);
    return parts.join(' · ');
  }

  function render() {
    if (!st.open) return;
    if (!backdrop) {
      backdrop = el('div.cdb-backdrop', {
        id: 'customDeviceBuilderBackdrop',
        role: 'presentation',
        onclick: (e) => { if (e.target === backdrop) close(); },
      });
      document.body.appendChild(backdrop);
    }
    /* the window is drawn anew each time: keep the keyboard on the same control and the page at the same place */
    const at = document.activeElement;
    if (at && at.id && backdrop.contains(at)) lastFocusId = at.id;
    const keepFocus = !at || at === document.body || backdrop.contains(at);
    const oldBody = backdrop.querySelector('.cdb-body');
    const scrolled = oldBody ? oldBody.scrollTop : 0;
    backdrop.innerHTML = '';

    const plan = st.plan || buildFallbackPlan();

    const storeUp = plan.store_upgrade || {};
    const offers = Array.isArray(storeUp.offers) ? storeUp.offers.filter((o) => o && !o.paid && o.installable !== false) : [];
    const showStoreCard = !st.storeDeclined && offers.length > 0 && st.qualityPriority !== 'fast' && storeUp.prompt_user !== false;

    const chipsForKind = QUICK_CHIPS.filter((c) => c.kind === st.kind);

    const dialog = el('div.cdb-dialog', {
      id: 'customDeviceBuilderModal',
      role: 'dialog',
      'aria-modal': 'true',
      'aria-labelledby': 'cdbDialogTitle',
    },
      /* Header */
      el('div.cdb-head', null,
        el('div.cdb-title-wrap', null,
          el('span.cdb-badge', null, 'AI Device Builder'),
          el('h2.cdb-title', { id: 'cdbDialogTitle' }, 'Create Custom MIDI Instrument / FX Device')),
        el('button.cdb-close', {
          type: 'button',
          id: 'cdbBtnClose',
          'aria-label': 'Close Custom Device Builder',
          onclick: close,
        }, makeSvg(['M4 4l8 8', 'M12 4l-8 8'], 14))),

      /* Body */
      el('div.cdb-body', null,
        /* Top row: Mode + Quality Priority */
        el('div.cdb-row-top', null,
          el('div.cdb-seg', { role: 'tablist', 'aria-label': 'Device Type' },
            el('button.cdb-seg-btn' + (st.kind === 'instrument_rack' ? '.active' : ''), {
              type: 'button',
              id: 'cdbKindInst',
              onclick: () => {
                st.kind = 'instrument_rack';
                st.archetypeId = 'dubstep_growl';
                st.prompt = 'Heavy talking dubstep growl wobble bass';
                st.storeDeclined = false;
                refreshPlan();
              },
            }, 'MIDI Instrument'),
            el('button.cdb-seg-btn' + (st.kind === 'fx_rack' ? '.active' : ''), {
              type: 'button',
              id: 'cdbKindFx',
              onclick: () => {
                st.kind = 'fx_rack';
                st.archetypeId = 'dubstep_fx_rack';
                st.prompt = 'Dubstep wobble and vowel growl FX rack';
                st.storeDeclined = false;
                refreshPlan();
              },
            }, 'FX Device Rack')),
          el('div.cdb-seg', { role: 'tablist', 'aria-label': 'Build Priority' },
            el('button.cdb-seg-btn' + (st.qualityPriority === 'quality' ? '.active' : ''), {
              type: 'button',
              id: 'cdbPriorityQuality',
              title: 'Best sound: may suggest a free plug-in we recommend from the Store',
              onclick: () => { st.qualityPriority = 'quality'; st.storeDeclined = false; refreshPlan(); },
            }, 'Studio Quality'),
            el('button.cdb-seg-btn' + (st.qualityPriority === 'fast' ? '.active' : ''), {
              type: 'button',
              id: 'cdbPriorityFast',
              title: 'Build right away with the plug-ins HypnoDAW already has',
              onclick: () => { st.qualityPriority = 'fast'; refreshPlan(); },
            }, 'Fast (Built-in Only)'))),

        /* Prompt row */
        el('div.cdb-prompt-wrap', null,
          el('input.cdb-prompt', {
            type: 'text',
            id: 'cdbPromptInput',
            value: st.prompt,
            placeholder: 'e.g. "classic 80s analog poly synth" or "heavy talking dubstep growl bass"',
            oninput: (e) => { st.prompt = e.target.value; st.archetypeId = ''; },
            onkeydown: (e) => { if (e.key === 'Enter') { e.preventDefault(); st.storeDeclined = false; refreshPlan(); } },
          }),
          el('button.cdb-btn.ai', {
            type: 'button',
            id: 'cdbBtnPlan',
            disabled: st.planning,
            onclick: () => { st.storeDeclined = false; refreshPlan(); },
          }, st.planning ? 'Designing…' : 'Design Patch')),

        /* Starter Chips */
        el('div.cdb-chips', null,
          ...chipsForKind.map((chip) => el('button.cdb-chip' + (st.archetypeId === chip.id ? '.active' : ''), {
            type: 'button',
            onclick: () => {
              st.archetypeId = chip.id;
              st.prompt = chip.prompt;
              st.storeDeclined = false;
              refreshPlan();
            },
          }, chip.label))),

        /* Quality-Gated Free Store Upgrade Offer (only shown for our picks and the top of our list: free & installable) */
        showStoreCard ? el('div.cdb-card.cdb-store-card', { id: 'cdbStoreOfferCard' },
          el('div.cdb-card-title', null,
            el('span', null, 'Free Store Upgrade Available'),
            el('button.cdb-btn', {
              type: 'button',
              id: 'cdbBtnDeclineStore',
              onclick: () => { st.storeDeclined = true; render(); },
            }, 'Skip Download (Use Built-in)')),
          el('p.cdb-sub', null,
            'These free tools from the Store elevate sound quality for this request. Install for best quality, or skip to build immediately offline.'),
          el('div.cdb-store-offers-grid', null,
            ...offers.slice(0, 2).map((o) => el('div.cdb-store-offer', null,
              el('div.cdb-store-meta', null,
                el('div', null,
                  el('span.cdb-store-name', null, o.name),
                  o.pick ? el('span.cdb-store-rating', { title: 'Recommended by the makers of HypnoDAW' }, 'Our pick') : null),
                el('p.cdb-sub', null, licenceSummary(o))),
              el('button.cdb-btn.primary', {
                type: 'button',
                disabled: st.installingStoreId === o.id,
                onclick: () => installStoreOffer(o),
              }, st.installingStoreId === o.id ? 'Installing…' : 'Install'))))) : null,

        /* Signal Chain + 8 Macro Knobs Card */
        el('div.cdb-card', null,
          el('div.cdb-card-title', null,
            el('span', null, 'Custom Rack: ' + (plan.name || 'Custom Device')),
            el('span.cdb-sub', null, '8 Macro Knobs (click any label to rename)')),
          el('div.cdb-devices-line', null,
            ...(plan.devices || []).map((d) => el('span.cdb-dev-pill' + (d.role === 'instrument' ? '.inst' : ''), null,
              (d.role === 'instrument' ? '🎹 ' : '🎛 ') + shownName(d.name)))),
          el('div.cdb-macros-grid', null,
            ...(plan.macros || FALLBACK_MACROS).slice(0, 8).map((m, idx) => el('div.cdb-macro-cell', null,
              el('span.cdb-macro-num', null, 'KNOB ' + (idx + 1)),
              el('input.cdb-macro-input', {
                type: 'text',
                value: m.name || ('Macro ' + (idx + 1)),
                'aria-label': 'Macro ' + (idx + 1) + ' name',
                oninput: (e) => { m.name = e.target.value; },
              }))))),

        plan.surge_wtscript ? surgeCard(plan.surge_wtscript) : null,
      ),

      /* Footer */
      el('div.cdb-foot', null,
        el('span.cdb-status' + (st.statusKind ? ('.' + st.statusKind) : ''), { id: 'cdbStatusText' }, st.statusText),
        el('div.cdb-foot-acts', null,
          st.plan && !st.plan.fallback ? el('button.cdb-btn', {
            type: 'button',
            id: 'cdbBtnAudition',
            onclick: auditionRiff,
          }, '▶ Audition 2-Bar Riff') : null,
          st.builtResult && st.builtResult.built ? el('button.cdb-btn.ai', {
            type: 'button',
            id: 'cdbBtnTweakAi',
            onclick: askAiToTweak,
          }, 'Ask AI to Tweak') : null,
          el('button.cdb-btn.primary', {
            type: 'button',
            id: 'cdbBtnBuild',
            disabled: st.building || st.planning,
            onclick: runBuild,
          }, st.building ? 'Building…' : (st.builtResult && st.builtResult.built ? 'Build Another Copy' : 'Build Custom Device'))))
    );

    backdrop.appendChild(dialog);
    dialog.querySelector('.cdb-body').scrollTop = scrolled;
    const again = keepFocus && lastFocusId ? document.getElementById(lastFocusId) : null;
    if (again && !again.disabled) again.focus({ preventScroll: true });
  }

  function open(opts) {
    const o = opts || {};
    if (o.kind === 'fx_rack' || o.kind === 'fx') {
      st.kind = 'fx_rack';
      st.archetypeId = o.archetypeId || 'dubstep_fx_rack';
      st.prompt = o.prompt || 'Dubstep wobble and vowel growl FX rack';
    } else {
      st.kind = 'instrument_rack';
      st.archetypeId = o.archetypeId || 'dubstep_growl';
      st.prompt = o.prompt || 'Heavy talking dubstep growl wobble bass';
    }
    if (o.qualityPriority === 'fast' || o.qualityPriority === 'quality') {
      st.qualityPriority = o.qualityPriority;
    }
    st.storeDeclined = false;
    st.builtResult = null;
    st.wtOpen = false;
    st.open = true;
    lastFocusId = '';
    prevFocus = document.activeElement;
    onKey = (e) => { if (e.key === 'Escape') close(); };
    document.addEventListener('keydown', onKey);
    render();
    refreshPlan();
    const inp = document.getElementById('cdbPromptInput');
    if (inp && typeof inp.focus === 'function') inp.focus();
  }

  function close() {
    if (!st.open) return;
    st.open = false;
    if (onKey) {
      document.removeEventListener('keydown', onKey);
      onKey = null;
    }
    if (backdrop && backdrop.parentNode) {
      backdrop.parentNode.removeChild(backdrop);
    }
    backdrop = null;
    if (prevFocus && typeof prevFocus.focus === 'function') {
      try { prevFocus.focus(); } catch (_) {}
    }
  }

  HX.customDeviceBuilder = {
    open: open,
    close: close,
    isOpen: () => st.open,
    QUICK_CHIPS: QUICK_CHIPS,
    auditionRiff: auditionRiff,
  };
})();
