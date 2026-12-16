# HypnoJam — Magenta RealTime 3 (MRT3) Live Accompaniment for HypnoMix DAW

Native **CLAP, VST3, and AUv2 (`aufx` / `HxJm`)** plugin + local Apple Silicon **MLX/TFLite sidecar daemon (`hypnomix-mrt3d`)** that brings Google's **Magenta RealTime 3 (MRT3)** full-duplex Audio-to-Audio live accompaniment model directly into **HypnoMix DAW**, **Ableton Live**, and **REAPER**.

## Architecture

- **Thin Native Plugin (`src/hx_hypnojam_clap.c`)**:
  - Zero ML work on the DAW audio thread.
  - Lock-free POSIX shared-memory SPSC audio rings (`/hypnomix_mrt3_v1`, 48 kHz stereo) with a built-in windowed-sinc resampler (Kaiser, ~80 dB stopband) for 44.1 / 88.2 / 96 / 176.4 / 192 kHz sessions.
  - The shared-memory segment is opened only on the main thread; `process()` makes no system calls. A C1-continuous soft clipper (identity below 0.9) guards the output, and Wet/Dry/Input Gain ramp per sample with sample-accurate automation.
  - Supports **Main In** and **Sidechain In** so MRT3 hears your live instrument/mic/bus without ever hearing its own output (no feedback loops).
  - 13 automatable DAW parameters: `Role`, `Style Preset`, `Wet Mix`, `Dry Mix`, `Input Source`, `Input Gain`, `Mirror Style`, `Role Strength`, `Audio Follow`, `Style Strength`, `Creativity`, `Sync Offset ms`, `Transport Mode`.
- **Local Sidecar Daemon (`daemon/hypnomix_mrt3d.mm`)**:
  - Links `magentart::core` + `HelloA2aProcessor` (Apple MLX + TFLite MusicCoCa + SentencePiece).
  - Loads weights once from `~/Documents/Magenta/magenta-rt-v3/`.
  - Serves a local **Live Control Panel & JSON API** on `http://127.0.0.1:17393/` for arbitrary custom text prompts, role switching, conditioning sliders, and real-time `busy_ms` telemetry.

## Quick Start

1. **Start the local MRT3 daemon:**
   ```bash
   native/hypnojam/tools/hypnojam_ctl.py start --prompt "deep analog synth bass" --role 0
   ```
2. **Open the Live Control Panel (optional, for custom text prompts & telemetry):**
   ```bash
   native/hypnojam/tools/hypnojam_ctl.py ui
   # or visit http://127.0.0.1:17393/
   ```
3. **Insert `HypnoJam` in your DAW** (HypnoMix DAW, Ableton Live, or REAPER):
   - **Recommended (Aux / Accompaniment Track — zero feedback):** Put `HypnoJam` on a new stereo audio track, set `Input Source = Sidechain`, route your guitar/synth/mic/drum bus to HypnoJam's sidechain input, and leave `Dry Mix = 0`, `Wet Mix = 1`.
   - **Inline Insert (quick jam):** Put `HypnoJam` directly on your live instrument track with `Input Source = Main In`, `Dry Mix = 1`, `Wet Mix = 1`.
4. **Stop the daemon when finished:**
   ```bash
   native/hypnojam/tools/hypnojam_ctl.py stop
   ```

## Build & Verify

```bash
# 1. SHM ring-buffer unit test
clang -std=c11 -O2 -Wall -Wextra -Werror -Inative/hypnojam/src \
  native/hypnojam/tests/test_hypnojam_shm.c -o native/hypnojam/build/test_hypnojam_shm \
  && ./native/hypnojam/build/test_hypnojam_shm

# 1b. Plugin tests. These #include the plugin .c file, so they need the CLAP headers
#     (cached by the-hypnotizer-daw's CMake build, or any clap 1.2.11 checkout):
CLAP_INC=native/the-hypnotizer-daw/build/_deps/clap-src/include
for t in subnormals rt; do
  clang -std=c11 -O2 -Wall -Wextra -Werror -Inative/hypnojam/src -I"$CLAP_INC" \
    native/hypnojam/tests/test_hypnojam_$t.c -o /tmp/test_hypnojam_$t -lm && /tmp/test_hypnojam_$t
done
# test_hypnojam_rt.c: soft-clip continuity, SRC alias rejection <= -60 dB at 44.1-192 kHz,
# no shm/mmap work inside process(), 1.5 s alive timeout, sample-accurate ramps, state handoff, tail.
# Or run every plugin family at once:  python3 native/tools/plugintest.py

# 2. Build CLAP, VST3, AUv2 bundles
cmake -B native/hypnojam/build -S native/hypnojam -DCMAKE_BUILD_TYPE=Release
cmake --build native/hypnojam/build --config Release --target HypnoJam_all -j8

# 3. Build hypnomix-mrt3d (uses CMake 3.27.9 for upstream magenta-realtime FetchContent)
vendor/magenta-realtime/.venv-cmake/bin/cmake -B native/hypnojam/daemon/build -S native/hypnojam/daemon -DCMAKE_BUILD_TYPE=Release
vendor/magenta-realtime/.venv-cmake/bin/cmake --build native/hypnojam/daemon/build --target hypnomix-mrt3d -j8

# 4. Benchmark MRT3 on this Mac (e.g. 50 frames = 2.0s)
native/hypnojam/daemon/build/hypnomix-mrt3d --benchmark 50 --prompt "deep analog synth bass" --role 0
```
