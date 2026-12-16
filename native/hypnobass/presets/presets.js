// HypnoBass — 45 Curated Dubstep & Bass EDM Presets (3 per subgenre across all 15 subgenres)
// Every preset maps directly to HB_P_* parameter indices & WebAudio/WASM/CLAP parity.
export const SUBGENRES = [
  "OG UK Dubstep / Deep 140",
  "Classic Brostep",
  "Riddim / Trench",
  "Briddim",
  "Tearout / Heavy Dubstep",
  "Colour Bass / Melodic Riddim",
  "Future Riddim",
  "Deathstep / Minatory",
  "Melodic Dubstep / Future Bass",
  "Space Bass / Freeform",
  "Halftime / Neurohop / Glitch Hop",
  "Drumstep / Neurofunk / Jump-Up DnB",
  "Hybrid Trap / Festival Trap",
  "Midtempo / Cyberpunk",
  "Bass House / UKG / 2-Step",
  "HypnoComb 145"
];

export const WT_NAMES = [
  "Basic Sine→Saw", "Modern Talking", "Scrap Yard", "Rough Math",
  "OG Square 4", "Vowel A-E-I-O-U", "Acid 303", "Neuro Reese",
  "Supersaw Anthem", "Colour Glass FM", "Tearout Chainsaw", "Open Comb"
];

export const FILTER_NAMES = [
  "Mg Ladder LP24", "Acid / Daft LP", "Scream Feedback", "Bandpass 24",
  "Comb+ Metallic", "Comb- Open", "Formant / Vowel", "Double Notch"
];

export const WARP_NAMES = ["None", "FM (Osc 2)", "Bend ±", "Window Sync", "PWM", "Wavefold", "Mirror"];
export const DIST_NAMES = ["Soft Clip", "Hard Clip", "Brauner Tube", "Diode", "Sin-Fold", "Bitcrush"];
export const LFO_SHAPES = ["Sine", "Sharkfin", "Saw Down", "Riddim Pluck", "Stepped", "Chaos"];
export const LFO_DIVS   = ["1/1", "1/2", "1/4", "1/8", "1/8T", "1/16", "1/16T", "1/32"];

const P = (name, genreIdx, bpm, tags, overrides) => ({
  name, genreIdx, genre: SUBGENRES[genreIdx], bpm, tags,
  params: {
    wt: 1, wtPos: 0.35, oct: -1, uni: 3, detune: 0.22, warpMode: 1, warpAmt: 0.42, osc1Lvl: 0.85,
    osc2Wave: 0, osc2Ratio: 2.0, osc2Fb: 0.15, osc2Lvl: 0.0,
    subLvl: 0.72, subOct: -1, subDirect: 1, noiseLvl: 0.08,
    fltType: 0, cutoff: 650, res: 0.38, fltDrive: 0.35,
    pitchEnvAmt: 0, pitchEnvDec: 0.045,
    lfoShape: 1, lfoDiv: 3, lfoToCut: 0.55, lfoToWt: 0.45, lfoToWarp: 0.35, lfoToAmp: 0.25,
    pressToCut: 0.45, pressToWarp: 0.50, slideToWt: 0.65, slideToCut: 0.40,
    distMode: 2, distDrive: 0.48, dispFreq: 380, dispAmt: 0.35,
    ottDepth: 0.55, colourWet: 0.0, colourRoot: 5, colourChord: 0, dimMix: 0.22,
    ...overrides
  }
});

