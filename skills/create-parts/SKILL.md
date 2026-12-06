---
name: create-parts
description: Make new parts, textures and spaces for a person's own song with HypnoMix's Workshop tools: a drum, bass, pad, chord, arpeggio, counter-melody or hook as MIDI takes, a texture from their own audio, a choir built from one vocal, a reverb or an echo in time with the song, a worn lo-fi copy, loops, and several of these as a recipe. Everything is made by rule from the song's lead sheet (no AI model writes a note or a sound), report first, as new files only. Use when someone wants a new part for a song, "something to play along", a texture or a choir from their own vocal, a drum or bass for a song started from a few chords, or to hear a part in their song before they keep it.
---

# Workshop parts: new material from the person's own song

You offer; they choose. Every Workshop command **prints what it would make and writes nothing** until you add
`--out DIR`; `--out` writes NEW files in `DIR/<command>-<n>/` and never over a file. The notes and sounds are made by
rule from the song's facts (its bars, tempo, key, chords, sections, and how its own players sit against the grid), so
the same seed gives the same file. Say that plainly if asked "is this AI?": a model never writes a note. Details:
`docs/guides/10-making-new-parts.md` (for the person) and `docs/CREATE.md` (for you).

Read `hypnomix prefs` first, as in every job. Take a taste call (how busy, how loose, which sound) to the person.

## 1. The lead sheet comes first

Every tool stands on one file, the **lead sheet** (`sheet.json`). Build or load it before anything else.

| the person has | run |
|---|---|
| a song, recorded | `hypnomix leadsheet mix.wav --drums drums.wav --vocal vocal.wav --name "Song" --out lead` (also takes `--stems DIR`, a Live set, a REAPER project, a HypnoMix Studio session) |
| only an idea | `hypnomix leadsheet --new "Name" --bpm 92 --key "A minor" --chords "Am F C G" --form "intro 4, verse 8, chorus 8" --out lead` |
| a sheet already | use it; `hypnomix leadsheet SHEET --show` prints it |

1. **Show the person the chart and its numbered questions** (`--show`). Read them aloud in plain words: which bars
   are unsure, which key, whether the section names are right. Do not answer them yourself.
2. If the report says **CHECK THE BAR LINES FIRST**, or the song's beat is steady and the chords look shifted, make the
   click (`hypnomix leadsheet SHEET --click --song mix.wav --out lead`) and ask them to play `click-with-song.wav`: does
   bar 1 land where they hear the bar start, and does each chord's low note sit in the right bar? A chord in the wrong
   bar is wrong however clearly it sounds.
3. Record their answers: `--answer 2=F --answer 3=ok`, `--set "5: Am"`, `--set "key 9-16: C major"`, `--set "section 13-20: chorus"`.
   Each correction is a NEW sheet and makes it unapproved again. When they say they have checked it: `--approve`.
   Approve only after every numbered question has an answer (`ok` is an answer): the tool will approve a sheet with
   questions still open, and then no tool downstream will stop at them.
4. **Never generate on an unapproved sheet without saying so.** A tool refuses an unapproved sheet that holds chords
   it was unsure of; `--draft` goes ahead on what was heard. If they ask for `--draft`, say it in the report line and
   again with the takes. A sheet with no chords at all is always refused: run `hypnomix chords` first.
5. A song from nothing has no players, so its feel is the stated defaults (every offset 0, 3 ms of jitter). Say so.

Chord reading is **about 80 percent right on clean pop harmony** and has not been measured on real recordings.
Tell them to check the chords, every time.

## 2. Choose the tool

