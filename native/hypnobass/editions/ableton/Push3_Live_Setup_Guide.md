# HypnoBass — Ableton Push 3 Live Dubstep Performance Setup

HypnoBass ships with **native 8-encoder Push 3 pre-mapping** across all three layers:
1. **CLAP Remote Controls (`CLAP_EXT_REMOTE_CONTROLS`)**: 6 curated 8-knob pages automatically exposed to CLAP hosts (`Push 3 Live`, `Mode & Wobble`, `Osc & Warp`, `Dual Filter`, `Dubstep FX`, `DJ Dubstep FX`).
2. **VST3 / AU Parameter Grouping**: Every parameter declares its section module (`Push 3 Macros`, `Dubstep Mode`, `Osc 1`, `Filter 1`, `Filter 2`, `Dubstep FX`, `DJ Dubstep FX`), and Macros 1–8 are ready for instant 1-click Configure / Instrument Rack binding in Ableton Live.
3. **Zero-Config Hardware MIDI CC Auto-Bind**: Send CC `20–27` (or Push 3 User Mode CC `71–78`, leaving CC `74` free for MPE Slide) to control all 8 Dubstep Performance Macros directly inside the DSP with 12 ms zipper-free smoothing.

## Push 3 Bank 1 — Dubstep Live Performance Strip
| Encoder | Macro | What It Does Live |
| :--- | :--- | :--- |
| **1** | **WOBBLE** (`Macro 1`) | Opens/closes Filter 1 Cutoff + Wavetable Position |
| **2** | **GROWL** (`Macro 2`) | Drives LFO wobble depth & Osc Warp intensity |
| **3** | **RATE** (`Macro 5`) | **Feel-Locked, beat-quantized wobble rate** (`1/1 → 1/2 → 1/4 → 1/8 → 1/16 → 1/32`, or locked to Triplet/Dotted — never lands on an unwanted triplet!) |
| **4** | **VOWEL** (`Macro 6`) | Sweeps Post-Distortion Filter 2 (`A-E-I-O-U` Vowel Talkbox / Peak / Comb / Notch) |
| **5** | **GRIT** (`Macro 4`) | Pushes 8x ADAA Distortion + Phase Disperser + Yoi Sample-Rate Crush |
| **6** | **METAL** (`Macro 7`) | Sweeps Bode Linear Frequency Shifter + Riddim Metal Room + HypnoComb |
| **7** | **DROP** (`Macro 8`) | Slams Phase-Coherent OTT + Multiband Distortion + Sub Warm Drive |
| **8** | **SPACE** (`Macro 3`) | Expands Mono-Safe Dimension Width + Colour Bass Chord Resonator |

## Playing With OR Without MPE
- **With Push 3 5D MPE Pads:** Leave `MPE Profile = Push 3 (5D)` and `MPE Glide Range = 48 st`. Slide up/down (Y) sweeps WT Position & Formant; Press (Z) drives FM/Warp & Cutoff; Glide (X) bends pitch while `Sub Pitch Lock` keeps your sub-bass rock-solid in tune.
- **With a Standard (Non-MPE) MIDI Track:** Toggle **MIDI Auto-Express = ON** (or engage any **Dubstep Mode**). Plain single-note MIDI clips automatically receive dynamic velocity→Press, note-hold→Slide sweeps, Mod Wheel (CC1) control, and phrase-synced wobble grooves!
