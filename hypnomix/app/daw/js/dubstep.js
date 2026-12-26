/* HypnoDAW — Dubstep Mode (HypnoMix Dubstep live performance & sound-design rack)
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
  const FILTERS = ['lp', 'bp', 'notch'];
  const FILTER_LABELS = ['Low-Pass 24', 'Band-Pass', 'Notch Phaser'];
  const FEELS = ['auto', 'half', 'normal', 'double'];
  const FEEL_LABELS = ['Auto', 'Half', 'Normal', 'Double'];
  const B_FILTERS = ['same'].concat(FILTERS);
  const B_FILTER_LABELS = ['Same'].concat(FILTER_LABELS);
  const ANSWERS = ['pattern', 'off', 'half', 'bar', 'two_bars'];
  const ANSWER_LABELS = ['As in Pattern', 'Off', 'Every Half Bar', 'Every Bar', 'Every Two Bars'];

  // PRESETS-BEGIN (generated: scratch/dubstep-v5/gen_js_presets.py)
  const DEFAULTS = {
    wobble: 0.8, wobble_div: '1/8', wobble_res: 0.5, formant: 0.45, vowel: 0.4,
    grit: 0.4, comb: 0, disperser: 0, ott: 0.5, pump: 0.45,
    chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
    mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'tube',
    comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
    auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Call & Response',
    harmonics: 0.6, b_vowel: 0.8, b_tone: 0.5, b_filter: 'bp', filter: 'lp',
    replace: 0.6, level: 0.5, bite: 0.45, room: 0.6, answer: 'pattern',
  };
  const PRESETS = HX.DUBSTEP_PRESETS = [
    {
      id: 'instant_dubstep',
      label: 'Instant Dubstep',
      desc: 'an all-round dubstep treatment of the song\'s own bass: slow swelling growls answered by brighter, faster bites, clear call and response',
      cfg: {
        wobble: 0.85, wobble_div: '1/8', wobble_res: 0.33, formant: 0.55, vowel: 0.35,
        grit: 0.55, comb: 0, disperser: 0, ott: 0.55, pump: 0.4,
        chop: 0, dub_delay: 0.16, cavern: 0, width: 0.35, sub_weight: 0.55,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'tube',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Call & Response',
        harmonics: 0.6, b_vowel: 0.8, b_tone: 0.6, b_filter: 'bp', filter: 'lp',
        replace: 0.7, level: 0.5, bite: 0.7, room: 0.6, answer: 'pattern',
      },
    },
    {
      id: 'classic_wobble',
      label: 'Classic Wobble (2010)',
      desc: 'the classic 2009-2011 UK wobble: the song\'s bass through a round low-pass filter that opens and closes in sync, the wobble rate switching between 1/4, 1/8 and triplets, with a brighter answer every other bar',
      cfg: {
        wobble: 0.92, wobble_div: '1/4', wobble_res: 0.5, formant: 0.12, vowel: 0.4,
        grit: 0.45, comb: 0, disperser: 0, ott: 0.35, pump: 0.3,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.6,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'sine', grit_mode: 'tube',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Rate Climber',
        harmonics: 0.6, b_vowel: 0.6, b_tone: 0.6, b_filter: 'bp', filter: 'lp',
        replace: 0.75, level: 0.5, bite: 0.6, room: 0.6, answer: 'bar',
      },
    },
    {
      id: 'halftime_wub',
      label: 'Half-Time Wub',
      desc: 'a heavy half-time \'wub wub\': one long wobble per bar with a snappy saw-down filter, answered by a brighter band-pass bar',
      cfg: {
        wobble: 0.9, wobble_div: '1/8', wobble_res: 0.37, formant: 0.3, vowel: 0.3,
        grit: 0.55, comb: 0, disperser: 0, ott: 0.5, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'tube',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Half-Time Wob',
        harmonics: 0.6, b_vowel: 0.75, b_tone: 0.6, b_filter: 'bp', filter: 'lp',
        replace: 0.75, level: 0.5, bite: 0.65, room: 0.6, answer: 'bar',
      },
    },
    {
      id: 'talking_growl',
      label: 'Talking Growl (Bitcrushed)',
      desc: 'a talking growl: the song\'s bass driven hard and pushed through vowel filters that change on every note, with a bright bit-crushed edge',
      cfg: {
        wobble: 0.75, wobble_div: '1/8', wobble_res: 0.36, formant: 0.85, vowel: 0.5,
        grit: 0.55, comb: 0, disperser: 0.3, ott: 0.7, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'bitcrush',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.85, feel: 'auto', pattern: 'Talking',
        harmonics: 0.75, b_vowel: 0.9, b_tone: 0.7, b_filter: 'bp', filter: 'lp',
        replace: 0.8, level: 0.5, bite: 0.8, room: 0.6, answer: 'pattern',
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
        harmonics: 0.6, b_vowel: 0.8, b_tone: 0.6, b_filter: 'lp', filter: 'bp',
        replace: 0.8, level: 0.42, bite: 0.7, room: 0.6, answer: 'pattern',
      },
    },
    {
      id: 'vowel_wow',
      label: 'Vowel Bass (Wow and Yah)',
      desc: 'a vowel bass saying \'wow\' and \'yah\': vowels stepping between notes, low calls and higher answers',
      cfg: {
        wobble: 0.55, wobble_div: '1/8', wobble_res: 0.3, formant: 0.9, vowel: 0.3,
        grit: 0.4, comb: 0, disperser: 0, ott: 0.5, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'tube',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.8, feel: 'auto', pattern: 'Wow Chords',
        harmonics: 0.8, b_vowel: 0.85, b_tone: 0.6, b_filter: 'bp', filter: 'lp',
        replace: 0.8, level: 0.42, bite: 0.65, room: 0.6, answer: 'pattern',
      },
    },
    {
      id: 'robot_growl',
      label: 'Robot Growl (Folded)',
      desc: 'a robotic growl: the song\'s bass folded and phased with notch filters, mechanical and constantly shifting, triplet bites',
      cfg: {
        wobble: 0.85, wobble_div: '1/8T', wobble_res: 0.39, formant: 0.45, vowel: 0.55,
        grit: 0.6, comb: 0.3, disperser: 0, ott: 0.75, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'hard',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Call & Response',
        harmonics: 0.75, b_vowel: 0.8, b_tone: 0.85, b_filter: 'bp', filter: 'notch',
        replace: 0.85, level: 0.5, bite: 0.8, room: 0.6, answer: 'pattern',
      },
    },
    {
      id: 'bass_cannon',
      label: 'Bass Cannon',
      desc: 'a \'bass cannon\': huge bright blasts that hold for a long time, then punchy quarter-note shots, the answer bar in a different filter',
      cfg: {
        wobble: 0.7, wobble_div: '1/8', wobble_res: 0.45, formant: 0.2, vowel: 0.4,
        grit: 0.45, comb: 0, disperser: 0, ott: 0.45, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0.1, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'tube',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Bass Cannon',
        harmonics: 0.8, b_vowel: 0.9, b_tone: 0.6, b_filter: 'bp', filter: 'lp',
        replace: 0.85, level: 0.5, bite: 0.85, room: 0.6, answer: 'bar',
      },
    },
    {
      id: 'neuro_reese',
      label: 'Neuro Reese',
      desc: 'a neuro-style bass: slow phaser/notch sweeps moving through the song\'s bass, dark and menacing, long evolving notes with a band-pass answer',
      cfg: {
        wobble: 0.9, wobble_div: '1/8', wobble_res: 0.36, formant: 0.25, vowel: 0.4,
        grit: 0.5, comb: 0, disperser: 0.4, ott: 0.6, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.8, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'wavefold',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Drawn Sweeps',
        harmonics: 0.6, b_vowel: 0.8, b_tone: 0.6, b_filter: 'bp', filter: 'notch',
        replace: 0.85, level: 0.5, bite: 0.7, room: 0.6, answer: 'bar',
      },
    },
    {
      id: 'neuro_stabs',
      label: 'Neuro Stabs',
      desc: 'tight syncopated neurofunk stabs: short 1/16-note cuts of the song\'s bass with notch filtering, funky and precise',
      cfg: {
        wobble: 0.8, wobble_div: '1/8', wobble_res: 0.36, formant: 0.3, vowel: 0.4,
        grit: 0.6, comb: 0, disperser: 0, ott: 0.7, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'hard',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.9, feel: 'auto', pattern: 'Neuro Stabs',
        harmonics: 0.6, b_vowel: 0.8, b_tone: 0.7, b_filter: 'bp', filter: 'notch',
        replace: 0.85, level: 0.5, bite: 0.75, room: 0.6, answer: 'pattern',
      },
    },
    {
      id: 'riddim_quarters',
      label: 'Riddim Quarters',
      desc: 'riddim dubstep: one repetitive, plucky, metallic hit on every quarter note with lots of space between hits and a wet \'laser\' attack',
      cfg: {
        wobble: 0.85, wobble_div: '1/8', wobble_res: 0.39, formant: 0.35, vowel: 0.3,
        grit: 0.55, comb: 0.45, disperser: 0.7, ott: 0.6, pump: 0.2,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'hard',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.92, feel: 'auto', pattern: 'Riddim Quarters',
        harmonics: 0.8, b_vowel: 0.9, b_tone: 0.6, b_filter: 'bp', filter: 'lp',
        replace: 0.9, level: 0.5, bite: 0.75, room: 0.6, answer: 'pattern',
      },
    },
    {
      id: 'riddim_chops',
      label: 'Riddim Chops (3-3-2)',
      desc: 'riddim dubstep with dotted-eighth 3-3-2 chops: short gritty hits in a syncopated pattern, bass dropping out for the snare',
      cfg: {
        wobble: 0.85, wobble_div: '1/8', wobble_res: 0.36, formant: 0.4, vowel: 0.4,
        grit: 0.5, comb: 0.3, disperser: 0.5, ott: 0.6, pump: 0.2,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'hard',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.92, feel: 'auto', pattern: 'Riddim 3-3-2',
        harmonics: 0.75, b_vowel: 0.8, b_tone: 0.6, b_filter: 'bp', filter: 'lp',
        replace: 0.9, level: 0.5, bite: 0.72, room: 0.6, answer: 'pattern',
      },
    },
    {
      id: 'wonky_triplets',
      label: 'Wonky Triplet Riddim',
      desc: 'wonky / swung riddim: triplet-feel hits in pairs with gaps, playful and bouncy, alternate hits brighter',
      cfg: {
        wobble: 0.8, wobble_div: '1/8', wobble_res: 0.42, formant: 0.3, vowel: 0.4,
        grit: 0.5, comb: 0.5, disperser: 0, ott: 0.55, pump: 0.2,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'tube',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.92, feel: 'auto', pattern: 'Riddim Triplet Swing',
        harmonics: 0.8, b_vowel: 0.8, b_tone: 0.6, b_filter: 'bp', filter: 'lp',
        replace: 0.9, level: 0.5, bite: 0.72, room: 0.6, answer: 'pattern',
      },
    },
    {
      id: 'tearout',
      label: 'Tearout Stutter',
      desc: 'tearout / deathstep: extremely aggressive, dense, metallic wave-folded growls in fast 1/16 stutters with screeching fills',
      cfg: {
        wobble: 0.8, wobble_div: '1/8', wobble_res: 0.36, formant: 0.4, vowel: 0.4,
        grit: 0.75, comb: 0.25, disperser: 0, ott: 0.85, pump: 0.3,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'wavefold',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.9, feel: 'auto', pattern: 'Tearout Stutter',
        harmonics: 0.75, b_vowel: 0.8, b_tone: 0.9, b_filter: 'bp', filter: 'lp',
        replace: 0.9, level: 0.5, bite: 0.88, room: 0.6, answer: 'pattern',
      },
    },
    {
      id: 'machine_gun',
      label: 'Machine Gun',
      desc: 'a machine-gun bass: a held growl followed by rapid-fire 1/16 gated bursts where alternate hits are brighter, the next bar answers in another filter',
      cfg: {
        wobble: 0.8, wobble_div: '1/8', wobble_res: 0.36, formant: 0.35, vowel: 0.4,
        grit: 0.6, comb: 0, disperser: 0, ott: 0.8, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'hard',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.95, feel: 'auto', pattern: 'Machine Gun',
        harmonics: 0.75, b_vowel: 0.8, b_tone: 0.8, b_filter: 'bp', filter: 'lp',
        replace: 0.9, level: 0.5, bite: 0.8, room: 0.6, answer: 'bar',
      },
    },
    {
      id: 'color_bass',
      label: 'Color Bass',
      desc: 'color bass: a bright, shimmering bass where tuned comb resonators make the growl ring, colourful rather than dark',
      cfg: {
        wobble: 0.65, wobble_div: '1/8', wobble_res: 0.3, formant: 0.3, vowel: 0.6,
        grit: 0.28, comb: 0.85, disperser: 0.8, ott: 0.6, pump: 0.45,
        chop: 0, dub_delay: 0.25, cavern: 0.2, width: 0.6, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'ramp_up', grit_mode: 'tube',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Call & Response',
        harmonics: 0.6, b_vowel: 0.8, b_tone: 0.7, b_filter: 'bp', filter: 'lp',
        replace: 0.8, level: 0.5, bite: 0.85, room: 0.6, answer: 'pattern',
      },
    },
    {
      id: 'deep_140',
      label: 'Deep 140 Sub',
      desc: 'deep UK 140 / dungeon dubstep: sparse, dark and sub-heavy; the song\'s bass swells slowly with lots of space and dub delay, almost no distortion',
      cfg: {
        wobble: 0.8, wobble_div: '1/8', wobble_res: 0.24, formant: 0.1, vowel: 0.4,
        grit: 0.3, comb: 0, disperser: 0, ott: 0.15, pump: 0.3,
        chop: 0, dub_delay: 0.4, cavern: 0.15, width: 0.15, sub_weight: 0.85,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'sine', grit_mode: 'tube',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.5,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.8, feel: 'auto', pattern: 'Dungeon 140',
        harmonics: 0.25, b_vowel: 0.8, b_tone: 0.6, b_filter: 'bp', filter: 'lp',
        replace: 0.6, level: 0.5, bite: 0.2, room: 0.6, answer: 'two_bars',
      },
    },
    {
      id: 'melodic_bass',
      label: 'Melodic Bass (Vocal Safe)',
      desc: 'melodic dubstep: a smooth bass that swells once per bar with a half-time pump, never harsh, vocals stay clear',
      cfg: {
        wobble: 0.55, wobble_div: '1/8', wobble_res: 0.21, formant: 0.08, vowel: 0.4,
        grit: 0.22, comb: 0, disperser: 0, ott: 0.3, pump: 0.65,
        chop: 0, dub_delay: 0.14, cavern: 0.2, width: 0.9, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'tube',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.0, feel: 'auto', pattern: 'Melodic Swell',
        harmonics: 0.6, b_vowel: 0.8, b_tone: 0.6, b_filter: 'bp', filter: 'lp',
        replace: 0.5, level: 0.5, bite: 0.72, room: 0.6, answer: 'two_bars',
      },
    },
    {
      id: 'growl_screech',
      label: 'Growl & Screech',
      desc: 'call and response between a low growl and a bright screech, like a monster answering itself',
      cfg: {
        wobble: 0.85, wobble_div: '1/8', wobble_res: 0.36, formant: 0.6, vowel: 0.35,
        grit: 0.5, comb: 0.2, disperser: 0, ott: 0.7, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'wavefold',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.85, feel: 'auto', pattern: 'Growl / Screech',
        harmonics: 0.75, b_vowel: 0.9, b_tone: 0.8, b_filter: 'bp', filter: 'lp',
        replace: 0.85, level: 0.5, bite: 0.8, room: 0.6, answer: 'pattern',
      },
    },
    {
      id: 'laser_zaps',
      label: 'Laser Zaps',
      desc: 'laser / zap bass: running 1/8 notes where every note starts with a liquid dispersed \'pew\' attack',
      cfg: {
        wobble: 0.75, wobble_div: '1/8', wobble_res: 0.36, formant: 0.25, vowel: 0.4,
        grit: 0.4, comb: 0.4, disperser: 1.0, ott: 0.6, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'hard',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.9, feel: 'auto', pattern: 'Roller',
        harmonics: 0.6, b_vowel: 0.8, b_tone: 0.6, b_filter: 'bp', filter: 'lp',
        replace: 0.85, level: 0.5, bite: 0.8, room: 0.6, answer: 'pattern',
      },
    },
    {
      id: 'donk',
      label: 'Donk / Wooden Bass',
      desc: 'a donk / hollow bass: percussive, woody \'plonk\' notes made by a very resonant band-pass, bouncy',
      cfg: {
        wobble: 0.75, wobble_div: '1/8', wobble_res: 0.6, formant: 0.0, vowel: 0.4,
        grit: 0.2, comb: 0, disperser: 0, ott: 0.4, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'tube',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.9, feel: 'auto', pattern: 'Roller',
        harmonics: 0.8, b_vowel: 0.8, b_tone: 0.6, b_filter: 'lp', filter: 'bp',
        replace: 0.85, level: 0.42, bite: 0.5, room: 0.6, answer: 'pattern',
      },
    },
    {
      id: 'drop_builder',
      label: 'Drop Builder',
      desc: 'a sustained 1/8 wobble that cuts to silence in bar 4 and then stutters and brightens into the next phrase (a classic drop fill)',
      cfg: {
        wobble: 0.85, wobble_div: '1/8', wobble_res: 0.36, formant: 0.4, vowel: 0.4,
        grit: 0.55, comb: 0, disperser: 0, ott: 0.55, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'tube',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Drop Fill',
        harmonics: 0.6, b_vowel: 0.8, b_tone: 0.8, b_filter: 'bp', filter: 'lp',
        replace: 0.8, level: 0.5, bite: 0.7, room: 0.6, answer: 'bar',
      },
    },
    {
      id: 'steady_wobble',
      label: 'Steady Wobble',
      desc: 'a steady 1/8-note saw-down wobble that just keeps wobbling, answered by a brighter band-pass voice every two bars',
      cfg: {
        wobble: 0.85, wobble_div: '1/8', wobble_res: 0.33, formant: 0.45, vowel: 0.4,
        grit: 0.52, comb: 0, disperser: 0, ott: 0.5, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'tube',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Steady',
        harmonics: 0.6, b_vowel: 0.8, b_tone: 0.6, b_filter: 'bp', filter: 'lp',
        replace: 0.75, level: 0.5, bite: 0.68, room: 0.6, answer: 'two_bars',
      },
    },
    {
      id: 'bright_steady_wobble',
      label: 'Steady Wobble (Bright)',
      desc: 'a brighter, more forward version of this preset: a steady 1/8-note saw-down wobble that just keeps wobbling, answered by a brighter band-pass voice every two bars',
      cfg: {
        wobble: 0.993, wobble_div: '1/8', wobble_res: 0.613, formant: 0.732, vowel: 0.553,
        grit: 0.605, comb: 0.382, disperser: 0.674, ott: 0.306, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.136, sub_weight: 0.597,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'ramp_up', grit_mode: 'bitcrush',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.372, feel: 'auto', pattern: 'Steady',
        harmonics: 0.6, b_vowel: 0.64, b_tone: 0.367, b_filter: 'lp', filter: 'bp',
        replace: 0.665, level: 0.689, bite: 0.475, room: 0.6, answer: 'two_bars',
      },
    },
    {
      id: 'bright_yoi_bass',
      label: 'Yoi Bass (Bright)',
      desc: 'a brighter, more forward version of this preset: the dubstep \'yoi\' / \'yoy\' bass: every note sweeps its vowel upward like the word \'yoi\', bouncy and nasal',
      cfg: {
        wobble: 0.527, wobble_div: '1/8', wobble_res: 0.311, formant: 0.839, vowel: 0.183,
        grit: 0.871, comb: 0.542, disperser: 0.704, ott: 0.717, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.667, sub_weight: 0.816,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'hard',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.421, feel: 'auto', pattern: 'Yoi Bounce',
        harmonics: 0.6, b_vowel: 0.74, b_tone: 0.423, b_filter: 'bp', filter: 'lp',
        replace: 0.772, level: 0.735, bite: 0.823, room: 0.6, answer: 'pattern',
      },
    },
    {
      id: 'bright_vowel_wow',
      label: 'Vowel Bass (Wow and Yah) (Bright)',
      desc: 'a brighter, more forward version of this preset: a vowel bass saying \'wow\' and \'yah\': vowels stepping between notes, low calls and higher answers',
      cfg: {
        wobble: 0.772, wobble_div: '1/8', wobble_res: 0.236, formant: 0.822, vowel: 0.615,
        grit: 0.898, comb: 0.114, disperser: 0.379, ott: 0.34, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.275, sub_weight: 0.611,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'sine', grit_mode: 'wavefold',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.59, feel: 'auto', pattern: 'Wow Chords',
        harmonics: 0.8, b_vowel: 0.977, b_tone: 0.161, b_filter: 'lp', filter: 'bp',
        replace: 0.667, level: 0.748, bite: 0.868, room: 0.6, answer: 'pattern',
      },
    },
    {
      id: 'bright_instant_dubstep',
      label: 'Instant Dubstep (Bright)',
      desc: 'a brighter, more forward version of this preset: an all-round dubstep treatment of the song\'s own bass: slow swelling growls answered by brighter, faster bites, clear call and response',
      cfg: {
        wobble: 0.895, wobble_div: '1/8', wobble_res: 0.682, formant: 0.853, vowel: 0.712,
        grit: 0.289, comb: 0.085, disperser: 0.534, ott: 0.962, pump: 0.4,
        chop: 0, dub_delay: 0.16, cavern: 0, width: 0.455, sub_weight: 0.869,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'ramp_up', grit_mode: 'tube',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.461, feel: 'auto', pattern: 'Call & Response',
        harmonics: 0.6, b_vowel: 0.228, b_tone: 0.229, b_filter: 'lp', filter: 'bp',
        replace: 0.499, level: 0.762, bite: 0.74, room: 0.6, answer: 'pattern',
      },
    },
    {
      id: 'bright_talking_growl',
      label: 'Talking Growl (Bitcrushed) (Bright)',
      desc: 'a brighter, more forward version of this preset: a talking growl: the song\'s bass driven hard and pushed through vowel filters that change on every note, with a bright bit-crushed edge',
      cfg: {
        wobble: 0.885, wobble_div: '1/8', wobble_res: 0.508, formant: 0.718, vowel: 0.534,
        grit: 0.595, comb: 0.559, disperser: 0.244, ott: 0.219, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.085, sub_weight: 0.454,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'sine', grit_mode: 'hard',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.685, feel: 'auto', pattern: 'Talking',
        harmonics: 0.75, b_vowel: 0.255, b_tone: 0.66, b_filter: 'lp', filter: 'bp',
        replace: 0.668, level: 0.687, bite: 0.629, room: 0.6, answer: 'pattern',
      },
    },
    {
      id: 'bright_color_bass',
      label: 'Color Bass (Bright)',
      desc: 'a brighter, more forward version of this preset: color bass: a bright, shimmering bass where tuned comb resonators make the growl ring, colourful rather than dark',
      cfg: {
        wobble: 0.67, wobble_div: '1/8', wobble_res: 0.809, formant: 0.108, vowel: 0.623,
        grit: 0.772, comb: 0.516, disperser: 0.264, ott: 0.233, pump: 0.45,
        chop: 0, dub_delay: 0.25, cavern: 0.2, width: 0.23, sub_weight: 0.839,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'square', grit_mode: 'bitcrush',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.333, feel: 'auto', pattern: 'Call & Response',
        harmonics: 0.6, b_vowel: 0.401, b_tone: 0.821, b_filter: 'lp', filter: 'bp',
        replace: 0.87, level: 0.707, bite: 0.536, room: 0.6, answer: 'pattern',
      },
    },
    {
      id: 'bright_classic_wobble',
      label: 'Classic Wobble (2010) (Bright)',
      desc: 'a brighter, more forward version of this preset: the classic 2009-2011 UK wobble: the song\'s bass through a round low-pass filter that opens and closes in sync, the wobble rate switching between 1/4, 1/8 and triplets, with a brighter answer every other bar',
      cfg: {
        wobble: 0.551, wobble_div: '1/4', wobble_res: 0.758, formant: 0.762, vowel: 0.56,
        grit: 0.85, comb: 0.302, disperser: 0.143, ott: 0.384, pump: 0.3,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.183, sub_weight: 0.577,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'sine', grit_mode: 'hard',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.449, feel: 'auto', pattern: 'Rate Climber',
        harmonics: 0.6, b_vowel: 0.742, b_tone: 0.301, b_filter: 'lp', filter: 'bp',
        replace: 0.767, level: 0.672, bite: 0.565, room: 0.6, answer: 'bar',
      },
    },
    {
      id: 'bright_neuro_reese',
      label: 'Neuro Reese (Bright)',
      desc: 'a brighter, more forward version of this preset: a neuro-style bass: slow phaser/notch sweeps moving through the song\'s bass, dark and menacing, long evolving notes with a band-pass answer',
      cfg: {
        wobble: 0.956, wobble_div: '1/8', wobble_res: 0.224, formant: 0.784, vowel: 0.223,
        grit: 0.757, comb: 0.145, disperser: 0.346, ott: 0.848, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.514, sub_weight: 0.68,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'sine', grit_mode: 'hard',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.874, feel: 'auto', pattern: 'Drawn Sweeps',
        harmonics: 0.6, b_vowel: 0.484, b_tone: 0.106, b_filter: 'lp', filter: 'bp',
        replace: 0.494, level: 0.691, bite: 0.942, room: 0.6, answer: 'bar',
      },
    },
    {
      id: 'bright_robot_growl',
      label: 'Robot Growl (Folded) (Bright)',
      desc: 'a brighter, more forward version of this preset: a robotic growl: the song\'s bass folded and phased with notch filters, mechanical and constantly shifting, triplet bites',
      cfg: {
        wobble: 0.902, wobble_div: '1/8T', wobble_res: 0.665, formant: 0.684, vowel: 0.421,
        grit: 0.823, comb: 0.568, disperser: 0.091, ott: 0.951, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.603, sub_weight: 0.308,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'square', grit_mode: 'hard',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.96, feel: 'auto', pattern: 'Call & Response',
        harmonics: 0.75, b_vowel: 0.103, b_tone: 0.339, b_filter: 'bp', filter: 'notch',
        replace: 0.72, level: 0.786, bite: 0.618, room: 0.6, answer: 'pattern',
      },
    },
    {
      id: 'bright_drop_builder',
      label: 'Drop Builder (Bright)',
      desc: 'a brighter, more forward version of this preset: a sustained 1/8 wobble that cuts to silence in bar 4 and then stutters and brightens into the next phrase (a classic drop fill)',
      cfg: {
        wobble: 0.944, wobble_div: '1/8', wobble_res: 0.442, formant: 0.299, vowel: 0.57,
        grit: 0.569, comb: 0.532, disperser: 0.626, ott: 0.21, pump: 0.45,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.681, sub_weight: 0.878,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'ramp_up', grit_mode: 'hard',
        comb_hz: 40, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.83, feel: 'auto', pattern: 'Drop Fill',
        harmonics: 0.6, b_vowel: 0.077, b_tone: 0.465, b_filter: 'lp', filter: 'bp',
        replace: 0.87, level: 0.643, bite: 0.256, room: 0.6, answer: 'bar',
      },
    },
    {
      id: 'v4_instant_dubstep',
      label: 'Call & Response (Classic)',
      desc: 'an earlier HypnoMix dubstep preset, kept for its settings: Call & Response',
      cfg: {
        wobble: 0.8, wobble_div: '1/2', wobble_res: 0.55, formant: 0.54, vowel: 0.48,
        grit: 0.44, comb: 0, disperser: 0, ott: 0.5, pump: 0.58,
        chop: 0, dub_delay: 0.16, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'ramp_up', grit_mode: 'tube',
        comb_hz: 165, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.44,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Call & Response',
        harmonics: 0.6, b_vowel: 0.8, b_tone: 0.5, b_filter: 'bp', filter: 'lp',
        replace: 0.6, level: 0.5, bite: 0.45, room: 0.6, answer: 'pattern',
      },
    },
    {
      id: 'v4_riddim_sweeps',
      label: 'Riddim Sweeps (Classic)',
      desc: 'an earlier HypnoMix dubstep preset, kept for its settings: Riddim Sweeps',
      cfg: {
        wobble: 0.88, wobble_div: '1/8', wobble_res: 0.68, formant: 0.36, vowel: 0.44,
        grit: 0.28, comb: 0.18, disperser: 0, ott: 0.45, pump: 0.6,
        chop: 0.18, dub_delay: 0.18, cavern: 0, width: 0.35, sub_weight: 0.45,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'square', grit_mode: 'tube',
        comb_hz: 175, pump_rate: '1/2', chop_div: '1/8', delay_div: '3/16', delay_fb: 0.46,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Drawn Sweeps',
        harmonics: 0.6, b_vowel: 0.8, b_tone: 0.5, b_filter: 'bp', filter: 'lp',
        replace: 0.6, level: 0.5, bite: 0.45, room: 0.6, answer: 'bar',
      },
    },
    {
      id: 'v4_pass19_steady',
      label: 'Steady Wobble (Classic)',
      desc: 'an earlier HypnoMix dubstep preset, kept for its settings: Steady Wobble',
      cfg: {
        wobble: 0.78, wobble_div: '1/8', wobble_res: 0.52, formant: 0.52, vowel: 0.48,
        grit: 0.42, comb: 0, disperser: 0, ott: 0.48, pump: 0.58,
        chop: 0, dub_delay: 0.14, cavern: 0, width: 0.35, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'tube',
        comb_hz: 165, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: false, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Steady',
        harmonics: 0.6, b_vowel: 0.8, b_tone: 0.5, b_filter: 'bp', filter: 'lp',
        replace: 0.6, level: 0.5, bite: 0.45, room: 0.6, answer: 'two_bars',
      },
    },
    {
      id: 'v4_quarter_riddim',
      label: 'Quarter-Note Riddim (Classic)',
      desc: 'an earlier HypnoMix dubstep preset, kept for its settings: Quarter-Note Riddim',
      cfg: {
        wobble: 0.88, wobble_div: '1/4', wobble_res: 0.68, formant: 0.34, vowel: 0.42,
        grit: 0.36, comb: 0.46, disperser: 0.72, ott: 0.55, pump: 0.65,
        chop: 0.24, dub_delay: 0.14, cavern: 0, width: 0.38, sub_weight: 0.48,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'square', grit_mode: 'hard',
        comb_hz: 155, pump_rate: '1/2', chop_div: '1/8', delay_div: '1/8', delay_fb: 0.38,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Riddim Quarters',
        harmonics: 0.6, b_vowel: 0.8, b_tone: 0.5, b_filter: 'bp', filter: 'lp',
        replace: 0.6, level: 0.5, bite: 0.45, room: 0.6, answer: 'pattern',
      },
    },
    {
      id: 'v4_yoi_growl',
      label: '"YoI" Talking Growl (Classic)',
      desc: 'an earlier HypnoMix dubstep preset, kept for its settings: "YoI" Talking Growl',
      cfg: {
        wobble: 0.88, wobble_div: '1/8', wobble_res: 0.66, formant: 0.78, vowel: 0.56,
        grit: 0.52, comb: 0.12, disperser: 0.35, ott: 0.52, pump: 0.58,
        chop: 0, dub_delay: 0.16, cavern: 0, width: 0.4, sub_weight: 0.44,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'bitcrush',
        comb_hz: 165, pump_rate: '1/2', chop_div: '1/16', delay_div: '1/8', delay_fb: 0.4,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Talking',
        harmonics: 0.6, b_vowel: 0.8, b_tone: 0.5, b_filter: 'bp', filter: 'lp',
        replace: 0.6, level: 0.5, bite: 0.45, room: 0.6, answer: 'pattern',
      },
    },
    {
      id: 'v4_color_sweeps',
      label: 'Color Bass (Sweeps) (Classic)',
      desc: 'an earlier HypnoMix dubstep preset, kept for its settings: Color Bass (Sweeps)',
      cfg: {
        wobble: 0.84, wobble_div: '1/2', wobble_res: 0.58, formant: 0.48, vowel: 0.62,
        grit: 0.34, comb: 0.58, disperser: 0.82, ott: 0.58, pump: 0.56,
        chop: 0, dub_delay: 0.24, cavern: 0.12, width: 0.52, sub_weight: 0.46,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'ramp_up', grit_mode: 'tube',
        comb_hz: 220, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.48,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Drawn Sweeps',
        harmonics: 0.6, b_vowel: 0.8, b_tone: 0.5, b_filter: 'bp', filter: 'lp',
        replace: 0.6, level: 0.5, bite: 0.45, room: 0.6, answer: 'bar',
      },
    },
    {
      id: 'v4_tearout_ott',
      label: 'Heavy Tearout (Classic)',
      desc: 'an earlier HypnoMix dubstep preset, kept for its settings: Heavy Tearout',
      cfg: {
        wobble: 0.92, wobble_div: '1/8T', wobble_res: 0.68, formant: 0.46, vowel: 0.5,
        grit: 0.68, comb: 0.3, disperser: 0.55, ott: 0.64, pump: 0.64,
        chop: 0.32, dub_delay: 0.14, cavern: 0.14, width: 0.42, sub_weight: 0.5,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'wavefold',
        comb_hz: 195, pump_rate: '1/2', chop_div: '1/16', delay_div: '1/8T', delay_fb: 0.38,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Tearout Stutter',
        harmonics: 0.6, b_vowel: 0.8, b_tone: 0.5, b_filter: 'bp', filter: 'lp',
        replace: 0.6, level: 0.5, bite: 0.45, room: 0.6, answer: 'pattern',
      },
    },
    {
      id: 'v4_neuro_reese',
      label: 'Neuro Reese (Long Sweeps) (Classic)',
      desc: 'an earlier HypnoMix dubstep preset, kept for its settings: Neuro Reese (Long Sweeps)',
      cfg: {
        wobble: 0.82, wobble_div: '1/1', wobble_res: 0.62, formant: 0.62, vowel: 0.44,
        grit: 0.48, comb: 0.14, disperser: 0.6, ott: 0.5, pump: 0.52,
        chop: 0, dub_delay: 0.16, cavern: 0.08, width: 0.58, sub_weight: 0.54,
        mix: 1, sub_split_hz: 105, apply_to: 'bass_only', wobble_shape: 'ramp_up', grit_mode: 'wavefold',
        comb_hz: 130, pump_rate: '1/2', chop_div: '1/8', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Drawn Sweeps',
        harmonics: 0.6, b_vowel: 0.8, b_tone: 0.5, b_filter: 'bp', filter: 'lp',
        replace: 0.6, level: 0.5, bite: 0.45, room: 0.6, answer: 'bar',
      },
    },
    {
      id: 'v4_uk_deep_140',
      label: 'UK Deep 140 (Classic)',
      desc: 'an earlier HypnoMix dubstep preset, kept for its settings: UK Deep 140',
      cfg: {
        wobble: 0.78, wobble_div: '1/4', wobble_res: 0.48, formant: 0.22, vowel: 0.34,
        grit: 0.18, comb: 0, disperser: 0, ott: 0.28, pump: 0.5,
        chop: 0, dub_delay: 0.24, cavern: 0.12, width: 0.22, sub_weight: 0.58,
        mix: 1, sub_split_hz: 95, apply_to: 'bass_only', wobble_shape: 'sine', grit_mode: 'tube',
        comb_hz: 120, pump_rate: '1/2', chop_div: '1/8', delay_div: '3/16', delay_fb: 0.48,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Dungeon 140',
        harmonics: 0.6, b_vowel: 0.8, b_tone: 0.5, b_filter: 'bp', filter: 'lp',
        replace: 0.6, level: 0.5, bite: 0.45, room: 0.6, answer: 'two_bars',
      },
    },
    {
      id: 'v4_riddim_metallic',
      label: 'Riddim Bounce (Classic)',
      desc: 'an earlier HypnoMix dubstep preset, kept for its settings: Riddim Bounce',
      cfg: {
        wobble: 0.88, wobble_div: '1/8', wobble_res: 0.7, formant: 0.32, vowel: 0.42,
        grit: 0.24, comb: 0.2, disperser: 0, ott: 0, pump: 0.6,
        chop: 0.22, dub_delay: 0.12, cavern: 0, width: 0.2, sub_weight: 0.36,
        mix: 1, sub_split_hz: 85, apply_to: 'bass_only', wobble_shape: 'square', grit_mode: 'tube',
        comb_hz: 175, pump_rate: '1/2', chop_div: '1/8', delay_div: '1/8', delay_fb: 0.36,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Riddim 3-3-2',
        harmonics: 0.6, b_vowel: 0.8, b_tone: 0.5, b_filter: 'bp', filter: 'lp',
        replace: 0.6, level: 0.5, bite: 0.45, room: 0.6, answer: 'pattern',
      },
    },
    {
      id: 'v4_melodic_vocal_safe',
      label: 'Melodic Bass (Vocal Safe) (Classic)',
      desc: 'an earlier HypnoMix dubstep preset, kept for its settings: Melodic Bass (Vocal Safe)',
      cfg: {
        wobble: 0.74, wobble_div: '1/4', wobble_res: 0.46, formant: 0.22, vowel: 0.54,
        grit: 0.12, comb: 0, disperser: 0, ott: 0, pump: 0.52,
        chop: 0, dub_delay: 0.18, cavern: 0.12, width: 0.24, sub_weight: 0.32,
        mix: 1, sub_split_hz: 85, apply_to: 'bass_only', wobble_shape: 'sine', grit_mode: 'tube',
        comb_hz: 135, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.44,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Melodic Swell',
        harmonics: 0.6, b_vowel: 0.8, b_tone: 0.5, b_filter: 'bp', filter: 'lp',
        replace: 0.6, level: 0.5, bite: 0.45, room: 0.6, answer: 'two_bars',
      },
    },
    {
      id: 'v4_halftime_cavern',
      label: 'Half-Time Cavern (Classic)',
      desc: 'an earlier HypnoMix dubstep preset, kept for its settings: Half-Time Cavern',
      cfg: {
        wobble: 0.78, wobble_div: '1/2', wobble_res: 0.52, formant: 0.24, vowel: 0.44,
        grit: 0.14, comb: 0, disperser: 0, ott: 0, pump: 0.6,
        chop: 0, dub_delay: 0.24, cavern: 0.16, width: 0.22, sub_weight: 0.36,
        mix: 1, sub_split_hz: 85, apply_to: 'bass_only', wobble_shape: 'ramp_up', grit_mode: 'tube',
        comb_hz: 110, pump_rate: '1/2', chop_div: '1/8', delay_div: '3/16', delay_fb: 0.5,
        auto_pump: true, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Half-Time Wob',
        harmonics: 0.6, b_vowel: 0.8, b_tone: 0.5, b_filter: 'bp', filter: 'lp',
        replace: 0.6, level: 0.5, bite: 0.45, room: 0.6, answer: 'bar',
      },
    },
    {
      id: 'fm_call_response',
      label: 'FM Call & Response (Coupled)',
      desc: 'coupled FM growl call answered by bright formant vowel bites, heavy OTT squash, and bar-4 triplet fills',
      cfg: {
        wobble: 0.88, wobble_div: '1/8T', wobble_res: 0.68, formant: 0.70, vowel: 0.72,
        grit: 0.70, comb: 0.28, disperser: 0.66, ott: 0.68, pump: 0.46,
        chop: 0, dub_delay: 0.18, cavern: 0.08, width: 0.48, sub_weight: 0.48,
        mix: 1, sub_split_hz: 100, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'wavefold',
        comb_hz: 220, pump_rate: '1/2', chop_div: '1/16', delay_div: '1/8T', delay_fb: 0.44,
        auto_pump: true, fill_push: 0.96, gate_depth: 0.78, feel: 'auto', pattern: 'Call & Response',
        harmonics: 0.80, b_vowel: 0.90, b_tone: 0.78, b_filter: 'bp', filter: 'lp',
        replace: 0.78, level: 0.55, bite: 0.84, room: 0.52, answer: 'pattern',
      },
    },
    {
      id: 'riddim_colour_comb',
      label: 'Riddim Colour Comb',
      desc: 'metallic comb + disperser bounce with harmonic colour-bass shimmer and tight quarter-note riddim pocket',
      cfg: {
        wobble: 0.84, wobble_div: '1/4', wobble_res: 0.74, formant: 0.36, vowel: 0.68,
        grit: 0.56, comb: 0.82, disperser: 0.76, ott: 0.66, pump: 0.22,
        chop: 0, dub_delay: 0.22, cavern: 0.14, width: 0.58, sub_weight: 0.48,
        mix: 1, sub_split_hz: 96, apply_to: 'bass_only', wobble_shape: 'square', grit_mode: 'hard',
        comb_hz: 220, pump_rate: '1/2', chop_div: '1/8', delay_div: '3/16', delay_fb: 0.48,
        auto_pump: false, fill_push: 0.0, gate_depth: 0.94, feel: 'auto', pattern: 'Riddim Quarters',
        harmonics: 0.84, b_vowel: 0.78, b_tone: 0.78, b_filter: 'bp', filter: 'lp',
        replace: 0.86, level: 0.52, bite: 0.82, room: 0.58, answer: 'pattern',
      },
    },
    {
      id: 'deep_uk_liquid_reese',
      label: 'Deep UK 140 Liquid Reese',
      desc: 'warm dark UK 140 Reese wobble in a deep quarter-note dungeon pocket, clean mono sub weight and dub echo',
      cfg: {
        wobble: 0.78, wobble_div: '1/4', wobble_res: 0.44, formant: 0.18, vowel: 0.32,
        grit: 0.28, comb: 0.0, disperser: 0.24, ott: 0.34, pump: 0.36,
        chop: 0, dub_delay: 0.34, cavern: 0.18, width: 0.38, sub_weight: 0.62,
        mix: 1, sub_split_hz: 92, apply_to: 'bass_only', wobble_shape: 'sine', grit_mode: 'tube',
        comb_hz: 120, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.54,
        auto_pump: false, fill_push: 0.0, gate_depth: 0.74, feel: 'auto', pattern: 'Dungeon 140',
        harmonics: 0.54, b_vowel: 0.52, b_tone: 0.50, b_filter: 'bp', filter: 'lp',
        replace: 0.68, level: 0.52, bite: 0.52, room: 0.64, answer: 'bar',
      },
    },
    {
      id: 'neuro_reese_swell',
      label: 'Neuro Reese Notch Swell',
      desc: 'wide breathing Neuro Reese with sweeping double-notch movement, warm tube saturation, and disperser grit',
      cfg: {
        wobble: 0.78, wobble_div: '1/2', wobble_res: 0.68, formant: 0.54, vowel: 0.36,
        grit: 0.60, comb: 0.28, disperser: 0.56, ott: 0.56, pump: 0.34,
        chop: 0, dub_delay: 0.20, cavern: 0.18, width: 0.78, sub_weight: 0.50,
        mix: 1, sub_split_hz: 102, apply_to: 'bass_only', wobble_shape: 'sine', grit_mode: 'tube',
        comb_hz: 110, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.46,
        auto_pump: false, fill_push: 0.0, gate_depth: 0.58, feel: 'auto', pattern: 'Drawn Sweeps',
        harmonics: 0.74, b_vowel: 0.74, b_tone: 0.64, b_filter: 'bp', filter: 'notch',
        replace: 0.72, level: 0.54, bite: 0.70, room: 0.56, answer: 'bar',
      },
    },
    {
      id: 'tearout_gun_stomp',
      label: 'Tearout Gun Stomp',
      desc: 'heavy 1/16 tearout gun bursts with hard distortion, tight OTT punch, and metallic comb bite',
      cfg: {
        wobble: 0.90, wobble_div: '1/16', wobble_res: 0.68, formant: 0.64, vowel: 0.76,
        grit: 0.82, comb: 0.52, disperser: 0.72, ott: 0.74, pump: 0.42,
        chop: 0, dub_delay: 0.10, cavern: 0.06, width: 0.48, sub_weight: 0.48,
        mix: 1, sub_split_hz: 104, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'hard',
        comb_hz: 196, pump_rate: '1/2', chop_div: '1/16', delay_div: '1/8', delay_fb: 0.34,
        auto_pump: true, fill_push: 1.0, gate_depth: 0.94, feel: 'auto', pattern: 'Tearout Stutter',
        harmonics: 0.88, b_vowel: 0.92, b_tone: 0.86, b_filter: 'bp', filter: 'lp',
        replace: 0.90, level: 0.56, bite: 0.92, room: 0.44, answer: 'pattern',
      },
    },
    {
      id: 'melodic_anthem_pump',
      label: 'Melodic Anthem Pump',
      desc: 'wide half-time sidechain pump with warm lush cavern depth and gentle vocal-safe midrange pocket',
      cfg: {
        wobble: 0.56, wobble_div: '1/4', wobble_res: 0.42, formant: 0.34, vowel: 0.56,
        grit: 0.32, comb: 0.10, disperser: 0.30, ott: 0.38, pump: 0.54,
        chop: 0, dub_delay: 0.24, cavern: 0.22, width: 0.64, sub_weight: 0.46,
        mix: 1, sub_split_hz: 96, apply_to: 'no_vocals', wobble_shape: 'sine', grit_mode: 'tube',
        comb_hz: 110, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.48,
        auto_pump: true, fill_push: 0.80, gate_depth: 0.60, feel: 'auto', pattern: 'Half-Time Wob',
        harmonics: 0.54, b_vowel: 0.62, b_tone: 0.54, b_filter: 'bp', filter: 'lp',
        replace: 0.58, level: 0.50, bite: 0.50, room: 0.66, answer: 'bar',
      },
    },
    {
      id: 'sunburst_melodic_fm',
      label: 'Sunburst Melodic FM Growl',
      desc: 'wide stereo talking FM growls balanced cleanly under lead vocals with lush OTT shelf and warm mono sub',
      cfg: {
        wobble: 0.82, wobble_div: '1/8', wobble_res: 0.66, formant: 0.72, vowel: 0.58,
        grit: 0.64, comb: 0.18, disperser: 0.48, ott: 0.68, pump: 0.42,
        chop: 0, dub_delay: 0.18, cavern: 0.10, width: 0.60, sub_weight: 0.48,
        mix: 1, sub_split_hz: 98, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'tube',
        comb_hz: 220, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: true, fill_push: 0.92, gate_depth: 0.74, feel: 'auto', pattern: 'Call & Response',
        harmonics: 0.76, b_vowel: 0.86, b_tone: 0.72, b_filter: 'bp', filter: 'lp',
        replace: 0.74, level: 0.54, bite: 0.78, room: 0.58, answer: 'pattern',
      },
    },
    {
      id: 'sunburst_riddim_yoi',
      label: 'Sunburst Riddim Yoi-Yoi',
      desc: 'filthy 700-1045 Hz Yoi-Yoi talking formant wobble with metallic triplet comb bounce and clean mono sub',
      cfg: {
        wobble: 0.84, wobble_div: '1/8T', wobble_res: 0.74, formant: 0.94, vowel: 0.72,
        grit: 0.68, comb: 0.42, disperser: 0.58, ott: 0.72, pump: 0.34,
        chop: 0, dub_delay: 0.16, cavern: 0.08, width: 0.52, sub_weight: 0.50,
        mix: 1, sub_split_hz: 96, apply_to: 'bass_only', wobble_shape: 'ramp_up', grit_mode: 'bitcrush',
        comb_hz: 230, pump_rate: '1/2', chop_div: '1/8', delay_div: '1/8T', delay_fb: 0.44,
        auto_pump: false, fill_push: 0.0, gate_depth: 0.90, feel: 'auto', pattern: 'Riddim Triplet Swing',
        harmonics: 0.84, b_vowel: 0.94, b_tone: 0.78, b_filter: 'bp', filter: 'lp',
        replace: 0.84, level: 0.54, bite: 0.86, room: 0.54, answer: 'pattern',
      },
    },
    {
      id: 'sunburst_robot_talk',
      label: 'Sunburst Robot Talker FM',
      desc: 'aggressive brostep talking robot FM growls with wavefold bite, stereo shimmer, and laser vocal-gap fills',
      cfg: {
        wobble: 0.88, wobble_div: '1/8', wobble_res: 0.72, formant: 0.88, vowel: 0.66,
        grit: 0.76, comb: 0.34, disperser: 0.68, ott: 0.74, pump: 0.44,
        chop: 0, dub_delay: 0.14, cavern: 0.06, width: 0.60, sub_weight: 0.48,
        mix: 1, sub_split_hz: 100, apply_to: 'bass_only', wobble_shape: 'saw_down', grit_mode: 'wavefold',
        comb_hz: 250, pump_rate: '1/2', chop_div: '1/16', delay_div: '1/8', delay_fb: 0.38,
        auto_pump: true, fill_push: 0.98, gate_depth: 0.86, feel: 'auto', pattern: 'Call & Response',
        harmonics: 0.86, b_vowel: 0.92, b_tone: 0.84, b_filter: 'bp', filter: 'lp',
        replace: 0.86, level: 0.55, bite: 0.90, room: 0.50, answer: 'pattern',
      },
    },
    {
      id: 'clean_flat',
      label: 'Clean Flat (Bypass)',
      desc: 'no effect: the song passes through unchanged',
      cfg: {
        wobble: 0, wobble_div: '1/1', wobble_res: 0, formant: 0, vowel: 0.45,
        grit: 0, comb: 0, disperser: 0, ott: 0, pump: 0,
        chop: 0, dub_delay: 0, cavern: 0, width: 0, sub_weight: 0,
        mix: 0, sub_split_hz: 85, apply_to: 'bass_only', wobble_shape: 'sine', grit_mode: 'tube',
        comb_hz: 130, pump_rate: '1/2', chop_div: '1/16', delay_div: '3/16', delay_fb: 0.42,
        auto_pump: false, fill_push: 0.8, gate_depth: 0.7, feel: 'auto', pattern: 'Call & Response',
        harmonics: 0.6, b_vowel: 0.8, b_tone: 0.5, b_filter: 'bp', filter: 'lp',
        replace: 0.6, level: 0.5, bite: 0.45, room: 0.6, answer: 'pattern',
      },
    },
  ];
  // PRESETS-END

  /* Old preset ids, so anything saved under one still opens the same settings. Never shown. */
  const PRESET_ALIASES = {
    v4_subtronics_riddim: 'v4_quarter_riddim',
    v4_skrillex_growl: 'v4_yoi_growl',
    v4_virtual_riot_color: 'v4_color_sweeps',
    v4_noisia_neuro: 'v4_neuro_reese',
    v4_melodic_seven_lions: 'v4_melodic_vocal_safe',
  };
  function findPreset(id) {
    const now = Object.prototype.hasOwnProperty.call(PRESET_ALIASES, id) ? PRESET_ALIASES[id] : id;
    return PRESETS.find(x => x.id === now) || null;
  }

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
      { id: 'yai', label: 'Yai (Talking)',  set: { vowel: 0.68 } },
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
    st.filter = pickId(FILTERS, st.filter, d.filter);
    st.feel = pickId(FEELS, st.feel, d.feel);
    st.b_filter = pickId(B_FILTERS, st.b_filter, d.b_filter);
    st.answer = pickId(ANSWERS, st.answer, d.answer);
    st.pattern = pickId(PATTERN_NAMES, st.pattern, d.pattern);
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

  /* Pure mapping: settings -> the 41 plug-in ports in Lua order (host BPM is port 26). */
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
      num('harmonics', 0, 1),
      num('b_vowel', 0, 1),
      num('b_tone', 0, 1),
      idxOf(B_FILTERS, c.b_filter, 2),
      idxOf(FILTERS, c.filter, 0),
      num('replace', 0, 1),
      num('level', 0, 1),
      num('bite', 0, 1),
      num('room', 0, 1),
      idxOf(ANSWERS, c.answer, 0),
    ];
  }

  /* The way back: what a plug-in in the song is set to -> settings. onMaster: Apply to is only read there,
     on a bass track the plug-in works on the whole track. */
  function cfgFromPorts(v, onMaster) {
    const pick = (list, i, k) => (list[Math.round(v[i])] == null ? DEFAULTS[k] : list[Math.round(v[i])]);
    const ids = (list) => list.map(x => x.id);
    const c = {
      wobble_div: pick(WOBBLE_DIVS, 1, 'wobble_div'), wobble_shape: pick(ids(WOBBLE_SHAPES), 18, 'wobble_shape'),
      grit_mode: pick(ids(GRIT_MODES), 19, 'grit_mode'), pump_rate: pick(PUMP_RATES, 21, 'pump_rate'),
      chop_div: pick(CHOP_DIVS, 22, 'chop_div'), delay_div: pick(DELAY_DIVS, 23, 'delay_div'), auto_pump: v[26] > 0.5,
      feel: pick(FEELS, 29, 'feel'), pattern: pick(PATTERN_NAMES, 30, 'pattern'), b_filter: pick(B_FILTERS, 34, 'b_filter'),
      filter: pick(FILTERS, 35, 'filter'), answer: pick(ANSWERS, 40, 'answer'),
      apply_to: onMaster ? (APPLY_TARGETS.find(t => t.idx === Math.round(v[17])) || { id: 'bass_only' }).id : 'bass_only',
    };
    ['wobble', null, 'wobble_res', 'formant', 'vowel', 'grit', 'comb', 'disperser', 'ott', 'pump', 'chop', 'dub_delay', 'cavern', 'width',
      'sub_weight', 'mix', 'sub_split_hz', null, null, null, 'comb_hz', null, null, null, 'delay_fb', null, null, 'fill_push', 'gate_depth',
      null, null, 'harmonics', 'b_vowel', 'b_tone', null, null, 'replace', 'level', 'bite', 'room'].forEach((k, i) => { if (k && Number.isFinite(+v[i])) c[k] = +v[i]; });
    return c;
  }
  /* the preset whose settings lie nearest to these */
  function nearestPreset(v) {
    let best = null, least = Infinity;
    PRESETS.forEach(p => {
      const w = portsFromCfg(Object.assign({}, DEFAULTS, p.cfg), 0, v[17]);
      const n = w.reduce((sum, x, i) => sum + (i !== 25 && Math.abs(x - v[i]) > 0.006 ? 1 : 0), 0);
      if (n < least) { least = n; best = p.id; }
    });
    return best;
  }

  /* A song that was saved with Dubstep on opens with the effect playing: show it as on, with the settings it has,
     so it can be changed and turned off. Asked once per opened song, and never while the switch was already used. */
  async function adoptFromSong() {
    const s = sess();
    if (link.asked || state.enabled || link.syncing || !mcpAlive() || !s || !Array.isArray(s.tracks) || !s.tracks.length) return;
    link.asked = true;
    const found = [];
    for (const tr of s.tracks.concat(s.master ? [s.master] : [])) {
      if (!tr) continue;
      if (!tr.isMaster && Array.isArray(tr.devices) && !tr.devices.some(d => d && /hypnomix\s+dubstep/i.test(String(d.name || '')))) continue;
      try {
        const info = await HX.mcp.call('track_get_info', { id: tr.id });
        const here = ((info && info.plugins) || []).find(x => x && x.active && (x.displayName || x.name) === PLUGIN_NAME);
        if (here) found.push({ trackId: tr.id, trackName: tr.name, pluginIndex: here.index, track: tr, sent: {} });
      } catch (_) {}
    }
    if (!found.length) return;
    let v = [];
    try {
      const d = await HX.mcp.call('plugin_get_description', { id: found[0].trackId, pluginIndex: found[0].pluginIndex });
      ((d && d.parameters) || []).forEach(x => { if (x && x.isInput !== false) v[x.index] = +x.currentValue; });
    } catch (_) {}
    if (v.length < 41 || state.enabled || sess() !== s) { if (sess() !== s) link.asked = false; return; }
    const master = found[0].track === s.master;
    Object.assign(state, DEFAULTS, cfgFromPorts(v, master), { preset: nearestPreset(v) || state.preset, enabledKnobs: {}, knobWet: {}, enabled: true, connected: true });
    state.bus = master ? 'master' : (['drums', 'music'].find(b => busTracks(b).some(t => t.id === found[0].trackId)) || 'bass');
    normalizeState(state);
    link._freshIds = {};
    found.forEach(t => { link._freshIds[t.trackId] = true; v.forEach((x, i) => { t.sent[i] = x; }); });
    Object.assign(link, { targets: found, trackId: found[0].trackId, pluginIndex: found[0].pluginIndex, sent: found[0].sent,
      trackName: found.length > 1 ? `${found.length} tracks` : found[0].trackName });
    render();
  }

  function buildPortValues(targetTrack) {
    const c = Object.assign({}, state);
    KNOBS.forEach(k => { c[k.id] = effectiveVal(k.id); });
    return portsFromCfg(c, (sess() && ((HX.grid && HX.grid.playedTempo && HX.grid.playedTempo()) || sess().tempo || sess().bpm)) || state.bpm || 140, effectiveApplyToIdx(targetTrack));
  }

  /* one push at a time: a knob drag asks on every pointer move, and overlapping pushes would flood the engine with
     every in-between value. A push asked for meanwhile runs once more at the end, with the latest values. */
  let _pushing = null, _pushAgain = false;
  function pushState() {
    if (_pushing) { _pushAgain = true; return _pushing; }
    _pushing = (async () => {
      try {
        do { _pushAgain = false; await pushStateOnce(); } while (_pushAgain);
      } finally { _pushing = null; }
    })();
    return _pushing;
  }
  async function pushStateOnce() {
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
    const wasConnected = state.connected, prevName = link.trackName;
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
          // Ensure HypnoMix Dubstep ALWAYS sits BEFORE any end-of-chain mastering plugin (a mastering suite, a limiter, etc.) on Master!
          if (tr.isMaster) {
            try {
              const info3 = await HX.mcp.call('track_get_info', { id: tr.id });
              const c3 = (info3 && info3.plugins) || [];
              /* the parentheses matter: without them a mastering suite AFTER this plug-in (or an empty slot) matched too,
                 and the "move before the limiter" step moved Dubstep after it */
              const lim = c3.find(x => x && typeof x.index === 'number' && x.index < pIdx && (/\b(pro-?l|limiter|maximizer|l[123]\b|weiss|fg-?x|invisible|loudmax|tr5\s+one|master\s*plan)\b/i.test(String(x.displayName || x.name || '')) || (HX.lowLatency && HX.lowLatency.isMasterSuite && HX.lowLatency.isMasterSuite(x.displayName || x.name))));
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
        /* said when the link is new or moved, not again on every re-link after an edit */
        if (HX.toast && (!wasConnected || prevName !== link.trackName)) HX.toast(`Dubstep Mode ON → ${link.trackName}`, 2400);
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
    const p = findPreset(presetId);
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
    /* Escape closes only the pop-out: it is not also Stop, Deselect or closing the panel behind it */
    const onEsc = (ev) => { if (ev.key === 'Escape' && advPop) { ev.preventDefault(); ev.stopPropagation(); closeAdvPop(); } };
    let outTimer = null;
    _closeAdvPop = () => { clearTimeout(outTimer); document.removeEventListener('pointerdown', onOut); document.removeEventListener('keydown', onEsc, true); };
    document.addEventListener('keydown', onEsc, true);
    /* armed on the next tick (the opening click must not close it), and only for this pop: one closed meanwhile adds nothing */
    outTimer = setTimeout(() => { if (advPop === pop) document.addEventListener('pointerdown', onOut); }, 0);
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
        const startVal = Number.isFinite(+state[k.id]) ? +state[k.id] : 0;
        const move = (ev) => {
          const sens = ev.shiftKey ? 0.0018 : 0.0055;
          const next = clamp(startVal + (startY - ev.clientY) * sens, lim.min, lim.max);
          if (!Number.isFinite(next)) return;
          state[k.id] = +next.toFixed(2);
          pushState();
          render();
        };
        /* a cancelled drag (touch taken over, window loses focus) ends too, or the knob keeps following the pointer */
        const up = () => {
          window.removeEventListener('pointermove', move);
          window.removeEventListener('pointerup', up);
          window.removeEventListener('pointercancel', up);
          window.removeEventListener('blur', up);
        };
        window.addEventListener('pointermove', move);
        window.addEventListener('pointerup', up);
        window.addEventListener('pointercancel', up);
        window.addEventListener('blur', up);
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
    link.asked = true;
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
  function isDubstepVisible() {
    const ui = HX.S && HX.S.ui;
    if (!ui || HX.djRackMode !== 'dubstep') return false;
    return ui.view === 'dj' || (ui.view === 'session' && ui.sesBottomTab === 'dj');
  }

  function startBeatLoop() {
    if (rafId) return;
    if (!isDubstepVisible()) return;
    let lastTs = performance.now();
    const tick = (ts) => {
      if (!isDubstepVisible()) {
        rafId = null;
        return;
      }
      /* the first frame's time can be a little before performance.now(): never a negative step */
      const dt = Math.max(0, Math.min(0.1, (ts - lastTs) / 1000));
      lastTs = ts;
      const rawBpm = Number((sess() && ((HX.grid && HX.grid.playedTempo && HX.grid.playedTempo()) || sess().tempo || sess().bpm)) || state.bpm || 140);
      const bpm = Number.isFinite(rawBpm) && rawBpm > 0 ? rawBpm : 140;
      if (!Number.isFinite(state._liveBeat)) state._liveBeat = 0;   /* a NaN beat would stick for good */
      const playing = !!((HX.T && HX.T.playing) || (HX.S && HX.S.transport && HX.S.transport.playing));
      const pos = playing && typeof HX.pos === 'function' ? HX.pos() : NaN;
      if (playing && Number.isFinite(pos)) {
        state._liveBeat = pos;
      } else if (playing && HX.S && HX.S.transport && Number.isFinite(HX.S.transport.beat)) {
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
      rafId = requestAnimationFrame(tick);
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
  /* While a slider is being dragged, hold off re-rendering (which would replace the slider under the pointer and end
     the drag); render once when the pointer is released. */
  let _sliderDrag = false;
  let _renderPending = false;
  function endSliderDrag() {
    if (!_sliderDrag) return;
    _sliderDrag = false;
    if (_renderPending) { _renderPending = false; render(); }
  }
  if (typeof document !== 'undefined' && document.addEventListener && typeof window !== 'undefined' && window.addEventListener) {
    document.addEventListener('pointerdown', (e) => {
      const t = e.target;
      if (t && t.matches && t.matches('input[type="range"]')) _sliderDrag = true;
    }, true);
    window.addEventListener('pointerup', endSliderDrag, true);
    window.addEventListener('pointercancel', endSliderDrag, true);
    window.addEventListener('blur', endSliderDrag);
  }

  function render() {
    const root = _hostRoot || document.getElementById('viewDj');
    if (!root || !HX.h || HX.djRackMode !== 'dubstep') return;
    if (_sliderDrag) { _renderPending = true; return; }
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
        h('span.dub-subbar-lbl', { id: 'dubSubSplitLbl' }, `Mono Sub Split: ${Math.round(state.sub_split_hz)} Hz`),
        h('input.dub-sub-rng', {
          type: 'range', min: '70', max: '200', step: '5', value: String(state.sub_split_hz),
          /* update the label in place: a full render here replaced the slider under the pointer and ended the drag */
          oninput: (e) => {
            state.sub_split_hz = +e.target.value;
            const l = document.getElementById('dubSubSplitLbl');
            if (l) l.textContent = `Mono Sub Split: ${Math.round(state.sub_split_hz)} Hz`;
            pushState();
          },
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
        h('span.dub-subbar-lbl', { title: 'Call and response: how often a second, contrasting voice answers the first. As in Pattern uses the answers written into the pattern.' }, 'Answer:'),
        ctlSelect({ key: 'answer', label: 'Answer Every', opts: ANSWERS.map((a, i) => ({ id: a, label: ANSWER_LABELS[i] })) })));

    const synthPanel = h('div.dj-panel.dub-group-panel', null,
      h('h3', null,
        h('span', null, 'Growl'),
        h('span.dj-hint', null, 'Shapes the song\'s own bass. The notes are never changed')),
      h('div.dub-group-row', { style: { display: 'flex', flexWrap: 'wrap', gap: '10px 16px', alignItems: 'center', marginTop: '8px' } },
        ctlSlider({ key: 'harmonics', label: 'Harmonics', tip: 'Adds overtones to the bass so the filters have more to bite on' }),
        ctlSelect({ key: 'filter', label: 'Filter Mode', opts: FILTERS.map((f, i) => ({ id: f, label: FILTER_LABELS[i] })) }),
        ctlSlider({ key: 'bite', label: 'Bite', tip: 'Sharpness at the start of each note' }),
        ctlSlider({ key: 'room', label: 'Vocal Room', tip: 'Holds the bass under the song where the singer sits, so the voice stays clear (0% = off)' }),
        ctlSlider({ key: 'replace', label: 'Replace Bass', tip: 'How much of the original bass is swapped out for the growl' }),
        ctlSlider({ key: 'level', label: 'Growl Level', tip: 'Overall loudness of the growl' })));

    const voiceBPanel = h('div.dj-panel.dub-group-panel', null,
      h('h3', null,
        h('span', null, 'Voice B (answer)'),
        h('span.dj-hint', null, 'The second voice that answers the first in the pattern')),
      h('div.dub-group-row', { style: { display: 'flex', flexWrap: 'wrap', gap: '10px 16px', alignItems: 'center', marginTop: '8px' } },
        ctlSelect({ key: 'b_filter', label: 'Voice B Filter', opts: B_FILTERS.map((f, i) => ({ id: f, label: B_FILTER_LABELS[i] })) }),
        ctlSlider({ key: 'b_vowel', label: 'Voice B Vowel', tip: 'Vowel sound (Oo to Ee) of the answering voice' }),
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
          onpointercancel: () => { if (state.activePads[p.id]) engagePad(p, false); },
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
  /* the window lost focus with a pad held (Cmd+Tab, a dialog): its key-up never comes, so let every pad go */
  window.addEventListener('blur', () => {
    const held = PADS.filter(x => state.activePads[x.id]);
    held.forEach((p, i) => { if (i === held.length - 1) engagePad(p, false); else delete state.activePads[p.id]; });
  });

  let _lastSessionId = null;

  function renderInto(rootEl, onSwitchToDj) {
    _hostRoot = rootEl;
    _onSwitchToDj = onSwitchToDj || null;
    startBeatLoop();
    render();
    if (state.enabled && !state.connected && mcpAlive()) attachToEngine();
    adoptFromSong();
  }

  if (typeof HX.on === 'function') {
    HX.on('view', () => { if (isDubstepVisible()) startBeatLoop(); });
    HX.on('live', () => { if (HX.djRackMode === 'dubstep' && state.enabled && mcpAlive() && !state.connected) attachToEngine(); });
    let sessionTimer = null;
    HX.on('session', () => {
      const s = sess();
      const sid = s && (s.id || s.name || s.path || null);
      if (sid && _lastSessionId && sid !== _lastSessionId) {
        state.enabled = false;
        state.connected = false;
        /* the other session's tracks and plug-in positions are not this one's: forget them all, or the next push
           would set parameters on whatever now sits at those positions */
        link.trackId = null;
        link.pluginIndex = null;
        link.targets = [];
        link.sent = null;
        link.bypassedOthers = [];
        link._freshIds = null;
        link.asked = false;
        if (sessionTimer) { clearTimeout(sessionTimer); sessionTimer = null; }
      }
      if (sid) _lastSessionId = sid;
      if (isDubstepVisible()) adoptFromSong();
      /* every edit sends a session event: re-link once the edits settle, not once per edit */
      if (HX.djRackMode === 'dubstep' && state.enabled && mcpAlive() && !sessionTimer) {
        sessionTimer = setTimeout(() => {
          sessionTimer = null;
          if (HX.djRackMode === 'dubstep' && state.enabled && mcpAlive()) attachToEngine();
        }, 250);
      }
    });
  }

  HX.dubstep = {
    state,
    presets: PRESETS,
    findPreset,
    knobs: KNOBS,
    render,
    renderInto,
    applyPreset,
    attachToEngine,
    setEnabled,
    portsFromCfg,
    cfgFromPorts,
    adoptFromSong,
    buildPortValues,
    normalizeState,
    openKnobAdv,
    closeAdvPop,
    setKnobLimits,
  };
  HX.renderDubstep = render;
})();
