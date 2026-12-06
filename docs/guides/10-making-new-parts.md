---
title: Making New Parts
subtitle: A drum, a bass, a pad, a hook, a texture or a space for your own song: made by rule, heard in the song, kept only if you like it
teaser: The Workshop tools make new material for a song from the song's own facts: its bar lines, tempo, key, chords, sections, and how your own players sit on the beat. They give you several takes to choose from as plain MIDI and audio files, print what they would make before they write anything, and never touch your session. This guide walks through a song from nothing and a song you already have, then each tool in turn.
---

# Making new parts

Most of HypnoMix finds problems. The **Workshop** tools do the other half: they make something new for a song,
from the song. A drum part that sits where your drummer sits. A bass that locks to your kick. A pad that moves
smoothly between your chords. A cloud made of your own vocal, a room for a dry part, a choir built from one voice.
Each one gives you **takes to choose from**, as files you can drag into any session and edit.

It is made **by rule**. There is no AI model in the making of a note or a sound, nothing is downloaded, no loop
or sample is bundled, and nothing leaves your computer. The same seed gives the same file, byte for byte. Where
a part has a human feel, it comes only from what was **measured in your own song** (how your drummer's snare sits,
how far your bassist leans on the beat), plus a little random scatter never larger than your players' own. Nothing
you played is quantised, and no tool invents a slow drift.

<!--toc-->

## The rules every Workshop command keeps

| rule | what it means for you |
|---|---|
| **Report first** | Run a command with no `--out` and it prints what it would make (a bar-by-bar chart, counts, the settings it used) and writes nothing. Add `--out DIR` to write. |
| **New files only** | `--out DIR` makes `DIR/<command>-1/`, then `-2`, and so on. A file is never written over, and your session and recordings are never changed. |
| **Same seed, same bytes** | `--seed N` (default 1) picks the draw, and the same seed gives the very same files, byte for byte. Audio is written as 24-bit WAV (smaller files); `--float` keeps 32-bit float instead, with the same promise. Every output has a `.prov.json` beside it with the seed, the settings and "made by rule, no AI model". |
| **Takes to choose from** | `--takes N` makes N variants (4 for a part, a texture or a choir; 1 for most effects). Nothing is better because it came first. A command that makes only one result (`feel`, `leadsheet`, `chords`) says so in one sentence if you ask for more, and so does every option a command cannot use. |
| **Locks** | `--lock 3,4,9-12` keeps those bars of the previous take written in `--out`, and makes the rest again. A bar the song does not have is refused in one sentence. |
| **One sheet** | `--sheet sheet.json` is the song's lead sheet (below). `--json` prints one JSON document instead of the text. |
| **Safe audio** | True peak at or under -1 dBTP, loudness matched to the source unless loudness is the point, exact lengths, a short fade at every cut, no feedback loop that can grow. |

Every command has `-h`, and its help is its whole manual. The same tools are on the app's **Workshop** tab
(`hypnomix app`) as cards with sliders, and the Assistant can ask for a part in plain words (see the end of this guide).

## The lead sheet, in one minute

All the tools stand on one small file, `sheet.json`, the **lead sheet**: the song's real bar lines and tempo map,
the key of each stretch, the chords of every bar with how sure the reader was, the sections and how hard each
plays, how your players sit against the grid (their *feel*), where the drums hit, and where the singer rests.

- For a song you have recorded, `hypnomix leadsheet` reads it from the recording. It also writes down what it is
  unsure of as **numbered questions**. You answer them and approve the sheet.
- For a song from nothing, `hypnomix leadsheet --new` makes it from a few typed lines: tempo, key, chords, a form.
  What you typed is taken as right, so that sheet starts approved.
- Until you approve a sheet read from a recording, a tool **refuses** to build on chords the reader was unsure of
  (add `--draft` to go ahead on what was heard, and the report says so). A sheet with no chords at all is always refused.

> Careful: a chord in the wrong bar is wrong however clearly it sounds, so the bar lines come first. If a reading
> says **CHECK THE BAR LINES FIRST**, play the click (`leadsheet --click`) over the song before you trust a single chord.
> A song with **no drums** has no beat to follow, so its bar lines come from where the chords change and new sound
> starts: give `--bpm` and they are found at exactly that tempo and marked checked (play the click at the last bar: a tempo
> a few tenths of a percent off drifts); leave it out and the tempo is a guess from 60 to 180, marked unchecked, and asked
> about. A quiet intro with only a pad does not move bar 1. A tempo that speeds up or slows down is flagged, not followed.
> `--bpm` counts quarter notes in every meter (120 BPM in 7/8 is a bar of 3.5 quarter notes, 1.75 s).

## Walk-through 1: a song from nothing

Nothing is recorded. You have a tempo, a key, four chords and a rough idea of the shape. Every command below was
run, in this order, in an empty folder.

**1. The lead sheet.** Type what you know:

