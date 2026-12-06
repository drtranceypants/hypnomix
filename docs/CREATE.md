# Workshop: the developer and agent reference

The Workshop tools make new material (parts, textures, spaces) for a song, from the song's own facts. This page is for
people who change the code and for agents that drive it. If you want to *use* the tools, read
the guide, `docs/guides/10-making-new-parts.md`, first; if you are an agent, read the `create-parts` skill and the
Workshop rules in `AGENTS.md` as well.

Everything is in the package `hypnomix/create/`. Each command is a module with `main(argv=None)`, and its
module docstring is its help (`hypnomix <command> -h` prints it). `python -m hypnomix.cli` lists the commands.

## The rules (a tool that breaks one is a bug)

1. **Report first.** With no `--out`, a command prints what it would make and writes nothing. The same code path
   runs; the write calls only record what they would have written.
2. **New files only.** `--out DIR` makes `DIR/<command>-<n>/` (n is the first number not in use). A file that
   exists is never replaced (`CreateError`). Nothing is written in place, ever: not a session, not a recording, not a sheet.
   The one documented exception to "only inside `--out`" is `land`: the new REAPER project or Live set goes BESIDE the original
   (the project's own file references keep working, the way `fix` does it), with a numbered name when one exists, and its report
   and help say so in their first lines, with the exact path.
3. **Same seed, same bytes.** A result is a function of (lead sheet, parameters, seed, take). Nothing depends on the
   clock except the date in the manifest and the provenance files.
4. **Made by rule.** No neural model, no model weights, no downloaded or bundled loop or sample. Every output
   says so in its `.prov.json` ("made by rule, no AI model"). New dependencies: none (numpy, scipy, soundfile, librosa,
   numba and pyloudnorm are available; Rubber Band is an optional command-line program HypnoMix already uses;
   MIDI files are written by `smf.py`, there is no MIDI library).
5. **Human feel comes only from the song.** Timing offsets, swing and velocity habits are the lead sheet's *measured*
   feel (per instrument, per slot of the beat), plus a little **white** jitter whose standard deviation is capped at the
   song's own looseness (and at 8 ms). Never quantise a part the person played. **Never generate correlated timing
   drift** (1/f, fractional noise, autoregressive): a patent covers it, and `rng.py` deliberately has no such function.
   Wow and flutter are a few steady sines with seeded phases. Without a measured feel use the small stated defaults
   (every offset 0, 3 ms of jitter, velocity spread 8, and the song's own swing: `feel.song_swing`, straight when none is known)
   and say so in the report. An instrument nobody measured still swings with the drums; one with a measured swing keeps its own.
6. **Audio safety, for every engine.** True peak at or under -1 dBTP; loudness matched to the source unless loudness is
   the point (a gate, a pump, a delay's repeats); feedback loop gain capped below 1 with a soft limiter; exact output
   lengths (to the sample); short equal-power fades at every cut; deterministic.
7. **Say what was measured and what was not.** A report ends with "checked by measurement ... nothing was judged by
   ear". A sketch is labelled a sketch. A tool never says a result sounds good.
8. **Naming.** Commands, options, presets, help text, articles, comments and tests never name a paid product, a
   plug-in brand, a hardware product, a distributor or an artist (not even "inspired by"). Describe what a thing does
   ("a choir that follows the chords", "worn tape"). No song titles, no person's name, no absolute path from one computer in any committed file.

## The lead sheet (`sheet.json`, schema version 1)

One JSON file every tool reads. It holds what a musician would write down, plus how the song's own players sit
against the grid. For an existing song it is **read** from the recording and **corrected by the person** (`approved`
says they looked); for a new song it is **made** from a form (`sheet.new_sheet`). It is a plain dict: read it, change
a copy, save it with `sheet.save` (atomic, never over a file by default). `sheet.py`'s module docstring is the exact
schema; this is its shape.

| key | holds |
|---|---|
| `version` | `1` |
| `name` | the song's name |
| `source` | `{kind, path, mix, stems: {role: path}}`; `kind` is `als`, `rpp`, `ardour`, `audio` or `new` |
| `meter` | `[numerator, denominator]`; each bar also carries its own `beats` |
| `time` | `{kind, bpm, points: [[beat, bpm]...], bar_times: [seconds of every bar line, one more than there are bars], start_sec}`: the tempo map (see `sheet.timemap`); `kind` is `constant`, `points` or `bars` |
| `bars` | `[{n (from 1), beat0, t0, t1 (seconds), beats, grid ("16", "8t", "16t" or "mixed"), section (id), energy (0-1), key {tonic 0-11, mode, conf, name}, chords [chord...]}]` |
| a chord | `{tw (start in twelfths of a beat from the bar start), len_tw, label ("Am", "C/E"), root_pc, quality, bass_pc, pcs, conf (0-1), alts [{label, conf}], source}` (`root_pc` null is "no chord", `N.C.`) |
| `sections` | `[{id, name, bar0, bar1 (inclusive), n_bars, energy (0-1), chorus_like, ...}]` |
| `feel` | `{roles: {role: {slot_offset_ms [12 or 16], swing, jitter_ms, vel_template, vel_spread, n, ...}}, swing, looseness_ms, source, source_quality}`; `source_quality` is `measured`, `partial` or `default` |
| `hits` | `{kick: [hit...], snare: [...], hat: [...], other: [...]}`; a hit is `{beat, strength (0-1), offset_ms (+ = late), conf}`; `beat` is the grid position it belongs to |
| `vocal` | `{known: bool, phrases: [{beat0, beat1, pitch_lo, pitch_hi, conf}], gaps: [{beat0, beat1}]}` |
| `existing_roles` | `{role: {tracks: [names], midi_lo, midi_hi}}`: what the song already has, so a new part complements it |
| `approved` | true once the person has checked it (a sheet from `new_sheet` is approved: they typed it) |
| `approval` | `{content_hash}`: what the approval covered (chords, keys, sections, bar lines); a file changed by hand afterwards is reported |
| `questions` | what the reader was unsure of: text, or `{text, bars}`; answered ones leave the sheet; `--approve` does not check that none are left (it records the person's word), so a caller answers or asks about every one first |
| `leadsheet` | how it was made: `{made_by, how: [...], notes: [...], answers: [...], edits: [...]}` |

**Time is in beats.** Music is stored in beats (quarter notes), never in seconds; the tempo map turns beats into seconds,
including a tempo that moves. **Expressive offsets are in milliseconds** and are turned into beats with the *local* tempo
(`TimeMap.ms_to_beats`). **Bars are numbered from 1**, the way the chart prints them and the way `--lock` is typed.

**The grid.** Generators work on 12 slots per beat (a sixteenth is 3, a triplet eighth is 4), converted to float beats only
after humanising. A role's feel is indexed by slot (12 slots of a beat, or 16 sixteenths of a 4-beat bar).

**Which bar is a note in?** One answer everywhere (`notes.bar_of`): the bar of its **intended position**. A note the feel layer
moved carries the slot it was made for (`Note.grid`), so a downbeat played 2 ms early is still bar 3's downbeat; a note read back
from a MIDI file has no slot, so it is in the bar it starts in, except that a start shortly before a bar line is that line's bar.
"Shortly" is a stretch of time, not of beats: 45 ms at the bar's own tempo (`sheet.grid` knows each bar's seconds; a grid made
with `BarGrid(..., sec_per_beat=...)` or `.follow_tempo(timemap)` does too), never under 0.06 beat and never over 0.125 beat, so
a bass played 30 ms early is on its downbeat at 170 BPM (0.085 beat) as well as at 100 BPM. Locking (`keep_locked_bars`), `in_bars`, the charts (`out.preview` prints `C5@1`, never "beat 4.998 of the bar before")
and the lengths of a landed part (`notes.last_bar`) all use it. **A part never runs past the end of the sheet's last bar**:
`Run.write_mid` (through `Run.clip`) drops what starts at or after the end and cuts what runs over it.

**Readiness.** `sheet.require_ready(sheet, draft=False, min_conf=0.6, need_chords=True)` ends with one plain sentence
(`CreateError`) when the sheet has no chord at all (whatever `draft` says), or is not approved and has chords under
`min_conf` (unless `draft=True`, which returns the warnings to print). Every generator calls it, through
`Run.load_sheet`. A tool that never reads chords passes `need_chords=False`.

## The foundation (`hypnomix/create/`)

| module | what it gives you |
|---|---|
| `__init__.py` | `CreateError` (a `SystemExit` carrying one plain sentence: a tool just lets it end the command), `SCHEMA_VERSION`, `BACKEND` ("made by rule, no AI model"), `version()` |
| `params.py` | `Param(default, min, max, step, kind, help, choices, unit)` and the `PARAMS` / `PRESETS` tables: one declaration feeds the command line, the app's sliders and the Assistant. `add_args`, `resolve` (out-of-range values are clipped and *reported*, never ignored), `describe`, `check_tables` (every tool's tests call it), `from_dict` |
| `notes.py` | `Note(start_beat, length_beat, pitch, vel, chan, tag, grid)`, `Part(name, role, notes, meta)`, the 12-slot grid, `BarGrid`, `deoverlap`, the lock helper (it keeps the notes of locked bars), `bar_of`, `beat_in_bar`, `in_bars`, `last_bar`, `clip_parts`, `merge`, `notes_hash`, `pitch_name`, `midi_pitch` |
| `timemap.py` | `TimeMap`: `sec`, `beat`, `bpm_at`, `bar_sec`, `ms_to_beats`, `tempo_events`; constructors `constant`, `from_points`, `from_steps`, `from_bar_times`, `from_reaper_tempo`, `from_source` (a `.als`, a `.rpp` with its tempo points and its meter, a HypnoMix Studio session or an audio file); `sheet.timemap(sheet)` |
| `smf.py` | a hand-written Standard MIDI File writer and reader: `write_smf`, `read_smf`, `smf_bytes`, `check_notes`. Drums on channel 10; a note-off sorts before a note-on at one tick; refuses to replace a file |
| `sheet.py` | the lead sheet: `new_sheet`, `load`, `save`, `validate`, `readiness`, `require_ready`, `timemap`, `chord_at`, `chord_spans`, `key_at`, `scale_pcs`, `section_of`, `energy_at`, `hits`, `gaps`, `feel_role`, `feel_offset_ms`, `jitter_cap_ms`, `swung`, `chart`, and the chord parser (`parse_chord`, `parse_chords_text`, `parse_form`, `parse_key`) |
| `rng.py` | `rng(seed, take, bar, role)`: one random stream per (seed, take, bar, role), so one bar can be re-rolled while the others stay (the basis of `--lock`). `jitter_ms` draws **white** jitter. Never seed with `seed + i` |
| `synth.py` | audition **sketches** of a `Part` (drums, bass, pad, keys, pluck, lead, voice), made by HypnoMix from nothing: `render_part`, `render_parts`, `click`, `mix_over`. Label them "a sketch, not your instrument" |
| `audio.py` | `load` / `save` (the one audio writer: 24-bit PCM by default, 32-bit float with `--float`, a float file's header clock set to zero so the bytes repeat; a new file only; refuses peaks above 0 dBFS unless told), `place` (fractional sample placement with equal-power fades), `loudness_match`, `true_peak_db` (8x oversampled), `peak_guard`, `finish`, `bars_to_samples`, `stretch_to`, `pitch_shift` (Rubber Band, else a lower-quality fallback: `engine_note()` says which), `onset_slices`, feedback helpers |
| `out.py` | the standard verbs: `parser`, `common_args`, `Run`, `preview`, `parse_lock`, `mark_kept`, `load_manifest` (below) |
| `feel.py`, `humanise.py` | the shared feel layer: `feel.measure` / `analyse` measure a recording or MIDI; `humanise.apply(part, sheet, amounts, seed)` gives a generated part that feel (swing, the instrument's slot habit, white jitter, measured velocity accents) and logs every move |
| `chords.py` | chord reading (`read_chords`, bar lines checked against the chords, `grid_fit`; with no drums, `comb_grid` finds the bar lines from where the chords change and new sound starts, and bar 1 is the last line at or before the first sound) and correction (`apply_sets`, `edit_bar`) |
| `leadsheet.py` | reading a song into a sheet, `--new`, `--set`, `--answer`, `--approve`, `--click`, the chart and the questions |
| `data/` | `drum_styles.json`, `rhythm_cells.json`, `recipes.json`: data the tools read, never audio |

### The standard verbs (`out.py`)

Every Workshop command has these options (`out.parser(command, __doc__, PARAMS, PRESETS, takes=4)` adds them and the
tool's own, and makes the module docstring the help):

| option | meaning |
|---|---|
| `--out DIR` | write NEW files in `DIR/<command>-<n>/`; without it, report only |
| `--seed N` | the random seed (default 1). Refused by the readers and measurers (`chords`, `feel`, `leadsheet`, `hear`, `land`): nothing in them is random |
| `--takes N` | how many variants (the tool's default: 4 for generators, 1 for effects and readers; at most 16). Always a count: `hear` names its folder `--from` |
| `--lock BARS` | bars kept from the previous take written in `--out`, like `3,4,9-12`. A tool that takes `--lock` MUST call `run.need_lock_source()`; `finish()` warns if it never did |
| `--json` | print one JSON document instead of the text report (a failed command prints `{"ok": false, "error": ...}`) |
| `--sheet PATH` | the lead sheet |
| `--draft` | go ahead on a sheet that is not approved and holds doubtful chords (the report says so). Given with no `--sheet`, the report says it changed nothing |
| `--float` | write audio as 32-bit float; the default is 24-bit PCM. Either way the same input gives the same bytes |
| `--preset NAME` | the tool's starting point; anything you set yourself wins over it |

**A command declares which of these it cannot use.** `out.parser(command, __doc__, PARAMS, PRESETS, unused=("takes", "lock"))`
(or a dict `{"takes": "its own reason"}`; the table `out.UNUSED` holds the commands that do not say so themselves) leaves them out
of the command's `-h`, and giving one ends the command, the same way on every command, with one plain sentence:
`hypnomix feel takes no --takes: it makes one measurement, so there is nothing to choose between` (a command with no reason of its own gets the
generic "it makes one result ..."; `hear`, `land`, `chords`, `feel` and `leadsheet` refuse `--seed`, and `chords`, `feel`, `leadsheet` and `land` refuse `--takes`). Asking for the default is not refused.
The `Run` object: `Run.from_args(command, args, params)`, then `load_sheet(required=True, need_chords=True)`,
`timemap()`, `take_numbers()`, `say(text)`, `warn(text)`, `write_mid / write_wav / write_text / write_json(name, ..., take=n, **detail)`
(each returns the Path written, or None when report-only, records the file in the take, and writes its `.prov.json`),
`previous()` / `previous_parts()` (for `--lock`), `check_bars`, `use_sheet`, `summary`, and `finish()`, which prints the report
(or JSON) and writes `manifest.json`.

**Provenance and manifest.** Beside every output `NAME` there is `NAME.prov.json`: command (`hypnomix drums`, the real command),
version, parameters, seed, take,
lead-sheet hash, `"made by rule, no AI model"`, the date and the output's hash. `manifest.json` in the run folder lists the tool,
version, parameters, seed, lock and every take with its files, their hashes and a `kept` flag that the person (or the app)
sets with `out.mark_kept(folder, takes)`. It is the one place a Workshop file is rewritten (the earlier manifest is kept as
`manifest.json.bak`).

### A tool in thirty lines

```python
"""HypnoMix mytool: what it makes, in plain words. (This docstring IS the help: usage, what it reads, what it writes, what it never does.)"""
from hypnomix.create import out, params, rng, sheet as S
from hypnomix.create.notes import Note, Part

PARAMS = {"density": params.Param(0.5, 0.0, 1.0, 0.05, "float", "how busy the part is (0 sparse, 1 busy)")}
PRESETS = {"sparse": {"density": 0.2, "_desc": "few notes"}}

def main(argv=None):
    ap = out.parser("mytool", __doc__, PARAMS, PRESETS)
    a = ap.parse_args(argv)
    values = params.resolve(a, PARAMS, PRESETS)
    run = out.Run.from_args("mytool", a, values)
    sheet = run.load_sheet()                       # validated; refuses an unapproved sheet with doubtful chords unless --draft
    tm = run.timemap()
    for take in run.take_numbers():
        g = rng.rng(run.seed, take, 0, "mytool")   # one stream per (seed, take, bar, role)
        part = make_part(sheet, values, g)
        run.say(out.preview([part], S.grid(sheet), sheet=sheet))
        run.write_mid(f"take-{take}.mid", [part], tm, take=take, notes=len(part.notes))
    return run.finish()
```

## The tools

| command | module | reads | writes (with `--out`) |
|---|---|---|---|
| `chords` | `chords.py` | a recording, stems, a set, a MIDI file, a typed chart | a sheet with chords, `chords.txt`, `chords.json` |
| `feel` | `feel.py` | drums, a mix, stems or MIDI, and the sheet | `feel.json`, a new `sheet.json` with the feel and the hit lists, `feel.txt` |
| `humanise` | `humanise.py` | a MIDI file, the sheet or a `feel.json` | `take-N.mid`, `take-N-changes.txt` |
| `leadsheet` | `leadsheet.py` | a recording, a set, a project, or typed lines | `sheet.json`, `leadsheet.txt`, `click.wav`, `click-with-song.wav` |
| `drums` | `drums.py` | the sheet (or a tempo, bars and form) | `take-N.mid`, `take-N-sketch.wav` |
| `part` | `part.py` | the sheet | `take-N.mid`, `take-N-sketch.wav` (roles: bass, pad, comp, arp, counter, hook) |
| `pulse` | `pulse.py` | a sound (or none), the sheet's hits | `NAME-pulse-takeN.wav`, `.pattern.json`, optional `.mid` and `.envelope.wav` |
| `hear` | `hear.py`, `takefiles.py` | a part, several parts together (`--parts`) or a tool's run folder (`--from`), the sheet, the song's mix (else the sum of the sheet's stems, else none) | `hear-N/ab/` (four matched files per take, or two with no song, `ab.json`), `findings.json`, `scan.json`, `listen.html`; default bars: where the part plays most, leaning to a chorus, never the song's quietest stretch when it plays elsewhere |
| `land` | `land.py`, `takefiles.py`, `project/rpp_midi.py` | take folders or files, the sheet, a session | the parts as files, `import-notes.txt`; a new `.rpp` / `.als` BESIDE the original (the one documented exception to "only inside `--out`"; a numbered name when one exists; the parts it cannot place are listed, never dropped quietly); with a sheet and no song, a NEW `<song>.rpp` in the run folder |
| `loopbox` | `loopbox.py` | folders of loops, a song, the sheet | fitted and made loops, and the shelf: the one file Workshop keeps outside `--out` (`loopbox/shelf.json` under the HypnoMix home, or `--shelf PATH`), written only by `index` and by `make`/`from` with `--out` |
| `chop` | `chop.py` | a recording, the sheet | `chop-take-N.wav`, `.map.json`, `.mid`, `chop-slices.json`, `chop-source.wav` |
| `granulate` | `granulate.py` | a recording | `take-N.wav` (read from where the source has sound; a silent take is never written) |
| `sampler` | `sampler.py` | a clip, a MIDI part, the sheet | `take-N.wav`, `take-N.mid`, `instrument.json` |
| `reverb`, `echo` | `reverb.py`, `echo.py` | a recording, the sheet | `NAME-reverb-takeN.wav` / `NAME-echo-takeN.wav`, events |
| `degrade` | `degrade.py` | a recording | `NAME-degraded-takeN.wav`, events |
| `stack` | `stack.py` | a vocal take, the sheet | 2 takes by default (5 stereo files each): the voices, the sum, a plan, notes as MIDI; the stages (the carrier) only with `--keep-stages`; `--bars` works on only those bars |
| `recipe` | `recipe.py`, `data/recipes.json` | an input, the sheet | one folder per step, the result, a plan |
| `askpart` | `askpart.py` | the sheet, a request (JSON) | takes from `drums` / `part` / `pulse`, `request.json` |

`askpart` is not in the command list: it is the module behind the Assistant's `make_part` tool (`python -m hypnomix.create.askpart`).
It takes the same standard options (its sketches follow `--float` like every tool's audio).
`hypnomix/app/create_api.py` and `hypnomix/app/create.js` are the Workshop tab; `hypnomix/reaper/jsfx/` holds three real-time
versions of the textures (`hypnomix_grain`, `hypnomix_echo`, `hypnomix_reverb`), which do not read the sheet.

## Adding a tool

1. **The module** `hypnomix/create/<name>.py` with `main(argv=None)`, a module docstring that is the help (usage; what it reads; what
   it writes; what it never does; what was checked), `PARAMS` and `PRESETS` tables, and the structure in the thirty lines above.
   Generate from `(sheet, values, seed, take)` through `rng.rng`, humanise through the shared feel layer, never quantise, never add drift.
   `-h` must stay under half a second: import a heavy library (scipy.signal, scipy.ndimage, librosa) with
   `sps = lazy_module("scipy.signal")` (from `hypnomix.create`) or inside the function that uses it, never at the top of the file
   (`tests/test_create_foundation.py` checks it). Declare the standard options the command cannot use with `unused=(...)`.
2. **Safety:** finish audio with `audio.finish` or the engine's own guard (true peak at or under -1 dBTP, loudness matched
   unless loudness is the point, exact length, fades at cuts). If the tool takes `--lock`, call `run.need_lock_source()`.
3. **Register it** in `hypnomix/cli.py` (`GROUPS`, the "Workshop" group): name, module, one-line description. Do not name a product.
4. **The wiki article** `hypnomix/app/wiki/articles/30-<name>.html` (group "Workshop"), naming the command as `<code>name</code>`.
   `tests/test_wiki.py` enforces that every command has one.
5. **Tests** `tests/test_create_<name>.py` on the shared synthetic song (`tests/create_fixtures.py`, below): no audio files in the
   repository, audio built in a temp folder; call `params.check_tables(PARAMS, PRESETS)`; test determinism (same seed, same bytes), report-only writes
   nothing, `--out` refuses an existing file, `--lock`, the true peak and the exact length.
6. **Overviews:** README (the chores table and "What's in the box"), GUIDE.md, `docs/guides/10-making-new-parts.md`, AGENTS.md ("Commands by job" and
   "Which tool for which job"), `docs/ROADMAP.md`, the wiki's chores and features articles, and the teacher chapter if it teaches something new.
7. **The app and the Assistant (optional):** a card in `CARDS` in `hypnomix/app/create_api.py`; a role in `askpart.py` if it is a part.

## The shared test song

`tests/create_fixtures.py` builds ONE synthetic song with known ground truth, for every Workshop tool's tests:

```python
from tests import create_fixtures as F
s = F.song(bars=16, bpm=100.0, key="A minor", chords="Am F C G", offsets_ms={"snare": 8.0}, jitter_ms=2.0)
s.mix, s.stems            # float32 (samples, 2) at s.sr; the stems add up to the mix exactly
s.sheet                   # a READY lead sheet: approved, with measured feel, hits, vocal phrases and gaps
s.truth                   # the facts: chords per bar, sections, drum hits with their played offsets, the sung notes and rests
s.write_wavs(folder); s.write_rpp(folder); s.write_als(folder)
```

The drums are rendered from MIDI with **known** per-instrument offsets, swing and jitter, so a test can check that a tool
measured them back (`feel`), or that a generated part sits within a stated number of milliseconds of a kick.

## For agents

Build or load the lead sheet first. Show the person the chart and its questions. Never generate on an unapproved sheet without
saying so (`--draft` says so in the report: repeat it). Always offer `hear` before `land`. Report first, then `--out`. A take is an
option, not an answer: several takes, a short list of what to listen for at which bars, and the person chooses. Say what was
measured and that nothing was judged by ear. The `create-parts` skill has the whole procedure.

## Checked where

All of it is checked by measurement on synthetic songs with known chords, sections, feel and rests. Nothing was judged by ear;
chord reading has not been measured on real recordings (about 80 percent is the best published figure for major and minor chords from a
full mix); the Live path of `land` has not been opened in Live; the three REAPER effects were checked as text and by running
the same arithmetic translated to C, not inside REAPER; no Workshop tool has been run on a real song yet.
