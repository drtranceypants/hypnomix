# The Hypnotizer (DAW plugin)

Native stereo audio effect (CLAP, VST3, AUv2 `aufx`/`HxHy`) mirroring the web app's 6-knob DJ FX
(`sites/hypno-portal/src/audio-engine.js`). One self-contained C99 DSP core
(`src/hx_hypnotizer_core.h`, no heap, libm only) is wrapped by `src/hx_hypnotizer_clap.c`
using MIT `clap` 1.2.2 + `clap-wrapper` v0.11.0.

Chain: Key Shift → Drive → Filter → Knob 4 (Stutter / Dubstep / Pump) → Echo → Wash → soft-clip.
With default settings the plugin is a bit-exact bypass. Auto Mode (`auto_on` + per-knob enables)
modulates Filter, Wash, Echo, Knob 4 and Drive from the transport beat and **never touches Pitch**.
Host BPM/beat come from `clap_process->transport` (free-running internal beat when stopped).

Parameters: see `hx_param_table` in the core header (41 params, same IDs in all formats).

## Test (C99, must be warning-free)
```
clang -std=c99 -O2 -Wall -Wextra -Inative/the-hypnotizer-daw/src native/the-hypnotizer-daw/tests/test_hypnotizer_dsp.c -lm -o native/the-hypnotizer-daw/build/test_hypnotizer_dsp && ./native/the-hypnotizer-daw/build/test_hypnotizer_dsp
```

## Build bundles (needs network on first configure: fetches clap, clap-wrapper, VST3 SDK, AudioUnitSDK)
```
cmake -B native/the-hypnotizer-daw/build -DCMAKE_BUILD_TYPE=Release
cmake --build native/the-hypnotizer-daw/build --config Release --target TheHypnotizer_all
```
Artefacts land in `build/TheHypnotizer_artefacts/` (`The Hypnotizer.clap`, `.vst3`, `.component`).

## Design notes / known limits
- Pitch shifter: 4 Hann grains, cubic interpolation, 50 ms window. Fixed grain spacing creates comb notches
  at odd multiples of ~40 Hz (input) — acceptable for DJ-style key shifts, not studio-transparent.
- Shimmer is a rectifier-based octave-up "air" (not a true pitch-shifted feedback shimmer).
- Echo/Wash are send-style (dry + effect*mix); other stages are true wet/dry.
- Dubstep Auto: `dub_auto_pump` = duck depth; `dub_auto_return` 0 = hits on beats 1 & 3 (1-beat recovery),
  1 = beat 1 only (2-beat recovery); `dub_auto_rest` mutes the last half beat of the bar; `dub_auto_vary`
  speeds up the wobble on odd bars.
- `dub_target` (appended as the last param id): 0 Full Mix; 1 Bass+Drums (<380 Hz); 2 Bass Only (<220 Hz);
  3 No Vocals (1.2–4.5 kHz bypasses). Linkwitz-Riley (2× Butterworth) crossovers, so the split is flat-magnitude
  and phase-coherent (bypass path is the matching HP/band-pass, not `x - target`).
