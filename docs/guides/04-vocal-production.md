---
title: Vocal Production
subtitle: Tuning, harmony balance, comp edges, hiss, breaths and esses, without losing the singer
---

# The voice first

Vocals carry the song, and listeners hear every flaw in them. HypnoMix's vocal tools share one idea:
**fix what distracts, keep what's human.** Every tool is gentle by default, changes only the moments that need
it, and leaves the rest of the take bit for bit as it was.

<!--toc-->

## The usual order

| step | tool | why this order |
|---|---|---|
| 1. clean the raw takes | `dehiss`, `prep` | noise first: every later step measures cleaner audio |
| 2. pick and comp | `takes`, then comp in Live | choose the performance before polishing it |
| 3. check the comp's edges | `edges` | a fade that eats the first "s" of a word |
| 4. tune | `tune` | gentle, note by note, chord-checked |
| 5. align the stack | `vocalign`, `alignset` | see guide 3 |
| 6. balance the harmonies | `voices`, `cliplevel` | levels, once timing and pitch are settled |
| 7. polish | `deess`, `breaths` | the last details, on the finished parts |

## Clean the takes: dehiss

```bash
hypnomix dehiss "Lead Vox.wav" --reduce 12 --gate 18 --report
```

Two gentle stages. A spectral reduction learns the hiss from the quietest moments and lowers only the
frequencies sitting at hiss level, by at most `--reduce` dB, smoothed so it never sounds watery. Then a
look-ahead gate fades the gaps by `--gate` dB, opening 20 ms before each note and closing slowly so tails
decay naturally (it has a 150 ms hold, so soft tails can't make it chatter). Use `--gate 0` to keep a room
sound you like. Run it on raw takes, before clip gain.

## Choose the best take: takes

```bash
hypnomix takes "Take 1.wav" "Take 2.wav" "Take 3.wav" --bpm 92 --section-bars 4
hypnomix takes "Take 1" "Take 2" --comp-into "Song.als" --out "Song (comp).als" --pick 2=Take1 --apply
```

Scores each take section by section on clipping (a hard fail), noise and hum, pitch, timing (with `--bpm`) and
level consistency, and writes a comp list: the best take for each section. All takes must start at the same
point. `--no-pitch` for drums, strummed chords and pads.

With `--comp-into SET.als`, `takes` plans a comp track from the take tracks you name in the set: clip edits on your own
take clips (never rendered copies), with 10 ms crossfades moved off word-initial consonants and switches on the set's bar
lines (its own time signature) unless a phrase crosses them. A looped take clip that wraps is refused. Dry run by default; add `--apply` to write the NEW set (numbered, so an
earlier comp is never replaced, with the take tracks switched off so only the comp plays), and `--pick SECTION=TAKE` to override any section.

## Comp edges: edges

When you comp in Live, a clip fade or a clip start can cut off the first consonant of a word: the "s" of
"say", the "t" of "time". `edges` finds them.

Each take is rendered with its edges opened and compared with the comp as it plays. A consonant the comp plays
6 dB or more down is flagged, but only where the comp carries on with the word right after it (adding the
consonant where the comp leaves the word out would leave a stray "s"). The fixes, in order of preference:

1. shorten the fade that eats it
2. move the clip start to 10 ms before the consonant
3. move a comp switch later, when another take sings the consonant across it

Each fix is checked again, then compared by render. It is undone if the peak rises more than 2.5 dB beyond what
it restores (two takes doubling). The fixes are clip edits on **your** comp, never a rendered replacement. It
runs as part of the first pass (the clips group).

## Tuning: tune

```bash
hypnomix tune "Lead.wav" "Lead (tuned).wav" --ref "Song mix.wav" --chords "Song instrumental.wav" --key "A minor"
hypnomix tune "Lead.wav" --report-only --ref "Song mix.wav"      # just measure
```

How it stays natural:

- **The song's own tuning.** The reference pitch is measured from the mix, not assumed to be A=440 (one test song sat at A=435.4 Hz).
- **Only each note's centre moves.** Vibrato, scoops, slides and breath stay as sung.
- **Extremely gentle by default.** `--amount 0.35` (how far), notes within 20 cents untouched (`--tolerance`), notes further than 25 cents off (`--max`) left alone unless the chord or key under them confirms where they belong (then up to 45 cents, `--confirmed-max`): no note becomes another note.
- **The harmony under the note picks the target.** With `--chords INSTRUMENTAL.wav` (or the chord file a scan makes), HypnoMix reads a chord and a key for every half bar of the song, each with how sure it is (`hypnomix harmony` shows the timeline). A note goes to a chord tone first, then to a note of the section's key, then simply to the nearest semitone. When the nearest note clashes with a clearly heard chord (or is out of a clearly heard key) while the other neighbour fits, it is left as sung and marked ASK. Where neither the chord nor the key is heard clearly it is left as sung and marked UNCLEAR: never a guess. `--targets nearest` is the rule from before (nearest semitone plus the plain chord check).
- **Short notes keep their pitch.** Passing notes, ornaments and runs shorter than 0.15 s are not moved (SHORT in the report); a note between 0.15 and 0.4 s gets half to all of the pull, a longer one all of it. Short notes are heard less exactly and carry the singer's style. `--ornament 0 --full-length 0` moves every note the same, as before.
- **Undecidable notes are flagged**, not changed: a note sung halfway between two pitches that neither the key nor the guide can settle.
- **The chord under every note is checked.** A note whose nearest semitone clashes with the chord while the other neighbour fits it (B sung sharp over a C chord: C was probably meant) is left as sung and marked ASK, with the chord and a suggestion. Answer with `--note-answer 0:15.32=C`. Tuning without a chord source is refused unless you pass `--no-chord-check`.
- **Only the stretches with a moved note are replaced** (about 0.1 s past each end). Everything else is the original take, bit for bit.
- **A note is measured where it has settled.** Its pitch is the middle of the part where the pitch holds still (vibrato averaged out), not the scoop into it or the fall off it, so a note that slides up into tune is not called flat. How long and how steady that settled part is decides how far the measurement is trusted: a note with less than about 0.05 s of settled pitch is listed as `UNSURE` and left alone, one with 0.05 to 0.15 s is moved part of the way (the report says how much), and a longer steady note gets the whole move. A blip of the pitch tracker an octave off for under 80 ms is folded back before notes are found.
- **Corrections are smooth.** Each one glides in and out over about 80 ms (an S-curve, never a step; up to 160 ms for a 50 cent move). Moved notes that follow each other within 0.2 s stay shifted across the gap, so the pitch does not jump back to the sung pitch for a moment between them. Each shifted stretch is joined to the take where its waveform lies on the original's, so a join has no click, level dip or pitch jump, and the shifted audio gets the original's loudness shape back, so a bow attack or consonant stays as sharp as it was. Lining up both ends of a correction can change its pitch by a cent or two (never more than half the move or 8 cents); the note report says so on its `timing:` line, and says if a join could not be lined up.
- **What a big move still costs.** A full-strength move of 40 cents or more is a real shift: the glide into it is audible as a quick slide when the note next to it stays as sung, and very fast level changes inside the note can differ by a decibel or two. The gentle default (at most 25 cents, 35% of the way) keeps both below what you can hear.

| option | for |
|---|---|
| `--guide LEAD.wav` | harmony notes near a quarter-tone settle toward a consonant interval with the lead |
| `--scales KEY.json` | songs that change key: per-section scales from `hypnomix key --sections` |
| `--drift 0.5` | also flatten slow drift inside long notes; vibrato stays |
| `--bpm 92` | the tempo, so the harmony is read per half bar (otherwise per half second) |
| `--targets nearest` | the target rule before December 2026: nearest semitone, plain chord check |
| `--ornament 0 --full-length 0` | move short notes too, all by the same amount |
| `--confirmed-max 0` | flag every note further than `--max`, even when the harmony confirms its target |

**Did it stay natural?** Every run ends with a `naturalness:` line in the note report: for the moved notes, how far
they were from the target before and after, and how much of their vibrato (depth and rate), jitter (the tiny
fast irregularity of a real voice), drift and slides survived (100% = as sung), how far the voice colour moved
(the formant envelope, in dB: under 1 dB is the same voice), and the worst level dip and click at any join. Check
any two versions of a take yourself with `hypnomix naturalness BEFORE.wav AFTER.wav`. How the natural mode works
and what it learned from the commercial editors: [Natural pitch correction](../PITCH.md).

From a Live set, the first pass tunes the take files under a track's comp clips and points those clips at the
tuned takes in the new set: your comp stays your own clips, natively in Live.

**When the scan asks about the key.** If two scales fit some bars equally well, the review asks one question,
for example "in bars 17-52, is the note F or F#?". Answer it and tune by section:

```bash
hypnomix fix "scan folder" --approve tune-Lead --key sections --answer "F#" --out "Song (tuned).als"
```

Each part of a take is tuned in the scale of the section it is heard in. Not sure of the answer? Look at the
song's own MIDI parts in those bars: if the bass and keys play F# and never F, it is F#. Leave the question
unanswered and the disputed notes stay exactly as sung. A single key works too: `--key "G major"`.

> Tip: on a real harmony, tune took the median from 25 to 6 cents off, and notes within ±15 cents from 30% to
> 83%, with syllable timing unchanged.

## Harmony balance: voices

Harmonies should support the lead, not compete with it. `voices` balances a stack around the part **you**
choose, and only turns parts down where they actually sing together.

```bash
hypnomix voices "stems/"                                  # first: it lists the parts and asks
hypnomix voices "stems/" --anchor lead --tame              # the suggested setting
hypnomix voices --set "Song.als" --apply-set "Song (voices).als" --tame
```

| choice | options |
|---|---|
| which part leads | `--anchor lead`, `lowest`, `highest`, or a track name; it is never turned down |
| which way to reduce | `--reduce above`, `below`, `both` |
| how much per step | `--above-db`, `--below-db` (0, 1, 1.5, 3, 4.5, 6 or any value), `--spread ladder` or `flat` |
| stated spacing | `--root-step 4 --upper-step 5.5`, saved as your default with `voices --confirm` |

The suggested `--tame` keeps harmonies a little under the lead (at least 1.5 dB) and brings down only a part
that is more than 1.5 dB louder than the part below it. With `--set` it measures each part **after** its
track's compressors and fader and writes the spacing as volume automation, so it lands exactly. Nothing is
turned down by default: the scan asks first.

`cliplevel` handles the opposite problem: a clip of a lower harmony sitting more than 4 dB under the rest of its
track. It offers clip-gain raises up to the track's usual level, never closer than 1.5 dB to the lead.

## Level line to line: vocallevel

Does the vocal stay at an even level from one lyric line to the next, and do the upper harmonies sit just under
the melody? `vocallevel` checks both, line by line (a line is one phrase of the whole vocal stack, any part
singing, so a line only the harmonies sing counts too; `--lines-from TRACK` takes the lines from one track). The first
pass runs it for you; run it again before every final export, because restored comps, re-tuned notes and fader
moves made since the scan can change it.

```bash
hypnomix vocallevel "Song.als" --heard "solo exports/"              # each vocal track exported solo, as heard
hypnomix vocallevel "Song.als" --renders "renders/" --melody "Harmony low"
hypnomix vocallevel "Song.als" --heard "solo exports/" --apply "Song (levels).als"
hypnomix vocallevel "Song/Song.ardour" --heard "solo exports/" --engine          # HypnoMix Studio: into the open session
hypnomix vocallevel "Song/Song.ardour" --heard "solo exports/" --apply "Song (levels).ardour"
```

In **HypnoMix Studio** the same moves become automation: each upper part's trims on its **trim** (at most 4 dB), the
line evening on the vocal group's bus fader when that bus carries only vocals (else on each vocal track's fader),
every change one S-curve of about 1.2 s, never steeper than 7 dB/s, and no point more than 3 dB (a trim 4 dB) from
the lane's original line: the line as it was before HypnoMix first wrote to it, kept in the session's folder
(`hypnomix-original-lines.json`), so later writes and drags measure from the same line and never add up past it.
`--engine` writes them into the session open in
HypnoMix Studio (a single undo step for each track and control; the session shows as unsaved until you save it); `--apply NAME.ardour`
writes a new snapshot beside the session. A fader or trim that already plays automation is left alone and listed, and
so is one whose level is not known (a fader at -inf: 0 dB is never assumed).

