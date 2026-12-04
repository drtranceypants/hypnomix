/* HypnoMix Studio — Dubstep Mode (HypnoMix Dubstep live performance & sound-design rack)
 * Dedicated dubstep effects chain inspired by The Hypnotizer, DJ Mode, and AI Remixer:
 *   LR4 Mono Sub Split -> Apply-To Target -> Pre-Grit -> 24 dB/oct Rhythmic Wobble Filter
 *   (the rhythm comes from the plug-in's Pattern, so this panel only sets which pattern plays)
 *   -> Dual Talking Formant Growl -> Metallic Comb + Allpass Disperser -> 3-Band OTT Squash
 *   -> Half-Time Sidechain Pump -> Dubstep Chop -> Stereo Dub Throw Delay -> Pre-Drop Cavern Reverb
 *   -> Hyper Width -> Soft Ceiling.
 */
(function () {
  'use strict';
  const HX = window.HX = window.HX || {};

  const PLUGIN_NAME = 'HypnoMix Dubstep';
  const WOBBLE_DIVS = ['1/1', '1/2', '1/4', '1/8', '1/8T', '1/16', '1/16T', '1/32'];
  const CHOP_DIVS = ['1/8', '1/8T', '1/16', '1/32'];
  const DELAY_DIVS = ['1/8', '3/16', '1/4', '1/8T'];
  const PUMP_RATES = ['1/2', '1/4', '1/8'];
  const PUMP_LABELS = ['Half-Time 1/2', '4-on-Floor 1/4', 'Double-Time 1/8'];
  // Pattern names, in the same order as the Lua plug-in (port 31 value = index).
  const PATTERN_NAMES = ['Steady', 'Call & Response', 'Drawn Sweeps', 'Half-Time Wob', 'Rate Climber', 'Riddim Quarters',
    'Riddim 3-3-2', 'Riddim Triplet Swing', 'Tearout Stutter', 'Machine Gun', 'Yoi Bounce', 'Talking', 'Dungeon 140',
    'Growl / Screech', 'Melodic Swell', 'Bass Cannon', 'Neuro Stabs', 'Roller', 'Drop Fill', 'Wow Chords'];
  const APPLY_TARGETS = [
    { id: 'full',       label: 'Full Track',   idx: 0 },
    { id: 'bass_sides', label: 'Bass + Sides', idx: 1 },
    { id: 'bass_only',  label: 'Bass Only',    idx: 2 },
  ];
  const WOBBLE_SHAPES = [
    { id: 'sine',     label: 'Sine',           idx: 0 },
    { id: 'saw_down', label: 'Saw-Down (Wub)', idx: 1 },
    { id: 'ramp_up',  label: 'Ramp-Up (Yuh)',  idx: 2 },
    { id: 'square',   label: 'Square',         idx: 3 },
  ];
  const GRIT_MODES = [
    { id: 'tube',     label: 'Tube Growl', idx: 0 },
    { id: 'wavefold', label: 'Wavefold',   idx: 1 },
    { id: 'hard',     label: 'Hard Clip',  idx: 2 },
    { id: 'bitcrush', label: 'Bitcrush',   idx: 3 },
  ];
  const WAVES = ['reese', 'square', 'fm', 'sine'];
  const WAVE_LABELS = ['Reese Saws', 'Square', 'FM Growl', 'Sine'];
  const FILTERS = ['lp', 'bp', 'notch'];
  const FILTER_LABELS = ['Low-Pass 24', 'Band-Pass', 'Notch Phaser'];
  const FEELS = ['auto', 'half', 'normal', 'double'];
  const FEEL_LABELS = ['Auto', 'Half', 'Normal', 'Double'];
  const FOLLOWS = ['key', 'bass', 'chords'];
  const FOLLOW_LABELS = ['Key Note (steady)', 'Follow Bass Line', 'Follow Chords'];
  const ROOTS = ['auto', 'C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  const B_WAVES = ['same'].concat(WAVES);
  const B_WAVE_LABELS = ['Same'].concat(WAVE_LABELS);
  const B_PITCHES = ['same', 'fifth', 'oct', 'oct_fifth'];
  const B_PITCH_LABELS = ['Same', '+5th', '+1 Oct', '+Oct+5th'];
  const OCTAVES = [-1, 0, 1];
  const OCTAVE_LABELS = ['-1 Oct', 'Bass Note', '+1 Oct'];

  // PRESETS-BEGIN (generated: scratch/dubstep-v5/gen_js_presets.py)
  const DEFAULTS = {
    wobble: 0.8, wobble_div: '1/8', wobble_res: 0.5, formant: 0.45, vowel: 0.4,
    grit: 0.4, comb: 0, disperser: 0, ott: 0.5, pump: 0.45,
    chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
    mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'tube',
    comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
    auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Call & Response',
    synth: 0.7, wave: 'reese', detune: 0.35, fm: 0.4, octave: 0,
    b_wave: 'same', b_vowel: 0.8, b_pitch: 'same', b_tone: 0.5, filter: 'lp',
    dive: 0, replace: 0.6, level: 0.5, bite: 0.45, follow: 'chords',
    root: 'auto', room: 0.6,
  };
  const PRESETS = HX.DUBSTEP_PRESETS = [
    {
      id: 'instant_dubstep',
      label: 'Instant Dubstep',
      desc: 'an all-round modern dubstep drop: slow swelling growls answered by faster bites, clear call and response',
      cfg: {
        wobble: 0.85, wobble_div: '1/8', wobble_res: 0.33, formant: 0.55, vowel: 0.35,
        grit: 0.55, comb: 0, disperser: 0, ott: 0.55, pump: 0.4,
        chop: 0, dub_delay: 0.16, cavern: 0, width: 0.35, sub_weight: 0.55,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'tube',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Call & Response',
        synth: 0.85, wave: 'reese', detune: 0.35, fm: 0.5, octave: 0,
        b_wave: 'fm', b_vowel: 0.8, b_pitch: 'same', b_tone: 0.6, filter: 'lp',
        dive: 0, replace: 0.7, level: 0.5, bite: 0.7, follow: 'chords',
      },
    },
    {
      id: 'classic_wobble',
      label: 'Classic Wobble (2010)',
      desc: 'the classic 2009-2011 UK wobble bass (Rusko / Caspa): round detuned-saw bass whose low-pass filter opens and closes in sync, with the wobble rate switching between 1/4, 1/8 and triplets',
      cfg: {
        wobble: 0.92, wobble_div: '1/4', wobble_res: 0.5, formant: 0.12, vowel: 0.4,
        grit: 0.45, comb: 0, disperser: 0, ott: 0.35, pump: 0.3,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.6,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'sine', grit_mode: 'tube',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Rate Climber',
        synth: 0.9, wave: 'reese', detune: 0.3, fm: 0.4, octave: 0,
        b_wave: 'same', b_vowel: 0.6, b_pitch: 'same', b_tone: 0.3, filter: 'lp',
        dive: 0, replace: 0.75, level: 0.5, bite: 0.6, follow: 'chords',
      },
    },
    {
      id: 'halftime_wub',
      label: 'Half-Time Wub',
      desc: 'a heavy half-time \'wub wub\' bass: one long wobbling note per bar with a snappy saw-down filter, short answer phrases',
      cfg: {
        wobble: 0.9, wobble_div: '1/8', wobble_res: 0.37, formant: 0.3, vowel: 0.3,
        grit: 0.55, comb: 0, disperser: 0, ott: 0.5, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'tube',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Half-Time Wob',
        synth: 0.9, wave: 'reese', detune: 0.4, fm: 0.4, octave: 0,
        b_wave: 'same', b_vowel: 0.75, b_pitch: 'same', b_tone: 0.5, filter: 'lp',
        dive: 0, replace: 0.75, level: 0.5, bite: 0.65, follow: 'chords',
      },
    },
    {
      id: 'talking_growl',
      label: 'Talking Growl (Scary Monsters style)',
      desc: 'a Skrillex \'Scary Monsters and Nice Sprites\' style talking growl: FM bass that seems to speak, vowels changing on every note, bright digital bit-crushed edge',
      cfg: {
        wobble: 0.75, wobble_div: '1/8', wobble_res: 0.36, formant: 0.85, vowel: 0.5,
        grit: 0.55, comb: 0, disperser: 0.3, ott: 0.7, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'bitcrush',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.85, feel: 'auto', pattern: 'Talking',
        synth: 0.95, wave: 'fm', detune: 0.35, fm: 0.6, octave: 0,
        b_wave: 'square', b_vowel: 0.9, b_pitch: 'oct', b_tone: 0.7, filter: 'lp',
        dive: 0, replace: 0.8, level: 0.5, bite: 0.8, follow: 'chords',
      },
    },
    {
      id: 'yoi_bass',
      label: 'Yoi Bass',
      desc: 'the dubstep \'yoi\' / \'yoy\' bass: every note sweeps its vowel upward like the word \'yoi\', bouncy and nasal',
      cfg: {
        wobble: 0.85, wobble_div: '1/8', wobble_res: 0.42, formant: 0.8, vowel: 0.4,
        grit: 0.5, comb: 0, disperser: 0, ott: 0.65, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'bitcrush',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.85, feel: 'auto', pattern: 'Yoi Bounce',
        synth: 0.95, wave: 'reese', detune: 0.2, fm: 0.4, octave: 0,
        b_wave: 'same', b_vowel: 0.8, b_pitch: 'same', b_tone: 0.6, filter: 'bp',
        dive: 0, replace: 0.8, level: 0.42, bite: 0.7, follow: 'chords',
      },
    },
    {
      id: 'vowel_wow',
      label: 'Vowel Bass (Modern Talking)',
      desc: 'a Massive \'Modern Talking\' style vowel bass: square-wave bass saying \'wow\' and \'yah\', vowels stepping between notes',
      cfg: {
        wobble: 0.55, wobble_div: '1/8', wobble_res: 0.3, formant: 0.9, vowel: 0.3,
        grit: 0.4, comb: 0, disperser: 0, ott: 0.5, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'tube',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.8, feel: 'auto', pattern: 'Wow Chords',
        synth: 0.95, wave: 'square', detune: 0.35, fm: 0.5, octave: 0,
        b_wave: 'same', b_vowel: 0.85, b_pitch: 'same', b_tone: 0.5, filter: 'lp',
        dive: 0, replace: 0.8, level: 0.42, bite: 0.65, follow: 'chords',
      },
    },
    {
      id: 'robot_growl',
      label: 'Robot Growl (Excision style)',
      desc: 'an Excision / Datsik style robotic growl: metallic FM bass with phaser notches, mechanical and constantly shifting, triplet bites',
      cfg: {
        wobble: 0.85, wobble_div: '1/8T', wobble_res: 0.39, formant: 0.45, vowel: 0.55,
        grit: 0.6, comb: 0.3, disperser: 0, ott: 0.75, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'hard',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Call & Response',
        synth: 1.0, wave: 'fm', detune: 0.35, fm: 0.8, octave: 0,
        b_wave: 'fm', b_vowel: 0.8, b_pitch: 'fifth', b_tone: 0.85, filter: 'notch',
        dive: 0, replace: 0.85, level: 0.5, bite: 0.8, follow: 'chords',
      },
    },
    {
      id: 'bass_cannon',
      label: 'Bass Cannon',
      desc: 'a Flux Pavilion \'Bass Cannon\' style bass: huge bright square-wave blasts that hold for a long time, simple and anthemic, then punchy quarter-note shots',
      cfg: {
        wobble: 0.7, wobble_div: '1/8', wobble_res: 0.45, formant: 0.2, vowel: 0.4,
        grit: 0.45, comb: 0, disperser: 0, ott: 0.45, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0.1, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'tube',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Bass Cannon',
        synth: 1.0, wave: 'square', detune: 0.35, fm: 0.3, octave: 0,
        b_wave: 'same', b_vowel: 0.9, b_pitch: 'same', b_tone: 0.5, filter: 'lp',
        dive: 0, replace: 0.85, level: 0.5, bite: 0.85, follow: 'chords',
      },
    },
    {
      id: 'neuro_reese',
      label: 'Neuro Reese',
      desc: 'a Noisia-style neuro reese: wide detuned saws with slow phaser/notch sweeps moving through the sound, dark and menacing, long evolving notes',
      cfg: {
        wobble: 0.9, wobble_div: '1/8', wobble_res: 0.36, formant: 0.25, vowel: 0.4,
        grit: 0.5, comb: 0, disperser: 0.4, ott: 0.6, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.8, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'wavefold',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Drawn Sweeps',
        synth: 1.0, wave: 'reese', detune: 0.65, fm: 0.4, octave: 0,
        b_wave: 'same', b_vowel: 0.8, b_pitch: 'same', b_tone: 0.6, filter: 'notch',
        dive: 0, replace: 0.85, level: 0.5, bite: 0.7, follow: 'chords',
      },
    },
    {
      id: 'neuro_stabs',
      label: 'Neuro Stabs',
      desc: 'tight syncopated neurofunk bass stabs: short 1/16-note reese stabs with notch filtering, funky and precise',
      cfg: {
        wobble: 0.8, wobble_div: '1/8', wobble_res: 0.36, formant: 0.3, vowel: 0.4,
        grit: 0.6, comb: 0, disperser: 0, ott: 0.7, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'hard',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.9, feel: 'auto', pattern: 'Neuro Stabs',
        synth: 1.0, wave: 'reese', detune: 0.5, fm: 0.4, octave: 0,
        b_wave: 'same', b_vowel: 0.8, b_pitch: 'same', b_tone: 0.7, filter: 'notch',
        dive: 0.12, replace: 0.85, level: 0.5, bite: 0.75, follow: 'chords',
      },
    },
    {
      id: 'riddim_quarters',
      label: 'Riddim Quarters',
      desc: 'riddim dubstep (Subtronics / Infekt style): one repetitive, plucky, metallic square-wave hit on every quarter note with lots of space between hits and a wet \'laser\' attack',
      cfg: {
        wobble: 0.85, wobble_div: '1/8', wobble_res: 0.39, formant: 0.35, vowel: 0.3,
        grit: 0.55, comb: 0.45, disperser: 0.7, ott: 0.6, pump: 0.2,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'hard',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.92, feel: 'auto', pattern: 'Riddim Quarters',
        synth: 1.0, wave: 'square', detune: 0.35, fm: 0.5, octave: 0,
        b_wave: 'same', b_vowel: 0.9, b_pitch: 'same', b_tone: 0.6, filter: 'lp',
        dive: 0, replace: 0.9, level: 0.5, bite: 0.75, follow: 'chords',
      },
    },
    {
      id: 'riddim_chops',
      label: 'Riddim Chops (3-3-2)',
      desc: 'riddim dubstep with dotted-eighth 3-3-2 chops: short gritty FM hits in a syncopated pattern, bass dropping out for the snare',
      cfg: {
        wobble: 0.85, wobble_div: '1/8', wobble_res: 0.36, formant: 0.4, vowel: 0.4,
        grit: 0.5, comb: 0.3, disperser: 0.5, ott: 0.6, pump: 0.2,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'hard',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.92, feel: 'auto', pattern: 'Riddim 3-3-2',
        synth: 1.0, wave: 'fm', detune: 0.35, fm: 0.45, octave: 0,
        b_wave: 'square', b_vowel: 0.8, b_pitch: 'same', b_tone: 0.6, filter: 'lp',
        dive: 0, replace: 0.9, level: 0.5, bite: 0.72, follow: 'chords',
      },
    },
    {
      id: 'wonky_triplets',
      label: 'Wonky Triplet Riddim',
      desc: 'wonky / swung riddim: triplet-feel square-wave hits in pairs with gaps, each hit with a small pitch dive, playful and bouncy',
      cfg: {
        wobble: 0.8, wobble_div: '1/8', wobble_res: 0.42, formant: 0.3, vowel: 0.4,
        grit: 0.5, comb: 0.5, disperser: 0, ott: 0.55, pump: 0.2,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'tube',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.92, feel: 'auto', pattern: 'Riddim Triplet Swing',
        synth: 1.0, wave: 'square', detune: 0.35, fm: 0.4, octave: 0,
        b_wave: 'same', b_vowel: 0.8, b_pitch: 'same', b_tone: 0.6, filter: 'lp',
        dive: 0.2, replace: 0.9, level: 0.5, bite: 0.72, follow: 'chords',
      },
    },
    {
      id: 'tearout',
      label: 'Tearout Stutter',
      desc: 'tearout / deathstep (Svdden Death, Marauda): extremely aggressive, dense, metallic wave-folded FM growls in fast 1/16 stutters with screeching fills',
      cfg: {
        wobble: 0.8, wobble_div: '1/8', wobble_res: 0.36, formant: 0.4, vowel: 0.4,
        grit: 0.75, comb: 0.25, disperser: 0, ott: 0.85, pump: 0.3,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'wavefold',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.9, feel: 'auto', pattern: 'Tearout Stutter',
        synth: 1.0, wave: 'fm', detune: 0.35, fm: 0.9, octave: 0,
        b_wave: 'same', b_vowel: 0.8, b_pitch: 'oct', b_tone: 0.9, filter: 'lp',
        dive: 0, replace: 0.9, level: 0.5, bite: 0.88, follow: 'chords',
      },
    },
    {
      id: 'machine_gun',
      label: 'Machine Gun',
      desc: 'a machine-gun bass: a held growl followed by rapid-fire 1/16 gated bursts where alternate hits jump up in pitch',
      cfg: {
        wobble: 0.8, wobble_div: '1/8', wobble_res: 0.36, formant: 0.35, vowel: 0.4,
        grit: 0.6, comb: 0, disperser: 0, ott: 0.8, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'hard',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.95, feel: 'auto', pattern: 'Machine Gun',
        synth: 1.0, wave: 'fm', detune: 0.35, fm: 0.7, octave: 0,
        b_wave: 'same', b_vowel: 0.8, b_pitch: 'same', b_tone: 0.8, filter: 'lp',
        dive: 0, replace: 0.9, level: 0.5, bite: 0.8, follow: 'chords',
      },
    },
    {
      id: 'color_bass',
      label: 'Color Bass',
      desc: 'color bass (Chime / Ace Aura / Virtual Riot): a bright, shimmering, harmonic bass where tuned comb resonators make the growl ring like a chord, colourful and melodic rather than dark',
      cfg: {
        wobble: 0.65, wobble_div: '1/8', wobble_res: 0.3, formant: 0.3, vowel: 0.6,
        grit: 0.28, comb: 0.85, disperser: 0.8, ott: 0.6, pump: 0.45,
        chop: 0, dub_delay: 0.25, cavern: 0.2, width: 0.6, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'ramp_up', grit_mode: 'tube',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Call & Response',
        synth: 0.95, wave: 'reese', detune: 0.5, fm: 0.4, octave: 0,
        b_wave: 'same', b_vowel: 0.8, b_pitch: 'fifth', b_tone: 0.7, filter: 'lp',
        dive: 0, replace: 0.8, level: 0.5, bite: 0.85, follow: 'chords',
      },
    },
    {
      id: 'deep_140',
      label: 'Deep 140 Sub',
      desc: 'deep UK 140 / dungeon dubstep (Mala, Skream, Kahn): sparse, dark and sub-heavy; a clean sine sub that swells slowly with lots of space and dub delay, almost no distortion',
      cfg: {
        wobble: 0.8, wobble_div: '1/8', wobble_res: 0.24, formant: 0.1, vowel: 0.4,
        grit: 0.3, comb: 0, disperser: 0, ott: 0.15, pump: 0.3,
        chop: 0, dub_delay: 0.4, cavern: 0.15, width: 0.15, sub_weight: 0.85,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'sine', grit_mode: 'tube',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.5,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.8, feel: 'auto', pattern: 'Dungeon 140',
        synth: 0.7, wave: 'sine', detune: 0.35, fm: 0.4, octave: 0,
        b_wave: 'same', b_vowel: 0.8, b_pitch: 'same', b_tone: 0.5, filter: 'lp',
        dive: 0, replace: 0.6, level: 0.5, bite: 0.2, follow: 'chords',
      },
    },
    {
      id: 'melodic_bass',
      label: 'Melodic Bass (Vocal Safe)',
      desc: 'melodic dubstep (Seven Lions / Illenium): wide supersaw bass that swells once per bar with a half-time pump, emotional and smooth, never harsh, vocals stay clear',
      cfg: {
        wobble: 0.55, wobble_div: '1/8', wobble_res: 0.21, formant: 0.08, vowel: 0.4,
        grit: 0.22, comb: 0, disperser: 0, ott: 0.3, pump: 0.65,
        chop: 0, dub_delay: 0.14, cavern: 0.2, width: 0.9, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'tube',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.0, feel: 'auto', pattern: 'Melodic Swell',
        synth: 0.9, wave: 'reese', detune: 0.8, fm: 0.4, octave: 1,
        b_wave: 'same', b_vowel: 0.8, b_pitch: 'same', b_tone: 0.5, filter: 'lp',
        dive: 0, replace: 0.5, level: 0.5, bite: 0.72, follow: 'chords',
      },
    },
    {
      id: 'growl_screech',
      label: 'Growl & Screech',
      desc: 'call and response between a low FM growl and a high screech an octave up with pitch dives, like a monster answering itself',
      cfg: {
        wobble: 0.85, wobble_div: '1/8', wobble_res: 0.36, formant: 0.6, vowel: 0.35,
        grit: 0.5, comb: 0.2, disperser: 0, ott: 0.7, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'wavefold',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.85, feel: 'auto', pattern: 'Growl / Screech',
        synth: 1.0, wave: 'fm', detune: 0.35, fm: 0.6, octave: 0,
        b_wave: 'square', b_vowel: 0.9, b_pitch: 'same', b_tone: 0.8, filter: 'lp',
        dive: 0.25, replace: 0.85, level: 0.5, bite: 0.8, follow: 'chords',
      },
    },
    {
      id: 'laser_zaps',
      label: 'Laser Zaps',
      desc: 'laser / zap bass: running 1/8 notes where every note starts with a fast downward pitch \'pew\' and a liquid dispersed attack',
      cfg: {
        wobble: 0.75, wobble_div: '1/8', wobble_res: 0.36, formant: 0.25, vowel: 0.4,
        grit: 0.4, comb: 0.4, disperser: 1.0, ott: 0.6, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'hard',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.9, feel: 'auto', pattern: 'Roller',
        synth: 1.0, wave: 'reese', detune: 0.25, fm: 0.4, octave: 0,
        b_wave: 'same', b_vowel: 0.8, b_pitch: 'same', b_tone: 0.6, filter: 'lp',
        dive: 0.6, replace: 0.85, level: 0.5, bite: 0.8, follow: 'chords',
      },
    },
    {
      id: 'donk',
      label: 'Donk / Hollow Bass',
      desc: 'a donk / hollow bass: percussive, woody \'plonk\' notes made by a very resonant band-pass on a square wave, bouncy',
      cfg: {
        wobble: 0.75, wobble_div: '1/8', wobble_res: 0.6, formant: 0.0, vowel: 0.4,
        grit: 0.2, comb: 0, disperser: 0, ott: 0.4, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'tube',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.9, feel: 'auto', pattern: 'Roller',
        synth: 1.0, wave: 'square', detune: 0.35, fm: 0.2, octave: 0,
        b_wave: 'same', b_vowel: 0.8, b_pitch: 'same', b_tone: 0.3, filter: 'bp',
        dive: 0.1, replace: 0.85, level: 0.42, bite: 0.5, follow: 'chords',
      },
    },
    {
      id: 'drop_builder',
      label: 'Drop Builder',
      desc: 'a sustained 1/8 wobble that cuts to silence in bar 4 and then stutters and rises in pitch into the next phrase (a classic drop fill)',
      cfg: {
        wobble: 0.85, wobble_div: '1/8', wobble_res: 0.36, formant: 0.4, vowel: 0.4,
        grit: 0.55, comb: 0, disperser: 0, ott: 0.55, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'tube',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Drop Fill',
        synth: 0.9, wave: 'reese', detune: 0.35, fm: 0.4, octave: 0,
        b_wave: 'fm', b_vowel: 0.8, b_pitch: 'same', b_tone: 0.8, filter: 'lp',
        dive: 0, replace: 0.8, level: 0.5, bite: 0.7, follow: 'chords',
      },
    },
    {
      id: 'steady_wobble',
      label: 'Steady Wobble',
      desc: 'a steady 1/8-note saw-down wobble bass that just keeps wobbling, with a small faster turnaround at the end of every 4 bars',
      cfg: {
        wobble: 0.85, wobble_div: '1/8', wobble_res: 0.33, formant: 0.45, vowel: 0.4,
        grit: 0.52, comb: 0, disperser: 0, ott: 0.5, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'tube',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Steady',
        synth: 0.85, wave: 'reese', detune: 0.35, fm: 0.4, octave: 0,
        b_wave: 'same', b_vowel: 0.8, b_pitch: 'same', b_tone: 0.5, filter: 'lp',
        dive: 0, replace: 0.75, level: 0.5, bite: 0.68, follow: 'chords',
      },
    },
  ];
  // PRESETS-END

  const KNOBS = [
    { id: 'wobble',     label: 'Wobble',      port: 0,  min: 0, max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%`, hasSync: true, syncKey: 'wobble_div', syncOpts: WOBBLE_DIVS },
    { id: 'wobble_res', label: 'Wobble Res',  port: 2,  min: 0, max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'formant',    label: 'Formant',     port: 3,  min: 0, max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'vowel',      label: 'Vowel Morph', port: 4,  min: 0, max: 1, step: 0.01, fmt: v => v < 0.25 ? 'Oo' : v < 0.55 ? 'Ah' : v < 0.8 ? 'Yai' : 'Ee' },
    { id: 'grit',       label: 'Pre-Grit',    port: 5,  min: 0, max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'comb',       label: 'Metal Comb',  port: 6,  min: 0, max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'disperser',  label: 'Disperser',   port: 7,  min: 0, max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'ott',        label: 'OTT Squash',  port: 8,  min: 0, max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'pump',       label: 'Half-Time',   port: 9,  min: 0, max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%`, hasSync: true, syncKey: 'pump_rate', syncOpts: PUMP_RATES },
    { id: 'chop',       label: 'Stutter Chop',port: 10, min: 0, max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%`, hasSync: true, syncKey: 'chop_div', syncOpts: CHOP_DIVS },
    { id: 'dub_delay',  label: 'Dub Throw',   port: 11, min: 0, max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%`, hasSync: true, syncKey: 'delay_div', syncOpts: DELAY_DIVS },
    { id: 'cavern',     label: 'Cavern Wash', port: 12, min: 0, max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%` },
  ];

  const KNOB_PRESETS = {
    wobble:     [
      { id: 'wub_saw',  label: 'Snappy Wub (1/8)',   set: { wobble: 0.65, wobble_div: '1/8',  wobble_shape: 'saw_down', wobble_res: 0.60 } },
      { id: 'trip_yuh', label: 'Triplet Yuh (1/8T)', set: { wobble: 0.72, wobble_div: '1/8T', wobble_shape: 'ramp_up',  wobble_res: 0.65 } },
      { id: 'deep_sub', label: 'Deep Sine (1/4)',    set: { wobble: 0.56, wobble_div: '1/4',  wobble_shape: 'sine',     wobble_res: 0.42 } },
      { id: 'riddim_sq',label: 'Riddim Square',      set: { wobble: 0.70, wobble_div: '1/8',  wobble_shape: 'square',   wobble_res: 0.70 } },
    ],
    wobble_res: [
      { id: 'smooth', label: 'Warm Peak (35%)',   set: { wobble_res: 0.35 } },
      { id: 'punch',  label: 'Modern Punch (58%)',set: { wobble_res: 0.58 } },
      { id: 'scream', label: 'Acid Scream (82%)', set: { wobble_res: 0.82 } },
    ],
    formant:    [
      { id: 'subtle', label: 'Subtle Throat',     set: { formant: 0.30, vowel: 0.40 } },
      { id: 'yoi',    label: 'Classic YOI Growl', set: { formant: 0.68, vowel: 0.56 } },
      { id: 'monster',label: 'Monster Talk',      set: { formant: 0.86, vowel: 0.45 } },
    ],
    vowel:      [
      { id: 'oo',  label: 'Oo (Dark Sub)',   set: { vowel: 0.15 } },
      { id: 'ah',  label: 'Ah (Open Mid)',   set: { vowel: 0.45 } },
      { id: 'yai', label: 'Yai (Skrillex)',  set: { vowel: 0.68 } },
      { id: 'ee',  label: 'Ee (Bright Bite)',set: { vowel: 0.90 } },
    ],
    grit:       [
      { id: 'tube',     label: 'Tube Growl',     set: { grit: 0.42, grit_mode: 'tube' } },
      { id: 'wavefold', label: 'Metallic Fold',  set: { grit: 0.58, grit_mode: 'wavefold' } },
      { id: 'hard',     label: 'Tearout Clip',   set: { grit: 0.72, grit_mode: 'hard' } },
      { id: 'bitcrush', label: 'Digital Crush',  set: { grit: 0.50, grit_mode: 'bitcrush' } },
    ],
    comb:       [
      { id: 'subtle_ring', label: 'Subtle Ring (110 Hz)', set: { comb: 0.16, comb_hz: 110 } },
      { id: 'riddim_165',  label: 'Riddim Metal (165 Hz)',set: { comb: 0.55, comb_hz: 165 } },
      { id: 'laser_280',   label: 'Laser Screech (280 Hz)',set: { comb: 0.68, comb_hz: 280 } },
    ],
    disperser:  [
      { id: 'tight', label: 'Tight Thwack (30%)', set: { disperser: 0.30 } },
      { id: 'color', label: 'Color Bass (55%)',   set: { disperser: 0.55 } },
      { id: 'laser', label: 'Wet Laser (85%)',    set: { disperser: 0.85 } },
    ],
    ott:        [
      { id: 'glue',  label: 'Parallel Glue (35%)', set: { ott: 0.35 } },
      { id: 'club',  label: 'Festival OTT (55%)',  set: { ott: 0.55 } },
      { id: 'crush', label: 'Tearout Smash (82%)', set: { ott: 0.82 } },
    ],
    pump:       [
      { id: 'ht_half', label: 'Half-Time 1/2 (Beats 1&3)', set: { pump: 0.48, pump_rate: '1/2' } },
      { id: 'club_14', label: '4-on-Floor 1/4',            set: { pump: 0.52, pump_rate: '1/4' } },
      { id: 'fast_18', label: 'Double-Time 1/8',           set: { pump: 0.42, pump_rate: '1/8' } },
    ],
    chop:       [
      { id: 'chop_18',  label: '1/8 Riddim Bounce', set: { chop: 0.45, chop_div: '1/8' } },
      { id: 'chop_18t', label: '1/8T Triplet Roll', set: { chop: 0.58, chop_div: '1/8T' } },
      { id: 'chop_116', label: '1/16 Stutter',      set: { chop: 0.65, chop_div: '1/16' } },
      { id: 'chop_132', label: '1/32 Zipper',       set: { chop: 0.72, chop_div: '1/32' } },
    ],
    dub_delay:  [
      { id: 'throw_316', label: 'Dub Throw 3/16',  set: { dub_delay: 0.24, delay_div: '3/16', delay_fb: 0.50 } },
      { id: 'slap_18',   label: 'Tight 1/8 Bounce',set: { dub_delay: 0.20, delay_div: '1/8',  delay_fb: 0.38 } },
      { id: 'trip_18t',  label: 'Triplet 1/8T',    set: { dub_delay: 0.28, delay_div: '1/8T', delay_fb: 0.56 } },
    ],
    cavern:     [
      { id: 'room',     label: 'Tight Club Room',  set: { cavern: 0.14 } },
      { id: 'predrop',  label: 'Pre-Drop Cliff',   set: { cavern: 0.62 } },
      { id: 'abyss',    label: 'Infinite Abyss',   set: { cavern: 0.88 } },
    ],
  };

  const PADS = [
    { id: 'pad_116',    key: '1', label: '1/16 Roll',     patch: { wobble: 0.92, wobble_div: '1/16', auto_pump: false } },
    { id: 'pad_18t',    key: '2', label: '1/8T Growl',    patch: { wobble: 0.88, wobble_div: '1/8T', formant: 0.82, auto_pump: false } },
    { id: 'pad_comb',   key: '3', label: 'Metal Rise',    patch: { comb: 0.78, comb_hz: 240, disperser: 0.75 } },
    { id: 'pad_cavern', key: '4', label: 'Pre-Drop Wash', patch: { cavern: 0.88, dub_delay: 0.55, delay_fb: 0.76, sub_weight: 0.0 } },
    { id: 'pad_chop',   key: '5', label: '1/16 Chop',     patch: { chop: 0.85, chop_div: '1/16' } },
    { id: 'pad_subkill',key: '6', label: 'Sub Cut',       patch: { sub_weight: 0.0, wobble: 0.15 } },
    { id: 'pad_throw',  key: '7', label: 'Dub Throw',     patch: { dub_delay: 0.72, delay_div: '3/16', delay_fb: 0.78 } },
    { id: 'pad_ott',    key: '8', label: 'OTT Smash',     patch: { ott: 0.92, grit: 0.80, grit_mode: 'wavefold' } },
  ];

  const state = Object.assign({
    enabled: false, // Default OFF when importing songs — user must enable Dubstep Mode to activate FX
    preset: 'instant_dubstep',
    bus: 'bass',    // Default to Bass track/bus so Drums & Vocals stay 100% untouched (falls back to Master Bass-Only if no Bass track)
    connected: false,
    bpm: 140,
    enabledKnobs: {},
    knobLimits: {},
    knobWet: {},
    activePads: {},
    _padSnap: null,
    _liveBeat: 0,
  }, DEFAULTS, (PRESETS.find(p => p.id === 'instant_dubstep') || PRESETS[0] || { cfg: {} }).cfg);

  const link = { trackId: null, pluginIndex: null, portMap: null, syncing: false };
  let advPop = null;
  let _closeAdvPop = null;
  let rafId = null;

  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

  function isKnobEnabled(id) { return state.enabledKnobs[id] !== false; }

  function getKnobLimits(specOrId) {
    const spec = typeof specOrId === 'string' ? KNOBS.find(x => x.id === specOrId) : specOrId;
    if (!spec) return { min: 0, max: 1, isCustom: false };
    const raw = state.knobLimits[spec.id];
    const lo = raw && Number.isFinite(+raw.min) ? clamp(+raw.min, spec.min, spec.max - 0.04) : spec.min;
    const hi = raw && Number.isFinite(+raw.max) ? clamp(+raw.max, lo + 0.04, spec.max) : spec.max;
    return { min: +lo.toFixed(2), max: +hi.toFixed(2), isCustom: lo > spec.min + 1e-4 || hi < spec.max - 1e-4 };
  }

  function setKnobLimits(id, lo, hi) {
    const spec = KNOBS.find(x => x.id === id);
    if (!spec) return;
    const nLo = +clamp(lo, spec.min, spec.max - 0.04).toFixed(2);
    const nHi = +clamp(hi, nLo + 0.04, spec.max).toFixed(2);
    if (nLo <= spec.min + 1e-4 && nHi >= spec.max - 1e-4) delete state.knobLimits[id];
    else state.knobLimits[id] = { min: nLo, max: nHi };
    state[id] = clamp(state[id], nLo, nHi);
    pushState();
    render();
  }

  /* Saved or older state may hold keys/values this version no longer knows: fall back to defaults, never throw. */
  function pickId(list, v, fallback) { return list.includes(v) ? v : fallback; }
  function normalizeState(st) {
    const d = DEFAULTS;
    st.apply_to = pickId(APPLY_TARGETS.map(t => t.id), st.apply_to, 'bass_only');
    st.wobble_div = pickId(WOBBLE_DIVS, st.wobble_div, d.wobble_div);
    st.chop_div = pickId(CHOP_DIVS, st.chop_div, d.chop_div);
    st.delay_div = pickId(DELAY_DIVS, st.delay_div, d.delay_div);
    st.pump_rate = pickId(PUMP_RATES, st.pump_rate, d.pump_rate);
    st.wobble_shape = pickId(WOBBLE_SHAPES.map(x => x.id), st.wobble_shape, d.wobble_shape);
    st.grit_mode = pickId(GRIT_MODES.map(x => x.id), st.grit_mode, d.grit_mode);
    st.wave = pickId(WAVES, st.wave, d.wave);
    st.filter = pickId(FILTERS, st.filter, d.filter);
    st.feel = pickId(FEELS, st.feel, d.feel);
    st.follow = pickId(FOLLOWS, st.follow, 'chords');
    st.root = pickId(ROOTS, st.root, 'auto');
    st.b_wave = pickId(B_WAVES, st.b_wave, d.b_wave);
    st.b_pitch = pickId(B_PITCHES, st.b_pitch, d.b_pitch);
    st.pattern = pickId(PATTERN_NAMES, st.pattern, d.pattern);
    st.octave = OCTAVES.includes(+st.octave) ? +st.octave : d.octave;
    st.auto_pump = st.auto_pump == null ? d.auto_pump : !!st.auto_pump;
    Object.keys(d).forEach(k => {
      if (typeof d[k] === 'number' && !Number.isFinite(+st[k])) st[k] = d[k];
    });
    return st;
  }
  normalizeState(state);

  /* ── Engine Link (HypnoMix Dubstep Lua DSP plugin via HX.mcp) ── */
  function sess() { return HX.S && HX.S.session; }
  function mcpAlive() { return !!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function'); }

  function busTracks(busId) {
    const s = sess();
    if (!s) return [];
    if (busId === 'master') return s.master ? [s.master] : [];
    const re = busId === 'bass' ? /bass|sub|808/i : busId === 'drums' ? /drum|perc|kick/i : /music|synth|inst/i;
    const active = (s.tracks || []).filter(t => t && !t.isMaster && !t.isReturn && !t.mute && !t.muted && re.test(t.name || ''));
    if (!active.length) return s.master ? [s.master] : [];
    const grp = active.find(t => t.isGroup || /bus|group/i.test(t.name || ''));
    if (grp) return [grp];
    // Prefer melodic/mid bass tracks before pure sub-bass tracks, and attach to all active matching tracks (up to 4)
    const sorted = active.slice().sort((a, b) => {
      const aSub = /\bsub\b|sub_bass/i.test(a.name || '') ? 1 : 0;
      const bSub = /\bsub\b|sub_bass/i.test(b.name || '') ? 1 : 0;
      return aSub - bSub;
    });
    return sorted.slice(0, 4);
  }
  function busTrack(busId) {
    return busTracks(busId)[0] || null;
  }

  function effectiveApplyToIdx(targetTrack) {
    const tr = targetTrack || busTrack(state.bus);
    // On an isolated Bass track, Bass Only means the whole track (drums & vocals are on other tracks).
    // On Master (including when all bass tracks are muted and we fell back to Master), keep Bass Only so vocals stay clean.
    if (tr && !tr.isMaster && state.bus === 'bass' && state.apply_to === 'bass_only') return 0;
    if (tr && tr.isMaster && state.bus === 'bass') return 2;
    return (APPLY_TARGETS.find(x => x.id === state.apply_to) || APPLY_TARGETS[2]).idx;
  }

  function effectiveVal(id) {
    if (!isKnobEnabled(id)) return 0;
    const wet = state.knobWet[id] != null ? state.knobWet[id] : 1.0;
    return clamp((+state[id] || 0) * wet, 0, 1);
  }

  function idxOf(list, v, fallback) { const i = list.indexOf(v); return i < 0 ? fallback : i; }

  /* Pure mapping: settings -> the 46 plug-in ports in Lua order (host BPM is port 26). */
  function portsFromCfg(c, bpm, applyIdx) {
    const d = DEFAULTS;
    const num = (k, lo, hi) => clamp(Number.isFinite(+c[k]) ? +c[k] : d[k], lo, hi);
    return [
      num('wobble', 0, 1),
      idxOf(WOBBLE_DIVS, c.wobble_div, idxOf(WOBBLE_DIVS, d.wobble_div, 0)),
      num('wobble_res', 0, 1),
      num('formant', 0, 1),
      num('vowel', 0, 1),
      num('grit', 0, 1),
      num('comb', 0, 1),
      num('disperser', 0, 1),
      num('ott', 0, 1),
      num('pump', 0, 1),
      num('chop', 0, 1),
      num('dub_delay', 0, 1),
      num('cavern', 0, 1),
      num('width', 0, 1),
      num('sub_weight', 0, 1),
      num('mix', 0, 1),
      num('sub_split_hz', 70, 200),
      applyIdx,
      idxOf(WOBBLE_SHAPES.map(x => x.id), c.wobble_shape, 1),
      idxOf(GRIT_MODES.map(x => x.id), c.grit_mode, 0),
      num('comb_hz', 40, 420),
      idxOf(PUMP_RATES, c.pump_rate, 0),
      idxOf(CHOP_DIVS, c.chop_div, 2),
      idxOf(DELAY_DIVS, c.delay_div, 1),
      num('delay_fb', 0, 0.85),
      clamp(+bpm || 140, 60, 220),
      c.auto_pump ? 1 : 0,
      num('fill_push', 0, 1),
      num('gate_depth', 0, 1),
      idxOf(FEELS, c.feel, 0),
      idxOf(PATTERN_NAMES, c.pattern, idxOf(PATTERN_NAMES, d.pattern, 0)),
      num('synth', 0, 1),
      idxOf(WAVES, c.wave, 0),
      num('detune', 0, 1),
      num('fm', 0, 1),
      idxOf(OCTAVES, +c.octave, 1),
      idxOf(B_WAVES, c.b_wave, 0),
      num('b_vowel', 0, 1),
      idxOf(B_PITCHES, c.b_pitch, 0),
      num('b_tone', 0, 1),
      idxOf(FILTERS, c.filter, 0),
      num('dive', 0, 1),
      num('replace', 0, 1),
      num('level', 0, 1),
      num('bite', 0, 1),
      idxOf(FOLLOWS, c.follow, 2),
      idxOf(ROOTS, c.root, 0),
      num('room', 0, 1),
    ];
  }

  function buildPortValues(targetTrack) {
    const c = Object.assign({}, state);
    KNOBS.forEach(k => { c[k.id] = effectiveVal(k.id); });
    return portsFromCfg(c, (sess() && sess().bpm) || state.bpm || 140, effectiveApplyToIdx(targetTrack));
  }

  async function pushState() {
    const targets = (link.targets && link.targets.length)
      ? link.targets
      : (link.trackId != null && link.pluginIndex != null ? [{ trackId: link.trackId, pluginIndex: link.pluginIndex, track: busTrack(state.bus), sent: link.sent || (link.sent = {}) }] : []);
    if (!state.connected || !mcpAlive() || !targets.length) return;
    for (const tgt of targets) {
      const vals = buildPortValues(tgt.track);
      if (!tgt.sent) tgt.sent = {};
      for (let i = 0; i < vals.length; i++) {
        if (tgt.sent[i] === vals[i]) continue;
        tgt.sent[i] = vals[i];
        try {
          await HX.mcp.call('plugin_set_parameter_by_index_value', {
            id: tgt.trackId,
            pluginIndex: tgt.pluginIndex,
            parameterIndex: i,
            value: vals[i],
          });
        } catch (_) {}
      }
    }
  }

  async function attachToEngine() {
    if (!state.enabled) {
      render();
      return;
    }
    if (link.syncing || !mcpAlive()) {
      state.connected = false;
      render();
      return;
    }
    link.syncing = true;
    try {
      const targetsList = busTracks(state.bus);
      if (!targetsList.length) { state.connected = false; return; }
      const avail = await HX.mcp.call('plugin_list_available', {});
      const list = (avail && avail.plugins) || (Array.isArray(avail) ? avail : []);
      const found = list.find(p => p && (p.name === PLUGIN_NAME || p.displayName === PLUGIN_NAME));
      if (!found) {
        state.connected = false;
        if (HX.toast) HX.toast('HypnoMix Dubstep Lua script not found in engine — restart engine to scan scripts.', 3200);
        return;
      }
      // First disable any stale Dubstep instances on tracks we are no longer targeting (e.g. muted bass track!)
      await disableAllDubstepPlugins();
      link.bypassedOthers = link.bypassedOthers || [];
      const attached = [];
      for (const tr of targetsList) {
        const info = await HX.mcp.call('track_get_info', { id: tr.id });
        const chain = (info && info.plugins) || [];
        /* Auto-bypass HypnoMix Entrancer & Turnaround on the same bus while Dubstep Mode is active */
        for (const other of chain) {
          if (!other || !other.active) continue;
          const oname = String(other.displayName || other.name || '');
          if (/hypnomix\s+(entrancer|turnaround)/i.test(oname)) {
            try {
              await HX.mcp.call('plugin_set_enabled', { id: tr.id, pluginIndex: other.index, enabled: false });
              link.bypassedOthers.push({ trackId: tr.id, pluginIndex: other.index, name: oname });
            } catch (_) {}
          }
        }
        let here = chain.find(x => x && ((x.displayName || x.name) === PLUGIN_NAME || x.name === PLUGIN_NAME));
        let pIdx = here && typeof here.index === 'number' ? here.index : null;
        if (pIdx != null && (!link._freshIds || !link._freshIds[tr.id])) {
          try {
            await HX.mcp.call('plugin_remove', { id: tr.id, pluginIndex: pIdx });
            pIdx = null;
            here = null;
          } catch (_) {}
        }
        if (pIdx == null) {
          let a;
          try {
            a = await HX.mcp.call('plugin_add_by_plugin_id', { id: tr.id, pluginId: found.pluginId || found.id });
          } catch (_) {
            a = await HX.mcp.call('plugin_add_by_unique_id', { id: tr.id, uniqueId: found.uniqueId, type: 'lua' });
          }
          pIdx = a && typeof a.pluginIndex === 'number' ? a.pluginIndex : null;
          if (pIdx == null) {
            const info2 = await HX.mcp.call('track_get_info', { id: tr.id });
            const here2 = ((info2 && info2.plugins) || []).filter(x => x && ((x.displayName || x.name) === PLUGIN_NAME || x.name === PLUGIN_NAME)).pop();
            if (here2 && typeof here2.index === 'number') pIdx = here2.index;
          }
          if (HX.liveEngine && HX.liveEngine.readBack) HX.liveEngine.readBack(tr.id, 0);
          if (HX.emit) { HX.emit('devices', tr.id); HX.emit('session-light'); }
        }
        if (pIdx != null) {
          // Ensure HypnoMix Dubstep ALWAYS sits BEFORE any end-of-chain mastering plugin (Ozone, Pro-L, Limiter, etc.) on Master!
          if (tr.isMaster) {
            try {
              const info3 = await HX.mcp.call('track_get_info', { id: tr.id });
              const c3 = (info3 && info3.plugins) || [];
              const lim = c3.find(x => x && typeof x.index === 'number' && x.index < pIdx && /\b(ozone|pro-?l|limiter|maximizer|l[123]\b|weiss|fg-?x|invisible|loudmax|tr5\s+one|master\s*plan)\b/i.test(String(x.displayName || x.name || '')));
              if (lim) {
                await HX.mcp.call('plugin_reorder', { id: tr.id, fromIndex: pIdx, toIndex: lim.index });
                pIdx = lim.index;
                if (HX.liveEngine && HX.liveEngine.readBack) HX.liveEngine.readBack(tr.id, 0);
                if (HX.emit) { HX.emit('devices', tr.id); HX.emit('session-light'); }
              }
            } catch (_) {}
          }
          try { await HX.mcp.call('plugin_set_enabled', { id: tr.id, pluginIndex: pIdx, enabled: true }); } catch (_) {}
          link._freshIds = link._freshIds || {};
          link._freshIds[tr.id] = true;
          attached.push({ trackId: tr.id, trackName: tr.name || state.bus, pluginIndex: pIdx, track: tr, sent: {} });
        }
      }
      if (attached.length) {
        link.targets = attached;
        link.trackId = attached[0].trackId;
        link.trackName = attached.length > 1
          ? `${attached.length} Bass tracks`
          : (attached[0].track && attached[0].track.isMaster && state.bus === 'bass' ? 'Master (Bass <260Hz)' : attached[0].trackName);
        link.pluginIndex = attached[0].pluginIndex;
        link.sent = attached[0].sent;
        state.connected = true;
        if (HX.toast) HX.toast(`Dubstep Mode ON → ${link.trackName}`, 2400);
        await pushState();
      } else {
        link.targets = [];
        state.connected = false;
      }
    } catch (e) {
      state.connected = false;
      if (HX.log) HX.log('err', 'Dubstep Mode engine · ' + (e && e.message || e));
    } finally {
      link.syncing = false;
      render();
    }
  }

  async function disableAllDubstepPlugins() {
    if (!mcpAlive()) return;
    const s = sess();
    const all = [];
    if (s && s.master) all.push(s.master);
    if (s && Array.isArray(s.tracks)) s.tracks.forEach(t => { if (t) all.push(t); });
    for (const tr of all) {
      const hasCached = Array.isArray(tr.devices) && tr.devices.some(d => d && /hypnomix\s+dubstep/i.test(String(d.name || '')));
      if (!hasCached && !tr.isMaster && tr.id !== link.trackId) continue;
      try {
        const info = await HX.mcp.call('track_get_info', { id: tr.id });
        for (const p of ((info && info.plugins) || [])) {
          if (p && p.active && /hypnomix\s+dubstep/i.test(String(p.displayName || p.name || ''))) {
            await HX.mcp.call('plugin_set_enabled', { id: tr.id, pluginIndex: p.index, enabled: false }).catch(() => {});
          }
        }
      } catch (_) {}
    }
  }

  async function restoreBypassedOthers() {
    if (!mcpAlive()) return;
    await disableAllDubstepPlugins();
    const list = (link.bypassedOthers || []).slice();
    link.bypassedOthers = [];
    const djIsOn = !!(HX.djState && HX.djState.djEnabled);
    for (const o of list) {
      if (/entrancer/i.test(o.name || '') && !djIsOn) continue;
      try { await HX.mcp.call('plugin_set_enabled', { id: o.trackId, pluginIndex: o.pluginIndex, enabled: true }); } catch (_) {}
    }
  }

  /* ── Preset & Pad Actions ── */
  function applyPreset(presetId) {
    const p = PRESETS.find(x => x.id === presetId);
    if (!p) return;
    state.preset = p.id;
    Object.assign(state, DEFAULTS, p.cfg); // every control incl. the Pattern comes from the preset
    normalizeState(state);
    pushState();
    render();
    if (HX.toast) HX.toast(`Dubstep Preset: ${p.label}`, 1600);
  }

  function engagePad(pad, down) {
    if (down) {
      if (!state._padSnap) {
        state._padSnap = {};
        Object.keys(DEFAULTS).forEach(k => { state._padSnap[k] = state[k]; });
      }
      state.activePads[pad.id] = true;
      Object.assign(state, pad.patch);
    } else {
      delete state.activePads[pad.id];
      if (!Object.keys(state.activePads).length && state._padSnap) {
        Object.assign(state, state._padSnap);
        state._padSnap = null;
      }
    }
    pushState();
    render();
  }

  /* ── Per-Knob Advanced Pop-out Menu (Right-click or top-right ⚙ button) ── */
  function closeAdvPop() {
    if (_closeAdvPop) { _closeAdvPop(); _closeAdvPop = null; }
    if (advPop) { advPop.remove(); advPop = null; }
  }

  function openKnobAdv(k, anchor) {
    closeAdvPop();
    const h = HX.h;
    const lim = getKnobLimits(k);
    const kPresets = KNOB_PRESETS[k.id] || [];
    const wet = state.knobWet[k.id] != null ? state.knobWet[k.id] : 1.0;

    const sections = [];

    // 1. Per-knob Presets
    if (kPresets.length) {
      sections.push(h('div.dub-adv-sec', null,
        h('div.dub-adv-lbl', null, 'Knob Presets'),
        h('div.dub-adv-pills', null, kPresets.map(pr =>
          h('button.dub-pill', {
            type: 'button',
            onclick: () => { Object.assign(state, pr.set); pushState(); render(); openKnobAdv(k, anchor); },
          }, pr.label)))));
    }

    // 2. Per-knob Wet/Dry
    sections.push(h('div.dub-adv-sec', null,
      h('div.dub-adv-row', null,
        h('span.dub-adv-lbl', null, 'Wet / Dry'),
        h('span.mono', { id: 'dubAdvWetVal' }, `${Math.round(wet * 100)}%`)),
      h('input.dub-adv-rng', {
        type: 'range', min: '0', max: '1', step: '0.01', value: String(wet),
        oninput: (e) => {
          state.knobWet[k.id] = +e.target.value;
          const v = document.getElementById('dubAdvWetVal');
          if (v) v.textContent = `${Math.round(state.knobWet[k.id] * 100)}%`;
          pushState();
        },
      })));

    // 3. Time Sync / Division Pills
    if (k.hasSync && k.syncOpts) {
      sections.push(h('div.dub-adv-sec', null,
        h('div.dub-adv-lbl', null, 'Tempo Division'),
        h('div.dub-adv-pills', null, k.syncOpts.map(d =>
          h('button', {
            type: 'button',
            class: 'dub-pill' + (state[k.syncKey] === d ? ' on' : ''),
            onclick: () => { state[k.syncKey] = d; pushState(); render(); openKnobAdv(k, anchor); },
          }, d)))));
    }

    // 4. Knob-specific DSP character options
    if (k.id === 'wobble') {
      sections.push(h('div.dub-adv-sec', null,
        h('div.dub-adv-lbl', null, 'Wobble LFO Shape'),
        h('div.dub-adv-pills', null, WOBBLE_SHAPES.map(sh =>
          h('button', {
            type: 'button',
            class: 'dub-pill' + (state.wobble_shape === sh.id ? ' on' : ''),
            onclick: () => { state.wobble_shape = sh.id; pushState(); render(); openKnobAdv(k, anchor); },
          }, sh.label)))));
    }
    if (k.id === 'grit') {
      sections.push(h('div.dub-adv-sec', null,
        h('div.dub-adv-lbl', null, 'Grit Character'),
        h('div.dub-adv-pills', null, GRIT_MODES.map(gm =>
          h('button', {
            type: 'button',
            class: 'dub-pill' + (state.grit_mode === gm.id ? ' on' : ''),
            onclick: () => { state.grit_mode = gm.id; pushState(); render(); openKnobAdv(k, anchor); },
          }, gm.label)))));
    }
    if (k.id === 'comb') {
      sections.push(h('div.dub-adv-sec', null,
        h('div.dub-adv-row', null,
          h('span.dub-adv-lbl', null, 'Comb Pitch (Hz)'),
          h('span.mono', { id: 'dubAdvCombHz' }, `${Math.round(state.comb_hz)} Hz`)),
        h('input.dub-adv-rng', {
          type: 'range', min: '45', max: '420', step: '1', value: String(state.comb_hz),
          oninput: (e) => {
            state.comb_hz = +e.target.value;
            const v = document.getElementById('dubAdvCombHz');
            if (v) v.textContent = `${Math.round(state.comb_hz)} Hz`;
            pushState();
          },
        })));
    }
    if (k.id === 'dub_delay') {
      sections.push(h('div.dub-adv-sec', null,
        h('div.dub-adv-row', null,
          h('span.dub-adv-lbl', null, 'Delay Feedback'),
          h('span.mono', { id: 'dubAdvFbVal' }, `${Math.round(state.delay_fb * 100)}%`)),
        h('input.dub-adv-rng', {
          type: 'range', min: '0', max: '0.88', step: '0.01', value: String(state.delay_fb),
          oninput: (e) => {
            state.delay_fb = +e.target.value;
            const v = document.getElementById('dubAdvFbVal');
            if (v) v.textContent = `${Math.round(state.delay_fb * 100)}%`;
            pushState();
          },
        })));
    }

    // Min/Max Arc Limits
    sections.push(h('div.dub-adv-sec', null,
      h('div.dub-adv-row', null,
        h('span.dub-adv-lbl', null, 'Arc Limits (Min – Max)'),
        h('button.dub-pill', { type: 'button', onclick: () => { setKnobLimits(k.id, k.min, k.max); openKnobAdv(k, anchor); } }, 'Reset')),
      h('div.dub-adv-row', { style: { gap: '8px' } },
        h('input.dub-adv-num', {
          type: 'number', min: '0', max: '96', value: String(Math.round(lim.min * 100)),
          onchange: (e) => setKnobLimits(k.id, (+e.target.value || 0) / 100, lim.max),
        }),
        h('span', null, 'to'),
        h('input.dub-adv-num', {
          type: 'number', min: '4', max: '100', value: String(Math.round(lim.max * 100)),
          onchange: (e) => setKnobLimits(k.id, lim.min, (+e.target.value || 100) / 100),
        }),
        h('span', null, '%'))));

    const pop = h('div.dj-edit-pop.dub-adv-pop', { role: 'dialog', 'aria-label': `${k.label} Advanced Settings` },
      h('div.dj-edit-head', null,
        h('b', null, `${k.label} · Advanced & Presets`),
        h('button.dj-edit-close', { type: 'button', 'aria-label': 'Close', onclick: closeAdvPop }, '×')),
      ...sections);
    pop.addEventListener('pointerdown', e => e.stopPropagation());
    document.body.appendChild(pop);
    advPop = pop;

    if (anchor && anchor.getBoundingClientRect) {
      const r = anchor.getBoundingClientRect();
      const pw = 310, ph = pop.offsetHeight || 320;
      const left = clamp(r.left, 10, Math.max(10, window.innerWidth - pw - 10));
      const top = (r.bottom + ph + 10 <= window.innerHeight) ? r.bottom + 6 : Math.max(10, r.top - ph - 6);
      pop.style.left = left + 'px';
      pop.style.top = top + 'px';
    }
    const onOut = (ev) => { if (advPop && !advPop.contains(ev.target)) closeAdvPop(); };
    const onEsc = (ev) => { if (ev.key === 'Escape' && advPop) { ev.preventDefault(); closeAdvPop(); } };
    _closeAdvPop = () => { document.removeEventListener('pointerdown', onOut); document.removeEventListener('keydown', onEsc, true); };
    document.addEventListener('keydown', onEsc, true);
    setTimeout(() => { if (advPop) document.addEventListener('pointerdown', onOut); }, 0);
  }

  /* ── SVG Rotary Knob with Draggable Min/Max Arc Limits ── */
  function makeKnobDial(k) {
    const h = HX.h;
    const lim = getKnobLimits(k);
    const val = clamp(+state[k.id] || 0, lim.min, lim.max);
    const norm = (val - k.min) / (k.max - k.min);
    const deg = -135 + norm * 270;
    const dial = h('div.dub-dial', {
      title: `${k.label}: ${k.fmt(val)} · Drag vertically · Double-click to reset · Right-click for Advanced & Presets`,
      onpointerdown: (e) => {
        if (e.button !== 0) return;
        e.preventDefault();
        const startY = e.clientY;
        const startVal = +state[k.id] || 0;
        const move = (ev) => {
          const sens = ev.shiftKey ? 0.0018 : 0.0055;
          const next = clamp(startVal + (startY - ev.clientY) * sens, lim.min, lim.max);
          state[k.id] = +next.toFixed(2);
          pushState();
          render();
        };
        const up = () => { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); };
        window.addEventListener('pointermove', move);
        window.addEventListener('pointerup', up);
      },
      ondblclick: (e) => {
        e.stopPropagation();
        const def = DEFAULTS[k.id] ?? 0;
        state[k.id] = clamp(def, lim.min, lim.max);
        pushState();
        render();
      },
    },
      h('div.dub-dial-ring', { style: { '--deg': deg + 'deg', '--norm': String(norm), '--min-n': String(lim.min), '--max-n': String(lim.max) } },
        h('div.dub-dial-needle', null)));
    return dial;
  }

  async function setEnabled(on) {
    const next = on == null ? !state.enabled : !!on;
    state.enabled = next;
    if (next) {
      await disableAllDubstepPlugins();
      await attachToEngine();
      if (state.connected && mcpAlive() && link.trackId != null && link.pluginIndex != null) {
        try { await HX.mcp.call('plugin_set_enabled', { id: link.trackId, pluginIndex: link.pluginIndex, enabled: true }); } catch (_) {}
        await pushState();
      }
      const tr = busTrack(state.bus);
      if (HX.toast) HX.toast(`Dubstep Mode ON (${tr ? tr.name : state.bus})`, 2000);
    } else {
      await restoreBypassedOthers();
      if (HX.toast) HX.toast('Dubstep Mode OFF (all instances bypassed)', 1600);
    }
    render();
  }

  /* ── Live beat ticker (visual only; the rhythm itself is played by the plug-in's Pattern) ── */
  function startBeatLoop() {
    if (rafId) return;
    let lastTs = performance.now();
    const tick = (ts) => {
      rafId = requestAnimationFrame(tick);
      if (!(HX.S && HX.S.ui && HX.S.ui.view === 'dj' && HX.djRackMode === 'dubstep')) return;
      const dt = Math.min(0.1, (ts - lastTs) / 1000);
      lastTs = ts;
      const bpm = (sess() && sess().bpm) || state.bpm || 140;
      const playing = !!(HX.S && HX.S.transport && HX.S.transport.playing);
      if (playing && HX.S.transport && Number.isFinite(HX.S.transport.beat)) {
        state._liveBeat = HX.S.transport.beat;
      } else {
        state._liveBeat = (state._liveBeat + dt * (bpm / 60)) % 64;
      }
      const badge = document.getElementById('dubLiveDiv');
      if (badge) badge.textContent = state.auto_pump ? state.pattern : state.wobble_div;
      const beatNum = Math.floor(((state._liveBeat % 4) + 4) % 4) + 1;
      for (let b = 1; b <= 4; b++) {
        const el = document.getElementById('dubBeat_' + b);
        if (el) el.classList.toggle('active', b === beatNum);
      }
    };
    rafId = requestAnimationFrame(tick);
  }

  /* ── Small controls (sliders and selects) bound to state keys ── */
  function ctlSlider(c) {
    const h = HX.h;
    const fmt = () => `${c.label} ${Math.round((+state[c.key] || 0) * 100)}%`;
    const span = h('span', null, fmt());
    return h('label.dub-mini-fader', { title: c.tip || c.label },
      span,
      h('input', {
        type: 'range', min: '0', max: '1', step: '0.01', value: String(+state[c.key] || 0),
        oninput: (e) => { state[c.key] = +e.target.value; span.textContent = fmt(); pushState(); },
      }));
  }

  function ctlSelect(c) {
    const h = HX.h;
    return h('select.dj-preset-sel', {
      id: c.id, title: c.label, 'aria-label': c.label,
      onchange: (e) => {
        const o = c.opts[e.target.selectedIndex];
        state[c.key] = o ? o.id : state[c.key];
        pushState(); render();
      },
    }, c.opts.map(o => h('option', { value: String(o.id), selected: state[c.key] === o.id }, c.id ? o.label : `${c.label}: ${o.label}`)));
  }

  let _hostRoot = null;
  let _onSwitchToDj = null;

  /* ── Main Render ── */
  function render() {
    const root = _hostRoot || document.getElementById('viewDj');
    if (!root || !HX.h || HX.djRackMode !== 'dubstep') return;
    const h = HX.h;

    const modeSeg = h('div.dj-mode-seg', { role: 'group', 'aria-label': 'DJ Rack Mode' },
      h('button#djModeBtnDj', {
        type: 'button',
        onclick: () => { restoreBypassedOthers(); if (_onSwitchToDj) _onSwitchToDj('dj'); },
      }, 'DJ'),
      h('button#djModeBtnDubstep', {
        type: 'button',
        class: 'active',
        'aria-pressed': 'true',
      }, '⚡ Dubstep'));

    const topBar = h('div.dj-top.dub-top', null,
      h('div.dj-top-left', null,
        modeSeg,
        h('button', {
          id: 'dubPowerToggle',
          type: 'button',
          class: 'dj-power-btn' + (state.enabled ? ' on' : ''),
          'aria-pressed': String(!!state.enabled),
          title: state.enabled ? 'Dubstep Mode is ON — click to bypass and save CPU' : 'Dubstep Mode is OFF by default — click to enable Dubstep FX',
          onclick: () => setEnabled(!state.enabled),
        }, h('span.dj-power-dot', { 'aria-hidden': 'true' }), state.enabled ? 'Dubstep: ON' : 'Dubstep: OFF'),
        h('span.dj-title.dub-title', null, 'Dubstep Mode'),
        h('span', {
          class: 'dub-status ' + (state.enabled && state.connected ? 'on' : ''),
          style: { cursor: state.connected ? 'default' : 'pointer' },
          title: !state.enabled ? 'Turn Dubstep ON to link HypnoMix Dubstep to the live engine' : (state.connected ? `Connected to ${PLUGIN_NAME}` : 'Click to link HypnoMix Dubstep to the live engine'),
          onclick: () => { if (!state.enabled) setEnabled(true); else if (!state.connected) attachToEngine(); },
        }, !state.enabled ? 'Bypassed (OFF)' : (state.connected ? `Linked · ${link.trackName || state.bus}` : 'Click to Link Engine')),
        h('select.dj-preset-sel', {
          id: 'dubPresetSel',
          'aria-label': 'Dubstep Preset',
          onchange: (e) => applyPreset(e.target.value),
        }, PRESETS.map(p => h('option', { value: p.id, selected: state.preset === p.id }, p.label))),
        h('select.dj-bus-sel', {
          id: 'dubBusSel',
          'aria-label': 'Target Bus',
          onchange: async (e) => {
            state.bus = e.target.value;
            await disableAllDubstepPlugins();
            if (state.enabled) await attachToEngine();
            render();
          },
        }, [
          h('option', { value: 'master', selected: state.bus === 'master' }, 'Bus: Master'),
          h('option', { value: 'bass',   selected: state.bus === 'bass' },   'Bus: Bass'),
          h('option', { value: 'drums',  selected: state.bus === 'drums' },  'Bus: Drums'),
          h('option', { value: 'music',  selected: state.bus === 'music' },  'Bus: Music'),
        ])),
      h('div.dj-top-right', null,
        h('div.dub-beat-strip', { title: 'Live beat in the bar, and the rhythm pattern playing' },
          h('span.dub-beat-dot#dubBeat_1', null, '1'),
          h('span.dub-beat-dot#dubBeat_2', null, '2'),
          h('span.dub-beat-dot#dubBeat_3', null, '3'),
          h('span.dub-beat-dot.last#dubBeat_4', null, '4'),
          h('span.dub-live-div.mono#dubLiveDiv', null, state.auto_pump ? state.pattern : state.wobble_div)),
        h('button.dj-keeplows', {
          type: 'button',
          onclick: () => applyPreset('instant_dubstep'),
          title: 'Go back to the Instant Dubstep preset',
        }, 'Instant Dubstep'),
        h('button.dj-keeplows', {
          type: 'button',
          onclick: () => setEnabled(false),
          title: 'Bypass all Dubstep FX',
        }, 'Bypass')));

    const applyBar = h('div.dub-subbar', null,
      h('div.dub-subbar-grp', null,
        h('span.dub-subbar-lbl', { title: 'Which part of the song the effect works on' }, 'Apply To:'),
        ...APPLY_TARGETS.map(t => h('button', {
          type: 'button',
          class: 'dub-pill' + (state.apply_to === t.id ? ' on' : ''),
          onclick: () => { state.apply_to = t.id; pushState(); render(); },
        }, t.label))),
      h('div.dub-subbar-grp', null,
        h('span.dub-subbar-lbl', null, `Mono Sub Split: ${Math.round(state.sub_split_hz)} Hz`),
        h('input.dub-sub-rng', {
          type: 'range', min: '70', max: '200', step: '5', value: String(state.sub_split_hz),
          oninput: (e) => { state.sub_split_hz = +e.target.value; pushState(); render(); },
        })),
      h('div.dub-subbar-grp', null,
        h('span.dub-subbar-lbl', null, 'Master:'),
        ctlSlider({ key: 'sub_weight', label: 'Sub', tip: 'How much clean sub-bass is added underneath' }),
        ctlSlider({ key: 'width', label: 'Width', tip: 'Stereo width of the growl' }),
        ctlSlider({ key: 'mix', label: 'Mix', tip: 'Dry / wet: 0% is the untouched track, 100% is all effect' })));

    const rhythmBar = h('div.dub-subbar', null,
      h('div.dub-subbar-grp', null,
        h('button', {
          id: 'dubAutoToggle',
          type: 'button',
          class: 'dj-keeplows' + (state.auto_pump ? ' on' : ''),
          'aria-pressed': String(!!state.auto_pump),
          title: 'Plays the chosen rhythm pattern. Off = a steady wobble at the Wobble rate.',
          onclick: () => { state.auto_pump = !state.auto_pump; pushState(); render(); },
        }, state.auto_pump ? 'Pattern: ON' : 'Pattern: OFF'),
        h('span.dub-subbar-lbl', { title: 'The rhythm the bass plays: which notes wobble, how fast, and where the fills land' }, 'Pattern:'),
        ctlSelect({ key: 'pattern', id: 'dubPatternSel', label: 'Pattern', opts: PATTERN_NAMES.map(n => ({ id: n, label: n })) })),
      h('div.dub-subbar-grp', null,
        ctlSlider({ key: 'fill_push', label: 'Fill Push', tip: 'How hard the last beats of a phrase push into the next one' }),
        ctlSlider({ key: 'gate_depth', label: 'Gate Depth', tip: 'How much the pattern chops the sound between notes (0% = smooth, 100% = fully cut)' })),
      h('div.dub-subbar-grp', null,
        h('span.dub-subbar-lbl', { title: 'Auto picks half-time or normal from the song tempo' }, 'Tempo Feel:'),
        ctlSelect({ key: 'feel', label: 'Tempo Feel', opts: FEELS.map((f, i) => ({ id: f, label: FEEL_LABELS[i] })) })),
      h('div.dub-subbar-grp', null,
        h('span.dub-subbar-lbl', { title: 'Follow Chords moves the bass to each new chord. Follow Bass Line copies every bass note. Key Note stays on the note your song sits on most.' }, 'Note Follow:'),
        ctlSelect({ key: 'follow', label: 'Note Follow', opts: FOLLOWS.map((f, i) => ({ id: f, label: FOLLOW_LABELS[i] })) })),
      h('div.dub-subbar-grp', null,
        h('span.dub-subbar-lbl', { title: 'Auto listens to the song. Pick a note to hold the bass on it.' }, 'Root Note:'),
        ctlSelect({ key: 'root', label: 'Root Note', opts: ROOTS.map(r => ({ id: r, label: r === 'auto' ? 'Auto' : r })) })));

    const synthPanel = h('div.dj-panel.dub-group-panel', null,
      h('h3', null,
        h('span', null, 'Synth'),
        h('span.dj-hint', null, 'A synth voice that follows the bass notes and is blended in with the track')),
      h('div.dub-group-row', { style: { display: 'flex', flexWrap: 'wrap', gap: '10px 16px', alignItems: 'center', marginTop: '8px' } },
        ctlSlider({ key: 'synth', label: 'Synth Blend', tip: 'How much of the synth is mixed in' }),
        ctlSelect({ key: 'wave', label: 'Synth Wave', opts: WAVES.map((w, i) => ({ id: w, label: WAVE_LABELS[i] })) }),
        ctlSlider({ key: 'detune', label: 'Detune', tip: 'Spreads the synth voices apart for a thicker, wider sound' }),
        ctlSlider({ key: 'fm', label: 'FM / Mod', tip: 'Adds metallic, barking harmonics' }),
        ctlSelect({ key: 'octave', label: 'Synth Octave', numeric: true, opts: OCTAVES.map((o, i) => ({ id: o, label: OCTAVE_LABELS[i] })) }),
        ctlSelect({ key: 'filter', label: 'Filter Mode', opts: FILTERS.map((f, i) => ({ id: f, label: FILTER_LABELS[i] })) }),
        ctlSlider({ key: 'dive', label: 'Pitch Dive', tip: 'Each note starts high and drops into place' }),
        ctlSlider({ key: 'bite', label: 'Bite', tip: 'Sharpness at the start of each note' }),
        ctlSlider({ key: 'room', label: 'Vocal Room', tip: 'Holds the bass under the song where the singer sits, so the voice stays clear (0% = off)' }),
        ctlSlider({ key: 'replace', label: 'Replace Bass', tip: 'How much of the original bass is swapped out for the synth' }),
        ctlSlider({ key: 'level', label: 'Bass Level', tip: 'Overall loudness of the bass after processing' })));

    const voiceBPanel = h('div.dj-panel.dub-group-panel', null,
      h('h3', null,
        h('span', null, 'Voice B (answer)'),
        h('span.dj-hint', null, 'The second voice that answers the first in the pattern')),
      h('div.dub-group-row', { style: { display: 'flex', flexWrap: 'wrap', gap: '10px 16px', alignItems: 'center', marginTop: '8px' } },
        ctlSelect({ key: 'b_wave', label: 'Voice B Wave', opts: B_WAVES.map((w, i) => ({ id: w, label: B_WAVE_LABELS[i] })) }),
        ctlSlider({ key: 'b_vowel', label: 'Voice B Vowel', tip: 'Vowel sound (Oo to Ee) of the answering voice' }),
        ctlSelect({ key: 'b_pitch', label: 'Voice B Pitch', opts: B_PITCHES.map((w, i) => ({ id: w, label: B_PITCH_LABELS[i] })) }),
        ctlSlider({ key: 'b_tone', label: 'Voice B Tone', tip: 'Dark to bright tone of the answering voice' })));

    const knobsPanel = h('div.dj-panel.dub-knobs-panel', null,
      h('h3', null,
        h('span', null, 'Dubstep Effects Chain (Sub-Split → Grit → Wobble → Formant → Comb/Disperser → OTT → Half-Time)'),
        h('span.dj-hint', null, 'Click ⚙ or right-click any knob for Advanced Settings & Presets')),
      h('div.dub-knobs-grid', null, KNOBS.map(k => {
        const on = isKnobEnabled(k.id);
        const gearBtn = h('button.dj-knob-edit.dub-knob-gear', {
          type: 'button',
          title: `${k.label} Advanced Settings & Presets`,
          'aria-label': `${k.label} Advanced Settings`,
          onclick: (e) => { e.stopPropagation(); openKnobAdv(k, gearBtn); },
        }, '⚙');
        return h('div', {
          class: 'dj-knob dub-knob' + (!on ? ' knob-off' : ''),
          'data-dub-knob': k.id,
          oncontextmenu: (e) => { e.preventDefault(); openKnobAdv(k, e.currentTarget); },
        },
          h('div.dj-knob-head', null,
            h('span.dj-knob-name', null, k.label),
            h('span.dj-knob-val', null, k.fmt(state[k.id])),
            gearBtn),
          h('div.dj-knob-toggles', null,
            h('button', {
              type: 'button',
              class: 'dj-knob-onoff' + (on ? ' on' : ''),
              onclick: () => { state.enabledKnobs[k.id] = !on; pushState(); render(); },
            }, on ? 'On' : 'Off')),
          makeKnobDial(k),
          k.hasSync ? h('div.dub-sync-badge', null, state[k.syncKey]) : null);
      })));

    const padsPanel = h('div.dj-panel.dub-pads-panel', null,
      h('h3', null,
        h('span', null, 'Dubstep Drop & Fill Pads (Hold or Keys 1–8)'),
        h('span.dj-hint', null, 'Momentary performance FX — snaps cleanly back on release')),
      h('div.dj-pads', null, PADS.map(p =>
        h('button', {
          type: 'button',
          class: 'dj-pad dub-pad' + (state.activePads[p.id] ? ' held' : ''),
          onpointerdown: (e) => { e.preventDefault(); engagePad(p, true); },
          onpointerup: () => engagePad(p, false),
          onpointerleave: () => { if (state.activePads[p.id]) engagePad(p, false); },
        },
          h('span.dub-pad-key', null, p.key),
          h('span.dub-pad-lbl', null, p.label)))));

    root.replaceChildren(h('div.dub-wrap', null, topBar, applyBar, rhythmBar, knobsPanel, synthPanel, voiceBPanel, padsPanel));
  }

  // Keyboard 1-8 momentary pads when in Dubstep Mode inside DJ Mode
  window.addEventListener('keydown', (e) => {
    if (!(HX.S && HX.S.ui && HX.S.ui.view === 'dj' && HX.djRackMode === 'dubstep')) return;
    if (e.repeat || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.target && /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
    const p = PADS.find(x => x.key === e.key);
    if (p) { e.preventDefault(); engagePad(p, true); }
  });
  window.addEventListener('keyup', (e) => {
    if (!(HX.S && HX.S.ui && HX.S.ui.view === 'dj' && HX.djRackMode === 'dubstep')) return;
    const p = PADS.find(x => x.key === e.key);
    if (p && state.activePads[p.id]) engagePad(p, false);
  });

  let _lastSessionId = null;

  function renderInto(rootEl, onSwitchToDj) {
    _hostRoot = rootEl;
    _onSwitchToDj = onSwitchToDj || null;
    startBeatLoop();
    render();
    if (state.enabled && !state.connected && mcpAlive()) attachToEngine();
  }

  if (typeof HX.on === 'function') {
    HX.on('live', () => { if (HX.djRackMode === 'dubstep' && state.enabled && mcpAlive() && !state.connected) attachToEngine(); });
    HX.on('session', () => {
      const s = sess();
      const sid = s && (s.id || s.name || s.path || null);
      if (sid && _lastSessionId && sid !== _lastSessionId) {
        state.enabled = false;
        state.connected = false;
        link.trackId = null;
        link.pluginIndex = null;
      }
      if (sid) _lastSessionId = sid;
      if (HX.djRackMode === 'dubstep' && state.enabled && mcpAlive()) attachToEngine();
    });
  }

  HX.dubstep = {
    state,
    presets: PRESETS,
    knobs: KNOBS,
    render,
    renderInto,
    applyPreset,
    attachToEngine,
    setEnabled,
    portsFromCfg,
    buildPortValues,
    normalizeState,
    openKnobAdv,
    closeAdvPop,
    setKnobLimits,
  };
  HX.renderDubstep = render;
})();
