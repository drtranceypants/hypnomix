# First pass: preferences → scan → review → fix → verify

The fastest safe way to clean up a song. Every check runs at once, nothing changes until a person approves
it, every approved change lands in **new files** next to the originals, and the result is measured again.

```
 hypnomix prefs  (once)      your targets, protected tracks, what is deliberate, how you like to review
        │
        ▼
             ┌─ names    (name, order)   default track names → names by sound (asks when unsure); track
             │                           order + vocal-stack parts by pitch (ON by default, opt out)
             ├─ files    (refs)          missing audio
             ├─ clips    (smooth)        clicks, level jumps at cuts, spikes
 Song.als ───┼─ timing   (timing)        hits out of time with the band, and whole clips out of place
  (+ mix)    ├─ vocals   (render+tune)   pitch of every vocal, harmonies vs lead
             ├─ effects  (distortion,    distortion in takes and device chains,
             │            sidechain,     sidechain ducking, device-chain audit
             │            audit)
             └─ mix      (measure, qc,   loudness and true peak vs your target, release
                          translate)     checks, and the mix vs your own profile (needs --mix)

 a folder ───┬─ recordings               clipping, levels, noise floor, DC, clicks (per file)
 of audio    └─ stems    (masking)       which parts fight over which frequencies
                    │
                    ▼
     findings.json + REVIEW.md  (most severe first, each with an id)
                    │  person: approve / skip / change, one item at a time
                    │  hypnomix fix DIR --decide ID=approve|skip|change     → decisions.json
                    ▼
     hypnomix fix DIR --approved --out "Song (fixed).als"
                    │  looks each finding up again, applies it, measures the new set
                    ▼
     A/B by ear, then  hypnomix prefs learn DIR
```

## 0. Preferences (once)

```bash
hypnomix prefs                  # what is saved, and what is still unanswered
hypnomix prefs questions        # the first-run questions (JSON, for an AI agent to ask one by one)
hypnomix prefs set targets.lufs=-14 targets.true_peak=-1 review.style=one-at-a-time \
                   protect.tracks="Lead Vox,Strings" protect.notes="long reverb tail in the outro"
```

Saved in `~/.hypnomix/preferences.json`. Every scan reads it:

- **targets**: the mix check compares loudness and true peak with your numbers (default -14 LUFS, -1 dBTP).
- **protect.tracks**: findings on these tracks are marked PROTECTED, and `fix` refuses them until you say yes
  again (`--allow-protected`).
- **protect.notes**: things that are deliberate. They are printed at the top of every review so nobody
  "fixes" your fade or your long delay.
- **review**, **taste**, **tools**: how you like to review, how strict tuning and timing should be, your DAW
  and the free plug-ins you have. `review.max_questions=N` asks N fixes one by one and batches the rest (0 asks
  everything). `review.style`, `review.explain` and `targets.delivery` are read by AI agents and the Assistant,
  who follow them when they run the review with you; the scan itself does not change. `taste.tuning` and
  `taste.timing` (`off`, or gentle or tight) tell a scan how far to go; `off` means that kind of fix is not proposed.
  `taste.timing_amount` and `taste.tuning_amount` (0 to 100) are where the Amount slider starts on timing and
  tuning findings: a share of the proposed move, never more than it.
- **harmony.reference**: what a vocal stack is lined up to by `vocalign`, `alignset`, the Align device and the
  Align panel: `average` (every part is nudged toward the group's average timing), `lead` (the parts follow one
  lead, which is never moved) or `ask`. Until it is answered, and with `ask`, every alignment asks first.
- **cleanup**: the tidy steps of the first clean-up, all on by default: `cleanup.order`, `cleanup.retire`,
  `cleanup.consolidate` (`on` or `off`). They are also in the app's Preferences tab.
- **tools.daw** is `live`, `reaper`, `ardour` (HypnoMix Studio) or `other`, the same choice as the app's Setup page: until you
  answer in Preferences, Setup's answer is used, so the two never disagree.