| the job | the tool | notes |
|---|---|---|
| drums | `drums --sheet S --style NAME` (`--styles` lists them; `--around` adds only what their own drums leave free) | |
| bass, pad, chords, arpeggio, counter-melody, hook | `part --sheet S --role bass\|pad\|comp\|arp\|counter\|hook` | one role per run; bass locks to the sheet's kick hits |
| a sound that breathes with their drums | `pulse` | shapes a sound's level; `drums` and `part` write notes |
| re-cut a recording on its own hits | `chop` | `--chaos 0..100` is the main control |
| a texture from their own audio | `granulate` | ten presets; `--key-lock`, `--trigger kick` |
| their own clip as an instrument | `sampler CLIP --midi take.mid` | the only sound is their clip |
| a choir, harmonies or doubles from one vocal | `stack` | not `voices` (balances harmonies they recorded) or `vocalign` (times them) |
| a space as a file, in time | `reverb`, `echo` | not `chain` / `automix` (devices in their DAW) |
| a worn copy | `degrade` | |
| loops | `loopbox index\|search\|fit\|make\|from` | not `loops` (loops inside a free-played take) |
| several steps as one sound | `recipe list`, then `recipe NAME INPUT --sheet S` | |
| give a MIDI part their feel | `humanise` | `part` and `drums` already do it |
| the song's key or sections, to judge a mix | `key`, `sections` | reports, not a lead sheet |

The same tools are on the app's Workshop tab, and the Assistant can ask for a part (`make_part`: `summary`, then `plan`,
then say the plan to the person, then `make`; the model tunes the settings and the rules write every note).

## 3. Report first, then write

1. Run with no `--out`. Show the chart and the report's own lines (what it followed, what it measured, what it could not).
2. Ask before writing: how many takes, which bars, anything to change. Then `--out takes`.
3. Several takes are options, not answers. Keep bars they like with `--lock 3,4,9-12` and re-roll the rest; a new
   `--seed` is a different draw. `--motif-seed` keeps a hook's motif.
4. **One kind of change per pass, then listen.** If they reject the same fix twice, stop and ask what they are hearing.

## 4. Always offer `hear` before `land`

`hypnomix hear --from TAKES_FOLDER --sheet S --song mix.wav --bars 9-16 --out hear` builds, for every take, the song alone, the
song with the part, the part alone and the song with the part and a click, all at the same loudness, each starting with the same
bar of click. Then `hypnomix review hear/hear-1` or open `listen.html`. Tell them what to listen for and at which bars: does the
part land where they hear the bar start, does it sit with the kick, does it stay out of the singer's way?

- A MIDI part is played by a plain **sketch** synth: the notes and the timing, **not their instrument**. Say it.
- An audio part made with `--bars` (`granulate`, `chop`) starts where you asked, so give `hear` `--part-bar N`; without it every
  bar of the part reports `(silent)`, which is the report being honest.
- A song with no recording can be heard against any audio file (`--song` the drum take's sketch, say).

## 5. Land only what they kept

`hypnomix land TAKE... --sheet S --song SESSION` prints exactly what it would write. Then `--out DIR`: the parts as files with
the bar each belongs at, `import-notes.txt`, and for a REAPER project a NEW `Song (hypnomix land).rpp` BESIDE the original with one
muted track per part; for a Live set a new `.als` beside it. Your song is never changed. Say what has and has not been checked:

- the **Live path has not been opened in Live**: tell them to keep the original, open the new set, and look;
- the REAPER project is checked by HypnoMix re-reading it (REAPER 7.86 opened the same kind of project once, on a test song);
- HypnoMix Studio and every other DAW get the files and the import notes only;
- never start or save anything in Live without asking, and never `land` into a session they have open and unsaved.

## 6. Rules that stay

- Never quantise a part the person played. Feel comes only from the song's measured feel plus white jitter capped at its own
  looseness. Never add a smooth timing drift (a patent covers it).
- Never write in place; never overwrite; nothing leaves the computer.
- Do not name paid products, plug-in brands, hardware, distributors or artists in anything you write into the repository.
- **You measured; you did not listen.** Say "checked by measurement" and that nothing was judged by ear. Do not say a part
  sounds good. Their ears overrule every number.
