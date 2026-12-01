# HypnoMix Turnaround: design (internal; not shipped in the wiki)

A free, original Max for Live device for **Ableton Live only** (REAPER / HypnoMix Studio later releases).
Clean-room: functionality studied from Loopmix, Beat Repeat, Effectrix, Stutter Edit, Glitch, Gross Beat
(research: ~/ai-producer/research/loop-tools-research.md). No code, names, presets, samples or GUI copied.

Two modes, one device ("HypnoMix Turnaround", Max Audio Effect):

- **Fills** (real time, gen~): periodic turnarounds, glitches and effects on the loop the track is playing,
  synced to Live's transport, aware of phrase position (vary the end of every 4 / 8 / 16 bars).
- **Loops** (offline, through the HypnoMix app): from stems (the set's tracks), pick the best sections to
  loop with common bounds, align each clip's edges, make variations, place them in Session slots of a NEW set.

Shared rules (from the user's memory): gentle by default, every change optional, never quantise the playing
(only clip boundaries move; MIDI: only the edge notes), new set written, originals untouched.

---------------------------------------------------------------------------------------------------------
## 1. Fills engine (one algorithm, two implementations that must match)

`hypnomix/session/turnaround_fx.py` (numpy reference: tests, offline renders for Loops-mode variations,
previews) and the gen~ code inside the device. Same pattern generator, bit-identical.

### Time
- Grid: 16 steps per bar (16ths in 4/4; `beats_per_bar` param, default 4, steps = 4 × beats).
- `cycle` C bars (4, 8, 16; default 4). Bar index from the song's first downbeat; `bar_in_cycle = bar % C`.
- Fill window: the last `W` steps of each cycle. `where` ∈ {1 beat = 4, 2 beats = 8, 1 bar = 16, 2 bars = 32}
  (default 8).
- `grow` (default on): every 2C bars the window doubles and level +1; every 4C bars it doubles again
  (cap 32 steps, level cap 3). So with C=4: small fill at bar 4, bigger at 8, biggest at 16.
- The first downbeat of the next cycle is never touched: every effect ends exactly at the window end, and
  the filter/gain snap back there (echo tails may ring on, see `echo`).
- `fill_index` = number of the cycle since bar 0 (cycle k covers bars kC … kC+C-1).

### Random numbers (must be identical in Python and gen~)
Park-Miller in doubles: `s = (s * 16807) mod 2147483647`, `rnd() = s / 2147483647`.
Seed per fill: `s0 = 1 + ((seed * 7919 + epoch * 104729) mod 2147483646)` where `epoch = fill_index // evolve`
(`evolve` N ≥ 1: a new pattern every N fills; 0 = never, epoch = 0). Call `rnd()` 3 times to warm up.

### Pattern generator: `pattern(seed, fill_index, W, level, weights, chance, evolve) -> [segments]`
Order of rnd() calls is part of the spec:
1. `active = rnd() < chance` (chance 0..1, default 0.75). Not active → [] (no fill).
2. `k = 1 + floor(rnd() * level)` effect segments (level 1 Gentle, 2 Medium, 3 Wild; default 1).
3. Build backwards from the window end: `pos = W`. For j in 0..k-1, while pos > 0:
   - length: `r = rnd()`; candidates `[1, 2, 4, 8]` with weights `[1, 3, 3, 1]` (normalised; cumulative pick);
     clip to `pos`; if `j == 0 and W >= 8` the minimum is 2.
   - effect: weighted pick over the enabled effects (weight > 0), excluding the previous segment's effect
     (if that leaves none, allow it). One `rnd()`.
   - param: one `rnd()` → `p` in 0..1, mapped per effect (below).
   - segment = (start = pos - length, length, effect, p); `pos = start`.
   - gap: `rnd() < 0.5 - 0.15 * level` → `pos -= 2 if rnd() < 0.5 else 4` (pos ≥ 0). (Second rnd only if gap.)
4. Return segments sorted by start (steps 0..W-1 relative to the window start).

### Effects (ids fixed; weights default in brackets; 0 = off)
| id | name | default w | what (src = the circular buffer of the input; L = segment length in samples) |
|---|---|---|---|
| 1 | repeat | 3 | slice length `[1/8, 1/16, 1/32]` note by p (thirds); plays the input from the segment start for one slice, then repeats that slice to the segment end; each repeat ×0.92 gain |
| 2 | roll | 2 | like repeat but the slice length starts at 1/8 and halves at 1/2 and 3/4 of the segment (1/8→1/16→1/32); gain rises 0.8→1.0 (a snare-roll build) |
| 3 | reverse | 2 | plays the same span one bar earlier, backwards: reads `seg_start - bar + (L - t)` |
| 4 | tapestop | 1 | read rate `(1 - t/L) ** 1.5` from the segment start (pointer starts at the live position and slows) |
| 5 | halftime | 1 | read rate 0.5 from the segment start |
| 6 | drop | 2 | gain → 0 (a drop-out before the downbeat); if p < 0.5 only the last half of the segment |
| 7 | filter | 2 | p < 0.5: low-pass 18 kHz → 400 Hz (exp sweep); else high-pass 30 Hz → 1.5 kHz; 2-pole SVF Q 0.9 |
| 8 | gate | 1 | on for the first half of every 1/16 (p ≥ 0.5: every 1/32), 2 ms ramps |
| 9 | crush | 0 | hold every 8th sample (p ≥ 0.5: 16th) and quantise to 8 bits; 50 % wet |
| 10 | echo | 1 | dry stays; the segment's input feeds a delay (3/16 note, feedback 0.45, LP 4 kHz on the wet) whose tail keeps ringing after the window (fades naturally) |
| 11 | rearrange | 2 | plays a different step of the previous bar: offset `[-4, -8, +4]` steps by p (thirds): reads `seg_start - bar + offset*step + t` |
| 12 | tape | 0 | dry stays; a tape echo: 3/16 (p ≥ 0.5: 1/4), wow ±0.4 % at 0.7 Hz, feedback 0.6 through tanh, LP 3 kHz; tail rings on |
| 13 | pingpong | 0 | dry stays; the input (mono sum) goes left, each repeat swaps side: 1/8 (p ≥ 0.5: 3/16), feedback 0.55, LP 5 kHz; tail rings on |
| 14 | dub | 0 | dry stays; a dub throw: 3/16 (p ≥ 0.5: 3/8), feedback builds 0.5 → 0.9 over the segment (0.7 in the tail), band-passed 300 Hz–2.5 kHz, tanh |
| 15 | spiral | 0 | dry stays; the delay time sweeps exponentially 1/32 → 3/16 (pitch dives; p ≥ 0.5: 3/16 → 1/32, pitch rises), feedback 0.7, LP 6 kHz, tanh; the tail keeps the last time |
| 16 | backspin | 0 | the read pointer spins back `amt·(1-(1-x)³)` (amt = L, p ≥ 0.5: 2L; x = t/L), gain 1-x²: a DJ backspin fading out before the downbeat |
| 17 | scratch | 0 | a baby scratch on the segment start: reads `seg_start - 0.7·P·(1-cos(2πt/P))/2`, P = 1/8 (p ≥ 0.5: 1/16) |
| 18 | jet | 0 | flanger: `0.5·(x + x(t-d))`, d sweeps 0.5 → 8 ms exponentially (p ≥ 0.5: back down) |

Rows 10, 12-15 share one delay line in gen~ (its settings stay with the last delay effect, for its tail); Python renders
each delay segment on its own (tails capped at 6 s, with a 50 ms fade). Rows 12-18 start at weight 0, so old seeds
give the same fills.

### Click safety and mix
- Every segment fades in from dry over 3 ms and out to dry over 3 ms at its end (inside the segment).
- Every repeat restart: 2 ms fade out / 2 ms fade in around the jump.
- `keep_lows` (default on): split at 150 Hz with a 2-pole Butterworth low-pass `lo`; effects act on
  `hi = x - lo`; out = `lo + fx(hi)`. With no effect active out == x exactly.
  (Exception: `drop` with keep_lows still mutes only `hi`; `halftime`/`tapestop` on `hi` only.)
- `mix` 0..1 (default 1): out = dry·(1-mix) + wet·mix during segments.
- `humanise_ms` (default 1.5): each repeat restart is shifted by `(rnd2()*2-1)*humanise_ms`, using a second
  Park-Miller stream seeded `s0 + 1`, so the pattern stream stays identical. 0 = off.

### Python reference API (turnaround_fx.py)
- `pattern(...)` as above → list of dicts `{start, length, effect, name, p}`.
- `fill_windows(n_bars, cycle, where, grow, beats_per_bar)` → list of `(fill_index, first_step, W, level_bump)`
  in song steps.
- `render(x, sr, bpm, downbeat_s, **params) -> y` (x: (n,) or (n, 2) float); constant tempo; same length out.
- `render_window(...)` helper for one fill (used by Loops-mode variations).
- CLI: `hypnomix turnaround fx IN.wav --bpm 120 --downbeat 0.0 [--cycle 4 --where 8 --level 1 --seed 1 ...]
  --out OUT.wav [--json PATTERNS.json]` (an offline preview of what the device would do).

---------------------------------------------------------------------------------------------------------
## 2. Loop edges (`hypnomix/session/loopedges.py`)

The rule: when a loop clip plays, its first downbeat transient lands exactly at the clip start, and the
clip end leaves room so the next pass's downbeat (the clip's own start) comes in clean, with no early hit
of the following bar's downbeat stuck at the end.

Audio (`align_audio(y, sr, start_s, end_s, ...)`, y the source file, start/end the grid bar lines):
1. **Start**: find the strongest onset (spectral flux, hop ≤ 2.9 ms at 44.1/48 kHz) within ±40 ms of
   `start_s`. Attack start = walk back from the onset peak (≤ 15 ms) to where the short envelope (1 ms RMS)
   falls under 10 % of the peak's rise above the floor. Snap to the nearest zero crossing at or before it
   (≤ 1 ms back). That is `new_start`. No onset in the window → keep the bar line, flag `no_transient`.
2. **End**: the same search around `end_s` (the next bar's downbeat). `new_end` = that attack start minus a
   guard (default 1.0 ms), snapped to a zero crossing at or before. So the next downbeat's attack (even an
   early one) is never inside the loop. No onset there → end = `end_s` snapped back to a zero crossing.
3. **Length**: report `played_len = new_end - new_start` vs the grid length; the clip is warped to the set's
   tempo, so Live stretches the remainder; report the ms difference and flag > 25 ms (`length_off`).
4. **Seam**: a fade-out of `fade_ms` (default 4 ms; 0 = none) ending at new_end; no fade-in (the attack must
   stay sharp). Report the seam level jump (dB, last 20 ms vs first 20 ms) and a ringing tail (energy in the
   last 50 ms more than 12 dB over the level right before the end's attack → `tail_rings`, suggest a longer
   fade or tail wrap; nothing automatic).
5. **Stems share bounds**: `align_group(stems, start_s, end_s, ref=None)`: the reference stem (most
   transient energy in the start window, usually drums; or `ref` by name) sets new_start/new_end for all.
   For each other stem report its own onset offset vs the reference in ms; `each=True` aligns every stem to
   its own onset instead (offered, never default; human feel).

MIDI (`align_midi(notes, start_beat, end_beat, window_beats=1/32, ...)`, notes = (pitch, start, dur, vel)):
- Notes starting within ±window of `start_beat` move to exactly `start_beat` (end kept where it was).
  Only those; interior notes never move.
- Notes starting within `window` before `end_beat` belong to the next downbeat (played early): removed from
  the loop's end (the loop's own downbeat plays them on the next pass); if the start has no note of that
  pitch, it is moved to `start_beat` instead of removed.
