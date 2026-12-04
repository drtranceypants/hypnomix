# Genre Modes: design (feat/genre-modes)

Owner request (2026-12-04): turn DJ Mode's "Dubstep" button into a Genres menu. Every major genre gets its own mode:
an effects chain tuned for that genre plus automation modes that give the song life and make it evolve. Effects only:
no synths, no notes or chords, no pitch shifting, no AI generation. Research: `docs/research/genre-fx-chains.md`.

## Parts

| Part | Files | What |
|---|---|---|
| A. Plug-in | `hypnomix/ardour/lua/hypnomix_genre.lua` | "HypnoMix Genre FX": all modules + the program engine, sample-accurate |
| B. Data | `hypnomix/ardour/genres/genres.json`, `tools/gen_genres.py`, generated block in the .lua, generated `hypnomix/app/daw/js/genre_data.js` | one source of truth for genres, base chains and programs |
| C. Panel | `hypnomix/app/daw/js/genres.js`, `dj.js` (button → menu), `index.html`, `css/app.css` | Genres menu + one shared genre panel |

Dubstep Mode stays as it is and is the first entry of the Genres menu (it opens the existing dubstep.js panel).

## A. Plug-in "HypnoMix Genre FX"

Lua DSP, stereo in/out, `dsp_runmap` (same host conventions as `hypnomix_dubstep.lua` / `hypnomix_entrancer.lua`; blocks
may be copied from those files). Must run under the offline harness `tools/genre_run.lua` (copy of the Dubstep
harness: `luajit tools/genre_run.lua plugin.lua in.f32 out.f32 srate bpm "idx=val,..."`, interleaved float32 stereo).

### Parameters (0-based port index = list position - 1; FIXED, tests and panel rely on them)