```bash
hypnomix leadsheet --new "Night Drive" --bpm 92 --key "A minor" --chords "Am F C G" \
  --form "intro 4, verse 8, chorus 8, outro 4" --out lead
```

It prints the chart (24 bars, four sections with an energy for each) and writes `lead/leadsheet-1/sheet.json`.
It says plainly that nothing was measured: the feel is the **stated defaults** (every offset 0, 3 ms of white
jitter, straight), because a song from nothing has no players to measure. The chords, `Am F C G`, are one per bar
and repeat to fill the form; `"| Am . F . | C | G7 |"` puts two chords in a bar, and `.` holds the one before it.

**2. A drum part.**

```bash
hypnomix drums --sheet lead/leadsheet-1/sheet.json --style half-time --out takes
```

Four takes, each a different draw from the same style (`hypnomix drums --styles` lists them). The report draws
every piece bar by bar (`X` hard, `x` medium, `o` soft), says where the fills fall (the last two beats before each
section change: bars 4, 12, 20), and counts the notes. In `takes/drums-1/` you get `take-N.mid` (General MIDI
drum notes, editable anywhere) and `take-N-sketch.wav`, a plain synthesised sketch so you can hear it.

*Listen for:* does the half-time snare wait for beat three? Is the intro (energy 0.30) quieter than the chorus (0.85)?
Do the fills lead into the next section or interrupt it? *Limits:* the sketch is not your kit: it shows the
notes and the timing, you put them on a real drum instrument.

**3. Let the bass see the kick.** A bass locks to the kick, but this song has no recording to read a kick from, so
the sheet holds no kick hits. Run `part --role bass` now and it says so: *"the sheet holds no kick hits; each bar
plays a rhythm cell"*. To give the sheet the kicks of the drum take you chose, measure that take:

```bash
hypnomix feel takes/drums-1/take-1.mid --sheet lead/leadsheet-1/sheet.json --out lead
```

`feel` on a MIDI file writes a NEW sheet, `lead/feel-1/sheet.json`, with the take's kick, snare and hat lists in
it. (In the app's Workshop tab this happens by itself: the parts you keep are written into the sheet the next part
sees.) Be clear about what this is: the "feel" it measures here is the drum *take's*, which came from stated
defaults, not from a human player. It passes on where the kicks are, which is what the bass needs.

**4. A bass, a pad and a hook.**

```bash
hypnomix part --sheet lead/feel-1/sheet.json --role bass --out takes
hypnomix part --sheet lead/feel-1/sheet.json --role pad --voicing open --out takes
hypnomix part --sheet lead/feel-1/sheet.json --role hook --motif-seed 7 --out takes
```

One role per run, so you add instruments one at a time. Read what each report measured:

- **bass**: *"locked to the song's kick hits (39 in these bars), 85% of the bass's notes on a kick"*, with each
  take counting how many of its notes sit on a kick and how many land on a chord tone on beats 1 and 3 (all of them,
  by rule). The first note of each chord is its root.
- **pad**: the notes that two chords share are *held*, not struck again, and the report compares how far the voices
  travel at each chord change (9.2 semitones in all) against chords played in root position (18.0). That is voice leading.
- **hook**: a one-bar motif from the key's pentatonic scale and the chord tones. `--motif-seed 7` keeps the same
  motif in every take, so only its variation changes between takes. It comes back at the start of each section of the same kind (each chorus) with the same rhythm and shape, fitted to the chord and key it finds there.

