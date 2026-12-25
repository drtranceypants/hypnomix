# Tempo, meter, free time, and variety

All five tempo tools read a saved Live set, HypnoMix Studio session, REAPER project, or plain audio file, write
only **new** files (or one undo step in the open Studio engine), run a structure check on every project they write,
and let you hear the result before applying. Nothing here snaps a performance to a grid.

| you have | you want | tool |
|---|---|---|
| a song or take played without a click | its tempo map, bar lines, meters and free time | `tempomap SONG.wav --click CHECK.wav --unsure-click UNSURE.wav` |
| | Live's grid to follow the players (with meter changes) | `tempomap SET.als [--track T \| --guide T] --follow --apply NEW.als` |
| | HypnoMix Studio's grid to follow the players (with meter changes) | `tempomap SESSION.ardour [--track T \| --guide T] --follow --engine` |
| | REAPER's grid to follow the players (with gradual ramps & meters) | `tempomap PROJECT.rpp [--track T \| --guide T] --follow --apply NEW.rpp` |
| | one take warped / stretched onto a steady grid | `tempomap PROJECT --track T --conform --apply NEW_PROJECT` |
| | a causal live-follow test over audio | `tempomap SONG.wav --live [--feel tight\|relaxed] --json OUT.json` |
| | the best loops in it, lined up to try | `loops SET.als --track T --apply NEW.als` |
| a take played to a click, a bit loose | it tighter, still human | `tighten SET.als --track T --apply NEW.als` |
| a finished song on a rigid click | it to breathe between sections | `breathe SET.als --mix MIX.wav --preview OUT.wav` |
| a song whose loops repeat too much | variety from takes you never used | `variations SET.als` |

## How the 2.3.0 tempo map engine works

`hypnomix/session/tempo_evidence.py` and `hypnomix/session/tempo_solve.py` replace the earlier single-take beat
tracker across `beats.track`, `tempomap`, `loops`, `tempo_ardour`, and `tempo_reaper`.

