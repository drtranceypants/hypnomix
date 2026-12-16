/* HypnoBoard — pedal catalog: visual identity (finish, knob style, layout,
 * footswitches) merged with the DSP's own tables from dsp-catalog.js
 * (auto-generated from src/hb_pedals.h + src/hb_presets.h), so knob k0..k4,
 * engine names and factory presets always match the audio engine.
 * Classic script (no ES modules) so the UI boots from file://, http:// and
 * the plugin's WKWebView custom scheme alike. Everything hangs off window.HB.
 */
(function () {
  'use strict';
  const HB = (window.HB = window.HB || {});
  const DSP = HB.DSP || { order: [], pedals: {}, pedalPresets: {}, boardPresets: [] };

  /* Mod-Shop deep parameters — keys/ranges mirror hb_slot_specs in src/hb_params.h.
   * Ranges travel as real values; choices send values[i]; toggles 0/1. */
  HB.DEEP = {
    voltage:   { label: 'Voltage',      type: 'choice', options: ['Sag 7V', '9V', '18V'], values: [0, 0.5, 1], def: 0.5 },
    os:        { label: 'Oversampling', type: 'choice', options: ['Auto', '1x', '2x', '4x'], values: [0, 1, 2, 3], def: 0 },
    subdiv:    { label: 'Tempo Sync',   type: 'choice', options: ['Free', '1/4', '1/8.', '1/8', '1/4T', '1/16'], values: [0, 1, 2, 3, 4, 5], def: 0 },
    trails:    { label: 'Trails',       type: 'toggle', def: 1 },
    mix:       { label: 'Wet/Dry Mix',  type: 'range', min: 0, max: 1, def: 1, fmt: 'pct' },
    width:     { label: 'Stereo Width', type: 'range', min: 0, max: 1, def: 0.5, fmt: 'pct' },
    tone_trim: { label: 'Tone Tilt',    type: 'range', min: -1, max: 1, def: 0, fmt: 'tilt' },
    trim:      { label: 'Output Trim',  type: 'range', min: -24, max: 12, def: 0, fmt: 'db' },
  };

  /* Amp heads reuse the same per-slot deep keys (so the bridge contract is
   * unchanged) but give them amp meanings: subdiv = speaker cabinet,
   * tone_trim = mic blend (ribbon <-> dynamic), width = room ambience,
   * voltage = power-amp tube sag. */
  HB.CABS = ['1x12 Jensen', '2x12 Blue Alnico', '4x12 Greenback', '4x12 V30', '8x10 Bass', '1x15 Vintage', 'Cab Bypass'];
  HB.AMP_DEEP = {
    subdiv:    { label: 'Speaker Cabinet',    type: 'choice', options: HB.CABS, values: [0, 1, 2, 3, 4, 5, 6], def: 0, wide: true },
    tone_trim: { label: 'Mic Blend',          type: 'range', min: -1, max: 1, def: 0, fmt: 'mic' },
    width:     { label: 'Room Ambience',      type: 'range', min: 0, max: 1, def: 0.25, fmt: 'pct' },
    voltage:   { label: 'Power-Amp Tube Sag', type: 'range', min: 0, max: 1, def: 0.5, fmt: 'pct' },
  };

  /* User files a block can load from the Mod-Shop (UI → host pickFile {slot, kind};
   * host → UI __hbFileLoaded {slot, kind, name, ok}). */
  HB.FILE_KINDS = {
    nam: { label: 'Neural Model', button: 'Load .nam Model', accept: '.nam', empty: 'No model loaded · built-in capture' },
    ir:  { label: 'Cab IR',       button: 'Load .wav Cab IR', accept: '.wav,.aif,.aiff', empty: 'No IR loaded · built-in cabinet' },
  };

  /* Deep-control definition for a model (amp overrides win over HB.DEEP). */
  HB.deepDef = function (model, key) {
    const m = typeof model === 'string' ? HB.PEDAL_BY_ID[model] : model;
    return (m && m.deepDefs && m.deepDefs[key]) || HB.DEEP[key];
  };

  /* Guitar / pickup input voicing (setGlobal {key:'pickup', value:0..10}). */
  HB.PICKUPS = (Array.isArray(DSP.pickups) && DSP.pickups.length) ? DSP.pickups.slice() :
    ['Direct', 'S-Neck', 'S-Pos 4', 'T-Bridge', 'LP PAF', 'P-90', 'Active', 'Hollowbody', 'Acoustic', 'P-Bass', 'J-Bass'];
  HB.PICKUP_INFO = ['No voicing (line / DI)', 'Single-coil, neck', 'Single-coils, bridge + middle (position 4)', 'Single-coil, bridge (Tele)',
    'Vintage PAF humbucker', 'P-90 soapbar', 'Active humbucker', 'Hollowbody humbucker', 'Acoustic piezo', 'Precision bass split-coil', 'Jazz bass single-coils'];

  HB.CATEGORIES = [
    { id: 'all', label: 'All' },
    { id: 'amp', label: 'Amps & Cabs' },
    { id: 'drive', label: 'Drive & Fuzz' },
    { id: 'mod', label: 'Modulation' },
    { id: 'time', label: 'Delay & Reverb' },
    { id: 'dyn', label: 'Dynamics & Filter' },
    { id: 'pitch', label: 'Pitch & Lo-Fi' },
    { id: 'util', label: 'Utility' },
  ];

  /* Visual identity per pedal.
   *  face  — DSP knob indices shown on the stompbox (display order); the rest
   *          appear as Internal Trimpots in the Mod-Shop card.
   *  short — optional face labels (by DSP knob index) where space is tight. */
  const LOOKS = [
    { id: 'azure_sky', name: 'Azure Sky', sub: 'REVERBERATOR', cat: 'time', units: 1, knobStyle: 'machined', layout: 'k5', led: '#8fe6ff',
      face: [0, 1, 2, 3, 4], short: { 1: 'Pre-Dly' },
      foot: [{ label: 'ON', action: 'bypass' }, { label: 'INF', action: 'infinite' }] },
    { id: 'dl4000', name: 'DL-4000', sub: 'GREEN MACHINE · DELAY MODELER', cat: 'time', units: 1.75, knobStyle: 'dl', layout: 'k5row', led: '#ff3b30',
      face: [0, 1, 2, 3, 4], fmt: { 0: { fmt: 'ms', range: [20, 2500] } },
      foot: [{ label: 'ON', action: 'bypass' }, { label: 'REC', action: 'loop_rec' }, { label: 'PLAY', action: 'loop_play' }, { label: 'TAP', action: 'tap' }] },
    { id: 'screamer_808', name: 'Screamer 808', sub: 'OVERDRIVE PRO', cat: 'drive', units: 1, knobStyle: 'davies', layout: 'k3tri', led: '#ff2a2a',
      face: [0, 1, 2], foot: [{ label: 'ON', action: 'bypass', style: 'ts' }] },
    { id: 'centaur_gold', name: 'Centaur', sub: 'PROFESSIONAL OVERDRIVE', cat: 'drive', units: 1, knobStyle: 'oxblood', layout: 'k3row', led: '#ff3b2f',
      face: [0, 1, 2] },
    { id: 'rodent_pro', name: 'Rodent', sub: 'DISTORTION', cat: 'drive', units: 1, knobStyle: 'mxr', layout: 'k3row', led: '#ff2d2d',
      face: [0, 1, 2] },
    { id: 'woolly_pi', name: 'Big Woolly', sub: 'DISTORTION · SUSTAINER', cat: 'drive', units: 1, knobStyle: 'muff', layout: 'k3row', led: '#ff3030',
      face: [0, 1, 2] },
    { id: 'ce200_chorus', name: 'CE-200', sub: 'CHORUS ENSEMBLE', cat: 'mod', units: 1, knobStyle: 'boss', layout: 'k3row', led: '#ff3b30',
      face: [0, 1, 2], foot: [{ label: 'ON', action: 'bypass', style: 'boss' }] },
    { id: 'phase_900', name: 'phase 900', sub: 'PHASE SHIFTER', cat: 'mod', units: 1, knobStyle: 'speed', layout: 'k1', led: '#ff4a2a',
      face: [0] },
    { id: 'carbon_tape', name: 'Carbon Tape', sub: 'ANALOG ECHO', cat: 'time', units: 1, knobStyle: 'mxr', layout: 'k3row', led: '#ff3232',
      face: [1, 2, 0] },
    { id: 'dyna_squeeze', name: 'dyna squeeze', sub: 'COMPRESSOR', cat: 'dyn', units: 1, knobStyle: 'mxr', layout: 'k3row', led: '#ffd23a',
      face: [2, 0, 3] },
    { id: 'cry_wah', name: 'CRY', sub: 'ENVELOPE WAH', cat: 'dyn', units: 1, knobStyle: 'chrome', layout: 'k4row', led: '#36ff7a', expr: true,
      face: [0, 1, 2, 3], short: { 0: 'Sens', 3: 'Wah' } },
    { id: 'trem_twin', name: 'Tremolo Twin', sub: 'VIBRATO · TREMOLO', cat: 'mod', units: 1, knobStyle: 'skirt', layout: 'k3row', led: '#ff2b1c',
      face: [0, 1, 2], short: { 1: 'Intensity' } },
    { id: 'flange_mistress', name: 'Flange Mistress', sub: 'FILTER MATRIX', cat: 'mod', units: 1, knobStyle: 'machined', layout: 'k3row', led: '#3cc8ff',
      face: [0, 1, 2] },
    { id: 'octa_pog', name: 'OCTA-POG', sub: 'POLYPHONIC OCTAVE', cat: 'pitch', units: 1, knobStyle: 'fader', layout: 'faders5', led: '#ff2d3a',
      face: [0, 1, 2, 3, 4], short: { 2: 'Up' } },
    { id: 'lofi_vinyl', name: 'Warped Vinyl', sub: 'LO-FI MODULATOR', cat: 'pitch', units: 1, knobStyle: 'pastel', layout: 'k5', led: '#ff7ad1',
      face: [0, 1, 2, 3, 4], foot: [{ label: 'ON', action: 'bypass' }, { label: 'TAP', action: 'tap' }] },
    { id: 'hypno_portal', name: 'HypnoPortal', sub: 'FILTER · STUTTER · ECHO', cat: 'pitch', units: 1, knobStyle: 'gold', layout: 'k5', led: '#c77dff',
      face: [0, 1, 2, 3, 4], short: { 1: 'Reso' }, foot: [{ label: 'ON', action: 'bypass' }, { label: 'HOLD', action: 'hold' }] },

    /* ---- Iteration 2: four new stompboxes ---- */
    { id: 'noise_gate', name: 'Clamp Gate', sub: 'NOISE GATE · DECIMATOR', cat: 'dyn', units: 1, knobStyle: 'knurl', layout: 'k3row', led: '#3dff6e',
      face: [0, 1, 2], short: {Threshold: 'Thresh'}, deco: 'gate',
      fallback: { knobs: ['Threshold', 'Release', 'Damp'], defaults: [0.62, 0.4, 0.8], engines: ['Hard Clamp', 'Soft Expander', 'High-Gain Tight', 'Acoustic Hum'],
        presets: [{ name: 'Hi-Gain Tight', engine: 1, k: [0.45, 0.22, 1] }, { name: 'Soft Expander', engine: 2, k: [0.25, 0.6, 0.6] }, { name: 'Silent Clean', engine: 0, k: [0.2, 0.5, 0.8] }] } },
    { id: 'graphic_eq', name: 'Sculpt 10-EQ', sub: 'STUDIO GRAPHIC EQUALIZER', cat: 'dyn', units: 1, knobStyle: 'fader', layout: 'faders5', led: '#3dff8b',
      face: [0, 1, 2, 3, 4], short: {'Sub/Bass':'Sub', 'Low-Mid':'Lo-Mid', 'Hi-Mid':'Hi-Mid'},
      fallback: { knobs: ['Sub/Bass', 'Low-Mid', 'Mid', 'Hi-Mid', 'Air'], defaults: [0.55, 0.45, 0.42, 0.56, 0.6], engines: ['Studio Graphic', 'Classic Mid-Scoop', 'Lead Mid-Hump', 'Bass Sculpt'],
        presets: [{ name: 'Flat', engine: 0, k: [0.5, 0.5, 0.5, 0.5, 0.5] }, { name: 'Metal Scoop', engine: 1, k: [0.62, 0.48, 0.3, 0.55, 0.6] }, { name: 'Solo Boost', engine: 2, k: [0.45, 0.6, 0.7, 0.6, 0.48] }] } },
    { id: 'shimmer_cloud', name: 'Cloud Nine', sub: 'SHIMMER · NEBULA REVERB', cat: 'time', units: 1, knobStyle: 'machined', layout: 'k5', led: '#8f7bff',
      face: [0, 3, 4, 1, 2], short: { Diffusion: 'Diffuse' }, deco: 'oled', foot: [{ label: 'ON', action: 'bypass' }, { label: 'FREEZE', action: 'infinite' }],
      fallback: { knobs: ['Decay', 'Shimmer', 'Diffusion', 'Mod', 'Mix'], defaults: [0.5, 0.3, 0.6, 0.3, 0.4], engines: ['Cloud', 'Bloom', 'Magneto', 'Blackhole Gravity'], additive: 1,
        presets: [{ name: 'Heaven Pad', engine: 0, k: [0.8, 0.65, 0.6, 0.35, 0.5] }, { name: 'Fifth Halo', engine: 1, k: [0.65, 0.5, 0.6, 0.25, 0.4] }, { name: 'Nebula Wash', engine: 2, k: [0.9, 0.3, 0.6, 0.5, 0.55] }] } },
    { id: 'tape_sat', name: 'Reel Warmth', sub: 'TAPE SATURATION · DOUBLETRACKER', cat: 'drive', units: 1, knobStyle: 'boss', layout: 'k3row', led: '#ffb347',
      face: [0, 3, 4], short: {Saturation: 'Sat'}, deco: 'reels',
      fallback: { knobs: ['Saturation', 'Lag', 'Wobble', 'Tone', 'Blend'], defaults: [0.45, 0.3, 0.3, 0.6, 0.4], engines: ['Classic Tape', 'Wide Doubletrack', 'Through-Zero Flange', 'Lo-Fi Reel'], usesOs: 1,
        presets: [{ name: 'Mastering Glue', engine: 0, k: [0.3, 0.2, 0.1, 0.55, 0.4] }, { name: 'Cassette Smear', engine: 1, k: [0.6, 0.3, 0.55, 0.4, 0.4] }, { name: 'Double Track', engine: 2, k: [0.35, 0.45, 0.25, 0.5, 0.4] }] } },

    /* ---- Iteration 2: six amp heads (kind 'amp': head enclosure, cab/mic/room/sag Mod-Shop) ---- */
    { id: 'dream_65', kind: 'amp', name: "Dream '65", sub: 'DELUXE REVERB · BLACKFACE', cat: 'amp', units: 2, knobStyle: 'fender', layout: 'amp', led: '#ff2a1f', cab: 0,
      face: [0, 1, 2, 3, 4],
      fallback: { knobs: ['Volume', 'Bass', 'Treble', 'Reverb', 'Output'], defaults: [0.45, 0.5, 0.55, 0.3, 0.8], engines: ['Twin \'65 Clean', 'Deluxe \'65 Breakup', 'Tweed \'59', 'Vibro Spring'], usesOs: 1,
        presets: [{ name: 'Sparkle Clean', engine: 0, k: [0.35, 0.45, 0.65, 0.3, 0.8] }, { name: 'Edge of Breakup', engine: 0, k: [0.62, 0.5, 0.55, 0.2, 0.8] }, { name: 'Surf Verb', engine: 2, k: [0.4, 0.4, 0.7, 0.75, 0.8] }] } },
    { id: 'ruby_63', kind: 'amp', name: "Ruby '63", sub: 'TOP BOOST · CLASS A', cat: 'amp', units: 2, knobStyle: 'chicken', layout: 'amp', led: '#ffae2a', cab: 1,
      face: [0, 1, 2, 3, 4],
      fallback: { knobs: ['Gain', 'Bass', 'Treble', 'Cut', 'Volume'], defaults: [0.45, 0.5, 0.6, 0.3, 0.5], engines: ['Top Boost Chime', 'Normal Warm', 'Brilliant Cut', 'Treble Boost'], usesOs: 1,
        presets: [{ name: 'Jangle Chime', engine: 0, k: [0.45, 0.4, 0.68, 0.3, 0.42] }, { name: 'British Invasion', engine: 0, k: [0.45, 0.5, 0.55, 0.4, 0.7] }, { name: 'Brilliant Cleans', engine: 2, k: [0.45, 0.45, 0.6, 0.5, 0.35] }] } },
    { id: 'lion_68', kind: 'amp', name: "Lion '68", sub: 'SUPER LEAD · 100W PLEXI', cat: 'amp', units: 2, knobStyle: 'ampgold', layout: 'amp', led: '#ff3326', cab: 2,
      face: [0, 1, 2, 3, 4],
      fallback: { knobs: ['Gain', 'Bass', 'Mid', 'Treble', 'Master'], defaults: [0.6, 0.5, 0.6, 0.6, 0.5], engines: ['Super Lead \'68', 'JTM45 Blues', 'JCM800 Hot-Rod', 'Variac Brown'], usesOs: 1,
        presets: [{ name: 'Cranked Plexi', engine: 2, k: [0.6, 0.45, 0.7, 0.65, 0.5] }, { name: 'Classic Crunch', engine: 0, k: [0.6, 0.5, 0.6, 0.6, 0.5] }, { name: 'Blues Breaker', engine: 1, k: [0.6, 0.55, 0.65, 0.5, 0.5] }] } },
    { id: 'recto_dual', kind: 'amp', name: 'Recto Dual', sub: 'HIGH GAIN · DUAL RECTIFIER', cat: 'amp', units: 2, knobStyle: 'knurl', layout: 'amp', led: '#ff1a1a', cab: 3,
      face: [0, 1, 2, 3, 4], short: {Presence: 'Pres'},
      fallback: { knobs: ['Gain', 'Bass', 'Mid', 'Treble', 'Presence'], defaults: [0.6, 0.55, 0.4, 0.6, 0.5], engines: ['Modern Red', 'Vintage Orange', '5150 Tight', 'Boutique Lead'], usesOs: 1,
        presets: [{ name: 'Modern Djent', engine: 2, k: [0.65, 0.55, 0.45, 0.65, 0.6] }, { name: 'Nu-Metal Scoop', engine: 2, k: [0.8, 0.72, 0.22, 0.6, 0.6] }, { name: 'Vintage Raw', engine: 1, k: [0.6, 0.5, 0.55, 0.55, 0.5] }] } },
    { id: 'svt_bass', kind: 'amp', name: 'SVT Classic', sub: 'SUPER VALVE BASS · 300W', cat: 'amp', units: 2, knobStyle: 'silvertop', layout: 'amp', led: '#3d8bff', cab: 4,
      face: [0, 1, 2, 3, 4],
      fallback: { knobs: ['Gain', 'Bass', 'Mid', 'Treble', 'Master'], defaults: [0.35, 0.55, 0.5, 0.5, 0.5], engines: ['SVT 8x10 Warm', 'B-15 Motown', 'Modern Slap', 'Gritty Tube'], usesOs: 1,
        presets: [{ name: 'Motown Thump', engine: 0, k: [0.4, 0.65, 0.5, 0.35, 0.5] }, { name: 'Rock Growl', engine: 1, k: [0.7, 0.55, 0.6, 0.6, 0.55] }, { name: 'Deep Dub', engine: 2, k: [0.35, 0.75, 0.4, 0.3, 0.5] }] } },
    { id: 'jazz_120', kind: 'amp', name: 'Jazz 120', sub: 'STEREO CLEAN · JAZZ CHORUS', cat: 'amp', units: 2, knobStyle: 'boss', layout: 'amp', led: '#2fa8ff', cab: 1,
      face: [0, 1, 2, 3, 4],
      fallback: { knobs: ['Volume', 'Bass', 'Mid', 'Treble', 'Bright'], defaults: [0.4, 0.5, 0.5, 0.5, 0], engines: ['JC-120 Stereo', 'Dumble Clean', 'Dumble ODS', 'Acoustic Studio'], usesOs: 1,
        presets: [{ name: 'Crystal Chorus', engine: 1, k: [0.45, 0.45, 0.5, 0.6, 0.55] }, { name: 'Jazz Box', engine: 0, k: [0.4, 0.55, 0.55, 0.4, 0] }, { name: 'New Wave Shimmer', engine: 2, k: [0.5, 0.4, 0.45, 0.7, 0.6] }] } },

    /* ---- Iteration 3: eight boutique blocks (ids 27..34) ----
     *  files — Mod-Shop file loaders (pickFile {slot, kind}); rate — knob that drives a deco
     *  animation period (seconds, slow at 0 → fast at 1); cycle — engines a face button steps through;
     *  plate — text on a BOSS-style treadle plate (defaults to the name). */
    { id: 'nam_rig', kind: 'amp', name: 'NAM Neural Rig', sub: 'NEURAL AMP MODELER · CAB IR', cat: 'amp', units: 2, knobStyle: 'nam', layout: 'amp', led: '#38f2ff', cab: 3,
      face: [0, 1, 2, 3, 4], deco: 'nam', files: ['nam', 'ir'],
      fallback: { knobs: ['Input', 'Bass', 'Mid', 'Treble', 'Output'], defaults: [0.5, 0.5, 0.5, 0.5, 0.8], engines: ['Boutique Crunch', 'American Clean', 'British Stack', 'Modern Djent'],
        presets: [{ name: 'Neural Crunch', engine: 1, k: [0.55, 0.5, 0.55, 0.55, 0.6] }, { name: 'Neural High-Gain', engine: 1, k: [0.7, 0.55, 0.45, 0.6, 0.55] }, { name: 'Neural Clean', engine: 3, k: [0.4, 0.5, 0.5, 0.55, 0.65] }] } },
    { id: 'fuzz_face', name: "Smiley Fuzz '69", sub: 'GERMANIUM FUZZ', cat: 'drive', units: 1, knobStyle: 'chickblk', layout: 'kfuzz', led: '#ff3b2a',
      face: [0, 2, 1], deco: 'smile',
      fallback: { knobs: ['Volume', 'Fuzz', 'Bias'], defaults: [0.6, 0.7, 0.5], engines: ['Germanium NKT', 'Silicon BC108', 'Octave Fuzz', 'Cleanup Roll-Off'],
        presets: [{ name: 'Hendrix Haze', engine: 0, k: [0.65, 0.85, 0.5] }, { name: 'Cleanup Roll-Back', engine: 0, k: [0.7, 0.45, 0.55] }, { name: 'Velcro Sputter', engine: 2, k: [0.6, 1, 0.15] }] } },
    { id: 'blues_driver', name: 'Blues Driver', sub: 'BLUES OVERDRIVE', plate: 'BD-20', cat: 'drive', units: 1, knobStyle: 'boss', layout: 'k3row', led: '#ff3b30',
      face: [0, 1, 2], foot: [{ label: 'ON', action: 'bypass', style: 'boss' }],
      fallback: { knobs: ['Level', 'Tone', 'Gain'], defaults: [0.6, 0.5, 0.45], engines: ['Classic BD', 'Phat Mod', 'Bluesbreaker', 'Super Crunch'],
        presets: [{ name: 'Edge Push', engine: 0, k: [0.6, 0.5, 0.3] }, { name: 'Texas Lead', engine: 1, k: [0.55, 0.55, 0.7] }, { name: 'Fat Rhythm', engine: 3, k: [0.5, 0.4, 0.55] }] } },
    { id: 'uni_vibe', name: 'Psyche Vibe', sub: "'69 PHOTOCELL CHORUS · VIBRATO", cat: 'mod', units: 1, knobStyle: 'chickblk', layout: 'k3row', led: '#ffb13b',
      face: [0, 1, 2], short: { Intensity: 'Intens' }, deco: 'lamp', rate: { ki: 0, slow: 2.6, fast: 0.14 }, cycle: 2,
      foot: [{ label: 'ON', action: 'bypass' }, { label: 'CHO / VIB', action: 'engine_next' }],
      fallback: { knobs: ['Speed', 'Intensity', 'Volume', 'Throb'], defaults: [0.35, 0.7, 0.65, 0.4], engines: ['Classic Chorus', 'Vibrato', 'Deep Bulb', 'Modern Stereo'],
        presets: [{ name: 'Machine Gun Swirl', engine: 0, k: [0.45, 0.75, 0.6] }, { name: 'Slow Throb', engine: 0, k: [0.15, 0.6, 0.6] }, { name: 'Leslie-ish Vibrato', engine: 1, k: [0.6, 0.5, 0.6] }] } },
    { id: 'pitch_wham', name: 'Whammy Shift', sub: 'POLY PITCH SHIFTER', cat: 'pitch', units: 1, knobStyle: 'knurl', layout: 'k3row', led: '#ff2a2a', expr: true,
      face: [0, 3, 2], deco: 'seg7',
      fallback: { knobs: ['Pedal', 'Detune', 'Tone', 'Mix'], defaults: [1, 0.15, 0.6, 0.6], engines: ['+1 Octave', '-1 Octave', '+2 Octave', '5th Harmony'],
        presets: [{ name: 'Octave Scream', engine: 0, k: [1, 0.1, 0.6, 0.8] }, { name: 'Dive Bomb', engine: 1, k: [1, 0.1, 0.5, 1] }, { name: 'Harmony Fifth', engine: 3, k: [1, 0.2, 0.55, 0.5] }] } },
    { id: 'spring_tank', name: "Surf Tank '63", sub: 'OUTBOARD SPRING REVERB', cat: 'time', units: 1, knobStyle: 'barrel', layout: 'k3row', led: '#ffcf6a',
      face: [0, 2, 1], deco: 'grille',
      fallback: { knobs: ['Dwell', 'Mixer', 'Tone', 'Drip'], defaults: [0.6, 0.45, 0.55, 0.5], engines: ["Surf Drip '63", 'Combo Spring', 'Dark Tank', 'Dub Boing'], additive: 1,
        presets: [{ name: 'Misirlou Drip', engine: 0, k: [0.85, 0.55, 0.7, 0.8] }, { name: 'Amp Spring', engine: 1, k: [0.5, 0.25, 0.55, 0.4] }, { name: 'Dub Splash', engine: 3, k: [0.75, 0.45, 0.45, 0.6] }] } },
    { id: 'rotary_cab', name: 'Leslie Spin 122', sub: 'ROTARY SPEAKER CABINET', cat: 'mod', units: 1, knobStyle: 'oxblood', layout: 'k3row', led: '#ffd27a', expr: true,
      face: [2, 1, 4], deco: 'rotor', rate: { ki: 0, slow: 1.6, fast: 0.3 },
      foot: [{ label: 'ON', action: 'bypass' }, { label: 'SLOW / FAST', action: 'rotor' }],
      fallback: { knobs: ['Speed', 'Horn', 'Drive', 'Distance', 'Mix'], defaults: [0.3, 0.5, 0.3, 0.5, 1], engines: ['Classic 122', '147 Tube', 'Bi-Amp Wide', 'Brake Stop'],
        presets: [{ name: 'Gospel Chorale', engine: 0, k: [0, 0.5, 0.35, 0.5, 1] }, { name: 'Full Tilt', engine: 1, k: [1, 0.55, 0.6, 0.4, 1] }, { name: 'Guitar Swirl', engine: 2, k: [0, 0.6, 0.25, 0.6, 0.7] }] } },
    { id: 'acoustic_sim', name: 'Acoustic Body', sub: 'AC-3 ACOUSTIC SIMULATOR', cat: 'util', units: 1, knobStyle: 'mxr', layout: 'k3row', led: '#7cff6b',
      face: [0, 1, 3], deco: 'rosette',
      fallback: { knobs: ['Body', 'Top', 'Reverb', 'Level'], defaults: [0.5, 0.5, 0.25, 0.6], engines: ['Dreadnought', 'Jumbo', 'Parlour', 'Piezo Sparkle'],
        presets: [{ name: 'Big Dread', engine: 0, k: [0.65, 0.5, 0.2, 0.6] }, { name: 'Parlour Sparkle', engine: 2, k: [0.4, 0.65, 0.25, 0.6] }, { name: 'Stage Piezo', engine: 3, k: [0.5, 0.45, 0.15, 0.6] }] } },

    /* ---- Iteration 4: eight boutique enclosures (ids 35..42) ----
     *  picto — amp knob labels drawn as panel pictograms (aria-label keeps the name);
     *  meter — knob index that lights an LED bar (Bass DI) ; buttons — face pushbuttons that
     *  pick an engine directly (Dimension Rack). */
    { id: 'dumble_ods', kind: 'amp', name: 'Steel String ODS', sub: 'OVERDRIVE SPECIAL · HAND-WIRED', cat: 'amp', units: 2, knobStyle: 'ivory', layout: 'amp', led: '#ff2a1f', cab: 1,
      face: [0, 1, 2, 3, 4],
      fallback: { knobs: ['Volume', 'Bass', 'Mid', 'Treble', 'Ratio'], defaults: [0.45, 0.5, 0.55, 0.55, 0.5], engines: ['Clean Glass', 'Jazz-Rock', 'HRM Overdrive', 'Preamp Boost'], usesOs: 1,
        presets: [{ name: 'Liquid Lead', engine: 2, k: [0.5, 0.45, 0.62, 0.55, 0.7] }, { name: 'Glassy Clean', engine: 0, k: [0.4, 0.4, 0.45, 0.6, 0.2] }, { name: 'Smooth Fusion', engine: 1, k: [0.48, 0.5, 0.7, 0.5, 0.55] }] } },
    { id: 'orange_rock', kind: 'amp', name: 'Tangerine Terror', sub: '100 · BRITISH TUBE HEAD', cat: 'amp', units: 2, knobStyle: 'chickblk', layout: 'amp', led: '#ffa21a', cab: 3,
      face: [0, 1, 2, 3, 4], picto: ['gain', 'bass', 'mid', 'treble', 'vol'],
      fallback: { knobs: ['Gain', 'Bass', 'Mid', 'Treble', 'Master'], defaults: [0.55, 0.55, 0.6, 0.5, 0.5], engines: ['Dirty British', 'Stoner Fuzz', 'Clean Chiming', 'Doom Stack'], usesOs: 1,
        presets: [{ name: 'Stoner Fuzz Wall', engine: 1, k: [0.85, 0.7, 0.65, 0.5, 0.55] }, { name: 'British Crunch', engine: 0, k: [0.55, 0.5, 0.55, 0.6, 0.5] }, { name: 'Clean Headroom', engine: 2, k: [0.2, 0.5, 0.5, 0.55, 0.45] }] } },
    { id: 'bass_di', kind: 'amp', name: 'SansBass DI', sub: 'BASS PREAMP · DRIVE · DI', cat: 'amp', units: 2, knobStyle: 'knurl', layout: 'amp', led: '#38e8ff', cab: 4,
      face: [0, 1, 2, 3, 4], deco: 'ledbar', meter: 0,
      fallback: { knobs: ['Drive', 'Bass', 'Mid', 'Treble', 'Blend'], defaults: [0.4, 0.55, 0.5, 0.5, 0.7], engines: ['Classic SVT Grit', 'Modern Clank', 'Vintage Motown', 'Clean Studio DI'], usesOs: 1,
        presets: [{ name: 'Modern Grind', engine: 1, k: [0.7, 0.6, 0.45, 0.55, 0.55] }, { name: 'Studio DI', engine: 3, k: [0.1, 0.55, 0.5, 0.5, 0.9] }, { name: 'Motown Thump', engine: 2, k: [0.3, 0.65, 0.55, 0.35, 0.75] }] } },
    { id: 'ep_preamp', name: 'EP Tape Preamp', sub: 'ECHOPLEX BOOSTER', cat: 'drive', units: 1, knobStyle: 'dl', layout: 'k3row', led: '#ff3b30',
      face: [0, 1, 2], deco: 'toggle', cycle: 2, tgl: ['+3 DB', 'BRIGHT'],
      fallback: { knobs: ['Boost', 'Tone', 'Warmth'], defaults: [0.4, 0.5, 0.4], engines: ['Vintage +3dB', 'Bright Cut', 'Fat Low', '18V Studio'], usesOs: 1,
        presets: [{ name: 'Always-On Sparkle', engine: 0, k: [0.35, 0.55, 0.4] }, { name: 'Solo Push', engine: 1, k: [0.75, 0.6, 0.35] }, { name: 'Fat Tape', engine: 2, k: [0.5, 0.45, 0.65] }] } },
    { id: 'chainsaw_hm', name: 'Chainsaw', sub: 'HEAVY METAL DISTORTION', plate: 'HM-20', cat: 'drive', units: 1, knobStyle: 'boss', layout: 'k4row', led: '#ff3b1f',
      face: [0, 1, 2, 3], foot: [{ label: 'ON', action: 'bypass', style: 'boss' }],
      fallback: { knobs: ['Level', 'Low', 'High', 'Dist'], defaults: [0.5, 0.6, 0.6, 0.6], engines: ['Swedish Chainsaw', 'Parametric Scoop', 'Tight Modern', 'Doom Wall'], usesOs: 1,
        presets: [{ name: 'Swedish Chainsaw', engine: 0, k: [0.55, 1, 1, 1] }, { name: 'Tight Modern', engine: 2, k: [0.6, 0.5, 0.7, 0.75] }, { name: 'Doom Sludge', engine: 3, k: [0.55, 0.9, 0.35, 0.85] }] } },
    { id: 'micro_gran', name: 'Microcosm', sub: 'GRANULAR MICRO-LOOPER', cat: 'time', units: 1, knobStyle: 'micro', layout: 'k5', led: '#ff7a6b',
      face: [0, 1, 2, 3, 4], short: { Activity: 'Activ', Repeats: 'Rpts' }, deco: 'matrix', rate: { ki: 0, slow: 2.4, fast: 0.25 },
      foot: [{ label: 'ON', action: 'bypass' }, { label: 'HOLD', action: 'hold' }],
      fallback: { knobs: ['Activity', 'Repeats', 'Space', 'Filter', 'Mix'], defaults: [0.5, 0.35, 0.5, 0.6, 0.4], engines: ['Mosaic Clouds', 'Glitch Arp', 'Reverse Swell', 'Freeze Drone'], additive: 1, usesTempo: 1,
        presets: [{ name: 'Glass Mosaic', engine: 0, k: [0.6, 0.45, 0.5, 0.6, 0.5] }, { name: 'Reverse Swell', engine: 2, k: [0.4, 0.55, 0.6, 0.55, 0.45] }, { name: 'Freeze Pad', engine: 3, k: [0.3, 0.75, 0.7, 0.5, 0.55] }] } },
    { id: 'arcade_crush', name: 'Arcade Crush', sub: '8-BIT BIT CRUSHER', cat: 'pitch', units: 1, knobStyle: 'arcade', layout: 'k3row', led: '#ff3df2',
      face: [0, 1, 3], deco: 'pixels', rate: { ki: 0, slow: 1.6, fast: 0.12 },
      fallback: { knobs: ['Sample', 'Bits', 'Filter', 'Mix'], defaults: [0.45, 0.45, 0.6, 0.7], engines: ['8-Bit Reduce', 'Ring-Mod Synth', 'Stutter Gate', 'Atari Fuzz'], usesTempo: 1,
        presets: [{ name: 'Console Crunch', engine: 0, k: [0.3, 0.3, 0.6, 0.7] }, { name: 'Ring-Mod Synth', engine: 1, k: [0.5, 0.45, 0.65, 0.6] }, { name: 'Stutter Gate', engine: 2, k: [0.6, 0.5, 0.55, 0.65] }] } },
    { id: 'dim_rack', name: 'Dimension Rack', sub: 'STEREO SPATIAL EXPANDER', cat: 'util', units: 1.5, knobStyle: 'knurl', layout: 'k3row', led: '#c9a6ff',
      face: [0, 1, 3], deco: 'dimbtns', buttons: ['1', '2', '3', '4'],
      fallback: { knobs: ['Detune', 'Spread', 'Tone', 'Mix'], defaults: [0.32, 0.6, 0.6, 0.5], engines: ['MicroPitch \u00b19c', 'Dimension 4-Btn', 'Haas Studio', 'Mono-Safe Wide'],
        presets: [{ name: 'MicroPitch Widen', engine: 0, k: [0.32, 0.6, 0.6, 0.45] }, { name: 'Keys Dimension', engine: 1, k: [0.25, 0.75, 0.6, 0.55] }, { name: 'Mono-Safe Mix Bus', engine: 3, k: [0.2, 0.7, 0.6, 0.4] }] } },

    /* ---- Iteration 5: eight boutique enclosures (ids 43..50) ----
     *  glow — knob index that sets the tube-window glow (Butler Tube Drive) or the GR meter needle
     *  (vuInvert: the needle swings as that knob goes DOWN, e.g. a Threshold knob)
     *  (Bus Glue 4000); waves — engine pushbuttons drawn as waveform LEDs (Synth-9); dial — engine
     *  mode dial graphic (Space Echo RE-200, click = next mode); pulse — the LED blinks at the
     *  rate of knob pulse.ki (Ring Thing carrier LED). */
    { id: 'soldano_100', kind: 'amp', name: 'SLO-100', sub: 'SUPER LEAD OVERDRIVE · HOT-ROD', cat: 'amp', units: 2, knobStyle: 'slo', layout: 'amp', led: '#e0247a', cab: 3,
      face: [0, 1, 2, 3, 4], short: { Presence: 'Pres', Preamp: 'Preamp' },
      fallback: { knobs: ['Preamp', 'Bass', 'Middle', 'Treble', 'Presence'], defaults: [0.62, 0.5, 0.6, 0.55, 0.5], engines: ['Overdrive Lead', 'Normal Crunch', 'Clean Sparkle', 'Hot-Rod Plus'], usesOs: 1,
        presets: [{ name: 'Liquid Hot-Rod Lead', engine: 0, k: [0.78, 0.5, 0.62, 0.55, 0.55] }, { name: 'Crunch Rhythm', engine: 1, k: [0.6, 0.55, 0.55, 0.6, 0.5] }, { name: 'Glassy Clean', engine: 2, k: [0.35, 0.5, 0.5, 0.62, 0.45] }] } },
    { id: 'hiwatt_100', kind: 'amp', name: 'Hi-Wattage', sub: 'DR103 · CUSTOM 100', cat: 'amp', units: 2, knobStyle: 'hiwatt', layout: 'amp', led: '#ff2a22', cab: 2,
      face: [0, 1, 2, 3, 4], short: { Brilliant: 'Bright' },
      fallback: { knobs: ['Normal', 'Brilliant', 'Bass', 'Treble', 'Master'], defaults: [0.5, 0.45, 0.5, 0.55, 0.55], engines: ['DR103 Clean Power', 'Cranked Brilliant', 'Linked Channels', 'Bass Head'], usesOs: 1,
        presets: [{ name: "Who's Next Power", engine: 1, k: [0.55, 0.7, 0.55, 0.6, 0.75] }, { name: 'Huge Clean', engine: 0, k: [0.45, 0.35, 0.55, 0.55, 0.55] }, { name: 'Linked Roar', engine: 2, k: [0.65, 0.65, 0.5, 0.55, 0.7] }] } },
    { id: 'tube_driver', name: 'Butler Tube Drive', sub: '12AX7 VACUUM TUBE OVERDRIVE', cat: 'drive', units: 1, knobStyle: 'knurl', layout: 'k4row', led: '#ff5a1f',
      face: [0, 1, 2, 3], short: { 'Out Level': 'Level', 'Hi Treble': 'Treble' }, deco: 'tube', glow: 0,
      fallback: { knobs: ['Drive', 'Bass', 'Treble', 'Level'], defaults: [0.5, 0.5, 0.55, 0.55], engines: ['Tube Drive', 'Bias Hot', 'Clean Boost', 'Lead Saturation'], usesOs: 1,
        presets: [{ name: 'Gilmour Lead', engine: 3, k: [0.7, 0.45, 0.6, 0.55] }, { name: 'Warm Push', engine: 0, k: [0.4, 0.55, 0.5, 0.6] }, { name: 'Clean Tube Lift', engine: 2, k: [0.2, 0.5, 0.55, 0.7] }] } },
    { id: 'octave_fuzz', name: "Octavia '67", sub: 'OCTAVE FUZZ', cat: 'drive', units: 1, knobStyle: 'chrome', layout: 'k4row', led: '#ff3b2a',
      face: [0, 1, 2, 3],
      fallback: { knobs: ['Boost', 'Fuzz', 'Tone', 'Level'], defaults: [0.5, 0.6, 0.55, 0.6], engines: ["Classic '67", 'Sub-Octave', 'Ring-Fuzz', 'Clean Oct-Up'],
        presets: [{ name: 'Purple Octave', engine: 0, k: [0.6, 0.8, 0.6, 0.6] }, { name: 'Sub Growl', engine: 1, k: [0.5, 0.7, 0.4, 0.6] }, { name: 'Ring Sputter', engine: 2, k: [0.7, 1, 0.55, 0.55] }] } },
    { id: 'synth_9', name: 'Synth-9', sub: 'ANALOG SYNTH MACHINE', cat: 'dyn', units: 1, knobStyle: 'micro', layout: 'k4row', led: '#ff5aa8',
      face: [0, 1, 2, 3], short: { Cutoff: 'Cutoff', Resonance: 'Reso', Envelope: 'Env' }, deco: 'waves',
      fallback: { knobs: ['Cutoff', 'Reso', 'Env', 'Synth', 'Dry'], defaults: [0.55, 0.4, 0.5, 0.7, 0.3], engines: ['Saw Lead', 'Square Bass', 'Sine Pad', 'Triangle Sweep'],
        presets: [{ name: 'OB Brass', engine: 0, k: [0.6, 0.35, 0.55, 0.8, 0.2] }, { name: 'Square Sub', engine: 1, k: [0.4, 0.3, 0.35, 0.85, 0.15] }, { name: 'Glass Pad', engine: 2, k: [0.7, 0.45, 0.25, 0.7, 0.35] }] } },
    { id: 'ring_thing', name: 'Ring Thing', sub: 'MF-102 RING MODULATOR', cat: 'mod', units: 1.5, knobStyle: 'moog', layout: 'k5', led: '#ffb02a',
      face: [0, 1, 2, 3, 4], short: { Frequency: 'Freq', 'LFO Amount': 'LFO Amt', 'LFO Rate': 'Rate' }, pulse: { ki: 1, slow: 2.2, fast: 0.09 },
      fallback: { knobs: ['Freq', 'Rate', 'Amount', 'Drive', 'Mix'], defaults: [0.45, 0.3, 0.25, 0.3, 0.7], engines: ['Classic Ring', 'Carrier Trem', 'Synth Bell', 'Sub-Harmonic'],
        presets: [{ name: 'Dalek Bells', engine: 2, k: [0.6, 0.2, 0.25, 0.3, 0.65] }, { name: 'Pulse Trem', engine: 1, k: [0.2, 0.55, 0.8, 0.25, 0.7] }, { name: 'Clangorous Lead', engine: 0, k: [0.7, 0.3, 0.35, 0.5, 0.55] }] } },
    { id: 'space_echo', name: 'Space Echo', sub: 'RE-200 TAPE ECHO · REVERB', cat: 'time', units: 1.5, knobStyle: 'dl', layout: 'k4row', led: '#3dff6e',
      face: [0, 1, 2, 3], short: { 'Repeat Rate': 'Rate', Intensity: 'Intens', 'Echo Volume': 'Echo', 'Reverb Volume': 'Reverb' }, deco: 'dial',
      foot: [{ label: 'ON', action: 'bypass' }, { label: 'TAP', action: 'tap' }],
      fallback: { knobs: ['Rate', 'Intens', 'Echo', 'Reverb', 'Tone'], defaults: [0.45, 0.4, 0.45, 0.3, 0.5], engines: ['Head 1', 'Heads 1+2', 'Heads 2+3', 'All Heads + Verb'], additive: 1, usesTempo: 1,
        presets: [{ name: 'Dub Siren', engine: 3, k: [0.5, 0.72, 0.6, 0.35, 0.45] }, { name: 'Slapback', engine: 0, k: [0.2, 0.15, 0.45, 0.1, 0.55] }, { name: 'Wobbly Heads', engine: 2, k: [0.55, 0.5, 0.5, 0.4, 0.4] }] } },
    { id: 'bus_glue', name: 'Bus Glue 4000', sub: 'STUDIO BUS COMPRESSOR', cat: 'dyn', units: 1.5, knobStyle: 'knurl', layout: 'k4row', led: '#ffcf3a',
      face: [0, 1, 2, 3], short: { Threshold: 'Thresh', Compress: 'Comp', Release: 'Rel', Attack: 'Atk' }, deco: 'vu', glow: 0, vuInvert: true,
      fallback: { knobs: ['Threshold', 'Ratio', 'Attack', 'Makeup', 'Mix'], defaults: [0.5, 0.4, 0.4, 0.25, 1], engines: ['Bus 4:1 Glue', 'Heavy Nuke', 'Tape Limiter', 'Parallel Punch'],
        presets: [{ name: 'Mix Bus Glue', engine: 0, k: [0.6, 0.35, 0.6, 0.2, 1] }, { name: 'Smooth Limit', engine: 2, k: [0.5, 0.3, 0.4, 0.3, 1] }, { name: 'Drum Smash', engine: 3, k: [0.2, 0.8, 0.3, 0.5, 0.5] }] } },

    /* ---- Iteration 6: ten boutique enclosures (ids 51..60) ----
     *  duoled — two face LEDs (OD / BOOST) that follow bypass and the odd engines (King of Tone);
     *  steps — 8 sequencer step LEDs running at rate.ki (Seek-Wah); frost — FREEZE window lit while
     *  the hold footswitch is latched (SuperEgo); cabs — dual speaker cones + IR file badge in the
     *  grille (Cab Studio, a two-unit cab chassis in Utility). */
    { id: 'peavey_5150', kind: 'amp', name: 'Block Letter 5150', sub: '120W HIGH-GAIN · LEAD / RHYTHM', cat: 'amp', units: 2, knobStyle: 'chickblk', layout: 'amp', led: '#ff1a1a', cab: 3,
      face: [0, 1, 2, 3, 4], short: { 'Pre Gain': 'Pre', 'Post Gain': 'Post', Resonance: 'Reso', Presence: 'Pres' },
      fallback: { knobs: ['Pre Gain', 'Low', 'Mid', 'High', 'Post'], defaults: [0.62, 0.55, 0.45, 0.6, 0.5], engines: ['Lead Channel', 'Rhythm Crunch', 'Rhythm Clean', 'Bright Lead'], usesOs: 1,
        presets: [{ name: 'Lead Channel Chug', engine: 0, k: [0.72, 0.6, 0.4, 0.62, 0.5] }, { name: 'Crunch Rhythm', engine: 1, k: [0.55, 0.55, 0.5, 0.6, 0.5] }, { name: 'Bright Solo', engine: 3, k: [0.8, 0.5, 0.55, 0.7, 0.55] }] } },
    { id: 'tweed_champ', kind: 'amp', name: "Tweed Champ '57", sub: '5F1 · SINGLE-ENDED CLASS A', cat: 'amp', units: 2, knobStyle: 'bakelite', layout: 'amp', led: '#ffb030', cab: 0,
      face: [0, 1, 2, 3, 4],
      fallback: { knobs: ['Volume', 'Treble', 'Bass', 'Sag', 'Level'], defaults: [0.55, 0.55, 0.5, 0.5, 0.5], engines: ['5F1 Champ', 'Tweed Deluxe', 'Cranked Small Box', 'Harp Mic'], usesOs: 1,
        presets: [{ name: 'Studio Champ', engine: 0, k: [0.55, 0.55, 0.5, 0.45, 0.5] }, { name: 'Cranked Tweed', engine: 2, k: [0.85, 0.6, 0.55, 0.7, 0.45] }, { name: 'Blues Harp', engine: 3, k: [0.7, 0.45, 0.6, 0.6, 0.5] }] } },
    { id: 'friedman_be', kind: 'amp', name: 'Brown Eye 100', sub: 'HAND-WIRED · BRITISH MOD', cat: 'amp', units: 2, knobStyle: 'whiteptr', layout: 'amp', led: '#ff3a1f', cab: 2,
      face: [0, 1, 2, 3, 4], short: { Presence: 'Pres' },
      fallback: { knobs: ['Gain', 'Bass', 'Mid', 'Treble', 'Presence'], defaults: [0.6, 0.5, 0.6, 0.58, 0.5], engines: ['BE Channel', 'HBE Saturated', 'Clean Channel', 'Tight Switch'], usesOs: 1,
        presets: [{ name: 'Brown Eye Crunch', engine: 0, k: [0.6, 0.5, 0.62, 0.58, 0.5] }, { name: 'HBE Lead', engine: 1, k: [0.78, 0.5, 0.65, 0.6, 0.55] }, { name: 'Plexi Clean', engine: 2, k: [0.35, 0.5, 0.55, 0.6, 0.45] }] } },
    { id: 'king_tone', name: 'King of Tone', sub: 'DUAL OVERDRIVE · OD / BOOST', cat: 'drive', units: 1, knobStyle: 'chrome', layout: 'k3row', led: '#ff3b2a',
      face: [0, 1, 2], deco: 'duoled', cycle: 2,
      foot: [{ label: 'OD', action: 'bypass' }, { label: 'BOOST', action: 'engine_next' }],
      fallback: { knobs: ['Volume', 'Drive', 'Tone', 'Boost'], defaults: [0.5, 0.45, 0.55, 0.5], engines: ['OD Side', 'OD + Boost', 'Distortion Mode', 'Clean Boost'], usesOs: 1,
        presets: [{ name: 'Edge of Breakup', engine: 0, k: [0.55, 0.35, 0.55, 0.4] }, { name: 'Stacked Lead', engine: 1, k: [0.55, 0.6, 0.6, 0.65] }, { name: 'Dist Mode Crunch', engine: 2, k: [0.5, 0.7, 0.5, 0.45] }] } },
    { id: 'harm_perc', name: 'Harmonic Percolator', sub: 'TRANSISTOR HARMONIC DISTORTION', cat: 'drive', units: 1, knobStyle: 'mxr', layout: 'k3row', led: '#ff3326',
      face: [0, 1, 2], short: { Harmonics: 'Harm', Balance: 'Bal' }, deco: 'toggle', cycle: 2, tgl: ['VINT', 'HOT'],
      fallback: { knobs: ['Harmonics', 'Balance', 'Tone'], defaults: [0.55, 0.5, 0.5], engines: ["Vintage '73", 'Hot Bias', 'Gated Sputter', 'Fat Bass'], usesOs: 1,
        presets: [{ name: 'Albini Snarl', engine: 0, k: [0.75, 0.55, 0.5] }, { name: 'Hot Bias Roar', engine: 1, k: [0.65, 0.5, 0.6] }, { name: 'Sputter Gate', engine: 2, k: [0.5, 0.45, 0.4] }] } },
    { id: 'slow_gear', name: 'Slow Gear', sub: 'ATTACK SWELL', plate: 'SG-1', cat: 'dyn', units: 1, knobStyle: 'boss', layout: 'k3row', led: '#ff3b2a', expr: true,
      face: [0, 1, 2], short: { Sensitivity: 'Sens' }, foot: [{ label: 'ON', action: 'bypass', style: 'boss' }],
      fallback: { knobs: ['Sens', 'Attack', 'Level'], defaults: [0.5, 0.45, 0.6], engines: ['Classic Swell', 'Reverse Bow', 'Pad Fade', 'Dynamic Swell'],
        presets: [{ name: 'Violin Swell', engine: 0, k: [0.55, 0.5, 0.6] }, { name: 'Reverse Bow', engine: 1, k: [0.6, 0.7, 0.6] }, { name: 'Slow Pad', engine: 2, k: [0.45, 0.85, 0.65] }] } },
    { id: 'seek_wah', name: 'Seek-Wah', sub: '8-STEP SEQUENCED FILTER', cat: 'dyn', units: 1, knobStyle: 'pastel', layout: 'k4row', led: '#ff2a2a',
      face: [0, 1, 2, 3], short: { Resonance: 'Reso', Speed: 'Speed' }, deco: 'steps', rate: { ki: 0, slow: 1.6, fast: 0.12 },
      fallback: { knobs: ['Speed', 'Glide', 'Reso', 'Mix'], defaults: [0.5, 0.3, 0.55, 0.8], engines: ['8-Step Seq', '4-Step Seq', 'Random S&H', 'Envelope Seek'], usesTempo: 1,
        presets: [{ name: 'Stepped Funk', engine: 0, k: [0.5, 0.2, 0.6, 0.85] }, { name: 'Quarter Chop', engine: 1, k: [0.4, 0.15, 0.5, 0.8] }, { name: 'Robot S&H', engine: 2, k: [0.65, 0.35, 0.7, 0.75] }] } },
    { id: 'vb20_vib', name: 'VB-20', sub: 'TRUE PITCH VIBRATO', plate: 'VB-20', cat: 'mod', units: 1, knobStyle: 'boss', layout: 'k4row', led: '#ff3b2a',
      face: [0, 1, 2, 3], pulse: { ki: 0, slow: 1.4, fast: 0.1 }, foot: [{ label: 'ON', action: 'bypass', style: 'boss' }],
      fallback: { knobs: ['Rate', 'Depth', 'Rise', 'Mix'], defaults: [0.45, 0.4, 0.2, 1], engines: ['Vibrato', 'Latch Rise', 'Unlatch', 'Chorus Blend'],
        presets: [{ name: 'Warble Lead', engine: 0, k: [0.45, 0.45, 0.15, 1] }, { name: 'Slow Rise', engine: 1, k: [0.35, 0.5, 0.7, 1] }, { name: 'Leslie-ish', engine: 3, k: [0.6, 0.35, 0.1, 0.6] }] } },
    { id: 'freeze_pad', name: 'SuperEgo', sub: 'SYNTH ENGINE · FREEZE', cat: 'time', units: 1, knobStyle: 'machined', layout: 'k3row', led: '#7fe6ff',
      face: [0, 1, 3], short: { Glissando: 'Gliss' }, deco: 'frost',
      foot: [{ label: 'ON', action: 'bypass' }, { label: 'FREEZE', action: 'infinite' }],
      fallback: { knobs: ['Speed', 'Gliss', 'Dry', 'Effect'], defaults: [0.5, 0.3, 0.8, 0.6], engines: ['Latch Freeze', 'Momentary', 'Auto Swell', 'Shimmer Freeze'], additive: 1,
        presets: [{ name: 'Infinite Pad', engine: 0, k: [0.4, 0.3, 0.7, 0.7] }, { name: 'Glide Drone', engine: 2, k: [0.6, 0.7, 0.75, 0.6] }, { name: 'Shimmer Hold', engine: 3, k: [0.5, 0.4, 0.65, 0.75] }] } },
    { id: 'cab_studio', kind: 'amp', name: 'Cab Studio', sub: 'DUAL-IR CABINET LOADER', cat: 'util', units: 2, knobStyle: 'knurl', layout: 'amp', led: '#7fd8ff', cab: 3,
      face: [0, 1, 2, 3, 4], short: { 'Mic Mix': 'Mix', 'Low Cut': 'Lo Cut', 'High Cut': 'Hi Cut' }, deco: 'cabs', files: ['ir'],
      fallback: { knobs: ['Mix', 'Lo Cut', 'Hi Cut', 'Room', 'Level'], defaults: [0.5, 0.2, 0.75, 0.25, 0.7], engines: ['Dual IR Blend', 'IR A Only', 'IR B Only', 'Stereo Wide A/B'],
        presets: [{ name: 'Dual-Mic Blend', engine: 0, k: [0.5, 0.2, 0.75, 0.2, 0.7] }, { name: 'Tight Close Mic', engine: 1, k: [0.3, 0.3, 0.65, 0.1, 0.7] }, { name: 'Wide Stereo Cabs', engine: 3, k: [0.5, 0.15, 0.8, 0.35, 0.65] }] } },

    /* ---- Iteration 7: eight boutique enclosures (ids 61..68) ----
     *  expr — Mod-Shop expression pedal (CC#11). cry_wah, pitch_wham, rotary_cab, slow_gear,
     *         plus q_tron (DSP sweeps its Range knob);
     *  slide — knob index that moves a face graphic (Echoplex Time, Plate Damping);
     *  chleds — dual channel LEDs; odd engines light blue (Ch4 / Clean Glass);
     *  badge + crest — chrome grille badge (Flip-Top);
     *  knobOf — per-knob style when the hero knob differs from the trims (Rangemaster).
     *  Fallbacks mirror src/hb_pedals.h so a missing dsp-catalog entry still draws the real face. */
    { id: 'bassman_59', kind: 'amp', name: "Tweed Bassman '59", sub: 'TWEED 4x10 · 1959', cat: 'amp', units: 2, knobStyle: 'brownch', layout: 'amp', led: '#ffb030', cab: 0,
      face: [0, 1, 2, 3, 4], short: { Presence: 'Pres' },
      fallback: { knobs: ['Volume', 'Bass', 'Mid', 'Treble', 'Presence'], defaults: [0.45, 0.5, 0.55, 0.55, 0.45], engines: ['Normal Warm', 'Bright Twang', 'Jumped Channels', 'Hot Blues'], usesOs: 1,
        presets: [{ name: 'Normal Channel Blues', engine: 0, k: [0.45, 0.5, 0.55, 0.5, 0.4] }, { name: 'Bright Twang Lead', engine: 1, k: [0.5, 0.45, 0.4, 0.65, 0.55] }, { name: 'Jumped Plexi', engine: 2, k: [0.55, 0.5, 0.6, 0.55, 0.5] }, { name: 'Hot Blues Crunch', engine: 3, k: [0.65, 0.5, 0.55, 0.5, 0.4] }] } },
    { id: 'bogner_ub', kind: 'amp', name: 'Uber-Gain 120', sub: 'UBER · DUAL CHANNEL', cat: 'amp', units: 2, knobStyle: 'skirt', layout: 'amp', led: '#ff2a3a', cab: 3, deco: 'chleds',
      face: [0, 1, 2, 3, 4], short: { Presence: 'Pres' },
      fallback: { knobs: ['Gain', 'Bass', 'Mid', 'Treble', 'Presence'], defaults: [0.45, 0.5, 0.5, 0.5, 0.45], engines: ['Ch3 Tight', 'Ch4 Mega', 'Vintage Crunch', 'Clean Glass'], usesOs: 1,
        presets: [{ name: 'Tight Ch3 Rhythm', engine: 0, k: [0.5, 0.45, 0.5, 0.55, 0.5] }, { name: 'Mega Ch4 Lead', engine: 1, k: [0.6, 0.4, 0.45, 0.55, 0.5] }, { name: 'Vintage Crunch', engine: 2, k: [0.5, 0.5, 0.55, 0.5, 0.45] }, { name: 'Clean Glass Channel', engine: 3, k: [0.4, 0.5, 0.45, 0.6, 0.5] }] } },
    { id: 'ampeg_b15', kind: 'amp', name: 'Flip-Top B-15', sub: 'PORTAFLEX · 1x15', cat: 'amp', units: 2, knobStyle: 'chrome', layout: 'amp', led: '#245bff', cab: 5, deco: 'badge', crest: 'B-15',
      face: [0, 1, 2, 3, 4],
      fallback: { knobs: ['Volume', 'Bass', 'Treble', 'Sag', 'Master'], defaults: [0.4, 0.55, 0.45, 0.55, 0.5], engines: ["'64 Motown", 'Warm Finger', 'Flatwound Thump', 'Driven Tube'], usesOs: 1,
        presets: [{ name: 'Motown Jamerson', engine: 0, k: [0.45, 0.6, 0.4, 0.55, 0.5] }, { name: 'Warm Fingerstyle', engine: 1, k: [0.35, 0.6, 0.4, 0.4, 0.55] }, { name: 'Flatwound Thump', engine: 2, k: [0.4, 0.7, 0.3, 0.6, 0.5] }, { name: 'Driven Tube Growl', engine: 3, k: [0.6, 0.55, 0.45, 0.7, 0.45] }] } },
    { id: 'zen_drive', name: 'Zen Drive', sub: 'D-STYLE OVERDRIVE', cat: 'drive', units: 1, knobStyle: 'zenptr', layout: 'k4row', led: '#c8a25a', deco: 'enso',
      face: [0, 1, 2, 3], short: { Volume: 'Vol' },
      fallback: { knobs: ['Volume', 'Gain', 'Tone', 'Voice'], defaults: [0.6, 0.4, 0.55, 0.5], engines: ['Classic Zen', 'Warm Jazz', 'Voice Bright', 'High Gain'], usesOs: 1,
        presets: [{ name: 'Classic Dumble Box', engine: 0, k: [0.6, 0.45, 0.55, 0.5] }, { name: 'Warm Jazz Comp', engine: 1, k: [0.55, 0.35, 0.4, 0.35] }, { name: 'Bright Voice', engine: 2, k: [0.6, 0.4, 0.65, 0.7] }, { name: 'High Gain Sing', engine: 3, k: [0.55, 0.6, 0.5, 0.55] }] } },
    { id: 'treble_boost', name: "Rangemaster '66", sub: 'TREBLE BOOST', cat: 'drive', units: 1, knobStyle: 'redchick', layout: 'krange', led: '#ff2a22',
      knobOf: { 0: 'redchick', 1: 'minitrim', 3: 'minitrim' }, face: [0, 1, 3], short: { Level: 'Level' },
      fallback: { knobs: ['Boost', 'Range', 'Tone', 'Level'], defaults: [0.45, 0.6, 0.55, 0.55], engines: ['Classic Treble', 'Full-Range', 'Mid Boost', 'OC44 Sizzle'], usesOs: 1,
        presets: [{ name: 'Clapton Beano', engine: 0, k: [0.55, 0.35, 0.6, 0.55] }, { name: 'Full Range Push', engine: 1, k: [0.5, 0.8, 0.5, 0.6] }, { name: 'Mid Hump', engine: 2, k: [0.5, 0.6, 0.55, 0.55] }, { name: 'OC44 Sizzle', engine: 3, k: [0.6, 0.3, 0.65, 0.5] }] } },
    { id: 'q_tron', name: 'Q-Tron', sub: 'ENVELOPE FILTER', cat: 'dyn', units: 1, knobStyle: 'knurl', layout: 'k3row', led: '#ffe14a', deco: 'peak', glow: 1, expr: true,
      face: [0, 1, 2], short: { Drive: 'Drive' },
      fallback: { knobs: ['Drive', 'Peak', 'Range', 'Mix'], defaults: [0.45, 0.5, 0.55, 0.85], engines: ['LP Funk', 'BP Vocal', 'HP Disco', 'Reverse Sweep'],
        presets: [{ name: 'Funk LP Quack', engine: 0, k: [0.55, 0.55, 0.6, 0.9] }, { name: 'Vocal Bandpass', engine: 1, k: [0.5, 0.6, 0.55, 0.85] }, { name: 'Disco Highpass', engine: 2, k: [0.5, 0.45, 0.6, 0.8] }, { name: 'Reverse Down Sweep', engine: 3, k: [0.55, 0.5, 0.65, 0.85] }] } },
    { id: 'ep3_echo', name: 'Echoplex EP-300', sub: 'TAPE ECHO', cat: 'time', units: 1.5, knobStyle: 'dl', layout: 'k3row', led: '#ff3b30', deco: 'tapehd', slide: 0,
      face: [0, 1, 2], short: { Sustain: 'Sus', 'Echo Vol': 'Echo' },
      foot: [{ label: 'ON', action: 'bypass' }, { label: 'TAP', action: 'tap' }],
      fallback: { knobs: ['Time', 'Sustain', 'Echo Vol', 'Flutter', 'Tone'], defaults: [0.4, 0.35, 0.4, 0.25, 0.55], engines: ['Fresh Tape', 'Aged Flutter', "Slapback '55", 'Self-Oscillate'], additive: 1, usesTempo: 1,
        presets: [{ name: 'Fresh Reel Echo', engine: 0, k: [0.45, 0.4, 0.45, 0.25, 0.6] }, { name: 'Aged Wow Flutter', engine: 1, k: [0.5, 0.45, 0.4, 0.6, 0.4] }, { name: "Slapback Fifty-Five", engine: 2, k: [0.4, 0.15, 0.5, 0.15, 0.55] }, { name: 'Runaway Head', engine: 3, k: [0.55, 0.72, 0.35, 0.3, 0.5] }] } },
    { id: 'plate_140', name: 'Studio Plate 140', sub: 'PLATE REVERB', cat: 'time', units: 1.5, knobStyle: 'knurl', layout: 'k3row', led: '#ffb030', deco: 'damper', slide: 2,
      face: [0, 2, 4], short: { Damping: 'Damp', 'Pre-Delay': 'Pre', 'Low Cut': 'Lo Cut' },
      fallback: { knobs: ['Decay', 'Pre-Delay', 'Damping', 'Low Cut', 'Mix'], defaults: [0.5, 0.2, 0.55, 0.35, 0.4], engines: ['Bright Steel', 'Warm Gold', 'Vocal Short', 'Huge Cathedral'], additive: 1,
        presets: [{ name: 'Bright Vocal Plate', engine: 0, k: [0.55, 0.15, 0.7, 0.4, 0.4] }, { name: 'Warm Gold Plate', engine: 1, k: [0.6, 0.2, 0.4, 0.25, 0.4] }, { name: 'Short Vocal', engine: 2, k: [0.4, 0.1, 0.55, 0.45, 0.35] }, { name: 'Cathedral Wash', engine: 3, k: [0.75, 0.25, 0.5, 0.3, 0.45] }] } },
  ];

  /* Fallback tables (used only if dsp-catalog.js is missing a pedal). */
  const FALLBACK = {
    knobs: ['Level', 'Tone', 'Mix'], defaults: [0.5, 0.5, 1], engines: ['Classic'], category: 'utility', additive: 0, usesOs: 0, usesTempo: 0,
  };

  function deepKeysFor(d, cat, look) {
    if (look.kind === 'amp') return ['subdiv', 'tone_trim', 'width', 'voltage'].concat(d.usesOs ? ['os'] : [], ['trim']);
    const keys = [];
    if (d.usesOs) keys.push('voltage', 'os');
    if (d.usesTempo) keys.push('subdiv');
    if (d.additive) keys.push('trails');
    keys.push('mix');
    if (cat !== 'drive' && cat !== 'dyn') keys.push('width');
    keys.push('tone_trim', 'trim');
    return keys;
  }

  HB.PEDALS = LOOKS.map(function (look) {
    /* Until src/ ships a block, its look carries fallback tables with the same
     * ids so the UI can show (and the Vault can offer) it; dsp-catalog.js wins. */
    const fromDsp = !!DSP.pedals[look.id];
    const d = fromDsp ? DSP.pedals[look.id] : Object.assign({}, FALLBACK, look.fallback || {});
    const knobs = d.knobs.map(function (label, i) {
      const f = (look.fmt && look.fmt[i]) || {};
      return {
        label: label,
        short: (look.short && (look.short[label] || look.short[i])) || label,
        def: d.defaults[i] != null ? d.defaults[i] : 0.5,
        fmt: f.fmt || (/^mix$/i.test(label) ? 'pct' : 'dial'),
        range: f.range,
      };
    });
    const face = (look.face || knobs.map(function (_, i) { return i; })).filter(function (i) { return i < knobs.length; });
    let deepDefs = null;
    if (look.kind === 'amp') {
      deepDefs = Object.assign({}, HB.AMP_DEEP, { subdiv: Object.assign({}, HB.AMP_DEEP.subdiv, { def: look.cab || 0 }) });
    }
    const presets = fromDsp ? (DSP.pedalPresets[look.id] || []) : ((look.fallback && look.fallback.presets) || []);
    return Object.assign({}, look, {
      kind: look.kind || 'pedal',
      files: look.files || [],
      fromDsp: fromDsp,
      deepDefs: deepDefs,
      homage: d.homage || '',
      knobs: knobs,
      face: face,
      hidden: knobs.map(function (_, i) { return i; }).filter(function (i) { return face.indexOf(i) < 0; }),
      engines: d.engines.slice(),
      deep: deepKeysFor(d, look.cat, look),
      presets: presets.map(function (p) { return { name: p.name, engine: p.engine, k: p.k.slice() }; }),
    });
  });

  HB.PEDAL_BY_ID = {};
  HB.PEDALS.forEach(function (p) { HB.PEDAL_BY_ID[p.id] = p; });

  /* Full-board factory presets: slot 0..5 = Row 1, 6..11 = Row 2 (src/hb_presets.h). */
  HB.BOARD_PRESETS = DSP.boardPresets.map(function (b) {
    return { name: b.name, category: b.category, flow: b.flow, slots: b.slots, pickup: b.pickup };
  });

  /* Preset Browser tabs. A preset belongs to a tab when its category starts
   * with the tab label (so "Vocal / Synth / DJ FX" lands in "Vocal / Synth / DJ"). */
  HB.PRESET_TABS = [
    { id: 'all', label: 'All', color: '#c77dff' },
    { id: 'rock', label: 'Classic Rock & Blues', color: '#e6b84e' },
    { id: 'clean', label: 'Clean & Boutique', color: '#63f1ff' },
    { id: 'ambient', label: 'Ambient & Shoegaze', color: '#9d8cff' },
    { id: 'metal', label: 'Modern Metal & Prog', color: '#ff5468' },
    { id: 'bass', label: 'Bass Rigs', color: '#57f2a0' },
    { id: 'synth', label: 'Vocal / Synth / DJ', color: '#ff7ad1' },
    { id: 'user', label: 'User', color: '#ffd27a' },
  ];

  /* Pedalboard deck finishes (persisted per viewer in localStorage). */
  HB.DECKS = [
    { id: 'pedaltrain', label: 'Dark Pedaltrain', hint: 'Anodized aluminium rails, walnut cheeks', sw: 'linear-gradient(135deg, #3a3d44 0 55%, #6b3f1f 55%)' },
    { id: 'tweed', label: 'Vintage Tweed', hint: 'Lacquered tweed, oxblood rail', sw: 'repeating-linear-gradient(45deg, #d9c08a 0 2px, #a9874e 2px 4px)' },
    { id: 'walnut', label: 'Walnut Boutique', hint: 'Hand-oiled walnut slats, brass trim', sw: 'linear-gradient(135deg, #6a3d1c 0 60%, #d8b25a 60%)' },
    { id: 'carbon', label: 'Stage Carbon', hint: 'Woven carbon fibre, cyan power rail', sw: 'repeating-linear-gradient(45deg, #1b1d21 0 3px, #2b2e34 3px 6px)' },
  ];

  /* Patch cable styles (per viewer, localStorage; UI only). colors cycle per cable;
   *  braid — woven cloth overlay; glow — soft neon halo under the jacket; coil — curly-cord rings. */
  HB.CABLES = [
    { id: 'tweed', label: 'Tweed Braided', hint: 'Cloth-braided vintage colours', braid: true,
      colors: ['#c8323a', '#2f6bd8', '#d9a43a', '#7c3fd2', '#1f9a6c', '#dc5aa6', '#ef7d2a', '#b8a272', '#1d1d20'],
      sw: 'repeating-linear-gradient(45deg, #d9a43a 0 2px, #7a4a1c 2px 4px)' },
    { id: 'stage', label: 'Stage Black', hint: 'Matte black rubber, roadie-clean', braid: false,
      colors: ['#1a1b1e', '#222327', '#17181b'], sw: 'linear-gradient(135deg, #2e3036, #0c0d0f)' },
    { id: 'neon', label: 'Neon Synth', hint: 'Glowing neon jackets', braid: false, glow: true,
      colors: ['#ff3df2', '#63f1ff', '#7dff6b', '#ffd23a', '#9d8cff', '#ff5a7a'], sw: 'linear-gradient(135deg, #ff3df2, #63f1ff)' },
    { id: 'coiled', label: 'Boutique Coiled', hint: 'Curly coil cords in boutique colours', braid: false, coil: true,
      colors: ['#e9dcc0', '#7a1d24', '#1f4f3a', '#24346b', '#c9a24a', '#3a3d44'], sw: 'repeating-linear-gradient(90deg, #e9dcc0 0 2px, #7a1d24 2px 4px)' },
  ];
  const norm = function (x) { return String(x || '').toLowerCase().replace(/[^a-z0-9]+/g, ''); };
  HB.presetTab = function (p) {
    const c = norm(p.category);
    for (let i = 1; i < HB.PRESET_TABS.length; i++) if (c.indexOf(norm(HB.PRESET_TABS[i].label)) === 0) return HB.PRESET_TABS[i];
    return null;
  };
  /* Pickup a preset was voiced for: hb_presets.h's own value when it has one,
   * otherwise a sensible default for its category. */
  const TAB_PICKUP = { rock: 4, clean: 2, ambient: 1, metal: 6, bass: 9, synth: 0, user: 0 };
  HB.presetPickup = function (p) {
    if (typeof p.pickup === 'number' && p.pickup >= 0 && p.pickup < HB.PICKUPS.length) return p.pickup;
    const t = HB.presetTab(p);
    return t ? TAB_PICKUP[t.id] : 0;
  };

  HB.MAX_PER_ROW = 6;
  HB.MAX_SLOTS = 12;

  /* Shared number formatting for knob readouts. */
  HB.fmtKnob = function (knob, v) {
    switch (knob.fmt) {
      case 'pct': return Math.round(v * 100) + '%';
      case 'ms': {
        const r = knob.range || [20, 2000];
        return Math.round(r[0] * Math.pow(r[1] / r[0], v)) + ' ms';
      }
      default: return (v * 10).toFixed(1);
    }
  };

  HB.choiceIndex = function (def, v) {
    const vals = def.values || def.options.map(function (_, i) { return i; });
    let best = 0;
    for (let i = 1; i < vals.length; i++) if (Math.abs(vals[i] - v) < Math.abs(vals[best] - v)) best = i;
    return best;
  };

  HB.fmtDeep = function (def, v) {
    if (def.type === 'choice') return def.options[HB.choiceIndex(def, v)];
    if (def.type === 'toggle') return v ? 'On' : 'Off';
    if (def.fmt === 'pct') return Math.round(v * 100) + '%';
    if (def.fmt === 'mic') {
      if (Math.abs(v) < 0.02) return '50 / 50';
      return (v < 0 ? 'Ribbon ' : 'Dynamic ') + Math.round(50 + Math.abs(v) * 50) + '%';
    }
    if (def.fmt === 'db') return (v > 0.04 ? '+' : '') + v.toFixed(1) + ' dB';
    if (def.fmt === 'tilt') return Math.abs(v) < 0.02 ? 'Flat' : (v < 0 ? 'Dark ' : 'Bright ') + Math.round(Math.abs(v) * 100) + '%';
    return String(v);
  };
})();