Every answer is checked when it is saved: `hypnomix prefs set targets.lufs=abc` is refused with "targets.lufs must
be a number from -40 to -1", and a choice that is not on the list names the choices that are. Nothing in the
command is saved unless every answer in it is good; the app's Preferences tab uses the same check. A key that is
not one of the questions is refused too, with the nearest one suggested (`targets.lufz` says "did you mean
targets.lufs?"): a misspelt key used to be saved as junk and reported as saved.
- **learned**: after each review, `hypnomix prefs learn DIR` counts what you approved and skipped per kind of
  finding. The next review shows it ("in past reviews you skipped 9 of 10 like this"). It is advice for the
  reviewer. Nothing is ever applied because of it.

`hypnomix profile build song1.wav song2.wav …` is the other half: your sound as measured ranges, from finished
songs you like. A scan with `--mix` compares the mix with those ranges
(three songs or more; five or more give steadier ranges).

## 1. Scan (read-only)

```bash
hypnomix scan "Song.als" --mix "Song mix.wav" --ref "Song instrumental.wav" --key "F# major"
hypnomix scan "Song.rpp"            # a REAPER project
hypnomix scan "Song.ardour"         # a HypnoMix Studio session (or its session folder)
hypnomix scan "raw takes/"          # recordings or exported stems from any DAW: no Live set needed
```

Two things come before it, when you want them. `hypnomix preflight SOURCE` (a folder, a set, a project or a HypnoMix Studio
session) checks the files themselves and writes `PREFLIGHT.md`: sample rates and bit depths that differ, stems of different
length or that start apart, exact duplicates, stereo that is really mono, silent or clipped files, lossy sources,
missing files, names other systems refuse. It changes nothing; `--plan` puts every finding into a scan folder for the
normal review (the three that `prep` repairs are planned as `prep` steps). `hypnomix demo` writes a 40-second synthetic
song with six planted problems (`--kind folder` for plain stems, `--kind reaper` for a project that plays them) to
learn the whole loop on; `DEMO.md` in its folder lists each problem and the command that finds it.

- `--mix`: a bounce of the whole song (loudness, true peak, release checks, and a fallback for `--ref`).
  If you have a profile (`hypnomix profile build`), the mix is also compared with your own ranges: one finding for
  each measure (loudness, dynamics, tone by band, width) that sits outside the lowest and highest of your finished
  songs, in plain words with the numbers and what to listen for. These are things to hear and decide, never
  changes made for you, and they are marked low or medium by how far outside the mix is. The comparison reads the
  measurements the mix group already makes, so the audio is not measured a second time. With no profile the scan says so in one line.
  `--no-profile` skips it for one scan; `hypnomix prefs set taste.profile=off` skips it for every scan.
- `--ref`: the mix or an instrumental. The vocal check measures the song's real tuning from it (songs are often
  not at A=440; one test song sat at A=435.4 Hz) and its key. `hypnomix separate mix.wav` makes an instrumental.
- `--key`: the key, confirmed by the person. Vocal tuning is not applied without it.
  The vocals group also maps the key section by section (`raw/key.json`); bars where two scales fit equally
  become `key-N` questions ("in bars 17-52, is the note F or F#?"). Answer them with `fix DIR --answer F#`, then
  tune with `fix DIR --key sections`: each section is tuned in its own scale. In a Live set the takes under the
  comp are what gets tuned, so the map is laid out in each take's own time through the comp clips: every part
  of a take is tuned in the scale of the section it is heard in. If the song's own MIDI parts settle the
  question (count F against F# in those bars), that is the answer.
- Track roles come from `hypnomix name` (run automatically); override with `--vocal-track` / `--timing-track`
  / `--lead-track` when it's unsure.
- Groups run in parallel (`--jobs 4`). To spread them over several agents, run one group each with
  `--only GROUP --out SAME_DIR`, then `hypnomix scan --merge SAME_DIR`.

Live versions: HypnoMix's list of tested versions is Live 11 and Live 12 (the checks on real sets so far were in
Live 12). A set saved by a newer major version of Live is still read and scanned, with one warning line. Every tool
that writes a new set refuses to write from such a set, because the format may have changed, unless you set
`HYPNOMIX_FORCE_LIVE_VERSION=1` (or pass `--force-live-version` to a command that has that flag: `-h` shows it).

A folder of recordings is measured file by file: `--mix`, `--ref`, `--key`, `--like`, `--deep` and the track options are
not used for it (the scan says so and does not record them), and `--since` and `--quick` are for a Live set. A file
that cannot be measured (no audio in it, NaN samples, more than five channels) is a finding of its own and is left
out of the comparison of how the files sit together. A path that is not a Live set, a REAPER project, a HypnoMix Studio
session or a folder of recordings, or a project that cannot be read, ends in one plain sentence before any scan
folder is made. A HypnoMix Studio session folder with several snapshots and none named like the folder is read from the
newest, and the scan says which.

