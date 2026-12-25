# HypnoMix native plug-ins

The plug-ins HypnoMix ships with, as source (MIT, like the rest of this repository). CLAP is the main format. The CLAP SDK
and `clap-wrapper` turn the same code into VST3 and Audio Unit (AUv2, macOS) builds.

| Folder | Plug-ins | Formats |
| --- | --- | --- |
| `hypnobass/` | HypnoBass (bass synth, drums, risers) | CLAP, VST3, AUv2 |
| `hypnoboard/` | HypnoBoard (pedalboard) | CLAP, VST3, AUv2 |
| `hypnoharmony/` | HypnoHarmony (live vocal harmonizer) | CLAP, VST3, AUv2 |
| `hypnojam/` | HypnoJam (plays along using a local AI model) | CLAP, VST3, AUv2 |
| `hypnorack/` | HypnoMaster, HypnoChannel, HypnoVocal, HypnoBalance | CLAP, VST3, AUv2 |
| `the-hypnotizer-daw/` | The Hypnotizer (DJ-style effects) | CLAP, VST3, AUv2 |
| `ableton-sampler/` | HypnoSampler (64-pad MPE sampler) | CLAP, VST3, AUv2 |
| `hypnodrumgate/` | HypnoDrumGate (6-band phase-aligned drum gate) | CLAP, VST3, AUv2 |
| `hypnoshimmer/` | HypnoShimmer (octave-up spectral shimmer reverb) | CLAP, VST3, AUv2 |
| `hypnoamp/` | HypnoAmp (neural amp & cabinet IR DSP engine, .nam loader) | Shared library (bundled in app) |
| `tools/` | CMake patches and test helpers shared by the plug-ins | |

`plugins.json` lists them for the installers. `hypnojam/daemon/` is the source of the separate AI engine HypnoJam talks to;
it is not built in CI and its model files are never in this repository or in the installers (they are an optional download).

## Build

From the repository root (macOS builds universal binaries for macOS 11 or newer; Windows builds CLAP and VST3):

    tools/build_native_plugins.sh [arm64|x86_64|universal]
    powershell -ExecutionPolicy Bypass -File tools\build_native_plugins.ps1

The result is `build/native-plugins/{CLAP,VST3,Components}` plus a `manifest.json`. The installers put that folder inside the
app, and the app offers to copy the plug-ins into your own plug-in folders on first launch. CMake downloads the CLAP SDK
(`free-audio/clap` 1.2.11) and `clap-wrapper` (v0.11.0, which fetches the VST3 and AU SDKs it pins); nothing from them is
stored here. Credits and licences are in `THIRD_PARTY.md`.

One plug-in on its own: `cmake -S native/hypnobass -B build/hypnobass -DCMAKE_BUILD_TYPE=Release` then
`cmake --build build/hypnobass --target HypnoBass_all`. Each folder's README lists its tests.

## Rules for changing the code

- **The audio-quality tests are locked.** The `*_quality.c` and `*_blocks.c` tests check block-size invariance and aliasing.
  Add tests freely. Never loosen a limit or swap a test signal to make a change pass: fix the DSP.
  After a DSP edit run, from the plug-in's folder, for example:
  `cc -O2 -I src tests/test_hypnobass_quality.c -o /tmp/hbq -lm && /tmp/hbq` (HypnoBass) and
  `cc -O2 -I src tests/test_hypnotizer_blocks.c -o /tmp/hxb -lm && /tmp/hxb` (The Hypnotizer).
  `the-hypnotizer-daw/src/hx_hypnotizer_core.h` is also HypnoBass's DJ strip, so run both after editing it.
- **Three threads, strictly apart.** The audio thread (`process()`) is lock-free and never allocates, locks, or touches files
  or the network. The main/GUI thread draws the controls and reads meters. Anything slow (AI, network, JSON) runs on its own
  thread and reaches the audio thread only through atomics or single-producer single-consumer ring buffers.
- **Before a release** check the VST3 with `pluginval --strictness-level 8`, the CLAP with `clap-validator validate`, and the
  Audio Unit with `auval -v`.
