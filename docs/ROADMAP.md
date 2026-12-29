# Roadmap

What is built, what comes next in order, what comes later, and what is not planned. The aim stays the same: help
an independent artist get from recordings to a release quickly, with free tools, and with the person deciding
every change.

**What comes next, in one sentence:** open everything the newest release added in real DAWs and on real songs,
before building anything else on top of it.

## New in 1.0.4

- **Workshop tools (new, not yet heard on real songs):** a lead sheet of your song (bar lines, tempo map, chords with how sure
  each is, sections, how your players sit), then new parts and textures made by rule from it: `drums`, `part` (bass, pad,
  chords, arpeggio, counter-melody, hook), `pulse`, `granulate`, `chop`, `sampler`, `stack`, `reverb`, `echo`, `degrade`,
  `loopbox`, `recipe`, `hear` and `land`, plus `feel` and `humanise`. Every tool previews first and writes nothing without
  `--out`; `land` writes new files or a new project beside yours, never in place. Timing comes from your own players
  (never quantised); generation is opt-in, one command or one button at a time. A Workshop tab in the app and an Assistant
  "make a part" tool (you see the plan and click before anything is written). Three real-time REAPER effects
  (`hypnomix_grain`, `hypnomix_echo`, `hypnomix_reverb`). Not yet tried: real songs, Live opening a set `land` wrote,
  the REAPER effects inside REAPER, and anything judged by ear.

## New in 0.4.5

- **HypnoDAW & App UI / GUI Overhaul:**
  - **Clean single-row top bar (zero horizontal scroll, zero button spill):** Removed `overflow-x: auto` from `.topbar` and organized secondary controls into tidy **File ▾** (Save, Save As, Templates, Collect All, Export) and **Studio ▾** (Follow, Draw, Automation, Clear Solo, Punch In/Out, Count-In, Click settings, MIDI Keyboard, Capture MIDI, Ableton Link & Sync) popovers so every desktop width (`1024px`, `1280px`, `1440px+`) stays crisp and single-row.
  - **Bigger default typography & buttons + `⌘+` / `⌘-` / `⌘0` (`Ctrl+` / `Ctrl-` / `Ctrl+0`) UI scaling:** Bumped base font sizes (`--fs-xs: 12px`, `--fs-s: 13px`, `--fs-m: 14px`) and control heights without touching track height (`--tr-h`) or timeline zoom; wired 5-step in-app UI scaling (`90%`, `100%`, `115%`, `130%`, `145%`) persisted in `hx_ui_scale` with toast feedback.
  - **Original Studio Dark + Amber default & WCAG AA light/grey contrast fixes:** Restored the original `v0.4.2` Studio Dark + Amber palette as the default across both Studio and the main HypnoMix app, and darkened muted/secondary text and active button ink on `light` and `paper` themes to exceed WCAG AA 4.5:1 contrast everywhere.

## New in 0.4.4

Standalone installers ship for Apple-silicon Mac, Intel Mac and Windows; Linux is source only. HypnoDAW's engine
manifest is now per-platform (engine 0.3.0 on Apple-silicon Macs; Intel Mac and Windows remain "Studio coming later"
until their engine builds ship).

1. **HypnoDAW: Ableton Live 12 editing, arrangement, MIDI, mixer and Session parity.** Upgraded clip editing
   (trim, split, duplicate, consolidate, fades, gain and warp workflows), arrangement navigation and track controls,
   piano-roll MIDI editing, mixer routing and colour controls, and Session view clip launching and cue workflows.
2. **7-DAW keymap presets.** Built-in shortcut presets for 7 DAWs, defaulting to Ableton Live, switchable in
   Preferences and reflected in the shortcut reference.
3. **Themes, colour schemes and UI scaling.** 5 app themes × 6 colour schemes, plus independent UI text and button
   scale controls for readability across screen sizes.
4. **Export dialog, Templates and Collect All and Save.** Dedicated Export dialog for bouncing mixes/stems, reusable
   session templates, and Collect All and Save to gather external audio into the session folder.
5. **Live CPU and Disk meter.** Real-time engine CPU and disk usage indicators in the Studio top bar.
6. **CLI assistant provider.** The app's chat can now use a local CLI assistant provider alongside API-key
   providers.
7. **Per-platform engine manifest.** Setup reads a per-platform engine manifest so each OS/architecture resolves its
   own verified engine build cleanly.

## New in 0.4.3

Standalone installers ship for Apple-silicon Mac, Intel Mac and Windows; Linux is source only. HypnoDAW (the
engine add-on, 0.3.0) is for Apple-silicon Macs only in 0.4.3 (Intel Mac and Windows say "Studio coming later").

1. **HypnoDAW: files, clips and notes.** The browser's Places lists the session's audio and folders you add,
   plays a file before you use it, and a file dragged onto a track is imported there. The Clip view draws a clip's
   gain envelope and its warp markers over one waveform: add and drag points, under the same gentle rules as
   automation, and drag a warp handle to move one moment of the audio. Normalize sets a clip's gain to a peak you
   choose. MIDI clips show their real notes, and the piano roll moves, draws, resizes, transposes and deletes them
   without quantising.