Output in `hypnomix-out/scan/<song>/`: `REVIEW.md`, `findings.json`, `scan.json` (what was scanned, and when the
set was last saved), one `<group>.json` per group, and `raw/` (each tool's own report, renders of the vocals).

If a check could not run, the review lists it under **"Checks that did NOT run"**. No findings from a check
that did not run means nothing.

### What a set scan also tells you

- **recordings**: every audio file the set plays, measured whole (clipping, levels, steady noise floor and hiss, DC offset,
  clicks): the same check a folder of stems gets, so hiss or clipping in a source file is not missed because the song is a set.
- **noise**: takes boosted +12 dB or more with clip gain whose own noise floor comes up with them.
- **doubles**: how far each harmony or double sits from the lead in time (part of the vocals group).
- **ducking**: whether the vocal reverb and delay returns duck while the singer sings (`duck`): tune the ducking you have, or add a Compressor fed by the vocals. Options only; when the vocals' own effects come before the sidechain, the item says to check the gain-reduction meter in Live first.
- **intent**: "is this deliberate?" Every automated control, hard-panned track and switched-off track with
  clips, as questions. Confirm them once and save them: `hypnomix prefs set protect.notes="…"`.
- **stems** (`--deep`): renders every track and reports each frequency fight between two tracks and the phase
  and polarity between mics on one source ("Kick In" / "Kick Out", "Snare Top" / "Snare Bottom"). An approved fight is
  written by `fix` as one gentle bell band on the part that should give way, on its own EQ, in a new file: an EQ Eight
  in a Live set, a ReaEQ in a REAPER project (the amount scales it: `--decide mask-1=approve@50`). The ReaEQ band was opened in REAPER 7.86 and read back (frequency, gain and bandwidth as written); the EQ Eight band has not yet been opened in Live. For a folder of stems there is no set to write into, so the cut stays on
  the by-hand list (see `handoff`).
- `--like REF.wav` with `--mix`: tone by band, dynamics, width and loudness against a song you love, as proposals.
  With `--mix`, sections of the song are found from the set's tempo and compared ("the 2nd chorus is 2 LU quieter").

### Plans: tools that make many moves

```bash
hypnomix prep "raw takes/" --plan        # every repair it would make, per file, as findings
hypnomix automix "stems/" --plan         # every EQ, compressor, level, pan and reverb move, plus a trial mix
hypnomix master "Song mix.wav" --plan    # every stage of the mastering chain
hypnomix balance "stems/" --plan         # one fader move per part (faders only: no EQ, no compression)
```

Nothing is written to your files. The moves land in a scan folder and are reviewed like any other finding;
`hypnomix fix DIR --approved` then runs the tool with only the approved moves, into `DIR/fixed/`.

### A first balance: `hypnomix balance`

`hypnomix balance "stems/"` reports one fader move per part with the measurement behind it: the part's role, how
loud it plays (while it plays, not over the gaps), where the move leaves it against the anchor part, and how the
lead vocal sits against the band (everything else played together). If you built a profile with
`hypnomix profile build … --sets …`, each move is also compared with the fader range of your own finished songs.
It differs from `automix` in what it touches: faders only, no EQ, no compression, no pan, no reverb. Options:
`--anchor NAME`, `--vocal-over-band DB`, `--offset bass=-1.5,hats=-2`, `--keep-level`, `--min-move`, `--max-move`.
`--plan` sends the moves to the review; `fix --approved` writes only the approved stems (each with its move baked
in) and a trial mix into `DIR/fixed/balance/`. Measured, not heard: move the faders until it feels right.

### The by-hand list: `hypnomix handoff`

`fix` lists what it cannot do itself under "by hand". `hypnomix handoff "SCAN_DIR"` turns that list (the approved
by-hand items, plus any item you skipped or changed with a note) into `handoff/HANDOFF.md`: a checklist in song
order, each line with track, bar.beat and m:ss, what to do in your DAW's words (Live, REAPER, HypnoMix Studio or plain
wording; `--daw`, or your `tools.daw` preference), and what to listen for. When at least one item has a position, a Live scan also gets a NEW set
"Song (handoff).als" with a locator at each spot (checked like any written set), a REAPER scan a new
"Song (handoff).rpp" with a marker at each spot, and the scan gets `markers.mid` (a MIDI file with a marker per
spot) and `markers.csv` for DAWs that import those. If no item has a position, only `HANDOFF.md` is written. For a folder of stems give `--bpm` for bar.beat. Nothing is
changed in place.

## 1b. Hear it first

```bash
hypnomix ab "hypnomix-out/scan/Song"       # before/after clips for each fix, level-matched → ab/
hypnomix review "hypnomix-out/scan/Song" --serve    # a page: play A, play B, approve / skip / change
```

