---
title: Timing, Tempo & Motion
subtitle: Tidy what distracts, keep the groove, and keep long loops alive
---

# A grid is a tool, not a target

Players push choruses, lay back in verses and never hit two 16ths the same way. That is most of why a
recording feels alive. The tools here tidy what distracts and leave the rest. **Nothing here snaps a
performance to a grid.**

<!--toc-->

## Which tool for which job

| you have | you want | tool |
|---|---|---|
| a band recording with a few hits that stick out | only those hits fixed | `timing` (part of the first pass) |
| a clip placed a few ms late, an overdub sitting behind the band, a take that slowly drifts, vocal parts that wander apart | that clip moved part of the way back | `timing --clips` (part of the first pass) |
| a take played to a click, a bit loose | it tighter overall, still human | `tighten` |
| a looped clip where one pass is off | to fix only that pass | `unroll`, or `timing --unroll-loops` |
| a take played without a click | its tempo, bar by bar | `tempomap --click` |
| | the take on Live's steady grid | `tempomap --conform` |
| | Live's grid following the take | `tempomap --follow` |
| | the best loops in it | `loops` |
| a finished song on a rigid click | it to breathe between sections | `breathe` |
| loops that repeat for minutes | variety | `variations`, `colour`, `borrow`, `motion` |

## Fix only what sticks out: timing

```bash
hypnomix timing "Song.als" --track Drums --track Bass --track "Gtr L"
hypnomix timing "Song.als" --track Drums --track Bass --apply "Song (timing).als"
```

1. **It finds the song's own grid first**, bar by bar: straight 16ths, 8th- or 16th-note triplets, or a mix.
   A triplet is never nudged onto a 16th.
2. **It measures the band's own looseness** and flags only clear outliers. Downbeats are held tightest, 16ths loosest.
3. **The low end comes first.** Drums are the reference (compared only with other drums or the grid, never
   pulled toward the band). Bass is checked against the drums on every beat and moved 70% toward them.
4. **It fixes in passes:** drums first, then the bass against the corrected drums, then everything else
   against the band as it now is.

| slot | tolerance | moved |
|---|---|---|
| downbeat | 2.0 × the song's looseness (at least 12 ms) | 80% |
| beat | 2.5 × (at least 20 ms) | 60% |
| 8th upbeat | 3.0 × (at least 30 ms) | 40% |
| 16th | 3.5 × (at least 40 ms) | 30% |

Each fix is a few warp markers around the hit: one on the hit, moved part of the way, and one on each
neighbour holding it, so only that small stretch of audio moves. Drag or delete any of them in Live. MIDI
notes move too; a note in a looped clip moves only if it is off the same way on every pass, and one that is
identical on every pass is marked as probably a programmed feel. Melodic parts (guitar, keys, strings) get
only clear outliers, as optional items, moved at most 30% and 15 ms.

## Whole clips that sit out of time: timing --clips

Songs made track by track pick up a different kind of problem from a single flammed hit: a whole clip placed a few
milliseconds late, a later overdub that sits behind the band, a take that slowly slides out of time, or
harmony parts that wander apart. The first-pass scan looks for these too (`--no-clip-timing` turns that check off).

```bash
hypnomix timing "Song.als" --clips --vocal "Lead" --vocal "Harmony 1" --vocal "Harmony 2"
hypnomix timing "Song.als" --clips --vocal "Lead" --apply "Song (timing).als" --ids timing-clip-1,timing-clip-3
```

1. **Each clip is measured against the band.** A clip (or an 8-second stretch of a long one) is slid a little
   either way against everything else that plays, and the offset where the starts of notes line up best is its
   place in the band. A fit that is not clear gives no answer: the check says nothing rather than guessing.
2. **A player's usual feel is kept.** Someone who always plays 15 ms behind the band is laying back, not making a
   mistake. The usual offset of each track is taken out first, and a clip is only flagged when it is out of place
   against its OWN player's other clips (at least 20 ms, and well beyond that player's normal scatter). A track with
   fewer than three measurable clips has nothing to compare against, so a clip there is only offered as an option.
3. **Vocal stacks are judged against their own middle.** Each vocal part is measured against the other vocal parts
   (every pair, then the middle part), never against one lead, and a part is nudged toward that middle, not onto
   any one voice.
