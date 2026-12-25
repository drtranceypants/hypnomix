/* HypnoDAW · Custom MIDI Instrument & FX Device Builder UI (window.HX.customDeviceBuilder)
 *
 * Lets any producer click "+ Custom AI Device" (or run via Command Palette / AI Assistant) to:
 *   1. Pick MIDI Instrument or FX Device + describe the sound in plain English (or click a starter chip)
 *   2. Prioritize Sonic Quality (with live rating-gated >=4.6★ Store upgrade prompts that can be
 *      installed in 1 click OR declined for immediate built-in building)
 *   3. Review & edit the 8 Macro Knobs that wrap the custom device
 *   4. Auto-map Push 2/3 & every major MIDI hardware controller to those 8 Macros and/or DJ Mode
 *   5. Build onto a track, save to the library, audition a 2-bar riff, and refine with AI
 *
 * Strict CSP safe: DOM created solely via HX.h / createElement / createElementNS.
 */
(function () {
  'use strict';

  const root = typeof window !== 'undefined' ? window : globalThis;
  const HX = (root.HX = root.HX || {});

  const QUICK_CHIPS = [
    { id: 'dubstep_growl',       kind: 'instrument_rack', label: 'Dubstep Growl Bass',   prompt: 'Heavy talking dubstep growl wobble bass' },
    { id: 'classic_analog_synth', kind: 'instrument_rack', label: 'Classic Analog Synth', prompt: 'Warm classic 80s analog poly synth' },
    { id: 'juno_warm_pad',       kind: 'instrument_rack', label: 'Warm Juno Pad',        prompt: 'Lush dreamy Juno chorus synth pad' },
    { id: 'acid_303_bass',       kind: 'instrument_rack', label: 'Acid 303 Bass',        prompt: 'Squelchy resonant acid 303 bassline' },
    { id: 'reese_neuro_bass',    kind: 'instrument_rack', label: 'Reese / Neuro Bass',   prompt: 'Dark moving Reese neuro bass' },
    { id: 'trance_supersaw',     kind: 'instrument_rack', label: 'Trance Supersaw',      prompt: 'Wide euphoric trance supersaw lead' },
    { id: 'fm_electric_keys',    kind: 'instrument_rack', label: 'FM Electric Keys',     prompt: 'Glassy FM electric piano keys' },
    { id: 'lofi_tape_keys',      kind: 'instrument_rack', label: 'Lo-Fi Tape Keys',      prompt: 'Dusty warm lo-fi cassette keys' },
    { id: 'sub_808_bass',        kind: 'instrument_rack', label: 'Trap 808 Sub',         prompt: 'Punchy distorted trap 808 sub bass' },
    { id: 'dubstep_fx_rack',     kind: 'fx_rack',         label: 'Dubstep Wobble FX',    prompt: 'Dubstep wobble and vowel growl FX rack' },
    { id: 'vocal_space_fx_rack', kind: 'fx_rack',         label: 'Lush Vocal Space FX',  prompt: 'Lush vocal shimmer reverb and delay FX rack' },
    { id: 'lofi_tape_fx_rack',   kind: 'fx_rack',         label: 'Lo-Fi Tape FX Rack',   prompt: 'Vintage warm lo-fi tape FX rack' },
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
    selectedControllerId: '',
    mapMacros: true,
    mapDj: true,
    quickLearning: false,
    quickLearnProgress: '',
    wtPreviewOpen: false,
    wtExporting: false,
    wtSavedPath: '',
  };

  let backdrop = null;
  let prevFocus = null;
  let onKey = null;

  function apiPost(url, body) {
    if (HX.api && typeof HX.api.post === 'function') return HX.api.post(url, body);
    const tok = (window.HX_TOKEN && !/^__/.test(window.HX_TOKEN)) ? window.HX_TOKEN : '';
    return fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Hypnomix': tok },
      body: JSON.stringify(body || {}),
    }).then((r) => r.json().then((j) => { if (!r.ok) throw new Error((j && j.error) || 'Request failed'); return j; }));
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

  function detectedControllers() {
    return (HX.controllerProfiles && typeof HX.controllerProfiles.detectConnected === 'function')
      ? HX.controllerProfiles.detectConnected()
      : [];
  }

  function allControllerProfiles() {
    return (HX.controllerProfiles && typeof HX.controllerProfiles.listProfiles === 'function')
      ? HX.controllerProfiles.listProfiles()
      : [];
  }

  function buildFallbackPlan() {
    const chip = QUICK_CHIPS.find((c) => c.id === st.archetypeId) || QUICK_CHIPS[0];
    return {
      ok: true,
      name: chip ? chip.label : 'Custom Synth Instrument',
      kind: st.kind,
      archetype_id: st.archetypeId || 'dubstep_growl',
      description: 'Custom 8-macro rack built with HypnoDAW built-in tools.',
      devices: st.kind === 'fx_rack'
        ? [{ name: 'HypnoMix Dubstep', role: 'fx' }, { name: 'ACE EQ', role: 'fx' }]
        : [{ name: 'HypnoBass', role: 'instrument' }, { name: 'HypnoMix Dubstep', role: 'fx' }, { name: 'ACE EQ', role: 'fx' }],
      macros: FALLBACK_MACROS.map((m) => Object.assign({}, m)),
      dj_mode_rack: /dubstep|wobble|growl|reese/i.test(st.prompt) ? 'dubstep' : 'entrancer',
      audition_notes: [
        { pitch: 36, beat: 0, duration: 1.5, velocity: 115 },
        { pitch: 39, beat: 2, duration: 1.0, velocity: 110 },
        { pitch: 36, beat: 4, duration: 1.5, velocity: 118 },
        { pitch: 41, beat: 6, duration: 1.5, velocity: 112 },
      ],
      store_upgrade: { prompt_user: false, offers: [], already_installed: [] },
    };
  }

  async function refreshPlan() {
    st.planning = true;
    st.builtResult = null;
    st.wtSavedPath = '';
    st.statusText = 'Designing custom patch & checking top-rated Store tools…';
    st.statusKind = '';
    render();
    try {
      const conn = detectedControllers().map((c) => ({
        id: c.profile && c.profile.id,
        name: c.portName,
        hasMpe: !!(c.profile && c.profile.hasMpe),
      }));
      const res = await apiPost('/api/daw/custom-device/plan', {
        prompt: st.prompt,
        kind: st.kind,
        archetype_id: st.archetypeId || null,
        installed_plugins: installedPluginNames(),
        connected_controllers: conn,
        quality_priority: st.qualityPriority,
        bpm: sessionTempo(),
        key: sessionKey(),
      });
      if (res && res.ok) {
        st.plan = res;
        st.statusText = res.upgraded_with_installed
          ? ('Using installed high-rated engine: ' + res.upgraded_with_installed)
          : 'Ready to build — review macros & hardware auto-map below.';
        st.statusKind = 'ok';
      } else {
        st.plan = buildFallbackPlan();
        st.statusText = 'Using local built-in template (offline preview).';
      }
    } catch (_) {
      st.plan = buildFallbackPlan();
      st.statusText = 'Using local built-in template (API offline).';
    }
    st.planning = false;
    render();
  }

  async function installStoreOffer(offer) {
    if (!offer || !offer.id || st.installingStoreId) return;
    st.installingStoreId = offer.id;
    st.statusText = 'Installing ' + offer.name + ' from HypnoDAW Store…';
    st.statusKind = '';
    render();
    try {
      await apiPost('/api/store/install', { id: offer.id });
      st.statusText = offer.name + ' install started in Store — refreshing plan when ready (or click Build Now).';
      st.statusKind = 'ok';
      if (HX.toast) HX.toast('Started Store install for ' + offer.name, 3200);
    } catch (e) {
      st.statusText = 'Store install could not start: ' + ((e && e.message) || e) + ' — you can still Build Now with built-in tools.';
      st.statusKind = 'err';
    }
    st.installingStoreId = '';
    render();
  }

  async function exportSurgeWtscript() {
    const plan = st.plan || buildFallbackPlan();
    const wt = plan && plan.surge_wtscript;
    if (!wt || st.wtExporting) return;
    st.wtExporting = true;
    st.statusText = 'Saving Surge XT 1.4 wavetable script…';
    st.statusKind = '';
    render();
    try {
      const res = await apiPost('/api/daw/custom-device/wtscript', {
        prompt: st.prompt,
        name: wt.name || plan.name,
        style: wt.style,
        frames: wt.frames || 64,
        custom_lua: wt.lua,
        save: true,
      });
      if (res && res.ok) {
        st.wtSavedPath = res.saved_path || res.filename || '';
        st.statusText = 'Saved Surge XT wavetable: ' + (res.filename || 'custom.wtscript');
        st.statusKind = 'ok';
        if (HX.toast) HX.toast('Saved Surge XT wavetable: ' + (res.filename || 'custom.wtscript'), 3200);
      } else {
        st.statusText = 'Could not save .wtscript file.';
        st.statusKind = 'err';
      }
    } catch (e) {
      st.statusText = 'Wavetable export failed: ' + ((e && e.message) || e);
      st.statusKind = 'err';
    }
    st.wtExporting = false;
    render();
  }

  function applyHardwareAutoMap(planObj, trackId) {
    if (!HX.controllerProfiles || typeof HX.controllerProfiles.autoMapController !== 'function') return null;
    if (!st.mapMacros && !st.mapDj) return null;
    const conn = detectedControllers();
    const chosenId = st.selectedControllerId || (conn.length && conn[0].profile ? conn[0].profile.id : '');
    if (!chosenId) return null;
    return HX.controllerProfiles.autoMapController({
      profileId: chosenId,
      trackId: trackId || 'focused',
      macros: (planObj && planObj.macros) || FALLBACK_MACROS,
      mapMacros: st.mapMacros,
      mapDj: st.mapDj,
      djRack: (planObj && planObj.dj_mode_rack) || 'entrancer',
      takeover: 'pickup',
    });
  }

  async function runBuild() {
    if (st.building) return;
    const plan = st.plan || buildFallbackPlan();
    st.building = true;
    st.statusText = 'Building custom 8-macro device & saving to Library…';
    st.statusKind = '';
    render();
    try {
      const trackId = (st.kind === 'fx_rack' && HX.S && HX.S.ui && HX.S.ui.trackId) ? String(HX.S.ui.trackId) : '';
      const res = await apiPost('/api/daw/custom-device/build', {
        plan: plan,
        name: plan.name,
        macros: plan.macros,
        track_id: trackId,
        save_to_library: true,
      });
      const hw = applyHardwareAutoMap(plan, res && res.track_id);
      st.builtResult = Object.assign({}, res || { ok: true, plan: plan }, { hardwareAutoMap: hw });
      st.statusText = (res && res.applied_to_engine)
        ? ('Built "' + plan.name + '" on track & saved to Library' + (hw ? (' · Mapped to ' + hw.profileName) : '') + '.')
        : ('Saved "' + plan.name + '" to Library' + (hw ? (' · Mapped to ' + hw.profileName) : '') + ' — click Audition to hear it.');
      st.statusKind = 'ok';
      if (HX.toast) HX.toast('Custom device "' + plan.name + '" ready!', 3200);
    } catch (e) {
      // Offline / mock fallback still lets hardware mapping & audition work cleanly
      const hw = applyHardwareAutoMap(plan, 'focused');
      st.builtResult = { ok: true, applied_to_engine: false, plan: plan, hardwareAutoMap: hw };
      st.statusText = 'Prepared "' + plan.name + '" locally' + (hw ? (' · Mapped to ' + hw.profileName) : '') + '.';
      st.statusKind = 'ok';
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

  function toggleQuickLearn() {
    if (!HX.controllerProfiles) return;
    if (st.quickLearning) {
      HX.controllerProfiles.stopQuickLearn();
      st.quickLearning = false;
      st.quickLearnProgress = '';
      render();
      return;
    }
    const conn = detectedControllers();
    const portName = (conn[0] && conn[0].portName) || 'My MIDI Controller';
    st.quickLearning = true;
    st.quickLearnProgress = 'Turn knobs 1 → 8 in order on ' + portName + ' (0 / 8 captured)…';
    render();
    HX.controllerProfiles.startQuickLearn(portName, {
      count: 8,
      macros: (st.plan && st.plan.macros) || FALLBACK_MACROS,
      mapMacros: st.mapMacros,
      mapDj: st.mapDj,
      djRack: (st.plan && st.plan.dj_mode_rack) || 'entrancer',
      onProgress: (n, total, cc) => {
        st.quickLearnProgress = 'Captured Knob ' + n + '/' + total + ' (CC ' + cc + ') — turn next knob…';
        render();
      },
      onDone: (res) => {
        st.quickLearning = false;
        st.quickLearnProgress = '';
        if (res && res.profile) {
          st.selectedControllerId = res.profile.id;
          st.statusText = 'Learned & mapped ' + res.profile.name + '!';
          st.statusKind = 'ok';
        }
        render();
      },
    });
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
    backdrop.innerHTML = '';

    const plan = st.plan || buildFallbackPlan();
    const conn = detectedControllers();
    const profiles = allControllerProfiles();
    if (!st.selectedControllerId && conn.length && conn[0].profile) {
      st.selectedControllerId = conn[0].profile.id;
    }

    const storeUp = plan.store_upgrade || {};
    const offers = Array.isArray(storeUp.offers) ? storeUp.offers : [];
    const showStoreCard = !st.storeDeclined && offers.length > 0 && st.qualityPriority !== 'fast';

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
              title: 'Prioritize best sonic quality & offer top-rated Store upgrades',
              onclick: () => { st.qualityPriority = 'quality'; st.storeDeclined = false; refreshPlan(); },
            }, 'Studio Quality'),
            el('button.cdb-seg-btn' + (st.qualityPriority === 'fast' ? '.active' : ''), {
              type: 'button',
              id: 'cdbPriorityFast',
              title: 'Skip Store downloads and build immediately with installed tools',
              onclick: () => { st.qualityPriority = 'fast'; refreshPlan(); },
            }, 'Fast (Built-in Only)'))),

        /* Prompt row */
        el('div.cdb-prompt-wrap', null,
          el('input.cdb-prompt', {
            type: 'text',
            id: 'cdbPromptInput',
            value: st.prompt,
            placeholder: 'e.g. "classic 80s analog poly synth" or "heavy Skrillex dubstep growl bass"',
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

        /* Quality-Gated Store Upgrade Offer (only shown when >=4.6★ & strong fit) */
        showStoreCard ? el('div.cdb-card.cdb-store-card', { id: 'cdbStoreOfferCard' },
          el('div.cdb-card-title', null,
            el('span', null, 'Top-Rated Open-Source Store Upgrade Available'),
            el('button.cdb-btn', {
              type: 'button',
              id: 'cdbBtnDeclineStore',
              onclick: () => { st.storeDeclined = true; render(); },
            }, 'Skip Download (Use Built-in)')),
          el('p.cdb-sub', null,
            'These highly rated free tools from the HypnoDAW Store elevate sound quality for this request. Install for best quality, or skip to build immediately.'),
          el('div.cdb-store-offers-grid', null,
            ...offers.slice(0, 2).map((o) => el('div.cdb-store-offer', null,
              el('div.cdb-store-meta', null,
                el('div', null,
                  el('span.cdb-store-name', null, o.name),
                  el('span.cdb-store-rating', null, '★ ' + Number(o.rating || 4.8).toFixed(1))),
                el('p.cdb-sub', null,
                  (o.licence ? o.licence + ' · ' : '') + (o.size ? o.size + ' · ' : '') + (o.fit_reason || o.about || ''))),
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
              (d.role === 'instrument' ? '🎹 ' : '🎛 ') + d.name))),
          el('div.cdb-macros-grid', null,
            ...(plan.macros || FALLBACK_MACROS).slice(0, 8).map((m, idx) => el('div.cdb-macro-cell', null,
              el('span.cdb-macro-num', null, 'KNOB ' + (idx + 1)),
              el('input.cdb-macro-input', {
                type: 'text',
                value: m.name || ('Macro ' + (idx + 1)),
                'aria-label': 'Macro ' + (idx + 1) + ' name',
                oninput: (e) => { m.name = e.target.value; },
              }))))),

        /* Surge XT 1.4.0 Lua Wavetable Script Card (shown when plan includes surge_wtscript) */
        (plan.surge_wtscript && st.kind === 'instrument_rack') ? el('div.cdb-card.cdb-wt-card', { id: 'cdbWtscriptCard' },
          el('div.cdb-card-title', null,
            el('span', null, 'Surge XT 1.4 Wavetable Script'),
            el('div.cdb-wt-acts', null,
              el('button.cdb-btn', {
                type: 'button',
                id: 'cdbBtnWtPreview',
                onclick: () => { st.wtPreviewOpen = !st.wtPreviewOpen; render(); },
              }, st.wtPreviewOpen ? 'Hide Lua' : 'Preview Lua'),
              el('button.cdb-btn.ai', {
                type: 'button',
                id: 'cdbBtnWtExport',
                disabled: st.wtExporting,
                onclick: exportSurgeWtscript,
              }, st.wtExporting ? 'Saving…' : 'Save .wtscript'))),
          el('p.cdb-sub', null,
            (plan.surge_wtscript.style_name || 'Custom Wavetable')
            + ' · ' + (plan.surge_wtscript.frames || 64) + ' frames'
            + ' · ' + (plan.surge_wtscript.sample_count || 1024) + ' samples'
            + ' · ' + (plan.surge_wtscript.filename || 'custom.wtscript')),
          st.wtSavedPath ? el('p.cdb-status.ok', { id: 'cdbWtSavedNote' }, 'Saved to: ' + st.wtSavedPath) : null,
          st.wtPreviewOpen ? el('pre.cdb-lua-pre', { id: 'cdbWtLuaPreview' }, String(plan.surge_wtscript.lua || '')) : null) : null,

        /* Hardware Controller Auto-Map Card (Push 2/3 + Major MIDI Controllers) */
        el('div.cdb-card', { id: 'cdbHardwareCard' },
          el('div.cdb-card-title', null,
            el('span', null, conn.length
              ? ('MIDI Hardware Detected (' + conn.map((c) => c.portName).join(', ') + ')')
              : 'MIDI Controller Auto-Mapping (Push 2/3 & Major Hardware)'),
            el('button.cdb-btn', {
              type: 'button',
              id: 'cdbBtnQuickLearn',
              onclick: toggleQuickLearn,
            }, st.quickLearning ? 'Cancel Quick Learn' : '10s Quick Learn')),
          st.quickLearnProgress ? el('p.cdb-status.ok', null, st.quickLearnProgress) : null,
          el('div.cdb-hw-row', null,
            el('select.cdb-select', {
              id: 'cdbControllerSelect',
              'aria-label': 'Select MIDI Controller Profile',
              onchange: (e) => { st.selectedControllerId = e.target.value; render(); },
            },
              el('option', { value: '', selected: !st.selectedControllerId }, 'No controller auto-map'),
              ...profiles.map((p) => el('option', {
                value: p.id,
                selected: st.selectedControllerId === p.id,
              }, p.name + ' (' + p.vendor + ')'))),
            el('label.cdb-check', null,
              el('input', {
                type: 'checkbox',
                id: 'cdbChkMapMacros',
                checked: st.mapMacros,
                onchange: (e) => { st.mapMacros = !!e.target.checked; },
              }),
              'Auto-map 8 Synth Macros'),
            el('label.cdb-check', null,
              el('input', {
                type: 'checkbox',
                id: 'cdbChkMapDj',
                checked: st.mapDj,
                onchange: (e) => { st.mapDj = !!e.target.checked; },
              }),
              'Auto-map DJ / Dubstep Knobs'))),
      ),

      /* Footer */
      el('div.cdb-foot', null,
        el('span.cdb-status' + (st.statusKind ? ('.' + st.statusKind) : ''), { id: 'cdbStatusText' }, st.statusText),
        el('div.cdb-foot-acts', null,
          st.builtResult ? el('button.cdb-btn', {
            type: 'button',
            id: 'cdbBtnAudition',
            onclick: auditionRiff,
          }, '▶ Audition 2-Bar Riff') : null,
          st.builtResult ? el('button.cdb-btn.ai', {
            type: 'button',
            id: 'cdbBtnTweakAi',
            onclick: askAiToTweak,
          }, 'Ask AI to Tweak') : null,
          st.builtResult && typeof HX.setView === 'function' ? el('button.cdb-btn', {
            type: 'button',
            id: 'cdbBtnOpenDj',
            onclick: () => { close(); HX.setView('dj'); },
          }, 'Open DJ Mode') : null,
          el('button.cdb-btn.primary', {
            type: 'button',
            id: 'cdbBtnBuild',
            disabled: st.building || st.planning,
            onclick: runBuild,
          }, st.building ? 'Building…' : (st.builtResult ? 'Rebuild Device' : 'Build Custom Device'))))
    );

    backdrop.appendChild(dialog);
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
    st.storeDeclined = false;
    st.builtResult = null;
    st.open = true;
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
    if (HX.controllerProfiles && typeof HX.controllerProfiles.stopQuickLearn === 'function') {
      HX.controllerProfiles.stopQuickLearn();
    }
    st.quickLearning = false;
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
