/* HypnoDAW · Universal DAW Command Palette (⇧⌘P).
   Instant fuzzy search across DAW actions, views, layout emulators, themes,
   saved custom workspaces, session tracks, arrangement locators, and plugins.
   100% keyboard-accessible (↑/↓/Enter/Esc), focus-trapped, Safari 15.6.1 safe. */
(function () {
  'use strict';
  const rootWin = typeof window !== 'undefined' ? window : globalThis;
  const HX = rootWin.HX || (rootWin.HX = {});
  const RECENT_KEY = 'hx_cmd_palette_recent';
  const MAX_RECENT = 6;
  const MAX_RESULTS = 42;

  let overlay = null;
  let inputEl = null;
  let listEl = null;
  let countEl = null;
  let prevFocus = null;
  let curItems = [];
  let activeIdx = 0;

  function loadRecent() {
    try {
      if (typeof localStorage === 'undefined') return [];
      const raw = localStorage.getItem(RECENT_KEY);
      const arr = raw ? JSON.parse(raw) : [];
      return Array.isArray(arr) ? arr.filter((x) => typeof x === 'string') : [];
    } catch (_) { return []; }
  }

  function pushRecent(id) {
    if (!id) return;
    const list = loadRecent().filter((x) => x !== id);
    list.unshift(id);
    try {
      if (typeof localStorage !== 'undefined') {
        localStorage.setItem(RECENT_KEY, JSON.stringify(list.slice(0, MAX_RECENT)));
      }
    } catch (_) {}
  }

  /* shortcut labels are written with Mac symbols: on Windows and Linux show Ctrl / Alt / Shift instead */
  function keyLabel(keys) {
    try { return typeof HX.prettyKey === 'function' ? HX.prettyKey(keys) : keys; } catch (_) { return keys; }
  }

  function commandFailed(e) {
    if (HX.toast) HX.toast('Command error: ' + (e && e.message ? e.message : e), 2600);
  }

  function isComposing(e) {
    return !!(e && (e.isComposing || e.keyCode === 229));
  }

  function clickSel(sel) {
    if (typeof document === 'undefined' || !document.querySelector) return false;
    const el = document.querySelector(sel);
    if (!el || el.disabled || typeof el.click !== 'function') return false;
    el.click();
    return true;
  }

  function buildItems() {
    const items = [];
    const add = (id, cat, title, subtitle, keys, keywords, run) => {
      items.push({ id, cat, title, subtitle: subtitle || '', keys: keys || '', keywords: keywords || '', run });
    };

    /* 1. Views */
    const views = [
      ['arrange', 'Arrange View', 'Timeline, clips, automation & fades', '⌘1'],
      ['session', 'Session View', 'Clip launcher grid & scenes', '⌘2'],
      ['mixer', 'Mixer View', 'Channel strips, sends, inserts & master', '⌘3'],
      ['review', 'AI Mix Review', 'Scan, A/B & live fix mix issues', '⌘4'],
      ['dj', 'DJ Mode', 'Performance FX knobs, slow-mo & decks', ''],
      ['looper', 'Loop Station', 'RC-8 multi-track live looper', ''],
      ['remix', 'Song Remixer (Remix Mode)', 'AI sample-flip, editable MIDI companions, selective FX & Session scenes', '⌘8'],
      ['modular', 'Modular Rack Plug-in', 'Patchable analog/FM synth & FX rack (Full or Half-Screen dock)', ''],
    ];
    views.forEach(([id, label, sub, k]) => {
      add('view:' + id, 'View', label, sub, k, 'view open switch ' + id, () => {
        if (typeof HX.setView === 'function') HX.setView(id);
      });
    });

    /* 2. Mode & DAW Layout Emulators */
    add('mode:simple', 'Layout', 'Switch to Simple Mode', 'Calm, beginner-friendly workspace with Quick-Start tools', '', 'beginner easy mode simple', () => {
      if (HX.layoutMode && HX.layoutMode.set) HX.layoutMode.set('simple');
    });
    add('mode:advanced', 'Layout', 'Switch to Advanced Mode', 'Full pro DAW workspace with every button & tool', '', 'pro full mode advanced', () => {
      if (HX.layoutMode && HX.layoutMode.set) HX.layoutMode.set('advanced');
    });
    const emuDefs = (HX.emulator && Array.isArray(HX.emulator.EMULATORS) && HX.emulator.EMULATORS.length)
      ? HX.emulator.EMULATORS
      : [
        { id: 'default', name: 'HypnoDAW Native Layout', description: 'Default HypnoDAW chrome', badge: 'Native' },
        { id: 'ableton', name: 'Session-style Layout', description: 'Session/Arrange control bar & right-side track headers', badge: 'Session' },
        { id: 'logic', name: 'Logic-style Layout', description: 'Dual Channel Strip Inspector, glass LCD & Smart Controls', badge: 'Logic-style' },
        { id: 'pt', name: 'PT-style Layout', description: 'Edit/Mix tools, Smart Tool & dual-green counters', badge: 'PT-style' },
        { id: 'gb', name: 'GB-style Layout', description: 'Wood/metal chrome, Quick Help & Smart Controls', badge: 'GB-style' },
        { id: 'fl', name: 'FL-style Layout', description: 'PAT/SONG switch, Playlist tools & F5–F9 toolbar', badge: 'FL-style' },
        { id: 'reaper', name: 'Action-style Layout', description: 'Action toolbar, Ripple Edit & compact TCP/MCP', badge: 'Action' },
      ];
    emuDefs.forEach((def) => {
      if (!def || !def.id) return;
      const lbl = def.name ? (def.name + (def.name.indexOf('Layout') < 0 ? ' Layout' : '')) : (def.id + ' Layout');
      add('emu:' + def.id, 'Layout', lbl, def.description || '', '⇧⌘E',
        'emulator daw layout skin ' + def.id + ' ' + (def.badge || '') + ' ' + (def.shortName || ''), () => {
          if (HX.emulator && HX.emulator.set) HX.emulator.set(def.id);
        });
    });

    /* 3. Core DAW Actions */
    add('act:play', 'Transport', 'Play / Stop', 'Toggle transport playback', 'Space', 'transport start stop', () => {
      if (typeof HX.toggle === 'function') HX.toggle();
      else clickSel('#btnPlay');
    });
    add('act:loop', 'Transport', 'Toggle Loop', 'Enable or disable transport loop brace', 'L', 'cycle repeat', () => {
      if (typeof HX.toggleLoop === 'function') HX.toggleLoop();
      else clickSel('#btnLoop');
    });
    add('act:metro', 'Transport', 'Toggle Metronome', 'Enable or disable click track', 'O', 'click tempo', () => {
      if (typeof HX.toggleMetro === 'function') HX.toggleMetro();
      else clickSel('#btnMetro');
    });
    add('act:capture', 'MIDI', 'Capture MIDI', 'Recover recently played MIDI notes without recording', '', 'retrospective record midi capture', () => {
      if (HX.captureMidi && HX.captureMidi.capture) HX.captureMidi.capture({ autoCreateMidiTrack: true });
      else clickSel('#btnCaptureMidi');
    });
    add('act:addAudio', 'Track', 'Insert Audio Track', 'Add a new stereo audio track', '⌘T', 'new track audio', () => {
      if (typeof HX.addTrack === 'function') HX.addTrack('audio');
    });
    add('act:addMidi', 'Track', 'Insert MIDI Track', 'Add a new MIDI instrument track', '⇧⌘T', 'new track midi synth', () => {
      if (typeof HX.addTrack === 'function') HX.addTrack('midi');
    });
    add('act:customDevice', 'AI', 'Create Custom MIDI Instrument / FX Device…', 'Design a custom synth, dubstep bass, or FX rack with 8 macros and optional free upgrades from the Store', '', 'custom instrument synth dubstep bass ai device plugin builder', () => {
      if (HX.customDeviceBuilder && HX.customDeviceBuilder.open) HX.customDeviceBuilder.open({ kind: 'instrument_rack' });
    });
    add('act:addReturn', 'Track', 'Insert Return / Bus Track', 'Add a new aux return bus', '⌥⌘T', 'new return aux bus', () => {
      if (typeof HX.addTrack === 'function') HX.addTrack('bus');
    });
    add('act:dupTrack', 'Track', 'Duplicate Selected Track', 'Clone selected track, clips & devices', '', 'clone track', () => {
      if (typeof HX.duplicateTrack === 'function') HX.duplicateTrack();
    });
    add('act:undo', 'Edit', 'Undo', 'Undo last edit', '⌘Z', 'revert history', () => {
      if (typeof HX.undo === 'function') HX.undo();
    });
    add('act:redo', 'Edit', 'Redo', 'Redo undone edit', '⇧⌘Z', 'history', () => {
      if (typeof HX.redo === 'function') HX.redo();
    });
    add('act:save', 'File', 'Save Session', 'Save current session state', '⌘S', 'file store', () => {
      if (typeof HX.saveSession === 'function') HX.saveSession();
    });
    add('act:saveAs', 'File', 'Save As (New Snapshot)', 'Save a new named snapshot', '⇧⌘S', 'file snapshot', () => {
      if (typeof HX.saveAsSession === 'function') HX.saveAsSession();
    });
    add('act:export', 'File', 'Export Audio / Stems…', 'Open Export dialog with WAV/FLAC/MP3 & Quick Presets', '⇧⌘R', 'render bounce mixdown stems', () => {
      if (HX.exportDialog && HX.exportDialog.open) HX.exportDialog.open();
    });
    add('act:lyricsScan', 'Lyrics', 'Scan & Edit Lyrics…', 'Scan vocal audio for lyrics, edit lines, reference fixes by lyric, or export .txt', '', 'lyrics transcribe vocal words text scan export', () => {
      if (HX.lyrics && HX.lyrics.open) HX.lyrics.open();
    });
    add('act:lyricsLane', 'View', 'Toggle Lyrics Lane', 'Show or hide the synced Lyrics lane on the Arrangement timeline', '', 'lyrics track lane timeline words', () => {
      if (HX.lyrics && HX.lyrics.toggle) HX.lyrics.toggle();
    });
    add('act:newSet', 'File', 'New Set…', 'Create a fresh Live Set or template', '⌘N', 'new project template', () => {
      if (typeof HX.openNewSetDialog === 'function') HX.openNewSetDialog();
    });
    add('act:openSet', 'File', 'Open Set / Import Project…', 'Open existing set or import .als/.logicx/.rpp', '⌘O', 'load import session project', () => {
      if (typeof HX.openOpenSetDialog === 'function') HX.openOpenSetDialog();
    });
    add('act:mono', 'Monitor', 'Toggle Master Mono Check', 'Sum Master output to Mono for phase check', '', 'stereo phase master', () => {
      if (typeof HX.toggleMonitorMono === 'function') HX.toggleMonitorMono();
    });
    add('act:dim', 'Monitor', 'Toggle Master Monitor Dim', 'Temporarily attenuate Master output level', '', 'quiet attenuate master', () => {
      if (typeof HX.toggleMonitorDim === 'function') HX.toggleMonitorDim();
    });
    add('act:cpu', 'Mixer', 'Toggle Track Performance Impact (CPU)', 'Show/hide per-track DSP load bars in Mixer', 'C', 'cpu meter dsp load performance', () => {
      if (typeof HX.togglePerformanceImpact === 'function') HX.togglePerformanceImpact();
    });
    add('act:groove', 'Tools', 'Open Groove Drummer', 'Generate breathing multi-section drum parts & fills', '', 'drums beat pattern', () => {
      if (typeof HX.openGrooveDrummer === 'function') HX.openGrooveDrummer();
      else if (HX.grooveDrummer && HX.grooveDrummer.open) HX.grooveDrummer.open();
    });
    add('act:video', 'Tools', 'Toggle Video Reference Track', 'Open floating synced video player for scoring', '', 'movie film score picture', () => {
      if (HX.videoTrack && HX.videoTrack.toggle) HX.videoTrack.toggle();
    });
    add('act:settings', 'App', 'Open Settings…', 'Audio devices, buffer latency, MIDI, plug-ins & Look', '⌘,', 'preferences audio buffer', () => {
      if (HX.settings && HX.settings.open) HX.settings.open();
    });
    add('act:whatItCanDo', 'App', 'What HypnoDAW Can Do…', 'Everything the app does, with buttons that open each part', '', 'help features overview tour start begin new learn', () => {
      if (typeof window.openWhatItCanDo === 'function') window.openWhatItCanDo();
    });
    add('act:shortcuts', 'App', 'Keyboard Shortcuts & Rebind…', 'View, search, rebind, or export keyboard shortcuts', '?', 'keys hotkeys keymap', () => {
      if (typeof HX.showHelp === 'function') HX.showHelp();
    });
    add('act:themeBuilder', 'App', 'Customize Theme & Colors…', 'Open Theme Switcher, Density & Custom Color Builder', '', 'colors dark light appearance', () => {
      const btn = typeof document !== 'undefined' && document.querySelector ? document.querySelector('#btnTheme') : null;
      if (HX.themes && HX.themes.openPopover) HX.themes.openPopover(btn);
    });
    add('act:tuning', 'Music', 'Song Key & Tuning Systems (.scl)…', 'Change global scale, A4 reference pitch, or Scala tuning', '', 'scale microtonal 432hz scala', () => {
      if (typeof HX.openSongKeyPopover === 'function') {
        HX.openSongKeyPopover();
        return;
      }
      clickSel('#btnSongKey');
    });
    add('act:splitClip', 'Edit', 'Split Clip at Playhead', 'Slice selected clip at playhead or time selection', '⌘E', 'cut slice divide region', () => {
      if (!clickSel('#btnEditSplit') && HX.toast) HX.toast('Select a clip in Arrange view to split', 2000);
    });
    add('act:dupClip', 'Edit', 'Duplicate Selected Clip', 'Duplicate selected clip or time selection', '⌘D', 'clone copy region', () => {
      if (typeof HX.duplicateClip === 'function') HX.duplicateClip();
      else clickSel('#btnEditDuplicate');
    });
    add('act:reverseClip', 'Edit', 'Reverse Selected Clip', 'Reverse audio or MIDI playback of selected clip', 'R', 'backwards flip audio', () => {
      const cid = HX.S && HX.S.ui && HX.S.ui.clipId;
      if (typeof HX.reverseClip === 'function' && cid) HX.reverseClip(cid);
      else if (HX.toast) HX.toast('Select a clip first to reverse it', 2000);
    });
    /* The selected audio clip: the same functions its right-click menu calls. */
    const selectedAudio = (what) => {
      const id = HX.S && HX.S.ui && HX.S.ui.clipId;
      const found = id && typeof HX.findClip === 'function' ? HX.findClip(id) : null;
      if (found && found.track && found.clip && found.clip.kind === 'audio') return found;
      if (HX.toast) HX.toast('Select an audio clip first ' + what, 2400);
      return null;
    };
    const onClip = (id, title, subtitle, keywords, what, run) => {
      add(id, 'Clip', title, subtitle, '', 'clip selected audio ' + keywords, () => {
        const f = selectedAudio(what);
        if (!f) return;
        Promise.resolve(run(f.track, f.clip)).catch((e) => { if (HX.toast) HX.toast(String((e && e.message) || e), 4000); });
      });
    };
    if (HX.stemSeparate && typeof HX.stemSeparate.separateClip === 'function') {
      onClip('act:clipStems4', 'Split Clip into 4 Stems', 'Vocals, drums, bass and other, each on its own track', 'separate stems vocals drums bass instrumental acapella', 'to split it into stems',
        (t, c) => HX.stemSeparate.separateClip(t, c, '4stem'));
      onClip('act:clipStems6', 'Split Clip into 6 Stems', 'Vocals, drums, bass, guitar, piano and other, each on its own track', 'separate stems vocals drums bass guitar piano', 'to split it into stems',
        (t, c) => HX.stemSeparate.separateClip(t, c, '6stem'));
    }
    if (HX.sliceMidi && typeof HX.sliceMidi.convertClip === 'function') {
      [['melody', 'Melody', 'one line of notes'], ['harmony', 'Harmony', 'chords and several notes at once'], ['drums', 'Drums', 'kick, snare and hats']].forEach(([mode, name, sub]) => {
        onClip('act:clipTo' + name, 'Audio to MIDI: ' + name, 'Writes ' + sub + ' on a new MIDI track', 'convert transcribe notes audio to midi ' + mode, 'to turn it into MIDI',
          (t, c) => HX.sliceMidi.convertClip(t, c, mode));
      });
      onClip('act:clipSlice', 'Slice Clip to MIDI Track', 'Cuts at the hits and puts the slices on pads', 'chop slices sampler pads simpler transients', 'to slice it',
        (t, c) => HX.sliceMidi.sliceClip(t, c, 'transients'));
    }
    if (typeof HX.openAiArranger === 'function') {
      onClip('act:clipRemix', 'Remix This Clip…', 'Plays the clip again in another style, with the music model on your computer', 'ai arranger remix style replay local', 'to remix it',
        () => { HX.openAiArranger('remix'); });
    }
    if (typeof HX.openHypnoJam === 'function') {
      add('act:hypnoJam', 'AI', 'AI Jam Track — HypnoJam…', 'An AI player that joins in while you play', '', 'jam from here live accompaniment bandmate hypnojam', () => { HX.openHypnoJam(); });
    }
    /* Clip Actions: one group for the selected clip, each calling the same function as its right-click menu or Tools ▾ item. */
    const onClipAction = (id, title, subtitle, keywords, what, run) => {
      add(id, 'Clip Actions', title, subtitle, '', 'clip actions selected audio ' + keywords, () => {
        const f = selectedAudio(what);
        if (!f) return;
        Promise.resolve(run(f.track, f.clip)).catch((e) => { if (HX.toast) HX.toast(String((e && e.message) || e), 4000); });
      });
    };
    if (HX.restoration && typeof HX.restoration.open === 'function') {
      onClipAction('act:clipRestore', 'Restore This Clip… (Audio Restoration)', 'Clip fix, de-click, de-hiss and de-reverb for the selected audio clip, without changing the original', 'restore restoration repair declip declick dehiss dereverb cleanup', 'to restore it',
        (t, c) => HX.restoration.open({ clip: c, track: t }));
    }
    if (HX.stemSeparate && typeof HX.stemSeparate.separateClip === 'function') {
      onClipAction('act:clipSplitStems6', 'Split Stems (6-Stem: Drums/Bass/Vocals/Guitar/Piano/Other)', 'Separates the selected audio clip into 6 stems, each on its own track', 'split stems 6-stem separate vocals drums bass guitar piano', 'to split it into stems',
        (t, c) => HX.stemSeparate.separateClip(t, c, '6stem'));
    }
    if (HX.sliceMidi && typeof HX.sliceMidi.convertClip === 'function') {
      onClipAction('act:clipAudioToMidi', 'Audio to MIDI (Selected Clip)', 'Writes the notes and chords of the selected audio clip on a new MIDI track', 'audio to midi transcribe convert notes chords harmony', 'to turn it into MIDI',
        (t, c) => HX.sliceMidi.convertClip(t, c, 'harmony'));
    }
    const arrangerOpen = HX.aiArranger && typeof HX.aiArranger.open === 'function' ? HX.aiArranger.open
      : (typeof HX.openAiArranger === 'function' ? HX.openAiArranger : null);
    if (arrangerOpen) {
      add('act:clipReplacePart', 'Clip Actions', 'Replace Part… (AI Arranger: Redo a Section)', 'Opens the AI Arranger on Redo a section, for the loop range: the model on your computer, or Lyria 4 with your own key', '', 'clip actions replace part redo section ai arranger lyria inpaint rewrite', () => {
        arrangerOpen('redo');
      });
    }
    if (typeof HX.openHypnoJam === 'function') {
      add('act:clipJamFromHere', 'Clip Actions', 'Jam From Here (HypnoJam)…', 'Opens HypnoJam, the AI player that joins in while you play', '', 'clip actions jam from here hypnojam magenta realtime accompaniment bandmate', () => {
        HX.openHypnoJam();
      });
    }
    add('act:insertMidi', 'Create', 'Insert Empty MIDI Clip', 'Create a blank MIDI clip at the playhead or selection', '⇧⌘M', 'new midi clip notes', () => {
      if (typeof HX.insertEmptyMidiClip === 'function') HX.insertEmptyMidiClip();
    });
    add('act:stepSequencer', 'Create', 'Step Sequencer (Polyrhythmic Pattern Grid)', 'Open the multi-row step sequencer with Euclidean fills, ratchets, and Print to MIDI', '⌥⇧Q', 'drum machine beat pattern channel rack sequencer', () => {
      if (HX.stepSequencer && typeof HX.stepSequencer.toggle === 'function') HX.stepSequencer.toggle();
    });
    add('act:refDeck', 'Mix', 'Reference Track A/B Deck', 'Load up to 4 commercial reference tracks with loudness matching, cue points, and live FFT spectrum', '⌥⇧R', 'reference track ab compare metric loudness master', () => {
      if (HX.refDeck && typeof HX.refDeck.toggle === 'function') HX.refDeck.toggle();
    });
    add('act:stripSilence', 'Edit', 'Strip Silence & Dynamic Split', 'Detect and remove silent gaps from the selected audio clip with threshold, padding, and auto-fades', '⌃X', 'strip silence dynamic split gate breaths trim gaps', () => {
      if (HX.stripSilence && typeof HX.stripSilence.open === 'function') HX.stripSilence.open();
    });
    add('act:audioRestoration', 'Edit', 'Audio Restoration (Clip Fix, De-Click, De-Hiss, De-Reverb)', 'Inspect and non-destructively repair clipped peaks, clicks/pops, hiss, plosives, and room reverb on a clip', '', 'restore restoration clip fix declip declick dehiss deplosive dereverb cleanup noise repair', () => {
      if (!(HX.restoration && typeof HX.restoration.open === 'function')) return;
      /* the selected audio clip, as its right-click menu would pass it; open() finds one itself otherwise */
      const id = HX.S && HX.S.ui && HX.S.ui.clipId;
      const found = id && typeof HX.findClip === 'function' ? HX.findClip(id) : null;
      const ctx = found && found.clip && found.clip.kind === 'audio' ? { clip: found.clip, track: found.track } : undefined;
      Promise.resolve(HX.restoration.open(ctx)).catch(() => { /* open() already said why */ });
    });
    add('act:arrangeSections', 'Arrange', 'Arrangement Sections Track (Arranger)', 'Reorder, duplicate, and loop-jump song sections (Intro, Verse, Chorus, Drop, Outro)', '⌥⇧A', 'arranger track song structure sections reorder verse chorus', () => {
      if (HX.arrangeSections && typeof HX.arrangeSections.toggle === 'function') HX.arrangeSections.toggle();
    });
    add('act:vcaGang', 'Mix', 'VCA Faders & Gain Staging', 'Control relative levels across assigned tracks with 4 VCA master faders and 1-click headroom trim', '⌥⇧G', 'vca fader gang group headroom gain stage trim', () => {
      if (HX.vcaGang && typeof HX.vcaGang.toggle === 'function') HX.vcaGang.toggle();
    });
    add('act:mixNotes', 'Session', 'Mix Notes & Timestamped Markers', 'Add timestamped revision checklists that jump the playhead plus per-track recall notes', '⌥⇧N', 'mix notes notepad recall markers revision checklist', () => {
      if (HX.mixNotes && typeof HX.mixNotes.toggle === 'function') HX.mixNotes.toggle();
    });
    add('act:trackFreeze', 'Track', 'Track Freeze Manager', 'Freeze heavy tracks to reclaim DSP CPU and restore exact FX states on unfreeze', '⌥⇧F', 'freeze unfreeze cpu save', () => {
      if (HX.trackFreeze && typeof HX.trackFreeze.toggle === 'function') HX.trackFreeze.toggle();
    });
    add('act:tunerGen', 'Utility', 'Chromatic Tuner & Signal Generator', 'Live pitch tuner with A4 calibration, string presets & safety-limited sine/pink/white tone generator', '⌥⇧U', 'tuner chromatic pitch tune guitar calibration sine pink white noise generator', () => {
      if (HX.tunerGen && typeof HX.tunerGen.toggle === 'function') HX.tunerGen.toggle();
    });
    add('act:masterAnalyzer', 'Metering', 'Master Analyzer & Loudness Studio', '48-band spectrum with genre tonal targets, stereo vectorscope, phase correlation & 60s LUFS history', '⌥⇧M', 'analyzer spectrum goniometer vectorscope phase correlation lufs loudness meter mastering', () => {
      if (HX.masterAnalyzer && typeof HX.masterAnalyzer.toggle === 'function') HX.masterAnalyzer.toggle();
    });
    add('act:tempoCalc', 'Utility', 'Delay & Reverb BPM Calculator', 'Tempo-synced delay ms/Hz table, reverb pre-delay/decay times & sample pitch-BPM converter', '⌥⇧D', 'delay reverb bpm calculator ms hz dotted triplet predelay pitch stretch tempo', () => {
      if (HX.tempoCalc && typeof HX.tempoCalc.toggle === 'function') HX.tempoCalc.toggle();
    });
    add('act:camelotWheel', 'Harmony', 'Camelot Wheel & Harmonic Compass', 'Interactive 24-key harmonic mixing wheel with compatible transitions & diatonic chord audition', '⌥⇧K', 'camelot wheel harmonic mixing key scale chords dj transition compass', () => {
      if (HX.camelotWheel && typeof HX.camelotWheel.toggle === 'function') HX.camelotWheel.toggle();
    });
    add('act:trackOrganizer', 'Track', 'Track Auto-Organizer & Hygiene', 'Auto-color tracks by instrument role and 1-click clear all solos, mutes & record arms', '⌥⇧O', 'track organizer auto color stem hygiene clear solos unmute disarm', () => {
      if (HX.trackOrganizer && typeof HX.trackOrganizer.toggle === 'function') HX.trackOrganizer.toggle();
    });
    add('act:speedTrainer', 'Transport', 'BPM Speed Trainer & Practice Loop', 'Instant 50%/75%/85%/100% practice speeds & progressive BPM ramp for recording tight takes', '⌥⇧B', 'speed trainer practice loop slow down half speed bpm ramp metronome', () => {
      if (HX.speedTrainer && typeof HX.speedTrainer.toggle === 'function') HX.speedTrainer.toggle();
    });
    add('act:mixSnapshots', 'Mixer', 'Mix Snapshots A/B/C/D', 'Store and instantly recall up to 4 complete mix states (faders, pan, mute/solo) with 1-click undo', '⌥⇧X', 'mix snapshots abcd recall compare balance faders', () => {
      if (HX.mixSnapshots && typeof HX.mixSnapshots.toggle === 'function') HX.mixSnapshots.toggle();
    });
    add('act:eqGuide', 'Mixer', 'Frequency & EQ Reference', 'Interactive 7-band mixing frequency chart with instrument tips and live band-pass audition', '⌥⇧E', 'frequency eq guide mud presence air sibilance instrument reference', () => {
      if (HX.eqGuide && typeof HX.eqGuide.toggle === 'function') HX.eqGuide.toggle();
    });
    add('act:monitorTranslate', 'Mixer', 'Monitor Translation & Mono Check', 'Toggle Mono Sum, Studio Dim, and inspect Laptop/Phone/Car/Club Sub translation curves', '⌥⇧L', 'monitor translation mono dim laptop phone car club sub speaker check', () => {
      if (HX.monitorTranslate && typeof HX.monitorTranslate.toggle === 'function') HX.monitorTranslate.toggle();
    });
    add('act:sessionDiag', 'Studio', 'Session Diagnostics & Latency Manager', 'Inspect per-track plugin counts, latency (ms), bypassed devices, solos, and Low-Latency toggle', '⌥⇧I', 'session diagnostics latency cpu plugins audit performance manager', () => {
      if (HX.sessionDiag && typeof HX.sessionDiag.toggle === 'function') HX.sessionDiag.toggle();
    });
    add('act:sendMatrix', 'Studio', 'Send & Sidechain Routing Matrix', 'Console matrix of Track → Return sends (dB, Pre/Post) plus 1-click Kick→Bass & Vocal sidechain ducking', '⌥⇧Y', 'send matrix sidechain routing bus return ducking kick bass reverb', () => {
      if (HX.sendMatrix && typeof HX.sendMatrix.toggle === 'function') HX.sendMatrix.toggle();
    });
    add('act:chordPads', 'Studio', 'Chord Pads & Progression Builder', '8 key-locked tactile chord pads with live audition, voicings (Triad/7th/9th/Open), hit progressions, and 1-click Insert to MIDI Track', '⌥⇧C', 'chord pads progression builder midi harmony scale keys triad 7th 9th', () => {
      if (HX.chordPads && typeof HX.chordPads.toggle === 'function') HX.chordPads.toggle();
    });
    add('act:tapMetro', 'Studio', 'Tap Tempo & Metronome Studio', 'Tactile tap-tempo pad with jitter readout, ½×/2× time, odd-meter click audition, and 1-click Apply BPM', '⌥⇧J', 'tap tempo metronome click bpm meter subdivision woodblock', () => {
      if (HX.tapMetro && typeof HX.tapMetro.toggle === 'function') HX.tapMetro.toggle();
    });
    add('act:gainStaging', 'Studio', 'Gain Staging & Headroom Assistant', 'Visualize per-track peak headroom against -6/-12/-18 dB targets and proportionally trim all faders in 1 undo step', '⌥⇧W', 'gain staging headroom trim normalize faders clipping mix level', () => {
      if (HX.gainStaging && typeof HX.gainStaging.toggle === 'function') HX.gainStaging.toggle();
    });
    add('act:midiHumanize', 'Studio', 'MIDI Humanize, Strum & Scale-Snap', 'Humanize MIDI timing & velocity, strum chords, adjust legato/staccato gate, octave shift, or snap notes to Song Key', '⌥⇧Z', 'midi humanize strum chord scale snap quantize legato staccato octave feel', () => {
      if (HX.midiHumanize && typeof HX.midiHumanize.toggle === 'function') HX.midiHumanize.toggle();
    });
    add('act:askAiSel', 'AI', 'Ask AI About Current Selection…', 'Ask the AI Assistant to edit, remix, automate, or layer on your selected track, clip, or time range', '', 'ask ai selection clip track section remix automate layer prompt', () => {
      if (typeof HX.askAIForSelection !== 'function') return;
      const S = HX.S || {};
      const ts = S.ui && S.ui.timeSel && S.ui.timeSel.end > S.ui.timeSel.start + 1e-6 ? S.ui.timeSel : null;
      const tr = S.ui && S.ui.trackId && HX.track ? HX.track(S.ui.trackId) : null;
      const fc = S.ui && S.ui.clipId && HX.findClip ? HX.findClip(S.ui.clipId) : null;
      if (ts) HX.askAIForSelection({ kind: 'section', startBeat: ts.start, endBeat: ts.end, track: tr });
      else if (fc) HX.askAIForSelection({ kind: 'clip', track: fc.track, clip: fc.clip });
      else if (tr) HX.askAIForSelection({ kind: 'track', track: tr });
      else HX.askAIForSelection({ kind: 'song' });
    });
    /* Human-first studio tools: one place (HX.studioTools in app.js) knows how to open each of them */
    [
      ['timeTravel', 'Studio', 'Time Travel: Versions & Milestones', 'Save, restore, or branch song milestones', 'time travel versions history milestone snapshot restore branch backup'],
      ['ampStudio', 'Studio', 'Amp & Tone Studio', 'Amps, cabs and pedals for guitar and bass, plus tone match to a recording you love', 'amp tone studio guitar bass cab pedal tone match rig modeler'],
      ['collab', 'Session', 'Share & Mobile Collab', 'Let bandmates hear the song on their phone, mute parts to practise and leave notes', 'share link mobile collab bandmate overdub phone invite comments'],
      ['voiceConvert', 'AI', 'Voice Convert', 'Hear your vocal in another voice on a new track, with your vibrato and breaths kept', 'voice convert change singer timbre vocal seed rvc'],
      ['deepStems', 'AI', 'Deep Stem Separation', 'Split drums into kit pieces, lead from backing vocals, or a dry vocal from its room', 'deep stem separation explode drums kick snare lead backing vocals reverb split unmix'],
      ['humanFeel', 'AI', 'Human Feel Profile', 'Choose how much of your timing and dynamics the AI keeps, and see what it has learned', 'human feel profile groove timing preferences learned bandmate support level'],
    ].forEach(([id, cat, title, sub, words]) => {
      add('act:' + id, cat, title, sub, '', words, () => {
        if (HX.studioTools && typeof HX.studioTools[id] === 'function') HX.studioTools[id]();
      });
    });
    add('act:stemBatch', 'AI', 'Split Stems of Many Clips or Files', 'The selected audio clips, or files and folders you choose, one after another in the background', '', 'batch stems split separate many clips files folder queue unmix', () => {
      if (HX.studioTools && typeof HX.studioTools.stemBatch === 'function') HX.studioTools.stemBatch();
    });
    add('act:automixGenres', 'AI', 'Auto-Mix & Master Genres', '20 gentle genre starting points for the Master (tone & gentle compression), with a slider for your dynamics', '', 'auto mix automix master mastering genre genres preset human dynamics loudness lufs glue chain', () => {
      if (HX.studioTools && typeof HX.studioTools.automixGenres === 'function') HX.studioTools.automixGenres();
    });
    add('act:openRecent', 'File', 'Open Recent & Autosaved Sessions', 'Browse recent sets, crash-recovery (.pending), autosaves (.bak), and snapshots', '', 'open recent autosave recovery crash backup snapshot file menu', () => {
      if (typeof HX.openFileMenuPopover === 'function') {
        HX.openFileMenuPopover();
      } else {
        const btn = HX.$ && HX.$('#btnFileMenu');
        if (btn) btn.click();
      }
    });
    [
      ['all', 'Show All Tracks', 'Clear active track role filter'],
      ['vox', 'Filter Tracks: Vocals', 'Show only Vocal & Harmony channels in Mixer and Arrange'],
      ['drums', 'Filter Tracks: Drums', 'Show only Drum & Percussion channels'],
      ['bass', 'Filter Tracks: Bass', 'Show only Bass & 808 channels'],
      ['guitar', 'Filter Tracks: Guitars & Strings', 'Show only Guitar & String channels'],
      ['keys', 'Filter Tracks: Keys & Synths', 'Show only Keys, Piano & Synth channels'],
      ['bus', 'Filter Tracks: Buses & Returns', 'Show only Group, Return & FX Bus channels'],
    ].forEach(([rid, title, sub]) => {
      add('act:roleFilter:' + rid, 'Mixer', title, sub, '', 'filter role tracks mixer console ' + rid, () => {
        if (typeof HX.setTrackRoleFilter === 'function') HX.setTrackRoleFilter(rid);
      });
    });
    add('act:quantizeClip', 'MIDI', 'Quantize Selected Clip', 'Snap MIDI notes to the current grid', '⌘U', 'timing tighten grid', () => {
      if (typeof HX.quantizeSelectedClip === 'function') HX.quantizeSelectedClip();
    });
    add('act:consolidateScene', 'Session', 'Consolidate Time to New Scene', 'Capture Arrangement loop/selection into a new Session scene', '⇧⌘I', 'session scene capture', () => {
      if (typeof HX.consolidateTimeToNewScene === 'function') HX.consolidateTimeToNewScene();
    });
    add('act:foldAll', 'Track', 'Fold All Track Groups', 'Collapse every track group in Arrange & Mixer', '', 'collapse hide groups', () => {
      if (HX.groups && typeof HX.groups.foldAll === 'function') HX.groups.foldAll(true);
    });
    add('act:unfoldAll', 'Track', 'Unfold All Track Groups', 'Expand every track group in Arrange & Mixer', '', 'expand show groups', () => {
      if (HX.groups && typeof HX.groups.foldAll === 'function') HX.groups.foldAll(false);
    });
    add('act:autoColorTracks', 'Track', 'Auto-Color All Tracks (Studio Spectrum)', 'Assign distinct studio spectrum colors across all tracks & clips', '', 'rainbow palette organize color', () => {
      const sess = HX.S && HX.S.session;
      const trks = (sess && Array.isArray(sess.tracks)) ? sess.tracks : [];
      const pal = (Array.isArray(HX.RAINBOW_PALETTE) && HX.RAINBOW_PALETTE.length)
        ? HX.RAINBOW_PALETTE
        : ['#e05a47', '#e88b3a', '#e6c24a', '#52c97a', '#3cb7c9', '#5aa8ff', '#9c7bf2', '#e066a6'];
      const ops = [];
      let coloredTracks = 0;
      trks.forEach((tr) => {
        if (!tr || tr.isMaster) return;
        const c = pal[coloredTracks % pal.length];
        coloredTracks++;
        if (tr.color !== c) {
          ops.push({ trackId: tr.id, param: 'color', before: tr.color || null, after: c });
        }
        if (Array.isArray(tr.clips)) {
          tr.clips.forEach((cl) => {
            if (cl && cl.color !== c) {
              ops.push({ trackId: tr.id, param: 'clipColor', key: cl.id, before: cl.color || null, after: c });
            }
          });
        }
      });
      if (!ops.length) {
        if (HX.toast) HX.toast('All tracks already match studio spectrum colors', 2000);
        return;
      }
      if (typeof HX.commit === 'function') {
        HX.commit('Auto-color ' + coloredTracks + ' tracks', ops);
      } else {
        ops.forEach((op) => {
          const tr = HX.track && HX.track(op.trackId);
          if (!tr) return;
          if (op.param === 'color') tr.color = op.after;
          else if (op.param === 'clipColor' && Array.isArray(tr.clips)) {
            const cl = tr.clips.find((x) => x && x.id === op.key);
            if (cl) cl.color = op.after;
          }
        });
      }
      if (HX.arrange) HX.arrange.dirty = true;
      if (HX.emit) HX.emit('session-light');
      if (HX.toast) HX.toast('Auto-colored ' + coloredTracks + ' tracks across studio spectrum', 2000);
    });
    add('act:assignTrackColorClips', 'Track', 'Assign Track Color to All Clips', 'Match every clip color to its parent track color', '', 'color sync clips track', () => {
      const sess = HX.S && HX.S.session;
      const trks = (sess && Array.isArray(sess.tracks)) ? sess.tracks : [];
      const ops = [];
      trks.forEach((tr) => {
        if (!tr || tr.isMaster || !tr.color || !Array.isArray(tr.clips)) return;
        tr.clips.forEach((cl) => {
          if (cl && cl.color !== tr.color) {
            ops.push({ trackId: tr.id, param: 'clipColor', key: cl.id, before: cl.color || null, after: tr.color });
          }
        });
      });
      if (!ops.length) {
        if (HX.toast) HX.toast('All clips already match their track colors', 2000);
        return;
      }
      if (typeof HX.commit === 'function') {
        HX.commit('Assign track colors to clips', ops);
      } else {
        ops.forEach((op) => {
          const tr = HX.track && HX.track(op.trackId);
          const cl = tr && Array.isArray(tr.clips) ? tr.clips.find((x) => x && x.id === op.key) : null;
          if (cl) cl.color = op.after;
        });
      }
      if (HX.arrange) HX.arrange.dirty = true;
      if (HX.emit) HX.emit('session-light');
      if (HX.toast) HX.toast('Matched ' + ops.length + ' clips to their track colors', 2000);
    });
    add('act:midiMap', 'MIDI', 'Toggle MIDI Map Mode', 'Click any control and move a hardware knob/fader to map CC', '⌘M', 'controller learn hardware cc', () => {
      if (HX.midiMap && typeof HX.midiMap.toggleMapMode === 'function') HX.midiMap.toggleMapMode();
      else clickSel('#btnMidiMap');
    });
    add('act:keyMap', 'MIDI', 'Toggle Key Map Mode', 'Map computer keyboard keys directly to DAW buttons & clips', '⌥⌘K', 'hotkey learn trigger', () => {
      if (HX.keyMap && typeof HX.keyMap.toggleMode === 'function') HX.keyMap.toggleMode();
      else clickSel('#btnKeyMap');
    });
    add('act:trackDelay', 'Mixer', 'Toggle Track Delay Controls', 'Show/hide per-track millisecond delay offset in Mixer', 'D', 'latency offset ms mixer', () => {
      if (typeof HX.toggleTrackDelay === 'function') HX.toggleTrackDelay();
    });
    add('act:lowLatency', 'Audio', 'Toggle Low-Latency Monitoring', 'Bypass high-latency plug-ins while recording', '', 'record zero latency buffer', () => {
      if (HX.lowLatency && typeof HX.lowLatency.toggle === 'function') HX.lowLatency.toggle();
      else clickSel('#btnLowLatency');
    });

    /* 4. Themes & Saved Custom Workspaces */
    const themeList = (HX.themes && Array.isArray(HX.themes.THEMES)) ? HX.themes.THEMES : [];
    themeList.forEach((th) => {
      if (!th || !th.id) return;
      const thLabel = th.label || th.name || th.id;
      add('theme:' + th.id, 'Theme', 'Theme: ' + thLabel, 'Switch color theme', '', 'color skin appearance ' + th.id + ' ' + thLabel, () => {
        if (typeof HX.setTheme === 'function') HX.setTheme(th.id);
        else if (HX.themes && HX.themes.setTheme) HX.themes.setTheme(th.id);
      });
    });
    const workspaces = (HX.layoutMode && typeof HX.layoutMode.listWorkspaces === 'function')
      ? HX.layoutMode.listWorkspaces()
      : [];
    workspaces.forEach((ws) => {
      if (!ws || !ws.name) return;
      add('ws:' + ws.name, 'Workspace', 'Workspace: ' + ws.name, 'Load saved custom workspace preset', '', 'custom layout preset', () => {
        if (HX.layoutMode && HX.layoutMode.loadWorkspace) HX.layoutMode.loadWorkspace(ws.name);
      });
    });

    /* 5. Live Session Tracks & Locators */
    const sess = HX.S && HX.S.session;
    const tracks = (sess && Array.isArray(sess.tracks)) ? sess.tracks : [];
    tracks.forEach((t, idx) => {
      if (!t || !t.id) return;
      add('track:' + t.id, 'Track', 'Select Track: ' + (t.name || ('Track ' + (idx + 1))),
        (t.kind ? String(t.kind).toUpperCase() : 'AUDIO') + (t.mute ? ' · Muted' : '') + (t.solo ? ' · Solo' : ''),
        '', 'jump focus channel strip', () => {
          if (typeof HX.select === 'function') HX.select(t.id);
        });
    });
    const locs = (sess && Array.isArray(sess.locators)) ? sess.locators : [];
    locs.forEach((l) => {
      if (!l) return;
      const barNum = Math.floor(HX.barOf ? HX.barOf(l.beat) : (Number(l.beat) || 0) / 4 + 1);
      add('loc:' + (l.id || l.name), 'Locator', 'Jump to: ' + (l.name || ('Bar ' + barNum)),
        'Bar ' + barNum + ' (beat ' + (Number(l.beat) || 0) + ')', '', 'section marker locator', () => {
          if (HX.locators && typeof HX.locators.jumpTo === 'function' && l.id) HX.locators.jumpTo(l.id);
          else if (typeof HX.locate === 'function') HX.locate(Number(l.beat) || 0);
        });
    });

    /* 6. Browser Devices / Plugins (quick-add to selected track) */
    const seenDev = new Set();
    if (typeof HX.browserDeviceItems === 'function') {
      const devList = HX.browserDeviceItems();
      for (let i = 0; i < devList.length; i++) {
        const entry = devList[i];
        const it = entry && entry.item;
        if (!it || !it.name || seenDev.has(it.name)) continue;
        seenDev.add(it.name);
        add('dev:' + entry.k + ':' + it.name, 'Device', 'Add ' + it.name,
          entry.label + ' → selected track', '', 'plugin effect synth insert ' + entry.label.toLowerCase(), () => {
            if (typeof HX.activateBrowserItem === 'function') {
              HX.activateBrowserItem(entry.k, it);
            }
          });
      }
    }
    const livePlugins = (HX.liveEngine && Array.isArray(HX.liveEngine.plugins)) ? HX.liveEngine.plugins : [];
    for (let i = 0; i < livePlugins.length; i++) {
      const p = livePlugins[i];
      if (!p || !p.name || seenDev.has(p.name)) continue;
      seenDev.add(p.name);
      add('liveplug:' + (p.pluginId || p.name), 'Plug-in', 'Add ' + p.name,
        (p.type || 'Plug-in') + ' → selected track', '', 'vst3 au lv2 clap plugin effect', () => {
          if (typeof HX.insertPlugin === 'function') HX.insertPlugin(null, p);
        });
    }

    return items;
  }

  /* The studio's own tools come before "Add <plug-in>" when both match a word ("genre"), unless the person typed "add …" */
  function fuzzyScore(item, q) {
    const score = matchScore(item, q);
    const quickAdd = item.cat === 'Device' || item.cat === 'Plug-in';
    if (!q || !quickAdd || score <= 0 || score >= 1000 || q.startsWith('add ')) return score;
    return Math.max(1, score - 30);
  }

  function matchScore(item, q) {
    if (!q) return 1;
    const title = String(item.title || '').toLowerCase();
    const titleNorm = title.replace(/[-–—]/g, ' ');   /* "auto mix" finds "Auto-Mix"; same length, so positions agree */
    const hay = (title + ' ' + item.cat + ' ' + item.subtitle + ' ' + item.keywords).toLowerCase();
    if (title === q || titleNorm === q) return 1000;
    if (title.startsWith(q) || titleNorm.startsWith(q)) return 600;
    const idxRaw = title.indexOf(q);
    const idxTitle = idxRaw >= 0 ? idxRaw : titleNorm.indexOf(q);
    if (idxTitle >= 0) {
      const atWordStart = idxTitle === 0 || /[\s\-_/:&()]/.test(title[idxTitle - 1]);
      return (atWordStart ? 500 : 400) - idxTitle;
    }
    const tokens = q.split(/\s+/).filter(Boolean);
    if (tokens.length > 1 && tokens.every((tk) => hay.includes(tk))) return 320;
    const idxHay = hay.indexOf(q);
    if (idxHay >= 0) return 220 - Math.min(100, idxHay);
    /* Subsequence fuzzy match on title */
    let ti = 0;
    for (let qi = 0; qi < q.length; qi++) {
      ti = title.indexOf(q[qi], ti);
      if (ti < 0) return 0;
      ti++;
    }
    return 90;
  }

  function search(query) {
    const q = String(query || '').trim().toLowerCase();
    const all = buildItems();
    if (!q) {
      const recentIds = loadRecent();
      const recentMap = new Map(recentIds.map((id, i) => [id, i]));
      const recents = [];
      const rest = [];
      all.forEach((it) => {
        if (recentMap.has(it.id)) recents.push(Object.assign({}, it, { cat: 'Recent', _rIdx: recentMap.get(it.id) }));
        else rest.push(it);
      });
      recents.sort((a, b) => a._rIdx - b._rIdx);
      return recents.concat(rest).slice(0, MAX_RESULTS);
    }
    const scored = [];
    for (let i = 0; i < all.length; i++) {
      const s = fuzzyScore(all[i], q);
      if (s > 0) scored.push({ item: all[i], s });
    }
    scored.sort((a, b) => b.s - a.s);
    return scored.slice(0, MAX_RESULTS).map((x) => x.item);
  }

  function renderList() {
    if (!listEl || typeof HX.h !== 'function') return;
    const h = HX.h;
    if (listEl.replaceChildren) listEl.replaceChildren();
    else listEl.innerHTML = '';
    if (countEl) countEl.textContent = curItems.length + (curItems.length === 1 ? ' command' : ' commands');
    if (!curItems.length) {
      listEl.append(h('div.cmdp-empty', null, 'No matching commands — try "mixer", "export", "mono", or a track name.'));
      return;
    }
    activeIdx = Math.max(0, Math.min(activeIdx, curItems.length - 1));
    curItems.forEach((it, idx) => {
      const row = h('button.cmdp-item' + (idx === activeIdx ? '.on' : ''), {
        type: 'button',
        role: 'option',
        'aria-selected': String(idx === activeIdx),
        'data-idx': String(idx),
        onmouseenter: () => setActive(idx, false),
        onclick: () => executeItem(it),
      },
        h('span.cmdp-cat', null, it.cat),
        h('span.cmdp-main', null,
          h('span.cmdp-title', null, it.title),
          it.subtitle ? h('span.cmdp-sub', null, it.subtitle) : null),
        it.keys ? h('kbd.cmdp-kbd', null, keyLabel(it.keys)) : null);
      listEl.append(row);
    });
  }

  function setActive(idx, scrollIntoView) {
    if (!curItems.length) return;
    activeIdx = (idx + curItems.length) % curItems.length;
    if (!listEl || !listEl.querySelectorAll) return;
    const rows = listEl.querySelectorAll('.cmdp-item');
    rows.forEach((r, i) => {
      const on = i === activeIdx;
      if (r.classList) r.classList.toggle('on', on);
      if (r.setAttribute) r.setAttribute('aria-selected', String(on));
      if (on && scrollIntoView && typeof r.scrollIntoView === 'function') {
        try { r.scrollIntoView({ block: 'nearest' }); } catch (_) {}
      }
    });
  }

  function executeItem(it) {
    if (!it) return false;
    close(false);
    pushRecent(it.id);
    try {
      if (typeof it.run === 'function') {
        const out = it.run();
        /* many commands finish later (save, export, add track): a late failure must be shown too */
        if (out && typeof out.then === 'function' && typeof out.catch === 'function') out.catch(commandFailed);
      }
      return true;
    } catch (e) {
      commandFailed(e);
      return false;
    }
  }

  function ensureOverlay() {
    if (overlay || typeof document === 'undefined' || !HX.h) return overlay;
    const h = HX.h;
    inputEl = h('input#cmdPaletteInput.cmdp-input', {
      type: 'search',
      placeholder: 'Type a command, layout, theme, track, locator, or plug-in…',
      'aria-label': 'Search DAW commands',
      autocomplete: 'off',
      spellcheck: 'false',
      oninput: () => {
        curItems = search(inputEl.value);
        activeIdx = 0;
        renderList();
      },
    });
    countEl = h('span.cmdp-count', null, '');
    listEl = h('div.cmdp-list', { role: 'listbox', 'aria-label': 'Matching DAW commands' });
    const dlg = h('div.cmdp-dlg', {
      role: 'dialog',
      'aria-modal': 'true',
      'aria-label': 'Command Palette',
      onclick: (e) => e && e.stopPropagation && e.stopPropagation(),
    },
      h('div.cmdp-head', null, inputEl, h('kbd.cmdp-hint', null, 'Esc')),
      listEl,
      h('div.cmdp-foot', null,
        h('span', null, '↑↓ Navigate · ↩ Run · Esc Close'),
        countEl));
    overlay = h('div.overlay.cmdp-ov#cmdPaletteOverlay', {
      hidden: true,
      onclick: () => close(true),
    }, dlg);
    overlay.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        e.preventDefault(); e.stopPropagation();
        close(true);
      } else if (e.key === 'ArrowDown') {
        e.preventDefault(); e.stopPropagation();
        setActive(activeIdx + 1, true);
      } else if (e.key === 'ArrowUp') {
        e.preventDefault(); e.stopPropagation();
        setActive(activeIdx - 1, true);
      } else if (e.key === 'Enter') {
        /* Enter that only confirms a word in a Japanese/Chinese/Korean input method must not run a command */
        if (isComposing(e)) return;
        e.preventDefault(); e.stopPropagation();
        if (curItems[activeIdx]) executeItem(curItems[activeIdx]);
      } else if (e.key === 'Tab') {
        e.preventDefault();
        setActive(activeIdx + (e.shiftKey ? -1 : 1), true);
      }
    });
    if (document.body) document.body.append(overlay);
    return overlay;
  }

  function isOpen() {
    return !!(overlay && !overlay.hidden);
  }

  function open(initialQuery) {
    ensureOverlay();
    if (!overlay) return false;
    /* opened again while already open: keep the place to go back to (not the palette's own search box) */
    if (overlay.hidden || !prevFocus) {
      const act = typeof document !== 'undefined' ? document.activeElement : null;
      prevFocus = (act && !(overlay.contains && overlay.contains(act))) ? act : null;
    }
    if (inputEl) inputEl.value = initialQuery != null ? String(initialQuery) : '';
    curItems = search(inputEl ? inputEl.value : '');
    activeIdx = 0;
    renderList();
    overlay.hidden = false;
    if (inputEl && typeof inputEl.focus === 'function') {
      try { inputEl.focus(); } catch (_) {}
    }
    return true;
  }

  function close(restoreFocus) {
    if (!overlay || overlay.hidden) return false;
    /* A hidden search box must not keep the keyboard focus: some browsers (Safari 15) leave it there, and
       then every app shortcut acts as if a text field were still in use. */
    const act = typeof document !== 'undefined' ? document.activeElement : null;
    const hadFocus = !!(act && overlay.contains && overlay.contains(act));
    overlay.hidden = true;
    if (hadFocus && typeof act.blur === 'function') {
      try { act.blur(); } catch (_) {}
    }
    const back = prevFocus;
    prevFocus = null;
    if (restoreFocus !== false && back && back.isConnected !== false && typeof back.focus === 'function') {
      try { back.focus(); } catch (_) {}
    }
    return true;
  }

  function toggle() {
    return isOpen() ? close(true) : open('');
  }

  if (typeof document !== 'undefined' && document.addEventListener) {
    document.addEventListener('keydown', (e) => {
      const mod = !!(e.metaKey || e.ctrlKey);
      if (mod && e.shiftKey && !e.altKey && (e.key === 'P' || e.key === 'p' || e.code === 'KeyP')) {
        if (HX.noEngineScreen && HX.noEngineScreen()) return;
        if (!isOpen() && HX.modalOpen && HX.modalOpen()) return;
        e.preventDefault();
        e.stopImmediatePropagation();
        toggle();
        return;
      }
      if (!isOpen()) return;
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopImmediatePropagation();
        close(true);
      } else if (e.key === 'Tab') {
        e.preventDefault();
        e.stopImmediatePropagation();
        if (inputEl && document.activeElement !== inputEl && typeof inputEl.focus === 'function') {
          try { inputEl.focus(); } catch (_) {}
        }
        setActive(activeIdx + (e.shiftKey ? -1 : 1), true);
      } else if (overlay && overlay.contains && !overlay.contains(e.target)) {
        /* A click on the list's scroll bar or an empty part of the palette takes the focus off the search
           box. Bring it back, so typing, the arrows and Enter keep working in the palette and never reach
           the song behind it. */
        if (inputEl && typeof inputEl.focus === 'function') {
          try { inputEl.focus(); } catch (_) {}
        }
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
          e.preventDefault();
          e.stopImmediatePropagation();
          setActive(activeIdx + (e.key === 'ArrowDown' ? 1 : -1), true);
        } else if (e.key === 'Enter') {
          if (isComposing(e)) return;
          e.preventDefault();
          e.stopImmediatePropagation();
          if (curItems[activeIdx]) executeItem(curItems[activeIdx]);
        } else if (!e.metaKey && !e.ctrlKey) {
          e.stopImmediatePropagation();
        }
      }
    }, true);
    const bindMenuTrigger = () => {
      const btn = document.querySelector && document.querySelector('#btnHelpCmdPalette');
      if (btn && !btn._cmdpBound) {
        btn._cmdpBound = true;
        btn.addEventListener('click', () => {
          const pop = document.querySelector && document.querySelector('#helpPop');
          if (pop) pop.hidden = true;
          open('');
        });
      }
    };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bindMenuTrigger);
    else bindMenuTrigger();
  }

  HX.commandPalette = {
    open,
    close,
    toggle,
    isOpen,
    buildItems,
    search,
    run: (id) => {
      const it = buildItems().find((x) => x.id === id);
      return it ? executeItem(it) : false;
    },
  };
})();