2. **HypnoDAW: around the song.** Save As, a list of snapshots and an undo history you can click through. Grid
   and snap choices, a loop brace you can drag, labelled zoom, and track heights you can change for one track or all.
   In the Session view each clip has launch settings. In the Mixer, sends switch between pre and post fader, a solo can
   be exclusive, and a group's menu links gain, mute and solo and adds or removes tracks. ⌘R renames a track, ⌘L loops
   the selected clip, and ? lists every shortcut in one table.
3. **HypnoDAW: plug-ins you can read.** Every plug-in says in a few plain words what it is, and a device shows
   every control it has, with its unit, its default (double-click a knob) and the presets it ships. The round on/off
   button turns an effect on as well as off. A fader held by its automation says so and offers to switch that
   automation off.
4. **MPE comes across.** `import` takes a plain `.mid` file with every channel and its bend, pressure and slide kept,
   and a Live set's per-note expression is carried into HypnoDAW as MPE. The scan has four more MPE checks, and
   the Store marks MPE items three ways (documented, hinted, a tool). Measured on engine 0.2.0 with a made-up file
   looped back into the engine: no controller was attached and nothing was judged by ear.
5. **REAPER catches up.** `colour` proposes and writes its chains for REAPER projects with REAPER's own effects, `ab`
   builds before and after pairs for a REAPER project with HypnoMix's own renderer, and `ab` models three more of
   Live's devices (Saturator, Delay and Reverb, as simple approximations).
6. **Plug-in recommendations.** `plugrecs`, and the app's first pass, suggest a plug-in for each job a track or Main
   still has open: one you have first, then your DAW's own device, then a free Store item. Advice only: nothing is
   written into your project.
7. **A comp from ranked takes, and space checks.** `takes --comp-into` writes the best take of each section into a new
   Live set as clip edits with short crossfades. `devices` also checks delay times against the tempo and reverb low
   cuts, as options to set by hand.
8. **Other DAWs and Windows.** `project` and `scan` read a DAW's plain-text session-info export. On Windows the app
   opens the system's file and folder choosers, and `loop` and `chain --verify` record the output through WASAPI
   loopback, with no extra driver.
9. **Signed updates.** The app checks a publisher signature on the list of checksums before it updates itself, and a
   release cannot be published without one.
10. **Engine 0.3.0 for HypnoDAW** (Apple-silicon Macs):
    - your own plug-ins found by a scan and loaded, with generic controls;
    - instrument tracks, made from the page;
    - a drag-and-drop sampler and an SFZ player (sfizz LV2);
    - writing automation while playing, fixed;
    - a control that cannot be set says so, instead of jumping back;
    - plug-in presets from the engine;
    - live warp (Smooth, Mixed, Crisp), loop-record takes, Dragonfly reverbs, and MIDI clock / Ableton Link sync.