4. **The fix moves the clip, never the hits.** A displaced clip moves 60% of the way back (50% in a vocal stack,
   40% for an option), at most 50 ms; the timing inside it stays exactly as played. A clip that slides is cut at
   its quiet gaps into a few pieces and each piece is moved to where the slide puts it; with no quiet gap it is
   reported to fix by hand. Where a moved clip would overlap its neighbour, its edge is trimmed (at most 80 ms).
   The same take pasted several times is one finding that moves every copy.

Every finding says why in one line ("this clip sits 38 ms behind the rest of the vocal stack compared with the
player's other 48 clips; this player usually sits 7 ms behind and that is kept"), and `hypnomix ab` plays the track
with the clip where it is and where the fix would put it, next to the parts it was measured against. The fix is
written to a new set beside the original, so the original is the way back.

## Tighter, on request: tighten

```bash
hypnomix tighten "Song.als" --track "Rhythm Gtr" --strength 0.5 --preview "tight.wav"
hypnomix tighten "Song.als" --track "Rhythm Gtr" --strength 0.5 --apply "Song (tight).als"
```

A partial quantise for one take: hits within `--keep-within` ms stay put, the rest move `--strength` of the
way (0.1 to 0.9, default 0.5). It refuses a full snap. Listen to the preview with and without the click first.

## One pass of a loop: unroll

A looped clip plays the same audio every pass, so a nudge would move every pass. `unroll` turns the loop into
one copy per pass, checks they play sample for sample the same, and then only the copy holding the outlier is
nudged.

## No click? Map it: tempomap and loops

```bash
hypnomix tempomap "Song.wav" --click "check.wav" --unsure-click "unsure.wav"   # listen first
hypnomix tempomap "Song.als" --follow --apply "Song (follow).als"              # whole Live set (or --track / --guide)
hypnomix tempomap "Song.als" --track Drums --conform --preview "conformed.wav" --apply "Song (grid).als"
hypnomix tempomap "Song/Song.ardour" --follow --engine                         # HypnoMix Studio: tempo + meter changes
hypnomix tempomap "Song.rpp" --follow --apply "Song (follow).rpp"              # REAPER: tempo ramps + meter markers
hypnomix tempomap "Song.wav" --live --feel tight --json "live.json"            # causal live-follow test
hypnomix loops "Song.als" --track Drums --apply "Song (loops).als"
```

1. **Check the map by ear first.** `--click` plays the detected beats over the song (high ping on bar lines, silent in
   free time), and `--unsure-click` writes a short clip of only the low-confidence spots. If a section is half/double
   time or a bar line sits on the wrong beat, correct it with `--bpm`, `--half`, `--double`, `--downbeat SECONDS`,
   `--meter N/D`, or `--fixes JSON` (re-solves in well under a second; pins never move).
2. **Whole songs, meters, and free time.** Works on a single mix, a single take, or a multitrack Live, Studio, or
   REAPER project (weighting tracks by rhythm automatically, or led by `--guide TRACK`). Detects meter changes
   (4/4, 3/4, 6/8, 5/4, 7/8, 2/4 odd bars, pickups), holds tempo across free-time passages and silences without
   inventing beats, and writes a single exact tempo (to 0.01 BPM) for songs already on a fixed grid.
3. **Then choose.** `--follow` (the default when applying) leaves your playing untouched and makes the DAW grid follow
   it in Live `.als`, HypnoMix Studio `.ardour` / `--engine`, or REAPER `.rpp` (including meter changes and gradual
   ramps). `--conform` warps or stretches one take onto a steady grid (`--track NAME`).
4. **loops** offers the steadiest, best-joining 1, 2, 4 and 8 bar loops (never crossing a free-time passage), grouped
   by groove, in empty Session or Studio cue slots.

## Let it breathe: breathe

```bash
hypnomix breathe "Song.als" --mix "Song mix.wav" --preview "breathing.wav"
```

What a band does without thinking: a percent or two faster into the big sections, a little slower in the quiet
ones, a glide between (at most -2% to +2.5%). Hear it on your bounce first.

> Careful: unwarped clips don't follow a tempo change, so breathe lists them and writes nothing unless you pass
> `--warp-clips`. The song's length changes, so anything cut to the old audio (a video) will no longer line up.
> Run `tighten` and `variations` before breathe, not after: they need a constant tempo.

In **HypnoMix Studio** (`--sections` or `--mix`; `--engine` or `--apply NAME.ardour`) each glide becomes a tempo ramp.
Audio keeps its time there when the tempo changes, so only the bar grid and MIDI breathe, not the recording: a
session with audio needs `--grid-only` to say that is what you want.

## Keep long loops alive

Eight bars repeating for two minutes feel static. Four sources of variety, all offered **switched off** or as
review items. Nothing plays until you turn it on.

### variations: takes you never used

```bash
hypnomix variations "Song.als"
```

Finds parts that repeat the same whole-bar loop and unused material that fits: other stretches of the same
recording, and other takes of the part in the project's `Samples/Recorded` that the set no longer uses. Each
gets a new track next to it, with the same devices, switched off. Turn it on to hear it; delete it to undo.

### colour: a different sound for the repeat

```bash
hypnomix colour "Song.als" --part Pad
hypnomix colour "Song.als" --plan          # the proposals as findings for the review
```

Measures every part section by section (tone in six bands, notes per bar) and finds where a part, and the whole mix,
sounds like an earlier section. There it proposes a colour (`--family width|grit|space|movement|octave`, or the one
the measurements suggest) as a chain of Live's own devices on a switched-off copy of the part, holding only those bars,
with a four-bar before / after clip. `--max`, `--per-part`, `--amount` and `--static` (how close counts as "the same",
2 dB) are yours to set. Nothing is added unless you pick a number: `--apply "Song (colour).als" --ids colour-1` (close the
set in Live first). A REAPER project works the same way (`--apply "Song (colour).rpp"`), with a chain of REAPER's stock
JSFX effects; HypnoMix Studio sessions are not written yet. The clip "after" is a model of the chain, so listen in Live: the written set
passes HypnoMix's structural check and has not yet been opened in Live, and `colour` has not yet been run on a real song.

If you saved the list of plug-ins you have (`hypnomix plugins --save`, see `docs/PLUGINS.md`), a proposal also names the
installed free plug-ins that suit its kind of colour, as things to try by hand. HypnoMix never writes a third-party
plug-in into a project: the chain it writes is always Live's or REAPER's own effects.

### borrow: from the song's original project

```bash
hypnomix borrow "Song (remix).als" --mix "Song mix.wav" --plan
```

Clips the song's first project had and the rework dropped (MIDI and audio, Arrangement or Session), each for a
section it fits. MIDI loops are offered only where their notes fit the section's scale, nudged as a whole so
the first note lands with the song's downbeats.

### motion: effect moves in your own style

```bash
hypnomix motion --learn "Finished Song.als" "Another.als"       # once: your moves, lengths and depths
hypnomix motion "Song.als" --mix "Song mix.wav" --plan
```

| move | where | what it writes |
|---|---|---|
| riser | into a bigger section | filter opens, reverb builds; snaps back on the one |
| dip | inside a repetitive section | a slow low-pass down and back up |
| drift | across 32+ bars | the filter wanders, a point every 16 bars |
| swell | second half of a section | a reverb send stepped up bar by bar |
| throw | phrase ends | a delay send up for the last beat |
| outro | the last section | the reverb rises to the end |
| stutter | transitions and turnarounds | the last 2 beats of a drum clip re-triggered: 8ths, then 16ths |
| gate | transitions and turnarounds | a rhythmic volume chop for the last bar |
| dropout | into a drop | drums or bass silent for the last beat, then hit the one |

Fine controls go in the decision note: `bars=`, `depth=`, `dB=`, `every=`, `beats=`, `pattern=`, `track=`.
It never writes where you already automated that control, and never edits comped clips.

In **HypnoMix Studio** motion offers the sweeps (riser, dip, drift) on the filter plug-ins the session already has, in
octaves from where each filter sits, and writes the ones you pick (`--ids`) as plug-in automation: `--engine` into the
open session, or `--apply NAME.ardour`. A bus's filter is preferred, since one sweep moves the whole group, but never a
bus, a group's bus or the master that carries a track that is not a vocal: moving its plug-in would move those tracks
too, so motion skips it, names each bus it skipped and why, and sweeps the next filter instead (a bus of vocals only,
else a track's). Throws and send swells are left to you there: a throw is far steeper than the smooth-automation rules
allow for a level.

## Limits worth knowing

- `tighten`, `variations` and `alignset` assume one tempo; `timing` (and `timing --clips`) assumes a constant tempo and 4/4.
- Every set these tools write passes HypnoMix's structural check. Open it in Live and listen before keeping it.