- Notes that would sound past `end_beat` are shortened to end `1/128` beat before it.
- Report counts: nudged, removed, wrapped, shortened. Return new notes relative to the loop start.

CLI: `hypnomix loopedges FILE.wav --bpm B --downbeat S --bar N --bars 4 [--fade-ms 4] [--out CUT.wav]`
and `hypnomix loopedges FILE.mid --bar N --bars 4 [--out CUT.mid]`; prints the report, writes the cut.

---------------------------------------------------------------------------------------------------------
## 3. Loop set & Arranger engine (`hypnomix/session/loopset.py`, `hypnomix/session/songparts.py`)

`hypnomix loopset STEMS_DIR [--bars 1 2 4 8] [--top 6] [--rows 8] [--variations 4] [--set SET.als --apply NEW.als] [--json]`
`hypnomix loopset --takes SET.als [--tracks A,B] [--per-track 6] [--rows 8] [--bars 2,4,8] [--variations 3] [--combos 16] [--apply NEW.als] [--json]`

- **Song-part detection (`songparts.py`):** Per-bar chroma + MFCC self-similarity (audio) or pitch-class + register profile (MIDI) combined with bar energy clusters phrase blocks and labels sections `Intro`, `Verse`, `Chorus`, `Bridge`, and `Outro` (most repeated high-energy block = Chorus; repeated lower-energy block = Verse; one-off between later choruses = Bridge; quiet/short opening or closing one-offs = Intro/Outro; strictly periodic looped sequences ABAB… with ≥ 3 repeats collapse into one section). Every loop pick gets a `part` field.
- **Tune & groove-timing scoring (`songparts.py`):**
  - *Tune score* (`tune_score`, `tune_dev_cents`): parabolic-interpolated STFT peak deviation from the **track's own** circular-median tuning reference (55–2000 Hz) for pitched audio stems (so tracks tuned off A440 or detuned synths aren't penalized uniformly; drums skipped; pitched MIDI = 1.0).
  - *Timing score* (`timing_score`, `timing_dev_ms`): median onset/note deviation against the **track's own** 16th / 8th-triplet groove template (not the rigid grid), so consistent human swing or lay-back stays high-scoring while sloppy windows rank lower.
  - Folded into candidate ranking (`0.30 * seam + 0.45 * quality + 0.25 * performance`) and printed in `LOOPSET.md`; identical windows (matching MIDI relative note lists or audio correlation > 0.99) are deduplicated before ranking.