11. **Known limits.** HypnoDAW runs on Apple-silicon Macs only (Intel Mac and Windows show "Studio coming
    later"). A clip's gain envelope cannot be read back from the engine, so the page keeps its own copy for each
    session in this browser. Moving a note does not move its bend, pressure or slide, and the piano roll has no
    expression lanes. `colour` does not write HypnoDAW sessions yet. A re-uploaded older signed release is
    refused on a Mac only.
12. **Not yet tried:** the new Studio pages on a real song through a real interface; the REAPER colour chains and the
    comp set opened in REAPER and Live; `ab` for REAPER, the new device models, `plugrecs` and the space checks on real
    songs; a real session-info export; the Windows choosers and loopback capture on a real Windows computer; a signed
    update from a published release; MPE with a real controller. Nothing new has been judged by ear.

## New in 0.4.2

1. **The app's bar stays on top in HypnoDAW.** Songs, Preferences, Assistant, Wiki, Teacher, Live, Tools and
   Setup are one click away from the DAW view. The first time, the DAW view offers New session and Open session
   instead of an error.
2. **Automation and the tempo map in HypnoDAW.** The DAW view and the Assistant can read and write fader, send
   and plug-in automation and tempo changes, under the same gentle rules as everywhere else: S-curves only, under
   7 dB a second, and a line never more than 3 dB (a trim 4 dB) from where it was before HypnoMix touched it, however
   many edits are made. A bus that carries anything but vocals is never automated. This needs engine 0.2.0
   (Apple-silicon Macs only); Setup offers it.
3. **Harmony tools ask what to line up to.** Vocal stacks move toward the group's average or toward one lead, halfway
   by default, with an amount you choose for timing and for tuning, and the key can be chosen in the review.
4. **Names read HypnoMix everywhere.** The REAPER effects, the Live devices and Studio snapshots show the new
   spelling; projects saved with the old one still work. In REAPER, press F5 in the Add FX window after
   `hypnomix reaper probes install` to see the new names.
5. **Fixes.** The de-esser's cuts no longer drift early in long files at 44.1 kHz; `ab` keeps its temporary sets out
   of your song's folder; several Teacher lessons were corrected against Live and REAPER.
6. **Known problem:** in a render, a Live clip with more than two warp markers plays out of tune by a few tens of
   cents wherever a stretch between two markers is not at the recorded speed. The tuning checks can then flag notes
   in such clips that are fine in Live, so listen before approving a tuning fix there. Nothing is written into a
   project by this. Fixed in 1.0.1: looped clips, systems without Rubber Band and a failed Rubber Band read now keep
   the pitch, and a clip that still cannot is named in the render report.
7. **Not yet tried:** the automation page in a real browser on a real song, the harmony buttons in the Live device
   and the REAPER panel, sound through a real interface, and MPE with real controllers.

## New in 0.4.1

1. **HypnoDAW (beta).** HypnoMix's own DAW has a name of its own, and it is a beta: new, and not everything in it has been tried yet. Setup now asks one question, Standalone or Studio:
   **HypnoMix Standalone** works beside the DAW you already use (Ableton Live, REAPER or another one), and
   **HypnoDAW** has the DAW built in. It is still one app and one installer.
2. **The Studio (beta) engine can be added.** On an Apple-silicon Mac, Setup adds engine 0.1.0 with one click: about 30 MB
   to download, about 105 MB on disk, checked against its fingerprint before it is unpacked. There is no engine for
   Intel Macs or Windows yet; there the app says so and downloads nothing. Its source is public at
   https://github.com/drtranceypants/hypnomix-daw.
3. **Steadier on a shared sound device.** If another program changes the device's sample rate, the engine sets it
   back and keeps running.
4. **Not yet tried:** sound through a real interface, recording from an input, and MPE with real controllers.

## New in 0.4.0

The six changes you will notice most, in plain words:

1. **Projects from other DAWs.** `import` brings a .als, .logicx, .dawproject or .rpp project across as a new HypnoDAW
   session, with the audio copied and a report of what was left out; your project is only read. A .ptx session or an
   .aaf export needs the HypnoDAW add-on, which is not available yet, and no imported session has been opened in a
   released DAW.
2. **REAPER at Live's level.** The HypnoMix Probe, HypnoMix Main, Review and Align windows in REAPER now have built-in
   guides, and `reaper snapshot`, `reaper loop` and `reaper diagnose` do what their Live versions do. `vocallevel`
   measures and writes REAPER projects, and the scan judges each ReaComp and checks the project's structure. Tried in
   REAPER 7.86 on a two-track test project only: not on a real song, not on Windows, not by ear. Run
   `hypnomix reaper probes install` again to get the new windows.
3. **The DAW view, round 2.** Take lanes and comping, groups and sidechains, live meters, cue slots in the Session view
   and an A/B session. `tidy`, `order` and `duck` can write groups and compressors into the open session
   (`--engine --ids`), and `loops` and `variations` can fill cue slots (`--cues`). Tested against stand-in engines and a
   silent development engine only; HypnoDAW is not released, and its add-on is not available yet.
4. **MPE clips.** The scan of a HypnoDAW session lists what may spoil per-note bend, pressure and slide, with one
   fix: values stored so that they glide are held instead, in a new snapshot. Read from the files only; nothing has
   been played on a controller yet.
5. **Tests on macOS and Windows.** The test suite runs on macOS and Windows (Python 3.9 and 3.12) on every push. Tests
   that cannot work on Windows skip there, each with a reason. Linux had a first pass in 0.3.1 and is no longer tested.
6. **Windows fixes the new test runs found.** Reports hide a Windows home path inside saved data; a folder given where a
   file is expected, and a name longer than the file system allows, each end in one sentence; and the Live options
   command keeps the file's own line endings.

## New in 0.3.1

The six changes you will notice most, in plain words:

1. **One app, one installer, and HypnoDAW as an add-on.** There is one download for everyone. HypnoDAW (its engine is a
   separate GPL program) is built but not available yet: when its archive is published it is added from Setup, on a
   click, and checked against a fingerprint before it is used. `hypnomix engine` shows or removes it.
2. **Reporting a problem.** `report` and the app's Report button write a bug report, or the record of a crash, on your
   computer and show it to you first, with paths, names and keys hidden as far as HypnoMix can tell. Nothing is ever sent:
   you copy it, save it or paste it into the project's issue page yourself.
3. **A guided tour in the DAW page.** Short, optional spotlights on one real control at a time (first look, edit a
   region, mix, scan and review, ask the Assistant, save and export); they never change your song.
4. **A bigger Store.** 69 free plug-ins and sounds (it was 26), an MPE mark and filter, a bare installer package as the
   download where there is one, and a plain note where an item needs one.
5. **The wiki on GitHub too.** The same pages as the site's and the app's Wiki, built from the same sources and pushed to
   the repository's GitHub wiki by a workflow. That workflow has not run yet, and it needs a one-time setup first (its
   header says what to click).
6. **One name.** The product is HypnoMix and its own DAW is HypnoDAW; the old name of what that DAW is built on appears
   only where the licence needs it.

## New in 0.3.0

The ten changes you will notice most, in plain words:

1. **The Store (Mac only).** `store` finds and installs free plug-ins and sounds from their publishers' own pages, checks
   each download against a fingerprint before it installs, and keeps a list so it can remove them again.
2. **Live sets into HypnoDAW, and mastering in it.** `als2ardour` turns a Live set into a new session folder (the
   set is only read; EQ Eight, Glue Compressor, Saturator, Utility and Limiter carried with their settings, checked by unit
   tests and on real Live sets parsed read-only, not yet opened in a released DAW); `chain master --ardour` builds the mastering chain in the open HypnoDAW session.
3. **One download today.** The Assistant installer is the only download. The full app, with its own DAW, is built but not
   out: the download page does not offer it, and nothing in the Assistant adds it.
4. **Broken audio is refused in one sentence.** A file that is empty, has NaN in it, has more than five channels, or
   cannot be written to the `--out` folder stops the run with exit code 2 and one line saying what to fix.
5. **Earlier outputs are never replaced.** A second run makes a numbered new file ("(master 2)", "(2)") beside the first.
6. **`fix` says plainly what it did not do.** What FAILED, what is by hand, "nothing was written", and `--dry-run` with
   `--approve`; no phantom version in the history.
7. **Vocal-level findings are by hand.** Approving one in the review writes nothing by itself: `vocallevel --apply`
   writes the volume automation into a new set.
8. **Disk care.** The app's own temporary folders clear themselves after a day, and a button clears old leftovers.
9. **Rubber Band is checked.** `tune` stops with one line when it is missing, `doctor` lists it, and the Live rows are
   optional when you have no Live.
10. **Long scans come in pages.** `fix --list --undecided --top 15` and `fix --show ID`; in the app, a review of more than 150
    cards builds them 100 at a time (the standalone review page does the same above 300 findings).

## Checked where

- The Live devices and the Live fix paths were tested in Live 12.
- REAPER support was tested in REAPER 7.86.
- Everything newest passes unit tests and HypnoMix's own structure checks on synthetic data. On 2026-11-26 the REAPER
  files the newest code writes (the demo project, a project written by `fix`, masking cuts as ReaEQ bands, the
  hand-off marker and the A/B project) were opened in REAPER 7.86 and read back through its API: no offline media, and
  everything matched what HypnoMix wrote. On 2026-11-26 the newest REAPER parts were also tried in REAPER 7.86 on a two-track test project, never a real song and not judged by ear:
  the HypnoMix Probe, HypnoMix Main, Review and Align windows opened and their guides were captured by screenshot (not
  clicked through by hand); `reaper snapshot`, `diff` and `restore` were exact; `reaper loop --ab` measured its change
  and `--revert` put the mix back; `reaper diagnose` put every solo back (no project with folders was tried); a ReaComp
  written by `fix` and the `vocallevel --apply` envelopes read back as written. Not checked: clicking the windows by
  hand, Windows, ReaGate and ReaLimit settings, and `diagnose` with folders. The new Live sets (hand-off locators, the EQ Eight band, colour chains) have
  not been opened in Live, the `.ardour` snapshots have not been opened in a released DAW, the new tools have not been run on
  real songs, and nothing new has been judged by ear.