`ab` builds the "after" in a temporary copy that is deleted again. It can preview clip fixes (clicks, cuts,
spikes), vocal tuning, repaired recordings, timing nudges (the clip stretched along the markers the nudge
writes, with Rubber Band, so the pitch stays; a clip move is the track with the parts it is measured against), masking cuts and changes to a Compressor, Glue Compressor, Gate,
EQ Eight, Utility, Limiter, Saturator, Delay or Reverb. Device pairs are labelled "a model of the device, not Live
itself" (and Saturator, Delay and Reverb as approximate models): HypnoMix plays the track through its own model of the
device. It cannot preview a device it has no model of (racks, plug-ins without `--plugins`, other Live devices such as
Overdrive), a MIDI note moved by a nudge, or a return track: `ab.json` and the review page say why, and for
those you apply that one fix into a new set and listen in Live. Clip previews are the track alone, without effects.
`ab` plays Live sets, REAPER projects and folders of recordings; on a REAPER project it renders clip fixes, timing nudges,
ReaComp changes and masking cuts with HypnoMix's own renderer (never REAPER itself) and says, for each other fix, why it has no clip, and `abset`
builds a project with each fix switched off next to yours (guide 8). On a HypnoMix Studio session `abset` writes one new
snapshot, `<Song> (A-B).ardour`, where each clip fix (fade, cut, spike dip) is another playlist of its track
(`<playlist>.B <id>`) and each mixer move is a pair of A/B values (`ab_ardour.json`); the DAW view's Review switches
them over MCP (`ab_use_playlist`, the track's fader / pan / mute), turning the louder side down on the master by the
measured `match_db` (a rough mix without plug-ins, around the spot; muted tracks are left out, so a mute fix is
matched too), with a blind test (`blind.json`).
This needs the HypnoMix Studio add-on, which is for Apple-silicon Macs only so far (docs/APP.md, DAW mode); the switching has not been
judged by ear.

The page shows every finding with its players and saves each click to `decisions.json` (with `--serve`, on this
computer only). Without `--serve` it is a static `REVIEW.html`: download your decisions from it, then
`hypnomix review DIR --import ~/Downloads/decisions.json`. A long review (more than 300 findings) shows its first
100 cards of each list and a "Show 100 more" button, so the page stays quick; "Approve all low" still covers every finding.

## 2. Review (one item at a time)

Each finding has: `id`, `severity` (high / medium / low / info), `track`, `where` (bar.beat or m:ss), the
`problem`, the proposed `fix`, and how it `applies`:

| applies | meaning | done by |
|---|---|---|
| `set` | a change to the Live set | `hypnomix fix` (into one new set) |
| `audio` | a new audio file (a tuned vocal, a de-hissed take) | `hypnomix fix`; you put it on a track |
| `manual` | needs hands or ears in the DAW (a loop seam, a crowded hit, a re-record) | you |
| `info` | a measurement | nothing |

Copies of the same audio (a repeated loop, a pasted chorus) are grouped under one finding. Record each decision
as it is made, so a review can stop and resume:

```bash
hypnomix fix "hypnomix-out/scan/Song" --decide smooth-14=approve,timing-7=skip
hypnomix fix "hypnomix-out/scan/Song" --decide tune-Lead=change --note "lighter on the verse"
hypnomix fix "hypnomix-out/scan/Song" --list        # every finding with its decision
```

On a long scan, do not read every finding at once. `--list` narrows and pages: `--undecided`, `--severity high|medium|low`,
`--tool NAME`, `--top N`, `--offset N` (for example `--list --undecided --top 15`), and `--show ID` prints one finding in
full: everything `REVIEW.md` says about it plus the explanation of its kind of fix. `--decide` and `--approve` can be
repeated and each takes a comma list. `REVIEW.md` writes the explanation of each kind of fix once, under "Why these
fixes", and each item only what is its own; it has no checkboxes (decisions go through `--decide` or the review page).

Always asked one at a time: high severity, PROTECTED tracks, and anything about taste.

## 3. Fix (only what was approved)

Close the set in Live first, then:

```bash
hypnomix fix "hypnomix-out/scan/Song" --approved --out "Song (fixed).als"
# or name the ids:   --approve distortion-2,smooth-14,timing-7,tune-Lead
```

Order inside the new set: distortion parameter fixes → sidechain settings → clip fades and volume eases →
warp-marker nudges → track order and vocal-stack clip moves → track names. Items marked "on by default"
(track order, retiring switched-off tracks, merging one instrument's tracks, vocal-stack moves) are applied by
`--approved` unless you recorded skip; `--no-defaults` applies only what was approved by name. Before it writes
anything, `fix` prints which defaults it is adding and every file it is about to create (the new set, the
"(archive, all takes)" copy that tidy keeps, repaired audio, the log). At the end it prints "Not applied": what you
decided as "change" (with your note), what you approved that has to be done by hand, and what was no longer found,
each with what to do next. A vocal-level move is a "by hand" finding in a fresh scan: approve it and `fix` lists it
under "approved, but by hand", writes nothing for it and exits 0 (to write the vocal-level fixes, run `vocallevel --apply`).
An approved finding that no step of `fix` can write (a kind this version does not know, or a vocal-level move in a scan
made by an older version) is listed under FAILED with what to do, and the run exits with 1. `fix ... --dry-run` prints
that list of files and what it would apply, and writes nothing. To hear each change before the next, apply one id
per run and chain them with `--from "Song (fixed 1).als" --out "Song (fixed 2).als"`.

What `fix` checks itself, and stops on:

| check | what happens |
|---|---|
| the set was saved again after the scan | stops; re-scan (or `--stale-ok` if you know the change is unrelated) |
| the output name already exists, or is the original | stops; nothing is ever overwritten. The single-tool commands that write a set swap it in whole, and keep a file already under that name as `NAME.prev` |
| a repaired copy of a recording would take the name of one already in `fixed/` | it gets a number (`Harmony (dehiss 2).wav`); the earlier file is left as it is |
| an approved finding has no step in `fix` | listed under FAILED with what to do, exit code 1; nothing is logged as a version if nothing was written |
| an id was recorded as skip or change | stops; record the new decision first |
| a finding is on a protected track | stops; ask again, then `--allow-protected` |
| vocal tuning without a confirmed key | that item is refused; pass `--key "F# major"`, or `--key sections` to follow the scan's key map section by section |
| `--key sections` with a key question (`key-N`) unanswered | tunes only notes both scales share; notes on the disputed pitches stay exactly as sung. Answer with `--answer F#` (or `"17-24=F"`, or `both`) to tune them too |
| a finding is no longer in the set (already fixed, or ids moved) | skipped and listed, never swapped for its neighbour |
| a step fails | listed under FAILED, exit code 1; the other steps still apply |
| after writing: structure | `hypnomix check` runs on the new set; if it fails the file is renamed "(BROKEN, do not open)" |
| after writing: what changed | every change is listed in plain words in `fix-log.md` (`hypnomix diff OLD NEW`) |
| after writing: result | the new set is measured again: "N of M approved problems no longer measured" |

Tuned vocals go to `<project>/Samples/Tuned/` for a Live set and `<project>/Tuned/` for a REAPER project (a new
numbered file if one exists, with its notes, picture and chords beside it): in Live put each on a new track at
bar 1, warp off, and A/B with the original's mute; in REAPER each is a new take on the items. Folder scans write
repaired copies to `<scan>/fixed/` (a taken name gets a number, so an earlier copy is never overwritten).
`fix-log.md` records every run: approved, applied, skipped and why, failed, and the verification.

## 4. Listen, then learn

The numbers say the problem is no longer measured. Only ears say it sounds right: open the new set and compare
the changed spots with the original at the same bars. Then:

```bash
hypnomix prefs learn "hypnomix-out/scan/Song"
```

## 4b. You stay in charge, faster

### How much of a fix (amount)

```bash
hypnomix fix DIR --decide smooth-3=approve@60      # 60% of the proposed move (default 100)
```

`fix` scales what can be scaled: `smooth` (share of each jump eased, fade length), `timing` (strength of each
nudge), `duck` (ducking depth), `tune` (correction strength), and device, sidechain, clip-gain and edge fixes (each
changed value moves that share of the way toward the proposed one; gains in dB; switches and modes all or
nothing). Kinds that can't be scaled (renames, track order, tidy, plans, borrowed loops, motion moves: use the
note's `depth=` instead) say so and apply in full for any amount above 0; `@0` applies nothing. The review page has
an amount slider on every finding that can scale. Moving it on an undecided finding approves it at that amount (the
card says so); a skipped finding keeps no amount, so its slider is off until you approve it.

**Timing and tuning: your own starting amount.** Save how much of a proposed timing nudge and of a proposed tuning
move you usually want, once:

```bash
hypnomix prefs set taste.timing_amount=50 taste.tuning_amount=60
```

Every timing and tuning finding then starts at that amount: on the review page's slider (the card says "starts at
your saved 50%"), in `fix` when a finding was approved without an amount, and in the before / after clips. Each
finding's own slider still wins. 100 is the proposal as it is, which is already the gentle one (tuning: 35% of the
way to the note, never more than 25 cents; timing: the tool's own largest move). An amount only scales that down:
no slider can pass those limits. Moving the slider on a fix you have not decided approves it at that amount; the card says so ("Approved at 60%") and screen readers hear it. In the app, **Re-make the preview at this amount** builds that finding's before /
after clip again at the slider's value. The Live Review device and the REAPER review panel have an **Amount**
button on fixes that can scale: each click steps 25, 50, 75, 100%. A vocal-stack timing finding (a double or
harmony apart from the lead) is a by-hand item with no move of its own to scale: its amount is the **Tight** dial
in the Align device and panel, or `--strength` / `--stack-strength` on the command line.

### The key a song is tuned in

Each tuning finding in the app's review shows the key the scan detected and how it got it (for example "estimated
from the vocal, fit 0.71"), and whether a key is confirmed for the song yet. Choose a note and **major** or
**minor** (the scales the tuner knows) and press **Use this key**: the song's tuning findings are proposed again in
that key, only the tuning check runs again (not the whole scan), your other decisions stay, and the key is saved for
the song as its confirmed key, the one `fix` and the previews tune in. Choosing the detected key confirms it. The
chord under every note is still checked before any note is moved. From the terminal:

```bash
hypnomix scan --retune "hypnomix-out/scan/Song" --key "A minor"
```

### Grouped decisions

```bash
hypnomix fix DIR --decide-like smooth-3=approve@60 --dry-run     # lists the findings it would match
hypnomix fix DIR --decide-like smooth-3=approve@60               # records them (each marked via "like:smooth-3")
```

It matches undecided findings of the same tool and kind, the same track role (for per-track kinds, when the scan
named the tracks) and a size (dB, ms, cents) within ±50% of the example (`--band`). High-severity and protected
items are only matched by an example that is one too. Decided items are never touched, and a decision made on one
item afterwards wins. The page: "Approve the N like this" / "Skip the N like this".

### A question budget

`hypnomix prefs set review.max_questions=25`. REVIEW.md and the page list the most severe 25 questions (high
severity, protected items and key questions are always asked, budget or not); the rest go into a collapsed
"Low priority: batch" section, grouped by kind with a suggested decision for each group (from your past reviews,
else from the tool's confidence). A suggestion is advice: nothing is decided until you click or run it.

### On every finding: you usually, common practice, confidence

- **you usually**: from your past reviews (`prefs learn`), your finished songs (`~/.hypnomix/taste.json`, made by
  `hypnomix taste`) and `library.json` when present. Missing files just mean no line.
- **common practice**: what engineers commonly do about it (a habit, not a rule).
- **confidence**: the tool's own measure where it has one (names, edges, optional timing nudges, tuning), else a
  default for that kind of finding.

### Teach mode

`review.teach=on` (the default) adds a few plain words per finding on why the technique exists (clicks and fades,
level jumps, tuning, timing, de-ess, breaths, de-hiss, compression, sidechain, ducking, masking, harmony balance,
loudness and true peak...). `hypnomix prefs set review.teach=off` hides them.

### Collaborators

Every decision records `by` (`--as NAME`, else `prefs review.name`) and `at`. On the page a reviewer sets their
name and adds notes at a bar (`33.2`) or a time (`1:23.5`) to any finding.

```bash
hypnomix review DIR --export "review (Reviewer).json"     # decisions + notes, portable (findings matched by what they are)
hypnomix review DIR --merge "review (Reviewer).json"      # fills in what you haven't decided; lists every conflict
hypnomix review DIR --settle smooth-3=mine            # or =theirs
```

Your decision is never overwritten by a merge: where you decided differently, theirs is kept beside yours as a
conflict (shown on the page and in `fix --list`) until you settle it.

### History and undo

Every `fix` run that wrote something is a version in `DIR/history/` (the approved ids with amounts, the list of
changes, and a copy of the set it started from and the set it wrote: `.als`, `.rpp` or `.ardour`; for a REAPER or
HypnoMix Studio version `--diff` shows the changed lines of the project file). A run that wrote nothing is not a version. A
folder of recordings has no set to go back to: its repaired copies are new files in `DIR/fixed/`.

```bash
hypnomix history DIR                    # every version
hypnomix history DIR --diff 1 2         # what changed between two versions (0 = what v1 started from)
hypnomix history DIR --undo 2           # a NEW set equal to what v2 started from
hypnomix history DIR --undo-item timing-7    # the latest version again, without timing-7 (fix runs again)
```

Nothing is deleted or overwritten; undo sets go next to the original with a new name, and are versions too.

### Faster scans: quick, incremental, watch

```bash
hypnomix scan Song.als --quick                     # files, intent, structure: from the set alone, seconds
hypnomix scan Song.als --since "hypnomix-out/scan/Song"     # only the groups the changes since then can affect
hypnomix watch Song.als                            # on every save: a quick incremental scan; Ctrl-C to stop
```

Every scan keeps a copy of the set it read (`raw/scanned.als`). `--since` compares the set with it, re-runs the
groups those changes can affect (a clip edit: clips, timing or vocals, noise; a device change: effects, devices; a
fader or pan: intent; tempo or added tracks: everything) and carries the rest over (marked carried; carried
groups whose tracks changed are marked stale). New findings are marked new; decisions follow their findings by
what they are, and decisions whose finding is gone are kept in `decisions-orphaned.json`. `watch` only reads the set.

A REAPER project (`.rpp`) or HypnoMix Studio session (`.ardour`, or its folder: the newest snapshot) works the same way: `--quick` runs files, clips, intent and structure, `--since` re-runs the groups whose tracks changed (a per-group signature is kept in `raw/project-sigs.json`), and `hypnomix watch Song.rpp` or `hypnomix watch "Song/"` scans on every save.

Every re-scan into a folder that already holds decisions does the same, not only `--since`: a decision follows its
finding (same tool, track, kind and position, within half a second or about a beat), never its number, so
"smooth-1 = approve" can not end up on a different clip after the set changed. Decisions that no longer match are
counted ("3 earlier decisions no longer match a finding and were set aside") and kept in `decisions-orphaned.json`;
nothing is applied from them. A scan never writes into the folder of a different source: "Song.als" and then an
HypnoMix Studio session also called "Song" get "Song" and "Song (2)". Decisions, findings, the scan record and the log are
written whole or not at all, and the version before is kept next to each as `<name>.bak`; a file cut off by a crash
is read from its backup, with a warning.

### Render cache

`render` (and every check that renders: vocals, names, edges, previews) keeps each rendered clip in
`~/.hypnomix/cache/render/`, keyed by the source file (path, modification time, size), the clip's settings, its
length, the tempo, the sample rate and the stretcher. Rendering the same set again only renders what changed, and
the files are bit for bit the same. Capped at 6 GB (2 GB when the disk has under 24 GB free) (`HYPNOMIX_RENDER_CACHE_MB`), least recently used first;
`render --no-cache` or `HYPNOMIX_NO_CACHE=1` turns it off.

A first scan is faster, with the same findings: a track's clips render side by side (`HYPNOMIX_RENDER_JOBS`, `1` =
one at a time), `name` measures audio tracks in worker processes (`--jobs 1` = one after the other), the recordings
check measures source files in worker processes first, the slowest checks start first, and the pitch tracker's search
skips work that cannot change its answer (`HYPNOMIX_FAST_VITERBI=0` = librosa's own) and finds every frame's pitch
candidates in one pass instead of frame by frame (`HYPNOMIX_FAST_PYIN=0` = librosa's own). Splitting sound into its
steady and percussive parts (track names, chords, feel, loops) sorts the two smoothing windows on several cores.
Results are identical, bit for bit.

## 5. Before the final mixdown: keep it moving

Loops that repeat for 16 or 32 bars feel static. `motion` offers the moves a DJ-style producer draws by hand, on
the effects the set already has (sends to the reverb and delay returns, filters on Main or on instruments, filter
and reverb macros of your racks). Every move is an **option**: none is applied by default.

```bash
hypnomix motion --learn "Finished Song.als" "Another.als"     # once: your moves, lengths and depths
hypnomix motion "Song.als" --mix "Song mix.wav" --names DIR/raw/names/names.json --plan
hypnomix fix "hypnomix-out/scan/Song (motion)" --decide motion-3=approve --note "bars=6 depth=0.3"
hypnomix fix "hypnomix-out/scan/Song (motion)" --approved --out "Song (motion).als"
```

| move | where | what it writes |
|---|---|---|
| riser | into a bigger, repeated or louder section | filter opens / DJ filter sweeps up, reverb builds; snaps back on the one |
| dip | inside a repetitive section | a slow low-pass down and back up |
| drift | across 32+ bars | the filter wanders, a point every 16 bars |
| swell | second half of a section | a reverb send or return stepped up bar by bar, back at the end |
| throw | phrase ends | a delay send up for the last beat of each phrase |
| outro | the last section | the reverb rises to the end |
| stutter | transitions and 8-bar turnarounds | the last 2 beats of a drum clip re-triggered: 1/8s, then 1/16s (clip slices; the rest plays on time) |
| gate | transitions and turnarounds | a rhythmic volume chop (16ths, 8ths, dotted, triplet-ish) for the last bar |
| dropout | into a drop | drums or bass silent for the last beat, then hit the one |

Fine controls in the decision note: `bars=`, `depth=` (share of the control's range), `dB=` (sends), `every=`
(throws), `beats=` (stutter, drop-out), `pattern=` (gate), `track=` (another track with the same kind of control).
It never writes where you already automated that control, and never edits comped clips (stutters on comped tracks
are listed by hand).

### Borrow loops from the original project

`borrow` looks in the song's original project (a set of the same name elsewhere in your projects folder, or
`--from`) for clips the new version no longer plays: MIDI clips (Arrangement or Session view, on any track) and
audio recordings it doesn't use. Each is offered for a section it fits, on a new track that copies the original
one (instrument and effects), **switched off**:

- MIDI: the 1, 2 or 4-bar window that already sits closest to the song's groove (measured from the mix), only
  where its notes fit the section's scale. The whole clip is nudged by one small offset so its first note lands
  where the song's downbeats land; the notes inside are never moved. Loops more than 30 ms off are not offered.
- Audio: warped clips up to 16 bars, whole.

```bash
hypnomix borrow "Song (remix).als" --mix "Song mix.wav" --plan
hypnomix fix "hypnomix-out/scan/Song (remix) (borrow)" --decide borrow-2=approve
hypnomix fix "hypnomix-out/scan/Song (remix) (borrow)" --approved --out "Song (borrowed).als"
```

## REAPER

The same loop on a REAPER project; REAPER can stay open:

```bash
hypnomix scan "Song.rpp" --mix "Song mix.wav"
hypnomix fix "hypnomix-out/scan/Song" --approved --out "Song (fixed).rpp"
hypnomix reaper start && hypnomix chain master "Song mix.wav" --reaper --verify
```

`fix` writes fades, volume rides, word-edge fixes, track names and order into one new `.rpp`, an approved
frequency-fight cut as one ReaEQ band on the part that gives way, and tuned vocals as new takes on the person's own items. Vocal stacks: where harmony parts swap tracks, each item moves to the track for its pitch (same level in the
mix). Timing: out-of-time hits are nudged with stretch markers on the items. Sidechained ReaComps are measured and retuned in the new .rpp, and so is every other ReaComp (the `devices` group: its suggested threshold, ratio, attack and release; a fixed ReaComp read back in REAPER 7.86 at -17 dB, 4:1, 15 ms, 250 ms on a two-track test project; ReaGate and ReaLimit are listed, not judged; a reverb with no ReaEQ high pass on its track gets a low cut suggested by hand, and ReaDelay times are not read). The `structure` group checks the file itself (it reads back exactly, folders close, sends come from real tracks) and the faders.
`handoff` writes a new `Song (handoff).rpp` with a marker at each by-hand spot. The ReaEQ band, the handoff project and
`hypnomix demo --kind reaper` were opened in REAPER 7.86 on 2026-11-26 and read back as written (not judged by ear), and so were the `vocallevel --apply` envelopes (106 points, on a two-track test project; written before the 2026-11-27 change that leaves untouched points as they are and refuses hot envelopes, which is unit-tested only). `scan` does not read the probe menus, Protect or the song card of a REAPER project: set protected tracks in Preferences (`protect.tracks`) and the key with `--key`. Details: `docs/guides/08-inside-reaper.md`.

## HypnoMix Studio

What a HypnoMix Studio session is, and where it comes from: the wiki article "HypnoMix Studio".

```bash
hypnomix scan "Song.ardour"          # or the session folder
hypnomix fix "hypnomix-out/scan/Song" --approved --out "Song (fixed).ardour"
```

The scan runs the same groups as for a REAPER project, and a `structure` group that checks only for nearly silent faders. Its `devices` group reads the plug-ins' saved controls: each ACE Compressor is judged on its own track's audio like a ReaComp (Range caps the reduction, Auto Release runs as the plug-in's two envelopes, a Mix under 97 % is parallel compression: listed with what is heard, not judged), with the controls to set listed (and written by `fix` when approved); ACE EQ's High Pass band (or an ACE High/Low Pass Filter) counts as a low cut; a Hypnomix Saturator driven far past where its curve saturates gets a lower Drive suggested; an ACE Delay off Sync BPM and more than about 5 % off the nearest note value at the tempo gets that value suggested, and an ACE Reverb with no high pass on its track or bus (or one under about 150 Hz on a return) gets a low cut around 200-400 Hz suggested, both by hand. The `sidechain` group and `hypnomix duck` read and simulate Range, Auto Release and Mix the same way. A session saved before those controls existed reads with the plug-in's defaults. `fix` writes the approved region fades (with their curve), region
gain, gain dips over spikes, the eased level at a comp cut, fader/pan/mute moves, approved ACE Compressor settings
(`devices` and `sidechain`; an approval's amount moves each number that share of the way) and masking cuts (a bell
band on a free band of an ACE EQ already on the track; none is added, so with no free band it stays by hand) into
**one new `.ardour` snapshot**, saved next to the
original inside the same session folder (where the DAW keeps its snapshots and finds the session's audio; nothing is
copied or moved). The original is never touched. A plug-in control that plays automation is skipped and named; each
control is written both in the session's control list and in the plug-in's own saved ports (the DAW reads the ports
last). Track names and order, vocal stacks, timing and tuning stay by hand. The new file is written and read back by HypnoMix and has not yet been opened in a released DAW.

Takes: a track's other playlists named `<track>.take N` (HypnoMix Studio records each pass into one and comps from
them) are read as its take lanes (`Track.take_lanes`, like a Live set's take lanes, which are read the same way
since this change instead of as ordinary clips). They are not heard; the scan names the comped tracks, and its checks
and fixes work on the comp's own regions only. A take is never written. A missing file the comp plays is one
high finding however many takes share it; a file only takes use is a medium one ("take 2 of Lead uses ..., which is
not there"), once per file, and the files note counts take-lane regions apart.

## Other DAWs

Export every track as a full-length file from the same start point, with processing off, then
`hypnomix scan "that folder/"`. The review works the same way; repaired audio comes back as new files, and
anything that has to happen in the DAW (an EQ cut, a fader move) is listed as a to-do (and `handoff` turns that list
into a checklist with markers or a marker file). `preflight` checks the exported files first. `prep`, `automix`,
`masking`, `tune`, `vocalign`, `master`, `translate` and `qc` all work on files from any DAW.

### Finishing exported stems

The stem finisher (a library the stem exports will call; there is no command for it yet) turns a folder of raw
32-bit float stems that all start at the same sample into delivered files. It names them from a pattern
(`{n}` track number, `{track}`, `{group}`, `{mode}`, `{song}`; characters other systems refuse become `-`, and two
stems that would get the same name get ` 2`, ` 3`), converts the sample rate, writes 16-bit, 24-bit or 32-bit float
(TPDF dither below 32-bit float only), and can write a stem whose left and right are identical as mono. The tail is
the full length, a fixed number of seconds past the last moment the summed stems reach -90 dBFS, or `auto`: kept
until the sum has stayed below -90 dBFS for 1 s, but never more than 30 s (or the cap you set) past the last
moment it reaches -60 dBFS, so steady hiss cannot keep a long silence. Beside the files it writes `stems.json`: per
stem the source track, group, mode (dry, fx, fader or sends), DAW, length, start offset (as given), sample rate,
bit depth, dither, peak, true peak and integrated loudness, and, given the mix, whether the stems add up to it
(the same check as `versions`, with the leftover in dB). It never overwrites: an output folder that already holds
a name it would write is refused before anything is written, and a write that fails part way removes the files it
wrote. Checked on generated audio only; not yet on stems exported from a DAW.

## With an AI agent

The `first-pass` skill (`skills/first-pass/SKILL.md`) runs the whole loop: preferences, one read-only
`hypnomix-scanner` subagent per group in parallel, a merged summary, the review one item at a time, then `fix`
and the verification. Any agent can follow `AGENTS.md` to do the same. Ask:

> "Do a first pass on ~/Music/Song Project/Song.als. The mix is Song.wav."

## What the checks deliberately leave alone

- **Grid.** Timing work snaps toward the song's own grid, detected bar by bar from the hits (straight 16ths, triplets or mixed; reported in the scan notes). `vocalign`'s pull toward the tempo uses the same detection.
- **Feel.** `timing` measures the band's own looseness and only flags outliers (downbeats held tightest,
  16ths loosest), comparing each instrument with the others before the grid. Melodic parts (guitar, keys,
  strings: `--melodic`) only get clear outliers, as OPTIONAL low-severity items, moved at most 30% of the way
  and 15 ms. Each nudge is pinned on both sides, and the whole clip is checked afterwards: outside the nudged
  hit, nothing may move (a nudge that would shift the rest of the clip is refused). `tune` keeps vibrato,
  scoops and slides and only moves each note's centre.
- **Taste.** No fixed rule is applied for you: harmony balance, how far a melodic part moves, how much a tuned
  note is pulled are choices with fine controls. Harmonies are never turned down by default; the scan asks.
- **Names.** Only default names ("9-Audio", "8-Group") are renamed, and only when approved. The lead vocal is
  chosen one way everywhere (`roles.choose_lead`): among the vocals that play, the one that sings longest of
  those whose vowels move most.
- **Music.** Drum-like tracks aren't checked for spikes; loops that grow louder by design aren't "jumps";
  lasting level changes inside a take are only checked with `smooth --steps`.
- **Intent.** Automation, effects and levels you set are treated as choices. Things you listed as deliberate
  are shown on every review.
- **Undecidable cases** are flagged for a person: a note sung halfway between two pitches, a hit with
  neighbours too close to stretch cleanly, a loop seam that clicks, a steady quiet sound that could be hiss or
  a pad.