| check | what it flags |
|---|---|
| upper | a part pitched above the melody that is louder than the melody minus 1.5 dB on a line (`--upper-under`); parts below the melody are never flagged, and lines where the melody is silent or more than 6 dB under its usual level are skipped (the harmonies carry them) |
| jump | a line where the whole stack (every part summed, as heard) is 1.5 dB or more louder or quieter than the lines around it (`--jump`) |

`--melody` names the part the others are measured against: the lead as heard. If the track called "Lead" is
turned well down and a lower harmony carries the tune, name that harmony. `--heard` (solo exports) measures what
you actually hear; `--renders` is a quicker first look, and differences read larger because track compressors
aren't applied.

`--apply` writes the fixes as volume automation on a **new** set: each upper part lowered on the lines where it
is over, then the stack's lines evened out on the vocal group's volume. The automation is always gentle:

- every change is a smooth S-curve about 1.2 s long (a raised-cosine shape, a point every 0.1 s), centred in the
  gap between lines, so two close lines blend instead of stepping; the output reports the steepest move in dB/s
- a line ends up at most 3 dB either way from where it was (its original level), and an upper part at most 4 dB
  below its original level on a line; a bigger gap is
  reported as "capped" for you to check by ear (it's usually an arrangement choice or a comp problem)
- a group that also holds non-vocal tracks (say strings filed in a "Vocals" group) is never automated, since the
  strings would ride every vocal line; the line evening goes on each vocal track instead
- existing automation is kept and offset, and the song's last two lines are never raised (`--keep-ending`),
  because an ending that dies away is usually on purpose

### In REAPER

The same checks, report and `--apply` on a REAPER project:

```bash
hypnomix vocallevel "Song.rpp"                                       # measured from the project itself
hypnomix vocallevel "Song.rpp" --heard "solo renders/"               # each vocal track rendered solo, as heard
hypnomix vocallevel "Song.rpp" --apply "Song (levels).rpp"
```

With neither `--heard` nor `--renders`, HypnoMix renders each vocal track from the project (items, takes and
fades, no plug-ins) and applies what REAPER does to its level after that: the track's fader and volume envelopes
(followed the way REAPER plays a fader-scaled envelope) and those of every folder above it. The vocal tracks are
the ones whose names say vocal (Lead Vocal, Harmony, Backing, Vox ...), or `--tracks`. Plug-ins are not
modelled, so treat that as a first look and measure `--heard` solo renders before the final render.

`--apply` writes the same gentle moves as points on the tracks' volume envelopes in a **new** project (the
original is never written): the upper trims on each upper part, the line evening on the melody's folder when
that folder holds only vocals (else on each vocal track). A track with no volume envelope gets one that starts
at 0 dB, so its fader is left alone; an envelope you drew is kept and scaled, never replaced, and its points far
from every change are left exactly as they are. A track whose envelope is, or would go, above +6 dB where it
changes is refused and listed: make that change by hand. `--apply` and `--json` never write over a file: an
existing name, the original under any spelling of its name, or a folder that does not exist is refused in one
sentence. The new project
then gets the same structure check as `fix` and is measured again. The scan of a REAPER project runs this check
too when the project has two or more vocal tracks (with one vocal track, run `vocallevel` yourself). It is checked
by unit tests on synthetic projects, and on 2026-11-26 the envelopes it wrote were opened in REAPER 7.86 on a
two-track test project and read back (106 points, all within +-3 dB; written before the 2026-11-27 change that leaves untouched points as they are and refuses hot envelopes, which is unit-tested only). It has not been run on a real song and has
not been judged by ear, so open the new project and listen before you rely on it.