- DAW mode (the HypnoMix engine, the DAW view and the Assistant on it), the Store, `als2ardour`, `import` and
  `chain --ardour` were checked by unit tests on synthetic data and stand-in servers, and DAW mode against the real engine on its silent
  test backend only. No session written by `als2ardour` or `import` has been opened in a released DAW (for `import`: checked: .als through als2ardour's own tests; .logicx decoded from real packages saved by version 10.7, with fader values, mutes, plug-in names and region places compared with the window image each package stores of itself (the program that made them was not run), and one of them imported, opened in the HypnoMix engine on its silent test backend and its tracks, faders and regions read back; .dawproject, .rpp, .ptx and .aaf only with files made by the tests or stand-in readers.), and nothing was tried
  through a real sound card, in recording, or with real MPE controllers. The first engine (0.1.0) is published for Apple-silicon
  Macs only; adding it from Setup on an installed app, signing and notarising it, and Intel Macs have not been tried.
- Round 2 (take lanes and comping, groups and sidechains, the meter stream, the Session view's cue slots, the A/B session, and the `--engine` / `--cues` forms of `tidy`, `order`, `duck`, `loops` and `variations`) was tested against stand-in engines in the unit tests and against a development build of the engine on its silent test backend with a made-up session. Not verified: the meter stream inside the Mac app's own window (a same-origin WebSocket under the page's `connect-src 'self'`; if that window refuses it, the meters fall back to polling) and its reconnect after an engine restart, any of it on Windows or with real audio hardware, and anything by ear (comp crossfades, cue launches, the A/B level match, the duck and sidechain settings).
- The Workshop tools (below) are checked by measurement on synthetic songs with known chords, timing and rests. Chord reading has not been
  measured on real recordings, the Live path of `land` has not been opened in Live, the REAPER project it writes is checked by hypnomix reading
  it back (and opened once in REAPER 7.86 on a test song), the real-time REAPER effects were checked as text and by arithmetic (not inside REAPER), no Workshop tool has been
  run on a real song, and nothing they make was judged by ear.

Items marked *(to verify)* below rest on research that has not been tested here yet.

## (a) Built

One line per area. Each command's own help (`hypnomix <command> -h`) and its wiki article say how it works.

- **The first pass:** `scan` (a Live set, a REAPER project, a HypnoDAW session, or a folder of recordings), `ab`,
  `review`, `fix`, `history` (every version, undo into a new file), `watch`, `prefs`, `taste`, `profile`. `fix --list`
  pages through a long scan and `fix --show ID` prints one finding in full.
- **Around the scan:** `preflight` (the files before any work), `demo` (a 40-second song with labelled problems, to
  learn the loop on nothing of your own), `handoff` (the by-hand list in your DAW's words, with markers).
- **Grooves:** `groove` extracts a 1- or 2-bar groove (timing per 16th, velocity accents) from a MIDI clip or audio and
  applies it gently (halfway by default) to a Live set or REAPER project (new file) or a HypnoDAW region (one undo
  step). Checked with synthetic fixtures and a mock engine only; not opened in Live, REAPER or a running engine.
- **Clean-up in a set:** `smooth`, `edges`, `clicks`, `name`, `order`, `tidy`, `unroll`, `devices` (including delay-time
  and reverb low-cut checks for Live, REAPER and HypnoDAW; in REAPER only a ReaEQ high pass counts and ReaDelay is
  not read; checked on synthetic fixtures, not yet on real songs),
  `distortion`, `sidechain`, `duck`, `automation`, `check`, `diff` (Live sets, REAPER projects, and HypnoDAW
  sessions; unit-tested on synthetic projects).
- **Vocals and recordings:** `tune` (with the chord check), `key`, `vocalign`, `alignset` (and the Hypnomix Align
  device and panel), `voices`, `cliplevel`, `vocallevel`, `deess`, `breaths`, `dehiss`, `cleanup`, `clipmatch`,
  `takes` (including `--comp-into SET.als` to write a comp track into a NEW Live set as clip edits on your own take
  clips with 10 ms crossfades moved off word-initial consonants; unit-tested on synthetic `.als` sets, not yet opened
  in Live or judged by ear), `soundcheck`.
  `cliplevel` and `clipmatch --project` also work on REAPER projects and HypnoDAW sessions (same limits, a new
  project file or snapshot, structure-checked; checked on synthetic projects only, not opened in the DAWs).
- **Workshop (new parts, textures and spaces from your own song):** `leadsheet` (the song on one page, read from a recording, a Live set, a REAPER
  project or a HypnoDAW session, or typed; questions you answer; approval; a click to check the bar lines), `chords`, `feel` and `humanise` (the shared feel layer:
  measured, never quantised, white jitter only); `drums`, `part` (bass, pad, comp, arp, counter-melody, hook) and `pulse` (MIDI takes and sketches);
  `granulate`, `chop`, `sampler`, `stack`, `reverb`, `echo`, `degrade`, `loopbox` and `recipe` (audio, level-matched, true-peak safe); `hear` (a part in your
  song at a matched level, with a click) and `land` (new files, or a new REAPER project, Live set, or HypnoDAW `.ardour` snapshot beside yours, never in place); the Workshop tab in the app;
  `askpart` (the Assistant asks for a part in plain words, the rules write every note); three real-time REAPER effects (`hypnomix_grain`, `hypnomix_echo`,
  `hypnomix_reverb`). The Workshop group of the command list holds 18 of them. Everything is made by rule: no AI model, no downloaded sound.
- **Feel and variety:** `timing`, `tighten`, `tempomap`, `loops`, `breathe`, `variations`, `borrow`, `motion`, and
  `colour` (Live sets, REAPER projects and HypnoDAW sessions; `double`, a new switched-off MIDI track doubling a melodic line from `midi`, now writes into Live sets with Drift, REAPER projects with `<SOURCE MIDI>`, and HypnoDAW sessions with `interchange/.../midifiles/*.mid`, all structure-checked on synthetic data; REAPER chains use stock JSFX, checked by unit tests and structure checks only, loading them in a running REAPER is still to do; Studio snapshots verified by unit tests and read-back, not yet opened in a released DAW). `tighten` also reads REAPER projects and writes stretch markers into a new project (unit-tested on synthetic data only: a run in REAPER is still to do, and it is not judged by ear).
- **Engineer and master:** `automix`, `balance`, `master`, `chain` (Live, REAPER, and with `--ardour` the HypnoDAW session), `rebalance`, `tonal`, `harsh`,
  `masking` (an approved cut is written as an EQ Eight band in Live or a ReaEQ band in REAPER, in a new file),
  `match`, `reference`, and `--plan` for `prep`, `automix` and `master`.
- **Release:** `translate`, `qc`, `release`, `versions`, `compare`, `album`.
  A stems null check (`python -m hypnomix.session.stemcheck STEMS --mix MIX.wav`, not a listed command yet; meant
  to become `bounce --check`) aligns the stems with the mix, reports the leftover overall and per section, names the
  likely cause and writes it into `stems.json`. Checked on synthetic stems only (a missing stem, a limiter with and
  without makeup gain, offsets, sample rate, channels, 16-bit dither); not yet on a real export from Live or REAPER.
- **Free plug-ins and sounds (Mac only):** `store` (`search`, `info`, `install`, `uninstall`, `updates`, `check`).
- **Live set into HypnoDAW, and chains there:** `als2ardour` (a new session folder and an import report),
  `inventory` (read-only device and plug-in parameter inventory for `.als` as JSON and Markdown, checked by unit tests on synthetic sets),
  `chain master --ardour` (the mastering chain built in the open HypnoDAW session), and
  `chain strips --ardour` / `--session` (channel strips with ACE EQ, ACE Compressor, gentle ACE Expander on noisy vocals and drums, and HypnoMix Utility, plus tempo-synced ACE Delay and ACE Reverb with an ACE EQ low cut on return buses, into a new snapshot or over MCP; checked by unit tests on generated sessions and a stand-in MCP server, not yet opened in a released DAW or judged by ear).
- **DAW mode, for Apple-silicon Macs first:** `app --daw` runs the HypnoMix engine (the DAW's audio engine, a separate program) and
  drives its open session from the DAW view and the Assistant. It is an add-on added from Setup; the engine (0.5.0) is
  for Apple-silicon Macs, with a beta for Intel Macs and Windows.
- **Previews:** `ab` builds before and after pairs for clips, tuning, timing nudges, masking cuts and changes to nine
  of Live's stock devices (labelled as a model of the device; Saturator, Delay and Reverb are simple approximations,
  checked by unit tests on synthetic signals and fixtures, not yet judged by ear), and for REAPER `.rpp` projects (clip fixes, repaired
  recordings, timing nudges, ReaComp device/sidechain changes and ReaEQ masking cuts, using HypnoMix's own renderer;
  checked by unit tests on synthetic `.rpp` projects with generated audio, not yet judged by ear on a real song);
  `abset` puts every fix next to yours inside Live (or in a new REAPER project);
  `plugrender` and `plugins` bring your own VST3 and Audio Unit plug-ins in.
- **Inside Live:** `live`, `loop`, `diagnose`, `probe` and the Max for Live devices (HypnomixProbe, HypnomixMain,
  the review device, Hypnomix Align).
- **REAPER:** `project`, `scan` and `fix` on an `.rpp` (a new project), `reaper` (the bridge, HypnoMix Probe and
  HypnoMix Main, the A/B review panel, the Align panel, `snapshot`, `loop`, `diagnose`), `chain --reaper`.
- **HypnoDAW:** `project` and `scan` on a session (`.ardour`), and `fix` writes approved fades, gain, dips and
  fader, pan and mute moves into a new `.ardour` snapshot.
- **Session-info text exports:** `project` and `scan FOLDER` read a commercial DAW's plain-text session-info export
  (tracks, clips with source file names and times in min:sec, timecode, samples or bars|beats, markers, tempo if
  present), read-only and fail-soft (unknown sections skipped with a note). With full-length track exports named like
  the tracks next to the `.txt`, each clip plays its own span of the export. Not checked: the export has no offset into
  a clip's source file, so an edited clip read from the session's audio files plays from the file's start (noted in the
  project's warnings). Tested on hand-made exports and generated audio only; not yet tried on a real export from that DAW.
- **The app and teacher mode:** `app` (the first pass by clicking, with system file and folder pickers on macOS and Windows; the Windows PowerShell dialogs are checked by unit tests with mocked subprocesses and not yet clicked through on a Windows desktop), the Assistant and the optional Listener, and the
  Teacher tab: three courses per DAW, including the complete course A to Z.
- **Your own profile in the scan:** `scan --mix` compares the mix with your own profile ranges (built by
  `profile build`); `--no-profile` skips it, and `prefs set taste.profile=off` turns it off for every scan.
- **Tested Live versions:** HypnoMix has been tested with Live 11 and Live 12. A tool that writes a new set refuses
  one saved by a newer major version of Live than 12 unless forced (the environment variable `HYPNOMIX_FORCE_LIVE_VERSION=1`, or
  `--force-live-version` on a command that has it); reading and scanning still work, with one warning line.
- **Stem finishing (a library, no command yet):** naming patterns, tails (fixed or `auto`), sample rate, 16/24/32-bit float
  with TPDF dither, mono when left and right match, and `stems.json` with levels and the add-up check against the
  mix (see WORKFLOW.md, "Finishing exported stems"). Checked on generated audio; not yet called by an export or run
  on stems from a DAW.
- **Safety and care:** a security pass (the Assistant runs only read-only commands without a click, wiki content is
  cleaned, updates are checked harder, and updates verify an Ed25519 publisher signature `SHA256SUMS.txt.sig` over
  `SHA256SUMS.txt` with `tools/sign_sums.py` for offline signing — checked with RFC 8032 vectors, simulated update
  feeds, and a placeholder-key release guard that publish-release runs, with the signature check, before it publishes a
  draft; not yet checked with a real published release key or on GitHub's runners; the signed list names no version, so
  a re-uploaded older signed release is refused on a Mac only), automatic disk care, and a private access token for shared computers
  (`hypnomix/app/access.py`: owner-only token file, `HttpOnly; SameSite=Strict` session cookie, no token in URLs or
  command lines, and the `access.ask_code` Preferences switch; checked by unit tests on macOS
  or in a multi-user browser session).
- **Windows loopback capture:** `loop` and `chain --verify` capture the default Windows WASAPI output in loopback mode
  behind the same `record()` helper Mac uses with BlackHole (device selection and one-sentence refusal tested with
  mocked device lists; real Windows WASAPI capture not yet tested on Windows hardware).
- **Offline render with many warp markers:** `render` stretches each segment between warp markers with Rubber Band
  (when installed), keeping pitch, landing hits (including markers on hits at +-20%) within 3 ms of their markers,
  and keeping held notes (196 Hz and 55 Hz bass) within 2 dB across joins (looped clips and systems without
  Rubber Band keep the pitch too, through a phase vocoder per segment; the old varying-speed read is a last resort that
  says so in the render report). Verified by unit tests on synthetic audio; not yet judged by ear on
  real songs.

### Why the review is the product

The loop (scan, hear, approve, apply, measure again) is the same for every DAW: the same findings, the same
decisions, the same "new files only". What HypnoMix cannot change in a DAW becomes a to-do in that DAW's own words
(`handoff`). That is why a folder of exported tracks from any DAW already gets most of the value.

- **`export-project`** (HypnoDAW session to a new .dawproject or .rpp). Built. Checked: round trips through HypnoMix's own .dawproject and .rpp readers on synthetic sessions (tracks, region times to 1 sample, gains, sends, markers, tempo points, MIDI notes). Not checked: opening the output in another DAW. Region gain is carried in .rpp only; plug-ins are named, not translated.

## (b) Next, in order

1. **Open everything the newest release added, in real DAWs and on real songs.** The REAPER files were opened in
   REAPER 7.86 and read back on 2026-11-26 (see "Checked where"); what is left is to judge them by ear and run them on
   real songs. The items still to open: the new EQ Eight band for masking cuts in Live; the handoff locators in a Live
   set; the colour chains in a Live set; `balance` on a real folder of stems; the `.ardour` snapshots, opened in
   a DAW that reads them (the snapshot opens without a warning, the audio is found, fades and gain are as written, the pan goes the
   way round expected with azimuth 0 on the left, the trim is unchanged), plus a session saved by a DAW that reads them, with
   HypnoMix's renders compared with its own export; `release`, `compare`, `versions`, `album`, `preflight` and
   `demo` on real music; the sets written by `tempomap`, `loops`, `variations`, `motion` and `borrow`, opened in
   Live and judged by ear; a session made by `import` from each file type, opened in a released DAW; the REAPER windows clicked through by
   hand, and on Windows; an MPE clip played on a controller after the glide fix; and take lanes, cue slots, the A/B
   session and the meters on real audio hardware, judged by ear.
2. **`colour --family double` beyond Live (built; needs real-DAW listening):** now writes muted MIDI doubling tracks into Live sets (Drift), REAPER `.rpp` projects (`<SOURCE MIDI>`), and HypnoDAW `.ardour` snapshots (`interchange/.../midifiles/*.mid`), structure-checked on synthetic data; opening in each DAW and judging by ear is next.
3. **HypnoDAW, hands-on:** Done in 1.1.0 (beta): Studio engines for Intel Macs and Windows x64. DAW mode needs the engine add-on. Its engine (0.5.0) is for Apple-silicon Macs,
   with the beta for Intel Macs and Windows. With it, the app drives the open HypnoDAW session (regions, mixer, plug-ins, the review loop) and
   `chain --ardour` builds both mastering and mix chains there (ACE EQ, compressor, expander, delay, reverb, effects buses and sends); next is opening it on more real songs. Intel Macs get the normal installer (macOS 11 or later), and HypnoDAW on Intel is beta.
4. **Windows parity, checked on Windows:** releases ship for Mac and Windows. The Windows file and folder choosers and
   loopback capture (WASAPI) are built; trying them on a real Windows desktop with real audio hardware
   is next.
5. **The Workshop tools, opened and heard.** Open the sets `land` writes in Live, and the projects in REAPER; run every Workshop tool on real songs,
   not synthetic ones; and judge what they make by ear, with the people whose songs they are. Chord reading in particular has to be measured on real
   recordings before its accuracy is quoted for them.
6. **A model that writes notes itself, as an option.** Today a model only chooses and tunes the settings of the rule-based Workshop tools (`askpart`); it never writes a note.
   A model that proposes the notes would be a separate, plainly labelled choice that the person switches on, never the default, and its output would go through the same
   report, `hear` and `land` steps.
7. **Real-time devices for Live.** The grain, echo and reverb exist as REAPER effects. Next: Max for Live versions of them, and a Live path for `land` that has been
   opened in Live (the set `land` writes has been checked by re-reading it, never opened in Live).
8. **More DAWs for `land` (HypnoDAW built; needs real-DAW open check):** `land` now writes files and import notes for any DAW, a new REAPER project, a new Live set, and a new HypnoDAW `.ardour` snapshot (with MIDI and audio placed under `interchange/<session>/`, structure-checked and read back through `project.load`). Opening the written HypnoDAW and Live sessions in the DAWs is next.


## (c) Later

- **A DAW with a session-info text export** (a widely used commercial one). Read: built (see (a) Built: session-info
  text exports), with no app control, so it works on every edition. An open-source reader for session files exists and can be an optional extra
  *(to verify: what it covers)*. Then drive: the official scripting SDK (a local service, in every edition since late
  2022 *(to verify)*): read the track list, add markers at each finding, import repaired audio as new tracks, bounce
  for a re-scan, and "save session as" before any write. Read-only by default; every write approved. It does not
  appear to control plug-ins or write automation *(to verify)*, so tone and dynamics moves stay as rendered audio or
  to-dos. The SDK's interface file has its own licence: the person downloads it rather than HypnoMix shipping it.
- **A DAW with an undocumented binary project bundle** (a commercial one for Mac). The project is a closed bundle.
  Read: built (`import` decodes tracks, faders, pans, mutes, insert names, regions and tempo from the saved package;
  read-only, fail-soft, and it needs upkeep with each release of that DAW). Writing the file is not safe and not
  planned. **Live control and readback: in progress (beta, `hypnomix logic`, see `docs/LOGIC.md`).** It is built on
  the logic-pro-mcp server (MIT, by its own authors, built separately; it works the open app through the macOS
  accessibility interface and reads every write back as State A, B or C). Phase 1: status, a live read of tracks
  (fader, pan, mute, solo), inserts and the readable stock parameters, tempo and markers, beside the saved file with
  disagreements flagged; and fader, pan and mute moves, each approved, at most 3 dB (pan 0.25) per run, read back, and
  never saved. Checked live on a stock template: the fader law measured step by step, fader and pan moves read back;
  mute runs only with the DAW in front (it can fall back to keystrokes). Next:
  plug-in parameter writes, inserting plug-ins, bounce and export for a re-scan, and packaging the server for people
  who do not build it. Where its built-in assistants help, the review says "run this, bounce, and I'll measure the
  result".
- **A pattern-based DAW with a MIDI controller scripting API** (a commercial one for Windows and Mac). Read, drive and
  write mixer moves through the flstudio-mcp project (MIT, github.com/rosasynthesiz/flstudio-mcp): a controller script
  that runs inside the DAW, spoken to with SysEx over a pair of virtual MIDI ports. It reads the mixer (levels, pans,
  mutes, routing) and plug-in parameters, and its writes are read back. The same rules as the live link above: report
  first, one approved move at a time, small moves, read back, never saved by HypnoMix. It needs that DAW installed (and
  the script copied into its hardware-scripts folder, which the person does), plus a virtual MIDI port pair (built into
  macOS; a free driver on Windows). Not started.
- **A local, open-weights listening model**, so notes by ear need no cloud model. Advice only, labelled as such,
  never a source of numbers, run on the person's own computer.

### Which DAW can do what

| DAW | read the project | write your approved fixes | drive the open app |
|---|---|---|---|
| Ableton Live | yes (`.als`) | yes: a new `.als` | yes (AbletonOSC, the Max for Live devices) |
| REAPER | yes (`.rpp`) | yes: a new `.rpp` | yes: through the bridge |
| HypnoDAW | yes (`.ardour`) | yes: a new `.ardour` snapshot (not yet opened in a released DAW) | yes, in DAW mode: the open HypnoDAW session (an add-on; Apple-silicon Macs, and beta on Intel Macs and Windows) |
| A commercial DAW with a session-info text export | yes: session-info `.txt` (read-only; tested on hand-made exports only) | audio folders only today | later |
| A commercial DAW with a closed binary project | yes, read-only (`import`), and live from the open app (beta: `logic read`) | audio folders; fader, pan and mute in the open app (beta: `logic set`, approved, read back, never saved) | in progress (beta): `hypnomix logic` through the logic-pro-mcp server |
| A pattern-based commercial DAW with a controller scripting API | audio folders only today | audio folders only today | later (the flstudio-mcp controller script) |

`land` (the Workshop tools) writes files and import notes for any DAW, a new `.rpp` beside a REAPER project, a new `.als` beside a Live set, and a new `.ardour` snapshot beside a HypnoDAW session (the Live and HypnoDAW snapshots are structure-checked and read back, not yet opened by hand in the DAWs).

For any DAW, `hypnomix scan FOLDER` on exported tracks works today: review, `fix` writes repaired copies, and
`handoff` turns what must happen in the DAW into a checklist in that DAW's words (with markers: a MIDI file and a
CSV when there is no project to write into).

## (d) Not planned

- Changing a project file in place, in any DAW.
- One-click "finish my song". Every assistant in this field that people trust keeps its moves visible,
  editable and reversible; the ones people abandon act as a black box.
- Anything that sends audio off the person's computer without asking each time.
- Naming or depending on paid plug-ins.
