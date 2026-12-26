/* HypnoDAW · Per-view Suggestion Registry (HX.chatSuggest) & Slash Command Registry (HX.chatSlash).
   Contract: docs/plans/chat-component.md.
   Every view gets 3-5 context-aware suggestions backed by real tools or chat actions (no orphan chips).
   "Make a sampler instrument from slices" is registered with its tool gate and shown only once that tool exists. */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});
  const providers = Object.create(null);    /* view -> [fn(ctx)] */
  const toolRegistry = Object.create(null); /* name -> handler */
  const slashCommands = [];                 /* [{name, desc, key, available, run}] */
  let nextStepsProvider = null;

  function shortName(s, max) {
    const clean = String(s || '').trim();
    const lim = max || 22;
    return clean.length <= lim ? clean : clean.slice(0, lim - 1).trim() + '…';
  }

  function hasTool(name) {
    if (!name) return true;
    if (toolRegistry[name]) return true;
    if (HX.studioTools && typeof HX.studioTools[name] === 'function') return true;
    if (HX.assistantTools && HX.assistantTools[name]) return true;
    const real = HX.realAssistant;
    if (real && Array.isArray(real.tools) && real.tools.includes(name)) return true;
    return false;
  }

  function registerTool(name, handler) {
    if (!name) return;
    if (handler) toolRegistry[name] = handler;
    else delete toolRegistry[name];
    if (HX.emit) HX.emit('chat-tools-changed', name);
  }

  function buildContext(overrides) {
    const S = HX.S || {};
    const ui = S.ui || {};
    const session = S.session || { tracks: [] };
    const tracks = Array.isArray(session.tracks)
      ? session.tracks.filter((t) => t && !t.isMaster && !t.isReturn)
      : [];
    const selectedTrack = (ui.trackId && typeof HX.track === 'function' ? HX.track(ui.trackId) : null)
      || (ui.trackId ? tracks.find((t) => t.id === ui.trackId) : null)
      || null;
    let selectedClip = null;
    if (ui.clipId && typeof HX.findClip === 'function') {
      const hit = HX.findClip(ui.clipId);
      if (hit && hit.clip) selectedClip = hit.clip;
    }
    if (!selectedClip && selectedTrack && Array.isArray(selectedTrack.clips) && selectedTrack.clips.length) {
      selectedClip = selectedTrack.clips[0];
    }
    const range = (ui.timeSel && ui.timeSel.end > ui.timeSel.start)
      ? { start: ui.timeSel.start, end: ui.timeSel.end }
      : (session.loop && session.loop.on ? { start: session.loop.start, end: session.loop.end } : null);

    return Object.assign({
      view: ui.view || (typeof document !== 'undefined' && document.getElementById && document.getElementById('app') && document.getElementById('app').dataset.view) || 'arrange',
      selectedClip,
      selectedTrack,
      tracks,
      range,
      session,
      hasTool,
    }, overrides || {});
  }

  function register(view, fn) {
    if (!view || typeof fn !== 'function') return;
    const key = String(view).toLowerCase();
    providers[key] = providers[key] || [];
    providers[key].push(fn);
  }

  function setNextSteps(fn) {
    nextStepsProvider = typeof fn === 'function' ? fn : null;
  }

  const jamReady = () => !!(HX.hypnoJam && HX.hypnoJam.canPlay && HX.hypnoJam.canPlay());      // HypnoJam's engine is on few computers

  function normalizeChip(raw) {
    if (!raw || !raw.id || !raw.label) return null;
    if (raw.tool && !hasTool(raw.tool)) return null;
    const run = raw.run;
    if (typeof run !== 'function' && (typeof run !== 'string' || !run.trim())) return null;
    return {
      id: String(raw.id),
      label: String(raw.label),
      why: String(raw.why || raw.title || ''),
      run,
      tool: raw.tool || '',
    };
  }

  function get(view, ctxOverrides) {
    const ctx = buildContext(Object.assign({}, ctxOverrides || {}, view ? { view: String(view).toLowerCase() } : null));
    const key = String(ctx.view || 'arrange').toLowerCase();
    const fns = (providers[key] || []).concat(providers['*'] || []);
    const out = [];
    const seen = Object.create(null);

    const push = (item) => {
      const norm = normalizeChip(item);
      if (!norm || seen[norm.id]) return;
      seen[norm.id] = true;
      out.push(norm);
    };

    /* For arrange/default views, fold in nextSteps() first when it has session-specific ideas */
    if ((key === 'arrange' || key === 'home') && nextStepsProvider) {
      try {
        const steps = nextStepsProvider(ctx) || [];
        steps.slice(0, 2).forEach((s) => push({
          id: 'next_' + s.id,
          label: s.label,
          why: s.title || s.why || '',
          run: s.run,
        }));
      } catch (_) {}
    }

    for (let i = 0; i < fns.length; i++) {
      let list = [];
      try { list = fns[i](ctx) || []; } catch (_) { list = []; }
      for (let j = 0; j < list.length; j++) push(list[j]);
    }
    return out.slice(0, 5);
  }

  function views() {
    return Object.keys(providers).filter((k) => k !== '*');
  }

  /* ── Built-in per-view suggestions (all views in HypnoDAW + main app) ── */
  const callTool = (toolName, arg) => () => {
    if (HX.studioTools && typeof HX.studioTools[toolName] === 'function') return HX.studioTools[toolName](arg);
    if (HX.assistantTools && HX.assistantTools[toolName] && typeof HX.assistantTools[toolName].run === 'function') {
      return HX.assistantTools[toolName].run(arg);
    }
    if (toolRegistry[toolName] && typeof toolRegistry[toolName] === 'function') return toolRegistry[toolName](arg);
    return null;
  };

  /* Arrange */
  register('arrange', (ctx) => {
    const clip = ctx.selectedClip;
    const trk = ctx.selectedTrack;
    const targetName = clip ? shortName(clip.name) : (trk ? shortName(trk.name) : 'this track');
    const items = [];
    /* Shown only when the slice-to-sampler tool is registered (arrives in next wave) */
    items.push({
      id: 'arr_slice_sampler',
      label: clip ? 'Make a sampler instrument from slices of ' + shortName(clip.name) : 'Make a sampler instrument from slices',
      why: 'Cut transient slices and map them to pads in HypnoSampler',
      tool: 'slice_to_sampler',
      run: () => toolRegistry.slice_to_sampler && toolRegistry.slice_to_sampler({ track: trk, clip }),
    });
    items.push({
      id: 'arr_tempo_map',
      label: 'Map the tempo of this song (played without a click)',
      why: 'Follow human tempo drift, rubato and meter changes without stretching your audio',
      tool: 'map_human_tempo',
      run: () => toolRegistry.map_human_tempo && toolRegistry.map_human_tempo({ track: trk, clip }),
    });
    items.push({
      id: 'arr_tidy_tracks',
      label: 'Tidy and group tracks',
      why: 'Ask the Assistant to organize tracks cleanly without overwriting takes',
      run: 'Review my tracks and suggest clean groups and colors.',
    });
    items.push({
      id: 'arr_check_timing',
      label: clip ? 'Check timing on ' + shortName(clip.name) : 'Check vocal timing here',
      why: 'Check groove and alignment while keeping your human feel',
      run: clip ? ('Check the timing and feel of "' + clip.name + '" without quantising it.') : 'Check the vocal timing in this section while keeping my human feel.',
    });
    items.push({
      id: 'arr_add_part',
      label: trk ? 'Add a part that follows ' + shortName(trk.name) : 'Add a fill before the chorus',
      why: 'Opens Ask AI to write a new take on its own track following your groove',
      run: HX.studioTools && HX.studioTools.matchPart
        ? callTool('matchPart', 'drums')
        : ('Suggest a fill before the chorus that follows ' + targetName + '.'),
    });
    items.push({
      id: 'arr_scan',
      label: 'Scan the mix',
      why: 'Open Review and run a quick mix check',
      run: () => { if (HX.setView) HX.setView('review'); if (HX.runScan) HX.runScan(); },
    });
    return items;
  });

  /* Session */
  register('session', (ctx) => {
    const clip = ctx.selectedClip;
    return [
      {
        id: 'ses_auto_scenes',
        label: 'Build scenes from song sections',
        why: 'Finds your best 2/4/8-bar loops and groups them into Session scenes',
        run: () => (HX.arranger && typeof HX.arranger.open === 'function')
          ? HX.arranger.open()
          : (HX.assistantAsk && HX.assistantAsk('Arrange loops into Session scenes')),
      },
      {
        id: 'ses_slice_kit',
        label: clip ? 'Make a pad kit from ' + shortName(clip.name) : 'Make a pad kit from slices',
        why: 'Slice audio to playable pads in HypnoSampler',
        tool: 'slice_to_sampler',
        run: () => toolRegistry.slice_to_sampler && toolRegistry.slice_to_sampler({ track: ctx.selectedTrack, clip }),
      },
      {
        id: 'ses_clean_loop',
        label: clip ? 'Fix loop edges on ' + shortName(clip.name) : 'Fix loop edges cleanly',
        why: 'Check loop boundaries for clicks and smooth crossfades',
        run: clip ? ('Check the loop edges on "' + clip.name + '" and suggest clean crossfades.') : 'Check my active loops for clicks or uneven edges.',
      },
      jamReady() && {
        id: 'ses_jam',
        label: 'Jam with HypnoJam bandmate',
        why: 'Open local live accompaniment that follows your tempo',
        run: () => (typeof HX.openHypnoJam === 'function') ? HX.openHypnoJam() : (HX.assistantAsk && HX.assistantAsk('Open HypnoJam')),
      },
      {
        id: 'ses_balance',
        label: 'Balance clip levels',
        why: 'Check scene levels so transitions stay even',
        run: 'Compare track levels across my Session clips and suggest a balanced starting mix.',
      },
    ];
  });

  /* Mixer */
  register('mixer', (ctx) => {
    const trk = ctx.selectedTrack;
    return [
      {
        id: 'mix_balance',
        label: trk ? 'Balance ' + shortName(trk.name) + ' in the mix' : 'Balance levels across tracks',
        why: 'Keep AI layers at or slightly below your own takes',
        run: trk ? ('Check how "' + trk.name + '" sits in the mix and propose gentle fader moves.') : 'Balance my track levels so vocals sit clearly and AI tracks stay underneath my own takes.',
      },
      {
        id: 'mix_quick_master',
        label: 'Quick mix & master check',
        why: 'Measure loudness, headroom and tonal balance',
        run: 'Measure my mix loudness and headroom and suggest a gentle mix & master pass.',
      },
      {
        id: 'mix_vocal_mask',
        label: 'Find what is masking the vocal',
        why: 'Check frequency overlap against the lead vocal',
        run: 'Find which tracks are masking the lead vocal and suggest gentle EQ cuts.',
      },
      {
        id: 'mix_sidechain',
        label: 'Set up sidechain',
        why: 'Ask the Assistant which track should make room for which, and set it up with you',
        run: 'Suggest clean sidechain routing to give the kick and vocal more room.',
      },
    ];
  });

  /* Review */
  register('review', () => [
    {
      id: 'rev_quick_listen',
      label: 'Quick Listen & top 3 fixes',
      why: 'Rank what the scan found, run the checks it left out in the background, and walk through the top fixes',
      run: () => (HX.guidedReview && HX.guidedReview.startQuickListen ? HX.guidedReview.startQuickListen() : (HX.assistantAsk && HX.assistantAsk('Run Quick Listen and walk me through the top 3 fixes.'))),
    },
    {
      id: 'rev_goals',
      label: 'Tell the AI my goals for this song',
      why: 'Shape every fix around the feel you want',
      run: 'Ask me what I want this song to feel like and what is bugging me most.',
    },
    {
      id: 'rev_deep_scan',
      label: 'Run a deeper scan',
      why: 'Refresh repair and mastering checks from a fresh snapshot',
      run: () => (HX.guidedReview && HX.guidedReview.runDeeper ? HX.guidedReview.runDeeper('quick_mix') : (HX.runScan && HX.runScan())),
    },
    {
      id: 'rev_advanced',
      label: 'Switch to Advanced layout',
      why: 'Open the full findings table, strength sliders, and evidence plots',
      run: () => { if (HX.guidedReview && HX.guidedReview.setLayout) HX.guidedReview.setLayout('advanced'); },
    },
  ]);

  /* Record */
  register('record', (ctx) => {
    const trk = ctx.selectedTrack;
    return [
      {
        id: 'rec_level',
        label: 'Check my input level',
        why: 'Verify headroom before recording a take',
        run: 'Check my recording headroom and tell me if my input level is safe.',
      },
      {
        id: 'rec_comp',
        label: trk ? 'Comp the best takes on ' + shortName(trk.name) : 'Comp the best takes',
        why: 'Compare take lanes and pick the strongest phrases',
        run: trk ? ('Help me review the take lanes on "' + trk.name + '" and plan a clean comp.') : 'Help me review my recorded takes and plan a clean comp.',
      },
      {
        id: 'rec_tune',
        label: 'Gentle tune (keep my phrasing)',
        why: 'Subtle pitch polish that respects vibrato and chords',
        run: 'Suggest gentle, chord-checked vocal tuning that keeps my natural phrasing.',
      },
      {
        id: 'rec_milestone',
        label: 'Save a milestone before takes',
        why: 'Snapshot the session so you can always come back',
        run: HX.studioTools && HX.studioTools.saveMilestone ? callTool('saveMilestone') : 'Save a snapshot of this session before I record.',
      },
    ];
  });

  /* DJ */
  register('dj', () => [
    {
      id: 'dj_transition',
      label: 'Plan a clean transition',
      why: 'Check keys, BPM and EQ moves for a smooth blend',
      run: 'Suggest a smooth transition plan between the current sections using the DJ controls.',
    },
    {
      id: 'dj_drop',
      label: 'Build a drop from the chorus',
      why: 'Shape energy and washout timing from your own parts',
      run: 'Suggest how to build energy into the chorus using the washout and filter controls.',
    },
    {
      id: 'dj_headroom',
      label: 'Check live output headroom',
      why: 'Make sure EQ boosts and FX do not clip the master',
      run: 'Check my master headroom for live DJ playback.',
    },
  ]);

  /* Looper */
  register('looper', () => [
    {
      id: 'lp_loop_edges',
      label: 'Fix loop edges cleanly',
      why: 'Keep loops click-free across bar boundaries',
      run: 'Check my loop lengths and suggest how to keep transitions click-free.',
    },
    {
      id: 'lp_layer',
      label: 'Suggest the next loop layer',
      why: 'Pick a complementary part that leaves space in the mix',
      run: 'Look at my current tracks and suggest what loop layer to record next.',
    },
    {
      id: 'lp_arrange',
      label: 'Turn loops into an arrangement',
      why: 'Sketch Verse / Chorus / Bridge flow from your loops',
      run: 'Suggest a song structure built from my current loops.',
    },
  ]);

  /* Remix */
  register('remix', () => [
    {
      id: 'rmx_new',
      label: 'New remix from the song’s own parts',
      why: 'Arrange a fresh take using your own tracks first',
      run: 'Plan a new remix built from this song’s own tracks, keeping the vocal clear.',
    },
    {
      id: 'rmx_rate',
      label: 'Rate and tell me what to change',
      why: 'Save feedback to Taste Memory for the next pass',
      run: 'Ask me how the current remix feels and remember what I want changed next time.',
    },
    {
      id: 'rmx_drop',
      label: 'Make a drop from the chorus',
      why: 'Build contrast between breakdown and chorus using your parts',
      run: 'Suggest a breakdown and drop built from my chorus tracks.',
    },
  ]);

  /* Create / Workshop */
  register('create', () => [
    {
      id: 'cr_groove',
      label: 'Match a new part to my groove',
      why: 'Write a bass, drum or keys part that follows your human timing',
      run: HX.studioTools && HX.studioTools.matchPart ? callTool('matchPart', 'bass') : 'Suggest a new instrument part that follows my song’s timing and key.',
    },
    {
      id: 'cr_amp',
      label: 'Match a guitar or bass tone',
      why: 'Open Amp & Tone Studio',
      run: HX.studioTools && HX.studioTools.ampStudio ? callTool('ampStudio') : 'Open Amp & Tone Studio.',
    },
    {
      id: 'cr_beat',
      label: 'Make a beat',
      why: 'Open Groove Drummer: pick a style, hear it, then add it as a drum track',
      run: () => (typeof HX.openGrooveDrummer === 'function') ? HX.openGrooveDrummer() : (HX.assistantAsk && HX.assistantAsk('Open Groove Drummer')),
    },
    jamReady() && {
      id: 'cr_jam',
      label: 'Jam with HypnoJam',
      why: 'Listen and follow your live playing locally',
      run: () => (typeof HX.openHypnoJam === 'function') ? HX.openHypnoJam() : (HX.assistantAsk && HX.assistantAsk('Open HypnoJam')),
    },
  ]);

  /* Modular */
  register('modular', () => [
    {
      id: 'mod_patch',
      label: 'Suggest a warm patch for this song',
      why: 'Match synth texture to the current key and tempo',
      run: 'Suggest a modular synth patch that fits this song’s key and energy.',
    },
    {
      id: 'mod_follow',
      label: 'Follow song chords & tempo',
      why: 'Explain how to lock the Modular Rack to the arrangement',
      run: 'How do I lock the Modular Rack to my song’s chords and record to a track?',
    },
    {
      id: 'mod_balance',
      label: 'Sit the synth in the mix',
      why: 'Carve space so synth layers do not crowd vocals',
      run: 'Check how my synth tracks sit with the vocals and bass.',
    },
  ]);

  /* Controller */
  register('controller', () => [
    {
      id: 'ctrl_pads',
      label: 'Map pads for live playback',
      why: 'Set up scenes and drum pads for hands-on performance',
      run: 'Suggest the best pad and encoder layout for playing this session live.',
    },
    {
      id: 'ctrl_macros',
      label: 'Suggest 8 performance knobs',
      why: 'Pick the most musical macros for this song',
      run: 'Suggest 8 performance macro controls that fit this session.',
    },
    {
      id: 'ctrl_help',
      label: 'Controller shortcuts & tips',
      why: 'See how the Control Surface Companion works',
      run: 'Where are the main controls and shortcuts for the Control Surface Companion?',
    },
  ]);

  /* Standalone / App Views: home, closeup, board, tools, teach, wiki */
  register('home', () => [
    { id: 'home_first', label: 'What should I try first?', why: 'Quick orientation for your session', run: 'Show me what is in this session and suggest what to work on first.' },
    { id: 'home_scan', label: 'Do a first pass on my song', why: 'Scan and explain the top findings', run: 'Do a first pass on my song and tell me the top 3 things worth fixing.' },
    { id: 'home_songs', label: 'Show my scanned songs', why: 'List recent songs and their review progress', run: 'List my scanned songs and tell me which ones still have open findings.' },
  ]);

  register('closeup', (ctx) => {
    const clip = ctx.selectedClip;
    return [
      { id: 'cu_edges', label: clip ? 'Check fades on ' + shortName(clip.name) : 'Check clip fades & edges', why: 'Remove clicks without trimming the performance', run: clip ? ('Check the start and end fades of "' + clip.name + '" for clicks.') : 'Check my selected clip for clicks or rough edges.' },
      { id: 'cu_gain', label: 'Level this clip smoothly', why: 'Balance phrase volume naturally', run: 'Suggest gentle clip-gain adjustments to even out quiet and loud phrases.' },
      { id: 'cu_slice', label: 'Make a sampler instrument from slices', why: 'Cut this clip into playable pads', tool: 'slice_to_sampler', run: () => toolRegistry.slice_to_sampler && toolRegistry.slice_to_sampler({ track: ctx.selectedTrack, clip }) },
      { id: 'cu_midi', label: 'Turn this clip into MIDI notes', why: 'Keep your original audio untouched', run: 'How do I convert this audio clip into editable MIDI notes?' },
    ];
  });

  register('board', () => [
    { id: 'bd_tone', label: 'Shape a guitar or bass rig', why: 'Open Amp & Tone Studio', run: HX.studioTools && HX.studioTools.ampStudio ? callTool('ampStudio') : 'Suggest an amp and pedal chain for this song.' },
    { id: 'bd_chain', label: 'Suggest an FX chain', why: 'Pick gentle insert effects for the selected track', run: 'Suggest a clean, gentle FX chain for my selected track.' },
    { id: 'bd_gain', label: 'Check gain staging', why: 'Avoid clipping between pedals and plug-ins', run: 'Check my gain staging and tell me if anything is running too hot.' },
  ]);

  register('tools', () => [
    { id: 'tl_pick', label: 'Which tool fits my song?', why: 'Get a plain-English recommendation', run: 'Look at my session and tell me which Studio tool would help most right now.' },
    { id: 'tl_measure', label: 'Measure mix loudness', why: 'Check integrated LUFS and true peak', run: 'Measure my mix loudness and headroom.' },
    { id: 'tl_collab', label: 'Share with a bandmate', why: 'Open Share & Mobile Collab', run: HX.studioTools && HX.studioTools.collab ? callTool('collab') : 'How do I share this song with a bandmate?' },
  ]);

  register('teach', () => [
    { id: 'tc_tour', label: 'Show me around this view', why: 'Start the guided walkthrough', run: () => (HX.tour && typeof HX.tour.open === 'function') ? HX.tour.open() : (HX.assistantAsk && HX.assistantAsk('Show me around HypnoDAW')) },
    { id: 'tc_first', label: 'What should I try first?', why: 'Beginner-friendly first step', run: 'I am new here — what should I try first with this song?' },
    { id: 'tc_keys', label: 'Most useful shortcuts', why: 'Open Keyboard Shortcuts', run: () => (typeof HX.showHelp === 'function' ? HX.showHelp() : (HX.assistantAsk && HX.assistantAsk('What are the most useful keyboard shortcuts?'))) },
  ]);

  register('wiki', () => [
    { id: 'wk_find', label: 'Help me find a feature', why: 'Ask in plain words where any tool lives', run: 'Where is Export and how do I bounce stems?' },
    { id: 'wk_feel', label: 'How Human Feel works', why: 'Learn how HypnoDAW keeps your timing intact', run: 'Explain how the Human Feel Profile works.' },
    { id: 'wk_first', label: 'What should I try first?', why: 'Get a quick starting checklist', run: 'Give me a short 3-step checklist to polish a song in HypnoDAW.' },
  ]);

  HX.chatSuggest = {
    register,
    get,
    views,
    buildContext,
    registerTool,
    hasTool,
    setNextSteps,
  };

  /* ── Slash Command Registry (HX.chatSlash) ── */
  function registerSlash(cmd) {
    if (!cmd || !cmd.name || typeof cmd.run !== 'function') return;
    const name = String(cmd.name).replace(/^\/+/, '').toLowerCase();
    const existing = slashCommands.findIndex((c) => c.name === name);
    const entry = {
      name,
      desc: String(cmd.desc || ''),
      key: String(cmd.key || ''),
      available: typeof cmd.available === 'function' ? cmd.available : () => true,
      run: cmd.run,
    };
    if (existing >= 0) slashCommands[existing] = entry;
    else slashCommands.push(entry);
  }

  function listSlash(ctx) {
    const c = ctx || {};
    return slashCommands.filter((cmd) => {
      try { return !!cmd.available(c); } catch (_) { return false; }
    });
  }

  function matchSlash(query, ctx) {
    const raw = String(query || '').trim();
    if (!raw.startsWith('/')) return [];
    const term = raw.slice(1).split(/\s+/)[0].toLowerCase();
    return listSlash(ctx).filter((cmd) => !term || cmd.name.startsWith(term) || cmd.desc.toLowerCase().includes(term));
  }

  function executeSlash(line, ctx) {
    const raw = String(line || '').trim();
    if (!raw.startsWith('/')) return { ok: false, handled: false };
    const parts = raw.slice(1).split(/\s+/);
    const name = (parts[0] || '').toLowerCase();
    const args = parts.slice(1).join(' ');
    const hit = listSlash(ctx).find((c) => c.name === name);
    if (!hit) return { ok: false, handled: false };
    try {
      hit.run(args, ctx || {});
      return { ok: true, handled: true, command: hit.name };
    } catch (e) {
      return { ok: false, handled: true, error: (e && e.message) || String(e) };
    }
  }

  /* Built-in slash commands — only real working commands */
  registerSlash({ name: 'new', desc: 'Start a new conversation', run: (a, ctx) => ctx.newChat ? ctx.newChat() : (HX.chat && HX.chat.newChat && HX.chat.newChat()) });
  registerSlash({ name: 'stop', desc: 'Stop the current reply', available: (ctx) => !!ctx.busy, run: (a, ctx) => ctx.stop ? ctx.stop() : (HX.chat && HX.chat.stop && HX.chat.stop()) });
  registerSlash({ name: 'undo', desc: 'Undo the last Assistant turn or edit', run: (a, ctx) => ctx.undoTurn ? ctx.undoTurn() : (HX.undo && HX.undo()) });
  registerSlash({ name: 'thinking', desc: 'Toggle showing model thinking', run: (a, ctx) => ctx.toggleThinking ? ctx.toggleThinking() : (HX.chat && HX.chat.toggleThinking && HX.chat.toggleThinking()) });
  registerSlash({ name: 'clear-queue', desc: 'Clear queued messages', available: (ctx) => !!(ctx.queueCount > 0), run: (a, ctx) => ctx.clearQueue ? ctx.clearQueue() : (HX.chat && HX.chat.clearQueue && HX.chat.clearQueue()) });
  registerSlash({ name: 'quick', desc: 'Start Quick Listen in Guided Review', available: () => !!(HX.guidedReview || HX.runScan), run: () => { if (HX.setView) HX.setView('review'); if (HX.guidedReview && HX.guidedReview.startQuickListen) HX.guidedReview.startQuickListen(); else if (HX.runScan) HX.runScan(); } });
  registerSlash({ name: 'deep', desc: 'Run a deeper scan (quick_mix, repair, mastering)', available: () => !!(HX.guidedReview || HX.runScan), run: (args) => { const m = String(args || '').trim().toLowerCase(); if (HX.guidedReview && HX.guidedReview.runDeeper) HX.guidedReview.runDeeper(['quick_mix', 'repair', 'mastering'].includes(m) ? m : 'quick_mix'); else if (HX.runScan) HX.runScan(); } });
  registerSlash({ name: 'advanced', desc: 'Toggle Guided Review and Advanced layout', available: () => !!(HX.guidedReview && HX.guidedReview.setLayout), run: () => { const cur = HX.guidedReview.getLayout(); HX.guidedReview.setLayout(cur === 'advanced' ? 'guided' : 'advanced'); } });
  registerSlash({ name: 'ab', desc: 'Toggle A/B on the open Review card', available: () => !!(HX.guidedReview || HX.reviewApi), run: (args) => { const side = String(args || '').trim().toLowerCase() === 'b' ? 'b' : 'a'; const btn = document.querySelector('.hx-card-ab.hx-card-open [data-ab-side="' + side + '"]'); if (btn) btn.click(); } });
  registerSlash({ name: 'scan', desc: 'Scan the mix in Review', available: () => typeof HX.runScan === 'function' || typeof HX.setView === 'function', run: () => { if (HX.setView) HX.setView('review'); if (HX.runScan) HX.runScan(); } });
  registerSlash({ name: 'review', desc: 'Switch to Review view', available: () => typeof HX.setView === 'function', run: () => HX.setView('review') });
  registerSlash({ name: 'arrange', desc: 'Switch to Arrangement view', available: () => typeof HX.setView === 'function', run: () => HX.setView('arrange') });
  registerSlash({ name: 'session', desc: 'Switch to Session view', available: () => typeof HX.setView === 'function', run: () => HX.setView('session') });
  registerSlash({ name: 'mixer', desc: 'Switch to Mixer view', available: () => typeof HX.setView === 'function', run: () => HX.setView('mixer') });
  registerSlash({ name: 'chats', desc: 'Show saved chats for this song', available: () => typeof HX.setAssistantTab === 'function', run: () => HX.setAssistantTab('chats') });
  registerSlash({ name: 'memory', desc: 'Open Memory & Tastes', available: () => typeof HX.setAssistantTab === 'function', run: () => HX.setAssistantTab('memory') });
  registerSlash({ name: 'history', desc: 'Open Undo History', available: () => typeof HX.setAssistantTab === 'function', run: () => HX.setAssistantTab('history') });
  registerSlash({ name: 'float', desc: 'Float the Assistant window', available: () => !!(HX.chatDock || HX.toggleAssistantFloat), run: () => HX.chatDock ? HX.chatDock.setMode('float') : HX.toggleAssistantFloat(true) });
  registerSlash({ name: 'dock', desc: 'Dock Assistant (left, right, or bottom)', available: () => !!(HX.chatDock || HX.toggleAssistantBottomDock), run: (args) => {
    const side = String(args || '').trim().toLowerCase();
    if (HX.chatDock) HX.chatDock.setMode((side === 'left' || side === 'right' || side === 'bottom') ? side : 'bottom');
    else if (HX.toggleAssistantBottomDock) HX.toggleAssistantBottomDock(side !== 'left');
  } });
  registerSlash({ name: 'help', desc: 'Show keyboard shortcuts', available: () => typeof HX.showHelp === 'function', run: () => HX.showHelp() });

  HX.chatSlash = {
    register: registerSlash,
    list: listSlash,
    match: matchSlash,
    execute: executeSlash,
  };
})();
