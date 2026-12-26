# HypnoMix HypnoRack Suite — Wood-Rack Hardware + AI Mastering, Mixing, Vocal & Analysis Plugins

Original, clean-room, zero-GPL C99/C11 native **CLAP, VST3, and AUv2 (`aufx`)** audio effect suite for mastering, channel-strip mixing, vocal production, and tonal balance reference metering — housed in sculpted **walnut/mahogany hardware wood-rack faceplates** with backlit analog VU meters, glowing vacuum tubes, machined aluminum/gold/Bakelite knobs, **57 factory presets**, deterministic non-LLM **Live-Listen DSP modes** (Quick 3s Listen & 15s Full Track Scan), and **60fps futuristic holographic OLED displays**.

## Included Plugins (`HxMx` / HypnoMix)

| Plugin | Role | AUv2 Subtype | Bundle / CLAP ID | Core Modules & Live Listen |
| :--- | :--- | :--- | :--- | :--- |
| **HypnoMaster** | AI Mastering Console | `aufx` / `HxMs` | `org.bradfieldenterprises.hypnomaster` | 5-Band M/S Mastering EQ, Low-End Focus, Tonal Stabilizer, 4-Mode Vintage Exciter (Tube/Tape/Warm/Crisp), 4-Band Dynamics, 4-Band Stereo Imager + Mono-Maker, True-Peak Lookahead Adaptive Maximizer + **Master Listen** (17 presets) |
| **HypnoChannel** | AI Channel Strip & Mix Console | `aufx` / `HxCh` | `org.bradfieldenterprises.hypnochannel` | HPF/Gate, Spectral **Sculpt** Shaper, 4-Band Dynamic EQ, Transient Shaper (Attack/Sustain), 4-Mode Exciter, Vintage/Modern/Punch Console Compressor, Soft Clipper, **Rings** (finder and cuts for ringing tones) + **Mix Listen** (16 presets) |
| **HypnoVocal** | AI Vocal Suite | `aufx` / `HxVc` | `org.bradfieldenterprises.hypnovocal` | HPF/Breath Gate, **Auto-Level** Vocal Rider, Split-Band De-Esser, 4-Band Vocal EQ (Body/De-Mud/Presence/Silk Air), Dual Serial Optical Smooth + FET Fast Compressor, 12AX7 Tube Saturation, Dimension Doubler/Chorus, Vintage Plate Reverb & Stereo Ping-Pong Tape Delay, **Rings** + **Vocal Listen** (14 presets) |
| **HypnoBalance** | Tonal Balance & Reference Analyzer | `aufx` / `HxBl` | `org.bradfieldenterprises.hypnobalance` | Zero-coloration transparent monitoring, 32-band spectrum, 4-band Tonal Balance Target Corridors across 6 genres, ITU-R BS.1770 K-weighted LUFS, Crest, True-Peak, Phase Correlation, Mono Check, Dim (-20 dB), 4-Band Solo + **Tonal Listen** (10 presets) |

## Rings (HypnoChannel and HypnoVocal, `src/hr_rings.h`)

**Find Rings** listens to 3 seconds of the input and marks up to 8 narrow tones that stay at one frequency while the notes
change, then cuts them (3 to 12 dB, times **Ring Amount**).

- **What counts as a ring.** Evidence comes from places where the tone cannot be a note: it goes on through a note change, or the
  harmonics of several different notes all stick out at the same place, compared with their neighbours. If the notes never
  change (one held note or chord) the answer is "cannot tell" and nothing is touched. The limits are set so that a clean
  recording is left alone: the finder misses quiet rings under dense, pitched parts rather than cutting a note.
- **Sound.** Peak filters in series before the first module, gains and frequencies glide, no added latency. With no ring cut
  the block is skipped and the output is bit for bit what it was before this feature existed.
- **Listen to Ring** plays one band of the raw input, at most 12 dB up and never above -12 dBFS, ends by itself after 15 s and
  never happens in an offline render.
- **Audio thread.** The FFT and the decision are cut into small steps per sample. Nothing is allocated or locked.
- **Parameters.** One block of 27 at the end of each plug-in's list (`HR_RING_PARAM_TABLE`): Find Rings, Ring Amount, Listen to
  Ring, then frequency, cut and on/off for each of the 8 bands. Older saved states load with no rings. Find Rings and Listen to
  Ring are not automatable, and go off with the first block after a state is loaded.

Tests: `tests/test_hypnorack_rings.c` (both plug-ins) and `tests/test_hypnorack_rings_browser.py` in the repository's root (the
window). Raise the project version in `CMakeLists.txt` and `hr_clap_plugin.c` with every change users should get: the app offers
plug-in updates by that number.

## Build & Verify

```bash
# 0. All C tests (DSP, robustness, CLAP automation, plus state + stability audit for each of the
#    4 plug-ins) are built with the bundles and registered with CTest (-DHYPNORACK_BUILD_TESTS=OFF skips them)
cmake -B native/hypnorack/build -S native/hypnorack -DCMAKE_BUILD_TYPE=Release
cmake --build native/hypnorack/build -j 8 && (cd native/hypnorack/build && ctest --output-on-failure)

# 1. C99 DSP Unit Tests (strict -Wall -Wextra -Werror)
clang -std=c99 -O2 -Wall -Wextra -Werror -Inative/hypnorack/src \
  native/hypnorack/tests/test_hypnorack_dsp.c -lm \
  -o native/hypnorack/build/test_hypnorack_dsp && ./native/hypnorack/build/test_hypnorack_dsp

# 2. Build all 12 native bundles (CLAP, VST3, AUv2 .component)
cmake -B native/hypnorack/build -S native/hypnorack -DCMAKE_BUILD_TYPE=Release
cmake --build native/hypnorack/build --config Release --target HypnoRack_all -j8
```

## Offline Full-Render CLI Scanner

```bash
.venv/bin/python native/hypnorack/tools/hypnorack_scan.py path/to/mix.wav \
  --plugin hypnomaster --genre edm
```

Supported `--plugin` values: `hypnomaster`, `hypnochannel`, `hypnovocal`, `hypnobalance`.

Built artefacts land in `native/hypnorack/build/HypnoRack_artefacts/` and are installed & ad-hoc codesigned into `~/Library/Audio/Plug-Ins/{CLAP,VST3,Components}/`.