## Polish: deess and breaths

```bash
hypnomix deess "Lead (tuned).wav" --amount 0.7 --max-db 8
hypnomix breaths "Lead (tuned).wav" --reduce 8
```

**deess** learns where this voice's "s" lives (it centres its band on that voice's own sibilance peak), finds
each "s" as a short burst louder than the body of the voice, and turns down **only that band, only during that
"s"**, by at most `--max-db`. Everywhere else the audio is bit-identical, and the report lists every "s" it
touched.

**breaths** finds breaths between phrases and turns each down by `--reduce` dB with short fades inside the
breath. Not removed: no breaths at all sounds robotic. A breath is 150-900 ms of sound that is quieter than the
singing, has no pitch, and is airier than that singer's own voice, so it works on dark microphones too. A short
"s" or "f" straight after a word is left alone. Use it on vocals only (a drum track gives false breaths), run
`--report` first, and listen: if a word's start or end got quieter, lower `--reduce` or skip that file.

Both take `--report` to analyse without writing anything, and neither ever overwrites its input.

## Clips recorded on different days: clipmatch

```bash
hypnomix clipmatch --als "Song.als" --track "Lead Vox"            # report only
hypnomix clipmatch --als "Song.als" --track "Lead Vox" --apply    # sets Clip Gain in the open set
hypnomix clipmatch --project "Song.rpp" --track "Lead Vox" --apply "Song (matched).rpp"  # REAPER or HypnoMix Studio (.ardour)
```

Matches loudness while the part is sounding (not over the silence between phrases) and reports tone
differences as EQ Eight moves: a low shelf for proximity effect, a high shelf for an off-axis or distant mic.

Read the report before `--apply`. On a real comp it proposed up to +12 dB for clips recorded quietly, and a
quiet clip brings its hiss up with it: the report says how far the noise floors differ. Skip the clips that are
quiet on purpose, and clean the noisy ones first. `--apply` sets the gains in the set that is open in Live
(checked in Live 12); nothing is saved until you save.

## Vocal numbers to remember

| what | target |
|---|---|
| recording peaks (24-bit) | -12 to -6 dBFS |
| noise floor between phrases | below -60 dBFS |
| tuning: leave alone within | 20 cents |
| tuning: never move more than | 25 cents |
| stack timing: one voice / natural double | under 10 ms / 20–40 ms |
| harmonies under the lead | at least 1.5 dB |
| breaths turned down | about 8 dB, never removed |
