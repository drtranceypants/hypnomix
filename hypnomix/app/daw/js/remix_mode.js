/* HypnoDAW · Full Remix Mode View (window.HX.remixMode)
 * Mounted inside #viewRemix (#tabRemix / ⌘8) via HX.remixView auto-handoff.
 * Gives producers full creative control over genre, effects & sampling techniques,
 * instruments/tracks to touch (always keeping ALL vocal harmonies together),
 * groove vs. AI beat grid, structure, song length, variation, drums/buildups/breakdowns,
 * stackable Arrangement placement right beside existing songs, and optional Session View scenes.
 */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX) return;
  const h = HX.h;

  const FEATURED_GENRES = [
    { id: 'sample_flip', label: 'Sample Flip / Breakbeat' },
    { id: 'organic_indie', label: 'Organic Indie Folk' },
    { id: 'astral_trance', label: 'Astral Trance' },
    { id: 'dubstep', label: 'Dubstep' },
    { id: 'house', label: 'House' },
    { id: 'dnb', label: 'Drum & Bass' },
    { id: 'hiphop', label: 'Hip-Hop / Boom-Bap' },
    { id: 'lofi', label: 'Lo-Fi' },
    { id: 'trap', label: 'Trap' },
    { id: 'pop', label: 'Pop' },
    { id: 'rnb', label: 'R&B / Neo-Soul' },
    { id: 'funk', label: 'Funk' },
    { id: 'ambient', label: 'Ambient' },
  ];

  const BREAKDOWN_STYLES = [
    { id: 'auto_vary', label: 'Auto-Vary Per Version' },
    { id: 'warm_pad_bridge', label: 'Warm Pad & Shimmer Bridge' },
    { id: 'filter_washout', label: 'Filter Washout -> Drop' },
    { id: 'halftime_pocket', label: 'Half-Time Groove Pocket' },
    { id: 'arp_drift', label: 'Chord-Locked Arp Drift' },
  ];

  const FALLBACK_GENRES = {
    sample_flip: {
      id: 'sample_flip',
      label: 'Sample Flip / Breakbeat',
      default_substyle: 'psych_breakbeat',
      substyles: {
        psych_breakbeat: { id: 'psych_breakbeat', label: 'Psych Breakbeat & Reverse Swells', bpm: 106 },
        soul_chop: { id: 'soul_chop', label: 'Soul & Guitar Sample Chop', bpm: 94 },
        lofi_flip: { id: 'lofi_flip', label: 'Dusty Tape Flip', bpm: 86 },
      },
    },
    dubstep: {
      id: 'dubstep',
      label: 'Dubstep',
      default_substyle: 'melodic_chill',
      substyles: {
        melodic_chill: { id: 'melodic_chill', label: 'Melodic / Chill Dubstep', bpm: 140 },
        deep_half: { id: 'deep_half', label: 'Deep Half-Time', bpm: 140 },
      },
    },
    house: {
      id: 'house',
      label: 'House',
      default_substyle: 'deep_house',
      substyles: {
        deep_house: { id: 'deep_house', label: 'Deep House', bpm: 122 },
      },
    },
    dnb: {
      id: 'dnb',
      label: 'Drum & Bass',
      default_substyle: 'liquid_dnb',
      substyles: {
        liquid_dnb: { id: 'liquid_dnb', label: 'Liquid DnB', bpm: 174 },
      },
    },
    hiphop: {
      id: 'hiphop',
      label: 'Hip-Hop / Boom-Bap',
      default_substyle: 'classic_boombap',
      substyles: {
        classic_boombap: { id: 'classic_boombap', label: 'Boom-Bap / Modern Hip-Hop', bpm: 92 },
      },
    },
    lofi: {
      id: 'lofi',
      label: 'Lo-Fi',
      default_substyle: 'dusty_lofi',
      substyles: {
        dusty_lofi: { id: 'dusty_lofi', label: 'Dusty Lo-Fi', bpm: 82 },
      },
    },
    trap: {
      id: 'trap',
      label: 'Trap',
      default_substyle: 'modern_trap',
      substyles: {
        modern_trap: { id: 'modern_trap', label: 'Modern Trap', bpm: 140 },
      },
    },
    pop: {
      id: 'pop',
      label: 'Pop',
      default_substyle: 'modern_pop',
      substyles: {
        modern_pop: { id: 'modern_pop', label: 'Modern Pop', bpm: 118 },
      },
    },
    rnb: {
      id: 'rnb',
      label: 'R&B / Neo-Soul',
      default_substyle: 'neo_soul',
      substyles: {
        neo_soul: { id: 'neo_soul', label: 'Neo-Soul', bpm: 92 },
      },
    },
    funk: {
      id: 'funk',
      label: 'Funk',
      default_substyle: 'classic_funk',
      substyles: {
        classic_funk: { id: 'classic_funk', label: 'Classic Funk', bpm: 110 },
      },
    },
    ambient: {
      id: 'ambient',
      label: 'Ambient',
      default_substyle: 'cinematic_ambient',
      substyles: {
        cinematic_ambient: { id: 'cinematic_ambient', label: 'Cinematic Ambient', bpm: 80 },
      },
    },
    organic_indie: {
      id: 'organic_indie',
      label: 'Organic Indie Folk',
      default_substyle: 'warm_tape_folk',
      substyles: {
        warm_tape_folk: { id: 'warm_tape_folk', label: 'Warm Tape Folk & 64-Pad Drum Machine', bpm: 96 },
        chamber_swell: { id: 'chamber_swell', label: 'Chamber Strings & Shimmer Tail', bpm: 88 },
      },
    },
    astral_trance: {
      id: 'astral_trance',
      label: 'Astral Trance',
      default_substyle: 'euphoric_astral',
      substyles: {
        euphoric_astral: { id: 'euphoric_astral', label: 'Euphoric Chord-Locked Arps & Pads', bpm: 136 },
        progressive_drift: { id: 'progressive_drift', label: 'Progressive Astral Washout', bpm: 128 },
      },
    },
  };

  const SPEED_TIERS = [
    {
      id: 'fast',
      label: 'Fast · Live',
      eta: 'Instant',
      desc: 'Live performance mode: quick remix, Session scenes & 16-pad sample kit on the fly.',
    },
    {
      id: 'medium',
      label: 'Medium · Studio',
      eta: '1–3 min',
      desc: 'Balanced remix with matched levels/reverb, guitar & violin loops, and scenes.',
    },
    {
      id: 'slow',
      label: 'Slow · Deep Craft',
      eta: 'Deep pass',
      desc: 'Prolonged producer pass with 8–16 bar arcs, turnarounds, risers & lush hall FX.',
    },
  ];

  const LOOP_LENGTH_OPTIONS = [
    { id: 2, label: '2 Bars' },
    { id: 4, label: '4 Bars' },
    { id: 8, label: '8 Bars' },
    { id: 16, label: '16 Bars' },
  ];

  const DEFAULT_TECHNIQUES = [
    { id: 'reverse_pad_swells', label: 'Reverse Pad Swells', desc: 'Beat-synced reversed pad blooms into every bar.' },
    { id: 'reverse_guitar_swells', label: 'Reverse Guitar / Melody Swells', desc: 'Your guitar, or your keys when there is no guitar, reversed with soft tape edges.' },
    { id: 'guitar_chops', label: 'Guitar / Melody Chops', desc: 'Resequences guitar & melody phrases locked to chords.' },
    { id: 'beat_shifted_layers', label: 'Beat-Shifted Overdubs', desc: 'Wide stereo layer shifted back 1-2 beats for fresh rhythm.' },
    { id: 'vocal_chops', label: 'Vocal & Harmony Loops', desc: 'Reverbed lead + all harmony phrase echoes in transitions.' },
    { id: 'strings_violin_loops', label: 'Rising Violin & Strings', desc: 'Longer 4-16 bar violin layers rising & falling in hall reverb.' },
    { id: 'longer_phrase_loops', label: 'Longer Phrase Loops (4-8 Bar)', desc: 'Full 4-8 bar evolving guitar & vocal loops instead of short chops.' },
    { id: 'match_reverb_fx', label: 'Match Original Levels & Reverb', desc: 'Preserves your song\'s original vocal presence and lush hall tail.' },
    { id: 'ratchet_buildups', label: 'Buildup Ratchets & Stops', desc: 'Accelerating 1/4 -> 1/8 -> 1/16 builds into a clean drop.' },
    { id: 'filter_sweeps', label: 'Filter Sweeps', desc: 'Smooth low-pass and high-pass sweeps through builds.' },
    { id: 'sidechain_pump', label: 'Sidechain Pump', desc: 'Kick-synced rhythmic breathing on swells and pads.' },
    { id: 'tape_flutter', label: 'Tape Warmth & Flutter', desc: 'Subtle analog pitch drift and warm saturation.' },
  ];

  const INSTRUMENT_ROLES = [
    { id: 'vocals', label: 'Vocals & All Harmonies', note: 'Lead vocal and every harmony stay together at matched levels & reverb' },
    { id: 'guitars', label: 'Guitars / Melodic', note: 'Your guitar stays. Pieces of it can come back reversed, chopped or shifted, under it' },
    { id: 'strings', label: 'Strings / Violin', note: 'Your strings stay. Long rising and falling layers made from them sit under' },
    { id: 'keys_pads', label: 'Keys / Synths / Pads', note: 'Your keys stay. Reversed swells made from them sit under' },
    { id: 'bass', label: 'Bass / Low End', note: 'Your bass stays the only bass. Or swap it for a clean sub and a new bassline' },
    { id: 'drums', label: 'Drums & Percussion', note: 'Your drummer stays, with a light beat along. Or keep only yours, or play a fresh kit' },
  ];

  const ACTION_OPTIONS = [
    { id: 'keep', label: 'Keep' },
    { id: 'sample_flip', label: 'Flip' },
    { id: 'replace', label: 'Replace' },
    { id: 'mute', label: 'Mute' },
  ];

  const GENERATION_POLICIES = [
    { id: 'sample_only', label: 'Sample-Flip & Overdub Only', desc: 'Flips, chops & layers only your existing audio & MIDI tracks — zero synthetic instruments.' },
    { id: 'hybrid', label: 'Hybrid (Samples + Selected)', desc: 'Flips your real stems and adds only the new instrument types you enable below.' },
    { id: 'full_generative', label: 'Full Generative + Samples', desc: 'Unlocks generative MIDI instruments, audio synth layers & sample flips together.' },
  ];

  const ALLOWED_NEW_INSTRUMENTS = [
    { id: 'drums', label: 'Drums & Breakbeats' },
    { id: 'sub_bass', label: 'Sub / 808 Bass' },
    { id: 'synth_bass', label: 'Synth / Wobble Bass' },
    { id: 'pads', label: 'Warm Pads' },
    { id: 'keys', label: 'Keys & Piano' },
    { id: 'strings', label: 'Strings / Violin' },
    { id: 'vocal_chops', label: 'Vocal Chops' },
    { id: 'fx_risers', label: 'Risers & FX' },
    { id: 'sample_pads', label: '16-Pad Kit' },
  ];

  const INSTRUMENT_ACTION_OPTIONS = [
    { id: 'keep', label: 'Keep' },
    { id: 'layer_overdub', label: 'Overdub' },
    { id: 'sample_flip', label: 'Sample FX' },
    { id: 'replace_midi', label: 'MIDI Inst' },
    { id: 'replace', label: 'Replace' },
    { id: 'mute', label: 'Ignore' },
  ];

  const SELECTIVE_DJ_FX_CATALOG = [
    { id: 'washout_riser', label: 'Washout Riser', desc: 'HPF + hall reverb wash on the final 2 bars of build-ups, hard-cutting dry on drop beat 1.' },
    { id: 'filter_sweep', label: 'LP/HP Filter Sweep', desc: 'Strategic filter sweeps into breakdowns and opening up into drops.' },
    { id: 'stutter_gate', label: 'Stutter Gate Fill', desc: 'Occasional 1/8 → 1/16 rhythmic DJ gate right before drops & chorus entries.' },
    { id: 'tape_stop', label: 'Tape Brake Stop', desc: 'Short 1–2 beat vinyl/tape slowdown right before a major drop.' },
    { id: 'dub_delay_throws', label: 'Dub Delay Throws', desc: 'Occasional dotted-1/8 stereo feedback throws on phrase turnarounds.' },
    { id: 'shimmer_breakdown', label: 'Breakdown Shimmer', desc: 'Cathedral reverb bloom only during breakdowns & intros, ducking before drops.' },
    { id: 'drive_crunch', label: 'Drop Drive Swell', desc: 'Warm analog saturation push selectively during drop & chorus climaxes.' },
    { id: 'dubstep_wobble_fill', label: 'DJ Wobble Fill', desc: 'Brief 1-bar DJ-mode resonant wobble fill on turnarounds & pre-drop fills.' },
  ];

  const FX_TARGET_SCOPES = [
    { id: 'selected_instruments', label: 'Instruments' },
    { id: 'per_section_smart', label: 'Smart Mix' },
    { id: 'full_track_master', label: 'Full Track' },
  ];

  const FX_SPARSITY_MODES = [
    { id: 'subtle', label: 'Occasional' },
    { id: 'balanced', label: 'Transitions' },
    { id: 'dramatic', label: 'Dramatic' },
  ];

  const FALLBACK_DUBSTEP_STYLES = {
    default_category: 'bass_only',
    default_style: 'hypnobass_yoi_growl',
    sound_sources: ['HypnoBass', 'HypnoDAW built-in drums'],
    categories: [
      {
        id: 'bass_only',
        label: 'Bass only, keep my drums',
        default: true,
        opt_in_only: false,
        summary: 'Adds a HypnoBass dubstep synth line while your own drums keep the groove.',
      },
      {
        id: 'full_drop',
        label: 'Whole new drop (bass + built-in drums + riser)',
        default: false,
        opt_in_only: true,
        summary: 'Explicit choice: adds a 4-bar stacked riser, a 1.5-beat pause before the drop, built-in half-time drums, and HypnoBass.',
      },
    ],
    styles: [
      {
        key: 'hypnobass_yoi_growl',
        label: 'Yoi Vowel Growl',
        category: 'bass_only',
        category_label: 'Bass only, keep my drums',
        sound_sources: ['HypnoBass'],
        hypnobass_preset: 'Coupled Yoi Growl',
        has_riser: false,
        predrop_pause_beats: 0,
        opt_in_only: false,
        description: 'Talking vowel growl on HypnoBass with coupled macro motion and 1/8 to 1/16 rate switches; your own drums stay in front.',
      },
      {
        key: 'hypnobass_fm_call_response',
        label: 'FM Call & Response',
        category: 'bass_only',
        category_label: 'Bass only, keep my drums',
        sound_sources: ['HypnoBass'],
        hypnobass_preset: 'FM Call-Response Growl',
        has_riser: false,
        predrop_pause_beats: 0,
        opt_in_only: false,
        description: 'FM growl call answered by a bright formant reply on HypnoBass with bar-4 triplet fills; your own drums stay untouched.',
      },
      {
        key: 'hypnobass_riddim_colour',
        label: 'Riddim Colour Comb',
        category: 'bass_only',
        category_label: 'Bass only, keep my drums',
        sound_sources: ['HypnoBass'],
        hypnobass_preset: 'Riddim Colour Comb',
        has_riser: false,
        predrop_pause_beats: 0,
        opt_in_only: false,
        description: 'Tuned metallic comb resonator and phase disperser on HypnoBass with quarter and triplet riddim bounce; your own drums keep the groove.',
      },
      {
        key: 'hypnobass_deep_uk_reese',
        label: 'Deep 140 Liquid Reese',
        category: 'bass_only',
        category_label: 'Bass only, keep my drums',
        sound_sources: ['HypnoBass'],
        hypnobass_preset: 'Deep UK 140 Liquid Reese',
        has_riser: false,
        predrop_pause_beats: 0,
        opt_in_only: false,
        description: 'Dark detuned 140 Reese bass on HypnoBass with smooth 1/4 to 1/8T filter movement and clean mono sub; your own drums stay untouched.',
      },
      {
        key: 'hypnobass_neuro_reese_swell',
        label: 'Neuro Reese Notch Swell',
        category: 'bass_only',
        category_label: 'Bass only, keep my drums',
        sound_sources: ['HypnoBass'],
        hypnobass_preset: 'Neuro Reese Notch Swell',
        has_riser: false,
        predrop_pause_beats: 0,
        opt_in_only: false,
        description: 'Detuned Neuro Reese on HypnoBass sweeping through a double notch filter with slow breathing swells; your own drums keep the pocket.',
      },
      {
        key: 'drop_heavy_halftime_growl',
        label: 'Heavy Half-Time Growl Drop',
        category: 'full_drop',
        category_label: 'Whole new drop (bass + built-in drums + riser)',
        sound_sources: ['HypnoBass', 'HypnoDAW built-in drums'],
        hypnobass_preset: 'FM Call-Response Growl',
        has_riser: true,
        predrop_pause_beats: 1.5,
        opt_in_only: true,
        description: '4-bar stacked riser and 1.5-beat pause before the drop into built-in half-time drums and HypnoBass FM call-and-response growl.',
      },
      {
        key: 'drop_hypnobass_filth_stomp',
        label: 'Heavy Vowel Stomp Drop',
        category: 'full_drop',
        category_label: 'Whole new drop (bass + built-in drums + riser)',
        sound_sources: ['HypnoBass', 'HypnoDAW built-in drums'],
        hypnobass_preset: 'Coupled Yoi Growl',
        has_riser: true,
        predrop_pause_beats: 1.5,
        opt_in_only: true,
        description: '4-bar stacked riser and 1.5-beat pause before the drop into punchy built-in stomp drums and HypnoBass yoi vowel growl.',
      },
      {
        key: 'drop_melodic_anthem_supersaw',
        label: 'Melodic Anthem Drop',
        category: 'full_drop',
        category_label: 'Whole new drop (bass + built-in drums + riser)',
        sound_sources: ['HypnoBass', 'HypnoDAW built-in drums'],
        hypnobass_preset: 'Melodic Anthem Supersaw',
        has_riser: true,
        predrop_pause_beats: 1.5,
        opt_in_only: true,
        description: '4-bar stacked riser and 1.5-beat pause before the drop into built-in melodic half-time drums and HypnoBass pumping supersaw chords.',
      },
      {
        key: 'drop_deep_uk_riddim_hybrid',
        label: 'Deep 140 / Riddim Hybrid Drop',
        category: 'full_drop',
        category_label: 'Whole new drop (bass + built-in drums + riser)',
        sound_sources: ['HypnoBass', 'HypnoDAW built-in drums'],
        hypnobass_preset: 'Riddim Colour Comb',
        has_riser: true,
        predrop_pause_beats: 1.5,
        opt_in_only: true,
        description: '4-bar stacked riser and 1.5-beat pause before the drop into built-in riddim half-time drums, clap echoes, and HypnoBass colour comb.',
      },
      {
        key: 'drop_tearout_gun_stomp',
        label: 'Tearout Rapid-Fire Drop',
        category: 'full_drop',
        category_label: 'Whole new drop (bass + built-in drums + riser)',
        sound_sources: ['HypnoBass', 'HypnoDAW built-in drums'],
        hypnobass_preset: 'Tearout Gun Stomp',
        has_riser: true,
        predrop_pause_beats: 1.5,
        opt_in_only: true,
        description: '4-bar stacked riser and 1.5-beat pause before the drop into heavy built-in half-time drums and HypnoBass 1/16 rapid-fire bursts.',
      },
    ],
  };

  const VOCAL_RX = /(vox|vocal|voice|sing|harm|bgv|choir|backing|double|adlib|lead\s*v)/i;
  const DRUM_RX = /(drum|kick|snare|hat|kit|perc|beat|break|tom|cymbal)/i;
  const GENERIC_TRACK_RX = /^(audio|track|midi|rec|recording|untitled|bus|new track)[\s_-]*\d*$/i;

  function defaultPrefs() {
    return {
      speed_mode: 'medium',
      generation_policy: 'hybrid',
      allow_generative_midi: true,
      end_to_end_mix_master: false,
      allowed_new_instruments: {
        drums: true,
        sub_bass: false,
        synth_bass: false,
        pads: false,
        keys: false,
        strings: true,
        vocal_chops: true,
        fx_risers: false,
        sample_pads: false,
      },
      genre: 'sample_flip',
      substyle: 'psych_breakbeat',
      dubstep_style: '',
      dubstep_style_category: 'bass_only',
      before_dubstep: null,
      drum_groove_mode: 'match_user_drums',
      structure_mode: 'keep_structure',
      length_mode: 'same',
      variation_amount: 65,
      loop_length_bars: 8,
      match_original_levels_fx: true,
      add_new_drums: true,
      add_buildups: true,
      add_breakdowns: true,
      keep_vocal_harmonies: true,
      techniques: {
        reverse_pad_swells: true,
        reverse_guitar_swells: true,
        guitar_chops: true,
        beat_shifted_layers: true,
        vocal_chops: true,
        strings_violin_loops: true,
        longer_phrase_loops: true,
        match_reverb_fx: true,
        ratchet_buildups: false,
        filter_sweeps: false,
        sidechain_pump: false,
        tape_flutter: false,
      },
      instrument_actions: {
        vocals: 'keep',
        guitars: 'layer_overdub',
        strings: 'layer_overdub',
        keys_pads: 'layer_overdub',
        bass: 'keep',
        drums: 'layer_overdub',
      },
      track_overrides: {},
      untouched_track_ids: [],
      selective_fx: {
        washout_riser: false,
        filter_sweep: false,
        stutter_gate: false,
        tape_stop: false,
        dub_delay_throws: false,
        shimmer_breakdown: true,
        drive_crunch: false,
        dubstep_wobble_fill: false,
      },
      fx_target_scope: 'per_section_smart',
      fx_sparsity: 'subtle',
      preserve_editable_tracks: true,
      build_on_existing_tracks: true,
      staged_intro_outro: true,
      honor_intro_outro_fades: true,
      organic_only: false,
      breakdown_style: 'auto_vary',
      remix_blend_pct: 100,
      sparse_micro_samples: true,
      humanized_pitch_timing: false,
      remix_mode: 'studio_deep',
      sampler_pad_count: 64,
      micro_samples_as_midi_sampler: true,
      gentle_vocal_harmony_balance: true,
      companion_balance: 'tucked',
      custom_prompt: '',
      placement_mode: 'append_after',
      add_to_session_scenes: true,
      generate_sample_pads: false,
      use_separated_stems: false,
      reference_track_path: '',
    };
  }

  function allowedNewInstrumentIds() {
    const map = state.prefs.allowed_new_instruments || {};
    return ALLOWED_NEW_INSTRUMENTS.filter((it) => map[it.id]).map((it) => it.id);
  }

  function activeSelectiveFxIds() {
    const map = state.prefs.selective_fx || {};
    return SELECTIVE_DJ_FX_CATALOG.filter((it) => map[it.id]).map((it) => it.id);
  }

  function applySpeedTierPreset(tierId) {
    state.prefs.speed_mode = tierId;
    if (tierId === 'fast') {
      state.prefs.add_to_session_scenes = true;
      state.prefs.generate_sample_pads = true;
      state.prefs.allowed_new_instruments.sample_pads = true;
      if (!state.userToggledMixMaster) state.prefs.end_to_end_mix_master = false;
      state.prefs.loop_length_bars = 4;
      state.prefs.variation_amount = 45;
    } else if (tierId === 'slow') {
      state.prefs.loop_length_bars = 16;
      state.prefs.variation_amount = 80;
      if (!state.userToggledMixMaster) state.prefs.end_to_end_mix_master = true;
      state.prefs.techniques.strings_violin_loops = true;
      state.prefs.techniques.longer_phrase_loops = true;
      state.prefs.techniques.match_reverb_fx = true;
    } else {
      state.prefs.loop_length_bars = 8;
      state.prefs.variation_amount = 65;
      if (!state.userToggledMixMaster) state.prefs.end_to_end_mix_master = false;
    }
  }

  function pullActiveRefDeckTrack() {
    const rd = HX.refDeck;
    if (rd && typeof rd.getActive === 'function') {
      const active = rd.getActive();
      if (active && (active.path || active.filePath || active.name)) {
        state.prefs.reference_track_path = String(active.path || active.filePath || active.name);
        state.notice = 'Linked Reference Deck track: ' + (active.name || state.prefs.reference_track_path);
        state.noticeKind = 'ok';
        render();
        return;
      }
    }
    state.notice = 'Load a track in the Reference Deck (Ref A/B) first, or paste any local WAV/MP3 path above.';
    state.noticeKind = '';
    render();
  }

  const state = {
    host: null,
    mounted: false,
    statusLoaded: false,
    genres: FALLBACK_GENRES,
    dubstepCatalog: FALLBACK_DUBSTEP_STYLES,
    techniquesCatalog: DEFAULT_TECHNIQUES,
    prefs: defaultPrefs(),
    analysis: null,
    lastRemix: null,
    lastSamplePads: [],
    history: [],
    nextVersion: 1,
    busy: false,
    busyText: '',
    notice: '',
    noticeKind: '',
    trackOverridesOpen: false,
    abCompare: null,
    userToggledMixMaster: false,
    remixCopies: [],   // { trackId, start, len } of every original clip an earlier pass copied to its remix's first bar
    startYours: [],
    startNews: '',
    guideQuestion: null,
    guideSay: '',
    guideBusy: false,
    guideSession: 'rmx-' + Date.now().toString(36),
    lastRenderLevels: [],
    remixTrackStarts: {},
    userMovedFaders: new Set(),
    faderListenerBound: false,
    songListenerBound: false,
    songPath: '',
  };

  function currentProjectName() {
    const sess = getSession();
    return String(sess.name || sess.title || '').trim();
  }

  /* What this panel remembers belongs to one song: the remixes made here, the clips they copied, the choices per track.
     With another song open none of it is true any more. */
  function forgetOtherSong() {
    let now = String(getSession().path || '').replace(/[\\/]+$/, '');
    if (now && !/\.ardour$/i.test(now)) now += '/' + now.split(/[\\/]/).pop() + '.ardour';   /* a song's folder or its file: the same song */
    if (!now || now === state.songPath) return;
    const first = !state.songPath;
    state.songPath = now;
    if (first) return;
    state.history = [];
    state.nextVersion = 1;
    state.remixCopies = [];
    state.remixTrackStarts = {};
    state.userMovedFaders = new Set();
    state.abCompare = null;
    state.lastRemix = null;
    state.analysis = null;
    state.lastSamplePads = [];
    state.lastRenderLevels = [];
    state.prefs.track_overrides = {};
    state.prefs.untouched_track_ids = [];
    if (!state.busy) { state.notice = ''; state.noticeKind = ''; }
    if (state.mounted) loadRemixVersionsAndClipboard();
  }

  function detectSongContext() {
    const tracks = getSessionTracks().filter((tr) => tr && !tr.isMaster && !tr.isReturn && !isGeneratedTrack(tr));
    if (!tracks.length) return {};
    const audioTracks = tracks.filter((tr) => {
      const tType = String(tr.type || tr.kind || '').toLowerCase();
      return !(tType === 'midi' || tType === 'bus' || tType === 'master' || tType === 'return');
    });
    const roleMap = { Drums: 'drums', Bass: 'bass', Strings: 'strings', Guitars: 'guitars', 'Keys/Pads': 'keys_pads', Vocals: 'vocals' };
    const has = [];
    tracks.forEach((tr) => {
      const r = roleMap[detectTrackRoleLabel(tr.name)];
      if (r && !has.includes(r)) has.push(r);
    });
    if (audioTracks.length === 1 && !has.length) return { one_file: true };
    return has.length ? { has } : {};
  }

  function applySettingsPatch(sets) {
    if (!sets || typeof sets !== 'object') return;
    if (Array.isArray(sets.allowed_new_instruments)) {
      const want = new Set(sets.allowed_new_instruments);
      ALLOWED_NEW_INSTRUMENTS.forEach((it) => { state.prefs.allowed_new_instruments[it.id] = want.has(it.id); });
    }
    if (Array.isArray(sets.allow)) {
      sets.allow.forEach((id) => { state.prefs.allowed_new_instruments[id] = true; });
    }
    if (Array.isArray(sets.without)) {
      sets.without.forEach((id) => {
        if (id in state.prefs.allowed_new_instruments) state.prefs.allowed_new_instruments[id] = false;
        if (id in state.prefs.techniques) state.prefs.techniques[id] = false;
      });
    }
    if (Array.isArray(sets.techniques)) {
      const want = new Set(sets.techniques);
      Object.keys(state.prefs.techniques).forEach((k) => { state.prefs.techniques[k] = want.has(k); });
    }
    if (Array.isArray(sets.selective_fx)) {
      const want = new Set(sets.selective_fx);
      SELECTIVE_DJ_FX_CATALOG.forEach((fx) => { state.prefs.selective_fx[fx.id] = want.has(fx.id); });
    }
    if (sets.instrument_actions && typeof sets.instrument_actions === 'object') {
      Object.assign(state.prefs.instrument_actions, sets.instrument_actions);
    }
    ['structure_mode', 'fx_sparsity', 'drum_groove_mode', 'humanized_pitch_timing', 'companion_balance',
      'placement_mode', 'use_separated_stems', 'genre'].forEach((k) => {
      if (sets[k] !== undefined) state.prefs[k] = sets[k];
    });
    if (sets.dubstep_style) selectDubstepStyle(sets.dubstep_style);
  }

  function dubstepStylesList() {
    const cat = state.dubstepCatalog || FALLBACK_DUBSTEP_STYLES;
    return Array.isArray(cat.styles) && cat.styles.length ? cat.styles : FALLBACK_DUBSTEP_STYLES.styles;
  }

  function dubstepCategoriesList() {
    const cat = state.dubstepCatalog || FALLBACK_DUBSTEP_STYLES;
    return Array.isArray(cat.categories) && cat.categories.length ? cat.categories : FALLBACK_DUBSTEP_STYLES.categories;
  }

  function findDubstepStyle(key) {
    if (!key) return null;
    const norm = String(key).trim().toLowerCase();
    return dubstepStylesList().find((s) => s && s.key === norm) || null;
  }

  /* What a Dubstep style switches (new bass, drums kept or replaced, buildups), as [object, key] pairs. */
  function dubstepSwitches() {
    const p = state.prefs;
    return [[p, 'organic_only'], [p, 'add_new_drums'], [p, 'add_buildups'], [p.instrument_actions, 'drums'], [p.instrument_actions, 'bass'],
      ...['drums', 'sub_bass', 'synth_bass', 'fx_risers'].map((k) => [p.allowed_new_instruments, k])];
  }

  /* Another genre is chosen: these switches go back to what they were, except the ones the person moved since. */
  function leaveDubstep() {
    const was = state.prefs.before_dubstep;
    state.prefs.before_dubstep = null;
    if (was) dubstepSwitches().forEach(([o, k], i) => { if (o[k] === was.set[i]) o[k] = was.values[i]; });
  }

  function selectDubstepStyle(styleKey) {
    const style = findDubstepStyle(styleKey);
    if (!style) {
      state.prefs.dubstep_style = '';
      return;
    }
    const values = state.prefs.before_dubstep ? state.prefs.before_dubstep.values : dubstepSwitches().map(([o, k]) => o[k]);
    state.prefs.genre = 'dubstep';
    state.prefs.organic_only = false;
    state.prefs.dubstep_style = style.key;
    state.prefs.dubstep_style_category = style.category;
    if (style.category === 'bass_only') {
      state.prefs.instrument_actions.drums = 'keep';
      state.prefs.add_new_drums = false;
      state.prefs.allowed_new_instruments.drums = false;
      state.prefs.allowed_new_instruments.sub_bass = true;
      state.prefs.allowed_new_instruments.synth_bass = true;
      /* "Bass only, keep my drums" says what it does: whatever a whole new drop had set before is taken back */
      state.prefs.instrument_actions.bass = 'layer_overdub';
      state.prefs.add_buildups = false;
      state.prefs.allowed_new_instruments.fx_risers = false;
    } else {
      state.prefs.instrument_actions.drums = 'replace';
      state.prefs.instrument_actions.bass = 'replace';
      state.prefs.add_new_drums = true;
      state.prefs.add_buildups = true;
      state.prefs.allowed_new_instruments.drums = true;
      state.prefs.allowed_new_instruments.sub_bass = true;
      state.prefs.allowed_new_instruments.synth_bass = true;
      state.prefs.allowed_new_instruments.fx_risers = true;
    }
    state.prefs.before_dubstep = { values, set: dubstepSwitches().map(([o, k]) => o[k]) };
  }

  function enterGenre(genreId) {
    if (genreId !== 'dubstep') leaveDubstep();
    state.prefs.genre = genreId;
    state.prefs.organic_only = genreId === 'organic_indie';
    const g = state.genres[genreId];
    state.prefs.substyle = (g && g.default_substyle) || Object.keys((g && g.substyles) || {})[0] || '';
    if (genreId === 'dubstep') {
      // Human-first: always open on "Bass only, keep my drums"; a whole new drop is opt-in only
      const existing = findDubstepStyle(state.prefs.dubstep_style);
      if (!existing) {
        state.prefs.dubstep_style_category = 'bass_only';
        selectDubstepStyle((state.dubstepCatalog && state.dubstepCatalog.default_style) || 'hypnobass_yoi_growl');
      } else {
        state.prefs.dubstep_style_category = existing.category;
      }
    } else {
      state.prefs.dubstep_style = '';
      state.prefs.dubstep_style_category = 'bass_only';
    }
  }

  async function loadGuideQuestion() {
    if (!HX.api || !HX.api.inApp) return;
    try {
      const res = await HX.api.post('/api/chat/memory', {
        action: 'guide_next',
        mark: false,      /* opening the page is not asking: the question stays until it is answered or a remix is made without an answer */
        kind: 'remix',
        request: String(state.prefs.custom_prompt || '').trim(),
        context: detectSongContext(),
        session: state.guideSession,
        project: currentProjectName(),
      });
      state.guideQuestion = (res && res.question) || null;
      if (state.guideQuestion) state.guideSay = '';
      render();
    } catch (_) {}
  }

  async function answerGuideQuestion(choice) {
    const q = state.guideQuestion;
    if (!q || state.guideBusy) return;
    state.guideBusy = true;
    render();
    try {
      const res = await HX.api.post('/api/chat/memory', {
        action: 'guide_answer',
        id: q.id,
        choice,
        session: state.guideSession,
        project: currentProjectName(),
        where: 'remix',
      });
      const out = res && res.result;
      if (out && out.sets) applySettingsPatch(out.sets);
      state.guideQuestion = null;
      state.guideSay = String((out && out.say) || '');      // after "Stop asking me" too: it says where to bring the questions back
    } catch (_) {
      state.guideQuestion = null;
    } finally {
      state.guideBusy = false;
      render();
    }
  }

  function bindFaderTracker() {
    if (state.faderListenerBound || typeof HX.on !== 'function') return;
    state.faderListenerBound = true;
    const timers = {};
    HX.on('param', (op) => {
      if (!op || (op.param !== 'fader' && op.param !== 'vol')) return;
      const tid = String(op.trackId || '');
      const rec = state.remixTrackStarts[tid];
      if (!rec) return;
      state.userMovedFaders.add(tid);
      const tr = typeof HX.track === 'function' ? HX.track(tid) : null;
      const now = Number(tr && tr.faderDb != null ? tr.faderDb : op.after);
      if (!Number.isFinite(now) || !HX.api || !HX.api.inApp) return;
      const delta = now - rec.startDb;
      if (Math.abs(delta) < 1.5) return;
      clearTimeout(timers[tid]);
      timers[tid] = setTimeout(() => {
        HX.api.post('/api/chat/memory', {
          action: 'fader_moved',
          role: rec.role,
          delta_db: Math.round(delta * 10) / 10,
          track_name: rec.name,
          project: currentProjectName(),
          signal: 'fader:' + state.guideSession + ':' + rec.role,
        }).catch(() => {});
      }, 700);
    });
  }

  const TRACK_OVERRIDE_OPTIONS = [
    { id: '', label: 'Inherit Role' },
    { id: 'lock', label: 'Lock Untouched' },
    { id: 'keep', label: 'Keep Intact' },
    { id: 'layer_overdub', label: 'Overdub' },
    { id: 'sample_flip', label: 'Sample FX' },
    { id: 'replace_midi', label: 'MIDI Inst' },
    { id: 'replace', label: 'Replace' },
    { id: 'mute', label: 'Ignore / Mute' },
  ];

  function detectTrackRoleLabel(name) {
    const n = String(name || '').toLowerCase();
    if (/(drum|kick|snare|hat|kit|perc|beat|break|tom|cymbal|808\s*kit)/.test(n)) return 'Drums';
    if (/(bass|sub|808|low\s*end|reese)/.test(n)) return 'Bass';
    if (/(violin|cello|viola|string|orch|fiddle)/.test(n)) return 'Strings';
    if (/(guitar|gtr|strum|riff|tele|strat|les\s*paul)/.test(n)) return 'Guitars';
    if (/(piano|keys|rhodes|wurlitzer|organ|synth|pad|chord|arp|pluck)/.test(n)) return 'Keys/Pads';
    if (VOCAL_RX.test(n)) return 'Vocals';
    return 'Other';
  }

  async function renameSessionTrackInline(tr) {
    if (!tr || !tr.id) return;
    if (typeof HX.editBlocked === 'function' && HX.editBlocked()) {
      if (typeof HX.refuseEdit === 'function') HX.refuseEdit([]);
      return;
    }
    const curName = String(tr.name || ('Track ' + tr.id));
    if (typeof HX.promptDialog !== 'function') {
      if (HX.toast) HX.toast('Rename unavailable in this view.', 2200);
      return;
    }
    const next = await HX.promptDialog({
      title: 'Rename Track',
      label: 'Give this track a clear instrument role (e.g. Lead Guitar, Lead Vocal, Kick):',
      value: curName,
      placeholder: 'Lead Guitar',
      confirmLabel: 'Rename',
    });
    if (next == null) return;
    const trimmed = String(next).trim();
    if (!trimmed || trimmed === curName) return;
    try {
      if (typeof HX.edit === 'function') {
        await HX.edit('rename', tr.id, trimmed);
      } else {
        tr.name = trimmed;
        if (typeof HX.emit === 'function') HX.emit('session');
      }
      if (HX.toast) HX.toast('Renamed to "' + trimmed + '" (⌘Z to undo)', 2200);
    } catch (_) {}
    render();
  }

  async function toggleRemixAB(item) {
    if (!item) return;
    const cur = state.abCompare && state.abCompare.version === item.version ? state.abCompare.mode : 'B';
    const nextMode = cur === 'B' ? 'A' : 'B';
    state.abCompare = { version: item.version, mode: nextMode };

    if (item.placementMode === 'overlay_existing' && Array.isArray(item.trackIds) && item.trackIds.length) {
      const sess = getSession();
      const tracks = Array.isArray(sess.tracks) ? sess.tracks : [];
      const muteTarget = nextMode === 'A';
      const ops = [];
      item.trackIds.forEach((tid) => {
        const tr = tracks.find((t) => t && String(t.id) === String(tid));
        if (tr && !!tr.mute !== muteTarget) {
          ops.push({ trackId: tr.id, param: 'mute', before: !!tr.mute, after: muteTarget });
        }
      });
      /* the person's own drums or bass that this remix replaces are heard in "A" only */
      (item.mutedClips || []).forEach((c) => {
        const tr = tracks.find((t) => t && String(t.id) === c.trackId);
        const cl = tr && (tr.clips || []).find((x) => x && String(x.id) === c.id);
        if (cl && !!cl.muted === muteTarget) ops.push({ trackId: tr.id, param: 'regionMute', key: cl.id, before: !!cl.muted, after: !muteTarget });
      });
      if (ops.length && typeof HX.commit === 'function') {
        try {
          await HX.commit(muteTarget ? ('A/B: Audition Original') : ('A/B: Audition Remix #' + item.version), ops);
        } catch (_) {}
      }
    } else {
      const targetBar = nextMode === 'A' ? songGrid().bar : item.startBar;
      const targetBeat = Math.max(0, sessionBarToBeat(targetBar));
      if (typeof HX.locate === 'function') {
        HX.locate(targetBeat);
      } else if (HX.S && HX.S.transport) {
        HX.S.transport.beat = targetBeat;
      }
    }
    if (HX.toast) {
      HX.toast(nextMode === 'A'
        ? ('A/B: Auditioning Original (Bar ' + songGrid().bar + ')')
        : ('A/B: Auditioning Remix #' + item.version + ' (Bar ' + item.startBar + ')'), 2200);
    }
    render();
  }

  function getAuthHeaders() {
    const headers = { 'Content-Type': 'application/json' };
    /* the app server checks X-Hypnomix (hypnomix/app/access.py); the old X-HX-Token name was never read, so these
       calls only got through while the page's session cookie was still valid */
    if (window.HX_TOKEN && window.HX_TOKEN !== '__TOKEN__') {
      headers['X-Hypnomix'] = window.HX_TOKEN;
    }
    return headers;
  }

  async function apiGet(url) {
    const resp = await fetch(url, { headers: getAuthHeaders() });
    if (!resp.ok) throw new Error('HTTP ' + resp.status);
    return resp.json();
  }

  async function apiPost(url, payload) {
    const resp = await fetch(url, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload || {}),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok || (data && data.ok === false)) {
      throw new Error((data && data.error) || ('HTTP ' + resp.status));
    }
    return data;
  }

  function getSession() {
    return (HX.S && HX.S.session) || { tempo: 120, tracks: [], markers: [] };
  }

  function getSessionTracks() {
    const sess = getSession();
    return Array.isArray(sess.tracks) ? sess.tracks : [];
  }

  /* Bars and beats. Timeline positions are quarter-note beats, and a bar of the song is as long as its time
     signature says: 4 beats in 4/4, 3 in 3/4 and 6/8, 3.5 in 7/8. The remix engine itself always writes 4-beat
     bars (REMIX_BAR_BEATS), so a remix section's length is bars x 4 beats whatever the song's signature is. */
  const REMIX_BAR_BEATS = 4;
  function sessionMeter() {
    const sess = getSession();
    const m = [sess.meter, sess.sig, sess.timeSig].find((x) => Array.isArray(x) && x.length >= 2);
    const num = m ? Number(m[0]) : 4, den = m ? Number(m[1]) : 4;
    return [Number.isFinite(num) && num > 0 ? num : 4, Number.isFinite(den) && den > 0 ? den : 4];
  }
  function beatsPerBar() {
    const m = sessionMeter();
    return Math.max(0.25, (m[0] * 4) / m[1]);
  }
  /* the tempo grid follows the engine's tempo and meter map (a song may change signature part-way through) */
  function tempoGrid() {
    const G = HX.grid;
    if (!G || typeof G.get !== 'function' || typeof G.view !== 'function' || typeof G.music !== 'function') return null;
    try { const tm = G.get(); return tm && typeof tm.barToBeat === 'function' && typeof tm.beatToBar === 'function' ? { G, tm } : null; } catch (_) { return null; }
  }
  /* the beat where a bar of the song starts (bar 1 = beat 0) */
  function sessionBarToBeat(bar) {
    const b = Math.max(1, Number(bar) || 1);
    const g = tempoGrid();
    if (g) {
      try {
        const v = g.G.view(g.tm.barToBeat(b));
        if (Number.isFinite(v) && v >= 0) return Math.round(v * 1e6) / 1e6;
      } catch (_) {}
    }
    return (b - 1) * beatsPerBar();
  }
  /* bar and beat-in-bar (both from 1) at a timeline beat; the beat counts the signature's note (eighths in 6/8) */
  function sessionBeatToBBT(beat) {
    const vb = Math.max(0, Number(beat) || 0), EPS = 1e-6;
    const g = tempoGrid();
    if (g && typeof g.tm.meterAtBar === 'function') {
      try {
        const mb = Math.max(0, g.G.music(vb)) + EPS;
        const bar = Math.max(1, Math.floor(g.tm.beatToBar(mb) + EPS));
        const m = g.tm.meterAtBar(bar);
        const divQ = m && m.divQ > 0 ? m.divQ : 1;
        const inBar = Math.max(0, mb - EPS - g.tm.barToBeat(bar));
        const bt = Math.round((inBar / divQ + 1) * 1000) / 1000;
        if (Number.isFinite(bar) && Number.isFinite(bt)) return { bar, beat: Math.max(1, bt) };
      } catch (_) {}
    }
    const bpb = beatsPerBar(), den = sessionMeter()[1];
    const bar = Math.floor(vb / bpb + EPS) + 1;
    const inBar = Math.max(0, vb - (bar - 1) * bpb);
    return { bar, beat: Math.max(1, Math.round((inBar * (den / 4) + 1) * 1000) / 1000) };
  }
  /* how many whole bars of the song it takes to hold this many beats */
  function sessionBarsForBeats(beats) {
    const n = Math.max(0, Number(beats) || 0);
    if (n <= 0) return 0;
    const at = sessionBeatToBBT(n);
    return at.beat > 1.0005 ? at.bar : at.bar - 1;
  }
  /* the song's own bars and beats (HX.songParts.grid): what a remix is written to */
  function songGrid() {
    return HX.songParts.grid(computeSongEndBeat(), { minBars: 16 });
  }
  const viewBeats = (sec) => (HX.secToBeats ? HX.secToBeats(sec) : (sec * (Number(getSession().tempo) || 120)) / 60);
  /* the bar the next remix begins at: over the song it is the song's first whole bar */
  function nextStartBarOf() {
    return state.prefs.placement_mode === 'append_after' ? computeNextAppendStartBar() : songGrid().bar;
  }
  /* the start of a bar when the beat is as good as there (a remix counts in its own rounded tempo), else where it is */
  const NEAR_BAR = 0.05;
  function sessionBarNear(beat) {
    const at = sessionBeatToBBT(beat + NEAR_BAR);
    return at.beat <= 1 + 4 * NEAR_BAR ? { bar: at.bar, beat: 1 } : sessionBeatToBBT(beat);
  }
  /* the last bar of the song a remix of this many (4-beat) bars reaches when it starts at startBar */
  function remixEndBar(startBar, remixBars) {
    const beats = Math.max(1, Number(remixBars) || 1) * REMIX_BAR_BEATS;
    const g = songGrid();
    /* laid over the song it ends where the song's own beats say; behind it, at the song's tempo */
    const len = startBar === g.bar && g.beats && beats < g.beats.length ? viewBeats(g.beats[beats]) : viewBeats((beats * 60) / g.bpm);
    const endBeat = sessionBarToBeat(startBar) + len;
    return Math.max(Number(startBar) || 1, sessionBarsForBeats(endBeat - NEAR_BAR));
  }

  function isGeneratedTrack(tr) {
    if (!tr) return false;
    if (tr.generatedRemixVersion) return true;
    return /^R\d+\s*[·\-]/i.test(String(tr.name || ''));
  }

  /* ── what earlier Remix Mode passes left on the song's own tracks ──
     "Keep original tracks editable" copies the song's clips onto their own tracks at the remix's first bar. Read
     back from the engine a copy looks like any other clip (no flag, and its track keeps its name), so it is told
     apart by where it sits: exactly as far after an earlier remix's first bar as a clip of the same length sits
     after its first whole bar on the same track. An earlier remix's first bar is known from this page's own list, and after a
     reload from the "R2 · …" section markers and tracks that every remix adds. */
  const REMIX_NAME_RX = /^R(\d+)\s*[·\-]/i;
  const COPY_TOL = 0.06;   // beats: a copy is placed by bar and beat to 1/1000 of a beat, older ones to 1/100
  function remixVersionOf(name) {
    const m = REMIX_NAME_RX.exec(String(name || ''));
    return m ? Number(m[1]) : 0;
  }
  /* the highest remix number the session already holds (its tracks and markers), so numbers go on after a reload */
  function highestRemixVersionInSession() {
    const sess = getSession();
    let top = 0;
    getSessionTracks().forEach((tr) => { if (tr) top = Math.max(top, Number(tr.generatedRemixVersion) || 0, remixVersionOf(tr.name)); });
    [sess.markers, sess.sections, sess.locators].forEach((list) => {
      if (Array.isArray(list)) list.forEach((mk) => { if (mk) top = Math.max(top, remixVersionOf(mk.name)); });
    });
    return top;
  }
  /* the beats where earlier remixes start (never beat 0: a remix laid over bar 1 copies nothing), earliest first */
  function previousRemixStartBeats() {
    const sess = getSession();
    const out = [];
    const add = (b) => {
      const v = Number(b);
      if (Number.isFinite(v) && v > COPY_TOL && !out.some((x) => Math.abs(x - v) <= COPY_TOL)) out.push(v);
    };
    (state.history || []).forEach((it) => {
      if (it && it.placementMode === 'append_after' && Number(it.startBar) > 1) add(sessionBarToBeat(it.startBar));
    });
    const first = new Map();   // 'm2' / 't2' → the earliest marker / clip of Remix #2
    const seen = (key, beat) => {
      const v = Number(beat);
      if (Number.isFinite(v) && (!first.has(key) || v < first.get(key))) first.set(key, v);
    };
    [sess.markers, sess.sections, sess.locators].forEach((list) => {
      if (!Array.isArray(list)) return;
      list.forEach((mk) => {
        const ver = mk ? remixVersionOf(mk.name) : 0;
        if (ver) seen('m' + ver, mk.beat != null ? mk.beat : mk.start);
      });
    });
    getSessionTracks().forEach((tr) => {
      if (!tr || !isGeneratedTrack(tr)) return;
      const ver = Number(tr.generatedRemixVersion) || remixVersionOf(tr.name);
      (Array.isArray(tr.clips) ? tr.clips : []).forEach((cl) => { if (cl) seen('t' + ver, Number(cl.start) || 0); });
    });
    first.forEach(add);
    return out.sort((a, b) => a - b);
  }
  const clipSourceOf = (cl) => String((cl && (cl.sourcePath || cl.filePath || cl.source)) || '').trim();
  /* → (track, clip) => true when the clip is a copy an earlier remix pass placed (or a generated clip) */
  function remixCopyTest() {
    const lead = viewBeats(HX.songParts.grid(0).origin);        /* the pickup before the song's first whole bar */
    const starts = previousRemixStartBeats();
    const placed = Array.isArray(state.remixCopies) ? state.remixCopies : [];
    return function (tr, cl) {
      if (!cl) return false;
      if (cl.generated || cl.remixCopy) return true;
      const at = Number(cl.start) || 0, len = Number(cl.len) || 0;
      const tid = tr && tr.id != null ? String(tr.id) : '';
      for (let i = 0; i < placed.length; i++) {
        const pc = placed[i];
        if (pc.trackId === tid && Math.abs(pc.start - at) <= COPY_TOL && Math.abs(pc.len - len) <= COPY_TOL) return true;
      }
      if (!starts.length || at < starts[0] - COPY_TOL) return false;
      const src = clipSourceOf(cl);
      const clips = Array.isArray(tr && tr.clips) ? tr.clips : [];
      for (let si = 0; si < starts.length; si++) {
        const want = at - starts[si] + lead;
        if (want < -COPY_TOL) break;
        for (let oi = 0; oi < clips.length; oi++) {
          const o = clips[oi];
          if (!o || o === cl || o.generated) continue;
          if (Math.abs((Number(o.start) || 0) - want) > COPY_TOL || Math.abs((Number(o.len) || 0) - len) > COPY_TOL) continue;
          const os = clipSourceOf(o);
          if (src && os && src !== os) continue;
          return true;
        }
      }
      return false;
    };
  }

  /* the end of the original song (not counting remix tracks, nor the copies earlier remixes placed), in beats */
  function computeSongEndBeat() {
    const tracks = getSessionTracks();
    const isCopy = remixCopyTest();
    let maxBeat = 0;
    for (let i = 0; i < tracks.length; i++) {
      const tr = tracks[i];
      if (!tr || tr.isMaster || tr.isReturn || isGeneratedTrack(tr)) continue;
      const clips = Array.isArray(tr.clips) ? tr.clips : [];
      for (let c = 0; c < clips.length; c++) {
        const cl = clips[c];
        if (!cl || isCopy(tr, cl)) continue;
        const end = (Number(cl.start) || 0) + (Number(cl.len) || 0);
        if (end > maxBeat) maxBeat = end;
      }
    }
    return maxBeat;
  }
  const TAIL_BEATS = 0.25;   /* a recording that runs a moment past its last bar line has no bar more for it */
  /* the song's length in the remix engine's 4-beat bars: what a remix needs to run as long as the song */
  function computeSongBars() {
    return computeSongEndBeat() > 0 ? songGrid().bars : 32;
  }
  /* the song's length in its own bars (a 96-beat song is 32 bars of 3/4), for what the page shows */
  function computeSongSessionBars() {
    const end = computeSongEndBeat();
    return end > 0 ? Math.max(1, sessionBarsForBeats(end - Math.min(TAIL_BEATS, end / 2))) : computeSongBars();
  }

  function computeNextAppendStartBar() {
    const tracks = getSessionTracks();
    let maxBeat = 0;
    for (let i = 0; i < tracks.length; i++) {
      const tr = tracks[i];
      if (!tr || tr.isMaster || tr.isReturn) continue;
      const clips = Array.isArray(tr.clips) ? tr.clips : [];
      for (let c = 0; c < clips.length; c++) {
        const cl = clips[c];
        if (!cl) continue;
        const end = (Number(cl.start) || 0) + (Number(cl.len) || 0);
        if (end > maxBeat) maxBeat = end;
      }
    }
    if (maxBeat <= 0) return 1;
    const endBar = sessionBarsForBeats(Math.max(maxBeat - TAIL_BEATS, maxBeat / 2));
    // Snap to next clean 4-bar boundary (counted from the song's first whole bar) and leave a 4-bar breathing gap
    const first = songGrid().bar;
    return first + Math.ceil(Math.max(1, endBar + 1 - first) / 4) * 4 + 4;
  }

  function activeTechniqueIds() {
    return Object.keys(state.prefs.techniques).filter((k) => !!state.prefs.techniques[k]);
  }

  function variationLabel(pct) {
    if (pct <= 30) return 'Simple & Repetitive';
    if (pct <= 70) return 'Balanced Variation';
    return 'High Variation & Flips';
  }

  function blendLabel(pct) {
    const p = Number.isFinite(Number(pct)) ? Number(pct) : 100;
    if (p <= 0) return '0% · Original Only';
    if (p < 100) return p + '% · Tucked Blend';
    if (p === 100) return '100% · Calibrated';
    return p + '% · Forward (+' + (((p - 100) * 3.5) / 50).toFixed(1) + ' dB)';
  }

  function countVocalAndHarmonyTracks() {
    const tracks = getSessionTracks();
    let count = 0;
    for (let i = 0; i < tracks.length; i++) {
      const tr = tracks[i];
      if (tr && !tr.isMaster && !tr.isReturn && !isGeneratedTrack(tr) && VOCAL_RX.test(String(tr.name || ''))) {
        count += 1;
      }
    }
    return count;
  }

  /* What the song plays, for the scan, the render and the Release Gate's judge: `host_mix` is every clip that is heard, at
     its place, from its trim, at its fader (HX.songParts); the three lists name its files by what the track is, and leave out
     the tracks that are not to be touched. A copy an earlier remix placed is not a source again. */
  async function collectAllSessionAudioSources() {
    const sess = getSession();
    const tracks = getSessionTracks();
    const bpm = Number.isFinite(Number(sess.tempo)) && Number(sess.tempo) > 0 ? Number(sess.tempo) : 120;
    const locked = new Set(state.prefs.untouched_track_ids.map(String));
    const grid = songGrid();
    const own = { skip: isGeneratedTrack, isCopy: remixCopyTest(), grid };
    const host_mix = await HX.songParts.clips(tracks, Object.assign({
      sr: Number(sess.sampleRate || sess.sr) || 48000, bpm, keep: (tr) => locked.has(String(tr.id)),
    }, own));
    const lists = { harmonic_paths: [], drum_paths: [], vocal_paths: [] };
    const seen = new Set();
    host_mix.forEach((e) => {
      if (e.keep || seen.has(e.path)) return;
      seen.add(e.path);
      lists[e.vocal ? 'vocal_paths' : (DRUM_RX.test(e.name) ? 'drum_paths' : 'harmonic_paths')].push(e.path);
    });
    const notes = await HX.songParts.notes(tracks, Object.assign({
      bucket: (tr) => (DRUM_RX.test(String(tr.name || '')) ? 'drums' : 'harmonic'),
    }, own));
    return Object.assign(lists, { bpm: grid.bpm, song_beats: grid.beats, host_mix, harmonic_midi_notes: notes.harmonic || [], drum_midi_notes: notes.drums || [],
      session_dir: HX.songParts.folder() });
  }
  /* the part of a request that says what the song plays */
  function songSources(sources) {
    const some = (list) => (Array.isArray(list) && list.length ? list : undefined);
    return { host_mix: some(sources.host_mix), song_beats: some(sources.song_beats), harmonic_midi_notes: some(sources.harmonic_midi_notes),
      drum_midi_notes: some(sources.drum_midi_notes), session_dir: sources.session_dir || undefined };
  }

  function buildLocalFallbackRemix(startBar, version) {
    const sess = getSession();
    const bpm = Number.isFinite(Number(sess.tempo)) && Number(sess.tempo) > 0 ? Number(sess.tempo) : 120;
    let baseBars = computeSongBars();
    if (state.prefs.length_mode === 'shorter') baseBars = Math.max(8, Math.round((baseBars * 0.68) / 4) * 4);
    if (state.prefs.length_mode === 'longer') baseBars = Math.min(256, Math.round((baseBars * 1.35) / 4) * 4);

    const gObj = state.genres[state.prefs.genre] || FALLBACK_GENRES.sample_flip;
    const subObj = (gObj.substyles && gObj.substyles[state.prefs.substyle]) || Object.values(gObj.substyles || {})[0] || { label: 'Standard' };

    const specs = state.prefs.structure_mode === 'club_extended'
      ? [
          { name: 'DJ Intro', role: 'intro', share: 0.16, energy: 0.35 },
          { name: 'Buildup 1', role: 'buildup', share: 0.10, energy: 0.70 },
          { name: 'Main Drop 1', role: 'drop', share: 0.24, energy: 0.94 },
          { name: 'Breakdown', role: 'breakdown', share: 0.12, energy: 0.32 },
          { name: 'Final Drop', role: 'drop', share: 0.22, energy: 0.98 },
          { name: 'DJ Outro', role: 'outro', share: 0.16, energy: 0.28 },
        ]
      : state.prefs.structure_mode === 'rearrange_structure'
      ? [
          { name: 'Sample Intro', role: 'intro', share: 0.14, energy: 0.38 },
          { name: 'Riser Buildup', role: 'buildup', share: 0.10, energy: 0.72 },
          { name: 'Breakbeat Drop 1', role: 'drop', share: 0.26, energy: 0.92 },
          { name: 'Half-Time Breakdown', role: 'breakdown', share: 0.16, energy: 0.34 },
          { name: 'Climax Drop 2', role: 'drop', share: 0.22, energy: 0.98 },
          { name: 'Reverse Swell Outro', role: 'outro', share: 0.12, energy: 0.28 },
        ]
      : [
          { name: 'Intro', role: 'intro', share: 0.15, energy: 0.40 },
          { name: 'Verse', role: 'verse', share: 0.25, energy: 0.65 },
          { name: 'Buildup', role: 'buildup', share: 0.10, energy: 0.78 },
          { name: 'Chorus / Drop', role: 'drop', share: 0.25, energy: 0.95 },
          { name: 'Breakdown', role: 'breakdown', share: 0.12, energy: 0.35 },
          { name: 'Outro', role: 'outro', share: 0.13, energy: 0.30 },
        ];

    const sections = [];
    let cur = 1;
    for (let i = 0; i < specs.length && cur <= baseBars; i++) {
      const sp = specs[i];
      let role = sp.role;
      let name = sp.name;
      if (!state.prefs.add_buildups && role === 'buildup') { role = 'groove'; name = 'Groove'; }
      if (!state.prefs.add_breakdowns && role === 'breakdown') { role = 'drop'; name = 'Extended Drop'; }
      const nb = i === specs.length - 1 ? Math.max(1, baseBars - cur + 1) : Math.max(2, Math.round((baseBars * sp.share) / 2) * 2);
      const eb = Math.min(baseBars, cur + nb - 1);
      sections.push({
        name,
        role,
        start_bar: cur,
        end_bar: eb,
        bars: eb - cur + 1,
        start_beat: (cur - 1) * REMIX_BAR_BEATS,
        end_beat: eb * REMIX_BAR_BEATS,
        energy: sp.energy,
      });
      cur = eb + 1;
    }

    const activeTechs = activeTechniqueIds();
    const isSampleOnly = state.prefs.generation_policy === 'sample_only';
    const allowMidi = !isSampleOnly && !!state.prefs.allow_generative_midi;
    const allowMap = state.prefs.allowed_new_instruments || {};
    const isHybrid = state.prefs.generation_policy === 'hybrid';
    const tracks = [
      { id: 'dubstep_drums', name: gObj.label + ' Drums', role: 'drums', color: '#ef4444', muted_by_default: !allowMidi || (isHybrid && !allowMap.drums) || !state.prefs.add_new_drums || state.prefs.instrument_actions.drums === 'keep' || state.prefs.instrument_actions.drums === 'mute', notes: [] },
      { id: 'mono_sub_bass', name: 'Mono Sub-Bass', role: 'sub_bass', color: '#a855f7', muted_by_default: !allowMidi || (isHybrid && !allowMap.sub_bass) || state.prefs.instrument_actions.bass === 'keep' || state.prefs.instrument_actions.bass === 'mute', notes: [] },
      { id: 'atmospheric_pad', name: 'Atmospheric Pad', role: 'pad', color: '#3b82f6', muted_by_default: !allowMidi || (isHybrid && !allowMap.pads) || state.prefs.instrument_actions.keys_pads === 'mute', notes: [] },
    ];
    if (activeTechs.includes('reverse_pad_swells')) {
      tracks.push({ id: 'reverse_pad_swells', name: 'Reverse Pad Swells', role: 'reverse_pad', color: '#06b6d4', notes: [] });
    }
    if (activeTechs.includes('reverse_guitar_swells')) {
      tracks.push({ id: 'reverse_guitar_swells', name: 'Reverse Guitar Swells', role: 'reverse_guitar', color: '#22d3ee', notes: [] });
    }
    if (activeTechs.includes('guitar_chops') && state.prefs.instrument_actions.guitars !== 'keep') {
      tracks.push({ id: 'guitar_chops', name: 'Sample-Flip Guitar', role: 'guitar_chops', color: '#eab308', notes: [] });
    }
    if (activeTechs.includes('beat_shifted_layers') && state.prefs.instrument_actions.guitars !== 'keep') {
      tracks.push({ id: 'beat_shifted_layers', name: 'Beat-Shifted Guitar L/R', role: 'beat_shifted', color: '#f59e0b', notes: [] });
    }
    if (activeTechs.includes('vocal_chops') && state.prefs.instrument_actions.vocals !== 'mute') {
      tracks.push({ id: 'vocal_chops', name: 'Vocal & Harmony Loops', role: 'vocal_chops', color: '#ec4899', notes: [] });
    }
    if (activeTechs.includes('strings_violin_loops') && state.prefs.instrument_actions.strings !== 'mute') {
      tracks.push({ id: 'strings_violin_loops', name: 'Violin & Strings Swells', role: 'strings_swells', color: '#a855f7', notes: [] });
    }

    return {
      ok: true,
      speed_mode: state.prefs.speed_mode,
      generation_policy: state.prefs.generation_policy,
      allow_generative_midi: state.prefs.allow_generative_midi && state.prefs.generation_policy !== 'sample_only',
      allowed_new_instruments: allowedNewInstrumentIds(),
      end_to_end_mix_master: !!state.prefs.end_to_end_mix_master,
      track_overrides: Object.assign({}, state.prefs.track_overrides),
      genre: state.prefs.genre,
      genre_label: gObj.label,
      substyle: state.prefs.substyle,
      substyle_label: (state.prefs.genre === 'dubstep' && findDubstepStyle(state.prefs.dubstep_style))
        ? findDubstepStyle(state.prefs.dubstep_style).label
        : subObj.label,
      dubstep_style: state.prefs.genre === 'dubstep' ? (state.prefs.dubstep_style || '') : '',
      target_bpm: bpm,
      bars: baseBars,
      sections,
      tracks,
      techniques: activeTechs,
      instrument_actions: Object.assign({}, state.prefs.instrument_actions),
      keep_vocal_harmonies: state.prefs.keep_vocal_harmonies,
      match_original_levels_fx: state.prefs.match_original_levels_fx,
      loop_length_bars: state.prefs.loop_length_bars,
      generate_sample_pads: state.prefs.generate_sample_pads,
      reference_track_path: state.prefs.reference_track_path,
      placement_mode: state.prefs.placement_mode,
      start_bar: startBar,
      remix_version: version,
      add_to_session_scenes: state.prefs.add_to_session_scenes,
      organic_only: !!state.prefs.organic_only,
      add_synth_instruments: !state.prefs.organic_only,
      honor_intro_outro_fades: state.prefs.honor_intro_outro_fades !== false,
      breakdown_style: state.prefs.breakdown_style || 'auto_vary',
      remix_blend_pct: Number(state.prefs.remix_blend_pct != null ? state.prefs.remix_blend_pct : 100),
    };
  }

  function buildRequestPayload(sources, startBar, version) {
    return {
      speed_mode: state.prefs.speed_mode,
      generation_policy: state.prefs.generation_policy,
      allow_generative_midi: state.prefs.allow_generative_midi && state.prefs.generation_policy !== 'sample_only',
      allowed_new_instruments: allowedNewInstrumentIds(),
      end_to_end_mix_master: !!state.prefs.end_to_end_mix_master,
      track_overrides: Object.assign({}, state.prefs.track_overrides),
      genre: state.prefs.genre,
      substyle: state.prefs.substyle,
      dubstep_style: (state.prefs.genre === 'dubstep' && state.prefs.dubstep_style) ? state.prefs.dubstep_style : undefined,
      bpm: sources.bpm,
      bars: computeSongBars(),
      harmonic_paths: sources.harmonic_paths,
      drum_paths: sources.drum_paths,
      vocal_paths: sources.vocal_paths,
      ...songSources(sources),
      drum_groove_mode: state.prefs.drum_groove_mode,
      structure_mode: state.prefs.structure_mode,
      length_mode: state.prefs.length_mode,
      variation_amount: state.prefs.variation_amount / 100,
      loop_length_bars: state.prefs.loop_length_bars,
      match_original_levels_fx: state.prefs.match_original_levels_fx,
      add_new_drums: state.prefs.add_new_drums,
      add_buildups: state.prefs.add_buildups,
      add_breakdowns: state.prefs.add_breakdowns,
      risers_impacts: state.prefs.add_buildups,
      techniques: activeTechniqueIds(),
      selective_fx: activeSelectiveFxIds(),
      fx_target_scope: state.prefs.fx_target_scope || 'per_section_smart',
      fx_sparsity: state.prefs.fx_sparsity || 'balanced',
      preserve_editable_tracks: !!state.prefs.preserve_editable_tracks,
      build_on_existing_tracks: !!state.prefs.build_on_existing_tracks,
      staged_intro_outro: !!state.prefs.staged_intro_outro,
      honor_intro_outro_fades: state.prefs.honor_intro_outro_fades !== false,
      organic_only: !!state.prefs.organic_only,
      add_synth_instruments: !state.prefs.organic_only,
      breakdown_style: state.prefs.breakdown_style || 'auto_vary',
      remix_blend_pct: Number(state.prefs.remix_blend_pct != null ? state.prefs.remix_blend_pct : 100),
      sparse_micro_samples: !!state.prefs.sparse_micro_samples,
      micro_samples_as_midi_sampler: state.prefs.micro_samples_as_midi_sampler !== false,
      gentle_vocal_harmony_balance: state.prefs.gentle_vocal_harmony_balance !== false,
      humanized_pitch_timing: !!state.prefs.humanized_pitch_timing,
      remix_mode: state.prefs.remix_mode || 'studio_deep',
      sampler_pad_count: Number(state.prefs.sampler_pad_count) || 64,
      companion_balance: state.prefs.companion_balance || 'tucked',
      custom_prompt: String(state.prefs.custom_prompt || '').trim(),
      instrument_actions: Object.assign({}, state.prefs.instrument_actions),
      keep_vocal_harmonies: state.prefs.keep_vocal_harmonies,
      untouched_track_ids: state.prefs.untouched_track_ids.slice(),
      placement_mode: state.prefs.placement_mode,
      start_bar: startBar,
      remix_version: version,
      add_to_session_scenes: state.prefs.add_to_session_scenes,
      generate_sample_pads: state.prefs.generate_sample_pads,
      use_separated_stems: !!state.prefs.use_separated_stems,
      song_parts: detectSongContext().has,
      project_name: currentProjectName() || undefined,
      reference_track_path: (state.prefs.reference_track_path || '').trim() || undefined,
      conform_tempo: false,      /* a remix plays with the song's own recordings: always at the song's tempo */
      daw_target: 'studio',
    };
  }

  async function loadStatus() {
    if (state.statusLoaded) return;
    state.statusLoaded = true;
    try {
      const st = await apiGet('/api/daw/remix/status');
      if (st && st.genres && typeof st.genres === 'object') {
        state.genres = st.genres;
      }
      if (st && st.dubstep_styles && Array.isArray(st.dubstep_styles.styles) && st.dubstep_styles.styles.length) {
        state.dubstepCatalog = st.dubstep_styles;
      }
      if (st && Array.isArray(st.techniques) && st.techniques.length) {
        state.techniquesCatalog = st.techniques;
      }
      if (st && st.start && typeof st.start === 'object') {
        if (st.start.settings) applySettingsPatch(st.start.settings);
        state.startYours = Array.isArray(st.start.yours) ? st.start.yours : [];
        state.startNews = typeof st.start.news === 'string' ? st.start.news : '';
      }
    } catch (_) {
      // Static/offline mode keeps FALLBACK_GENRES & DEFAULT_TECHNIQUES
    }
    render();
    loadGuideQuestion();
  }

  async function scanSong() {
    if (state.busy) return;          /* one job at a time: a second one would clear `busy` under the first and re-enable Generate mid-run */
    state.busy = true;
    state.busyText = 'Scanning song tempo, chords & vocal harmonies…';
    state.notice = '';
    render();
    try {
      const sources = await collectAllSessionAudioSources();
      let res = null;
      let estimated = '';
      try {
        res = await apiPost('/api/daw/remix/analyze', {
          bpm: sources.bpm,
          bars: computeSongBars(),
          harmonic_paths: sources.harmonic_paths,
          drum_paths: sources.drum_paths,
          ...songSources(sources),
          genre: state.prefs.genre,
          substyle: state.prefs.substyle,
        });
      } catch (_) {
        /* the scan could not run (offline page, or the app refused it): plan from what the session itself says.
           No key is made up here: an invented one used to be reported as if the song had been listened to. */
        estimated = 'Audio scan unavailable, using the session\'s own settings: ';
        res = {
          ok: true,
          blueprint: {
            bpm: sources.bpm,
            target_bpm: sources.bpm,
            root: '',
            scale: '',
            bars: computeSongBars(),
            sections: buildLocalFallbackRemix(1, state.nextVersion).sections,
            estimated: true,
          },
        };
      }
      state.analysis = (res && res.blueprint ? res.blueprint : res) || {};
      if (res && res.source === 'metadata' && !estimated) {   /* no chords in the song to listen to: its key is not known */
        estimated = 'No chords found to listen to, using the session\'s own settings: ';
        state.analysis = Object.assign({}, state.analysis, { root: '', scale: '' });
      }
      const vCount = sources.vocal_paths.length || countVocalAndHarmonyTracks();
      const keyStr = state.analysis.root
        ? (state.analysis.root + ' ' + (state.analysis.scale || 'minor'))
        : ((getSession().key && String(getSession().key)) || 'key not set');
      state.notice = (estimated || 'Scanned session: ')
        + Math.round(state.analysis.bpm || sources.bpm) + ' BPM · '
        + keyStr + ' · '
        + (state.analysis.bars || computeSongBars()) + ' bars'
        + (vCount > 0 ? (' · ' + vCount + ' vocal & harmony track' + (vCount === 1 ? '' : 's') + ' protected.') : '.');
      state.noticeKind = 'ok';
    } catch (err) {
      state.notice = 'Could not scan song: ' + (err && err.message ? err.message : String(err));
      state.noticeKind = 'err';
    } finally {
      state.busy = false;
      state.busyText = '';
      render();
    }
  }

  async function previewPlanOnly() {
    if (state.busy) return;
    state.busy = true;
    state.busyText = 'Building remix blueprint…';
    state.notice = '';
    render();
    try {
      const startBar = nextStartBarOf();
      const version = state.nextVersion;
      const sources = await collectAllSessionAudioSources();
      const payload = buildRequestPayload(sources, startBar, version);
      let remix = null;
      try {
        remix = await apiPost('/api/daw/remix/build', payload);
      } catch (_) {
        remix = buildLocalFallbackRemix(startBar, version);
      }
      state.lastRemix = remix;
      state.notice = 'Preview ready for Remix #' + version + ' (' + remix.bars + ' bars, '
        + (remix.sections ? remix.sections.length : 0) + ' sections, placing at Bar ' + startBar + ').';
      state.noticeKind = 'ok';
    } catch (err) {
      state.notice = 'Preview failed: ' + (err && err.message ? err.message : String(err));
      state.noticeKind = 'err';
    } finally {
      state.busy = false;
      state.busyText = '';
      render();
    }
  }

  function appendMockArrangementAndScenes(remix, startBar, version, stemsOrTracks) {
    const sess = getSession();
    if (!Array.isArray(sess.tracks)) sess.tracks = [];
    if (!Array.isArray(sess.markers)) sess.markers = [];

    const startBeat = sessionBarToBeat(startBar);
    const totalBeats = Math.max(16, (Number(remix.bars) || 32) * REMIX_BAR_BEATS);
    const prefix = 'R' + version + ' · ';
    const activeItems = (stemsOrTracks || []).filter((t) => t && !t.muted_by_default);
    const createdTrackIds = [];

    for (let i = 0; i < activeItems.length; i++) {
      const item = activeItems[i];
      const tid = 'rmx_v' + version + '_' + i + '_' + (item.id || 'stem');
      const secClips = (Array.isArray(remix.sections) && remix.sections.length)
        ? remix.sections.map((s, si) => HX.songParts.section(s, si)).map((sec, si) => ({
            id: tid + '_c' + si,
            name: prefix + sec.name,
            start: startBeat + sec.from,
            len: sec.to - sec.from,
            color: item.color || '#d4845a',
            generated: true,
            sourcePath: item.path || '',
          }))
        : [{
            id: tid + '_c0',
            name: prefix + (item.name || 'Remix Stem'),
            start: startBeat,
            len: totalBeats,
            color: item.color || '#d4845a',
            generated: true,
            sourcePath: item.path || '',
          }];

      sess.tracks.push({
        id: tid,
        name: prefix + (item.name || item.role || 'Remix Track'),
        kind: item.path ? 'audio' : 'midi',
        type: item.path ? 'audio' : 'midi',
        color: item.color || '#d4845a',
        mute: false,
        solo: false,
        arm: false,
        faderDb: -2.0,
        pan: 0,
        sends: [],
        devices: [],
        height: 64,
        meter: { l: -100, r: -100, pk: -100, pkT: 0, clip: false },
        clips: secClips,
        generatedRemixVersion: version,
      });
      createdTrackIds.push(tid);
    }

    const secs = (Array.isArray(remix.sections) ? remix.sections : []).map((s, si) => HX.songParts.section(s, si));
    for (let s = 0; s < secs.length; s++) {
      const sec = secs[s];
      const secBeat = startBeat + sec.from;
      sess.markers.push({
        id: 'rmx_m_' + version + '_' + s,
        name: prefix + sec.name,
        bar: sessionBeatToBBT(secBeat).bar,
        beat: secBeat,
        isSection: true,
      });
    }

    let scenesAdded = 0;
    if (state.prefs.add_to_session_scenes && HX.S) {
      if (!Array.isArray(HX.S.scenes)) HX.S.scenes = [];
      const createdSet = new Set(createdTrackIds);
      for (let s = 0; s < secs.length; s++) {
        const sec = secs[s];
        const slots = sess.tracks.map((tr) => {
          if (!tr || !createdSet.has(tr.id)) return null;
          return {
            name: prefix + sec.name,
            bars: sec.bars,
            color: tr.color || '#d4845a',
            generated: true,
          };
        });
        HX.S.scenes.push({
          id: 'rmx_scene_v' + version + '_' + s,
          name: prefix + sec.name,
          tempo: Number(remix.target_bpm) || Number(sess.tempo) || 120,
          bars: sec.bars,
          slots,
        });
        scenesAdded += 1;
      }
    }

    if (typeof HX.emit === 'function') {
      try { HX.emit('session'); } catch (_) {}
      try { HX.emit('cues'); } catch (_) {}
      try { HX.emit('tracks'); } catch (_) {}
    }
    return { tracksAdded: createdTrackIds.length, scenesAdded, trackIds: createdTrackIds };
  }

  /* job: js/engine_job.js, which remembers what is made here so one Undo can take it back; prefs: the settings of the
     click that asked for this remix (a Redo comes later, when they may have changed) */
  async function applyLiveEngineStemsAndScenes(remix, renderRes, startBar, version, job, prefs) {
    const M = HX.mcp;
    const E = job || M;
    prefs = prefs || state.prefs;
    const sess = getSession();
    const sr = Number(sess.sampleRate || sess.sr) || 48000;
    const viewBpm = Number(sess.tempo) > 0 ? Number(sess.tempo) : 120;
    const bpm = Number(remix.target_bpm) > 0 ? Number(remix.target_bpm) : viewBpm;
    /* startBar is a bar of the song, so its place on the timeline follows the song's time signature */
    const startBeat = sessionBarToBeat(startBar);
    const posSamples = Math.round(((startBeat * 60) / viewBpm) * sr);
    /* where a beat of the remix sounds in the session. The remix counts beats of its own steady tempo; its notes already
       sit where the players put each beat (played_beats), its sections are still counted. */
    const played = Array.isArray(remix.played_beats) && remix.played_beats.length > 1 ? remix.played_beats : null;
    const noteBeat = (b) => startBeat + (b * viewBpm) / bpm;
    /* behind a song with bars of its own the ruler gets the same bars again, before anything is put on them */
    const own = songGrid();
    if (played && own.beats && prefs.placement_mode === 'append_after' && startBar > own.bar && E && typeof E.call === 'function') {
      try { await HX.songParts.rulerBehind(E, own, startBar, played.map((b) => (b * 60) / bpm)); } catch (e) {
        if (HX.log) HX.log('err', 'the bars behind the song keep one tempo: ' + (e && e.message ? e.message : e));
      }
    }
    const countedBeat = (b) => {
      if (!played) return noteBeat(b);
      const i = Math.max(0, Math.min(played.length - 2, Math.floor(b)));
      return noteBeat(played[i] + (b - i) * (played[i + 1] - played[i]));
    };
    const prefix = 'R' + version + ' · ';

    const stems = (Array.isArray(renderRes && renderRes.stems) ? renderRes.stems : [])
      .filter((st) => st && st.path && !st.muted_by_default);

    const roleColors = {
      drums: '#ef4444',
      sub_bass: '#a855f7',
      wobble_bass: '#7b6bd6',
      pad: '#3b82f6',
      fx: '#f59e0b',
      reverse_pad: '#06b6d4',
      reverse_guitar: '#22d3ee',
      guitar_chops: '#eab308',
      beat_shifted: '#f97316',
      vocal_chops: '#ec4899',
      strings_swells: '#a855f7',
    };
    const bal = String(prefs.companion_balance || 'tucked');
    const roleFaderDb = {
      drums: bal === 'tucked' ? -7.0 : (bal === 'balanced' ? -3.5 : -1.5),
      sub_bass: bal === 'tucked' ? -8.5 : (bal === 'balanced' ? -4.5 : -3.0),
      wobble_bass: bal === 'tucked' ? -7.5 : (bal === 'balanced' ? -4.5 : -3.5),
      pad: -6.5,
      fx: -6.5,
      reverse_pad: -7.5,
      reverse_guitar: -6.5,
      guitar_chops: -4.5,
      beat_shifted: -5.5,
      vocal_chops: -5.0,
      strings_swells: -8.5,
    };
    Object.entries((typeof remix !== 'undefined' && remix && remix.taste && remix.taste.fader_db) || {}).forEach(([role, db]) => {   /* lessons in use */
      if (roleFaderDb[role] !== undefined && Number.isFinite(db)) roleFaderDb[role] += db;
    });
    /* the render's Release Gate judge settles each stem's fader (bounded critic moves, at most 3 dB from these);
       if the judge did not move it, use the measured beside-your-part level from part_levels.py */
    const judged = (renderRes && renderRes.release_gate && renderRes.release_gate.fader_db) || {};
    const stemFader = {};
    ((renderRes && Array.isArray(renderRes.stems)) ? renderRes.stems : []).forEach((st) => {
      if (st && st.role && typeof st.fader_db === 'number' && Number.isFinite(st.fader_db)) stemFader[st.role] = st.fader_db;
    });
    const faderDbFor = (role) => {
      const v = judged[role];
      if (typeof v === 'number' && Number.isFinite(v)) return v;
      if (typeof stemFader[role] === 'number') return stemFader[role];
      return roleFaderDb[role] !== undefined ? roleFaderDb[role] : -4.5;
    };

    // 1) Non-destructive clip copy for open live sessions (keeps every vocal harmony & band track individually editable with zero shared-bus bleed)
    const toolsList = Array.isArray(M && M.tools) ? M.tools : [];
    /* a new track of the engine's; its id, or null */
    const newTrack = async (args) => {
      const made = await E.call('tracks_add', Object.assign({ count: 1, insert: 'end' }, args));
      const routes = (made && made.created && made.created.routes) || [];
      if (routes.length === 1 && routes[0].id != null) return String(routes[0].id);
      const tl = await E.call('tracks_list');
      const list = (tl && tl.tracks) || tl || [];
      for (let k = list.length - 1; k >= 0; k--) {
        if (!list[k] || list[k].name !== args.name) continue;
        const id = String(list[k].id);
        if (job && !job.tracks.includes(id)) job.tracks.push(id);
        return id;
      }
      return null;
    };
    const dropTrack = async (tid) => { try { await E.call('track_remove', { track_id: tid, confirm: true }); } catch (_) {} };
    /* the first of these plug-ins the engine has, put on the track: { name, index }, or null when it has none of them */
    const addInstrument = async (tid, wanted) => {
      for (let i = 0; i < wanted.length; i++) {
        try {
          const got = await E.call('plugin_add_by_plugin_id', { id: tid, pluginId: wanted[i].id });
          return { id: wanted[i].id, name: wanted[i].name, index: got && typeof got.pluginIndex === 'number' ? got.pluginIndex : 0 };
        } catch (_) { /* not installed here: the next one */ }
      }
      return null;
    };
    /* notes = [{ on, off, note, vel }] in beats of the session's timeline, as one new MIDI clip from the remix's first bar */
    const inMusic = (vb) => { const g = tempoGrid(); return g ? g.G.music(vb) : vb; };
    const importNotes = async (tid, name, notes) => {
      const from = inMusic(startBeat);
      let endBar = remixEndBar(startBar, Math.max(4, Number(remix.bars) || 32)) + 1;
      notes.forEach((n) => { endBar = Math.max(endBar, sessionBarNear(Math.max(n.on, n.off - 2 * NEAR_BAR)).bar + 1); });
      await E.call('midi_note_import_json_to_new_region_bbt', {
        trackId: tid,
        name,
        startBar,
        startBeat: 1,
        endBar,
        endBeat: 1,
        midi: HX.songParts.noteImport(notes.map((n) => ({
          t: inMusic(n.on) - from, len: inMusic(n.off) - inMusic(n.on), note: n.note, vel: n.vel,
        }))),
      });
    };
    /* "replace" and "mute" are about the person's own parts: the remix plays without them, and nothing is deleted */
    const leftOut = new Set(((renderRes && renderRes.left_out_tracks) || []).map(String));
    const mutedClips = [];
    const origSongEndBeat = Math.max(sessionBarToBeat(computeSongSessionBars() + 1), computeSongEndBeat());
    if (
      prefs.preserve_editable_tracks &&
      prefs.placement_mode === 'append_after' &&
      startBar > 1 &&
      M && typeof M.call === 'function' &&
      toolsList.includes('region_copy_to_bbt')
    ) {
      const origTracks = getSessionTracks().filter((tr) => tr && !tr.isMaster && !tr.isReturn && !tr.mute && !isGeneratedTrack(tr));
      const isCopy = remixCopyTest();
      /* decided for every clip before the first copy is made: the copies of this pass must not change the answer */
      const toCopy = [];
      for (let ti = 0; ti < origTracks.length; ti++) {
        const clips = Array.isArray(origTracks[ti].clips) ? origTracks[ti].clips : [];
        for (let ci = 0; ci < clips.length; ci++) {
          const cl = clips[ci];
          if (!cl || !cl.id || cl.muted || isCopy(origTracks[ti], cl)) continue;
          toCopy.push(cl);
        }
      }
      const copySet = new Set(toCopy);
      const lead = viewBeats(songGrid().origin);
      let copiedCount = 0;
      for (let ti = 0; ti < origTracks.length; ti++) {
        const tr = origTracks[ti];
        if (leftOut.has(String(tr.id))) continue;
        const clips = Array.isArray(tr.clips) ? tr.clips : [];
        for (let ci = 0; ci < clips.length; ci++) {
          const cl = clips[ci];
          if (!copySet.has(cl)) continue;
          const clStart = Number(cl.start) || 0;
          // Only copy original song clips (never re-copy clips from earlier Remix #1/#2 variations!)
          if (clStart >= origSongEndBeat - 0.01) continue;
          /* the same distance after the remix's first bar as the clip sits after the song's first whole bar */
          const destBeat = Math.max(0, startBeat + clStart - lead);
          const dest = HX.songParts.bbt(destBeat);
          try {
            await E.call('region_copy_to_bbt', {
              regionId: String(cl.id),
              trackId: String(tr.id),
              bar: dest.bar,
              beat: dest.beat,
            });
            copiedCount += 1;
            state.remixCopies.push({ trackId: String(tr.id), start: destBeat, len: Number(cl.len) || 0 });
          } catch (_) {}
        }
      }
      if (copiedCount > 0 && HX.toast) {
        HX.toast('Copied ' + copiedCount + ' original clips non-destructively to Bar ' + startBar, 2200);
      }
    } else if (prefs.placement_mode === 'overlay_existing' && leftOut.size && job && toolsList.includes('region_mute')) {
      const to = startBeat + (Number(remix.bars) || 32) * 4 * (viewBpm / bpm);
      for (const tr of getSessionTracks().filter((t) => t && leftOut.has(String(t.id)))) {
        for (const cl of (Array.isArray(tr.clips) ? tr.clips : [])) {
          const at = Number(cl && cl.start) || 0;
          if (!cl || !cl.id || cl.muted || at >= to - 0.01 || at + (Number(cl.len) || 0) <= startBeat + 0.01) continue;
          await job.call('region_mute', { region_id: String(cl.id), muted: true }, { quiet: true });
          mutedClips.push({ trackId: String(tr.id), id: String(cl.id) });
        }
      }
    }

    /* 2) The chops as an instrument: a HypnoMix Sampler track with a pad for every chop (and more versions beside them)
       and the notes that play them. The same chops as audio come in only when that can't be done. */
    const samplePads = Array.isArray(renderRes && renderRes.sample_pads) ? renderRes.sample_pads : [];
    const padCap = Math.max(16, Math.min(64, Number(prefs.sampler_pad_count) || 64));
    const inKit = new Set(stems.filter((st) => st.midi_sampler_preferred).map((st) => String(st.role || '').toLowerCase()));
    const kitNotes = inKit.size && Array.isArray(renderRes && renderRes.microsample_midi_notes) ? renderRes.microsample_midi_notes : [];
    let padTrackId = null;
    if (
      samplePads.length &&
      HX.samplerUI && typeof HX.samplerUI.serializeZones === 'function' &&
      ['plugin_add_by_plugin_id', 'plugin_set_property', 'midi_note_import_json_to_new_region_bbt'].every((n) => toolsList.includes(n))
    ) {
      const kitName = prefix + (padCap >= 64 ? 'Melodic & Rhythmic Micro-Samples (64-Pad Push 3 MIDI)' : '16-Pad Sample Kit');
      const kitDb = inKit.size ? Math.max(...Array.from(inKit).map(faderDbFor)) : -4.5;
      let tid = null;
      try {
        tid = await newTrack({ type: 'midi', name: kitName });
        const inst = tid && await addInstrument(tid, [{ id: 'lv2:urn:hypnomix:sampler', name: 'HypnoMix Sampler' }]);
        if (!inst) throw new Error('no sampler');
        const zones = samplePads.slice(0, padCap).map((p, idx) => {
          const note = Number(p.midi_note != null ? p.midi_note : 36 + idx);
          const role = String(p.role || '').toLowerCase();
          /* the track has one fader: a pad that sat lower in the remix gets the difference here */
          const gainDb = roleFaderDb[role] !== undefined ? Math.max(-24, Math.min(0, faderDbFor(role) - kitDb)) : 0;
          return { path: String(p.path || ''), loKey: note, hiKey: note, rootKey: note, gainDb };
        }).filter((z) => z.path);
        await E.call('plugin_set_property', {
          id: tid,
          pluginIndex: inst.index,
          propertyUri: 'urn:hypnomix:sampler:zones',
          value: HX.samplerUI.serializeZones(zones),
          valueType: 'string',
        });
        /* One-Shot: a short tap on a pad plays the whole piece */
        try { await E.call('plugin_set_parameter_by_control_value', { id: tid, pluginIndex: inst.index, controlId: 11, value: 1 }); } catch (_) {}
        if (kitNotes.length) {
          await importNotes(tid, prefix + 'Chops', kitNotes.map((n) => {
            const on = noteBeat(Number(n.start_beat) || 0);
            return { on, off: noteBeat((Number(n.start_beat) || 0) + Math.max(0.05, Number(n.length_beats) || 0.25)), note: Number(n.pitch), vel: Number(n.velocity) || 127 };
          }));
        }
        if (toolsList.includes('track_set_fader_db')) {
          const loud = Array.from(inKit).find((role) => faderDbFor(role) === kitDb);
          if (loud) state.remixTrackStarts[tid] = { role: loud, startDb: kitDb, name: kitName };
          try { await E.call('track_set_fader_db', { id: tid, db: kitDb }); } catch (_) {}
        }
        try { await E.call('track_set_color', { track_id: tid, color: roleColors.guitar_chops }); } catch (_) {}
        padTrackId = tid;
      } catch (e) {
        if (HX.log) HX.log('err', 'the chops could not become a sampler track, so they come in as audio: ' + (e && e.message ? e.message : e));
        if (tid) await dropTrack(tid);
      }
    }

    /* 3) The new bass and pads also as notes, with an instrument, when "Generative MIDI" is on. The part that plays is the
       audio one, whose level was checked against the song; the track with the notes comes in muted, ready to edit. */
    const midiTrackIds = [];
    const asNotes = [];
    if (
      prefs.allow_generative_midi &&
      prefs.generation_policy !== 'sample_only' &&
      toolsList.includes('midi_note_import_json_to_new_region_bbt') &&
      toolsList.includes('plugin_add_by_plugin_id') &&
      toolsList.includes('track_set_mute') &&
      Array.isArray(remix && remix.tracks)
    ) {
      const hypnoBass = { id: 'vst3:717367CF5F4A6D5D998D97AE23DC353D', name: 'HypnoBass' };
      const synth = { id: 'lv2:urn:hypnomix:synth', name: 'HypnoMix Synth' };
      const instruments = { sub_bass: [hypnoBass, synth], wobble_bass: [hypnoBass, synth], pad: [synth] };
      for (let mi = 0; mi < remix.tracks.length; mi++) {
        const mt = remix.tracks[mi];
        if (!mt || mt.muted_by_default || !Array.isArray(mt.notes) || !mt.notes.length) continue;
        const mRole = String(mt.role || '').toLowerCase();
        if (!instruments[mRole]) continue;
        const mName = prefix + (mt.name || mRole) + ' (MIDI)';
        let tid = null;
        try {
          tid = await newTrack({ type: 'midi', name: mName });
          if (!tid) continue;
          await E.call('track_set_mute', { id: tid, value: true });
          const inst = await addInstrument(tid, instruments[mRole]);
          if (!inst) throw new Error('no instrument');
          if (inst.id === synth.id) { try { await HX.synthSound(E, tid, inst.index, mRole, HX.S.session.tempo); } catch (_) { /* it plays its start sound */ } }
          await importNotes(tid, mName, mt.notes.map((n) => {
            const start = Number(n.start != null ? n.start : (n.t || 0));
            const dur = Math.max(0.125, Number(n.dur != null ? n.dur : (n.len || 0.5)));
            return {
              on: noteBeat(start),
              off: noteBeat(start + dur),
              note: Math.max(0, Math.min(127, Math.round(Number(n.pitch) || 48))),
              vel: Math.max(1, Math.min(127, Math.round(Number(n.vel) || 96))),
            };
          }));
          if (toolsList.includes('track_set_fader_db')) {
            try { await E.call('track_set_fader_db', { id: tid, db: faderDbFor(mRole) }); } catch (_) {}
            const stem = stems.find((st) => st.role === mRole);
            if (stem) asNotes.push({ id: tid, role: mRole, muted: true, notes: mt.notes, like: { path: stem.path, start_s: posSamples / sr, fader_db: faderDbFor(mRole) } });
          }
          try { await E.call('track_set_color', { track_id: tid, color: roleColors[mRole] }); } catch (_) {}
          midiTrackIds.push(tid);
        } catch (e) {
          if (HX.log) HX.log('err', 'no notes track for ' + mName + ': ' + (e && e.message ? e.message : e));
          if (tid) await dropTrack(tid);
        }
      }
    }

    /* unmuted instead of its stem, a track with the notes is as loud as the stem was */
    if (asNotes.length) {
      const known = renderRes.noteFaders;
      const got = known ? {} : await HX.songParts.levels(E, asNotes, { bars: remix.bars, secOf: (b) => posSamples / sr + (b * 60) / bpm });
      renderRes.noteFaders = known || asNotes.map((p) => (got[p.id] ? got[p.id].fader_db : null));      /* (a redo does not measure again) */
      for (let i = 0; i < asNotes.length; i++) {
        const db = renderRes.noteFaders[i];
        if (db != null) { try { await E.call('track_set_fader_db', { id: asNotes[i].id, db }); } catch (_) {} }
      }
    }

    const stemIdToTrackId = {};
    let tracksAdded = midiTrackIds.length + (padTrackId ? 1 : 0);

    for (let i = 0; i < stems.length; i++) {
      const st = stems[i];
      /* the kit plays these */
      if (padTrackId && inKit.has(String(st.role || '').toLowerCase())) continue;
      const trackName = prefix + (st.name || st.role || ('Stem ' + (i + 1)));
      try {
        const tid = await newTrack({ type: 'audio', name: trackName, inputChannels: 2, outputChannels: 2 });
        if (tid) {
          const color = roleColors[st.role] || '#d4845a';
          try { await E.call('track_set_color', { track_id: tid, color }); } catch (_) {}
          if (Array.isArray(M.tools) && M.tools.includes('track_set_fader_db') && !state.userMovedFaders.has(tid)) {
            const initDb = faderDbFor(st.role);
            state.remixTrackStarts[tid] = { role: st.role, startDb: initDb, name: trackName };
            try { await E.call('track_set_fader_db', { id: tid, db: initDb }); } catch (_) {}
          }
          try {
            await E.call('session_import_audio', {
              paths: [st.path],
              mode: 'to_track',
              track_id: tid,
              position_samples: posSamples,
            }, { timeoutMs: 60000 });
            await HX.songParts.nameClips(E, tid, st.name);
          } catch (_) {
            await dropTrack(tid);   /* no empty track where a part of the remix should be */
            continue;
          }
          if (Array.isArray(M.tools) && M.tools.includes('route_set_output_auto')) {
            try { await E.call('route_set_output_auto', { route_id: tid }); } catch (_) {}
          }
          stemIdToTrackId[st.id || st.role || trackName] = tid;
          tracksAdded += 1;
        }
      } catch (_) {}
    }

    // Add numbered section markers, each on the bar its section begins with
    if (Array.isArray(M.tools) && M.tools.includes('markers_add')) {
      const secs = (Array.isArray(remix.sections) ? remix.sections : []).map((s, si) => HX.songParts.section(s, si));
      for (let s = 0; s < secs.length; s++) {
        const sec = secs[s];
        const at = sessionBarNear(countedBeat(sec.from));
        try {
          await E.call('markers_add', {
            name: prefix + sec.name,
            type: 'section',
            bar: at.bar,
            beat: at.beat,
          });
        } catch (_) {}
      }
    }

    if (padTrackId) stemIdToTrackId.sample_kit = padTrackId;
    // Load Session View scenes strictly serially (FIFO) into first empty scene row
    let scenesAdded = 0;
    const scenes = Array.isArray(renderRes && renderRes.scenes) ? renderRes.scenes : [];
    if (prefs.add_to_session_scenes && scenes.length && typeof HX.cueSetClip === 'function') {
      let baseSlot = 0;
      const cueTracks = (HX.cues && HX.cues.tracks) || {};
      Object.keys(cueTracks).forEach((tk) => {
        const slots = (cueTracks[tk] && cueTracks[tk].slots) || {};
        Object.keys(slots).forEach((sn) => {
          const idx = Number(sn);
          if (Number.isFinite(idx) && slots[sn] && !slots[sn].empty && idx >= baseSlot) {
            baseSlot = idx + 1;
          }
        });
      });

      for (let si = 0; si < scenes.length; si++) {
        const sc = scenes[si];
        const slotIdx = baseSlot + si;
        const clips = Array.isArray(sc.clips) ? sc.clips : [];
        let loadedAny = false;
        for (let ci = 0; ci < clips.length; ci++) {
          const cl = clips[ci];
          const tid = stemIdToTrackId[cl.stem_id] || stemIdToTrackId[cl.role];
          if (!tid || !cl.path) continue;
          try {
            await HX.cueSetClip(tid, slotIdx, {
              file: cl.path,
              props: {
                name: sc.name || (prefix + 'Scene ' + (si + 1)),
                beats: Math.max(4, (Number(cl.bars) || 4) * REMIX_BAR_BEATS),
                tempo: bpm,
              },
            });
            loadedAny = true;
          } catch (_) {}
        }
        if (loadedAny) scenesAdded += 1;
      }
    }

    if (!job && typeof HX.loadFromEngine === 'function') {
      try { await (HX.reloadKeepingHistory || HX.loadFromEngine)(); } catch (_) {}
    }
    return { tracksAdded, scenesAdded, padTrackId, mutedClips, trackIds: Object.values(stemIdToTrackId) };   /* what plays: the A/B switch must not open the muted note tracks */
  }

  /* one plain sentence about the render's Release Gate result (the same checks the HypnoRemix Live device runs) */
  const GATE_PLAIN = {
    1: 'the sample rate or length needs a look',
    2: 'there is a silent or muted gap',
    3: 'peaks are too loud (close to clipping or over it)',
    4: 'the mix sounds squashed',
    5: 'the level jumps suddenly',
    6: 'the tone is unbalanced (too much low end, mud or harshness)',
    7: 'the level pumps or wobbles',
    8: 'the stereo image has a phase problem (it may thin out in mono)',
    9: 'the vocal sits low under the music',
    10: 'the start or the end needs a listen',
  };
  /* the same checks by the names the gate gives the ones the song fails without the remix (ears/release_gate.py CHECK_NAMES) */
  const GATE_NAMES = ['sample_rate_and_duration', 'silence_and_automation_mutes', 'clicks_clipping_and_true_peak', 'loudness_and_crest',
    'sudden_volume_jumps', 'tonal_balance_corridor', 'compressor_warble_flutter', 'stereo_phase_and_mono_compat',
    'vocal_snr_and_anti_acapella', 'intro_outro_envelope'];
  function remixGateNote(g) {
    if (!g) return '';
    if (!g.ran) {
      /* say that the check didn't run, and why, instead of saying nothing */
      const why = String(g.reason || '').trim();
      if (!why) return '';
      return 'Sound check: not checked. ' + why.charAt(0).toUpperCase() + why.slice(1) + (/[.!?]$/.test(why) ? '' : '.');
    }
    const fd = g.fader_db || {};
    let cut = 0;
    let lift = 0;
    Object.keys(fd).forEach((role) => {
      const start = (g.fader_start_db || {})[role];
      const d = Number(fd[role]) - start;
      if (typeof start !== 'number' || !Number.isFinite(d)) return;
      if (d < 0) cut = Math.max(cut, -d); else lift = Math.max(lift, d);
    });
    let movedTxt = '';
    if (cut >= 0.1 && lift >= 0.1) movedTxt = ' Remix track levels were adjusted by up to ' + Math.max(cut, lift).toFixed(1) + ' dB.';
    else if (cut >= 0.1) movedTxt = ' The remix tracks were turned down by up to ' + cut.toFixed(1) + ' dB to make room.';
    else if (lift >= 0.1) movedTxt = ' The remix tracks were turned up by up to ' + lift.toFixed(1) + ' dB.';
    if (g.verdict === 'pass') return 'Sound check: all ' + (g.checks_run || []).length + ' checks passed.' + movedTxt;
    const songs = new Set((g.song_failed_checks || []).map((n) => GATE_NAMES.indexOf(n) + 1));
    const words = (list) => list.map((c) => GATE_PLAIN[c] || 'one check needs a listen').join('; ');
    const failed = g.failed_checks || [];
    const already = words(failed.filter((c) => songs.has(Number(c))));
    const added = words(failed.filter((c) => !songs.has(Number(c))));
    const what = [added && (added + '.'), already && ((added ? 'Y' : 'y') + 'our song has this without the remix too: ' + already + '.')].filter(Boolean).join(' ');
    return 'Sound check: ' + (what || 'something needs a listen.') + movedTxt
      + ' Listen to this part and adjust your own tracks if needed.' + (g.reference_note ? ' ' + g.reference_note : '');
  }

  async function generateAndAddRemix() {
    if (state.busy) return;
    /* a reloaded page starts counting at 1 again: go on after the remixes the session already holds, so two
       remixes never share "R1 · …" names (tracks are found by name, and markers say where each remix starts) */
    const version = Math.max(Number(state.nextVersion) || 1, highestRemixVersionInSession() + 1);
    const startBar = nextStartBarOf();
    state.busy = true;
    state.busyText = 'Generating Remix #' + version + ' (keeping all vocal harmonies intact)…';
    state.notice = '';
    render();

    try {
      const stillThere = HX.songParts.stillThere();
      const sources = await collectAllSessionAudioSources();
      const payload = buildRequestPayload(sources, startBar, version);

      let remix = null;
      let usedBackend = false;
      try {
        remix = await apiPost('/api/daw/remix/build', payload);
        usedBackend = true;
      } catch (_) {
        remix = buildLocalFallbackRemix(startBar, version);
      }
      state.lastRemix = remix;

      const isEngineConnected = !!(
        HX.mcp &&
        HX.mcp.connected &&
        typeof HX.mcp.call === 'function' &&
        Array.isArray(HX.mcp.tools) &&
        HX.mcp.tools.includes('session_import_audio')
      );

      let resultCounts = { tracksAdded: 0, scenesAdded: 0, padsAdded: 0 };
      let gateNote = '';
      let item = null;
      if (isEngineConnected) {
        if (!usedBackend) {
          throw new Error('Remix backend failed while live engine is connected; no phantom tracks were added.');
        }
        state.busyText = 'Rendering Remix #' + version + ' (' + state.prefs.speed_mode + ' mode) stems, swells & scenes…';
        render();
        const allHost = [].concat(sources.harmonic_paths, sources.drum_paths, sources.vocal_paths);
        const renderRes = await apiPost('/api/daw/remix/render_stems', {
          remix,
          dubstep_style: (state.prefs.genre === 'dubstep' && state.prefs.dubstep_style) ? state.prefs.dubstep_style : undefined,
          render_engine: 'dsp',
          speed_mode: state.prefs.speed_mode,
          generation_policy: state.prefs.generation_policy,
          allow_generative_midi: state.prefs.allow_generative_midi && state.prefs.generation_policy !== 'sample_only',
          allowed_new_instruments: allowedNewInstrumentIds(),
          end_to_end_mix_master: !!state.prefs.end_to_end_mix_master,
          track_overrides: Object.assign({}, state.prefs.track_overrides),
          host_audio_paths: allHost,
          vocal_paths: sources.vocal_paths,
          host_mix: Array.isArray(sources.host_mix) && sources.host_mix.length ? sources.host_mix : undefined,
          note_tracks: getSessionTracks().filter((tr) => tr && tr.kind === 'midi' && !tr.mute && !isGeneratedTrack(tr) && !state.prefs.untouched_track_ids.map(String).includes(String(tr.id)))
            .map((tr) => ({ id: String(tr.id), name: String(tr.name || '') })),
          session_dir: sources.session_dir || undefined,
          techniques: activeTechniqueIds(),
          selective_fx: activeSelectiveFxIds(),
          fx_target_scope: state.prefs.fx_target_scope || 'per_section_smart',
          fx_sparsity: state.prefs.fx_sparsity || 'balanced',
          preserve_editable_tracks: !!state.prefs.preserve_editable_tracks,
          build_on_existing_tracks: !!state.prefs.build_on_existing_tracks,
          staged_intro_outro: !!state.prefs.staged_intro_outro,
          sparse_micro_samples: !!state.prefs.sparse_micro_samples,
          humanized_pitch_timing: !!state.prefs.humanized_pitch_timing,
          remix_mode: state.prefs.remix_mode || 'studio_deep',
          sampler_pad_count: Number(state.prefs.sampler_pad_count) || 16,
          companion_balance: state.prefs.companion_balance || 'tucked',
          custom_prompt: String(state.prefs.custom_prompt || '').trim(),
          instrument_actions: Object.assign({}, state.prefs.instrument_actions),
          variation_amount: state.prefs.variation_amount / 100,
          loop_length_bars: state.prefs.loop_length_bars,
          match_original_levels_fx: state.prefs.match_original_levels_fx,
          keep_vocal_harmonies: state.prefs.keep_vocal_harmonies,
          add_to_session_scenes: state.prefs.add_to_session_scenes,
          generate_sample_pads: state.prefs.generate_sample_pads,
          use_separated_stems: !!state.prefs.use_separated_stems,
          reference_track_path: (state.prefs.reference_track_path || '').trim() || undefined,
          placement_mode: state.prefs.placement_mode,
          remix_version: version,
        });
        state.lastRenderLevels = Array.isArray(renderRes && renderRes.stems)
          ? renderRes.stems.map((s) => s && s.level_words).filter(Boolean)
          : [];
        const asked = JSON.parse(JSON.stringify(state.prefs));
        let copies = [];
        let trackIds = [];
        const putIn = async (job) => {
          const had = new Set(state.remixCopies);
          let got;
          try {
            got = await applyLiveEngineStemsAndScenes(remix, renderRes, startBar, version, job, asked);
          } finally {
            copies = state.remixCopies.filter((c) => !had.has(c));
            trackIds = job ? job.tracks.slice() : [];
          }
          if (got.tracksAdded <= 0) throw new Error('No remix stems could be imported into the engine session.');
          return got;
        };
        /* what this panel remembers of a remix that is taken out of the song again */
        const forget = () => {
          state.remixCopies = state.remixCopies.filter((c) => !copies.includes(c));
          trackIds.forEach((id) => { delete state.remixTrackStarts[id]; });
          state.history = state.history.filter((it) => it !== item);
          if (state.abCompare && state.abCompare.version === version) state.abCompare = null;
          state.notice = 'Remix #' + version + ' is out of the song again. Redo brings it back.';
          state.noticeKind = 'ok';
          render();
        };
        /* the whole remix is one step of the undo list, and one that fails half way leaves nothing behind */
        const inQueue = typeof HX.serial === 'function' ? HX.serial : (fn) => fn();
        resultCounts = await inQueue(async () => {
          if (!stillThere()) throw new Error(HX.songParts.CHANGED);
          const job = HX.engineJob ? await HX.engineJob.begin() : null;
          let got;
          try {
            got = await putIn(job);
          } catch (e) {
            if (job) { await job.drop(); forget(); }
            throw e;
          }
          if (job) {
            await job.finish('Remix #' + version, {
              undone: forget,
              redo: async (again) => {
                const back = await putIn(again);
                Object.assign(item, { trackIds: back.trackIds, padTrackId: back.padTrackId || null, mutedClips: back.mutedClips });
              },
              redone: () => {
                state.history = [item].concat(state.history);
                state.notice = 'Remix #' + version + ' is back at Bars ' + item.startBar + '–' + item.endBar + '.';
                state.noticeKind = 'ok';
                render();
              },
            });
          }
          return got;
        });
        gateNote = remixGateNote(renderRes && renderRes.release_gate);
        const pads = Array.isArray(renderRes && renderRes.sample_pads) ? renderRes.sample_pads : [];
        state.lastSamplePads = pads;
        resultCounts.padsAdded = resultCounts.padTrackId ? pads.length : 0;
      } else {
        resultCounts = appendMockArrangementAndScenes(remix, startBar, version, remix.tracks || []);
        resultCounts.padsAdded = state.prefs.generate_sample_pads ? 16 : 0;
      }

      const endBar = remixEndBar(startBar, Number(remix.bars) || 32);
      const gObj = state.genres[state.prefs.genre] || { label: state.prefs.genre };
      item = {
        version,
        speedMode: state.prefs.speed_mode,
        genre: state.prefs.genre,
        genreLabel: remix.genre_label || gObj.label,
        substyleLabel: remix.substyle_label || state.prefs.substyle,
        startBar,
        endBar,
        bars: Number(remix.bars) || 32,
        tracksAdded: resultCounts.tracksAdded,
        scenesAdded: resultCounts.scenesAdded,
        padsAdded: resultCounts.padsAdded || 0,
        padTrackId: resultCounts.padTrackId || null,
        trackIds: Array.isArray(resultCounts.trackIds) ? resultCounts.trackIds : [],
        mutedClips: resultCounts.mutedClips || [],
        placementMode: state.prefs.placement_mode,
        techniquesCount: activeTechniqueIds().length,
        rateId: 'v' + version + '-' + Date.now().toString(36),
      };
      state.history.unshift(item);
      state.nextVersion = version + 1;

      state.notice = 'Added Remix #' + version + ' (' + (remix.genre_label || gObj.label)
        + ' · ' + state.prefs.speed_mode + ') to Arrangement at Bars ' + startBar + '–' + endBar
        + (resultCounts.scenesAdded > 0 ? (' + ' + resultCounts.scenesAdded + ' Session scenes') : '')
        + (resultCounts.padsAdded > 0 ? (' + ' + resultCounts.padsAdded + ' sample pads') : '')
        + '. Keep tweaking and click again to add Remix #' + state.nextVersion + '!'
        + (gateNote ? ' ' + gateNote : '');
      state.noticeKind = 'ok';
      if (HX.toast) HX.toast('Added Remix #' + version + ' at Bar ' + startBar, 3800);
      if (HX.api && HX.api.inApp) {
        HX.api.post('/api/chat/memory', {
          action: 'guide_finished',
          asked: state.guideQuestion ? state.guideQuestion.id : undefined,
          kind: 'remix',
          session: state.guideSession,
          has: detectSongContext().has || [],
        }).then(() => {
          state.guideSession = 'rmx-' + Date.now().toString(36);
          loadGuideQuestion();
        }).catch(() => {});
      }
    } catch (err) {
      const why = err && err.message ? err.message : String(err);
      state.notice = why === HX.songParts.CHANGED ? why : 'Remix generation failed: ' + why;
      state.noticeKind = 'err';
    } finally {
      state.busy = false;
      state.busyText = '';
      render();
    }
  }

  function jumpToBarInArrange(bar) {
    const targetBeat = Math.max(0, sessionBarToBeat(bar));
    if (typeof HX.locate === 'function') {
      HX.locate(targetBeat);
    } else if (HX.S && HX.S.transport) {
      HX.S.transport.beat = targetBeat;
    }
    if (typeof HX.setView === 'function') {
      HX.setView('arrange');
    }
    if (HX.toast) HX.toast('Jumped to Bar ' + bar, 2000);
  }

  function renderGuideStrip() {
    if (state.guideQuestion) {
      const q = state.guideQuestion;
      return h('aside.rmx-guide#rmxGuideStrip', { 'aria-label': 'Guided taste question' },
        h('p.rmx-guide-ask', null, q.ask),
        h('div.rmx-guide-opts', { role: 'group', 'aria-label': q.ask },
          ...(q.options || []).map((o) =>
            h('button.rmx-guide-opt' + (o.recommended ? '.rec' : ''), {
              type: 'button',
              disabled: state.guideBusy,
              'data-guide-opt': o.id,
              onclick: () => answerGuideQuestion(o.id),
            },
              h('span.rmx-guide-lbl', null, o.label + (o.recommended ? ' (recommended)' : '')),
              h('small.rmx-guide-does', null, o.does)))),
        h('div.rmx-guide-foot', null,
          h('button.btn.sm.ghost#rmxGuideDecide', {
            type: 'button',
            disabled: state.guideBusy,
            onclick: () => answerGuideQuestion('decide'),
          }, q.decide || 'You decide'),
          h('button.btn.sm.ghost#rmxGuideStop', {
            type: 'button',
            disabled: state.guideBusy,
            onclick: () => answerGuideQuestion('stop'),
          }, q.stop || 'Stop asking me')));
    }
    if (state.guideSay) {
      return h('div.rmx-guide.done#rmxGuideStrip', { role: 'status' },
        h('span', null, state.guideSay));
    }
    return null;
  }

  function renderTimelineCard() {
    const sections = (state.lastRemix && state.lastRemix.sections)
      || (state.analysis && state.analysis.sections)
      || buildLocalFallbackRemix(1, state.nextVersion).sections;
    const totalBars = sections.reduce((acc, s) => acc + Math.max(1, Number(s.bars) || 4), 0) || 32;
    const startBar = nextStartBarOf();
    const planSays = (state.lastRemix && state.lastRemix.start && Array.isArray(state.lastRemix.start.says))
      ? state.lastRemix.start.says : [];
    const planYours = (state.lastRemix && state.lastRemix.start && Array.isArray(state.lastRemix.start.yours))
      ? state.lastRemix.start.yours : state.startYours;

    return h('div.rmx-card#rmxBlueprintCard', null,
      h('div.rmx-card-head', null,
        h('h3.rmx-card-title', null, 'Arrangement Blueprint'),
        h('span.rmx-meta-pill', null, 'Bars ' + startBar + '–' + remixEndBar(startBar, totalBars) + ' (' + totalBars + ' bars)')),
      h('p.rmx-card-sub', null,
        state.prefs.structure_mode === 'keep_structure'
          ? 'Your song stays as it is, start to finish. New layers come and go around it.'
          : (state.prefs.structure_mode === 'club_extended'
            ? 'Extended DJ intro & outro wrapping a double-drop arrangement.'
            : 'Re-arranged dynamic arc with breakdowns, buildup ratchets, and high-impact drops.')),
      planSays.length
        ? h('ul.rmx-start-says#rmxStartSays', null, ...planSays.map((line) => h('li', null, line)))
        : null,
      state.lastRenderLevels.length
        ? h('ul.rmx-start-says#rmxLevelWords', null, ...state.lastRenderLevels.map((line) => h('li', null, line)))
        : null,
      h('div.rmx-timeline', null,
        ...sections.map((sec, si) => {
          const at = HX.songParts.section(sec, si);
          const firstBar = at.first ? remixEndBar(startBar, at.first) + 1 : startBar;
          const share = Math.max(10, Math.round(((Number(sec.bars) || 4) / totalBars) * 100));
          const roleCls = 'role-' + String(sec.role || 'groove').toLowerCase();
          const minH = Math.round(32 + Math.min(1, Math.max(0.2, Number(sec.energy) || 0.6)) * 28);
          return h('div.rmx-sec-block.' + roleCls, {
            style: 'flex: ' + share + ' 1 62px; min-height: ' + minH + 'px;',
            title: at.name + ' · Bars ' + firstBar + '–' + remixEndBar(startBar, at.first + at.bars),
          },
            h('span.rmx-sec-name', null, at.name),
            h('span.rmx-sec-bars', null, at.bars + (at.bars === 1 ? ' bar' : ' bars')));
        })),
      ...(planYours || []).map((line) => h('p.taste-used', null, h('span', null, line))),
      ...((state.lastRemix && state.lastRemix.taste && state.lastRemix.taste.notes) || []).map((n) => HX.tasteUsed && HX.tasteUsed(n)));
  }

  async function loadRemixVersionsAndClipboard() {
    try {
      const [vRes, cRes] = await Promise.all([
        fetch('/api/daw/remix/versions').then((r) => r.ok ? r.json() : null).catch(() => null),
        fetch('/api/daw/remix/clipboard').then((r) => r.ok ? r.json() : null).catch(() => null),
      ]);
      if (vRes && vRes.ok && Array.isArray(vRes.versions)) {
        state.snapshotVersions = vRes.versions;
        state.activeSnapshot = vRes.active || '';
      }
      if (cRes && cRes.ok) {
        state.clipboard = cRes;
      }
      render();
    } catch (_) {}
  }

  async function switchToRemixSnapshot(pathOrName) {
    if (!pathOrName || state.busy) return;
    state.busy = true;
    state.busyText = 'Switching remix version (same folder, zero restart)…';
    state.notice = '';
    render();
    try {
      const res = await apiPost('/api/daw/remix/versions/switch', { path: pathOrName });
      if (!res || !res.ok) throw new Error((res && res.error) || 'Failed to switch version');
      state.activeSnapshot = res.active || '';
      if (typeof HX.loadFromEngine === 'function') {
        try { await HX.loadFromEngine(); } catch (_) {}
      }
      state.notice = 'Switched to remix version: ' + (res.active || pathOrName);
      await loadRemixVersionsAndClipboard();
    } catch (err) {
      state.notice = 'Version switch failed: ' + (err && err.message ? err.message : String(err));
    } finally {
      state.busy = false;
      state.busyText = '';
      render();
    }
  }

  async function createLeanRemixSnapshot() {
    if (state.busy) return;
    const suggested = 'Remix_V' + Math.max(1, (state.snapshotVersions || []).length + 1);
    const name = (typeof HX.promptDialog === 'function')
      ? await HX.promptDialog({
          title: 'New Remix Version Snapshot',
          label: 'New remix version snapshot name (stays in same project folder):',
          value: suggested,
          placeholder: suggested,
          confirmLabel: 'Create Snapshot',
        })
      : suggested;
    if (name == null || !String(name).trim()) return;
    if (state.busy) return;   // another action started while the dialog was open
    state.busy = true;
    state.busyText = 'Creating lean remix version snapshot…';
    state.notice = '';
    render();
    try {
      const res = await apiPost('/api/daw/remix/versions/create', {
        name: String(name).trim(),
        switch_to: true,
        prune_other_remix_tracks: true,
      });
      if (!res || !res.ok) throw new Error((res && res.error) || 'Failed to create version');
      if (typeof HX.loadFromEngine === 'function') {
        try { await HX.loadFromEngine(); } catch (_) {}
      }
      state.notice = 'Created & switched to lean remix version "' + res.name + '"'
        + (res.pruned_tracks ? (' (pruned ' + res.pruned_tracks + ' other-version tracks)') : '');
      await loadRemixVersionsAndClipboard();
    } catch (err) {
      state.notice = 'Create version failed: ' + (err && err.message ? err.message : String(err));
    } finally {
      state.busy = false;
      state.busyText = '';
      render();
    }
  }

  async function copySelectedTrackToCrossClipboard() {
    const selId = (HX.S && HX.S.sel) || null;
    if (!selId) {
      state.notice = 'Select a track in Arrangement or Mixer first, then click Copy Track.';
      render();
      return;
    }
    try {
      const res = await apiPost('/api/daw/remix/clipboard/copy', {
        kind: 'track',
        track_id: String(selId),
        source_version: state.activeSnapshot || '',
      });
      if (!res || !res.ok) throw new Error((res && res.error) || 'Copy failed');
      state.clipboard = res;
      state.notice = 'Copied to Cross-Version Clipboard: ' + (res.summary || 'Track');
      render();
    } catch (err) {
      state.notice = 'Copy failed: ' + (err && err.message ? err.message : String(err));
      render();
    }
  }

  /* audio copied from a song of another tempo: its tempo and this song's, or null */
  function pasteTempos() {
    const it = state.clipboard && Array.isArray(state.clipboard.items) ? state.clipboard.items[0] : null;
    const from = Number(it && it.tempo), here = Number(HX.S && HX.S.session && HX.S.session.tempo);
    if (!(from > 0) || !(here > 0) || Math.abs(from - here) < 0.05) return null;
    return (it.regions || []).some((r) => r && r.type !== 'midi') ? { from: bpmWords(from), here: bpmWords(here) } : null;
  }
  const bpmWords = (v) => String(Math.round(v * 10) / 10);
  function pasteWords(res) {
    const n = res.pasted_regions || 0, t = res.tempo;
    let out = 'Pasted into active version: ' + (res.summary || 'Track') + ' (' + n + (n === 1 ? ' clip)' : ' clips)') + '.';
    if (t) out += t.matched ? ' The audio was stretched from ' + bpmWords(t.clips) + ' to ' + bpmWords(t.song) + ' BPM.'
      : ' Every clip starts on its bar, but the audio runs at its own ' + bpmWords(t.clips) + ' BPM; this song has ' + bpmWords(t.song) + '.';
    if (res.missing && res.missing.length) out += ' Not pasted, because the audio file is gone: ' + res.missing.join(', ') + '.';
    if (res.left_out && res.left_out.length) out += ' Not copied: ' + res.left_out.join(', ') + '.';
    return out;
  }

  async function pasteFromCrossClipboard() {
    if (state.busy) return;
    state.busy = true;
    state.busyText = 'Pasting track/clips into this remix version…';
    render();
    try {
      const paste = async () => {
        const got = await apiPost('/api/daw/remix/clipboard/paste', { match_tempo: !!pasteTempos() && state.matchTempo !== false });
        if (!got || !got.ok) throw new Error((got && got.error) || 'Paste failed');
        return got;
      };
      const one = HX.mcp && HX.mcp.connected && HX.engineJob && HX.engineJob.around;
      const res = one ? await HX.engineJob.around('Paste into this remix', paste) : await paste();
      if (!one && typeof HX.loadFromEngine === 'function') {
        try { await (HX.reloadKeepingHistory || HX.loadFromEngine)(); } catch (_) {}
      }
      state.notice = pasteWords(res);
    } catch (err) {
      state.notice = 'Paste failed: ' + (err && err.message ? err.message : String(err));
    } finally {
      state.busy = false;
      state.busyText = '';
      render();
    }
  }

  const trackCountWords = (n) => (n > 0 ? ' · ' + n + (n === 1 ? ' track' : ' tracks') : '');
  function renderVersionSwitcherCard() {
    const versions = Array.isArray(state.snapshotVersions) ? state.snapshotVersions : [];
    /* the open version may have changed since it was saved, so its tracks are counted here */
    const openTracks = getSessionTracks().filter((t) => t && !t.isMaster && !t.isReturn && t.kind !== 'bus').length;
    const cb = state.clipboard && !state.clipboard.empty ? state.clipboard : null;
    const isAllInArrange = state.prefs.placement_mode !== 'snapshot_lean';
    return h('div.rmx-card#rmxVersionSwitcherCard', null,
      h('div.rmx-card-head', null,
        h('h3.rmx-card-title', null, 'Remix Version Layout & Snapshots'),
        h('div.rmx-seg#rmxLayoutModeToggle', { style: 'display:inline-flex;gap:4px;' },
          h('button.btn.sm' + (isAllInArrange ? '.on' : ''), {
            type: 'button',
            onclick: () => {
              state.prefs.placement_mode = 'append_after';
              state.notice = 'Layout: Show all remix versions side-by-side in the same Arrange View.';
              render();
            },
            title: 'Stack all remix versions one after another in the same Arrange View',
          }, 'All in Arrange'),
          h('button.btn.sm' + (!isAllInArrange ? '.on' : ''), {
            type: 'button',
            onclick: () => {
              state.prefs.placement_mode = 'snapshot_lean';
              state.notice = 'Layout: Load one lean remix version at a time (~25 tracks) in the same project folder.';
              render();
            },
            title: 'Keep only one remix version loaded at a time as a lean snapshot in the same project folder',
          }, 'One at a Time'))),
      h('div.rmx-row', { style: 'display:flex;flex-wrap:wrap;gap:8px;align-items:center;' },
        versions.length > 0
          ? h('select.rmx-select#rmxVersionSelect', {
              value: (versions.find((v) => v.active) || versions[0]).path,
              onchange: (e) => switchToRemixSnapshot(e.target.value),
              title: 'Switch between remix versions in the same project folder without restarting',
            }, ...versions.map((v) =>
              h('option', { value: v.path, selected: !!v.active },
                v.name + trackCountWords(v.active ? openTracks : v.track_count) + (v.active ? ' (open now)' : ''))))
          : h('span.rmx-meta-pill', null, 'Open a project to manage remix snapshots'),
        h('button.btn.sm#btnRmxNewVersion', {
          type: 'button',
          disabled: !!state.busy,
          onclick: createLeanRemixSnapshot,
          title: 'Save a new lean remix version snapshot inside this same project folder',
        }, '+ New Lean Version'),
        h('button.btn.sm#btnRmxCopyTrack', {
          type: 'button',
          disabled: !!state.busy,
          onclick: copySelectedTrackToCrossClipboard,
          title: 'Copy the selected track (with plugins, 64-pad sampler zones & clips) to paste into another remix version',
        }, 'Copy Selected Track'),
        h('button.btn.sm#btnRmxPasteTrack', {
          type: 'button',
          disabled: !!state.busy || !cb,
          onclick: pasteFromCrossClipboard,
          title: cb ? ('Paste ' + (cb.summary || 'item') + ' into this remix version') : 'Copy a track or clip first',
        }, cb ? ('Paste: ' + String(cb.summary || 'Item').slice(0, 26)) : 'Paste Here'),
        cb && pasteTempos() ? h('label.rmx-check#rmxPasteMatchTempo', { title: 'Stretch the pasted audio to the tempo of this song. The pitch stays. Without it the audio starts on its bar and runs at its own tempo.' },
          h('input', { type: 'checkbox', checked: state.matchTempo !== false, onchange: (e) => { state.matchTempo = !!e.target.checked; } }),
          h('span', null, 'Match the tempo (' + pasteTempos().from + ' to ' + pasteTempos().here + ' BPM)')) : null));
  }

  /* Remixes that were in the song when it was opened: this page's own list is empty then, their "R2 · …" tracks and markers are not. */
  function earlierRemixes() {
    const sess = getSession(), found = new Map();
    const known = new Set(state.history.map((it) => Number(it.version)));
    const at = (ver) => { if (!found.has(ver)) found.set(ver, { version: ver, tracks: 0, beat: Infinity }); return found.get(ver); };
    getSessionTracks().forEach((tr) => {
      const ver = tr && !tr.isMaster && !tr.isReturn && tr.kind !== 'bus' ? Number(tr.generatedRemixVersion) || remixVersionOf(tr.name) : 0;
      if (!ver || known.has(ver)) return;
      const it = at(ver); it.tracks++;
      (Array.isArray(tr.clips) ? tr.clips : []).forEach((cl) => { if (cl) it.beat = Math.min(it.beat, Number(cl.start) || 0); });
    });
    [sess.markers, sess.sections, sess.locators].forEach((list) => {
      if (Array.isArray(list)) list.forEach((mk) => {
        const ver = mk ? remixVersionOf(mk.name) : 0, b = mk ? Number(mk.beat != null ? mk.beat : mk.start) : NaN;
        if (found.has(ver) && Number.isFinite(b)) found.get(ver).beat = Math.min(found.get(ver).beat, b);
      });
    });
    return [...found.values()].sort((a, b) => b.version - a.version)
      .map((it) => ({ version: it.version, tracks: it.tracks, startBar: Number.isFinite(it.beat) ? sessionBeatToBBT(it.beat).bar : 0 }));
  }

  function renderHistoryCard() {
    const earlier = earlierRemixes(), count = state.history.length + earlier.length;
    return h('div.rmx-card#rmxHistoryCard', null,
      h('div.rmx-card-head', null,
        h('h3.rmx-card-title', null, 'Remixes in This Song'),
        count ? h('span.rmx-meta-pill', null, String(count)) : null),
      count === 0
        ? h('p.rmx-empty', null, 'Each remix you generate is placed right beside your song in Arrangement View (and optionally added as Session View scenes). Stack as many versions as you like.')
        : h('div.rmx-history#rmxHistoryList', null,
            ...state.history.map((item) =>
              h('div.rmx-hist-item', { 'data-remix-version': String(item.version) },
                h('div.rmx-hist-meta', null,
                  h('span.rmx-hist-title', null, 'Remix #' + item.version + ' · ' + item.genreLabel),
                  h('span.rmx-hist-sub', null,
                    'Bars ' + item.startBar + '–' + item.endBar
                    + ' · ' + item.tracksAdded + ' tracks'
                    + (item.scenesAdded > 0 ? (' · ' + item.scenesAdded + ' scenes') : '')
                    + (item.padsAdded > 0 ? (' · ' + item.padsAdded + ' pads') : ''))),
                h('div.rmx-hist-btns', null,
                  h('button.btn.sm.rmx-ab-btn' + (state.abCompare && state.abCompare.version === item.version ? '.on' : ''), {
                    type: 'button',
                    title: 'Toggle A/B audition between Original Song and Remix #' + item.version,
                    onclick: () => toggleRemixAB(item),
                  }, (state.abCompare && state.abCompare.version === item.version && state.abCompare.mode === 'A') ? 'A · Orig' : 'B · R' + item.version),
                  h('button.btn.sm', {
                    type: 'button',
                    onclick: () => jumpToBarInArrange(item.startBar),
                  }, 'Jump'),
                  item.scenesAdded > 0
                    ? h('button.btn.sm', {
                        type: 'button',
                        onclick: () => HX.setView && HX.setView('session'),
                      }, 'Scenes')
                    : null,
                  item.padsAdded > 0
                    ? h('button.btn.sm', {
                        type: 'button',
                        onclick: () => {
                          if (item.padTrackId && HX.select) HX.select(item.padTrackId);
                          const app = document.getElementById('app');
                          if (app && app.classList.contains('bottom-min') && HX.toggleBottom) HX.toggleBottom();
                          if (HX.S && HX.S.ui) { HX.S.ui.bottom = 'devices'; if (HX.emit) HX.emit('bottom'); }
                          if (HX.setView) HX.setView('arrange');
                        },
                      }, 'Pad Kit')
                    : null),
                HX.tasteRating ? HX.tasteRating({ what: 'remix', id: item.rateId, about: 'Remix #' + item.version + ' · ' + item.genreLabel }) : null)),
            ...earlier.map((item) =>
              h('div.rmx-hist-item', { 'data-remix-version': String(item.version) },
                h('div.rmx-hist-meta', null,
                  h('span.rmx-hist-title', null, 'Remix #' + item.version),
                  h('span.rmx-hist-sub', null,
                    (item.startBar ? 'From bar ' + item.startBar + ' · ' : '') + item.tracks + (item.tracks === 1 ? ' track' : ' tracks'))),
                item.startBar
                  ? h('div.rmx-hist-btns', null, h('button.btn.sm', { type: 'button', onclick: () => jumpToBarInArrange(item.startBar) }, 'Jump'))
                  : null))));
  }

  function render() {
    if (!state.host || !state.mounted) return;
    const sess = getSession();
    state.nextVersion = Math.max(Number(state.nextVersion) || 1, highestRemixVersionInSession() + 1);   // the button names the number the next remix gets
    const bpm = Math.round(Number(sess.tempo) || 120);
    const songBars = computeSongSessionBars();
    const nextStartBar = computeNextAppendStartBar();
    /* a remix with chops always gets its pads: they are what plays the chops */
    const chopsPlay = state.prefs.micro_samples_as_midi_sampler !== false
      && ['guitar_chops', 'vocal_chops'].some((id) => !!state.prefs.techniques[id]);
    const padCount = Number(state.prefs.sampler_pad_count) >= 64 ? 64 : 16;
    const vocalTrackCount = countVocalAndHarmonyTracks();
    const genreObj = state.genres[state.prefs.genre] || FALLBACK_GENRES.sample_flip;
    const substyles = (genreObj && genreObj.substyles) || {};
    if (!substyles[state.prefs.substyle]) {
      state.prefs.substyle = (genreObj && genreObj.default_substyle) || Object.keys(substyles)[0] || 'psych_breakbeat';
    }
    const allSessionTracks = getSessionTracks().filter((tr) => tr && !tr.isMaster && !tr.isReturn);
    const genericNamedTracks = allSessionTracks.filter((tr) => GENERIC_TRACK_RX.test(String(tr.name || '').trim()));
    const sectionMarkers = Array.isArray(sess.markers) ? sess.markers.length : 0;
    const cleanupReady = genericNamedTracks.length === 0 && (sectionMarkers > 0 || !!state.analysis);

    const shell = h('div.rmx-shell#hxRemixModeRoot', null,
      // Header bar
      h('header.rmx-header', null,
        h('div.rmx-header-left', null,
          h('span.rmx-badge', null, '✦ Remix Mode'),
          h('h2.rmx-title', null, 'Song Remixer'),
          h('div.rmx-meta', null,
            h('span.rmx-meta-pill', null, bpm + ' BPM'),
            h('span.rmx-meta-pill', null, songBars + ' bars'),
            h('span.rmx-meta-pill.ok', null,
              vocalTrackCount > 0
                ? (vocalTrackCount + ' Vocal & Harmony Tracks Protected')
                : 'Vocal Harmonies Protected'))),
        h('div.rmx-header-actions', null,
          h('button.btn.sm#rmxBtnAnalyze', {
            type: 'button',
            disabled: state.busy,
            onclick: () => scanSong(),
          }, 'Scan Song'),
          h('button.btn.sm#rmxBtnReset', {
            type: 'button',
            disabled: state.busy,
            onclick: () => {
              state.prefs = defaultPrefs();
              state.notice = 'Reset all Remix Mode options to defaults.';
              state.noticeKind = '';
              render();
            },
          }, 'Reset'),
          h('button.btn.sm', {
            type: 'button',
            onclick: () => HX.setView && HX.setView('arrange'),
          }, 'Arrangement'),
          h('button.btn.sm', {
            type: 'button',
            onclick: () => HX.setView && HX.setView('session'),
          }, 'Session View'))),

      state.startNews
        ? h('div.rmx-news#rmxStartNews', { role: 'status' },
            h('span', null, state.startNews),
            h('button.btn.sm.ghost', {
              type: 'button',
              onclick: () => {
                state.startNews = '';
                if (HX.api && HX.api.inApp) HX.api.post('/api/chat/memory', { action: 'guide_told' }).catch(() => {});
                render();
              },
            }, 'Got it'))
        : null,

      renderGuideStrip(),

      renderVersionSwitcherCard(),

      // Two-column studio body
      h('div.rmx-grid', null,
        // Left column: all creative controls
        h('div.rmx-col', null,
          // Step 1: Recommended Song Cleanup & Track Prep Pass
          h('section.rmx-card#rmxCleanupCard', null,
            h('div.rmx-card-head', null,
              h('h3.rmx-card-title', null, 'Step 1 · Song Cleanup & Track Audit (Recommended)'),
              h('span.rmx-meta-pill' + (cleanupReady ? '.ok' : ''), null,
                cleanupReady ? 'Session Ready' : 'Cleanup Recommended')),
            h('p.rmx-card-sub', null,
              'Ensure tracks are clearly named & grouped and sections are mapped so the remixer knows every vocal, guitar, drum, bass, and synth role.'),
            h('div.rmx-cleanup-bar', null,
              h('div.rmx-cleanup-chips', null,
                h('span.rmx-meta-pill' + (genericNamedTracks.length === 0 ? '.ok' : ''), null,
                  genericNamedTracks.length === 0
                    ? (allSessionTracks.length + ' tracks cleanly named')
                    : (genericNamedTracks.length + ' generic track name' + (genericNamedTracks.length === 1 ? '' : 's'))),
                h('span.rmx-meta-pill' + ((sectionMarkers > 0 || state.analysis) ? '.ok' : ''), null,
                  sectionMarkers > 0
                    ? (sectionMarkers + ' section markers')
                    : (state.analysis ? 'Sections scanned' : 'Sections not scanned')),
                h('span.rmx-meta-pill' + (vocalTrackCount > 0 ? '.ok' : ''), null, vocalTrackCount + ' vocal/harmony tracks')),
              h('div.rmx-cleanup-acts', null,
                h('button.btn.sm.prim#rmxBtnCleanupPass', {
                  type: 'button',
                  disabled: state.busy,
                  onclick: async () => {
                    if (HX.trackOrganizer && typeof HX.trackOrganizer.autoColorAll === 'function') {
                      try { await HX.trackOrganizer.autoColorAll(); } catch (_) {}
                    }
                    if (genericNamedTracks.length > 0) state.trackOverridesOpen = true;
                    await scanSong();
                  },
                }, 'Auto-Color & Scan Song'),
                h('button.btn.sm#rmxBtnOpenOrganizer', {
                  type: 'button',
                  disabled: state.busy,
                  onclick: () => HX.trackOrganizer && HX.trackOrganizer.open && HX.trackOrganizer.open(),
                }, 'Track Organizer')))),

          // One clip, or a mix of tracks, played again in another style by the music model on this computer (js/ai_arranger.js)
          typeof HX.openAiArranger === 'function' ? h('section.rmx-card#rmxAiClipCard', null,
            h('div.rmx-card-head', null,
              h('h3.rmx-card-title', null, 'Remix a clip in another style'),
              h('span.rmx-meta-pill', null, 'New tracks only')),
            h('p.rmx-card-sub', null,
              'Describe a style and choose how close it stays to the original. The music model on this computer plays the selected clip, or a mix of your tracks, again. The original is not changed.'),
            h('div.rmx-cleanup-acts', null,
              h('button.btn.sm.prim#rmxBtnAiClip', {
                type: 'button',
                onclick: () => HX.openAiArranger('remix'),
              }, 'Remix a clip…'))) : null,

          // Two-Mode Iteration Switcher (Live Looping / Performance vs. Studio / Deep) + Speed & Quality Tier
          h('section.rmx-card#rmxSpeedCard', null,
            h('div.rmx-card-head', null,
              h('h3.rmx-card-title', null, 'Remix Workflow, Speed & Quality'),
              h('span.rmx-meta-pill.ok', null,
                state.prefs.remix_mode === 'live_performance'
                  ? 'Live · 64-Pad Push 3 + 8 Scenes'
                  : (SPEED_TIERS.find((t) => t.id === state.prefs.speed_mode) || SPEED_TIERS[1]).label)),
            h('div.rmx-seg#rmxIterationMode', { role: 'group', 'aria-label': 'Remix Mode Iteration' },
              h('button.rmx-seg-btn' + (state.prefs.remix_mode === 'live_performance' ? '.on' : ''), {
                type: 'button',
                'aria-pressed': state.prefs.remix_mode === 'live_performance' ? 'true' : 'false',
                'data-rmx-mode': 'live_performance',
                onclick: () => {
                  state.prefs.remix_mode = 'live_performance';
                  state.prefs.sampler_pad_count = 64;
                  applySpeedTierPreset('fast');
                  render();
                },
              }, 'Live Looping / Performance (Instant · 64-Pad Push 3)'),
              h('button.rmx-seg-btn' + (state.prefs.remix_mode !== 'live_performance' ? '.on' : ''), {
                type: 'button',
                'aria-pressed': state.prefs.remix_mode !== 'live_performance' ? 'true' : 'false',
                'data-rmx-mode': 'studio_deep',
                onclick: () => {
                  state.prefs.remix_mode = 'studio_deep';
                  if (state.prefs.sampler_pad_count === 64) state.prefs.sampler_pad_count = 16;
                  render();
                },
              }, 'Studio / Deep Arrangement (Timeline · Editable)')),
            state.prefs.remix_mode === 'live_performance'
              ? h('div.rmx-inline-actions#rmxLiveDeckLinks', { style: 'margin-top:8px;display:flex;flex-wrap:wrap;gap:6px;align-items:center;' },
                  h('span.rmx-hint', null, 'Seamless Push 3 Live Deck:'),
                  h('button.btn.sm', { type: 'button', onclick: () => HX.setView && HX.setView('session') }, 'Session Scenes (⌘2)'),
                  h('button.btn.sm', { type: 'button', onclick: () => HX.setView && HX.setView('looper') }, '32-Track Looper (⌘9)'),
                  h('button.btn.sm', { type: 'button', onclick: () => HX.setView && HX.setView('dj') }, 'DJ Mode (⌘6)'))
              : null,
            h('div.rmx-speed-grid#rmxSpeedMode', { role: 'group', 'aria-label': 'Remix Speed Mode' },
              ...SPEED_TIERS.map((tier) => {
                const isOn = state.prefs.speed_mode === tier.id;
                return h('button.rmx-speed-btn' + (isOn ? '.on' : ''), {
                  type: 'button',
                  'aria-pressed': isOn ? 'true' : 'false',
                  'data-speed': tier.id,
                  onclick: () => {
                    applySpeedTierPreset(tier.id);
                    render();
                  },
                },
                  h('span.rmx-speed-top', null,
                    h('span.rmx-speed-name', null, tier.label),
                    h('span.rmx-speed-eta', null, tier.eta)),
                  h('span.rmx-speed-desc', null, tier.desc));
              })),
            h('label.rmx-check#rmxE2eMasterRow', null,
              h('input#rmxE2eMixMaster', {
                type: 'checkbox',
                checked: !!state.prefs.end_to_end_mix_master,
                onchange: (e) => {
                  state.userToggledMixMaster = true;
                  state.prefs.end_to_end_mix_master = !!e.target.checked;
                  render();
                },
              }),
              h('span', null, 'Keep the loudest peaks of the new parts just below clipping. Your own tracks and the Master track are not changed.'))),

          // Source & Generation Policy (Sample-Only vs Hybrid vs Full Generative + Allowed Instruments)
          h('section.rmx-card#rmxPolicyCard', null,
            h('div.rmx-card-head', null,
              h('h3.rmx-card-title', null, 'Source & Instrument Generation Policy'),
              h('span.rmx-meta-pill', null,
                state.prefs.generation_policy === 'sample_only'
                  ? 'Samples & Overdubs Only'
                  : (allowedNewInstrumentIds().length + ' instrument types allowed'))),
            h('div.rmx-speed-grid#rmxGenPolicyGrid', { role: 'group', 'aria-label': 'Generation Policy' },
              ...GENERATION_POLICIES.map((pol) => {
                const isOn = state.prefs.generation_policy === pol.id;
                return h('button.rmx-speed-btn' + (isOn ? '.on' : ''), {
                  type: 'button',
                  'aria-pressed': isOn ? 'true' : 'false',
                  'data-policy': pol.id,
                  onclick: () => {
                    state.prefs.generation_policy = pol.id;
                    if (pol.id === 'sample_only') state.prefs.allow_generative_midi = false;
                    else if (pol.id === 'full_generative') state.prefs.allow_generative_midi = true;
                    render();
                  },
                },
                  h('span.rmx-speed-top', null, h('span.rmx-speed-name', null, pol.label)),
                  h('span.rmx-speed-desc', null, pol.desc));
              })),
            h('label.rmx-check', null,
              h('input#rmxPreserveEditable', {
                type: 'checkbox',
                checked: !!state.prefs.preserve_editable_tracks,
                onchange: (e) => { state.prefs.preserve_editable_tracks = !!e.target.checked; render(); },
              }),
              h('span', null, 'Keep original vocal, harmony & band tracks individually editable (non-destructive copy, zero shared-bus bleed)')),
            h('label.rmx-check', null,
              h('input#rmxBuildExisting', {
                type: 'checkbox',
                checked: !!state.prefs.build_on_existing_tracks,
                onchange: (e) => { state.prefs.build_on_existing_tracks = !!e.target.checked; render(); },
              }),
              h('span', null, 'Build horizontally on existing tracks & group lean Remix FX (never duplicate all 20+ song tracks)')),
            h('label.rmx-check', null,
              h('input#rmxStagedIntroOutro', {
                type: 'checkbox',
                checked: !!state.prefs.staged_intro_outro,
                onchange: (e) => { state.prefs.staged_intro_outro = !!e.target.checked; render(); },
              }),
              h('span', null, 'Staged gradual intros & outros (layer instruments in and out bar by bar)')),
            h('label.rmx-check', null,
              h('input#rmxHonorFades', {
                type: 'checkbox',
                checked: state.prefs.honor_intro_outro_fades !== false,
                onchange: (e) => { state.prefs.honor_intro_outro_fades = !!e.target.checked; render(); },
              }),
              h('span', null, 'Honor Original Intro & Outro Fades')),
            h('label.rmx-check', null,
              h('input#rmxOrganicOnly', {
                type: 'checkbox',
                checked: !!state.prefs.organic_only,
                onchange: (e) => { state.prefs.organic_only = !!e.target.checked; render(); },
              }),
              h('span', null, 'Organic Recordings Only (reverse swells, 64-pad micro-samples & harmonies — no synthetic instruments)')),
            h('label.rmx-check', null,
              h('input#rmxSparseMicro', {
                type: 'checkbox',
                checked: !!state.prefs.sparse_micro_samples,
                onchange: (e) => { state.prefs.sparse_micro_samples = !!e.target.checked; render(); },
              }),
              h('span', null, 'Sparse, tucked evolving micro-samples (-5 dB behind vocals, 1–2 hits every 2–4 bars)')),
            h('label.rmx-check', null,
              h('input#rmxHumanizedAlign', {
                type: 'checkbox',
                checked: !!state.prefs.humanized_pitch_timing,
                onchange: (e) => { state.prefs.humanized_pitch_timing = !!e.target.checked; render(); },
              }),
              h('span', null, 'Subtle humanized vocal & instrument pitch/timing alignment (preserves natural human feel)')),
            h('div.rmx-field', null,
              h('span.rmx-label', null, 'New Companion Instrument Balance'),
              h('div.rmx-seg#rmxCompanionBalance', { role: 'group', 'aria-label': 'Companion Balance' },
                ...[
                  { id: 'tucked', label: 'Tucked Under Original' },
                  { id: 'balanced', label: 'Balanced Blend' },
                  { id: 'replace', label: 'Replace Original' },
                ].map((opt) =>
                  h('button.rmx-seg-btn' + (state.prefs.companion_balance === opt.id ? '.on' : ''), {
                    type: 'button',
                    'aria-pressed': state.prefs.companion_balance === opt.id ? 'true' : 'false',
                    'data-balance': opt.id,
                    onclick: () => { state.prefs.companion_balance = opt.id; render(); },
                  }, opt.label)))),
            state.prefs.generation_policy !== 'sample_only'
              ? h('div.rmx-policy-sub', null,
                  h('label.rmx-check', null,
                    h('input#rmxAllowGenMidi', {
                      type: 'checkbox',
                      checked: !!state.prefs.allow_generative_midi,
                      onchange: (e) => { state.prefs.allow_generative_midi = !!e.target.checked; render(); },
                    }),
                    h('span', null, 'Also add the new bass and pads as notes with an instrument: a second, muted track beside the audio one, ready to edit')),
                  h('span.rmx-label', null, 'Allowed New Instrument Types to Add:'),
                  h('div.rmx-genre-chips#rmxAllowedInstGrid', null,
                    ...ALLOWED_NEW_INSTRUMENTS.map((inst) => {
                      const on = !!(state.prefs.allowed_new_instruments && state.prefs.allowed_new_instruments[inst.id]);
                      return h('button.rmx-chip' + (on ? '.on' : ''), {
                        type: 'button',
                        'aria-pressed': on ? 'true' : 'false',
                        'data-allow-inst': inst.id,
                        onclick: () => {
                          state.prefs.allowed_new_instruments[inst.id] = !on;
                          if (inst.id === 'sample_pads') state.prefs.generate_sample_pads = !on;
                          render();
                        },
                      }, (on ? '✓ ' : '+ ') + inst.label);
                    })))
              : null),

          // 1. Genre, Style & Optional Reference Track
          h('section.rmx-card#rmxGenreCard', null,
            h('div.rmx-card-head', null,
              h('h3.rmx-card-title', null, '1. Target Genre, Style & Reference Track'),
              h('span.rmx-meta-pill', null, (genreObj && genreObj.label) || state.prefs.genre)),
            h('div.rmx-genre-chips', null,
              ...FEATURED_GENRES.filter((fg) => state.genres[fg.id]).map((fg) =>
                h('button.rmx-chip' + (state.prefs.genre === fg.id ? '.on' : ''), {
                  type: 'button',
                  'aria-pressed': state.prefs.genre === fg.id ? 'true' : 'false',
                  'data-genre': fg.id,
                  onclick: () => {
                    enterGenre(fg.id);
                    render();
                  },
                }, fg.label))),
            h('div.rmx-row-2', null,
              h('label.rmx-field', null,
                h('span.rmx-label', null, 'All Genres'),
                h('select.rmx-select#rmxGenre', {
                  onchange: (e) => {
                    enterGenre(e.target.value);
                    render();
                  },
                },
                  ...Object.values(state.genres).map((g) =>
                    h('option', { value: g.id, selected: g.id === state.prefs.genre }, g.label || g.id)))),
              h('label.rmx-field', null,
                h('span.rmx-label', null, 'Sub-Style'),
                h('select.rmx-select#rmxSubstyle', {
                  onchange: (e) => {
                    state.prefs.substyle = e.target.value;
                    render();
                  },
                },
                  ...Object.values(substyles).map((sub) =>
                    h('option', { value: sub.id, selected: sub.id === state.prefs.substyle }, sub.label || sub.id))))),
            state.prefs.genre === 'dubstep'
              ? (() => {
                  const cats = dubstepCategoriesList();
                  const viewCat = state.prefs.dubstep_style_category === 'full_drop' ? 'full_drop' : 'bass_only';
                  const activeCatObj = cats.find((c) => c.id === viewCat) || cats[0];
                  const shownStyles = dubstepStylesList().filter((s) => s.category === viewCat);
                  const chosen = findDubstepStyle(state.prefs.dubstep_style);
                  return h('div.rmx-dub-box#rmxDubstepStyleBox', null,
                    h('div.rmx-dub-head', null,
                      h('span.rmx-label', null, 'Dubstep Synth Styles (HypnoBass & Built-In Drums)'),
                      h('span.rmx-meta-pill.rmx-dub-pill' + (chosen ? '.ok' : ''), null,
                        chosen
                          ? (chosen.category === 'full_drop'
                            ? (chosen.label + ' · Whole new drop (opt-in)')
                            : (chosen.label + ' · Bass only, keep my drums'))
                          : 'Choose a style below')),
                    h('div.rmx-dub-tabs#rmxDubstepCatTabs', { role: 'group', 'aria-label': 'Dubstep style scope' },
                      ...cats.map((cat) => {
                        const isCatOn = viewCat === cat.id;
                        return h('button.rmx-dub-tab' + (isCatOn ? '.on' : ''), {
                          type: 'button',
                          'aria-pressed': isCatOn ? 'true' : 'false',
                          'data-dubstep-cat': cat.id,
                          onclick: () => {
                            state.prefs.dubstep_style_category = cat.id;
                            // Switching back to bass_only resets any full_drop choice to the default bass_only style;
                            // viewing full_drop never auto-opts into a whole new drop until the user clicks one.
                            if (cat.id === 'bass_only' && chosen && chosen.category === 'full_drop') {
                              selectDubstepStyle((state.dubstepCatalog && state.dubstepCatalog.default_style) || 'hypnobass_yoi_growl');
                            }
                            render();
                          },
                        }, cat.label);
                      })),
                    h('p.rmx-card-sub.rmx-dub-summary', null,
                      (activeCatObj && activeCatObj.summary) || '',
                      viewCat === 'full_drop' && (!chosen || chosen.category !== 'full_drop')
                        ? ' Click a drop style below to opt in.'
                        : ''),
                    h('div.rmx-dub-grid#rmxDubstepStyleGrid', { role: 'group', 'aria-label': (activeCatObj && activeCatObj.label) || 'Dubstep styles' },
                      ...shownStyles.map((st) => {
                        const isOn = chosen && chosen.key === st.key;
                        const srcLine = st.has_riser
                          ? ('HypnoBass · ' + st.hypnobass_preset + ' + Built-In Drums · 4-bar riser · 1.5-beat pause')
                          : ('HypnoBass · ' + st.hypnobass_preset + ' · Your drums stay untouched');
                        return h('button.rmx-dub-btn' + (isOn ? '.on' : ''), {
                          type: 'button',
                          'aria-pressed': isOn ? 'true' : 'false',
                          'data-dubstep-style': st.key,
                          'data-dubstep-cat': st.category,
                          onclick: () => {
                            selectDubstepStyle(st.key);
                            render();
                          },
                        },
                          h('span.rmx-dub-name', null,
                            h('span.rmx-tech-dot', null),
                            st.label),
                          h('span.rmx-dub-src', null, srcLine),
                          h('span.rmx-dub-desc', null, st.description));
                      })));
                })()
              : null,
            h('div.rmx-ref-box', null,
              h('span.rmx-label', null, 'Custom Vibe / Style Direction (Optional)'),
              h('input.rmx-input#rmxCustomPrompt', {
                type: 'text',
                value: state.prefs.custom_prompt || '',
                placeholder: 'e.g. warm indie-folk harmonies with tape reverb, dusty late-night boom-bap, euphoric club drop…',
                oninput: (e) => { state.prefs.custom_prompt = e.target.value; },
              })),
            h('div.rmx-ref-box', null,
              h('span.rmx-label', null,
                h('span', null, 'Reference Track (Optional — steer the remix toward another song\'s sound)'),
                state.lastRemix && state.lastRemix.reference_profile && state.lastRemix.reference_profile.ok
                  ? h('span.rmx-label-val', null, state.lastRemix.reference_profile.summary)
                  : null),
              h('div.rmx-ref-row', null,
                h('input.rmx-input#rmxReferenceTrack', {
                  type: 'text',
                  value: state.prefs.reference_track_path || '',
                  placeholder: 'Path to a reference WAV / MP3 / AIFF (or click Use Ref Deck)',
                  oninput: (e) => { state.prefs.reference_track_path = e.target.value; },
                }),
                typeof HX.pickPath === 'function'
                  ? h('button.btn.sm#rmxBrowseRef', {
                      type: 'button',
                      onclick: async () => {
                        try {
                          const chosen = await HX.pickPath('file');
                          if (chosen) {
                            state.prefs.reference_track_path = String(chosen);
                            render();
                          }
                        } catch (_) {}
                      },
                    }, 'Browse…')
                  : null,
                h('button.btn.sm#rmxUseRefDeck', {
                  type: 'button',
                  onclick: () => pullActiveRefDeckTrack(),
                }, 'Use Ref Deck'),
                state.prefs.reference_track_path
                  ? h('button.btn.sm#rmxClearRef', {
                      type: 'button',
                      onclick: () => { state.prefs.reference_track_path = ''; render(); },
                    }, 'Clear')
                  : null))),

          // 2. Effects & Sampling Techniques
          h('section.rmx-card#rmxTechniquesCard', null,
            h('div.rmx-card-head', null,
              h('h3.rmx-card-title', null, '2. Effects & Sampling Techniques'),
              h('span.rmx-meta-pill', null, activeTechniqueIds().length + ' active')),
            h('p.rmx-card-sub', null, 'Choose which sampling flips, reverse swells, beat-shifted overdubs, and remix effects to apply.'),
            h('div.rmx-tech-grid#rmxTechniquesGrid', null,
              ...state.techniquesCatalog.map((tech) => {
                const isOn = !!state.prefs.techniques[tech.id];
                return h('button.rmx-tech-btn' + (isOn ? '.on' : ''), {
                  type: 'button',
                  'aria-pressed': isOn ? 'true' : 'false',
                  'data-tech': tech.id,
                  onclick: () => {
                    state.prefs.techniques[tech.id] = !state.prefs.techniques[tech.id];
                    render();
                  },
                },
                  h('span.rmx-tech-name', null,
                    h('span.rmx-tech-dot', null),
                    tech.label),
                  h('span.rmx-tech-desc', null, tech.desc || ''));
              }))),

          // 2b. Selective Structure-Aware DJ & Transition FX (occasional, never constant-on)
          h('section.rmx-card#rmxSelectiveFxCard', null,
            h('div.rmx-card-head', null,
              h('h3.rmx-card-title', null, 'DJ & Transition FX (Selective · Structure-Aware)'),
              h('span.rmx-meta-pill' + (activeSelectiveFxIds().length > 0 ? '.ok' : ''), null,
                activeSelectiveFxIds().length + ' selected')),
            h('p.rmx-card-sub', null,
              'Applied occasionally at build-ups, breakdowns & turnarounds (never constantly on) with hard dry cuts on drops.'),
            h('div.rmx-tech-grid#rmxSelectiveFxGrid', null,
              ...SELECTIVE_DJ_FX_CATALOG.map((fx) => {
                const isOn = !!(state.prefs.selective_fx && state.prefs.selective_fx[fx.id]);
                return h('button.rmx-tech-btn' + (isOn ? '.on' : ''), {
                  type: 'button',
                  'aria-pressed': isOn ? 'true' : 'false',
                  'data-sel-fx': fx.id,
                  onclick: () => {
                    if (!state.prefs.selective_fx) state.prefs.selective_fx = {};
                    state.prefs.selective_fx[fx.id] = !isOn;
                    render();
                  },
                },
                  h('span.rmx-tech-name', null,
                    h('span.rmx-tech-dot', null),
                    fx.label),
                  h('span.rmx-tech-desc', null, fx.desc));
              })),
            h('div.rmx-row-2', null,
              h('div.rmx-field', null,
                h('span.rmx-label', null, 'Where Selective FX Apply'),
                h('div.rmx-seg#rmxFxScope', { role: 'group', 'aria-label': 'Selective FX Target Scope' },
                  ...FX_TARGET_SCOPES.map((sc) =>
                    h('button.rmx-seg-btn' + (state.prefs.fx_target_scope === sc.id ? '.on' : ''), {
                      type: 'button',
                      'aria-pressed': state.prefs.fx_target_scope === sc.id ? 'true' : 'false',
                      'data-fx-scope': sc.id,
                      onclick: () => { state.prefs.fx_target_scope = sc.id; render(); },
                    }, sc.label)))),
              h('div.rmx-field', null,
                h('span.rmx-label', null, 'How Often FX Fire'),
                h('div.rmx-seg#rmxFxSparsity', { role: 'group', 'aria-label': 'Selective FX Sparsity' },
                  ...FX_SPARSITY_MODES.map((sp) =>
                    h('button.rmx-seg-btn' + (state.prefs.fx_sparsity === sp.id ? '.on' : ''), {
                      type: 'button',
                      'aria-pressed': state.prefs.fx_sparsity === sp.id ? 'true' : 'false',
                      'data-fx-sparsity': sp.id,
                      onclick: () => { state.prefs.fx_sparsity = sp.id; render(); },
                    }, sp.label))))),
            state.lastRemix && Array.isArray(state.lastRemix.selective_fx_plan) && state.lastRemix.selective_fx_plan.length > 0
              ? h('div.rmx-fx-cue-strip', null,
                  ...state.lastRemix.selective_fx_plan.slice(0, 6).map((ev) =>
                    h('span.rmx-meta-pill', { title: ev.section_name + ' (' + ev.target_scope + ')' },
                      'Bar ' + ev.start_bar + (ev.end_bar > ev.start_bar ? ('–' + ev.end_bar) : '') + ' · ' + ev.label)))
              : null),

          // 3. Instruments & Tracks to Touch or Leave Untouched
          h('section.rmx-card#rmxInstrumentsCard', null,
            h('div.rmx-card-head', null,
              h('h3.rmx-card-title', null, '3. Instruments & Tracks to Touch')),
            h('label.rmx-harmony-guard', null,
              h('input#rmxKeepVocalHarmonies', {
                type: 'checkbox',
                checked: !!state.prefs.keep_vocal_harmonies,
                onchange: (e) => {
                  state.prefs.keep_vocal_harmonies = !!e.target.checked;
                  render();
                },
              }),
              h('span', null, 'Always include ALL vocal harmonies together with lead vocals (never isolate just one voice)')),
            h('label.rmx-check', null,
              h('input#rmxMatchLevelsFx', {
                type: 'checkbox',
                checked: !!state.prefs.match_original_levels_fx,
                onchange: (e) => {
                  state.prefs.match_original_levels_fx = !!e.target.checked;
                  state.prefs.techniques.match_reverb_fx = !!e.target.checked;
                  render();
                },
              }),
              h('span', null, 'Match original song vocal levels & lush hall reverb (only layer & weave more on top)')),
            h('div.rmx-inst-list#rmxInstrumentMatrix', null,
              ...INSTRUMENT_ROLES.map((role) => {
                const cur = state.prefs.instrument_actions[role.id] || 'keep';
                return h('div.rmx-inst-row', { 'data-role': role.id },
                  h('div.rmx-inst-info', null,
                    h('span.rmx-inst-name', null, role.label),
                    h('span.rmx-inst-note', null, role.note)),
                  h('div.rmx-seg.rmx-seg-6', { role: 'group', 'aria-label': role.label },
                    ...INSTRUMENT_ACTION_OPTIONS.map((opt) =>
                      h('button.rmx-seg-btn' + (cur === opt.id ? '.on' : ''), {
                        type: 'button',
                        'aria-pressed': cur === opt.id ? 'true' : 'false',
                        'data-role': role.id,
                        'data-action': opt.id,
                        onclick: () => {
                          state.prefs.instrument_actions[role.id] = opt.id;
                          render();
                        },
                      }, opt.label))));
              })),
            allSessionTracks.length > 0
              ? h('details.rmx-track-locks#rmxTrackOverrides', {
                  open: !!state.trackOverridesOpen,
                  ontoggle: (e) => { state.trackOverridesOpen = !!e.target.open; },
                },
                  h('summary', null,
                    'Per-track overrides & inline rename ('
                    + allSessionTracks.length + ' tracks · '
                    + Object.keys(state.prefs.track_overrides || {}).length + ' overridden · '
                    + state.prefs.untouched_track_ids.length + ' locked)'),
                  h('div.rmx-track-table', null,
                    ...allSessionTracks.map((tr) => {
                      const tid = String(tr.id);
                      const tName = String(tr.name || ('Track ' + tid));
                      const roleLbl = detectTrackRoleLabel(tName);
                      const isLocked = state.prefs.untouched_track_ids.includes(tid);
                      const curOv = (state.prefs.track_overrides && state.prefs.track_overrides[tid]) || (isLocked ? 'lock' : '');
                      const isGeneric = GENERIC_TRACK_RX.test(tName.trim());
                      return h('div.rmx-track-row' + (curOv ? '.overridden' : ''), { 'data-track-id': tid },
                        h('div.rmx-track-meta', null,
                          h('span.rmx-track-name' + (isGeneric ? '.generic' : ''), null, tName),
                          h('span.rmx-role-badge', null, roleLbl)),
                        h('div.rmx-track-ctrls', null,
                          h('button.btn.xs', {
                            type: 'button',
                            title: 'Rename track (undoable)',
                            onclick: () => renameSessionTrackInline(tr),
                          }, 'Rename'),
                          h('select.rmx-track-sel', {
                            'aria-label': 'Remix action for ' + tName,
                            onchange: (e) => {
                              const val = String(e.target.value || '');
                              if (!state.prefs.track_overrides) state.prefs.track_overrides = {};
                              if (!val) {
                                delete state.prefs.track_overrides[tid];
                                state.prefs.untouched_track_ids = state.prefs.untouched_track_ids.filter((x) => x !== tid);
                              } else {
                                state.prefs.track_overrides[tid] = val;
                                if (val === 'lock') {
                                  if (!state.prefs.untouched_track_ids.includes(tid)) {
                                    state.prefs.untouched_track_ids = state.prefs.untouched_track_ids.concat([tid]);
                                  }
                                } else {
                                  state.prefs.untouched_track_ids = state.prefs.untouched_track_ids.filter((x) => x !== tid);
                                }
                              }
                              state.trackOverridesOpen = true;
                              render();
                            },
                          },
                            ...TRACK_OVERRIDE_OPTIONS.map((opt) =>
                              h('option', { value: opt.id, selected: curOv === opt.id }, opt.label)))));
                    })))
              : null),

          // 4. Groove, Structure, Length, Variation & Dynamics
          h('section.rmx-card#rmxStructureCard', null,
            h('div.rmx-card-head', null,
              h('h3.rmx-card-title', null, '4. Groove, Structure, Length & Variation')),
            h('div.rmx-row-2', null,
              h('div.rmx-field', null,
                h('span.rmx-label', null, 'Beat & Groove'),
                h('div.rmx-seg#rmxGrooveMode', { role: 'group', 'aria-label': 'Beat and Groove' },
                  h('button.rmx-seg-btn' + (state.prefs.drum_groove_mode === 'match_user_drums' ? '.on' : ''), {
                    type: 'button',
                    'data-groove': 'match_user_drums',
                    onclick: () => { state.prefs.drum_groove_mode = 'match_user_drums'; render(); },
                  }, 'Honor My Groove'),
                  h('button.rmx-seg-btn' + (state.prefs.drum_groove_mode === 'ai_sets_groove' ? '.on' : ''), {
                    type: 'button',
                    'data-groove': 'ai_sets_groove',
                    onclick: () => { state.prefs.drum_groove_mode = 'ai_sets_groove'; render(); },
                  }, 'Snap to AI Grid'))),
              h('div.rmx-field', null,
                h('span.rmx-label', null, 'Song Length'),
                h('div.rmx-seg#rmxLengthMode', { role: 'group', 'aria-label': 'Song Length' },
                  ...[
                    { id: 'shorter', label: 'Shorter' },
                    { id: 'same', label: 'Same Length' },
                    { id: 'longer', label: 'Longer' },
                  ].map((opt) =>
                    h('button.rmx-seg-btn' + (state.prefs.length_mode === opt.id ? '.on' : ''), {
                      type: 'button',
                      'data-length': opt.id,
                      onclick: () => { state.prefs.length_mode = opt.id; render(); },
                    }, opt.label))))),
            h('div.rmx-row-2', null,
              h('div.rmx-field', null,
                h('span.rmx-label', null, 'Song Structure'),
                h('div.rmx-seg#rmxStructureMode', { role: 'group', 'aria-label': 'Song Structure' },
                  ...[
                    { id: 'keep_structure', label: 'Keep Structure (Play-Along)' },
                    { id: 'rearrange_structure', label: 'Re-Arrange' },
                    { id: 'club_extended', label: 'DJ / Club' },
                  ].map((opt) =>
                    h('button.rmx-seg-btn' + (state.prefs.structure_mode === opt.id ? '.on' : ''), {
                      type: 'button',
                      'data-structure': opt.id,
                      onclick: () => { state.prefs.structure_mode = opt.id; render(); },
                    }, opt.label)))),
              h('div.rmx-field', null,
                h('span.rmx-label', null, 'Sample Phrase Loop Length'),
                h('div.rmx-seg#rmxLoopLength', { role: 'group', 'aria-label': 'Sample Loop Length' },
                  ...LOOP_LENGTH_OPTIONS.map((opt) =>
                    h('button.rmx-seg-btn' + (Number(state.prefs.loop_length_bars) === opt.id ? '.on' : ''), {
                      type: 'button',
                      'data-loop-bars': String(opt.id),
                      onclick: () => { state.prefs.loop_length_bars = opt.id; render(); },
                    }, opt.label))))),
            h('label.rmx-field', null,
              h('span.rmx-label', null,
                h('span', null, 'Variation vs. Repetition'),
                h('span.rmx-label-val#rmxVariationReadout', null,
                  state.prefs.variation_amount + '% · ' + variationLabel(state.prefs.variation_amount))),
              h('input.rmx-slider#rmxVariation', {
                type: 'range',
                min: '0',
                max: '100',
                step: '5',
                value: String(state.prefs.variation_amount),
                oninput: (e) => {
                  state.prefs.variation_amount = Number(e.target.value) || 0;
                  const out = state.host && state.host.querySelector('#rmxVariationReadout');
                  if (out) out.textContent = state.prefs.variation_amount + '% · ' + variationLabel(state.prefs.variation_amount);
                },
              })),
            h('div.rmx-row-2', null,
              h('label.rmx-field', null,
                h('span.rmx-label', null, 'Breakdown Style'),
                h('select.rmx-select#rmxBreakdownStyle', {
                  onchange: (e) => {
                    state.prefs.breakdown_style = e.target.value || 'auto_vary';
                    render();
                  },
                },
                  ...BREAKDOWN_STYLES.map((bs) =>
                    h('option', { value: bs.id, selected: bs.id === (state.prefs.breakdown_style || 'auto_vary') }, bs.label)))),
              h('label.rmx-field', null,
                h('span.rmx-label', null,
                  h('span', null, 'Remix Layer Blend'),
                  h('span.rmx-label-val#rmxBlendReadout', null, blendLabel(state.prefs.remix_blend_pct))),
                h('input.rmx-slider#rmxBlendPct', {
                  type: 'range',
                  min: '0',
                  max: '150',
                  step: '5',
                  value: String(state.prefs.remix_blend_pct != null ? state.prefs.remix_blend_pct : 100),
                  oninput: (e) => {
                    state.prefs.remix_blend_pct = Number(e.target.value);
                    const out = state.host && state.host.querySelector('#rmxBlendReadout');
                    if (out) out.textContent = blendLabel(state.prefs.remix_blend_pct);
                  },
                }))),
            h('div.rmx-check-row', null,
              h('label.rmx-check', null,
                h('input#rmxAddDrums', {
                  type: 'checkbox',
                  checked: !!state.prefs.add_new_drums,
                  onchange: (e) => { state.prefs.add_new_drums = !!e.target.checked; render(); },
                }),
                h('span', null, 'Add New Drum Loops')),
              h('label.rmx-check', null,
                h('input#rmxAddBuildups', {
                  type: 'checkbox',
                  checked: !!state.prefs.add_buildups,
                  onchange: (e) => { state.prefs.add_buildups = !!e.target.checked; render(); },
                }),
                h('span', null, 'Add Buildups & Risers')),
              h('label.rmx-check', null,
                h('input#rmxAddBreakdowns', {
                  type: 'checkbox',
                  checked: !!state.prefs.add_breakdowns,
                  onchange: (e) => { state.prefs.add_breakdowns = !!e.target.checked; render(); },
                }),
                h('span', null, 'Add Breakdowns & Drop-Outs'))))),

        // Right column: Placement, Generate CTA, Blueprint & History Stack
        h('div.rmx-col', null,
          h('section.rmx-card.accent#rmxActionCard', null,
            h('div.rmx-card-head', null,
              h('h3.rmx-card-title', null, 'Placement & Export to Timeline'),
              h('span.rmx-meta-pill.ok', null, 'Remix #' + state.nextVersion)),
            h('div.rmx-field', null,
              h('span.rmx-label', null, 'Where to place this remix'),
              h('div.rmx-seg#rmxPlacementMode', { role: 'group', 'aria-label': 'Placement Mode' },
                h('button.rmx-seg-btn' + (state.prefs.placement_mode === 'append_after' ? '.on' : ''), {
                  type: 'button',
                  'data-placement': 'append_after',
                  onclick: () => { state.prefs.placement_mode = 'append_after'; render(); },
                }, 'Next to Song (Bar ' + nextStartBar + ')'),
                h('button.rmx-seg-btn' + (state.prefs.placement_mode === 'overlay_existing' ? '.on' : ''), {
                  type: 'button',
                  'data-placement': 'overlay_existing',
                  onclick: () => { state.prefs.placement_mode = 'overlay_existing'; render(); },
                }, 'Layer at Bar 1'))),
            h('label.rmx-check', null,
              h('input#rmxAddScenes', {
                type: 'checkbox',
                checked: !!state.prefs.add_to_session_scenes,
                onchange: (e) => { state.prefs.add_to_session_scenes = !!e.target.checked; render(); },
              }),
              h('span', null, 'Also add sections to Session View as playable Scenes')),
            h('label.rmx-check', null,
              h('input#rmxGeneratePads', {
                type: 'checkbox',
                checked: chopsPlay || !!state.prefs.generate_sample_pads,
                disabled: chopsPlay,
                onchange: (e) => {
                  const checked = !!e.target.checked;
                  state.prefs.generate_sample_pads = checked;
                  if (state.prefs.allowed_new_instruments) {
                    state.prefs.allowed_new_instruments.sample_pads = checked;
                  }
                  render();
                },
              }),
              h('span', null, chopsPlay
                ? 'The chops come as a sampler track with ' + padCount + ' pads (Push 3 or any pad controller)'
                : 'Also make a kit of ' + padCount + ' pads from the remix (Push 3 or any pad controller)')),
            h('button.rmx-primary-btn#rmxBtnGenerate', {
              type: 'button',
              disabled: state.busy,
              onclick: () => generateAndAddRemix(),
            }, state.busy ? (state.busyText || 'Generating…') : ('✦ Generate & Add Remix #' + state.nextVersion)),
            h('div.rmx-action-row', null,
              h('button.btn.sm#rmxBtnPreview', {
                type: 'button',
                disabled: state.busy,
                onclick: () => previewPlanOnly(),
              }, 'Preview Section Plan'),
              h('button.btn.sm', {
                type: 'button',
                onclick: () => HX.setView && HX.setView('arrange'),
              }, 'View in Arrangement')),
            state.notice
              ? h('div.rmx-status#rmxStatusBanner' + (state.noticeKind ? '.' + state.noticeKind : ''), null, state.notice)
              : null),

          renderTimelineCard(),
          renderHistoryCard())));

    const keepFocus = focusPathIn(state.host);
    state.host.replaceChildren(shell);
    restoreFocusIn(state.host, keepFocus);
  }

  /* Every option change redraws the whole view, which used to drop keyboard focus onto the page: after ticking a
     box with Space the next Tab started again from the top. The focused control is found again by its id, or by
     its place in the tree when it has none, and focus goes back to it without scrolling. */
  function focusPathIn(host) {
    const ae = typeof document !== 'undefined' ? document.activeElement : null;
    if (!host || !ae || ae === host || typeof host.contains !== 'function' || !host.contains(ae)) return null;
    const path = [];
    for (let n = ae; n && n !== host; n = n.parentNode) {
      const p = n.parentNode;
      if (!p || !p.children) return null;
      path.unshift(Array.prototype.indexOf.call(p.children, n));
    }
    const rec = { id: ae.id || '', tag: ae.tagName, type: ae.type || '', path };
    try {
      if (typeof ae.selectionStart === 'number') { rec.selStart = ae.selectionStart; rec.selEnd = ae.selectionEnd; }
    } catch (_) {}
    return rec;
  }

  function restoreFocusIn(host, rec) {
    if (!host || !rec) return;
    let el = rec.id && typeof host.querySelector === 'function'
      ? host.querySelector('#' + (typeof CSS !== 'undefined' && CSS.escape ? CSS.escape(rec.id) : rec.id))
      : null;
    if (!el) {
      el = host;
      for (let i = 0; i < rec.path.length && el; i++) el = el.children ? el.children[rec.path[i]] : null;
      if (el && (el === host || el.tagName !== rec.tag || (el.type || '') !== rec.type)) el = null;
    }
    if (!el || el.disabled || typeof el.focus !== 'function') return;
    try { el.focus({ preventScroll: true }); } catch (_) { try { el.focus(); } catch (__) {} }
    try {
      if (typeof rec.selStart === 'number' && typeof el.setSelectionRange === 'function') el.setSelectionRange(rec.selStart, rec.selEnd);
    } catch (_) {}
  }

  function mount(host) {
    if (!host) return;
    state.host = host;
    state.mounted = true;
    host.dataset.remixMounted = 'custom';
    bindFaderTracker();
    if (!state.songListenerBound && typeof HX.on === 'function') {
      state.songListenerBound = true;
      HX.on('session', () => {
        const was = state.songPath;
        forgetOtherSong();
        if (was !== state.songPath && state.mounted) render();
        if (state.mounted && !state.snapshotVersions) loadRemixVersionsAndClipboard();     /* the server had no answer while the song was opening */
      });
    }
    forgetOtherSong();
    render();
    loadStatus();
    loadRemixVersionsAndClipboard();
  }

  function unmount() {
    state.mounted = false;
  }

  HX.remixMode = {
    mount,
    unmount,
    render,
    state,
    generateAndAddRemix,
    answerGuideQuestion,
    scanSong,
    previewPlanOnly,
    applyLiveEngineStemsAndScenes,
    earlierRemixes,
    computeNextAppendStartBar,
    defaultPrefs,
    beatsPerBar,
    sessionBarToBeat,
    sessionBeatToBBT,
    remixEndBar,
    jumpToBarInArrange,
    toggleRemixAB,
    appendMockArrangementAndScenes,
    loadRemixVersionsAndClipboard,
    switchToRemixSnapshot,
    createLeanRemixSnapshot,
    copySelectedTrackToCrossClipboard,
    pasteFromCrossClipboard,
  };
})();