1. **Whole songs and multitrack projects:** accepts a stereo mix, a bounce, or a multitrack Live, Studio or REAPER
   project. In a project, the song's own tracks are weighted automatically by how much rhythm they carry (`--guide
   TRACK` picks the leader). With `--separate` on a single mix, an installed stem separator (`demucs`) may be used
   purely to measure the rhythm—never placed into the song.
2. **Tempo changes and automatic resolution:** tracks slow drift, section jumps (verse to chorus), accelerando and
   ritardando, count-ins, and rubato. It chooses per-beat tempo points where hits are crisp and tempo moves inside a
   bar, and per-bar tempo points where keeping the inner-bar feel is better, and states why in plain words.
3. **Fixed-grid detection:** `is_steady(result)` detects songs sitting on a single fixed grid (even across a drumless
   breakdown) and writes **one** tempo exact to 0.01 BPM instead of a hundred points.
4. **Free time and silence:** detects silences, held chords, fermatas, and unpulsed rubato intros. Marks them as free
   time, holds the tempo there with **no invented beats**, and re-locks with a fresh downbeat when the band enters.
5. **Meters and odd bars:** detects 4/4, 3/4, 6/8, 5/4, 7/8, 2/4 odd bars before a chorus, pickups, and meter changes
   between sections. When uncertain about a bar line or meter, it marks it low-confidence and names the runner-up.
6. **Honest confidence and ear checks:** every beat and bar carries a calibrated `sure` score (0–1). `--click` writes
   a check mix with clearly distinct bar lines and silence during free time; `--unsure-click` writes a short second
   file containing only the low-confidence spots with brief context.
7. **Corrections as data:** `tempo_solve.solve(evidence, fixes)` re-solves in well under a second without re-reading
   the audio (`one`, `bar`, `beat`, `taps`, `scale` half/double, `meter`, `free`, `bpm`). Pinned times never move.
8. **Empty-project drop helper:** `tempo_solve.first_file(path, quick=True/False, callback=...)` returns tempo, meter,
   bar 1 position, and whether the file is steady or needs a following map—a fast first answer from a quick window,
   then the exact full-song solution.
9. **When a dropped file may set the tempo:** only in a session made in this run that has no clips, still stands at
   120 BPM in 4/4, and whose tempo and time signature nobody has set. That is asked again after the analysis, so a tempo
   typed or a second file dropped meanwhile wins. A session opened again, or one with any other tempo, keeps its grid.
   The tempo and time signature are part of the import's undo step, and **Apply tempo map** (the lane or the chat card)
   is an undo step of its own. The message names what moved: follow-tempo clips are re-fitted, MIDI moves with the bars.

## DAW outputs

- **Ableton Live (`.als`):** `--follow` (default when applying) writes tempo automation and `TimeSignature` meter
  changes while leaving the audio unwarped. Fixed-grid songs write one exact tempo. `--conform` writes warp markers.
- **HypnoMix Studio (`.ardour` / `--engine`):** `--follow` writes `<Tempos>` and `<Meters>` into a new snapshot
  (structure-checked) or into the open engine (`tempo_set_points` + `tempo_set_meter`, one undo step). `--conform
  --engine` writes live warp anchors on bar lines or beats.
- **REAPER (`.rpp`):** `hypnomix/session/tempo_reaper.py` writes `<TEMPOENVEX>` tempo points (`shape=0` gradual
  linear ramps in time, `shape=1` held steps) and packed time-signature markers (`num + 65536 * den`), leaving audio
  items untouched. Fixed-grid songs write a single `TEMPO` line exact to 0.01 BPM. `--conform` writes `SM` stretch
  markers.

## Causal live follower core (`tempo_follow.py`)

`hypnomix/session/tempo_follow.py` (`CausalFollower`) is a strictly causal block-in / tempo-and-phase-out core with
`tight` and `relaxed` feel presets, `freeze(True/False)` tempo hold, silence drop-out, and fast re-entry lock. It has
no audio device I/O yet; `tempomap SONG.wav --live` feeds it from a file.

What future real-time host wrappers will need on top of this core:
- **HypnoMix Studio engine:** feed audio blocks via a lock-free ring buffer to a worker thread running the 100 Hz
  causal flux + comb + PLL, publish `(bpm, phase, locked)` atomically to the transport clock, and expose Tight /
  Relaxed, Freeze, and Record Tempo Map controls.
- **Max for Live device:** tap track audio into the same 100 Hz causal comb + PLL, drive `live_set tempo` with smooth
  clamped steps, and expose Tight / Relaxed, Freeze, and Tap Re-sync controls in the 169 px bar.

## Measured accuracy (held-out synthetic truth and open real recordings)

Measured with `python -m tests.tempo_truth` (beat and bar-line F-measure at ±70 ms, CMLt / AMLt continuity, median
per-bar tempo error, meter accuracy, free-time F, stray clicks, and runtime per minute of audio).

### Unseen synthetic held set (74 songs, including held-only `five_four`, `one_drop`, `mix_meters`)

| group | old Beat F | new Beat F | gate | old Bar F | new Bar F | gate | new Meter | new Free | speed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| drums (40) | 0.81 | **0.95** | ≥0.95 | 0.52 | **0.93** | ≥0.90 | 0.92 | 0.80 | 0.26 s/min |
| control / fixed grid (4) | 0.32 | **0.96** | ≥0.95 | 0.03 | **0.96** | ≥0.90 | 0.92 | — | 0.26 s/min |
| stereo mixes (16) | 0.91 | **0.96** | ≥0.90 | 0.64 | **0.95** | ≥0.85 | 0.96 | 0.75 | 0.26 s/min |
| solo guitar / piano / no drums (14) | 0.92 | **0.93** | ≥0.85 | 0.52 | **0.78** | ≥0.75 | 0.81 | 0.62 | 0.26 s/min |

On a 4-minute song this projects to **~1.0 s** on Apple Silicon (gate: < 15 s; memory well under 1.5 GB). Re-solving
with `solve(ev, fixes)` runs in **< 0.2 s**. Fixed-grid control songs detect `steady=True` with **0.00–0.01 BPM**
error and emit 1 DAW point.

### Openly licensed real recordings (kept outside the repository in a local cache, never shipped)

Measured on held splits of openly licensed datasets downloaded to a local cache (`HX_TEMPO_REAL`) solely for offline
evaluation:
- **Magenta Groove MIDI Dataset v1.0.0** (CC BY 4.0) — real human drummers on electronic kits (`groove` held, 19 takes:
  Beat F 0.61, Bar F 0.42; `groove2-dev`, 19 rock/soul/hip-hop/pop takes: Beat F 0.86, Bar F 0.77).
- **GuitarSet** (CC BY 4.0, Zenodo 3371780) — solo acoustic guitar played to a headphone click (`guitarset` held, 16
  takes: Beat F 0.47, AMLt 0.53; off-beat comping takes without backing audio are inherently phase-ambiguous).
- **BRID** (Brazilian Rhythms Instruments Dataset, Zenodo 14051323) — 2/4 samba percussion (`brid` held, 6 takes:
  Beat F 0.60, Bar F 0.04 because samba surdo accents beat 2).
- **Beethoven Piano Sonata Dataset v3** (Zenodo 25488518) — solo classical piano with heavy rubato (`bpsd` held, 8
  movements: Beat F 0.56, Bar F 0.32).
- **Schubert Winterreise Dataset v2.1** (CC0 / CC BY-NC-ND 3.0, Zenodo 10839767) — voice + piano measure annotations
  (`swd` held, 7 songs: Bar F 0.37).
- **Uruguayan Candombe Drumming** (Zenodo 6533068) — multi-drum ensemble annotations.

Across all real recordings, confidence calibration stays honest: beats called 0.95–1.00 sure are right 83% of the time
vs 28% for 0.30–0.50; bars called 0.70–0.85 sure are right 77% (and 0.85–0.95: 100%) vs 37% for 0.30–0.50—so ambiguous
percussion-only or syncopated takes are flagged as unsure rather than presented as confident wrong maps.

### Causal live follower (`tempo_follow.py`, synthetic dev set)
- **Tight:** median phase lag 2.6 ms, tempo-step delay 2.7 s, beat-to-beat steadiness 0.032 BPM, stop recovery 0.01 s
  (`verse_chorus` Beat F 0.93, `fermata` Beat F 0.92).
- **Relaxed:** median phase lag 11.8 ms, tempo-step delay 3.6 s, steadiness 0.023 BPM, stop recovery 0.01 s
  (`stop_middle` Beat F 0.89, `fermata` Beat F 0.89).

## For an AI agent

- These are taste tools. Offer them, do not run `--apply` unasked. Show the report and `--click` / `--unsure-click`
  preview files first.
- Say "measured" for fit, confidence, and steadiness scores; the person decides by ear.
- Written `.als`, `.ardour`, and `.rpp` files pass structural checks and offline audio verification; opening written
  sets in Live / REAPER / Studio for final ear confirmation stays the musician's step.
