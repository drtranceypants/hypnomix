# Turnaround for HypnoMix Studio: Lua DSP Feasibility Note

## Verdict

**Do not build a live HypnoMix Studio Lua DSP (`ardour { ["type"] = "dsp" }`) port.**  
Ship Turnaround for HypnoMix Studio via the **existing offline / ruler-driven path** (`hypnomix turnaround fx` driven by the session's tempo/meter map, rendering phrase-end fills to a bounced stem or region). If real-time live Turnaround in HypnoMix Studio is ever needed, target a native **LV2 / CLAP** plugin (C++ or Faust) rather than Lua DSP.

---

## Why HypnoMix Studio Lua DSP Is Not Viable for Turnaround

### 1. Real-Time Sample-Callback Limitations (Interpreted Lua 5.3)
- HypnoMix Studio embeds standard **Lua 5.3** (not LuaJIT) and runs `dsp_run(ins, outs, n_samples)` directly on the real-time audio thread.
- HypnoMix Studio's Lua DSP API is designed around **block-level C++ helpers** (`ARDOUR.DSP.copy_vector`, `mix_buffers_with_gain`, `ARDOUR.DSP.Biquad`, etc.) specifically so scripts avoid per-sample Lua loops.
- Turnaround's core effects require **per-sample DSP** that cannot be expressed with HypnoMix Studio's block helpers:
  - Variable-rate, linearly interpolated ring-buffer reads (tape stop, reverse, half-time, repeat/roll with 2 ms restart fades).
  - Per-sample 2-pole TPT SVF with exponential cutoff sweeps (`filter`).
  - Per-sample 150 Hz low-keep split + 3/16 feedback echo with 4 kHz LP.
- Running nested per-sample Lua loops for these effects on every audio callback risks **xruns** at typical live buffer sizes (64–256 samples).

### 2. Multi-Bar Ring-Buffer Memory & GC Pressure
- Capturing 2+ bars of stereo audio at 48 kHz / 60 BPM requires ~524k–1M samples per channel, plus an echo delay buffer (~131k samples/ch).
- Storing this in Lua tables allocates tens of megabytes of 16-byte `TValue` slots inside the RT Lua VM, causing long incremental GC sweeps and audio dropouts.
- Using HypnoMix Studio's C-backed `C.FloatArray` / `ARDOUR.DSP.DspShm` avoids Lua table GC, but per-sample `buf[i]` access from interpreted Lua still crosses the C++ userdata boundary on every sample (multiple reads/writes per sample for stereo interpolation + ring buffer + echo).

### 3. Transport & Musical Beat-Position Access
- Unlike REAPER JSFX (which exposes `beat_position`, `tempo`, and `play_state` directly in `@block`), HypnoMix Studio's `dsp_run(ins, outs, n_samples)` does not pass musical beat position or tempo as callback arguments.
- Reading transport position requires querying `Session:transport_sample()` / `Session:transport_rolling()` and converting sample positions through `Temporal.TempoMap.read():quarters_at_sample(...)` (HypnoMix Studio 7/8+), which adds API overhead and requires manual handling of loop wraps and transport seeks.

---

## Recommended Path for HypnoMix Studio

1. **v1 (Now):** Use the existing offline engine (`hypnomix/session/turnaround_fx.py`) with the session's BPM/downbeat/bars (from `.ardour` XML or CLI flags) to render Turnaround fills offline and place/import the result onto an HypnoMix Studio track or playlist lane.
2. **Future (if live HypnoMix Studio fills are requested):** Compile the `gen~` / JSFX DSP core as a native **LV2 or CLAP** plugin (which runs natively in both HypnoMix Studio and REAPER with zero Lua/GC overhead and standard host transport sync).