*Listen for:* a bass note that sounds wrong against the chord (the report says how many are chord tones and how many
are inside the key's scale: look at the ones that are neither); a pad that lurches where it should glide; a hook
that fights the vocal (this song has no vocal yet; with one, `--avoid-vocal` keeps the hook out of the singer's phrases).

**5. Hear each, in the song.** With no recording there is no mix to put a part under, but any audio file will do
as the "song". Here the bass takes are heard over the chosen drum take's sketch:

```bash
hypnomix hear --from takes/part-1 --sheet lead/feel-1/sheet.json \
  --song takes/drums-1/take-1-sketch.wav --bars 5-8 --out hear
```

For bars 5 to 8 it builds, for every take, **four files at the same loudness**: the song alone, the song with the part,
the part alone, and the song with the part and a click on every beat. Every file starts with the same bar of click,
so you can switch between them while they play and stay in time. Open `hear/hear-1/listen.html`, or run
`hypnomix review hear/hear-1` to play A (the song alone) against B (with the part) for every take. The part sits
6 dB under the song's loudness by default (`--level`). Leave `--bars` out and it picks the stretch where the part plays
most (and the song is not at its quietest, leaning to a chorus) and says which bars and why. To hear several parts at
once, as one sketch, give them to `--parts`: `hypnomix hear --parts takes/drums-1/take-1.mid takes/part-1/take-2.mid
--sheet lead/feel-1/sheet.json --out hear`. With no song at all, leave out `--song` and the sketch is played by itself
(the part alone and the part with the click, at a fixed loudness).

*Listen for:* does bar 5 of the part land where you hear bar 5 start (the click tells you)? Is the part in time with
the drums or only near them? *Limits:* the part is a sketch, not your instrument; the loudness match is arithmetic, and
whether a part sounds right is for your ears. Nothing here was judged by ear.

**6. Land what you kept.**

```bash
hypnomix land takes/drums-1 takes/part-1 takes/part-2 takes/part-3 --sheet lead/feel-1/sheet.json --out landed
```

With no song named (and a lead sheet that names none), `land` makes the **files**: each MIDI take copied and named for a
DAW's import with the bars it belongs at in its name (`bass take 1 bars 1-24.mid`), an `import-notes.txt` that says, for
Live, REAPER and HypnoMix Studio, how to bring them in, **and a NEW REAPER project made from the lead sheet alone**, `<song name>.rpp`,
in the same `landed/land-1/` folder: its tempo, its time signature, a marker at the start of every section, and one ordinary
(not muted) track per part with its MIDI item or audio item at the right bar. Its bar lines come out within about a
millisecond of the sheet's, and `land` says how far. It is re-read through HypnoMix's own project reader before the report
says it is sound, and the same kind of project was opened once in REAPER 7.86 on a test song, never on a real one: look before you rely on it. `--to files` makes the files only.
No take was marked kept, so it landed take 1 of each and said so; `--take 2` (or `--take all`)
picks others. Run it without `--out` first and it prints exactly what it would write.

> Careful: the sketches stay behind unless you add `--sketch`. They are for listening, not for the record.

## Walk-through 2: add to a song you have

You have a finished or half-finished song: a bounce of the mix, the stems, a session. You want a new part that plays along,
or a texture made from your own audio, and you want to hear it in the song before you decide.

The commands below were run on a synthetic test song: 16 bars at 100 BPM in A minor, `Am F C G`, with drums, bass,
a pad and a sung line, made by the tests with known chords, known timing and known rests. It is clean, so real
songs will do worse. The files are `mix.wav`, `drums.wav`, `vocal.wav` and a REAPER project `Song.rpp`.

**1. Read the lead sheet from the recording.**

```bash
hypnomix leadsheet mix.wav --drums drums.wav --vocal vocal.wav --name Song --out lead
```

Give it the mix, and the drum stem and the lead vocal if you have them (`--stems DIR` takes a folder of stems; a Live
set, a REAPER project or a HypnoMix Studio session can be read too). A drum stem is the best source of the feel; the vocal says
where the singer rests. It took about five seconds here and printed this, in part:

```
16 bars, 4/4, per-bar tempo 99.8 to 100.4 BPM, 0:38 long
  bar lines: followed from the beat of the recording, and checked against the chords
16 of 16 bars hold a chord; 3 of them under 60% sure
sections: intro 1-4 (energy 0.21), verse 5-10 (energy 0.39), chorus 11-16 (energy 0.90)
feel: measured for kick (30), snare (24), hat (174); straight; the rest at the stated defaults

QUESTIONS (answer with --answer N=...; the number is this one)
  1. bar lines: the beat tracker put the last bar line 110 ms earlier than the steady tempo of the bars around it, so it was moved onto that tempo ...
  2. bars 1 to 16: A minor or C major? (the two hold the same notes, so the notes cannot settle it; the chords lean A minor)
  3. bars 2 and 14: F or F major 7? (4% to 51% sure)
  4. bar 3: C or C major 7? (21% sure)
  5. sections: intro 1-4, verse 5-10, chorus 11-16. Found from where the sound changes; the NAMES are guesses ...
```

**2. Check it.** Read the chart (`--show`), then play it back:

```bash
hypnomix leadsheet lead/leadsheet-1/sheet.json --show
hypnomix leadsheet lead/leadsheet-1/sheet.json --click --song mix.wav --out lead
```

`--click` writes `click.wav` (a click on every beat, higher on each bar line, with a bass sketch of each chord's root)
and `click-with-song.wav`, your song with the click under it. **Listen for** bar 1 landing where you hear the bar start,
then for each chord's low note sitting in the right bar. Question 1 is the reason to do it: the beat tracker's last bar line sat
110 ms away from the steady tempo of the bars around it and was moved back, and only your ears can say whether the song really
ends on a short bar. Three bars (2, 3 and 14) came back under 60 percent sure, and the chart marks each with a `?`: its first
line reads `| Am | F? | C? | G |`. Question 3 is bars 2 and 14 (F or F major 7), question 4 is bar 3 (C or C major 7). On this
test song we know the truth: the bar lines are right and all three chords are plain triads, F, C and F. How many questions you
get, and which, depends on your song: **answer the numbers your own report prints**.

> Careful: chord reading from a full mix tops out near **80 percent** in the published work, and people
> disagree with each other on the rest. On clean synthetic songs this reader got the first chord of 90 percent of the bars right
> with correct bar lines. It has not been measured on real recordings. Sevenths, suspended and slash chords, dense or
> distorted mixes and a vocal held over a chord change are less sure. **Always check the chords before you build on them.**

**3. Answer, and approve.**

```bash
hypnomix part --sheet lead/leadsheet-1/sheet.json --role bass          # refused, in one sentence
hypnomix leadsheet lead/leadsheet-1/sheet.json --answer 1=ok --answer 2=ok --answer 3=F --answer 4=C --answer 5=ok --approve --out lead
```

The first command is refused because the sheet is not approved and three bars hold chords under 60 percent sure
(*"Open the lead sheet (hypnomix leadsheet), correct the chords and approve it, or add --draft"*). The second says "ok, I
checked" to the bar lines (question 1, after the click), the key (2) and the section names (5), answers question 3 (bars 2
and 14) and question 4 (bar 3) with the real chords, and approves. **Answer every question the report lists before you say
`--approve`**: the tool will approve a sheet with questions still open, because approving is you saying you looked, and it
cannot tell that you did not. The new sheet is `lead/leadsheet-3/sheet.json` (the click run was number 2): a correction is
always a NEW sheet, and any correction makes it unapproved again until you say `--approve`. `--set "5: Am"`,
`--set "key 9-16: C major"` and `--set "section 13-20: chorus"` correct by position instead of by question.

**4. A part that plays along.** A counter-melody that plays only where the singer rests:

```bash
hypnomix part --sheet lead/leadsheet-3/sheet.json --role counter --out takes
```

The report says *"3 gaps in the singing; notes keep 0.5 beats clear of a phrase"*, and then, for each take, how many
of its notes sit wholly in a gap (all of them), how many moves are steps of a tone or less, and what share of the
notes are chord tones. The feel line is honest too: *"no measurement for lead: the stated defaults"*, because the song
has no lead instrument to measure. (The bass would have followed the song's own kick: its feel line would have read
*"measured on the song's own players: kick (28 notes ...)"*.)

**5. A texture from your own audio.** Four bars of the vocal, dissolved into grains:

```bash
hypnomix granulate vocal.wav --sheet lead/leadsheet-3/sheet.json --bars 9-12 --preset bloom --out texture
```

Four takes of 9.60 seconds, each exactly the length of bars 9 to 12, loudness matched to the source region and the
true peak held under -1 dBTP. Nothing is added that was not in your vocal.

**6. Hear them in the song.**

```bash
hypnomix hear --from takes --sheet lead/leadsheet-3/sheet.json --song mix.wav --bars 1-4 --out hear
hypnomix hear --from texture --sheet lead/leadsheet-3/sheet.json --song mix.wav --bars 9-12 --part-bar 9 --out hear
```

> Careful: an **audio** part is taken to start where the song's own audio starts, so a texture made from bars 9 to 12 has
> to be told it belongs at bar 9: `--part-bar 9`. Forget it, and the report says every bar of the part is
> `(silent)`, because the file is only 9.6 seconds long and the song's bars 9 to 12 are past its end. That is the report
> being honest, not a broken file. A MIDI part carries its own bar positions and needs no such option.

*Listen for:* a texture that sits behind the vocal rather than on top of it; a counter-melody that answers the singer
and does not step on a word; whether the count-in click and the part agree about where bar 1 is.

**7. Land it in your session.**

```bash
hypnomix land takes texture --sheet lead/leadsheet-3/sheet.json --song Song.rpp
hypnomix land takes texture --sheet lead/leadsheet-3/sheet.json --song Song.rpp --out landed
hypnomix project "Song (hypnomix land).rpp"
```

The first line only reports. It lists each part, where it goes (bars and seconds), and what it will check; its first lines
say that the new session goes **beside** your original, with the exact path. That is the one place `land` writes outside
`--out` (so your project's own file references keep working, as `fix` does it), and it is never over anything: a name
that exists gets the next free number (`Song (hypnomix land) 2.rpp`). `land` also warns when your project's time signature
or tempo is not the lead sheet's, reads a 7/8 project's bars as 3.5 quarter notes, and writes each MIDI item as whole
bars of the part, never past the end of the song. The second
writes the files into `landed/land-1/` **and**, because the song is a REAPER project, a NEW project
`Song (hypnomix land).rpp` *beside* `Song.rpp`, with one new **muted** track per part, named for the part and ending `(hypnomix)` (here `lead counter melody (hypnomix)` and
`granulate (hypnomix)`). Your
project and its tempo map are left exactly as they were: with the new tracks taken out, the new file is the original,
line for line, and `land` checks that. The audio is copied into a `hypnomix parts` folder beside it. The `project` command
then lists six tracks, the last two `MUTED`. A MIDI track has no instrument on it: put one there.

HypnoMix Studio and every other DAW get the files and `import-notes.txt`. For a Live set, give `--song Song.als` and `land` writes a
new set beside it, with a part's audio on a new switched-off audio track and a MIDI part on a switched-off clone of a
MIDI track the set already has. A set with **no MIDI track** cannot take MIDI parts: the report, before and after writing,
marks each one `[NOT in the Live set]` in its table and lists them under "Not placed" with the file that holds each
(in `landed/land-1/`) and what to do: make a MIDI track and drag each `.mid` onto it at the start of the song. The voices
of one `.mid` file (a stack's four, say) share one line, "choir voice 1-4 (one file, 4 voices)": drag that file once.

> Careful: the **Live path of `land` has not been opened in Live**. It is built the way the other tools that write a set
> build one and passes `hypnomix check`, but only Live can say it opens. The REAPER project is checked by re-reading it with
> HypnoMix's own reader (REAPER 7.86 opened the same kind of project once, on a test song). Keep your original, open the new file, and look before you rely on it.

## Which tool for which job

| you want | use | it makes |
|---|---|---|
| the song on one page, to correct and approve | `leadsheet` (with `chords` for the chords alone, `feel` for the feel alone) | a lead sheet, a chart, questions |
| the song's key, or its sections, to judge a mix | `key`, `sections` | a report only (not a sheet) |
| drums | `drums` | a drum part as MIDI takes |
| a bass, pad, chords, arp, counter-melody or hook | `part --role ...` | a pitched part as MIDI takes |
| a sound that breathes with your own drum hits | `pulse` | a gated, pumped or chopped copy of a sound (or a drone) |
| to re-cut a recording on its own hits | `chop` | a re-ordered loop, and its MIDI for a sampler |
| to dissolve a recording into a texture | `granulate` | clouds of grains |
| to play a clip of your own as an instrument | `sampler` | your clip, played by a MIDI part |
| a choir or doubles from one vocal | `stack` | separate voice files and their sum |
| to harmonies you recorded, balanced | `voices` (not Workshop) | levels |
| to line your doubles up in time | `vocalign` (not Workshop) | timing |
| a room or an echo as a new file | `reverb`, `echo` | a wet-only file, in time |
| a live reverb or delay on a track | `chain`, `automix` | stock devices in your DAW |
| a worn, lo-fi copy | `degrade` | a worn copy, same length |
| loops of your own, found and fitted | `loopbox` | a shelf, fitted loops, a starter pack |
| the best loops inside a free-played take | `loops` (not Workshop) | Session slots |
| several steps as one named sound | `recipe` | a chain of the above |
| to hear a part in the song | `hear` | four matched files per take |
| to put a kept part where you work | `land` | new files, a new track, never in place |
| to give a part your players' feel | `humanise` | the same notes, moved a little |

## Keeping it human: feel and humanise

Every generator that makes notes goes through the same shared feel layer. For each note it takes three small things
from how **your** players sat in the recording (`hypnomix feel` measures them and writes them into the sheet): the
song's swing, the instrument's own habit at that slot of the beat (the snare 8 ms behind, the hats 4 ms ahead), and a
little white jitter, never more than the song's own looseness and never more than 8 ms. Velocities follow the measured
accents, so a ghost note stays a ghost. Nothing is quantised, and there is no smooth wander.

```bash
hypnomix feel --sheet lead/leadsheet-3/sheet.json --drums drums.wav        # print how each player sits, write nothing
hypnomix humanise part.mid --sheet lead/leadsheet-3/sheet.json --out takes # give a MIDI part you made elsewhere the feel
```

`part` and `drums` already do this for what they make. `humanise` is for a MIDI part that comes from somewhere else
(typed in, or from a loop), and `--feel 0` changes nothing at all. Where nothing was measured for an instrument, it uses
small stated defaults (every offset 0, the song's own swing, 3 ms of jitter) and the report says so, in those words. So an
instrument you never measured still swings with your drums; `--swing 0` leaves a part straight, `--swing 1` puts its
off-beat eighth where the song's falls, and an instrument with a measured swing of its own keeps it.

## Chop

```bash
hypnomix chop drums.wav --sheet lead/leadsheet-3/sheet.json --bars 5-8 --chaos 30 --out chopped
```

`chop` cuts a recording at its own hits and plays the pieces in a new order **on the song's own groove**: a slice that
moves to another place takes that place's own timing. `--chaos 0` returns the original, sample for sample; low values
keep the downbeat and the backbeat where they were and vary what is between them, busiest at the end of each phrase;
at 100 almost anything may move. The report draws each take as "was" and "now" slice numbers per bar, and lists the
treatments it used (repeat, stutter, roll, reverse, dropout). Each take is `chop-take-N.wav`, a map of which slice plays
where, and `chop-take-N.mid`, one note per slice for a sampler. Source audio must start where the lead sheet's clock
starts.

*Listen for:* the groove staying yours while the pattern changes; a re-ordered sung slice that now sits on a note that
clashes with the chord (the report counts those and changes nothing). *Limits:* a slice cut from a full mix carries
everything that was playing at that moment, so chop a drum stem when you want drum slices.

## Granulate

Beyond the `bloom` preset above there are ten starting points named by what they do: `bloom`, `freeze`, `cloud`,
`octave-up`, `dust`, `swells`, `stretch`, `sparkle`, `drone` and `stutter`. A grain is a slice from 5 ms to 2 seconds, faded in
and out; the controls are size, density, where in the source it reads and how fast that point moves, pitch and pitch
spread, pan spread, and the window shape. Two are worth knowing:

- `--key-lock scale` or `chord` moves each grain so that what the source plays lands on the notes of the song's scale, or on the
  chord sounding at that moment. For one steady note (a sung note, or the one you give with `--root`) every grain lands on an allowed
  note. For a pad, a chord or a mix there is no one note, so the pitch content of the source is measured where each grain reads and
  the shift that puts most of it on the allowed notes is chosen; the report then measures the take: how much of it sits on the chord
  notes, what chance would give, and what the source itself reaches. A chord moves as one block, so it reaches the target chord only
  as far as its own shape allows, and on a full mix the lock is weak: do not expect every grain to be a chord tone.
- `--trigger kick` fires grains only in bursts on your own kick hits (`snare`, `hat` and `bar` also work).

```bash
hypnomix granulate drums.wav --sheet lead/leadsheet-3/sheet.json --preset dust --trigger kick --out dust
```

*Listen for:* grains that sound like clicks (they should not: every grain has an equal-power fade), and a key lock that makes
a held note drift between chords. *Limits:* loudness is matched to the source, then the true peak is held at or under -1 dBTP
by one gain, not a limiter; when that turns a take down the report says by how many dB. A silent source is refused. A source that
opens with a long rest (a vocal) is read from its first sound, and the report says how much silence it skipped; a take that is
silent anyway is never written. Each take fades in and out over 8 ms.

## The sampler

```bash
hypnomix sampler note.wav --clip-kind voice --root A4 --midi takes/part-1/take-1.mid \
  --sheet lead/leadsheet-3/sheet.json --out played
```

Give it a short clip of your own audio (a sung note, a pluck, a drum hit) and a MIDI part from `part` or `drums`, and it
builds an instrument from the clip and plays every note on it. It measures the clip's pitch, finds a steady stretch of a
held sound and loops it with a crossfade so a note can be as long as the part says, and makes each note by resampling
(or, for a voice, by moving it with Rubber Band so the vowel colour stays). The only sound in the output is **your clip**.
A clip with no steady pitch plays from middle C unless you give `--root`. A drum part is recognised and played differently
without being asked (not re-pitched, one hit per note). It writes `take-1.wav`, `take-1.mid` (the notes as played) and
`instrument.json`. *Listen for:* a held note that loops with no flutter, and a repeated note that does not sound like a copy
(`--round-robin 3`). *Limits:* a clip far from the note asked for is resampled and will change tone.

## Stack: a choir from one voice

```bash
hypnomix stack vocal.wav --sheet lead/leadsheet-3/sheet.json --takes 2 --out choir
```

Three modes. **choir** takes the melody out of one take (its words and vowels stay) and moves copies onto the tones of the
chord the song is playing, so one voice becomes a choir that changes chord on cue (the flat "carrier" the copies are made
from is written only with `--keep-stages`, if you want to hear it). **harmony** moves copies a diatonic interval from each note, in the key
(`--intervals 3,5,-8`). **wall** makes many slightly different doubles for a thick unison. Each voice is its own stereo
file, lined up with the take to within about 5 ms, plus a sum of the voices and their notes as MIDI. **The lead is never
touched and is not in the files.** It is the slowest tool here: about 8 seconds of work per choir take for 39 seconds of
vocal, and a take is five stereo files of the vocal's length, so a 3-minute vocal is about half a gigabyte at the default of
2 takes. For a long song give `--bars 9-16` (the chorus, say): only those bars are worked on and written, and `land` puts
them where they belong.

*Listen for:* a choir voice that holds a wrong note over a chord change (the report says what share of each voice sits
within 35 cents of a chord tone), and the vowels staying the singer's own. *Limits:* it follows one sung line at a
time, so give it a solo vocal, not a mix. Without Rubber Band the built-in fallback does not keep
formants, and the report says so. It is not `voices` (which balances harmonies you recorded) and not `vocalign` (which
times them): `stack` makes new voices.

## Reverb and echo

```bash
hypnomix reverb vocal.wav --sheet lead/leadsheet-3/sheet.json --preset vocal-space --out space
hypnomix echo vocal.wav --sheet lead/leadsheet-3/sheet.json --preset vocal-throw --out space
```

Both render the effect **alone** ("wet only", the default) into a new file, to drop on a new track or a return; `--mix`
blends it with the untouched source. `reverb` has three engines (a feedback delay network from small rooms to halls, a
dense plate, and an impulse response it makes from shaped noise, with gated, swell and reverse shapes). It also does
shimmer, freeze (hold a moment of the tail as a pad) and ducking under the source. The report gives the decay you asked for
next to the one **measured** on the engine's own response (1.50 s asked, 1.49 s measured), and where the tail ends.
`echo` sets its time in **note values through the song's tempo map**, bar by bar, so repeats stay on the beat when the tempo
moves; every pass is darker than the last; `--throw phrase` lets the send open only on the last word of each vocal phrase;
feedback is capped below 1 with a soft limiter.

Use these when you want a space **as a file** in time with the song. When you want a live reverb or delay on a track in your
DAW, use the chains HypnoMix already builds from the DAW's own devices (`chain`, `automix`, `duck`). For REAPER there are also
real-time versions, below.

*Listen for:* a tail that ends before the next phrase needs the room; repeats that sit in the groove rather than on top of it.
*Limits:* a reverb measured at the right decay is not a reverb that suits the song. That is for your ears.

## Degrade

```bash
hypnomix degrade drums.wav --preset worn-cassette --out wear
```

Clean audio made to sound worn, in signal-flow order, each stage its own switch: a slow-print trick, pump, tape-style
saturation, wow and flutter, tone (lost highs, a head bump), a band limit, dropouts, bit and sample-rate crush, a narrower
image, and beds of hiss, hum and crackle. Six starting points: `worn-cassette`, `blown-tape`, `dusty-record`, `thin-radio`,
`crushed-low-bit` and `slowed-print`. `--amount` scales every stage together; `--wet` blends with the source;
`--protect 3,4,9-12` keeps those bars clean. The output is exactly the length of the source and level-matched to it. The
wobble is a few steady sine curves, so the report can say the timing moves **at most 0.63 ms either way**; there is no random drift. The dropouts are
random on purpose, because a dropout on the grid sounds programmed. *Limits:* it makes a lo-fi copy, not a model of any machine.

## Pulse

```bash
hypnomix pulse pad.wav --sheet lead/leadsheet-3/sheet.json --preset pump-pad --out pulsed
hypnomix pulse --sheet lead/leadsheet-3/sheet.json --out drone
```

`pulse` makes a sound breathe with **your own drums**, so everything stays in sync. It builds a control curve from the
sheet's kick, snare and hat hits, each at the time it was *played* (grid position plus its measured offset), and uses it three
ways: **gate** (the sound speaks only on the hits), **pump** (it ducks on every hit and swells back) and **chop** (a tremolo-chop on
the song's grid and swing). With no file it makes a drone from the song's key: root and fifth only, moving by slow steady sine
curves. `--feed-notes` also writes the pattern as MIDI for an instrument. It is not `drums` (which writes drum notes) and not `part`
(which writes pitched notes that follow chords): `pulse` shapes the level of a sound you give it. It is **not**
loudness-matched, because gating and pumping change loudness on purpose.

## The loop shelf

```bash
hypnomix loopbox index "My loops/"
hypnomix loopbox search --role drums --fits lead/leadsheet-3/sheet.json
hypnomix loopbox fit LOOP.wav --sheet lead/leadsheet-3/sheet.json --bars 9-16 --out fitted
hypnomix loopbox make --sheet lead/leadsheet-3/sheet.json --bars 1-4 --out loops
hypnomix loopbox from mix.wav --sheet lead/leadsheet-3/sheet.json --out cut
```

A local shelf of **your own** loops and one-shots (it holds a memory of them, not copies). `index` reads a folder
(whether each is a loop or a one-shot, its bars and tempo candidates, its key, its role, its loudness). `search` filters, and with `--fits`
ranks by how well each fits the song, with the reason in words. `fit` stretches a loop to the song's tempo, moves it to the
key, and writes a one-repeat file and a placed file that lines up with your mix sample for sample. `make` is a starter pack
for someone with no loops: drums, bass, chord and arpeggio loops made by HypnoMix's own synth from the song's tempo, key and
chords, each an exact whole number of bars that wraps without a seam (in 4/4, 3/4, 6/8, 5/4, 7/8 and 12/8; another meter gets no drum
loops and the report says why). Nothing is downloaded or bundled. `from` cuts the clean
repeats out of your own song, per section, on the bar lines. It is not `loops`, which looks inside a take
played without a click and lines the best loops up in Live's Session slots.

The shelf is the one thing Workshop keeps outside `--out`: `loopbox/shelf.json` under the HypnoMix home, or the file you name with
`--shelf PATH`. `index` writes it (`--dry-run` writes nothing); `make` and `from` add what they wrote with `--out` (`--no-remember`
keeps them off); with no `--out` and no `index`, nothing is written anywhere.

*Limits:* tempo and key of a loop are *readings*, with candidates; a file that is some bars and then a tail is read from its
onsets and says so. Whether a loop is a good one is for you.

## Recipes

```bash
hypnomix recipe list
hypnomix recipe carrier-choir vocal.wav --sheet lead/leadsheet-3/sheet.json
hypnomix recipe carrier-choir vocal.wav --sheet lead/leadsheet-3/sheet.json --set choir.voices=7 --set hall.decay=5 --out sounds
```

A sound is rarely one tool: a choir that follows the chords is a stack of voices and a long hall. A **recipe** is that chain
written down as data, with starting settings, a plain sentence for each step and the knobs worth trying. Sixteen are listed
(a choir from one voice, a frozen swell into each chorus, glitch percussion from your own drums, a kick-gated drone, a
loop from worn tape, five- and seven-step loops against the bar, tape-stop fills, and more). With no `--out` it prints the plan
and an estimate of the time; with `--out` it runs every step through the tool's own command and writes each step's output in a
folder of its own, so any step can be kept or used as the start of something else. A recipe is a place to start, not an answer.

## Real-time effects in REAPER

The three textures also exist as effects that run while you play: `hypnomix_grain` (a granulator on the last 8 seconds
of what comes in), `hypnomix_echo` (a delay in note values of the host tempo) and `hypnomix_reverb` (a feedback delay
network). They are plain JSFX files in the HypnoMix folder under `reaper/jsfx`; copy them into the `hypnomix` folder in REAPER's
Effects folder and add them from the FX window. They have the same controls and starting values as `granulate`, `echo` and
`reverb`, made by rule, with bounded memory and sliders that are safe at both ends. They do **not** read the lead sheet
(no swing from your drums, no key lock, no throws on the last word of a phrase). Their arithmetic was checked by running the same
code translated to C; they have not been judged by ear, and the check is not REAPER. Read the wiki article on them before relying on one.

## Asking the Assistant

In the app's Assistant tab (your own key, or a model on your own computer) you can ask for a part in plain words: "a slow
bass under the chorus". The Assistant reads a one-page text summary of the song (bars, key, sections, chords, how your players
sit, where the vocal sings: no audio, no notes), writes a small **part request**, and shows you a plain plan. Only when you click
does it call the rule-based tools to make takes. **The model chooses and tunes the settings; the rules write every note.** The same
request works from a terminal (it is run as a module, not as a `hypnomix` command):

```bash
python -m hypnomix.create.askpart --sheet lead/leadsheet-3/sheet.json --summary
python -m hypnomix.create.askpart --sheet lead/leadsheet-3/sheet.json --request '{"role": "bass", "sections": ["chorus"], "density": 0.3}'
```

The request is checked against the settings of the tool that will make the part: a value out of range is brought into range and
said; a setting the tool does not have is dropped and said; a request that cannot be understood is refused in one sentence.
Asking for a bass "behind the beat" from a tool whose timing comes only from your song's measured feel is reported as not
possible, not faked.

## How long it takes

Wall-clock on one laptop with other jobs running, so read them as upper bounds. The audio is the 39-second test song; the
parts are 32 bars at 92 BPM. Takes are 4 unless noted.

| command | time |
|---|---|
| `leadsheet` read from a mix, a drum stem and a vocal (39 s) | 5.7 s |
| `chords` from the mix alone | 3.8 s |
| `feel` from a drum stem | 0.9 s |
| `drums`, 4 takes with sketches, 32 bars | 8.1 s |
| `part` (bass, pad or hook), 4 takes, 32 bars | 1.2 to 1.4 s |
| `hear`, 4 takes, 8 bars | 5.2 s |
| `granulate`, 4 takes of the whole 39 s | 2.8 s |
| `chop`, 4 takes of the whole 39 s | 4.4 s |
| `sampler`, one rendering | 3.5 s |
| `reverb`, `echo`, `degrade`, `pulse` (39 s, one take each; pulse 4) | 3.3, 2.6, 3.8, 2.7 s |
| `stack`, one choir take (39 s) | 8.3 s |
| `loopbox from` the mix | 1.7 s |
| `recipe worn-loop` (two steps, one take) | 9.0 s |
| `land` | 0.1 s |

## What was checked, and what was not

Everything here was **checked by measurement** on synthetic songs with known chords, sections, timing and rests: note counts,
chord tones, ranges, positions against the bar lines, lengths to the sample, loudness, true peak, that a locked bar is
unchanged, that the same seed gives the same file. **Nothing was judged by ear.** Whether a part sounds good is for your ears alone:
listen, keep what you like, ignore the rest.

- Chord reading is about 80 percent on clean pop harmony and **must be checked**. It has not been measured on real recordings.
- Sketches are plain synthesised sounds so you can hear notes and timing. **They are not your instrument.**
- The Live path of `land` has not been opened in Live. No new tool has been run on real songs yet.
- A song from nothing has no players, so its feel is the stated defaults, and every report says so.
