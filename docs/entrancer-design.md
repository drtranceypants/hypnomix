# The Entrancer — Master & Group Bus Song-Evolution Processor

**The Entrancer** is a separate HypnoMix processor and live bus plugin designed for **Master** and **Group** tracks. Unlike *Turnaround* (short, punchy bar-end fills), The Entrancer focuses on **slow, hypnotic, section-aware song evolution** — giving static or repetitive sections movement, space, and trancey atmosphere over time.

---

## 1. Signal Flow (Master / Group Safe)

```
Input (stereo)
  ├── [Optional Keep-Lows Crossover @ keep_lows_hz (default 120 Hz)] ──► Low Band (stays mono & tight)
  └── High/Full Band
        ├── 1. DJ Bipolar Filter (-1.0 LP ← 0.0 Bypass → +1.0 HP, resonant TPT SVF)
        ├── 2. Slow Phaser / Motion (4-stage allpass sweep, tempo-synced)
        ├── 3. Stereo Width / M-S Breathing (multi-bar LFO)
        ├── 4. Parallel Sends (HP @ 200 Hz, optionally pumped by 1/4-note trance duck):
        │      ├── Space Reverb Wash (diffuse 4-comb Schroeder wash)
        │      └── Tempo-Synced Delay (pingpong / tape / dub, 1/8 | 3/16 | 1/4)
        └── 5. Warmth / Air (subtle tape saturation + gentle high-shelf lift)
  ──► Recombine with Low Band + Wet/Dry Mix
```

---

## 2. Controls & Options

| Parameter | Default | Range / Values | Purpose |
|---|---:|---|---|
| `trance` | `0.5` | `0.0 .. 1.0` | Master macro scaling filter sweep depth, reverb/delay sends, and movement together |
| `filter_pos` | `0.0` | `-1.0 .. +1.0` | DJ bipolar filter (`<0` warm LP sweep, `0` bypass, `>0` airy HP sweep) |
| `filter_res` | `0.25` | `0.0 .. 0.85` | Filter resonance (musical, self-oscillation safe) |
| `filter_drift` | `0.2` | `0.0 .. 1.0` | Slow multi-bar LFO modulating the DJ filter cutoff |
| `drift_bars` | `16` | `4, 8, 16, 32` | Cycle length in bars for slow evolution LFOs |
| `reverb_mix` | `0.2` | `0.0 .. 1.0` | Lush diffuse reverb wash send |
| `reverb_size` | `0.7` | `0.1 .. 1.0` | Reverb decay/size |
| `delay_mix` | `0.15` | `0.0 .. 1.0` | Tempo-synced delay send |
| `delay_mode` | `"pingpong"` | `"pingpong"`, `"tape"`, `"dub"` | Delay character |
| `delay_div` | `"3/16"` | `"1/8"`, `"3/16"`, `"1/4"` | Tempo-synced delay time |
| `delay_fb` | `0.45` | `0.0 .. 0.85` | Delay feedback |
| `phaser_mix` | `0.1` | `0.0 .. 1.0` | Slow hypnotic allpass phaser motion |
| `width_mod` | `0.15` | `0.0 .. 1.0` | Slow stereo width expansion & M/S breathing |
| `pump_depth` | `0.0` | `0.0 .. 1.0` | 1/4-note trance sidechain pump on wet space/delay |
| `warmth` | `0.0` | `0.0 .. 1.0` | Subtle tape saturation |
| `keep_lows` | `True` | bool | Protects sub-bass below `keep_lows_hz` from wash/phaser/width |
| `keep_lows_hz` | `120.0` | `60 .. 300 Hz` | Crossover frequency |
| `mix` | `1.0` | `0.0 .. 1.0` | Global wet/dry |

---

## 3. Section-Aware Presets

Pass a list of `sections=[{"name": "intro", "start_bar": 0, "end_bar": 8}, ...]` (or a single `preset`) to evolve the track automatically across song sections:

- **`intro`**: DJ LP filter slowly opens (`-0.75 -> 0.0`) while reverb wash gently recedes.
- **`verse`**: Subtle slow drift (`filter_drift=0.2`, light `phaser_mix` + `width_mod`) so static loops stay alive.
- **`chorus`**: Wider stereo breathing, gentle tape/pingpong delay sparkle, subtle warmth + 1/4-note pump.
- **`bridge`** / **`breakdown`**: Airy DJ HP filter lift (`0.0 -> +0.55 -> 0.0`) + deep swelling reverb & pingpong delay wash.
- **`outro`**: Slow DJ LP filter close (`0.0 -> -0.85`) + rising lush reverb & dub delay tail.
- **`trance_drift`**: Continuous 16-bar hypnotic evolution for long jams/DJ sets.

---

## 4. Live Plugin Targets (Roadmap)
- **Max for Live**: `HypnoMix Entrancer.amxd` (Master / Group bus device)
- **HypnoMix Studio (LV2)**: `entrancer.lv2` (C++ DSP matching `entrancer_fx.py`)
- **REAPER (JSFX)**: `hypnomix_entrancer.jsfx` (portable EEL2 bus plugin; a smaller twin, not a port: 4-comb reverb scaled to unity gain, soft output ceiling at 0 dBFS, bar length from the time signature)
