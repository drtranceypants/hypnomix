# HypnoAmp — Human-First Neural Amp & Cabinet IR DSP Core

Zero-dependency, real-time-safe C11 DSP library powering the HypnoDAW Amp & Tone Studio.

## Features
- **Exact `.nam` (Neural Amp Modeler) playback**: complete `WaveNet`, `LSTM` and `Linear` captures run through the real network, every weight included. The largest difference from the official NeuralAmpModelerCore 0.3.0 reference output is `4.3e-07` (WaveNet and LSTM). Captures up to 16,384 weights play this way; a standard WaveNet capture has 13,802.
- **Honest fallback for other `.nam` files**: `ConvNet` captures, layouts the library does not support and captures over the weight limit are not played by the network. They load as a *tone profile*: the built-in preamp, steered by the file's statistics. `hx_nam_info_t` reports which one is in use (`mode`) and why (`mode_reason`).
- **Strict file parsing**: bounds-checked JSON with a nesting limit of 32 levels and locale-independent numbers. Malformed files are refused with a plain message.
- **4x-oversampled tube preamp, power amp and master clip**: two cascaded polyphase allpass halfband stages up and down. Worst inharmonic aliasing is `-71.5 dBc` (Modern High-Gain rig, cabinet off, test tones from 1.2 to 7 kHz).
- **3-band tone stack + Presence** across 6 rigs (`Clean Twin`, `Edge-of-Breakup Tweed`, `British Crunch`, `Modern High-Gain`, `Warm Bass DI`, `Acoustic Mic`).
- **Human Touch / Sag stage**: a dual-envelope detector that cleans up on soft picking, keeps pick-attack transients and adds power-amp sag under sustained playing.
- **Stereo/mono cabinet IR convolver**: direct FIR with no added delay and the same output at every block size. Loads 16/24/32-bit PCM and 32-bit float WAV, keeps each IR's own sample rate and resamples it to the project's. IR, bypass and preset changes crossfade without clicks.

## Lifecycle and latency
| call | what it does |
|---|---|
| `hx_amp_init(amp, sample_rate)` | sets up an instance in memory you own; returns 0 on success |
| `hx_amp_destroy(amp)` | frees everything `hx_amp_init()` and the loaders made. Pair it with every `hx_amp_init()`, and call it only while audio is stopped |
| `hx_amp_create(sample_rate)` / `hx_amp_free(amp)` | the same two steps for an instance on the heap (handy for bindings) |
| `hx_amp_get_latency(amp)` | the amp's delay in samples, for the host's delay compensation |

`hx_amp_get_latency()` is 0 unless a neural capture is converted to a different project sample rate, where the delay is under 3 ms. Ask again after loading or unloading a capture, or after a sample-rate change. The bypassed signal is not delayed.

The audio-thread calls (`hx_amp_process_mono`, `hx_amp_process_stereo`, `hx_amp_reset`) never allocate, free, lock or wait. The full thread contract is at the top of [`src/hx_hypnoamp_core.h`](src/hx_hypnoamp_core.h).

## CPU
A 2048-tap stereo cabinet IR at 48 kHz took `2.18%` of one core on an Apple Silicon Mac (2.19% to 2.23% on repeat runs). The test prints the figure for your machine. Set `-DHYPNOAMP_ENFORCE_CPU=ON` to fail the tests at 3% or more.

## Build & Test

Direct C11 compile:
```sh
cc -O3 -Wall -Wextra -Werror -std=c11 -Isrc src/hx_hypnoamp_core.c tests/test_hypnoamp_dsp.c -lm -o test_hypnoamp_dsp && ./test_hypnoamp_dsp
```

Cross-platform CMake (macOS / Windows / Linux):
```sh
cmake -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release
ctest --test-dir build --output-on-failure
```

CTest runs two programs:
- `hypnoamp_dsp`: the DSP and file-parsing tests. It prints the aliasing, accuracy and CPU figures above.
- `hypnoamp_exports`: loads the finished shared library, looks up every public function by name and plays audio through it.

## Shared library
CMake builds `libhypnoamp.dylib` (macOS), `libhypnoamp.so` (Linux) or `hypnoamp.dll` (Windows). Every public function in the header carries `HX_AMP_API`, which exports it; CMake stops with an error if one is missing. When you add a function, put `HX_AMP_API` at the start of its line.

| you are | define |
|---|---|
| building the shared library | `HX_AMP_BUILD_SHARED` (CMake does this) |
| linking to the shared library on Windows | `HX_AMP_USE_SHARED` (CMake passes it on to targets that link to `hypnoamp`) |
| using the static library, compiling the source directly, or loading at run time | nothing |