- **MIDI takes mode (`loopset --takes`):** Reads long clips (≥ 8 bars, main lane and take lanes) from both `AudioTrack` and `MidiTrack`. Audio edges use `loopedges.align_group`; MIDI edges use `fix_midi_edges` (choose the onset group nearest to clip start within 1/16 = 0.25 beats — nudging nothing if one already sits on the grid — never quantise interior notes, drop other pre-start notes, trim/shorten any note crossing the loop end cleanly before pass 2). Writes `.mid` cuts and clones `MidiTrack` (renumbering all Pointee/Target/`ControllerTargets.N` IDs) with looping `MidiClip`s on `--apply`, carrying over MPE `PerNoteEventStore` curves for kept notes and updating `NoteIdGenerator/NextId`.
- **Session scene rows:** 8 scene rows by default (`--rows N` to add more), ordered by song part (`Intro → Verse → Chorus → Bridge → Outro`) then rank, named e.g. `Chorus 1 · 4b` (no accidental `BPM` text so scene-header tempo parsing stays clean). `_grow_scenes` writes any extra scenes and `ClipSlotList` / `GroupTrack/Slots` entries directly into the NEW set automatically.
- **JSON summary (`--json [OUT.json]`):** Emits structured JSON (`mode`, `tempo`, `bpb`, `rows`, `parts`, `tracks`, `scenes`, `combos`, `warnings`, `applied`) to stdout (or file) for the HypnoMix Studio Arranger panel (`POST /api/daw/arranger`) and assistant tool.

