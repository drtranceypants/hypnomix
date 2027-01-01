/* HypnoDAW · Curated Free & Open-Source (FOSS) Browser Catalog
   Extends window.HX.BROWSER cleanly right after mock.js loads, populating every Browser
   category (Sounds, Drums, Instruments, Audio Effects, MIDI Effects, Plug-ins,
   HypnoMix Tools, Grooves, Clips, Samples) with authentic FOSS instruments, SFZ libraries,
   drum kits, DSP effects, plugin suites, MIDI utilities, grooves, clips, and sample packs,
   incorporating every item from the HypnoMix Store catalogue without duplicating any
   existing entry, and dynamically recalculating every HX.BROWSER.cats[i].n count. */
(function () {
  'use strict';

  const HX = window.HX;
  if (!HX || !HX.BROWSER || !HX.BROWSER.items) return;

  const itemName = (x) => (typeof x === 'string' ? x : (x && x.name) || '');
  const normKey = (x) => String(itemName(x)).trim().toLowerCase();

  /* Normalize plain-string starter items from mock.js into full categorized rows
     while preserving every existing name verbatim. */
  const ENRICH_EXISTING = {
    mfx: {
      'Arpeggiator': { cat: 'Arpeggiators', type: 'Built-in', sub: 'Built-in · MIDI FX', midiFxType: 'arpeggiator', foss: true },
      'Chord': { cat: 'Chords & Harmony', type: 'Built-in', sub: 'Built-in · MIDI FX', midiFxType: 'chord', foss: true },
      'Scale': { cat: 'Pitch & Scale', type: 'Built-in', sub: 'Built-in · MIDI FX', midiFxType: 'scale', foss: true },
      'Velocity': { cat: 'Feel & Velocity', type: 'Built-in', sub: 'Built-in · MIDI FX', midiFxType: 'velocity', foss: true },
      'Note Length': { cat: 'Timing & Gate', type: 'Built-in', sub: 'Built-in · MIDI FX', midiFxType: 'note_length', foss: true },
      'Pitch': { cat: 'Pitch & Scale', type: 'Built-in', sub: 'Built-in · MIDI FX', midiFxType: 'pitch', foss: true },
      'Humanize': { cat: 'Feel & Velocity', type: 'Built-in', sub: 'Built-in · MIDI FX', midiFxType: 'humanize', foss: true },
    },
    plug: {
      'LSP Compressor Stereo': { cat: 'LSP Suite', type: 'Free / Open Source', sub: 'FOSS · LV2/VST3 · LGPL-3.0', vendor: 'LSP Project', license: 'LGPL-3.0', foss: true },
      'LSP Graphic EQ x32': { cat: 'LSP Suite', type: 'Free / Open Source', sub: 'FOSS · LV2/VST3 · LGPL-3.0', vendor: 'LSP Project', license: 'LGPL-3.0', foss: true },
      'x42 Dynamic EQ': { cat: 'x42 Suite', type: 'Free / Open Source', sub: 'FOSS · LV2 · GPL-2.0', vendor: 'x42 Plugins', license: 'GPL-2.0', foss: true },
      'x42 dpl Digital Peak Limiter': { cat: 'x42 Suite', type: 'Free / Open Source', sub: 'FOSS · LV2 · GPL-2.0', vendor: 'x42 Plugins', license: 'GPL-2.0', foss: true },
      'Dragonfly Hall Reverb': { cat: 'Dragonfly Reverbs', type: 'Free / Open Source', sub: 'FOSS · VST3/CLAP/LV2 · GPL-3.0', vendor: 'Dragonfly Reverb project', license: 'GPL-3.0', storeId: 'dragonfly-reverb', foss: true },
      'Calf Vintage Delay': { cat: 'Calf Studio Gear', type: 'Free / Open Source', sub: 'FOSS · LV2 · LGPL-2.1', vendor: 'Calf Studio Gear', license: 'LGPL-2.1', foss: true },
      'Stereo Chorus LX': { cat: 'Modulation · Freeware', type: 'Freeware', sub: 'Freeware · VST3/AU/CLAP', vendor: 'TAL Software', license: 'freeware', storeId: 'tal-chorus-lx', foss: false },
      'Dusk Multi-Comp': { cat: 'Dusk Audio', type: 'Free / Open Source', sub: 'FOSS · VST3/AU/CLAP/LV2 · GPL-3.0', vendor: 'Dusk Audio', license: 'GPL-3.0', storeId: 'dusk-multi-comp', foss: true },
      'Dusk 4K EQ': { cat: 'Dusk Audio', type: 'Free / Open Source', sub: 'FOSS · VST3/AU/CLAP/LV2 · GPL-3.0', vendor: 'Dusk Audio', license: 'GPL-3.0', storeId: 'dusk-4k-eq', foss: true },
      'Dusk Multi-Q': { cat: 'Dusk Audio', type: 'Free / Open Source', sub: 'FOSS · VST3/AU/CLAP/LV2 · GPL-3.0', vendor: 'Dusk Audio', license: 'GPL-3.0', storeId: 'dusk-multi-q', foss: true },
      'Dusk TapeMachine': { cat: 'Dusk Audio', type: 'Free / Open Source', sub: 'FOSS · VST3/AU/CLAP/LV2 · GPL-3.0', vendor: 'Dusk Audio', license: 'GPL-3.0', storeId: 'dusk-tapemachine', foss: true },
      'DuskVerb': { cat: 'Dusk Audio', type: 'Free / Open Source', sub: 'FOSS · VST3/AU/CLAP/LV2 · GPL-3.0', vendor: 'Dusk Audio', license: 'GPL-3.0', storeId: 'dusk-duskverb', foss: true },
      'ZL Warm': { cat: 'ZL Audio', type: 'Free / Open Source', sub: 'FOSS · VST3/AU/CLAP · GPL-3.0', vendor: 'ZL Audio', license: 'GPL-3.0', storeId: 'zl-warm', foss: true },
      'SatComp Suite': { cat: 'Dynamics & Saturation', type: 'Free / Open Source', sub: 'FOSS · CLAP/VST3 · GPL-3.0', vendor: 'SatComp project', license: 'GPL-3.0', storeId: 'satcomp-suite', foss: true },
      'VST_Craft Suite': { cat: 'Crafted Audio', type: 'Free / Open Source', sub: 'FOSS · CLAP/VST3 · Apache-2.0', vendor: 'Crafted Audio Project', license: 'Apache-2.0', storeId: 'vst-craft-suite', foss: true },
      'Topology Audio Classics': { cat: 'Analog Modeling', type: 'Free / Open Source', sub: 'FOSS · CLAP/VST3 (Win64) · GPL-3.0', vendor: 'Topology Audio', license: 'GPL-3.0', storeId: 'topology-audio-suite', foss: true },
    },
    hx: {
      'hx Align (vocal stacks)': { cat: 'Vocal & Timing', type: 'HypnoMix Tool', sub: 'HypnoMix · Vocal Align', foss: true },
      'hx Dehiss': { cat: 'Cleanup & Repair', type: 'HypnoMix Tool', sub: 'HypnoMix · Denoise', foss: true },
      'hx Sidechain': { cat: 'Mix & Dynamics', type: 'HypnoMix Tool', sub: 'HypnoMix · Keyed Ducking', foss: true },
      'hx Smooth': { cat: 'Vocal & Timing', type: 'HypnoMix Tool', sub: 'HypnoMix · Gentle Pitch', foss: true },
      'Scan session…': { cat: 'Analysis & Review', type: 'HypnoMix Tool', sub: 'HypnoMix · Full Scan', foss: true },
      'Vocal level check': { cat: 'Analysis & Review', type: 'HypnoMix Tool', sub: 'HypnoMix · Line-to-Line', foss: true },
    },
  };

  /* Catalog additions per Browser category */
  const ADDITIONS = {
    /* ── 1. SOUNDS (Target: 45-60+) ─────────────────────────────────────────── */
    sounds: [
      /* All 14 FOSS SFZ Instruments from hypnomix/store/catalogue.json */
      { name: 'Salamander Grand Piano V3', cat: 'Keys & Pianos', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC-BY-3.0', vendor: 'FreePats', license: 'CC-BY-3.0', storeId: 'salamander-grand-piano', foss: true },
      { name: 'VSCO 2 Community Edition', cat: 'Strings & Orchestral', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC0', vendor: 'Versilian Studios', license: 'CC0-1.0', storeId: 'vsco2-ce', foss: true },
      { name: 'String Cyborgs', cat: 'Strings & Orchestral', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC0', vendor: 'Karoryfer Samples', license: 'CC0-1.0', storeId: 'string-cyborgs', foss: true },
      { name: 'Horse Pulse', cat: 'Strings & Orchestral', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC0', vendor: 'Karoryfer Samples', license: 'CC0-1.0', storeId: 'horse-pulse', foss: true },
      { name: 'FreePats Timpani', cat: 'Strings & Orchestral', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC0', vendor: 'FreePats', license: 'CC0-1.0', storeId: 'freepats-timpani', foss: true },
      { name: 'FreePats Hang (D minor)', cat: 'Mallets & Tuned', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC0', vendor: 'FreePats', license: 'CC0-1.0', storeId: 'freepats-hang', foss: true },
      { name: 'FreePats Glass', cat: 'Mallets & Tuned', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC0', vendor: 'FreePats', license: 'CC0-1.0', storeId: 'freepats-glass', foss: true },
      { name: 'Body Percussion', cat: 'Mallets & Tuned', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC0', vendor: 'SFZ Instruments project', license: 'CC0-1.0', storeId: 'body-percussion', foss: true },
      { name: 'Black And Blue Basses', cat: 'Bass & 808s', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC0', vendor: 'Karoryfer Samples', license: 'CC0-1.0', storeId: 'black-and-blue-basses', foss: true },
      { name: 'Meatbass', cat: 'Bass & 808s', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC0', vendor: 'Karoryfer Samples', license: 'CC0-1.0', storeId: 'meatbass', foss: true },
      { name: 'Weresax', cat: 'Brass & Winds', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC0', vendor: 'Karoryfer Samples', license: 'CC0-1.0', storeId: 'weresax', foss: true },
      { name: 'Bear Sax', cat: 'Brass & Winds', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC0', vendor: 'Karoryfer Samples', license: 'CC0-1.0', storeId: 'bear-sax', foss: true },
      { name: 'War Tuba', cat: 'Brass & Winds', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC0', vendor: 'Karoryfer Samples', license: 'CC0-1.0', storeId: 'war-tuba', foss: true },

      /* Built-in & FOSS Synth Presets across every sound category */
      { name: 'Lush Supersaw Pad', cat: 'Pads', type: 'Built-in', sub: 'Pad · Surge XT', foss: true },
      { name: 'Tape Shimmer Pad', cat: 'Pads', type: 'Built-in', sub: 'Pad · Ambient', foss: true },
      { name: 'Warm Analog Strings Pad', cat: 'Pads', type: 'Built-in', sub: 'Pad · OB-Xf', foss: true },
      { name: 'Evolving Wavetable Pad', cat: 'Pads', type: 'Built-in', sub: 'Pad · Wavetable', foss: true },
      { name: 'Deep Sub-Atmosphere', cat: 'Pads', type: 'Built-in', sub: 'Pad · Dark', foss: true },

      { name: 'Tine Electric Piano', cat: 'Keys & Pianos', type: 'Built-in', sub: 'Electric Piano', foss: true },
      { name: 'Reed Electric Piano', cat: 'Keys & Pianos', type: 'Built-in', sub: 'Electric Piano', foss: true },
      { name: 'FM Crystal Electric Piano', cat: 'Keys & Pianos', type: 'Built-in', sub: 'Keys · Dexed FM', foss: true },
      { name: 'Vintage Clavinet Funk', cat: 'Keys & Pianos', type: 'Built-in', sub: 'Keys · Clav', foss: true },
      { name: 'Lo-Fi Upright Felt', cat: 'Keys & Pianos', type: 'Built-in', sub: 'Keys · Lo-Fi', foss: true },
      { name: 'Concert Grand Piano (Close Mic)', cat: 'Keys & Pianos', type: 'Free / Open Source', sub: 'FOSS · Grand Piano', foss: true },
      { name: 'Studio Grand Piano (Warm Room)', cat: 'Keys & Pianos', type: 'Free / Open Source', sub: 'FOSS · Grand Piano', foss: true },
      { name: 'Intimate Upright Piano', cat: 'Keys & Pianos', type: 'Free / Open Source', sub: 'FOSS · Upright Piano', foss: true },
      { name: 'Honky-Tonk Tack Upright', cat: 'Keys & Pianos', type: 'Free / Open Source', sub: 'FOSS · Upright Piano', foss: true },
      { name: 'Rhodes Mk1 Suitcase 73 Tine', cat: 'Keys & Pianos', type: 'Free / Open Source', sub: 'FOSS · Tine EP', foss: true },
      { name: 'Rhodes Mk2 Bright Dyno Tine', cat: 'Keys & Pianos', type: 'Free / Open Source', sub: 'FOSS · Tine EP', foss: true },
      { name: 'Wurly 200A Vintage Reed EP', cat: 'Keys & Pianos', type: 'Free / Open Source', sub: 'FOSS · Reed EP', foss: true },
      { name: 'Wurly Tremolo Soul Reed', cat: 'Keys & Pianos', type: 'Free / Open Source', sub: 'FOSS · Reed EP', foss: true },
      { name: 'Electric Grand CP-80', cat: 'Keys & Pianos', type: 'Free / Open Source', sub: 'FOSS · Electric Grand', foss: true },
      { name: 'Baroque Harpsichord', cat: 'Keys & Pianos', type: 'Free / Open Source', sub: 'FOSS · Harpsichord', foss: true },
      { name: 'Celesta & Music Box', cat: 'Keys & Pianos', type: 'Free / Open Source', sub: 'FOSS · Celesta', foss: true },
      { name: 'Jazz Vibraphone Soft Mallet', cat: 'Keys & Pianos', type: 'Free / Open Source', sub: 'FOSS · Vibraphone', foss: true },

      { name: 'Drawbar Tonewheel Organ', cat: 'Organs', type: 'Built-in', sub: 'Organ · setBfree', foss: true },
      { name: 'House Organ Stab', cat: 'Organs', type: 'Built-in', sub: 'Organ · Club', foss: true },
      { name: 'Cathedral Pipe Organ', cat: 'Organs', type: 'Built-in', sub: 'Organ · Classical', foss: true },
      { name: 'Combo Transistor Organ', cat: 'Organs', type: 'Built-in', sub: 'Organ · Vintage', foss: true },

      { name: 'Deep 808 Glide Sub', cat: 'Bass & 808s', type: 'Built-in', sub: 'Bass · 808', foss: true },
      { name: 'Distorted Trap 808', cat: 'Bass & 808s', type: 'Built-in', sub: 'Bass · Trap', foss: true },
      { name: 'Acid 303 Squelch Bass', cat: 'Bass & 808s', type: 'Built-in', sub: 'Bass · Acid', foss: true },
      { name: 'Rolling Trance 16th Bass', cat: 'Bass & 808s', type: 'Built-in', sub: 'Bass · Trance', foss: true },
      { name: 'MPE Expressive Glide Sub', cat: 'Bass & 808s', type: 'Free / Open Source', sub: 'FOSS · MPE Sub Bass', foss: true },
      { name: 'MPE Slide Neuro Reese', cat: 'Bass & 808s', type: 'Free / Open Source', sub: 'FOSS · MPE Reese', foss: true },
      { name: 'MPE Pressure Growl Bass', cat: 'Bass & 808s', type: 'Free / Open Source', sub: 'FOSS · MPE Wavetable', foss: true },
      { name: 'SH-101 Analog Acid Sub', cat: 'Bass & 808s', type: 'Free / Open Source', sub: 'FOSS · Analog Bass', foss: true },
      { name: 'FM Slap & House Bass', cat: 'Bass & 808s', type: 'Free / Open Source', sub: 'FOSS · FM Bass', foss: true },
      { name: 'Acoustic Upright Double Bass', cat: 'Bass & 808s', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC0', foss: true },
      { name: 'Fingered Electric Jazz Bass', cat: 'Bass & 808s', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC0', foss: true },
      { name: 'FM Pluck House Bass', cat: 'Bass & 808s', type: 'Built-in', sub: 'Bass · FM', foss: true },
      { name: 'Dark DnB Neuro Reese', cat: 'Bass & 808s', type: 'Built-in', sub: 'Bass · DnB', foss: true },
      { name: 'Analog Mono Sub Bass', cat: 'Bass & 808s', type: 'Built-in', sub: 'Bass · Analog', foss: true },

      { name: 'Euphoric Trance Supersaw', cat: 'Leads & Plucks', type: 'Built-in', sub: 'Lead · Trance', foss: true },
      { name: 'Silky Mono Portamento Lead', cat: 'Leads & Plucks', type: 'Built-in', sub: 'Lead · Mono', foss: true },
      { name: 'Progressive Chord Pluck', cat: 'Leads & Plucks', type: 'Built-in', sub: 'Pluck · House', foss: true },
      { name: 'Crystalline FM Bell Pluck', cat: 'Leads & Plucks', type: 'Built-in', sub: 'Pluck · Six Sines', foss: true },
      { name: 'Harp Arpeggio Pluck', cat: 'Leads & Plucks', type: 'Built-in', sub: 'Pluck · Acoustic', foss: true },
      { name: 'Chiptune Pulse Lead', cat: 'Leads & Plucks', type: 'Built-in', sub: 'Lead · Retro', foss: true },

      { name: 'Ethereal Vowel Choir', cat: 'Choirs & Voices', type: 'Built-in', sub: 'Choir · Formant', foss: true },
      { name: 'Warm Chamber Choir', cat: 'Choirs & Voices', type: 'Built-in', sub: 'Choir · Ensemble', foss: true },
      { name: 'Granular Breath Choir', cat: 'Choirs & Voices', type: 'Built-in', sub: 'Voice · Texture', foss: true },

      { name: 'Analog Polysynth Brass', cat: 'Brass & Winds', type: 'Built-in', sub: 'Brass · Analog', foss: true },
      { name: 'Warm French Horn Swell', cat: 'Brass & Winds', type: 'Built-in', sub: 'Brass · Orchestral', foss: true },
      { name: 'Breathy Pan Flute', cat: 'Brass & Winds', type: 'Built-in', sub: 'Winds · Organic', foss: true },

      { name: 'Dark Sub-Harmonic Drone', cat: 'Ambient Drones & Textures', type: 'Built-in', sub: 'Drone · Cinematic', foss: true },
      { name: 'Shimmering Fifths Drone', cat: 'Ambient Drones & Textures', type: 'Built-in', sub: 'Drone · Ambient', foss: true },
      { name: 'Granular Tape Cloud', cat: 'Ambient Drones & Textures', type: 'Built-in', sub: 'Texture · Lo-Fi', foss: true },
      { name: 'Physical Bowed String Drone', cat: 'Ambient Drones & Textures', type: 'Built-in', sub: 'Drone · Resonarium', foss: true },
    ],

    /* ── 2. DRUMS (Target: 30-40+) ──────────────────────────────────────────── */
    drums: [
      /* All 14 FOSS Drum Kits from hypnomix/store/catalogue.json */
      { name: 'MuldjordKit', cat: 'Acoustic Kits', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC-BY-4.0', vendor: 'FreePats', license: 'CC-BY-4.0', storeId: 'muldjordkit', foss: true },
      { name: 'Big Rusty Drums', cat: 'Acoustic Kits', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC0', vendor: 'Karoryfer Samples', license: 'CC0-1.0', storeId: 'big-rusty-drums', foss: true },
      { name: 'Virtuosity Drums', cat: 'Acoustic Kits', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC0', vendor: 'Versilian Studios and Karoryfer Samples', license: 'CC0-1.0', storeId: 'virtuosity-drums', foss: true },
      { name: 'FreePats ColomboADK', cat: 'Acoustic Kits', type: 'Free / Open Source', sub: 'FOSS · SFZ · GPL-2.0+', vendor: 'FreePats', license: 'GPL-2.0-or-later', storeId: 'freepats-colomboadk', foss: true },
      { name: 'Naked Drums', cat: 'Acoustic Kits', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC-BY-4.0', vendor: 'SFZ Instruments project', license: 'CC-BY-4.0', storeId: 'naked-drums', foss: true },
      { name: 'DRSKit', cat: 'Acoustic Kits', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC-BY-4.0', vendor: 'SFZ Instruments project', license: 'CC-BY-4.0', storeId: 'drskit', foss: true },
      { name: 'Swirly Drums', cat: 'Acoustic Kits', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC0', vendor: 'Karoryfer Samples', license: 'CC0-1.0', storeId: 'swirly-drums', foss: true },
      { name: 'Unruly Drums', cat: 'Acoustic Kits', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC0', vendor: 'Karoryfer Samples', license: 'CC0-1.0', storeId: 'unruly-drums', foss: true },
      { name: 'Frankensnare', cat: 'Acoustic Kits', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC0', vendor: 'Karoryfer Samples', license: 'CC0-1.0', storeId: 'frankensnare', foss: true },
      { name: 'The Hat With The Phat', cat: 'Acoustic Kits', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC0', vendor: 'Karoryfer Samples', license: 'CC0-1.0', storeId: 'the-hat-with-the-phat', foss: true },
      { name: 'FreePats Synthesizer Percussion', cat: 'Electronic Kits', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC0', vendor: 'FreePats', license: 'CC0-1.0', storeId: 'freepats-synthesizer-percussion', foss: true },
      { name: 'FreePats World Percussion', cat: 'Latin & Afro Percussion', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC0', vendor: 'FreePats', license: 'CC0-1.0', storeId: 'freepats-world-percussion', foss: true },
      { name: 'Gogodze Phu Vol I', cat: 'Latin & Afro Percussion', type: 'Free / Open Source', sub: 'FOSS · SFZ · CC0', vendor: 'Karoryfer Samples', license: 'CC0-1.0', storeId: 'gogodze-phu', foss: true },
      { name: 'Hydrogen', cat: 'Electronic Kits', type: 'Free / Open Source', sub: 'FOSS · GPL-2.0+ · Drum Sequencer', vendor: 'Hydrogen project', license: 'GPL-2.0-or-later', storeId: 'hydrogen', foss: true },

      /* Built-in procedural kits (matching daw_sounds.py) & classic drum machine kits */
      { name: 'Clean Kit', cat: 'Built-in Studio Kits', type: 'Built-in', sub: 'Built-in · Studio', kitId: 'clean', foss: true },
      { name: 'Punchy Kit', cat: 'Built-in Studio Kits', type: 'Built-in', sub: 'Built-in · Punchy', kitId: 'punchy', foss: true },
      { name: 'Dusty Kit', cat: 'Hip-Hop & Lo-Fi', type: 'Built-in', sub: 'Built-in · Vinyl', kitId: 'dusty', foss: true },
      { name: 'Lo-Fi Kit', cat: 'Hip-Hop & Lo-Fi', type: 'Built-in', sub: 'Built-in · Lo-Fi', kitId: 'lofi', foss: true },
      { name: '707 Vintage Kit', cat: 'Electronic Kits', type: 'Built-in', sub: 'Built-in · 707', foss: true },
      { name: '606 Acid Kit', cat: 'Electronic Kits', type: 'Built-in', sub: 'Built-in · 606', foss: true },
      { name: 'LinnDrum 80s Kit', cat: 'Electronic Kits', type: 'Built-in', sub: 'Built-in · 80s', foss: true },
      { name: 'CR-78 Analog Rhythm', cat: 'Electronic Kits', type: 'Built-in', sub: 'Built-in · Analog', foss: true },
      { name: 'Electro Kit', cat: 'Electronic Kits', type: 'Built-in', sub: 'Built-in · Electro', kitId: 'electro', foss: true },
      { name: 'Trap Kit', cat: 'Trap & Drill', type: 'Built-in', sub: 'Built-in · Trap', kitId: 'trap', foss: true },
      { name: 'Drill Sliding 808 Kit', cat: 'Trap & Drill', type: 'Built-in', sub: 'Built-in · Drill', foss: true },
      { name: 'House Kit', cat: 'House & Techno', type: 'Built-in', sub: 'Built-in · House', kitId: 'house', foss: true },
      { name: 'Techno Kit', cat: 'House & Techno', type: 'Built-in', sub: 'Built-in · Techno', kitId: 'techno', foss: true },
      { name: 'Dub Kit', cat: 'House & Techno', type: 'Built-in', sub: 'Built-in · Dub', kitId: 'dub', foss: true },
      { name: 'Trance Kit', cat: 'Trance & Psy', type: 'Built-in', sub: 'Built-in · Trance', kitId: 'trance', foss: true },
      { name: 'Psytrance Punch Kit', cat: 'Trance & Psy', type: 'Built-in', sub: 'Built-in · Psy', foss: true },
      { name: 'DnB Kit', cat: 'Drum & Bass / Jungle', type: 'Built-in', sub: 'Built-in · DnB', kitId: 'dnb', foss: true },
      { name: 'Jungle Chopped Breaks Kit', cat: 'Drum & Bass / Jungle', type: 'Built-in', sub: 'Built-in · Jungle', foss: true },
      { name: 'Afrobeat Percussion Kit', cat: 'Latin & Afro Percussion', type: 'Built-in', sub: 'Built-in · Afrobeat', foss: true },
      { name: 'Latin Timbales & Congas', cat: 'Latin & Afro Percussion', type: 'Built-in', sub: 'Built-in · Latin', foss: true },
      { name: 'Orchestral Percussion Kit', cat: 'Orchestral & Cinematic', type: 'Built-in', sub: 'Built-in · Orchestral', foss: true },
      { name: 'Cinematic Taiko & Impacts', cat: 'Orchestral & Cinematic', type: 'Built-in', sub: 'Built-in · Cinematic', foss: true },
    ],

    /* ── 3. INSTRUMENTS (Target: 35-45+) ────────────────────────────────────── */
    inst: [
      /* Enrich the 6 existing mock.js store items in-place (deduped by name) + all remaining 19 from catalogue.json */
      { name: 'Surge XT', cat: 'Synths · Hybrid & Wavetable', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · VST3/AU/CLAP', vendor: 'Surge Synth Team', license: 'GPL-3.0', storeId: 'surge-xt', foss: true },
      { name: 'Vitalium', cat: 'Synths · Hybrid & Wavetable', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · VST3/LV2', vendor: 'DISTRHO', license: 'GPL-3.0', storeId: 'vitalium', foss: true },
      { name: 'Six Sines', cat: 'Synths · FM & Additive', type: 'Free / Open Source', sub: 'FOSS · MIT · VST3/AU/CLAP', vendor: 'Six Sines project', license: 'MIT', storeId: 'six-sines', foss: true },
      { name: 'JS80P', cat: 'Synths · FM & Additive', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · VST3', vendor: 'JS80P project', license: 'GPL-3.0', storeId: 'js80p', foss: true },
      { name: 'Overtonium', cat: 'Synths · FM & Additive', type: 'Free / Open Source', sub: 'FOSS · AGPL-3.0 · VST3/AU', vendor: 'Overtonium project', license: 'AGPL-3.0', storeId: 'overtonium', foss: true },
      { name: 'Dexed', cat: 'Synths · FM & Additive', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · VST3/AU/CLAP', vendor: 'Digital Suburban', license: 'GPL-3.0', storeId: 'dexed', foss: true },
      { name: 'CA-72', cat: 'Synths · Virtual Analog', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · VST3/AU/CLAP', vendor: 'Idle Foundry', license: 'GPL-3.0', storeId: 'ca-72', foss: true },
      { name: 'OB-Xf', cat: 'Synths · Virtual Analog', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · VST3/AU/CLAP', vendor: 'Surge Synth Team', license: 'GPL-3.0', storeId: 'ob-xf', foss: true },
      { name: 'OB-Xd', cat: 'Synths · Virtual Analog', type: 'Freeware', sub: 'Freeware · VST3/AU', vendor: 'discoDSP', license: 'freeware', storeId: 'ob-xd', foss: false },
      { name: 'Odin 2', cat: 'Synths · Hybrid & Wavetable', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · VST3/AU/CLAP', vendor: 'Odin 2 project', license: 'GPL-3.0', storeId: 'odin2', foss: true },
      { name: 'Vaporizer2', cat: 'Synths · Hybrid & Wavetable', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · VST3/AU/CLAP/LV2', vendor: 'VAST Dynamics', license: 'GPL-3.0', storeId: 'vaporizer2', foss: true },
      { name: 'Resonarium', cat: 'Synths · Physical & Modular', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · VST3/AU', vendor: 'Resonarium project', license: 'GPL-3.0', storeId: 'resonarium', foss: true },
      { name: 'Cardinal', cat: 'Synths · Physical & Modular', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · VST3/AU/CLAP/LV2', vendor: 'DISTRHO', license: 'GPL-3.0', storeId: 'cardinal', foss: true },
      { name: 'OpenHorn', cat: 'Synths · Physical & Modular', type: 'Free / Open Source', sub: 'FOSS · Apache-2.0 · Wind & Brass', vendor: 'OpenHorn project', license: 'Apache-2.0', storeId: 'openhorn', foss: true },
      { name: 'Unracked', cat: 'Synths · Physical & Modular', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · CLAP/VST3 Eurorack', vendor: 'Little Fish Audio', license: 'GPL-3.0', storeId: 'unracked', foss: true },
      { name: 'Vorago', cat: 'Synths · Hybrid & Wavetable', type: 'Free / Open Source', sub: 'FOSS · MIT · Drones & Textures', vendor: 'Krate Audio', license: 'MIT', storeId: 'vorago', foss: true },
      { name: 'TAL-NoiseMaker', cat: 'Synths · Virtual Analog', type: 'Freeware', sub: 'Freeware · VST3/AU/CLAP', vendor: 'TAL Software', license: 'freeware', storeId: 'tal-noisemaker', foss: false },
      { name: 'TyrellN6', cat: 'Synths · Virtual Analog', type: 'Freeware', sub: 'Freeware · VST3/AU/CLAP', vendor: 'u-he', license: 'freeware', storeId: 'tyrell-n6', foss: false },
      { name: 'Podolski', cat: 'Synths · Virtual Analog', type: 'Freeware', sub: 'Freeware · VST3/AU/CLAP', vendor: 'u-he', license: 'freeware', storeId: 'podolski', foss: false },
      { name: 'Zebralette', cat: 'Synths · Hybrid & Wavetable', type: 'Freeware', sub: 'Freeware · VST3/AU/CLAP', vendor: 'u-he', license: 'freeware', storeId: 'zebralette', foss: false },

      /* HypnoMix's own sample instruments (built into the engine) */
      { name: 'HypnoMix Simpler', cat: 'Samplers & SFZ Players', type: 'Built-in', sub: 'HypnoMix · One-sample: Classic, One-Shot, Slice', vendor: 'HypnoMix', license: 'GPL-3.0', pluginId: 'lv2:urn:hypnomix:simpler', uniqueId: 'urn:hypnomix:simpler', pluginName: 'HypnoMix Simpler', foss: true },
      { name: 'HypnoMix Sampler', cat: 'Samplers & SFZ Players', type: 'Built-in', sub: 'HypnoMix · MPE multi-sampler', vendor: 'HypnoMix', license: 'GPL-3.0', pluginId: 'lv2:urn:hypnomix:sampler', uniqueId: 'urn:hypnomix:sampler', pluginName: 'HypnoMix Sampler', foss: true },

      /* All 9 Instruments / Samplers / Drum Synths from catalogue.json */
      { name: 'Sfizioso Player', cat: 'Samplers & SFZ Players', type: 'Free / Open Source', sub: 'FOSS · AGPL-3.0 · MPE SFZ', vendor: 'Sfizioso project', license: 'AGPL-3.0', storeId: 'sfizioso-player', foss: true },
      { name: 'sfizz', cat: 'Samplers & SFZ Players', type: 'Free / Open Source', sub: 'FOSS · BSD-2 · SFZ Player', vendor: 'SFZTools', license: 'BSD-2-Clause', storeId: 'sfizz', foss: true },
      { name: 'Shortcircuit XT (beta)', cat: 'Samplers & SFZ Players', type: 'Free / Open Source', sub: 'FOSS · AGPL-3.0 · Multi-Zone', vendor: 'Surge Synth Team', license: 'AGPL-3.0', storeId: 'shortcircuit-xt', foss: true },
      { name: 'INTERSECT', cat: 'Samplers & SFZ Players', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Time-Stretch Slicer', vendor: 'INTERSECT project', license: 'GPL-3.0', storeId: 'intersect', foss: true },
      { name: 'Ye Chopper', cat: 'Samplers & SFZ Players', type: 'Free / Open Source', sub: 'FOSS · MIT · 16-Slice Varispeed Sampler', vendor: 'Vibe Audio', license: 'MIT', storeId: 'ye-chopper', foss: true },
      { name: 'plugdata', cat: 'Synths · Physical & Modular', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Pure Data', vendor: 'plugdata team', license: 'GPL-3.0', storeId: 'plugdata', foss: true },
      { name: 'ChowKick', cat: 'Drum Synths & Percussion', type: 'Free / Open Source', sub: 'FOSS · BSD-3 · Kick Synth', vendor: 'Chowdhury DSP', license: 'BSD-3-Clause', storeId: 'chowkick', foss: true },
      { name: 'Membrum', cat: 'Drum Synths & Percussion', type: 'Free / Open Source', sub: 'FOSS · MIT · 32-Pad Drum Synth', vendor: 'Krate Audio', license: 'MIT', storeId: 'membrum', foss: true },
      { name: 'Sitala', cat: 'Drum Synths & Percussion', type: 'Freeware', sub: 'Freeware · 16-Pad Drum Sampler', vendor: 'Decomposer', license: 'freeware', storeId: 'sitala', foss: false },

      /* Additional iconic Free & Open-Source instruments */
      { name: 'Vital', cat: 'Synths · Hybrid & Wavetable', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Wavetable', vendor: 'Matt Tytel', license: 'GPL-3.0', foss: true },
      { name: 'Yoshimi', cat: 'Synths · Hybrid & Wavetable', type: 'Free / Open Source', sub: 'FOSS · GPL-2.0 · Add/Sub/PAD', vendor: 'Yoshimi Project', license: 'GPL-2.0', foss: true },
      { name: 'ZynAddSubFX', cat: 'Synths · Hybrid & Wavetable', type: 'Free / Open Source', sub: 'FOSS · GPL-2.0 · Hybrid Synth', vendor: 'ZynAddSubFX Team', license: 'GPL-2.0', foss: true },
      { name: 'Helm', cat: 'Synths · Virtual Analog', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Poly Synth', vendor: 'Matt Tytel', license: 'GPL-3.0', foss: true },
      { name: 'Calf Monosynth', cat: 'Synths · Virtual Analog', type: 'Free / Open Source', sub: 'FOSS · LGPL-2.1 · LV2 Mono', vendor: 'Calf Studio Gear', license: 'LGPL-2.1', foss: true },
      { name: 'Calf Organ', cat: 'Organs & Keys', type: 'Free / Open Source', sub: 'FOSS · LGPL-2.1 · Drawbar', vendor: 'Calf Studio Gear', license: 'LGPL-2.1', foss: true },
      { name: 'setBfree', cat: 'Organs & Keys', type: 'Free / Open Source', sub: 'FOSS · GPL-2.0 · Tonewheel Organ', vendor: 'Robin Gareus', license: 'GPL-2.0', foss: true },
      { name: 'Fluidsynth', cat: 'Samplers & SFZ Players', type: 'Free / Open Source', sub: 'FOSS · LGPL-2.1 · SF2 Engine', vendor: 'FluidSynth Team', license: 'LGPL-2.1', foss: true },
      { name: 'LinuxSampler', cat: 'Samplers & SFZ Players', type: 'Free / Open Source', sub: 'FOSS · GPL-2.0 · SFZ/SF2/GIG', vendor: 'LinuxSampler Project', license: 'GPL-2.0', foss: true },
      { name: 'DrumGizmo', cat: 'Drum Synths & Percussion', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Multi-Mic Drums', vendor: 'DrumGizmo project', license: 'GPL-3.0', storeId: 'drumgizmo', foss: true },
      { name: 'DrumGroovePro', cat: 'Drum Synths & Percussion', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Groove Sequencer', vendor: 'DrumGroovePro project', license: 'GPL-3.0', storeId: 'drumgroovepro', foss: true },
      { name: 'orDrumbox', cat: 'Drum Synths & Percussion', type: 'Free / Open Source', sub: 'FOSS · MIT · Euclidean Drum Machine', vendor: 'orDrumbox Team', license: 'MIT', storeId: 'ordrumbox', foss: true },
      { name: 'Geonkick', cat: 'Drum Synths & Percussion', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Perc Synth', vendor: 'Geonkick Project', license: 'GPL-3.0', foss: true },
      { name: 'Monique', cat: 'Synths · Virtual Analog', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Morphing Mono', vendor: 'Surge Synth Team', license: 'GPL-3.0', foss: true },
      { name: 'Nekobi', cat: 'Synths · Virtual Analog', type: 'Free / Open Source', sub: 'FOSS · GPL-2.0 · Acid Synth', vendor: 'DISTRHO', license: 'GPL-2.0', foss: true },
      { name: 'Vex', cat: 'Synths · Hybrid & Wavetable', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · 3-Osc Synth', vendor: 'DISTRHO', license: 'GPL-3.0', foss: true },
      { name: 'Bespoke Synth', cat: 'Synths · Physical & Modular', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Modular', vendor: 'Ryan Challinor', license: 'GPL-3.0', foss: true },
      { name: 'x42 General MIDI Synth', cat: 'Built-in', type: 'Free / Open Source', sub: 'FOSS · GPL-2.0 · LV2 GM', vendor: 'x42 Plugins', license: 'GPL-2.0', foss: true },

      /* Free & Open-Source Pianos, Uprights, Grands & Electric Pianos (Rhodes / Wurly / Clavinet) */
      { name: 'Salamander Grand Piano V3 (SFZ)', cat: 'Pianos · Grand & Concert', type: 'Free / Open Source', sub: 'FOSS · CC-BY-3.0 · 16-Vel Grand', vendor: 'Alexander Holm / FreePats', license: 'CC-BY-3.0', storeId: 'salamander-grand-piano', foss: true },
      { name: 'Ivy Audio Piano in 162 (SFZ)', cat: 'Pianos · Grand & Concert', type: 'Free / Open Source', sub: 'FOSS · CC-BY-4.0 · Concert Grand', vendor: 'Ivy Audio', license: 'CC-BY-4.0', foss: true },
      { name: 'Maestro Concert Grand V2 (SFZ)', cat: 'Pianos · Grand & Concert', type: 'Free / Open Source', sub: 'FOSS · Free · Concert Grand', vendor: 'Mats Helgesson', license: 'free-open', foss: true },
      { name: 'Iowa Concert Grand Piano (SFZ)', cat: 'Pianos · Grand & Concert', type: 'Free / Open Source', sub: 'FOSS · Public Domain · Grand', vendor: 'Univ. of Iowa EMS', license: 'CC0', foss: true },
      { name: 'Splendid Grand Piano (SF2)', cat: 'Pianos · Grand & Concert', type: 'Free / Open Source', sub: 'FOSS · SF2 · Studio Grand', vendor: 'SoundFont Community', license: 'CC-BY-3.0', foss: true },
      { name: 'Estate Grand Piano (SFZ)', cat: 'Pianos · Grand & Concert', type: 'Free / Open Source', sub: 'FOSS · CC-BY · Parlor Grand', vendor: 'Production Voices / SFZ', license: 'CC-BY-4.0', foss: true },
      { name: 'Versilian Upright No. 1 (SFZ)', cat: 'Pianos · Upright & Felt', type: 'Free / Open Source', sub: 'FOSS · CC0 · Acoustic Upright', vendor: 'Versilian Studios', license: 'CC0', foss: true },
      { name: 'FreePats Upright Piano KW (SFZ)', cat: 'Pianos · Upright & Felt', type: 'Free / Open Source', sub: 'FOSS · CC0 · Warm Upright', vendor: 'FreePats Project', license: 'CC0', foss: true },
      { name: 'Soft Felt Upright Piano (SFZ)', cat: 'Pianos · Upright & Felt', type: 'Free / Open Source', sub: 'FOSS · CC-BY-4.0 · Felt Piano', vendor: 'Pianobook / SFZ', license: 'CC-BY-4.0', foss: true },
      { name: 'Honky-Tonk & Tack Upright (SFZ)', cat: 'Pianos · Upright & Felt', type: 'Free / Open Source', sub: 'FOSS · CC0 · Vintage Upright', vendor: 'Open SFZ Library', license: 'CC0', foss: true },
      { name: 'jRhodes3c Tine Electric Piano (SFZ)', cat: 'Electric Pianos · Rhodes & Wurly', type: 'Free / Open Source', sub: 'FOSS · CC0 · Classic 73 Tine', vendor: 'Jeff Learman', license: 'CC0', foss: true },
      { name: 'Greg Sullivan Rhodes Mk1 (SFZ)', cat: 'Electric Pianos · Rhodes & Wurly', type: 'Free / Open Source', sub: 'FOSS · Free · Suitcase 73 EP', vendor: 'Greg Sullivan', license: 'CC-BY-3.0', foss: true },
      { name: 'MDA ePiano (LV2 / VST3)', cat: 'Electric Pianos · Rhodes & Wurly', type: 'Free / Open Source', sub: 'FOSS · MIT · Rhodes Tine Synth', vendor: 'Paul Kellett / MDA', license: 'MIT', foss: true },
      { name: 'MDA Piano (LV2 / VST3)', cat: 'Pianos · Grand & Concert', type: 'Free / Open Source', sub: 'FOSS · MIT · Acoustic Piano', vendor: 'Paul Kellett / MDA', license: 'MIT', foss: true },
      { name: 'Open Wurly 200A Reed EP (SFZ)', cat: 'Electric Pianos · Rhodes & Wurly', type: 'Free / Open Source', sub: 'FOSS · CC0 · Classic Reed EP', vendor: 'FreePats / Open SFZ', license: 'CC0', foss: true },
      { name: 'MrTramp-Style Reed EP (LV2)', cat: 'Electric Pianos · Rhodes & Wurly', type: 'Free / Open Source', sub: 'FOSS · GPL · Modeled Wurly', vendor: 'Open DSP Keys', license: 'GPL-3.0', foss: true },
      { name: 'Electric Grand CP-80 (SFZ)', cat: 'Electric Pianos · Rhodes & Wurly', type: 'Free / Open Source', sub: 'FOSS · CC-BY · Stage Electric Grand', vendor: 'Open SFZ Library', license: 'CC-BY-4.0', foss: true },
      { name: 'Funky Clavinet D6 (SFZ)', cat: 'Electric Pianos · Rhodes & Wurly', type: 'Free / Open Source', sub: 'FOSS · CC0 · Clavinet', vendor: 'FreePats Project', license: 'CC0', foss: true },
      { name: 'Dexed FM Electric Piano Bank', cat: 'Electric Pianos · Rhodes & Wurly', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · 80s FM EP', vendor: 'Digital Suburban', license: 'GPL-3.0', foss: true },
      { name: 'Blanchet 1720 Harpsichord (SFZ)', cat: 'Organs & Keys', type: 'Free / Open Source', sub: 'FOSS · CC0 · Harpsichord', vendor: 'FreePats Project', license: 'CC0', foss: true },
      { name: 'Aeolus Pipe Organ (LV2)', cat: 'Organs & Keys', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Pipe Organ', vendor: 'Fons Adriaensen', license: 'GPL-3.0', foss: true },
      { name: 'Foo-YC20 Combo Organ (LV2)', cat: 'Organs & Keys', type: 'Free / Open Source', sub: 'FOSS · BSD · 60s Combo Organ', vendor: 'Sampo Savolainen', license: 'BSD-2-Clause', foss: true },
      { name: 'VSCO2 Celesta & Vibraphone (SFZ)', cat: 'Organs & Keys', type: 'Free / Open Source', sub: 'FOSS · CC0 · Mallets & Keys', vendor: 'Versilian Studios', license: 'CC0', foss: true },
      { name: 'FluidR3 GM Pianos & Keys (SF2)', cat: 'Samplers & SFZ Players', type: 'Free / Open Source', sub: 'FOSS · MIT · Complete GM Keys', vendor: 'Frank Wen', license: 'MIT', foss: true },

      /* Free & Open-Source Bass Synths (MPE-Compatible, Acid 303, West-Coast & Analog Sub) */
      { name: 'Vital · MPE Bass & Wavetable', cat: 'Bass Synths · MPE & Acid', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Full MPE', vendor: 'Matt Tytel', license: 'GPL-3.0', foss: true },
      { name: 'Surge XT · MPE Sub & Reese', cat: 'Bass Synths · MPE & Acid', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Full MPE', vendor: 'Surge Synth Team', license: 'GPL-3.0', storeId: 'surge-xt', foss: true },
      { name: 'Six Sines · MPE FM Bass', cat: 'Bass Synths · MPE & Acid', type: 'Free / Open Source', sub: 'FOSS · MIT · Full MPE FM', vendor: 'Six Sines project', license: 'MIT', storeId: 'six-sines', foss: true },
      { name: 'Odin 2 · MPE Semi-Modular Bass', cat: 'Bass Synths · MPE & Acid', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · MPE Ready', vendor: 'Odin 2 project', license: 'GPL-3.0', storeId: 'odin2', foss: true },
      { name: 'OB-Xf · MPE Analog Fat Bass', cat: 'Bass Synths · MPE & Acid', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Full MPE', vendor: 'Surge Synth Team', license: 'GPL-3.0', storeId: 'ob-xf', foss: true },
      { name: 'Resonarium · MPE Physical Bass', cat: 'Bass Synths · MPE & Acid', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Full MPE', vendor: 'Resonarium project', license: 'GPL-3.0', storeId: 'resonarium', foss: true },
      { name: 'Cardinal · MPE Modular Bass', cat: 'Bass Synths · MPE & Acid', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Full MPE', vendor: 'DISTRHO', license: 'GPL-3.0', storeId: 'cardinal', foss: true },
      { name: 'Pendulate · MPE Chaotic Bass', cat: 'Bass Synths · MPE & Acid', type: 'Freeware', sub: 'Freeware · Full MPE · West-Coast', vendor: 'Newfangled Audio', license: 'freeware', foss: false },
      { name: 'Helm · MPE Poly/Sub Bass', cat: 'Bass Synths · MPE & Acid', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · MPE / Slide', vendor: 'Matt Tytel', license: 'GPL-3.0', foss: true },
      { name: 'Sfizioso · MPE SFZ Bass Player', cat: 'Bass Synths · MPE & Acid', type: 'Free / Open Source', sub: 'FOSS · AGPL-3.0 · Full MPE', vendor: 'Sfizioso project', license: 'AGPL-3.0', storeId: 'sfizioso-player', foss: true },
      { name: 'JC303 · Open Acid Bassline', cat: 'Bass Synths · MPE & Acid', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Open303 DSP', vendor: 'Midilab / Open303', license: 'GPL-3.0', foss: true },
      { name: 'TAL-BassLine · Analog Mono Bass', cat: 'Bass Synths · MPE & Acid', type: 'Freeware', sub: 'Freeware · SH-101 Bass', vendor: 'TAL Software', license: 'freeware', foss: false },
      { name: 'SocaLabs Wavetable MPE Bass', cat: 'Bass Synths · MPE & Acid', type: 'Free / Open Source', sub: 'FOSS · BSD-3 · MPE Wavetable', vendor: 'SocaLabs', license: 'BSD-3-Clause', foss: true },
      { name: 'Charlatan 3 · Virtual Analog Bass', cat: 'Bass Synths · MPE & Acid', type: 'Freeware', sub: 'Freeware · VST3/CLAP · Punchy Sub', vendor: 'Blaukraut Engineering', license: 'freeware', foss: false },
      { name: 'FreePats Upright Double Bass (SFZ)', cat: 'Bass Synths · MPE & Acid', type: 'Free / Open Source', sub: 'FOSS · CC0 · Acoustic Bass', vendor: 'FreePats Project', license: 'CC0', foss: true },
      { name: 'FreePats Electric Finger Bass (SFZ)', cat: 'Bass Synths · MPE & Acid', type: 'Free / Open Source', sub: 'FOSS · CC0 · Electric Bass', vendor: 'FreePats Project', license: 'CC0', foss: true },
    ],

    /* ── 4. AUDIO EFFECTS (Target: 50-65+) ──────────────────────────────────── */
    afx: [
      /* EQ & Filters */
      { name: 'HypnoMix Filter', cat: 'EQ & Filters', type: 'Built-in', sub: 'HypnoMix · 24 dB SVF + LFO/Env', vendor: 'HypnoMix', license: 'GPL-3.0', pluginId: 'lv2:urn:hypnomix:filter', uniqueId: 'urn:hypnomix:filter', pluginName: 'HypnoMix Filter', foss: true },
      { name: 'Dubstep Wobble', cat: 'EQ & Filters', type: 'Built-in', sub: 'HypnoMix Filter · Synced LFO Wobble', vendor: 'HypnoMix', license: 'GPL-3.0', pluginId: 'lv2:urn:hypnomix:filter', uniqueId: 'urn:hypnomix:filter', pluginName: 'HypnoMix Filter', presetParams: [[0, 0], [1, 1], [2, 340], [3, 4.2], [4, 6.5], [5, 2.8], [7, 1], [8, 5], [9, 0], [14, 100], [15, 1]], foss: true },
      { name: 'Wah-Wah Auto Filter', cat: 'EQ & Filters', type: 'Built-in', sub: 'HypnoMix Filter · Envelope & LFO Wah', vendor: 'HypnoMix', license: 'GPL-3.0', pluginId: 'lv2:urn:hypnomix:filter', uniqueId: 'urn:hypnomix:filter', pluginName: 'HypnoMix Filter', presetParams: [[0, 2], [1, 0], [2, 680], [3, 4.8], [4, 4.0], [5, 1.1], [6, 1.8], [7, 0], [11, 2.4], [12, 6.0], [13, 140.0], [14, 100], [15, 1]], foss: true },
      { name: 'ZL Equalizer 2', cat: 'EQ & Filters', type: 'Free / Open Source', sub: 'FOSS · AGPL-3.0 · Dynamic EQ', vendor: 'ZL Audio', license: 'AGPL-3.0', storeId: 'zl-equalizer-2', foss: true },
      { name: 'ChowMultiTool', cat: 'EQ & Filters', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · EQ & Filter', vendor: 'Chowdhury DSP', license: 'GPL-3.0', storeId: 'chowmultitool', foss: true },
      { name: 'FILT-R', cat: 'EQ & Filters', type: 'Free / Open Source', sub: 'FOSS · AGPL-3.0 · Envelope Filter', vendor: 'tilr', license: 'AGPL-3.0', storeId: 'filtr', foss: true },
      { name: 'TAL-Filter-2', cat: 'EQ & Filters', type: 'Freeware', sub: 'Freeware · Synced Filter', vendor: 'TAL Software', license: 'freeware', storeId: 'tal-filter-2', foss: false },
      { name: 'LSP Parametric Equalizer x16', cat: 'EQ & Filters', type: 'Free / Open Source', sub: 'FOSS · LGPL-3.0 · LV2/VST3', vendor: 'LSP Project', license: 'LGPL-3.0', foss: true },
      { name: 'TDR Nova', cat: 'EQ & Filters', type: 'Freeware', sub: 'Freeware · Parallel Dynamic EQ', vendor: 'Tokyo Dawn Labs', license: 'freeware', foss: false },
      { name: 'TDR VOS SlickEQ', cat: 'EQ & Filters', type: 'Freeware', sub: 'Freeware · Mastering EQ', vendor: 'Tokyo Dawn Labs', license: 'freeware', foss: false },

      /* Dynamics & Compressors */
      { name: 'ZL Compressor', cat: 'Dynamics & Compressors', type: 'Free / Open Source', sub: 'FOSS · AGPL-3.0 · Oversampled', vendor: 'ZL Audio', license: 'AGPL-3.0', storeId: 'zl-compressor', foss: true },
      { name: 'Valentine', cat: 'Dynamics & Compressors', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Bus Comp', vendor: 'Tote Bag Labs', license: 'GPL-3.0', storeId: 'valentine', foss: true },
      { name: 'GATE-12', cat: 'Dynamics & Compressors', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Trance Gate', vendor: 'tilr', license: 'GPL-3.0', storeId: 'gate12', foss: true },
      { name: 'ZAM Plugins', cat: 'Dynamics & Compressors', type: 'Free / Open Source', sub: 'FOSS · GPL-2.0 · Dynamics Suite', vendor: 'ZAM Plugins project', license: 'GPL-2.0', storeId: 'zam-plugins', foss: true },
      { name: 'OTT', cat: 'Dynamics & Compressors', type: 'Freeware', sub: 'Freeware · Multiband Comp', vendor: 'Xfer Records', license: 'freeware', storeId: 'ott', foss: false },
      { name: 'Klanghelm MJUC jr.', cat: 'Dynamics & Compressors', type: 'Freeware', sub: 'Freeware · Tube Comp', vendor: 'Klanghelm', license: 'freeware', storeId: 'klanghelm-mjuc-jr', foss: false },
      { name: 'TDR Molotok', cat: 'Dynamics & Compressors', type: 'Freeware', sub: 'Freeware · Character Comp', vendor: 'Tokyo Dawn Labs', license: 'freeware', storeId: 'tdr-molotok', foss: false },
      { name: 'TDR Kotelnikov', cat: 'Dynamics & Compressors', type: 'Freeware', sub: 'Freeware · Mastering Comp', vendor: 'Tokyo Dawn Labs', license: 'freeware', foss: false },
      { name: 'LSP Multiband Compressor', cat: 'Dynamics & Compressors', type: 'Free / Open Source', sub: 'FOSS · LGPL-3.0 · 8-Band', vendor: 'LSP Project', license: 'LGPL-3.0', foss: true },

      /* Limiters & Maximizers */
      { name: 'master_me', cat: 'Limiters & Maximizers', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Mastering Chain', vendor: 'master_me project', license: 'GPL-3.0', storeId: 'master-me', foss: true },
      { name: 'LoudMax', cat: 'Limiters & Maximizers', type: 'Freeware', sub: 'Freeware · True-Peak Limiter', vendor: 'Thomas Mundt', license: 'freeware', storeId: 'loudmax', foss: false },
      { name: 'x42 dpl Digital Peak Limiter', cat: 'Limiters & Maximizers', type: 'Free / Open Source', sub: 'FOSS · GPL-2.0 · Look-Ahead', vendor: 'x42 Plugins', license: 'GPL-2.0', foss: true },
      { name: 'LSP Limiter Stereo', cat: 'Limiters & Maximizers', type: 'Free / Open Source', sub: 'FOSS · LGPL-3.0 · Oversampled', vendor: 'LSP Project', license: 'LGPL-3.0', foss: true },

      /* Reverbs & Convolvers */
      { name: 'Dragonfly Reverb', cat: 'Reverbs & Convolvers', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Hall/Room/Plate', vendor: 'Dragonfly Reverb project', license: 'GPL-3.0', storeId: 'dragonfly-reverb', foss: true },
      { name: 'REEV-R', cat: 'Reverbs & Convolvers', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Mod Convolution', vendor: 'tilr', license: 'GPL-3.0', storeId: 'reevr', foss: true },
      { name: 'Dragonfly Plate Reverb', cat: 'Reverbs & Convolvers', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Vocal Plate', vendor: 'Dragonfly Reverb project', license: 'GPL-3.0', foss: true },
      { name: 'LSP Impulse Responses', cat: 'Reverbs & Convolvers', type: 'Free / Open Source', sub: 'FOSS · LGPL-3.0 · IR Convolver', vendor: 'LSP Project', license: 'LGPL-3.0', foss: true },

      /* Delays & Echoes */
      { name: 'ChowMatrix', cat: 'Delays & Echoes', type: 'Free / Open Source', sub: 'FOSS · BSD-3 · Tree Delay', vendor: 'Chowdhury DSP', license: 'BSD-3-Clause', storeId: 'chowmatrix', foss: true },
      { name: 'TIME-12', cat: 'Delays & Echoes', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Envelope Delay', vendor: 'tilr', license: 'GPL-3.0', storeId: 'time12', foss: true },
      { name: 'Calf Vintage Delay', cat: 'Delays & Echoes', type: 'Free / Open Source', sub: 'FOSS · LGPL-2.1 · Tape Echo', vendor: 'Calf Studio Gear', license: 'LGPL-2.1', foss: true },

      /* Chorus, Flanger & Phaser */
      { name: 'TAL-Chorus-LX', cat: 'Modulation', type: 'Freeware', sub: 'Freeware · Analog Stereo Chorus', vendor: 'TAL Software', license: 'freeware', storeId: 'tal-chorus-lx', foss: false },
      { name: 'ValhallaSupermassive', cat: 'Reverbs & Convolvers', type: 'Freeware', sub: 'Freeware · VST3/AU · Reverb & Delay', vendor: 'ValhallaDSP', license: 'freeware', storeId: 'valhalla-supermassive', foss: false },
      { name: 'ValhallaFreqEcho', cat: 'Delays & Echoes', type: 'Freeware', sub: 'Freeware · VST3/AU · Frequency-Shift Echo', vendor: 'ValhallaDSP', license: 'freeware', storeId: 'valhalla-freq-echo', foss: false },
      { name: 'ValhallaSpaceModulator', cat: 'Modulation', type: 'Freeware', sub: 'Freeware · VST3/AU · Chorus & Flanger', vendor: 'ValhallaDSP', license: 'freeware', storeId: 'valhalla-space-modulator', foss: false },
      { name: 'Starlight Shimmer', cat: 'Reverbs & Convolvers', type: 'Freeware', sub: 'Freeware · AU · Shimmer Reverb', vendor: 'Chaos Audio', license: 'freeware', storeId: 'starlight-shimmer', foss: false },
      { name: 'Calf Flanger', cat: 'Modulation', type: 'Free / Open Source', sub: 'FOSS · LGPL-2.1 · LV2 Flanger', vendor: 'Calf Studio Gear', license: 'LGPL-2.1', foss: true },
      { name: 'Calf Multi Chorus', cat: 'Modulation', type: 'Free / Open Source', sub: 'FOSS · LGPL-2.1 · 8-Voice', vendor: 'Calf Studio Gear', license: 'LGPL-2.1', foss: true },

      /* Tape, Saturation & Distortion */
      { name: 'Airwindows Consolidated', cat: 'Tape & Saturation', type: 'Free / Open Source', sub: 'FOSS · MIT · 350+ Processors', vendor: 'Airwindows', license: 'MIT', storeId: 'airwindows-consolidated', foss: true },
      { name: 'CHOW Tape Model', cat: 'Tape & Saturation', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Reel-to-Reel', vendor: 'Chowdhury DSP', license: 'GPL-3.0', storeId: 'chowtapemodel', foss: true },
      { name: 'BYOD (Build Your Own Distortion)', cat: 'Tape & Saturation', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Modular Drive', vendor: 'Chowdhury DSP', license: 'GPL-3.0', storeId: 'byod', foss: true },
      { name: 'Wolf Shaper', cat: 'Tape & Saturation', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Waveshaper', vendor: 'Wolf Plugins', license: 'GPL-3.0', storeId: 'wolf-shaper', foss: true },
      { name: 'Fire', cat: 'Tape & Saturation', type: 'Free / Open Source', sub: 'FOSS · AGPL-3.0 · Multiband FX', vendor: 'Blue Wings', license: 'AGPL-3.0', storeId: 'fire', foss: true },
      { name: 'Klanghelm IVGI', cat: 'Tape & Saturation', type: 'Freeware', sub: 'Freeware · Console Drive', vendor: 'Klanghelm', license: 'freeware', storeId: 'klanghelm-ivgi', foss: false },

      /* Amp Sims & Cab IRs */
      { name: 'AIDA-X', cat: 'Amp Sims & Cab IRs', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Neural Amp', vendor: 'AIDA DSP', license: 'GPL-3.0', storeId: 'aida-x', foss: true },
      { name: 'Neural Amp Modeler (NAM)', cat: 'Amp Sims & Cab IRs', type: 'Free / Open Source', sub: 'FOSS · MIT · Neural Amp Sim', vendor: 'Steven Atkinson', license: 'MIT', storeId: 'neural-amp-modeler', foss: true },
      { name: 'Guitarix Tube Amp', cat: 'Amp Sims & Cab IRs', type: 'Free / Open Source', sub: 'FOSS · GPL-2.0 · Guitar & Cab', vendor: 'Guitarix Team', license: 'GPL-2.0', foss: true },

      /* Stereo, Spatial & Multi-FX */
      { name: 'Surge XT Effects', cat: 'Stereo & Multi-FX', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Multi-FX Bank', vendor: 'Surge Synth Team', license: 'GPL-3.0', foss: true },
      { name: 'Ildaeil', cat: 'Stereo & Multi-FX', type: 'Free / Open Source', sub: 'FOSS · GPL-2.0 · Mini-Host', vendor: 'DISTRHO', license: 'GPL-2.0', storeId: 'ildaeil', foss: true },
      { name: 'PaulXStretch', cat: 'Stereo & Multi-FX', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Extreme Stretch', vendor: 'Xenakios / Nasca', license: 'GPL-3.0', foss: true },

      /* Pitch, Vocal & Restoration */
      { name: 'QPitch', cat: 'Pitch & Vocal', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Pitch Correct', vendor: 'QPitch project', license: 'GPL-3.0', storeId: 'qpitch', foss: true },
      { name: 'StftPitchShiftPlugin', cat: 'Pitch & Vocal', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Formant Shift', vendor: 'StftPitchShiftPlugin project', license: 'GPL-3.0', storeId: 'stftpitchshift', foss: true },
      { name: 'Noise Repellent', cat: 'Pitch & Vocal', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · Spectral Denoise', vendor: 'Noise Repellent project', license: 'GPL-3.0', storeId: 'noise-repellent', foss: true },
      { name: 'Real-time Noise Suppression', cat: 'Pitch & Vocal', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · RNNoise Speech', vendor: 'Real-time Noise Suppression project', license: 'GPL-3.0', storeId: 'rnnoise-voice', foss: true },

      /* Metering & Analysis */
      { name: 'Voxengo SPAN', cat: 'Metering & Analysis', type: 'Freeware', sub: 'Freeware · FFT Analyzer', vendor: 'Voxengo', license: 'freeware', storeId: 'voxengo-span', foss: false },
      { name: 'Youlean Loudness Meter', cat: 'Metering & Analysis', type: 'Freeware', sub: 'Freeware · LUFS & True Peak', vendor: 'Youlean', license: 'freeware', storeId: 'youlean-loudness-meter', foss: false },
      { name: 'TDR Prism', cat: 'Metering & Analysis', type: 'Freeware', sub: 'Freeware · Spectral Analyzer', vendor: 'Tokyo Dawn Labs', license: 'freeware', storeId: 'tdr-prism', foss: false },
      { name: 'x42 EBU R128 Meter', cat: 'Metering & Analysis', type: 'Free / Open Source', sub: 'FOSS · GPL-2.0 · Loudness', vendor: 'x42 Plugins', license: 'GPL-2.0', foss: true },

      /* SuperDuper DSP v0.23.0 (MIT, CLAP for Apple silicon Macs; every parameter reachable over the maker's MCP server) */
      { name: 'SuperDuper Limiter', cat: 'Limiters & Maximizers', type: 'Free / Open Source', sub: 'FOSS · MIT · True-Peak Limiter · MCP', vendor: 'SuperDuper DSP', license: 'MIT', storeId: 'superduper-limiter', foss: true },
      { name: 'SuperDuper LinEQ', cat: 'EQ & Filters', type: 'Free / Open Source', sub: 'FOSS · MIT · Linear-Phase EQ · MCP', vendor: 'SuperDuper DSP', license: 'MIT', storeId: 'superduper-lineq', foss: true },
      { name: 'SuperDuper Multiband', cat: 'Dynamics & Compressors', type: 'Free / Open Source', sub: 'FOSS · MIT · 2-4 Band Comp · MCP', vendor: 'SuperDuper DSP', license: 'MIT', storeId: 'superduper-multiband', foss: true },
      { name: 'SuperDuper Spectrum', cat: 'Metering & Analysis', type: 'Free / Open Source', sub: 'FOSS · MIT · FFT, LUFS & True Peak · MCP', vendor: 'SuperDuper DSP', license: 'MIT', storeId: 'superduper-spectrum', foss: true },
      { name: 'SuperDuper Saturator', cat: 'Tape & Saturation', type: 'Free / Open Source', sub: 'FOSS · MIT · Tape/Tube Drive · MCP', vendor: 'SuperDuper DSP', license: 'MIT', storeId: 'superduper-saturator', foss: true },
      { name: 'SuperDuper Vocal', cat: 'Pitch & Vocal', type: 'Free / Open Source', sub: 'FOSS · MIT · De-Ess & Repair · MCP', vendor: 'SuperDuper DSP', license: 'MIT', storeId: 'superduper-vocal', foss: true },
      { name: 'SuperDuper Tune', cat: 'Pitch & Vocal', type: 'Free / Open Source', sub: 'FOSS · MIT · Pitch Correct · MCP', vendor: 'SuperDuper DSP', license: 'MIT', storeId: 'superduper-tune', foss: true },
      { name: 'SuperDuper Supermass', cat: 'Reverbs & Convolvers', type: 'Free / Open Source', sub: 'FOSS · MIT · 28 s Ambient Wash · MCP', vendor: 'SuperDuper DSP', license: 'MIT', storeId: 'superduper-supermass', foss: true },
      { name: 'SuperDuper Double', cat: 'Pitch & Vocal', type: 'Free / Open Source', sub: 'FOSS · MIT · Vocal Doubler · MCP', vendor: 'SuperDuper DSP', license: 'MIT', storeId: 'superduper-double', foss: true },
      { name: 'SuperDuper Vocoder', cat: 'Pitch & Vocal', type: 'Free / Open Source', sub: 'FOSS · MIT · Channel Vocoder · MCP', vendor: 'SuperDuper DSP', license: 'MIT', storeId: 'superduper-vocoder', foss: true },
      { name: 'SuperDuper MidSide', cat: 'Stereo & Multi-FX', type: 'Free / Open Source', sub: 'FOSS · MIT · M/S Width · MCP', vendor: 'SuperDuper DSP', license: 'MIT', storeId: 'superduper-midside', foss: true },
      { name: 'SuperDuper Morph', cat: 'Stereo & Multi-FX', type: 'Free / Open Source', sub: 'FOSS · MIT · Timbre Morph · MCP', vendor: 'SuperDuper DSP', license: 'MIT', storeId: 'superduper-morph', foss: true },
    ],

    /* ── 5. MIDI EFFECTS (Target: 20-25+) ───────────────────────────────────── */
    mfx: [
      { name: 'Random', cat: 'Generators', type: 'Built-in', sub: 'Built-in · Pitch Chance', foss: true },
      { name: 'Strum', cat: 'Chords & Harmony', type: 'Built-in', sub: 'Built-in · Chord Roll', foss: true },
      { name: 'Euclidean Rhythm', cat: 'Generators', type: 'Built-in', sub: 'Built-in · Polyrhythm', foss: true },
      { name: 'Step Sequencer', cat: 'Generators', type: 'Built-in', sub: 'Built-in · 16-Step', foss: true },
      { name: 'Poly-Rhythm Generator', cat: 'Generators', type: 'Built-in', sub: 'Built-in · Multi-Lane', foss: true },
      { name: 'CC LFO', cat: 'Modulation & Expression', type: 'Built-in', sub: 'Built-in · MIDI LFO', foss: true },
      { name: 'Expression Control', cat: 'Modulation & Expression', type: 'Built-in', sub: 'Built-in · Aftertouch/MW', foss: true },
      { name: 'Note Echo', cat: 'Timing & Gate', type: 'Built-in', sub: 'Built-in · MIDI Delay', foss: true },
      { name: 'Microtuner', cat: 'Pitch & Scale', type: 'Built-in', sub: 'Built-in · Scala / MTS', foss: true },
      { name: 'Key Split', cat: 'Routing & Utility', type: 'Built-in', sub: 'Built-in · Zone Router', foss: true },
      { name: 'Velocity Curve', cat: 'Feel & Velocity', type: 'Built-in', sub: 'Built-in · Dynamics Map', foss: true },
      { name: 'Sustain Gate', cat: 'Timing & Gate', type: 'Built-in', sub: 'Built-in · Hold & Release', foss: true },
      { name: 'MPE Mapper', cat: 'Modulation & Expression', type: 'Built-in', sub: 'Built-in · Per-Note Expr', foss: true },
      { name: 'MPE Emulator', cat: 'Modulation & Expression', type: 'Free / Open Source', sub: 'FOSS · GPL-3.0 · VST3', vendor: 'MPE Emulator project', license: 'GPL-3.0', storeId: 'mpe-emulator', foss: true },
      { name: 'Probability Gate', cat: 'Generators', type: 'Built-in', sub: 'Built-in · Generative', foss: true },
      { name: 'Bassline Generator', cat: 'Generators', type: 'Built-in', sub: 'Built-in · Acid & Root', foss: true },
      { name: 'Chord Inverter', cat: 'Chords & Harmony', type: 'Built-in', sub: 'Built-in · Voice Leading', foss: true },
      { name: 'x42 MIDI Filter Suite', cat: 'Routing & Utility', type: 'Free / Open Source', sub: 'FOSS · GPL-2.0 · LV2', vendor: 'x42 Plugins', license: 'GPL-2.0', foss: true },
    ],

    /* ── 6. PLUG-INS (Target: 40-55+) ───────────────────────────────────────── */
    plug: [
      /* LSP Suite */
      { name: 'LSP Parametric EQ x16', cat: 'LSP Suite', type: 'Free / Open Source', sub: 'FOSS · LV2/VST3 · LGPL-3.0', vendor: 'LSP Project', license: 'LGPL-3.0', foss: true },
      { name: 'LSP Multiband Compressor Stereo', cat: 'LSP Suite', type: 'Free / Open Source', sub: 'FOSS · LV2/VST3 · LGPL-3.0', vendor: 'LSP Project', license: 'LGPL-3.0', foss: true },
      { name: 'LSP Sidechain Compressor', cat: 'LSP Suite', type: 'Free / Open Source', sub: 'FOSS · LV2/VST3 · LGPL-3.0', vendor: 'LSP Project', license: 'LGPL-3.0', foss: true },
      { name: 'LSP Limiter Stereo', cat: 'LSP Suite', type: 'Free / Open Source', sub: 'FOSS · LV2/VST3 · LGPL-3.0', vendor: 'LSP Project', license: 'LGPL-3.0', foss: true },
      { name: 'LSP Gate Stereo', cat: 'LSP Suite', type: 'Free / Open Source', sub: 'FOSS · LV2/VST3 · LGPL-3.0', vendor: 'LSP Project', license: 'LGPL-3.0', foss: true },
      { name: 'LSP Impulse Responses Stereo', cat: 'LSP Suite', type: 'Free / Open Source', sub: 'FOSS · LV2/VST3 · LGPL-3.0', vendor: 'LSP Project', license: 'LGPL-3.0', foss: true },
      { name: 'LSP Spectrum Analyzer', cat: 'LSP Suite', type: 'Free / Open Source', sub: 'FOSS · LV2/VST3 · LGPL-3.0', vendor: 'LSP Project', license: 'LGPL-3.0', foss: true },

      /* x42 Suite */
      { name: 'x42 Parametric Equalizer', cat: 'x42 Suite', type: 'Free / Open Source', sub: 'FOSS · LV2 · GPL-2.0', vendor: 'x42 Plugins', license: 'GPL-2.0', foss: true },
      { name: 'x42 EBU R128 Loudness Meter', cat: 'x42 Suite', type: 'Free / Open Source', sub: 'FOSS · LV2 · GPL-2.0', vendor: 'x42 Plugins', license: 'GPL-2.0', foss: true },
      { name: 'x42 Stereo Phase Correlation', cat: 'x42 Suite', type: 'Free / Open Source', sub: 'FOSS · LV2 · GPL-2.0', vendor: 'x42 Plugins', license: 'GPL-2.0', foss: true },
      { name: 'x42 Pitch Corrector (fat1)', cat: 'x42 Suite', type: 'Free / Open Source', sub: 'FOSS · LV2 · GPL-2.0', vendor: 'x42 Plugins', license: 'GPL-2.0', foss: true },
      { name: 'x42 Whirl Rotary Speaker', cat: 'x42 Suite', type: 'Free / Open Source', sub: 'FOSS · LV2 · GPL-2.0', vendor: 'x42 Plugins', license: 'GPL-2.0', foss: true },

      /* Airwindows */
      { name: 'Airwindows Consolidated', cat: 'Airwindows', type: 'Free / Open Source', sub: 'FOSS · VST3/AU/CLAP · MIT', vendor: 'Airwindows', license: 'MIT', storeId: 'airwindows-consolidated', foss: true },
      { name: 'Airwindows BezEQ4', cat: 'Airwindows', type: 'Free / Open Source', sub: 'FOSS · Zero-Latency Bezier 4-Band EQ · MIT', vendor: 'Airwindows', license: 'MIT', storeId: 'airwindows-consolidated', foss: true },
      { name: 'Airwindows ToTape8', cat: 'Airwindows', type: 'Free / Open Source', sub: 'FOSS · VST3/AU · MIT', vendor: 'Airwindows', license: 'MIT', foss: true },
      { name: 'Airwindows Console8', cat: 'Airwindows', type: 'Free / Open Source', sub: 'FOSS · VST3/AU · MIT', vendor: 'Airwindows', license: 'MIT', foss: true },
      { name: 'Airwindows Galactic Reverb', cat: 'Airwindows', type: 'Free / Open Source', sub: 'FOSS · VST3/AU · MIT', vendor: 'Airwindows', license: 'MIT', foss: true },

      /* ChowDSP */
      { name: 'CHOW Tape Model', cat: 'ChowDSP', type: 'Free / Open Source', sub: 'FOSS · VST3/AU/CLAP · GPL-3.0', vendor: 'Chowdhury DSP', license: 'GPL-3.0', storeId: 'chowtapemodel', foss: true },
      { name: 'ChowMatrix', cat: 'ChowDSP', type: 'Free / Open Source', sub: 'FOSS · VST3/AU · BSD-3', vendor: 'Chowdhury DSP', license: 'BSD-3-Clause', storeId: 'chowmatrix', foss: true },
      { name: 'ChowMultiTool', cat: 'ChowDSP', type: 'Free / Open Source', sub: 'FOSS · VST3/AU · GPL-3.0', vendor: 'Chowdhury DSP', license: 'GPL-3.0', storeId: 'chowmultitool', foss: true },
      { name: 'BYOD (Build Your Own Distortion)', cat: 'ChowDSP', type: 'Free / Open Source', sub: 'FOSS · VST3/AU/CLAP · GPL-3.0', vendor: 'Chowdhury DSP', license: 'GPL-3.0', storeId: 'byod', foss: true },
      { name: 'ChowKick', cat: 'ChowDSP', type: 'Free / Open Source', sub: 'FOSS · VST3/AU/CLAP · BSD-3', vendor: 'Chowdhury DSP', license: 'BSD-3-Clause', storeId: 'chowkick', foss: true },

      /* Dragonfly Reverbs */
      { name: 'Dragonfly Room Reverb', cat: 'Dragonfly Reverbs', type: 'Free / Open Source', sub: 'FOSS · VST3/CLAP/LV2 · GPL-3.0', vendor: 'Dragonfly Reverb project', license: 'GPL-3.0', foss: true },
      { name: 'Dragonfly Plate Reverb', cat: 'Dragonfly Reverbs', type: 'Free / Open Source', sub: 'FOSS · VST3/CLAP/LV2 · GPL-3.0', vendor: 'Dragonfly Reverb project', license: 'GPL-3.0', foss: true },
      { name: 'Dragonfly Early Reflections', cat: 'Dragonfly Reverbs', type: 'Free / Open Source', sub: 'FOSS · VST3/CLAP/LV2 · GPL-3.0', vendor: 'Dragonfly Reverb project', license: 'GPL-3.0', foss: true },

      /* ZL Audio */
      { name: 'ZL Equalizer 2', cat: 'ZL Audio', type: 'Free / Open Source', sub: 'FOSS · VST3/AU · AGPL-3.0', vendor: 'ZL Audio', license: 'AGPL-3.0', storeId: 'zl-equalizer-2', foss: true },
      { name: 'ZL Compressor', cat: 'ZL Audio', type: 'Free / Open Source', sub: 'FOSS · VST3/AU · AGPL-3.0', vendor: 'ZL Audio', license: 'AGPL-3.0', storeId: 'zl-compressor', foss: true },
      { name: 'ZL Warm', cat: 'ZL Audio', type: 'Free / Open Source', sub: 'FOSS · VST3/AU/CLAP · GPL-3.0', vendor: 'ZL Audio', license: 'GPL-3.0', storeId: 'zl-warm', foss: true },

      /* Dusk Audio */
      { name: 'Dusk Multi-Comp', cat: 'Dusk Audio', type: 'Free / Open Source', sub: 'FOSS · VST3/AU/CLAP/LV2 · GPL-3.0', vendor: 'Dusk Audio', license: 'GPL-3.0', storeId: 'dusk-multi-comp', foss: true },
      { name: 'Dusk 4K EQ', cat: 'Dusk Audio', type: 'Free / Open Source', sub: 'FOSS · VST3/AU/CLAP/LV2 · GPL-3.0', vendor: 'Dusk Audio', license: 'GPL-3.0', storeId: 'dusk-4k-eq', foss: true },
      { name: 'Dusk Multi-Q', cat: 'Dusk Audio', type: 'Free / Open Source', sub: 'FOSS · VST3/AU/CLAP/LV2 · GPL-3.0', vendor: 'Dusk Audio', license: 'GPL-3.0', storeId: 'dusk-multi-q', foss: true },
      { name: 'Dusk TapeMachine', cat: 'Dusk Audio', type: 'Free / Open Source', sub: 'FOSS · VST3/AU/CLAP/LV2 · GPL-3.0', vendor: 'Dusk Audio', license: 'GPL-3.0', storeId: 'dusk-tapemachine', foss: true },
      { name: 'DuskVerb', cat: 'Dusk Audio', type: 'Free / Open Source', sub: 'FOSS · VST3/AU/CLAP/LV2 · GPL-3.0', vendor: 'Dusk Audio', license: 'GPL-3.0', storeId: 'dusk-duskverb', foss: true },

      /* Radar v1.4.0 FOSS Mixing Suites */
      { name: 'SatComp Suite', cat: 'Dynamics & Saturation', type: 'Free / Open Source', sub: 'FOSS · CLAP/VST3 · GPL-3.0', vendor: 'SatComp project', license: 'GPL-3.0', storeId: 'satcomp-suite', foss: true },
      { name: 'VST_Craft Suite', cat: 'Crafted Audio', type: 'Free / Open Source', sub: 'FOSS · CLAP/VST3 · Apache-2.0', vendor: 'Crafted Audio Project', license: 'Apache-2.0', storeId: 'vst-craft-suite', foss: true },
      { name: 'Topology Audio Classics', cat: 'Analog Modeling', type: 'Free / Open Source', sub: 'FOSS · CLAP/VST3 (Win64) · GPL-3.0', vendor: 'Topology Audio', license: 'GPL-3.0', storeId: 'topology-audio-suite', foss: true },
      { name: 'NeuralNote', cat: 'Audio-to-MIDI & Utility', type: 'Free / Open Source', sub: 'FOSS · VST3/AU · Apache-2.0 · MuScriptor', vendor: 'NeuralNote project', license: 'Apache-2.0', storeId: 'neuralnote', foss: true },

      /* Calf Studio Gear */
      { name: 'Calf Multiband Compressor', cat: 'Calf Studio Gear', type: 'Free / Open Source', sub: 'FOSS · LV2 · LGPL-2.1', vendor: 'Calf Studio Gear', license: 'LGPL-2.1', foss: true },
      { name: 'Calf Saturator', cat: 'Calf Studio Gear', type: 'Free / Open Source', sub: 'FOSS · LV2 · LGPL-2.1', vendor: 'Calf Studio Gear', license: 'LGPL-2.1', foss: true },
      { name: 'Calf Reverb', cat: 'Calf Studio Gear', type: 'Free / Open Source', sub: 'FOSS · LV2 · LGPL-2.1', vendor: 'Calf Studio Gear', license: 'LGPL-2.1', foss: true },
      { name: 'Calf Flanger', cat: 'Calf Studio Gear', type: 'Free / Open Source', sub: 'FOSS · LV2 · LGPL-2.1', vendor: 'Calf Studio Gear', license: 'LGPL-2.1', foss: true },

      /* Guitarix & Neural Amp Sims */
      { name: 'Neural Amp Modeler (NAM)', cat: 'Amp Sims · FOSS', type: 'Free / Open Source', sub: 'FOSS · VST3/AU · MIT', vendor: 'Steven Atkinson', license: 'MIT', storeId: 'neural-amp-modeler', foss: true },
      { name: 'AIDA-X Neural Amp', cat: 'Amp Sims · FOSS', type: 'Free / Open Source', sub: 'FOSS · VST3/CLAP/LV2 · GPL-3.0', vendor: 'AIDA DSP', license: 'GPL-3.0', storeId: 'aida-x', foss: true },
      { name: 'Guitarix Amp Simulator', cat: 'Amp Sims · FOSS', type: 'Free / Open Source', sub: 'FOSS · LV2 · GPL-2.0', vendor: 'Guitarix Team', license: 'GPL-2.0', foss: true },
      { name: 'Guitarix Cabinet Convolver', cat: 'Amp Sims · FOSS', type: 'Free / Open Source', sub: 'FOSS · LV2 · GPL-2.0', vendor: 'Guitarix Team', license: 'GPL-2.0', foss: true },

      /* ZamAudio */
      { name: 'ZamCompX2 Stereo', cat: 'ZamAudio', type: 'Free / Open Source', sub: 'FOSS · LV2/VST · GPL-2.0', vendor: 'ZAM Plugins project', license: 'GPL-2.0', storeId: 'zam-plugins', foss: true },
      { name: 'ZamDynamicEQ', cat: 'ZamAudio', type: 'Free / Open Source', sub: 'FOSS · LV2/VST · GPL-2.0', vendor: 'ZAM Plugins project', license: 'GPL-2.0', foss: true },
      { name: 'ZamTube', cat: 'ZamAudio', type: 'Free / Open Source', sub: 'FOSS · LV2/VST · GPL-2.0', vendor: 'ZAM Plugins project', license: 'GPL-2.0', foss: true },

      /* Creative & Utility FOSS */
      { name: 'Wolf Shaper', cat: 'Creative FOSS', type: 'Free / Open Source', sub: 'FOSS · VST3/CLAP/LV2 · GPL-3.0', vendor: 'Wolf Plugins', license: 'GPL-3.0', storeId: 'wolf-shaper', foss: true },
      { name: 'Surge XT FX', cat: 'Creative FOSS', type: 'Free / Open Source', sub: 'FOSS · VST3/AU/CLAP · GPL-3.0', vendor: 'Surge Synth Team', license: 'GPL-3.0', foss: true },
      { name: 'PaulXStretch', cat: 'Creative FOSS', type: 'Free / Open Source', sub: 'FOSS · VST3/AU · GPL-3.0', vendor: 'Xenakios / Nasca', license: 'GPL-3.0', foss: true },
      { name: 'master_me', cat: 'Creative FOSS', type: 'Free / Open Source', sub: 'FOSS · VST3/AU/CLAP/LV2 · GPL-3.0', vendor: 'master_me project', license: 'GPL-3.0', storeId: 'master-me', foss: true },
      { name: 'Noise Repellent', cat: 'Creative FOSS', type: 'Free / Open Source', sub: 'FOSS · VST3/AU/LV2 · GPL-3.0', vendor: 'Noise Repellent project', license: 'GPL-3.0', storeId: 'noise-repellent', foss: true },
      { name: 'GATE-12', cat: 'Creative FOSS', type: 'Free / Open Source', sub: 'FOSS · VST3/AU/LV2 · GPL-3.0', vendor: 'tilr', license: 'GPL-3.0', storeId: 'gate12', foss: true },
      { name: 'TIME-12', cat: 'Creative FOSS', type: 'Free / Open Source', sub: 'FOSS · VST3/AU/LV2 · GPL-3.0', vendor: 'tilr', license: 'GPL-3.0', storeId: 'time12', foss: true },
      { name: 'REEV-R', cat: 'Creative FOSS', type: 'Free / Open Source', sub: 'FOSS · VST3/AU/LV2 · GPL-3.0', vendor: 'tilr', license: 'GPL-3.0', storeId: 'reevr', foss: true },

      /* Curated Freeware Mastering & Mixing */
      { name: 'OTT', cat: 'Freeware · Mix & Master', type: 'Freeware', sub: 'Freeware · VST3/AU', vendor: 'Xfer Records', license: 'freeware', storeId: 'ott', foss: false },
      { name: 'Voxengo SPAN', cat: 'Freeware · Mix & Master', type: 'Freeware', sub: 'Freeware · VST3/AU', vendor: 'Voxengo', license: 'freeware', storeId: 'voxengo-span', foss: false },
      { name: 'Youlean Loudness Meter', cat: 'Freeware · Mix & Master', type: 'Freeware', sub: 'Freeware · VST3/AU', vendor: 'Youlean', license: 'freeware', storeId: 'youlean-loudness-meter', foss: false },
      { name: 'TDR Nova', cat: 'Freeware · Mix & Master', type: 'Freeware', sub: 'Freeware · VST3/AU', vendor: 'Tokyo Dawn Labs', license: 'freeware', foss: false },
      { name: 'TDR Kotelnikov', cat: 'Freeware · Mix & Master', type: 'Freeware', sub: 'Freeware · VST3/AU', vendor: 'Tokyo Dawn Labs', license: 'freeware', foss: false },
      { name: 'TDR Prism', cat: 'Freeware · Mix & Master', type: 'Freeware', sub: 'Freeware · VST3/AU', vendor: 'Tokyo Dawn Labs', license: 'freeware', storeId: 'tdr-prism', foss: false },
      { name: 'LoudMax', cat: 'Freeware · Mix & Master', type: 'Freeware', sub: 'Freeware · VST3/AU', vendor: 'Thomas Mundt', license: 'freeware', storeId: 'loudmax', foss: false },

      /* SuperDuper DSP v0.23.0 (Rust, MIT; the Store installs the CLAP build for Apple silicon Macs) */
      { name: 'SuperDuper Limiter', cat: 'SuperDuper DSP', type: 'Free / Open Source', sub: 'FOSS · CLAP · MIT · MCP', vendor: 'SuperDuper DSP', license: 'MIT', storeId: 'superduper-limiter', foss: true },
      { name: 'SuperDuper LinEQ', cat: 'SuperDuper DSP', type: 'Free / Open Source', sub: 'FOSS · CLAP · MIT · MCP', vendor: 'SuperDuper DSP', license: 'MIT', storeId: 'superduper-lineq', foss: true },
      { name: 'SuperDuper Multiband', cat: 'SuperDuper DSP', type: 'Free / Open Source', sub: 'FOSS · CLAP · MIT · MCP', vendor: 'SuperDuper DSP', license: 'MIT', storeId: 'superduper-multiband', foss: true },
      { name: 'SuperDuper Spectrum', cat: 'SuperDuper DSP', type: 'Free / Open Source', sub: 'FOSS · CLAP · MIT · MCP', vendor: 'SuperDuper DSP', license: 'MIT', storeId: 'superduper-spectrum', foss: true },
      { name: 'SuperDuper Saturator', cat: 'SuperDuper DSP', type: 'Free / Open Source', sub: 'FOSS · CLAP · MIT · MCP', vendor: 'SuperDuper DSP', license: 'MIT', storeId: 'superduper-saturator', foss: true },
      { name: 'SuperDuper Vocal', cat: 'SuperDuper DSP', type: 'Free / Open Source', sub: 'FOSS · CLAP · MIT · MCP', vendor: 'SuperDuper DSP', license: 'MIT', storeId: 'superduper-vocal', foss: true },
      { name: 'SuperDuper Tune', cat: 'SuperDuper DSP', type: 'Free / Open Source', sub: 'FOSS · CLAP · MIT · MCP', vendor: 'SuperDuper DSP', license: 'MIT', storeId: 'superduper-tune', foss: true },
      { name: 'SuperDuper Supermass', cat: 'SuperDuper DSP', type: 'Free / Open Source', sub: 'FOSS · CLAP · MIT · MCP', vendor: 'SuperDuper DSP', license: 'MIT', storeId: 'superduper-supermass', foss: true },
      { name: 'SuperDuper Double', cat: 'SuperDuper DSP', type: 'Free / Open Source', sub: 'FOSS · CLAP · MIT · MCP', vendor: 'SuperDuper DSP', license: 'MIT', storeId: 'superduper-double', foss: true },
      { name: 'SuperDuper Vocoder', cat: 'SuperDuper DSP', type: 'Free / Open Source', sub: 'FOSS · CLAP · MIT · MCP', vendor: 'SuperDuper DSP', license: 'MIT', storeId: 'superduper-vocoder', foss: true },
      { name: 'SuperDuper MidSide', cat: 'SuperDuper DSP', type: 'Free / Open Source', sub: 'FOSS · CLAP · MIT · MCP', vendor: 'SuperDuper DSP', license: 'MIT', storeId: 'superduper-midside', foss: true },
      { name: 'SuperDuper Morph', cat: 'SuperDuper DSP', type: 'Free / Open Source', sub: 'FOSS · CLAP · MIT · MCP', vendor: 'SuperDuper DSP', license: 'MIT', storeId: 'superduper-morph', foss: true },
    ],

    /* ── 7. HYNOMIX TOOLS (Target: 20+) ─────────────────────────────────────── */
    hx: [
      { name: 'hx De-ess', cat: 'Vocal & Timing', type: 'HypnoMix Tool', sub: 'HypnoMix · Sibilance', foss: true },
      { name: 'hx Breath Control', cat: 'Vocal & Timing', type: 'HypnoMix Tool', sub: 'HypnoMix · Vocal Breaths', foss: true },
      { name: 'hx Harmony Balance', cat: 'Vocal & Timing', type: 'HypnoMix Tool', sub: 'HypnoMix · Stack Levels', foss: true },
      { name: 'hx Comp Edge Fix', cat: 'Vocal & Timing', type: 'HypnoMix Tool', sub: 'HypnoMix · Edit Crossfades', foss: true },
      { name: 'hx Click & Pop Repair', cat: 'Cleanup & Repair', type: 'HypnoMix Tool', sub: 'HypnoMix · De-Click', foss: true },
      { name: 'hx Master Match', cat: 'Mastering & Tone', type: 'HypnoMix Tool', sub: 'HypnoMix · Reference EQ', foss: true },
      { name: 'hx Loudness Target', cat: 'Mastering & Tone', type: 'HypnoMix Tool', sub: 'HypnoMix · LUFS / True Peak', foss: true },
      { name: 'hx Phase Check', cat: 'Mastering & Tone', type: 'HypnoMix Tool', sub: 'HypnoMix · Stereo Correlation', foss: true },
      { name: 'hx Sub Mono Lock', cat: 'Mix & Dynamics', type: 'HypnoMix Tool', sub: 'HypnoMix · Low-End Mono', foss: true },
      { name: 'hx Transient Polish', cat: 'Mix & Dynamics', type: 'HypnoMix Tool', sub: 'HypnoMix · Punch & Attack', foss: true },
      { name: 'hx Reference A/B', cat: 'Analysis & Review', type: 'HypnoMix Tool', sub: 'HypnoMix · Loudness-Matched', foss: true },
      { name: 'hx Key & BPM Detect', cat: 'Analysis & Review', type: 'HypnoMix Tool', sub: 'HypnoMix · Tempo & Scale', foss: true },
      { name: 'hx Auto-Section Map', cat: 'Analysis & Review', type: 'HypnoMix Tool', sub: 'HypnoMix · Verse/Chorus Map', foss: true },
      { name: 'hx Stem Split 4-Way', cat: 'Stems & Conversion', type: 'HypnoMix Tool', sub: 'HypnoMix · Vox/Drum/Bass/Other', foss: true },
      { name: 'hx Stem Split 6-Way', cat: 'Stems & Conversion', type: 'HypnoMix Tool', sub: 'HypnoMix · + Guitar & Piano', foss: true },
      { name: 'hx Audio-to-MIDI', cat: 'Stems & Conversion', type: 'HypnoMix Tool', sub: 'HypnoMix · Polyphonic Pitch', foss: true },
    ],

    /* ── 8. GROOVES (Target: 28-35+) ────────────────────────────────────────── */
    grooves: [
      /* Classic Sampler & Drum Machine Swing */
      { name: 'MPC 16-Swing 66%', cat: 'Swing', type: 'Groove', sub: '16th · 66%', foss: true },
      { name: 'MPC 8-Swing 56%', cat: 'Swing', type: 'Groove', sub: '8th · 56%', foss: true },
      { name: 'SP-1200 Crunch 57%', cat: 'Swing', type: 'Groove', sub: '12-Bit Swing · 57%', foss: true },
      { name: 'Akai MPC3000 60%', cat: 'Swing', type: 'Groove', sub: 'Classic 16th · 60%', foss: true },
      { name: 'Roger Linn Shuffle', cat: 'Swing', type: 'Groove', sub: 'Classic 59%', foss: true },
      { name: 'Roland TR-909 Swing', cat: 'Swing', type: 'Groove', sub: 'Hardware 16th', foss: true },
      { name: 'Logic 16C Swing', cat: 'Swing', type: 'Groove', sub: '16th · Light', foss: true },
      { name: 'Logic 16E Swing', cat: 'Swing', type: 'Groove', sub: '16th · Deep', foss: true },

      /* Hip-Hop, Trap & Bass */
      { name: 'Neo-Soul Unquantized', cat: 'Hip-Hop & Trap', type: 'Groove', sub: 'Drunk Pocket', foss: true },
      { name: 'Boom-Bap Dusty 92', cat: 'Hip-Hop & Trap', type: 'Groove', sub: 'Late Snare · 58%', foss: true },
      { name: 'Trap Triplet Bounce', cat: 'Hip-Hop & Trap', type: 'Groove', sub: '16th / Triplet', foss: true },
      { name: 'Half-Time Drag', cat: 'Hip-Hop & Trap', type: 'Groove', sub: 'Heavy Backbeat', foss: true },
      { name: 'Drill Staggered Hat', cat: 'Hip-Hop & Trap', type: 'Groove', sub: '3-3-2 Accent', foss: true },

      /* Club, House, Techno & DnB */
      { name: 'House Jacking Swing', cat: 'Club & Electronic', type: 'Groove', sub: 'Chicago 57%', foss: true },
      { name: 'Deep House Loose 16th', cat: 'Club & Electronic', type: 'Groove', sub: 'Warm 55%', foss: true },
      { name: 'UK Garage 2-Step', cat: 'Club & Electronic', type: 'Groove', sub: 'Skippy 63%', foss: true },
      { name: 'Berlin Techno Micro-Push', cat: 'Club & Electronic', type: 'Groove', sub: 'Tight Forward', foss: true },
      { name: 'Trance 16th Lock', cat: 'Club & Electronic', type: 'Groove', sub: 'Tight 16th', foss: true },
      { name: 'DnB Liquid Roll', cat: 'Club & Electronic', type: 'Groove', sub: '174 BPM Roll', foss: true },
      { name: 'Jungle Chopped', cat: 'Club & Electronic', type: 'Groove', sub: 'Breakbeat Slice', foss: true },

      /* Live, Jazz & World */
      { name: 'Funk 16th Pocket', cat: 'Funk & Jazz', type: 'Groove', sub: 'Tight Syncopated', foss: true },
      { name: 'Jazz Ride Swing', cat: 'Funk & Jazz', type: 'Groove', sub: 'Triplet Feel', foss: true },
      { name: 'Bossa Nova Clave', cat: 'World & Latin', type: 'Groove', sub: '2-Bar Clave', foss: true },
      { name: 'Afrobeat Polyrhythm', cat: 'World & Latin', type: 'Groove', sub: '12/8 Cross-Pulse', foss: true },
      { name: 'Reggae One-Drop', cat: 'World & Latin', type: 'Groove', sub: 'Beat 3 Accent', foss: true },
      { name: 'Latin Tumbao', cat: 'World & Latin', type: 'Groove', sub: 'Syncopated Bass', foss: true },
      { name: 'Human Loose', cat: 'Human', type: 'Groove', sub: '±14 ms Drift', foss: true },
      { name: 'Human Tight', cat: 'Human', type: 'Groove', sub: '±5 ms Drift', foss: true },
    ],

    /* ── 9. CLIPS (Target: 32-40+) ──────────────────────────────────────────── */
    clips: [
      /* MIDI Chord Progressions */
      { name: 'House Piano Chords · Fm7', cat: 'MIDI Progressions', type: 'MIDI Clip', sub: 'MIDI · 4 bars', foss: true },
      { name: 'Trance Uplifting Chords · Am', cat: 'MIDI Progressions', type: 'MIDI Clip', sub: 'MIDI · 8 bars', foss: true },
      { name: 'Lo-Fi Dusty Chords · Dm9', cat: 'MIDI Progressions', type: 'MIDI Clip', sub: 'MIDI · 4 bars', foss: true },
      { name: 'Jazz Turnaround · ii-V-I', cat: 'MIDI Progressions', type: 'MIDI Clip', sub: 'MIDI · 4 bars', foss: true },
      { name: 'Pop Anthem Chords · C', cat: 'MIDI Progressions', type: 'MIDI Clip', sub: 'MIDI · 4 bars', foss: true },
      { name: 'Trap Dark Minor · Cm', cat: 'MIDI Progressions', type: 'MIDI Clip', sub: 'MIDI · 4 bars', foss: true },
      { name: 'Techno Hypnotic Stab · Gm', cat: 'MIDI Progressions', type: 'MIDI Clip', sub: 'MIDI · 2 bars', foss: true },
      { name: 'Ambient Lush Fifths · Em', cat: 'MIDI Progressions', type: 'MIDI Clip', sub: 'MIDI · 8 bars', foss: true },
      { name: 'Cinematic Epic Strings · Dm', cat: 'MIDI Progressions', type: 'MIDI Clip', sub: 'MIDI · 8 bars', foss: true },

      /* MIDI Basslines */
      { name: 'Acid 303 Squelch · Am', cat: 'MIDI Basslines', type: 'MIDI Clip', sub: 'MIDI · 2 bars', foss: true },
      { name: 'Reese Glide Bass · Fm', cat: 'MIDI Basslines', type: 'MIDI Clip', sub: 'MIDI · 4 bars', foss: true },
      { name: 'Rolling Trance 16th · Am', cat: 'MIDI Basslines', type: 'MIDI Clip', sub: 'MIDI · 2 bars', foss: true },
      { name: 'Funk Slap Bassline · Em', cat: 'MIDI Basslines', type: 'MIDI Clip', sub: 'MIDI · 4 bars', foss: true },
      { name: '808 Glide Pattern · Cm', cat: 'MIDI Basslines', type: 'MIDI Clip', sub: 'MIDI · 4 bars', foss: true },
      { name: 'Deep House Organ Bass · Gm', cat: 'MIDI Basslines', type: 'MIDI Clip', sub: 'MIDI · 2 bars', foss: true },

      /* MIDI Drum Patterns */
      { name: 'Trap Triplet Hats · 140 BPM', cat: 'MIDI Patterns', type: 'MIDI Clip', sub: 'MIDI · 2 bars', foss: true },
      { name: 'DnB Amen Roller · 174 BPM', cat: 'MIDI Patterns', type: 'MIDI Clip', sub: 'MIDI · 4 bars', foss: true },
      { name: 'Breakbeat Funk · 124 BPM', cat: 'MIDI Patterns', type: 'MIDI Clip', sub: 'MIDI · 2 bars', foss: true },
      { name: 'UK Garage 2-Step · 132 BPM', cat: 'MIDI Patterns', type: 'MIDI Clip', sub: 'MIDI · 2 bars', foss: true },
      { name: 'Afrobeat Groove · 108 BPM', cat: 'MIDI Patterns', type: 'MIDI Clip', sub: 'MIDI · 4 bars', foss: true },
      { name: 'Reggaeton Dembow · 96 BPM', cat: 'MIDI Patterns', type: 'MIDI Clip', sub: 'MIDI · 2 bars', foss: true },
      { name: 'Techno Rumble · 134 BPM', cat: 'MIDI Patterns', type: 'MIDI Clip', sub: 'MIDI · 2 bars', foss: true },
      { name: 'Trance Drive · 138 BPM', cat: 'MIDI Patterns', type: 'MIDI Clip', sub: 'MIDI · 2 bars', foss: true },

      /* Audio Transitions */
      { name: 'White Noise Riser · 4 Bars', cat: 'Transitions', type: 'Audio Clip', sub: 'Audio · 4 bars', foss: true },
      { name: 'Pitch Uplifter · 2 Bars', cat: 'Transitions', type: 'Audio Clip', sub: 'Audio · 2 bars', foss: true },
      { name: 'Sub Impact Drop · 2 Bars', cat: 'Transitions', type: 'Audio Clip', sub: 'Audio · 2 bars', foss: true },
      { name: 'Downlifter Wash · 2 Bars', cat: 'Transitions', type: 'Audio Clip', sub: 'Audio · 2 bars', foss: true },
      { name: 'Tape Stop · 1 Bar', cat: 'Transitions', type: 'Audio Clip', sub: 'Audio · 1 bar', foss: true },
      { name: 'Reverse Crash · 1 Bar', cat: 'Transitions', type: 'Audio Clip', sub: 'Audio · 1 bar', foss: true },
      { name: 'Snare Build Roll · 1 Bar', cat: 'Transitions', type: 'Audio Clip', sub: 'Audio · 1 bar', foss: true },
      { name: 'Tom Cascade Fill · 1 Bar', cat: 'Transitions', type: 'Audio Clip', sub: 'Audio · 1 bar', foss: true },

      /* Clip Packs from hypnomix/store/catalogue.json */
    ],

    /* ── 10. SAMPLES (Target: 45-60+) ───────────────────────────────────────── */
    samples: [
      /* 7 FOSS & Free Sample / Loop Packs from hypnomix/store/catalogue.json */
      { name: 'Versilian Community Sample Library (VCSL)', cat: 'FOSS Sample Packs', type: 'Sample Pack', sub: 'FOSS · CC0 · WAV/SFZ', vendor: 'Versilian Studios', license: 'CC0-1.0', storeId: 'vcsl', foss: true },

      /* Kicks */
      { name: 'kick_909_punch.wav', cat: 'Kicks', type: 'One-Shot', sub: 'Kick · 909', foss: true },
      { name: 'kick_trance_click.wav', cat: 'Kicks', type: 'One-Shot', sub: 'Kick · Trance', foss: true },
      { name: 'kick_techno_rumble.wav', cat: 'Kicks', type: 'One-Shot', sub: 'Kick · Techno', foss: true },
      { name: 'kick_lofi_thump.wav', cat: 'Kicks', type: 'One-Shot', sub: 'Kick · Lo-Fi', foss: true },
      { name: 'kick_dnb_tight.wav', cat: 'Kicks', type: 'One-Shot', sub: 'Kick · DnB', foss: true },

      /* Snares & Claps */
      { name: 'snare_909_snap.wav', cat: 'Snares & Claps', type: 'One-Shot', sub: 'Snare · 909', foss: true },
      { name: 'snare_boom_crack.wav', cat: 'Snares & Claps', type: 'One-Shot', sub: 'Snare · Boom-Bap', foss: true },
      { name: 'snare_dnb_rim.wav', cat: 'Snares & Claps', type: 'One-Shot', sub: 'Snare · DnB', foss: true },
      { name: 'snare_lofi_vinyl.wav', cat: 'Snares & Claps', type: 'One-Shot', sub: 'Snare · Lo-Fi', foss: true },
      { name: 'clap_808_dry.wav', cat: 'Snares & Claps', type: 'One-Shot', sub: 'Clap · 808', foss: true },
      { name: 'clap_layered_club.wav', cat: 'Snares & Claps', type: 'One-Shot', sub: 'Clap · House', foss: true },

      /* Hats & Cymbals */
      { name: 'hat_909_open.wav', cat: 'Hats & Cymbals', type: 'One-Shot', sub: 'Hi-Hat · Open', foss: true },
      { name: 'hat_808_crispy.wav', cat: 'Hats & Cymbals', type: 'One-Shot', sub: 'Hi-Hat · 808', foss: true },
      { name: 'hat_trap_tick.wav', cat: 'Hats & Cymbals', type: 'One-Shot', sub: 'Hi-Hat · Trap', foss: true },
      { name: 'ride_jazz_ping.wav', cat: 'Hats & Cymbals', type: 'One-Shot', sub: 'Ride · Acoustic', foss: true },
      { name: 'crash_bright_wash.wav', cat: 'Hats & Cymbals', type: 'One-Shot', sub: 'Crash · Cymbal', foss: true },

      /* 808s & Subs */
      { name: '808_long_C.wav', cat: '808s & Subs', type: 'One-Shot', sub: '808 · Key C', foss: true },
      { name: '808_distorted_F.wav', cat: '808s & Subs', type: 'One-Shot', sub: '808 · Driven', foss: true },
      { name: '808_glide_G.wav', cat: '808s & Subs', type: 'One-Shot', sub: '808 · Slide', foss: true },
      { name: 'sub_sine_A1.wav', cat: '808s & Subs', type: 'One-Shot', sub: 'Sub · Clean Sine', foss: true },
      { name: 'sub_reese_Fm.wav', cat: '808s & Subs', type: 'One-Shot', sub: 'Sub · Reese', foss: true },

      /* Percussion & Shakers */
      { name: 'rimshot_wood_dry.wav', cat: 'Percussion', type: 'One-Shot', sub: 'Perc · Rim', foss: true },
      { name: 'conga_high_slap.wav', cat: 'Percussion', type: 'One-Shot', sub: 'Perc · Conga', foss: true },
      { name: 'bongo_low_hit.wav', cat: 'Percussion', type: 'One-Shot', sub: 'Perc · Bongo', foss: true },
      { name: 'cowbell_808_classic.wav', cat: 'Percussion', type: 'One-Shot', sub: 'Perc · 808', foss: true },
      { name: 'tambourine_live_hit.wav', cat: 'Percussion', type: 'One-Shot', sub: 'Perc · Tamb', foss: true },
      { name: 'clave_afro_01.wav', cat: 'Percussion', type: 'One-Shot', sub: 'Perc · Clave', foss: true },

      /* Vocals & Chops */
      { name: 'vox_chop_ethereal_Am.wav', cat: 'Vocals & Chops', type: 'One-Shot', sub: 'Vocal · Am', foss: true },
      { name: 'vox_breath_riser.wav', cat: 'Vocals & Chops', type: 'FX', sub: 'Vocal · Swell', foss: true },
      { name: 'vox_ah_pad_C.wav', cat: 'Vocals & Chops', type: 'One-Shot', sub: 'Vocal · Choir', foss: true },
      { name: 'vox_hey_chant.wav', cat: 'Vocals & Chops', type: 'One-Shot', sub: 'Vocal · Chant', foss: true },

      /* Synths & Stabs */
      { name: 'stab_house_minor_Am.wav', cat: 'Synths & Stabs', type: 'One-Shot', sub: 'Stab · House', foss: true },
      { name: 'stab_rave_chord_Fm.wav', cat: 'Synths & Stabs', type: 'One-Shot', sub: 'Stab · Rave', foss: true },
      { name: 'pluck_trance_note_A.wav', cat: 'Synths & Stabs', type: 'One-Shot', sub: 'Pluck · Trance', foss: true },
      { name: 'acid_303_accent_A.wav', cat: 'Synths & Stabs', type: 'One-Shot', sub: 'Acid · 303', foss: true },

      /* Guitars & Keys One-Shots */
      { name: 'keys_felt_chord_Am9.wav', cat: 'Guitars & Keys', type: 'One-Shot', sub: 'Keys · Felt', foss: true },
      { name: 'keys_epiano_tine_C.wav', cat: 'Guitars & Keys', type: 'One-Shot', sub: 'Keys · E-Piano', foss: true },
      { name: 'guitar_clean_harm_E.wav', cat: 'Guitars & Keys', type: 'One-Shot', sub: 'Guitar · Harmonic', foss: true },
      { name: 'guitar_funk_mute_01.wav', cat: 'Guitars & Keys', type: 'One-Shot', sub: 'Guitar · Funk', foss: true },

      /* FX, Foley & Ambience */
      { name: 'impact_cinematic_sub.wav', cat: 'FX & Textures', type: 'FX', sub: 'FX · Impact', foss: true },
      { name: 'downlifter_noise_2bar.wav', cat: 'FX & Textures', type: 'FX', sub: 'FX · 2 bars', foss: true },
      { name: 'foley_rain_window.wav', cat: 'FX & Textures', type: 'Texture', sub: 'Foley · Rain', foss: true },
      { name: 'foley_tape_hiss.wav', cat: 'FX & Textures', type: 'Texture', sub: 'Foley · Tape', foss: true },
      { name: 'reverse_cymbal_1bar.wav', cat: 'FX & Textures', type: 'FX', sub: 'FX · Reverse', foss: true },

      /* Drum Breaks & Loops */
      { name: 'break_funk_124bpm.wav', cat: 'Drum Breaks & Loops', type: 'Loop', sub: 'Loop · 124 BPM', foss: true },
      { name: 'break_jungle_174bpm.wav', cat: 'Drum Breaks & Loops', type: 'Loop', sub: 'Loop · 174 BPM', foss: true },
      { name: 'loop_boombap_92bpm.wav', cat: 'Drum Breaks & Loops', type: 'Loop', sub: 'Loop · 92 BPM', foss: true },
      { name: 'loop_house_top_126bpm.wav', cat: 'Drum Breaks & Loops', type: 'Loop', sub: 'Loop · 126 BPM', foss: true },
      { name: 'loop_afro_perc_110bpm.wav', cat: 'Drum Breaks & Loops', type: 'Loop', sub: 'Loop · 110 BPM', foss: true },
    ],
  };

  function applyFossCatalog() {
    const B = HX.BROWSER;
    if (!B || !B.items) return;

    Object.keys(ADDITIONS).forEach((catId) => {
      const existing = Array.isArray(B.items[catId]) ? B.items[catId] : [];
      const enrich = ENRICH_EXISTING[catId] || null;
      const out = [];
      const byKey = new Map();

      existing.forEach((raw) => {
        const obj = typeof raw === 'string'
          ? Object.assign({ name: raw }, (enrich && enrich[raw]) || { cat: catId, type: 'Built-in', sub: 'Built-in' })
          : Object.assign({}, raw);
        if (Array.isArray(obj.presetParams)) obj.presetParams = obj.presetParams.map((p) => (Array.isArray(p) ? p.slice() : p));
        const key = normKey(obj);
        if (!key || byKey.has(key)) return;
        byKey.set(key, obj);
        out.push(obj);
      });

      ADDITIONS[catId].forEach((entry) => {
        const key = normKey(entry);
        if (!key) return;
        if (byKey.has(key)) {
          /* Enrich existing mock item with FOSS/store metadata without creating a duplicate */
          const cur = byKey.get(key);
          if (entry.storeId && !cur.storeId) cur.storeId = entry.storeId;
          if (entry.license && !cur.license) cur.license = entry.license;
          if (entry.vendor && !cur.vendor) cur.vendor = entry.vendor;
          if (entry.foss !== undefined && cur.foss === undefined) cur.foss = entry.foss;
          return;
        }
        const clone = Object.assign({}, entry);
        if (Array.isArray(entry.presetParams)) clone.presetParams = entry.presetParams.map((p) => (Array.isArray(p) ? p.slice() : p));
        byKey.set(key, clone);
        out.push(clone);
      });

      B.items[catId] = out;
    });

    if (Array.isArray(B.cats)) {
      B.cats.forEach((c) => {
        if (c && Array.isArray(B.items[c.id])) c.n = B.items[c.id].length;
      });
    }
  }

  function patchLiveBrowserActivate() {
    const L = HX.liveEngine;
    if (!L || typeof L.browserActivate !== 'function' || L._fossPresetWrapped) return;
    const origActivate = L.browserActivate;
    L.browserActivate = function (cat, it) {
      if (it && typeof it === 'object' && (it.pluginName || it.uniqueId) && Array.isArray(it.presetParams) && HX.mcp && HX.mcp.connected && Array.isArray(L.plugins) && typeof L.addPlugin === 'function') {
        /* an engine build without pluginByName (or a plug-in list with empty slots) falls back to the normal load
           instead of throwing out of the Browser's double-click */
        const p = (it.pluginName && typeof L.pluginByName === 'function' && L.pluginByName(it.pluginName))
          || (it.uniqueId && L.plugins.find((x) => x && x.uniqueId === it.uniqueId))
          || (it.pluginId && L.plugins.find((x) => x && x.pluginId === it.pluginId));
        const t = HX.track && HX.S && HX.S.ui ? HX.track(HX.S.ui.trackId) : null;
        if (p && t && t.real) {
          Promise.resolve(L.addPlugin(t, p)).then(async () => {
            const dev = (t.devices || []).slice().reverse().find((d) => d && d.real && (d.name === p.name || d.uid === p.uniqueId));
            const pidx = dev ? dev.index : null;
            if (pidx == null) return;
            for (const pair of it.presetParams) {
              if (!Array.isArray(pair) || pair.length < 2 || !Number.isFinite(Number(pair[0])) || !Number.isFinite(Number(pair[1]))) continue;
              try {
                await HX.mcp.call('plugin_set_parameter_by_index_value', {
                  id: t.id, pluginIndex: pidx, parameterIndex: pair[0], value: pair[1],
                });
              } catch (_) {}
            }
            if (HX.loadDeviceParams && dev) {
              dev.loaded = false;
              try { await HX.loadDeviceParams(t, dev); } catch (_) {}
            }
          }).catch(() => {});
          return true;
        }
      }
      return origActivate.apply(this, arguments);
    };
    L._fossPresetWrapped = true;
  }

  applyFossCatalog();
  patchLiveBrowserActivate();
  if (typeof HX.on === 'function') HX.on('live', patchLiveBrowserActivate);
  if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
    document.addEventListener('DOMContentLoaded', patchLiveBrowserActivate);
  }

  HX.FOSS_CATALOG = {
    version: '2027.01.01',
    categories: Object.keys(ADDITIONS),
    apply: applyFossCatalog,
    installLiveHook: patchLiveBrowserActivate,
  };
})();