| Port | Name | Range / default |
|---|---|---|
| 0 | Genre | int 0..N-1 (scalepoints = genre names from data), d0 |
| 1 | Program | int 0..7, d1 (0 = Static: base chain only, no motion) |
| 2 | Intensity | 0..1 d0.6 (scales every wet amount and every lane's distance from the base value) |
| 3 | Phrase Bars | enum 0 Genre default, 1 = 4, 2 = 8, 3 = 16, 4 = 32, 5 = 64 bars; d0 |
| 4 | Call & Response | 0..1 d0.5 (scales the A/B contrast of the program) |
| 5 | Throw Chance | 0..1 d0.5 (multiplies each throw/tape-stop event's own chance) |
| 6 | Dry/Wet | 0..1 d1 (equal-power) |
| 7 | Keep Lows | toggle d1 (LR4 split; low band dry + mono, untouched by every module) |
| 8 | Split Hz | 60..200 d110 (0 = use genre value) |
| 9 | Host BPM | 40..240 d120 (fallback when the host sends no tempo) |
| 10 | Filter | -1..1 d0 (user trim: offset to filter cutoff motion/brightness) |
| 11 | Drive | -1..1 d0 |
| 12 | Crush | -1..1 d0 |
| 13 | Mod | -1..1 d0 (chorus/flanger/phaser wet) |
| 14 | Tremolo | -1..1 d0 |
| 15 | Gate | -1..1 d0 |
| 16 | Delay | -1..1 d0 |
| 17 | Reverb | -1..1 d0 |
| 18 | Pump | -1..1 d0 |
| 19 | Width | -1..1 d0 |
| 20 | Tape | -1..1 d0 (wow/flutter/noise) |
| 21 | Glue | -1..1 d0 |
| 22 | Ceiling dB | -6..0 d-1 |
| 23 | Throw Now | 0..1000 counter (each change fires a throw on the next beat) |
| 24 | Tape Stop Now | 0..1000 counter (each change fires a tape stop on the next beat, restart on next bar) |
| 25 | Snap Home | 0..1000 counter (all motion back to base within 50 ms, tails ring) |

Trims: final = base + trim * span, where span is module-specific (e.g. wet: +/-100% of base towards 0 or 2x; cutoff:
+/- 2 octaves). Trim 0 = exactly the genre's sound.

### Modules (signal order, all on the high band when Keep Lows is on)

1. Band split (LR4 at Split Hz). Low band: dry, summed mono, only the output ceiling touches it.
2. Filter: state-variable 12 dB and ladder-ish 24 dB; modes lp, hp, bp, lphp (one knob DJ style). Log-smoothed cutoff
   (per-sample one-pole on log2 f), resonance with gain compensation, optional LFO (rate in bars, depth in octaves).
3. Drive: types tape, tube, softclip, fuzz; amount, tone (LP), mix (parallel). 2x oversampling for drive > 0.3 if cheap.
4. Crush: bits 4..16, sample-rate divide 1..16, mix.
5. Mod: types chorus (2-3 voices), flanger (through-zero-ish, fb), phaser (2-8 stages); rate in bars (sync) or Hz, depth,
   feedback, mix.
6. Tremolo/auto-pan: type trem/pan, division sync, depth, shape sine/square-soft.
7. Gate: 16-step pattern bitmask, division (1/8, 1/16, 1/8T, 1/16T), depth, swing %, release ms (no clicks).
8. Delay: types pingpong, tape (wow + filtered fb + soft sat in loop), dub (LP + HP in loop, higher fb), spring-echo,
   slapback; division, feedback (cap 0.85 + loop limiter), hp, lp, mix, duck dB (ducked by the dry envelope).
9. Reverb: types plate, hall, room, spring (dispersive allpass chirp), shimmer (modulated, no pitch shift), gated
   (hard envelope gate on the tail, length in beats); size, decay s, predelay ms, hp, lp, mix, duck dB.
10. Pump: clock-driven (no kick needed), rate 1/4 1/8 1/2 1, depth dB, release (fraction of the division), curve.
11. Glue: RMS bus compressor, ratio, threshold dB, attack ms, release ms, mix.
12. Width: M/S, amount 0..2 (1 = unchanged); never below Split Hz.
13. Tape: wow (depth, ~0.5 Hz), flutter (depth, ~6 Hz), noise (hiss level), crackle (density, level).
14. Tape stop (event only): playback-rate ramp 1 → 0 over N beats (exponential), silence until restart, snap back to 1.
15. Output: equal-power dry/wet against the dry high band, sum with low band, soft clipper + peak limiter at Ceiling.
    Loudness match: wet path auto-trimmed by a slow (2 s) RMS comparison against the dry so engaging the mode
    does not jump in level (max +/- 6 dB).

Every module whose wet/amount is 0 must cost ~nothing (skip it). Budget: the whole plug-in at 48 kHz under the luajit
harness must run at rt_factor < 0.35 with a typical genre.

### Program engine (inside the plug-in)

- Clock: from host `time` (beat position + tempo) when given, else free-running from Host BPM. Bar = 4 beats.
  Phrase position p = (beat / 4) mod P, P = program bars (or Phrase Bars override).
- A program = lanes + an A/B block + events (see data schema). Evaluated once per 32-sample sub-block, values then
  smoothed per sample (cutoffs in log space, gains in dB, wets with equal power), so there is no zipper noise.
- Lane value at p: segment lookup (from_bar, to_bar, from, to, curve). Curves: hold, lin, exp (log-frequency/geometric),
  s (smoothstep), step, sine (LFO, cycles over the segment), tri, walk (seeded random walk, slew over the segment).
- Intensity scales (value - base) for every lane and every wet amount.
- A/B: every N bars alternate between state A and state B parameter offsets (20 ms crossfade), scaled by Call & Response.
- Events: throw (bar, beat, division, feedback, length bars, chance) = delay send opens for one note at full and fb
  boost, tail fades over `length`; tapestop (bar, beat, beats, chance); snap (bar): everything back to base, tails ring.
  Event chance uses a seeded RNG reset at each phrase start (repeatable renders).
- Program 0 = Static. Programs are listed per genre (up to 7).

## B. Data schema (`hypnomix/ardour/genres/genres.json`)

```json
{ "version": 1,
  "genres": [
    { "id": "house", "name": "House", "group": "Club", "bpm": [118, 128], "bus": "music", "split": 110, "phrase": 16,
      "blurb": "one line for the panel",
      "base": {
        "filter": {"mode": "lphp", "cut": 0.0, "q": 0.9, "lfo_bars": 0, "lfo_oct": 0},
        "drive":  {"type": "tape", "amount": 0.18, "tone": 9000, "mix": 0.3},
        "crush":  {"bits": 16, "div": 1, "mix": 0},
        "mod":    {"type": "phaser", "rate_bars": 2, "depth": 0.3, "fb": 0.25, "stages": 4, "mix": 0.0},
        "trem":   {"type": "trem", "div": "1/8", "depth": 0, "shape": "sine"},
        "gate":   {"pattern": "x-x-x-x-x-x-x-x-", "div": "1/16", "depth": 0, "swing": 0.55, "release_ms": 12},
        "delay":  {"type": "pingpong", "div": "1/8D", "fb": 0.35, "hp": 200, "lp": 3500, "mix": 0.15, "duck_db": 6},
        "reverb": {"type": "plate", "size": 0.5, "decay": 1.6, "predelay_ms": 30, "hp": 300, "lp": 6000, "mix": 0.1, "duck_db": 4},
        "pump":   {"rate": "1/4", "depth_db": 3, "release": 0.6, "curve": 0.6},
        "glue":   {"ratio": 2, "thresh_db": -18, "attack_ms": 30, "release_ms": 200, "mix": 1.0},
        "width":  {"amount": 1.2},
        "tape":   {"wow": 0, "flutter": 0, "noise": 0, "crackle": 0}
      },
      "programs": [
        { "name": "Filter Tease", "bars": 16, "blurb": "...",
          "lanes": [ {"target": "filter.cut", "seg": [[0, 12, 0, 0, "hold"], [12, 16, 0, 0.45, "exp"]]},
                     {"target": "reverb.mix", "seg": [[12, 16, 0.1, 0.25, "lin"]]} ],
          "ab": {"every": 1, "A": {"delay.mix": 0.22}, "B": {"reverb.mix": 0.18}},
          "events": [ {"type": "throw", "bar": 7, "beat": 4, "div": "1/4", "fb": 0.7, "length": 2, "chance": 0.6},
                      {"type": "snap", "bar": 0} ] } ] } ] }
```

Rules: `filter.cut` is -1..1 one-knob (negative = low-pass closing, positive = high-pass opening, 0 = open).
Divisions are strings from {"1", "1/2", "1/4", "1/4D", "1/4T", "1/8", "1/8D", "1/8T", "1/16", "1/16T", "1/32"}.
Lanes and A/B values are absolute values of the same key; the generator validates every key, range and curve name.
Genres (menu order, grouped): Dubstep first (opens the existing Dubstep Mode, not in genres.json); then the research
doc's genres, merged to about 20: House, Techno, Trance, Psytrance, Drum & Bass, UK Garage, EDM Big Room / Future
Bass, Trap, Hip-Hop / Boom-bap, Lo-fi, R&B / Neo-soul, Pop, Funk / Disco, Afrobeats / Amapiano / Latin, Reggae / Dub,
Synthwave, Ambient / Chill, Shoegaze / Dream Pop, Rock / Indie / Country (Live Band), Metal, Jazz.
Each genre: 4-6 programs from the research doc + Static. Country/Jazz cap wet sum at 20% (generator check).

`tools/gen_genres.py`: validates genres.json, writes the Lua data table between `-- BEGIN GENRE DATA` and
`-- END GENRE DATA` in hypnomix_genre.lua (divisions converted to beats, enums to ints) and writes
`hypnomix/app/daw/js/genre_data.js` (`window.HX = window.HX || {}; HX.GENRE_DATA = {...}` with id, name, group, blurb,
bus, programs [{name, blurb, bars}]). `--check` exits 1 if either generated file is stale (used by a test).

## C. Panel

- DJ Mode's `button#djModeBtnDubstep` becomes `button#djModeBtnGenres` "Genres ▾", opening a folder-style menu: Dubstep
  Mode first, then the genres by group. Picking Dubstep keeps today's behaviour (rackMode 'dubstep'); picking a genre sets
  rackMode 'genre' and `HX.genres.renderInto(root, setRackMode, genreId)`.
- Genre panel (one renderer for every genre): power toggle (off by default), genre name + blurb, Bus select
  (Master, Bass, Drums, Music; default from data), Program pills (Static + programs, with blurbs as tooltips),
  big knobs Intensity, Call & Response, Throw Chance, Dry/Wet, Phrase Bars select, the 12 trim knobs (Filter ... Glue)
  in a compact row, Ceiling, and buttons Throw, Tape Stop, Snap Home (counters). Same look as Dubstep Mode.
- Attach: same pattern as `dubstep.js attachToEngine` (find "HypnoMix Genre FX", bypass Entrancer/Turnaround/Dubstep on
  that bus, avoid duplicates, insert before the master limiter, enable); power off = bypass. Parameters sent with
  `plugin_set_parameter_by_index_value` by the fixed port numbers above.
- Text floor 10.5 px, no paid product names, wiki paragraph in `hypnomix/app/wiki/articles/18-daw.html`.
## Lua data format (generated block in hypnomix_genre.lua, between `-- BEGIN GENRE DATA` and `-- END GENRE DATA`)

The block defines one global-ish local table `GENRES` (1-based array). Enums are ints, divisions are beats (quarter = 1).

```lua
-- BEGIN GENRE DATA
local GENRES = {
  { id = "house", name = "House", split = 110, phrase = 16, wet_cap = 0.0,   -- wet_cap 0 = no cap, else max total wet (0..1)
    base = {
      filter = { mode = 3, cut = 0.0, q = 0.9, lfo_bars = 0, lfo_oct = 0 },
      drive  = { type = 0, amount = 0.18, tone = 9000, mix = 0.3 },
      crush  = { bits = 16, div = 1, mix = 0 },
      mod    = { type = 2, rate_bars = 2, depth = 0.3, fb = 0.25, stages = 4, mix = 0.0 },
      trem   = { type = 0, div = 0.5, depth = 0, shape = 0 },
      gate   = { pattern = {1,0,1,0,1,0,1,0,1,0,1,0,1,0,1,0}, div = 0.25, depth = 0, swing = 0.55, release_ms = 12 },
      delay  = { type = 0, div = 0.75, fb = 0.35, hp = 200, lp = 3500, mix = 0.15, duck_db = 6 },
      reverb = { type = 0, size = 0.5, decay = 1.6, predelay_ms = 30, hp = 300, lp = 6000, mix = 0.10, duck_db = 4, gate_beats = 1 },
      pump   = { rate = 1, depth_db = 3, release = 0.6, curve = 0.6 },
      glue   = { ratio = 2, thresh_db = -18, attack_ms = 30, release_ms = 200, mix = 1.0 },
      width  = { amount = 1.2 },
      tape   = { wow = 0, flutter = 0, noise = 0, crackle = 0 },
    },
    programs = {
      { name = "Filter Tease", bars = 16,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 12, 0, 0, 0}, {12, 16, 0, 0.45, 2} } },
                  { mod = "reverb", key = "mix", seg = { {12, 16, 0.10, 0.25, 1} } } },
        ab = { every = 1, A = { {"delay", "mix", 0.22} }, B = { {"reverb", "mix", 0.18} } },   -- ab may be nil
        events = { { type = 1, bar = 7, beat = 4, div = 1.0, fb = 0.7, length = 2, chance = 0.6 },
                   { type = 3, bar = 0 } } },
    },
  },
}
-- END GENRE DATA
```

Enums:
- filter.mode: lp 0, hp 1, bp 2, lphp 3. `cut` is -1..1 (lphp: <0 low-pass closing log 16 kHz → 400 Hz at -1, >0 high-pass opening log 80 Hz → 2 kHz at +1, 0 open; lp/hp/bp: -1..1 maps log 60 Hz..16 kHz).
- drive.type: tape 0, tube 1, softclip 2, fuzz 3.
- mod.type: chorus 0, flanger 1, phaser 2.
- trem.type: trem 0, pan 1. trem.shape: sine 0, square (soft) 1.
- delay.type: pingpong 0, tape 1, dub 2, spring 3, slap 4.
- reverb.type: plate 0, hall 1, room 2, spring 3, shimmer 4, gated 5 (gate_beats used only by gated).
- curves (5th seg field): hold 0, lin 1, exp 2, s 3, step 4, sine 5, tri 6, walk 7.
- events.type: throw 1, tapestop 2 (fields bar, beat, beats, chance), snap 3 (field bar).
- Division strings → beats: "1"=4, "1/2"=2, "1/4"=1, "1/4D"=1.5, "1/4T"=2/3, "1/8"=0.5, "1/8D"=0.75, "1/8T"=1/3, "1/16"=0.25, "1/16T"=1/6, "1/32"=0.125. pump.rate, trem.div, gate.div, delay.div, event div are beats.
- seg = {from_bar, to_bar, from_value, to_value, curve}; bars are 0-based inside the program; values absolute.
- ab entries are {module, key, value} absolute values; lanes/ab keys are any numeric key of `base` (not enums, not pattern).
- events: bar 0-based, beat 1-based (1..4).
