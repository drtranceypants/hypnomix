# HypnoMix HypnoRack Suite — Wood-Rack Hardware + AI Mastering, Mixing, Vocal & Analysis Plugins

Original, clean-room, zero-GPL C99/C11 native **CLAP, VST3, and AUv2 (`aufx`)** audio effect suite for mastering, channel-strip mixing, vocal production, and tonal balance reference metering — housed in sculpted **walnut/mahogany hardware wood-rack faceplates** with backlit analog VU meters, glowing vacuum tubes, machined aluminum/gold/Bakelite knobs, **57 factory presets**, deterministic non-LLM **Live-Listen DSP modes** (Quick 3s Listen & 15s Full Track Scan), and **60fps futuristic holographic OLED displays**.

## Included Plugins (`HxMx` / HypnoMix)

| Plugin | Role | AUv2 Subtype | Bundle / CLAP ID | Core Modules & Live Listen |
| :--- | :--- | :--- | :--- | :--- |
| **HypnoMaster** | AI Mastering Console | `aufx` / `HxMs` | `org.bradfieldenterprises.hypnomaster` | 5-Band M/S Mastering EQ, Low-End Focus, Tonal Stabilizer, 4-Mode Vintage Exciter (Tube/Tape/Warm/Crisp), 4-Band Dynamics, 4-Band Stereo Imager + Mono-Maker, True-Peak Lookahead Adaptive Maximizer + **Master Listen** (17 presets) |
| **HypnoChannel** | AI Channel Strip & Mix Console | `aufx` / `HxCh` | `org.bradfieldenterprises.hypnochannel` | HPF/Gate, Spectral **Sculpt** Shaper, 4-Band Dynamic EQ, Transient Shaper (Attack/Sustain), 4-Mode Exciter, Vintage/Modern/Punch Console Compressor, Soft Clipper + **Mix Listen** (16 presets) |
| **HypnoVocal** | AI Vocal Suite | `aufx` / `HxVc` | `org.bradfieldenterprises.hypnovocal` | HPF/Breath Gate, **Auto-Level** Vocal Rider, Split-Band De-Esser, 4-Band Vocal EQ (Body/De-Mud/Presence/Silk Air), Dual Serial Optical Smooth + FET Fast Compressor, 12AX7 Tube Saturation, Dimension Doubler/Chorus, Vintage Plate Reverb & Stereo Ping-Pong Tape Delay + **Vocal Listen** (14 presets) |
| **HypnoBalance** | Tonal Balance & Reference Analyzer | `aufx` / `HxBl` | `org.bradfieldenterprises.hypnobalance` | Zero-coloration transparent monitoring, 32-band spectrum, 4-band Tonal Balance Target Corridors across 6 genres, ITU-R BS.1770 K-weighted LUFS, Crest, True-Peak, Phase Correlation, Mono Check, Dim (-20 dB), 4-Band Solo + **Tonal Listen** (10 presets) |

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