export const PRESETS = [
  // 0. OG UK Dubstep / Deep 140
  P("Mala Pure Sub Wobble", 0, 140, ["Deep", "Sub", "MPE"], { wt: 0, wtPos: 0.08, uni: 1, detune: 0.0, warpAmt: 0.10, fltType: 0, cutoff: 185, res: 0.18, lfoShape: 0, lfoDiv: 2, lfoToCut: 0.35, distMode: 0, distDrive: 0.18, ottDepth: 0.15, dimMix: 0.0 }),
  P("Dungeon Reese Cavern", 0, 140, ["Reese", "Dark", "Notch"], { wt: 7, wtPos: 0.48, uni: 5, detune: 0.32, warpMode: 3, warpAmt: 0.22, fltType: 7, cutoff: 460, res: 0.55, lfoShape: 0, lfoDiv: 1, distMode: 2, distDrive: 0.38, ottDepth: 0.30, dimMix: 0.35 }),
  P("Dub Siren Tape Chord", 0, 140, ["Dub", "FX", "5D"], { wt: 4, wtPos: 0.30, oct: 0, uni: 3, fltType: 3, cutoff: 1150, res: 0.62, subLvl: 0.0, lfoShape: 0, lfoDiv: 3, distDrive: 0.25, ottDepth: 0.20, dimMix: 0.45 }),
  // 1. Classic Brostep
  P("Modern Talking Yoi Growl", 1, 140, ["Massive", "Vocal", "FM"], { wt: 1, wtPos: 0.42, osc2Ratio: 4.0, warpMode: 1, warpAmt: 0.55, fltType: 6, cutoff: 620, res: 0.55, lfoShape: 1, lfoDiv: 3, lfoToCut: 0.68, distMode: 2, distDrive: 0.58, ottDepth: 0.68 }),
  P("Flux Buzzsaw Anthem", 1, 145, ["Lead", "Saw", "Bitcrush"], { wt: 8, wtPos: 0.60, oct: 0, uni: 7, detune: 0.26, warpMode: 4, warpAmt: 0.32, fltType: 0, cutoff: 1900, res: 0.25, lfoShape: 2, lfoDiv: 3, distMode: 5, distDrive: 0.45, ottDepth: 0.55, dimMix: 0.42 }),
  P("Robotic Call-Response Fill", 1, 140, ["Step", "Formant", "MPE"], { wt: 2, wtPos: 0.50, osc2Ratio: 6.0, warpAmt: 0.52, fltType: 3, cutoff: 920, res: 0.64, lfoShape: 4, lfoDiv: 5, distMode: 1, distDrive: 0.55, ottDepth: 0.72 }),
  // 2. Riddim / Trench
  P("OG Square 4 (Malstrom)", 2, 140, ["Riddim", "Comb", "Classic"], { wt: 4, wtPos: 0.25, uni: 1, detune: 0.0, warpMode: 2, warpAmt: 0.38, fltType: 5, cutoff: 260, res: 0.80, lfoShape: 3, lfoDiv: 2, lfoToAmp: 0.65, distMode: 3, distDrive: 0.52, ottDepth: 0.68, dimMix: 0.12 }),
  P("Infekt Trench Bounce", 2, 142, ["Trench", "Bounce", "MPE"], { wt: 11, wtPos: 0.45, osc2Ratio: 2.0, warpAmt: 0.44, fltType: 5, cutoff: 340, res: 0.84, lfoShape: 3, lfoDiv: 2, lfoToAmp: 0.70, distMode: 2, distDrive: 0.48, ottDepth: 0.72 }),
  P("Subfiltronik Yoink Stomp", 2, 140, ["Yoink", "Metallic"], { wt: 4, wtPos: 0.70, warpMode: 4, warpAmt: 0.50, fltType: 4, cutoff: 410, res: 0.76, lfoShape: 3, lfoDiv: 2, lfoToAmp: 0.60, distMode: 1, distDrive: 0.60, ottDepth: 0.62 }),
  // 3. Briddim
  P("Wooli Festival Sustain Wall", 3, 150, ["Sustain", "Heavy", "FM"], { wt: 7, wtPos: 0.72, osc2Ratio: 4.0, warpAmt: 0.62, fltType: 2, cutoff: 1350, res: 0.42, lfoShape: 0, lfoDiv: 1, lfoToAmp: 0.0, distMode: 3, distDrive: 0.68, ottDepth: 0.78, dimMix: 0.38 }),
  P("Kompany Briddim Chop", 3, 148, ["Chop", "Disperser"], { wt: 4, wtPos: 0.52, osc2Ratio: 2.0, warpAmt: 0.42, fltType: 4, cutoff: 310, res: 0.68, lfoShape: 3, lfoDiv: 2, lfoToAmp: 0.55, dispFreq: 350, dispAmt: 0.65, distMode: 3, distDrive: 0.62, ottDepth: 0.74 }),
  P("Sullivan Metal Screech", 3, 150, ["Screech", "Guitar"], { wt: 10, wtPos: 0.40, oct: 0, uni: 5, detune: 0.14, fltType: 3, cutoff: 1700, res: 0.48, lfoShape: 0, lfoDiv: 5, lfoToCut: 0.25, distMode: 1, distDrive: 0.78, ottDepth: 0.58 }),
  // 4. Tearout / Heavy Dubstep
  P("Marauda Machine-Gun Bass", 4, 150, ["Gun", "Tearout", "PitchEnv"], { wt: 10, wtPos: 0.68, osc2Ratio: 4.0, warpAmt: 0.65, noiseLvl: 0.24, fltType: 2, cutoff: 1150, res: 0.52, pitchEnvAmt: 24, pitchEnvDec: 0.042, lfoShape: 3, lfoDiv: 5, lfoToAmp: 0.75, dispFreq: 520, dispAmt: 0.72, distMode: 4, distDrive: 0.78, ottDepth: 0.88 }),
  P("Voyd Chainsaw Sustain", 4, 150, ["Chainsaw", "Evil"], { wt: 10, wtPos: 0.88, uni: 5, detune: 0.10, osc2Ratio: 2.0, warpAmt: 0.52, fltType: 5, cutoff: 210, res: 0.78, lfoShape: 5, lfoDiv: 1, distMode: 3, distDrive: 0.84, ottDepth: 0.84 }),
  P("Industrial Metal Clang", 4, 152, ["Clang", "Inharmonic"], { wt: 2, wtPos: 0.82, osc2Ratio: 3.82, osc2Fb: 0.55, warpAmt: 0.72, fltType: 3, cutoff: 1550, res: 0.72, pitchEnvAmt: 14, pitchEnvDec: 0.06, lfoShape: 2, lfoDiv: 3, distMode: 4, distDrive: 0.75, ottDepth: 0.90 }),
  // 5. Colour Bass / Melodic Riddim
  P("Chime Chord-Resonator Growl", 5, 148, ["Colour", "Chord", "MPE"], { wt: 1, wtPos: 0.55, osc2Ratio: 4.0, warpAmt: 0.48, noiseLvl: 0.18, fltType: 6, cutoff: 1050, res: 0.45, lfoShape: 3, lfoDiv: 2, lfoToAmp: 0.45, distDrive: 0.48, ottDepth: 0.68, colourWet: 0.68, colourRoot: 5, colourChord: 0, dimMix: 0.42 }),
  P("Ace Aura Crystalline Pluck", 5, 145, ["Glass", "Bell", "Colour"], { wt: 9, wtPos: 0.52, oct: 0, osc2Ratio: 6.0, warpAmt: 0.52, fltType: 4, cutoff: 640, res: 0.76, lfoShape: 3, lfoDiv: 3, lfoToAmp: 0.65, dispFreq: 850, dispAmt: 0.55, ottDepth: 0.58, colourWet: 0.62, colourRoot: 0, colourChord: 1, dimMix: 0.50 }),
  P("Hyper-Melodic Colour Lead", 5, 150, ["Lead", "Supersaw", "Chord"], { wt: 8, wtPos: 0.40, oct: 0, uni: 7, detune: 0.24, fltType: 0, cutoff: 3400, res: 0.22, subLvl: 0.0, lfoToAmp: 0.0, ottDepth: 0.45, colourWet: 0.35, dimMix: 0.55 }),
  // 6. Future Riddim
  P("Leotrix Liquid Spectral Laser", 6, 148, ["Laser", "Disperser", "Future"], { wt: 9, wtPos: 0.70, osc2Ratio: 6.0, warpMode: 3, warpAmt: 0.55, fltType: 4, cutoff: 450, res: 0.82, pitchEnvAmt: 24, pitchEnvDec: 0.028, lfoShape: 3, lfoDiv: 4, dispFreq: 420, dispAmt: 0.92, ottDepth: 0.78, colourWet: 0.48 }),
  P("Syzy Rubber Pitch-Drop", 6, 150, ["Rubber", "Bounce"], { wt: 4, wtPos: 0.40, osc2Ratio: 1.414, warpAmt: 0.55, fltType: 3, cutoff: 750, res: 0.76, pitchEnvAmt: 16, pitchEnvDec: 0.08, lfoShape: 2, lfoDiv: 3, distMode: 1, distDrive: 0.52, ottDepth: 0.72 }),
  P("Glitch Chord Micro-Stab", 6, 146, ["Glitch", "Stab"], { wt: 8, wtPos: 0.55, oct: 0, uni: 5, detune: 0.18, fltType: 0, cutoff: 2600, res: 0.32, lfoShape: 4, lfoDiv: 5, lfoToAmp: 0.55, colourWet: 0.40, ottDepth: 0.52 }),
  // 7. Deathstep / Minatory
  P("Minatory Noise Terror Screech", 7, 145, ["Noise", "Bitcrush", "Horror"], { wt: 10, wtPos: 0.90, uni: 5, detune: 0.36, osc2Ratio: 2.0, warpAmt: 0.74, noiseLvl: 0.42, fltType: 3, cutoff: 1350, res: 0.68, lfoShape: 5, lfoDiv: 2, distMode: 5, distDrive: 0.85, ottDepth: 0.92 }),
  P("Hydraulic Grinder Growl", 7, 142, ["Heavy", "Dark"], { wt: 2, wtPos: 0.65, oct: -2, osc2Ratio: 3.0, warpAmt: 0.68, fltType: 5, cutoff: 185, res: 0.74, lfoShape: 1, lfoDiv: 4, distMode: 2, distDrive: 0.82, ottDepth: 0.86 }),
  P("Cathedral Horror Drone", 7, 140, ["Drone", "Pad", "5D"], { wt: 5, wtPos: 0.25, oct: 0, uni: 7, detune: 0.38, fltType: 0, cutoff: 880, res: 0.24, lfoToAmp: 0.0, distMode: 0, distDrive: 0.32, dimMix: 0.75 }),
  // 8. Melodic Dubstep / Future Bass
  P("Seven Lions Stadium Supersaw", 8, 142, ["Supersaw", "Anthem", "Wide"], { wt: 8, wtPos: 0.50, oct: 0, uni: 7, detune: 0.34, warpMode: 3, warpAmt: 0.10, fltType: 0, cutoff: 6800, res: 0.12, subLvl: 0.0, lfoShape: 0, lfoDiv: 2, lfoToCut: 0.18, lfoToAmp: 0.0, distDrive: 0.18, ottDepth: 0.48, dimMix: 0.68 }),
  P("Illenium Future Bass Wub Chord", 8, 150, ["Flutter", "FutureBass"], { wt: 8, wtPos: 0.35, oct: 0, uni: 7, detune: 0.28, fltType: 0, cutoff: 1400, res: 0.20, subLvl: 0.0, lfoShape: 1, lfoDiv: 4, lfoToCut: 0.72, lfoToAmp: 0.58, ottDepth: 0.45, dimMix: 0.58 }),
  P("Warm Melodic Reese Support", 8, 144, ["Reese", "Warm"], { wt: 7, wtPos: 0.30, uni: 5, detune: 0.22, fltType: 0, cutoff: 680, res: 0.18, lfoToCut: 0.15, lfoToAmp: 0.0, distMode: 0, distDrive: 0.36, ottDepth: 0.38, dimMix: 0.35 }),
  // 9. Space Bass / Freeform / Wakaan
  P("Wakaan Alien FM Squelch", 9, 140, ["Alien", "Triplet", "MPE"], { wt: 3, wtPos: 0.60, osc2Ratio: 3.0, warpAmt: 0.58, fltType: 1, cutoff: 420, res: 0.74, lfoShape: 1, lfoDiv: 4, lfoToCut: 0.70, distMode: 2, distDrive: 0.42, dispFreq: 480, dispAmt: 0.52, ottDepth: 0.50, dimMix: 0.45 }),
  P("G Jones Acid 303 Sub", 9, 140, ["Acid", "303", "Step"], { wt: 6, wtPos: 0.35, uni: 1, detune: 0.0, warpMode: 2, warpAmt: 0.30, fltType: 1, cutoff: 320, res: 0.80, lfoShape: 4, lfoDiv: 5, lfoToCut: 0.65, distMode: 3, distDrive: 0.58, ottDepth: 0.42 }),
  P("Organic Psychedelic Growl", 9, 138, ["Wonky", "Formant", "5D"], { wt: 5, wtPos: 0.50, uni: 3, detune: 0.18, fltType: 6, cutoff: 580, res: 0.58, lfoShape: 5, lfoDiv: 4, distMode: 0, distDrive: 0.35, dimMix: 0.55 }),
  // 10. Halftime / Neurohop / Glitch Hop
  P("Noisia Morphing Neuro Reese", 10, 172, ["Neuro", "DoubleNotch", "MPE"], { wt: 7, wtPos: 0.62, uni: 5, detune: 0.28, osc2Ratio: 1.0, warpAmt: 0.35, fltType: 7, cutoff: 480, res: 0.70, lfoShape: 1, lfoDiv: 1, lfoToCut: 0.72, distMode: 4, distDrive: 0.55, ottDepth: 0.62, dimMix: 0.38 }),
  P("Tipper Wet Scratch Squelch", 10, 102, ["Glitch", "Disperser", "5D"], { wt: 5, wtPos: 0.65, osc2Ratio: 6.0, warpAmt: 0.50, fltType: 3, cutoff: 780, res: 0.74, lfoShape: 5, lfoDiv: 5, dispFreq: 620, dispAmt: 0.70, distMode: 2, distDrive: 0.45, ottDepth: 0.55 }),
  P("Ivy Lab Minimal 808 Stomp", 10, 172, ["808", "Minimal", "Sub"], { wt: 0, wtPos: 0.18, uni: 1, fltType: 0, cutoff: 280, res: 0.22, pitchEnvAmt: 12, pitchEnvDec: 0.075, lfoToCut: 0.12, lfoToAmp: 0.0, distMode: 0, distDrive: 0.42, ottDepth: 0.20, dimMix: 0.0 }),
  // 11. Drumstep & Neurofunk / Jump-Up DnB
  P("Hedex Belgian Frog Bass", 11, 174, ["JumpUp", "Frog", "BP"], { wt: 1, wtPos: 0.58, uni: 1, osc2Ratio: 2.0, warpAmt: 0.58, fltType: 3, cutoff: 640, res: 0.82, lfoShape: 2, lfoDiv: 3, lfoToCut: 0.72, distMode: 3, distDrive: 0.65, ottDepth: 0.76 }),
  P("Sub Focus Dancefloor Reese", 11, 174, ["DnB", "Anthem", "Reese"], { wt: 8, wtPos: 0.45, uni: 7, detune: 0.30, fltType: 0, cutoff: 1250, res: 0.24, lfoShape: 0, lfoDiv: 2, lfoToCut: 0.28, distMode: 0, distDrive: 0.42, ottDepth: 0.45, dimMix: 0.48 }),
  P("Neurofunk Tech-Stomp", 11, 174, ["Tech", "Notch"], { wt: 2, wtPos: 0.50, uni: 3, detune: 0.20, osc2Ratio: 4.0, warpAmt: 0.48, fltType: 7, cutoff: 540, res: 0.62, lfoShape: 4, lfoDiv: 3, distMode: 3, distDrive: 0.62, ottDepth: 0.70 }),
  // 12. Hybrid Trap / Festival Trap
  P("ISOxo Festival Trap Screech", 12, 150, ["Screech", "Trap", "Wide"], { wt: 8, wtPos: 0.72, oct: 1, uni: 7, detune: 0.36, osc2Ratio: 2.0, warpAmt: 0.35, fltType: 3, cutoff: 2200, res: 0.50, subLvl: 0.0, lfoToAmp: 0.0, distMode: 3, distDrive: 0.68, ottDepth: 0.72, dimMix: 0.55 }),
  P("Overdriven Festival 808 Glide", 12, 148, ["808", "Glide", "Sub"], { wt: 0, wtPos: 0.22, uni: 1, fltType: 0, cutoff: 420, res: 0.15, pitchEnvAmt: 18, pitchEnvDec: 0.045, lfoToCut: 0.0, lfoToAmp: 0.0, distMode: 2, distDrive: 0.60, ottDepth: 0.25, dimMix: 0.0 }),
  P("RL Grime Brass Horn Stab", 12, 145, ["Brass", "Stab"], { wt: 8, wtPos: 0.65, oct: 0, uni: 7, detune: 0.26, fltType: 0, cutoff: 2600, res: 0.18, lfoShape: 2, lfoDiv: 2, lfoToCut: 0.55, distMode: 0, distDrive: 0.42, ottDepth: 0.52, dimMix: 0.48 }),
  // 13. Midtempo / Cyberpunk
  P("Rezz Industrial Stomp Reese", 13, 102, ["Cyberpunk", "Industrial"], { wt: 7, wtPos: 0.58, uni: 5, detune: 0.24, warpMode: 3, warpAmt: 0.22, fltType: 0, cutoff: 380, res: 0.32, lfoShape: 2, lfoDiv: 2, lfoToCut: 0.52, distMode: 1, distDrive: 0.65, ottDepth: 0.62, dimMix: 0.32 }),
  P("1788-L Glitch Laser Chop", 13, 104, ["Glitch", "Laser", "Step"], { wt: 3, wtPos: 0.75, osc2Ratio: 4.0, warpAmt: 0.60, fltType: 3, cutoff: 1250, res: 0.58, lfoShape: 4, lfoDiv: 5, lfoToAmp: 0.68, distMode: 5, distDrive: 0.62, ottDepth: 0.76 }),
  P("Gesaffelstein Dark Acid Pluck", 13, 105, ["Acid", "Dark", "Pluck"], { wt: 6, wtPos: 0.45, uni: 1, fltType: 1, cutoff: 520, res: 0.72, lfoShape: 3, lfoDiv: 5, lfoToCut: 0.55, distMode: 2, distDrive: 0.54, ottDepth: 0.45 }),
  // 14. Bass House / UKG / 2-Step
  P("Joyryde FM Womp Bass", 14, 128, ["BassHouse", "FM", "Pluck"], { wt: 0, wtPos: 0.30, osc2Ratio: 3.0, warpAmt: 0.62, fltType: 0, cutoff: 480, res: 0.38, lfoShape: 3, lfoDiv: 3, lfoToCut: 0.65, lfoToAmp: 0.40, distMode: 2, distDrive: 0.55, ottDepth: 0.65 }),
  P("UKG Organ Donk Bass", 14, 132, ["UKG", "Donk", "FM"], { wt: 9, wtPos: 0.22, osc2Ratio: 2.0, warpAmt: 0.48, fltType: 0, cutoff: 950, res: 0.25, lfoShape: 3, lfoDiv: 3, lfoToAmp: 0.55, distMode: 0, distDrive: 0.35, ottDepth: 0.48 }),
  P("2-Step Deep Sub Roller", 14, 130, ["2-Step", "Sub"], { wt: 0, wtPos: 0.14, uni: 1, fltType: 0, cutoff: 240, res: 0.22, lfoShape: 0, lfoDiv: 3, lfoToCut: 0.28, distMode: 0, distDrive: 0.24, ottDepth: 0.22, dimMix: 0.0 }),
  // 15. HypnoComb 145 (Stacked All-Pass-in-Comb + Hilbert Stretch)
  P("HypnoComb Sweep x22", 15, 145, ["HypnoComb", "Phaser", "Sweep"], { wt: 0, wtPos: 1.0, uni: 3, detune: 0.12, warpMode: 0, warpAmt: 0.0, fltType: 0, cutoff: 6800, res: 0.12, lfoShape: 1, lfoDiv: 1, lfoToCut: 0.15, distMode: 2, distDrive: 0.46, ottDepth: 0.78, hcMix: 1.0, hcStack: 1, hcStretch: 0.0, hcDelay: 4.6, hcPhase: 0.38, hcWidth: 22, hcFb: 0.78, hcRate: 0.0, hcLfoAmt: 0.78 }),
  P("HypnoComb Pluck x4", 15, 145, ["HypnoComb", "Pluck", "Stack4"], { wt: 0, wtPos: 1.0, uni: 3, detune: 0.12, warpMode: 0, warpAmt: 0.0, fltType: 0, cutoff: 7200, res: 0.12, lfoShape: 2, lfoDiv: 2, lfoToCut: 0.18, distMode: 2, distDrive: 0.48, ottDepth: 0.78, hcMix: 1.0, hcStack: 2, hcStretch: 0.0, hcDelay: 3.2, hcPhase: 0.52, hcWidth: 8, hcFb: 0.80, hcRate: 0.0, hcLfoAmt: 0.85 }),
  P("HypnoComb Stretch 105Hz", 15, 145, ["HypnoComb", "Stretch", "Metallic"], { wt: 0, wtPos: 1.0, uni: 3, detune: 0.12, warpMode: 0, warpAmt: 0.0, fltType: 0, cutoff: 8200, res: 0.12, lfoShape: 4, lfoDiv: 1, lfoToCut: 0.12, distMode: 2, distDrive: 0.52, ottDepth: 0.84, hcMix: 1.0, hcStack: 2, hcStretch: 105.4, hcDelay: 3.9, hcPhase: 0.45, hcWidth: 20, hcFb: 0.82, hcRate: 0.0, hcLfoAmt: 0.82 }),
  P("HypnoComb Swell 4.56Hz", 15, 145, ["HypnoComb", "Swell", "Rate"], { wt: 0, wtPos: 1.0, uni: 3, detune: 0.12, warpMode: 0, warpAmt: 0.0, fltType: 0, cutoff: 6500, res: 0.12, lfoShape: 1, lfoDiv: 0, lfoToCut: 0.15, distMode: 2, distDrive: 0.38, ottDepth: 0.72, hcMix: 1.0, hcStack: 1, hcStretch: 0.0, hcDelay: 5.4, hcPhase: 0.30, hcWidth: 8, hcFb: 0.76, hcRate: 4.56, hcLfoAmt: 0.70 })
];