---------------------------------------------------------------------------------------------------------
## 4. The device (`hypnomix/app/turnarounddevice.py` → `hypnomix turnarounddevice`)

Built like `aligndevice.py` (template amxd from Live, boxes added). Parameters are `live.*` objects so they
save with the set and can be automated / mapped. Tabs: **Fills** | **Loops**.

Fills tab: Cycle (4/8/16), Where (1 beat / 2 beats / 1 bar / 2 bars), Grow, Chance, Level (Gentle/Medium/Wild),
Seed, Evolve (0..16), one weight dial per effect, Keep lows, Mix, Humanise, a "Fill now" button (next beat,
one window) and a MIDI note input (held note = fill on). A strip shows the cycle's bars and the next fill's
segments. Transport sync: `phasor~ 32.0.0 @lock 1` (32-bar ramp locked to Live's transport) into gen~; bar,
step and samples-per-step derive from it in gen~ (slope → tempo). Stopped transport → dry.

Loops tab (jsui, talks to the HypnoMix app like Align): tracks (+ Track from the selection, or All), Range
(brace / song), Lengths, Find → list (score, bars, label) → Audition (writes nothing) → Write set / Open set.

---------------------------------------------------------------------------------------------------------
## 5. Turnaround v2 (Cross-DAW: Live M4L, HypnoMix Studio LV2, REAPER JSFX)

Backward-compatible extension of the Fills engine (all v1 seeds, weights, and effects 1–18 remain bit-identical when v2 options are at their defaults).

### New Effects (ids 19–24; default weight 0 so v1 seeds stay identical)
| id | name | bank | what |
|---|---|---|---|
| 19 | pitch_stutter | Glitch | beat-repeat where each repeat steps pitch up/down (+2/+3/+5/+12 or −2 semitones by `p`) via linear-interpolated resampling |
| 20 | gran_freeze | Glitch | 20–60 ms Hann-windowed micro-grain freeze captured at segment start with subtle stereo jitter |
| 21 | comb_buzz | Glitch | pitched feedback comb resonator (sweeping delay 2–12 ms, feedback 0.72) into the downbeat |
| 22 | reverb_wash | Delay/Space | high-passed Schroeder/FDN reverb throw building wet + decay over the segment; tail rings cleanly over bar 1 |
| 23 | reverse_delay | Delay/Space | tempo-synced reversed echo throw (1/8 or 3/16 slice reversed into the feedback path) |
| 24 | riser_noise | Filter/Tone | subtle tempo-synced bandpass-swept white-noise riser (400 Hz → 8 kHz) layered under the fill window |

### Two-Lane Chaining (`chain_delay`, default False)
- **Lane A (Glitch / Time / Filter):** effects 1–9, 11, 16–21, 24.
- **Lane B (Delay / Space):** effects 10, 12–15, 22–23.
- When `chain_delay=True`, Lane A renders first and feeds into an independently picked Lane B throw (using a separate Park-Miller stream `s0 + 2` so Lane A's pattern stays deterministic).

### Randomizer & Controllability
- **4 Effect Banks:** `glitch` (1, 2, 8, 9, 19, 20, 21), `time` (3, 4, 5, 11, 16, 17), `delay` (10, 12, 13, 14, 15, 22, 23), `tone` (6, 7, 18, 24), with per-bank weight multipliers (`bank_weights`) and per-effect `locked_effect` / `excluded_effects`.
- **Intensity Macro (`intensity`, 0..1, default 1.0):** scales effective wet mix, glitch density, filter depth, and delay feedback together.
- **Adjustable Low-End Protection (`keep_lows_hz`, 60–300 Hz, default 150.0):** Butterworth crossover protecting kick/sub.
- **Downbeat Ducking (`duck_downbeat`, 0..1, default 0.0):** ducks delay/reverb tails for 1/8 note starting on bar 1 beat 1 so the downbeat hits clean.
- **Cross-DAW targets:** `turnaround_fx.py` (reference + offline), Live M4L (`gen~`), HypnoMix Studio (LV2), REAPER (JSFX).
