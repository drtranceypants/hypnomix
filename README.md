# HypnoDAW & HypnoMix

**HypnoDAW is a free, open-source desktop DAW for Mac and Windows with HypnoMix — our Plugin Suite and DAW companion — built in. Or use HypnoMix with Ableton Live, REAPER, and other major DAWs.**

Website & downloads: **[hypnodaw.bradfieldenterprises.org](https://hypnodaw.bradfieldenterprises.org)** (also at [hypnomix.bradfieldenterprises.org](https://hypnomix.bradfieldenterprises.org))

What you can do in **HypnoDAW**:

1. **Record and play:** voice, instruments, software instruments, notes, beats and loops.
2. **Get new parts that follow your playing:** select four bars and ask for drums, bass, guitar or keys. Each take lands on its own new track.
3. **Remix and sample:** hear a clip in another style with a free music model on your own computer, split a song into stems, turn audio into notes, chop a clip onto up to 64 pads.
4. **Find sounds and effects:** our own plug-ins, the Amp & Tone Studio, free instruments from the Store, 20 genre starting points.
5. **Mix and master:** Review finds clicks, late hits, flat notes and clashing sounds. You say yes or no to each fix, and can take it back. Then master for release.
6. **Ask, learn and share:** an Assistant (AI is optional), a free course, and songs your bandmates can hear and mark up on their phones.

**HypnoMix** brings the helper to the DAW you already have: listen to your versions and rate them, talk about your song, fix what is off, mix, master and make new parts, plus our own plug-ins. It works with Ableton Live and REAPER directly, and with any other DAW through exported tracks.

You play and you decide. New parts and fixes go on new tracks or into new files, and your recordings are never written over. Click through the app yourself, or let an AI agent drive it: Claude Code, Codex, Cursor, or a free model on your own computer.

Have a folder of raw stems? Hand it over and get back a cleaned, balanced, mastered song, with notes that explain every move in plain words. New to production? The [free course](https://hypnomix.bradfieldenterprises.org/wiki/#teacher) teaches the craft from scratch.

**HypnoDAW** (formerly HypnoMix Studio) is our full desktop DAW — bundled in the HypnoDAW installer or available as a 1-click add-on from Setup in HypnoMix (Plugin Suite and DAW companion) (see Install below for what it is built on and where it runs today).

Made by **Dr. Trance**.

```
hypnomix automix "My Song stems/" --reference "song I love.wav"
```

```
prep pass (clicks, clipping, plosives, breaths, noise, silence, fades) …
  Kick          kick          (by name)
  Bass DI       bass          (by name)
  Gtr L         guitar        (by name)
  Lead Vox      lead vocal    (by name)
  …
→ My Song (automix).wav · My Song (master).wav · MIX NOTES.md · recipe.json
```

## What's new in v2.3.2

`v2.3.2` adds multi-instrument + drum Audio-to-MIDI (**Dettato**), zero-config **LiveOSCQuery** auto-detection for Ableton Live 12.1+, deeper masking/phase findings, REAPER & HypnoDAW MIDI doubling and Workshop landing, plus a deep speed, reliability, and security hardening pass (see [CHANGELOG.md](CHANGELOG.md)):

- **Dettato multi-instrument + drum Audio-to-MIDI (`Setup → Extras`, Apache-2.0, Python 3.10+):** right-click any audio clip and pick **Split by Instrument (Dettato)** to transcribe polyphonic instruments and drums together in a single pass onto per-instrument MIDI tracks (reversible with one Undo).
- **Auto-detected LiveOSCQuery (MIT, port 7120):** connects automatically to Ableton Live 12.1+ when LiveOSCQuery is running (with root-tree and 2 MiB safety guards, falling back seamlessly to AbletonOSC), shown in `hypnomix doctor` and the app's Live tab.
- **Buried parts & phase sum-deficit checks (`buried-*`, `phase-sum-*`):** `scan` and `masking` ignore reverb/delay/aux returns, flag buried leads and correlated phase sum loss, and render dedicated badges in Review plus DAW-specific checklists in `handoff`.
- **REAPER & HypnoDAW parity:** `hypnomix colour --family double` now writes muted MIDI doubling tracks into `.rpp` and `.ardour` snapshots, and `hypnomix land --to ardour` lands Workshop parts directly into new HypnoDAW snapshots.
- **Faster, steadier, safer:** 7.4× faster `session/render` import, 3× fewer STFT passes in `masking`, 60 s GPU-probe caching in HypnoJam, NumPy `<2.6` / Numba compatibility fix, macOS WebKit zoom overflow fix (`0 px` overflow at 70/100/130%), and strict session-path / symlink / unlock / Studio Link / Remix Desk security hardening.

## What's new in v2.3.1

`v2.3.1` ships the working local **HypnoJam** AI bandmate engine via `mrt.cpp` v0.5.0 (MIT) + Magenta RealTime 3 (CC-BY-4.0 weights) plus Silent Guide Track routing and MRT2 MIDI-to-audio support (see [CHANGELOG.md](CHANGELOG.md)):

- **HypnoJam 1.9 GB local engine (`Setup → Extras`):** pre-built `mrt.cpp` v0.5.0 runtime + quantized MRT3 GGUF models with pinned SHA-256 verification for Apple Silicon Macs (Metal), Windows (CUDA/Vulkan), and Linux (Vulkan).
- **Offline bar-aligned MRT3 accompaniment & MRT2 MIDI-to-audio:** render accompaniment that follows your human-played audio clip (faster than real time on M1 Max Metal) or generate audio from MIDI notes right from the HypnoJam drawer, always writing to new non-destructive WAV files.
- **Silent Guide Track:** feed a muted chord, click, or bass guide track pre-fader into HypnoJam so it locks onto your harmony and feel without the guide leaking into your mix.
- **Windows reliability fixes:** hardware-only Vulkan GPU detection and closed XML file handles in `daw_clip_line.py`.

## What's new in v2.3.0

`v2.3.0` is the Human-First AI Studio: you play and decide, and the AI backs you up without recording over you (see [CHANGELOG.md](CHANGELOG.md)):

- **Human Feel and new parts for a few bars:** select some bars and ask for drums, bass, guitar or keys that follow your timing. Each take goes on its own new track.
- **Remix a clip on your own computer:** describe a new style for a clip, and a free music model plays it on a new track. One download (2.6 or 3.7 GB), then no internet needed.
- **Deep Stem Splits:** drums into kick, snare, toms and cymbals, a vocal into lead and backing, or a vocal without its room sound. Your original stays, muted. The splitting models are an optional extra (Setup → Extras).
- **Time Travel:** save a milestone, then restore it or turn it into a second version. Your current mix is always backed up first.
- **Amp & Tone Studio:** ready-made rigs, `.nam` amp captures, your own cabinet files, and Tone Match from a clip you love.
- **20 Auto-Mix & Master Genres:** gentle starting points that keep your loud and quiet moments, shown before anything changes.
- **Voice Convert (early feature):** your performance in another voice, on your own computer, with a free voice engine you install yourself.
- **Share & Mobile Collab:** bandmates on your Wi-Fi scan a code and hear the song in their phone's browser, mute parts to practise, and leave notes, while HypnoDAW is open. Recording on the phone needs a Remote Bandmates link, through a collab site you have a host key for.
- **HypnoMix without the DAW is one workspace:** a chat that shows its work, and the **Listening Zone** beside it. Play every
  version of your songs as a list or a radio, compare two at the same spot, give stars, leave a note at a second, and send it to
  an AI agent to fix, once you have switched that on. A guided setup in the chat gets a newcomer started without any AI.
- **Next-step & per-view suggestions, streaming chat, voice input, audio drop, and drag-to-dock Assistant:** replies and
  reasoning summaries stream live across every view with plain-English tool rows, rich cards (choices, A/B, fix lists,
  background jobs, files, and slices), push-to-talk voice input (`⌥⇧V` / `Alt+Shift+V`) with hands-free A/B commands,
  drag-and-drop audio files and folders with local loudness/key analysis (copied into `assistant/attachments/`, originals
  untouched), message queuing with **Send now**, `/` commands, 3–5 selection-aware suggestion chips per view (including
  **Make a sampler instrument from slices** for clips or whole tracks, up to 64 HypnoSampler zones with slice auditioning
  before build), and a floating or edge-snapping chat window (left, right, bottom, or floating—by drag, menu, or keyboard).
- **Human-first starting taste & guided first sessions:** every new remix starts by keeping all of your song's own parts and
  structure, adding light layers that follow your players' timing at or up to 3 dB under your parts (clear of the voice), with
  no separated stems in the audio and few effects — while bold choices stay one click away. On your first three sessions of each
  kind, the Assistant and Remix Mode ask one short question at a time with clickable options, then taper off. Switch any default
  or guidance off under **Memory & Tastes**.
- **Guided Review & Quick Listen (default Review):** Review now opens as one full-window guided chat by default, with an
  **Advanced layout** toggle remembered per person (existing users keep their layout with a one-time "Try guided Review"
  note; floating the chat reveals Advanced layout underneath). **Quick Listen** ranks what the scan found and measures the
  bounce, while a background deep scan runs the checks the first scan left out and looks again at tracks you edited
  meanwhile. The cloud Listener hears an excerpt only if you agree to it on its card. Findings arrive one by one as A/B
  cards (**Approve · Skip · Change it · Undo**, with level-matched clips once they are made) that feed Taste Memory, with matching CLI (`hypnomix review quick|start|status|findings|apply|skip|undo|ab|deeper`) and read-only MCP tools (`review_quick`, `review_status`, `review_findings`).
- **Taste Memory:** rate a remix, undo a change or say "less bass". Said twice, it becomes a lesson, and the next remix or
  timing fix starts there. The app says so, and one click undoes it.
- **Connect my agent:** Setup shows the exact line for Claude Code, Codex, Gemini CLI, Antigravity and Cursor, so your AI
  program knows your taste too.

## What's new in v2.2.0

`v2.2.0` adds custom AI instruments and effects to HypnoDAW, makes Remix mode follow your song more closely, and fixes many bugs (see [CHANGELOG.md](CHANGELOG.md)):

- **Custom AI Instruments and FX Racks:** describe a sound and HypnoDAW builds it from its own plug-ins, with 8 named knobs. If a build can't finish, it removes what it added and says why, so trying again never piles up tracks.
- **Remix mode follows your song:** the remix parts follow the chords your tracks really play, drops come from your real drums, one-step Remix works on a whole song of any length, and the sample-flip tracks (reverse swells, chops) now get their sound.
- **Faster:** the Release Gate's checks run side by side and Remix makes its parts side by side, both with the same results.
- **Steadier HypnoDAW:** engine 0.6.2 reports its real version, a busy computer no longer switches off a plug-in, slow engine starts are waited for, and a render says when a plug-in did nothing in it.
- **Easier to use:** the Assistant folds to a one-line bar in a small window, the HypnoRemix Live device shows all its controls, and messages are plainer when something is missing.

## What's new in v2.1.2

`v2.1.2` makes Remix mode smarter, the app faster and easier to read, and the Assistant's memory safer (see [CHANGELOG.md](CHANGELOG.md)):

- **Smarter remixes:** HypnoDAW's Remix mode now checks its own mix with the Release Gate, the same checks as the HypnoRemix Live device, and settles the new tracks' levels (never more than 3 dB) before adding them. The critic no longer chases problems your song already had, and stops for good on a move that changed nothing, so it needs fewer passes and makes gentler moves.
- **Faster:** pitch tracking does about 30% less work and a Remix render takes about 40% less time, both with the same results.
- **Easier to read and use:** text meets the WCAG AA contrast minimum in all 12 themes, Mixer knobs stay a usable size in a small window, the empty Session and Mixer offer a + Audio track button, and the app opens without the layout jumping.
- **A safer Assistant memory:** a damaged memory file is kept aside instead of overwritten, a short forget word can't wipe many notes, suggestions waiting for your OK show in the Memory & Tastes tab, and the Assistant finds Claude, Codex and Gemini command-line tools in more places.
- **Steadier releases:** the test runs on GitHub are split into smaller jobs, so a problem shows up sooner, and the flaky timing checks now compare like with like.

## What's new in v2.1.1

`v2.1.1` adds the Release Gate and a HypnoRemix critic that learns from it, and fixes the Windows plug-ins and silent drum kits (see [CHANGELOG.md](CHANGELOG.md)):

- **Release Gate:** 10 checks on a finished mix or master (clicks, clipping, true peak, loudness, sudden jumps, tonal balance, compressor wobble, stereo and mono safety, vocal level, start and end), tuned on approved masters. What only an ear can judge comes back as times to listen to, not failures.
- **A sharper Assistant:** it sees a map of your open session with every message, warns about a soloed track before a bounce, loads specialist playbooks such as remix production only when needed, and asks before it remembers a new preference. Long chats cost less, too.
- **HypnoRemix critic:** each pass runs the Release Gate and nudges only your vocals and HypnoRemix's own layers, never more than 3 dB in total. It stops when only hand fixes are left, and **Master** checks the finished master and its MP3.
- **All 12 plug-ins on Windows:** HypnoSampler, HypnoDrumGate and HypnoShimmer join the other nine in the Windows installers, and the build stops if any one is missing or fails to load.
- **HypnoJam only where it can play:** its AI engine is made for Apple-silicon Macs (and is not released yet), so on Windows and Intel Macs Setup shows it greyed out instead of installing a plug-in that stays silent.
- **Silent drum kits fixed:** older imported HypnoDAW sessions whose drum kit pointed at a missing file are repaired when you open them, with a backup.
- **Faster lead sheet:** a 3-minute song takes about 2 seconds instead of 9, with the same chords.
- **Smaller fixes:** Codex in the Assistant runs session tools, Voice Mode says when a permission prompt is hidden, and the Session view's Follow Action button is easier to click on Windows.

## What's new in v2.1.0

`v2.1.0` includes everything from the unpublished `v2.0.9` and adds plug-in recommendations, a whole-song A | B and HypnoMix's own plug-ins in the Mac installers (see [CHANGELOG.md](CHANGELOG.md)):

- **Review recommends HypnoMix's own plug-ins on every track and Main:** HypnoVocal on vocals, HypnoChannel on instruments, a Drum Buss, Saturator or Multiband where the scan calls for one, and one limiter kept last on Main. Undo removes only what it added.
- **Whole-song A | B in Arrange:** **Apply All** keeps a muted copy of your original next to every track it changed, and the **A | B** button flips the whole song between your original and the fixed mix while it plays.
- **HypnoMix's plug-ins come inside the Mac and Windows installers:** HypnoBass, HypnoBoard, HypnoHarmony, HypnoJam, HypnoMaster, HypnoChannel, HypnoVocal, HypnoBalance and The Hypnotizer install from Setup in one click, with a backup of any copy you already have. On Windows (from `v2.1.1`) they are copied into your own `Programs\Common\CLAP` and `VST3` folders, so no admin password is needed.
- **Faster analysis, same decisions:** vocal-stack warping, pad scoring and true peak are faster, with tests that check they decide exactly what the slower versions did.
- **Live devices:** HypnoRemix and AI Chat follow Live's own fader curve below −18 dB, group tracks no longer fill Max's console with errors, and the devices check for a closed app every 4.5 seconds instead of every 0.9.
- **Safer Undo, Assistant and installs:** Undo stops at the first step it can't undo, the Assistant asks first before opening sessions or importing audio, the HypnoRemix helper refuses requests from web pages, and a Windows update that stops on a busy file tries once more.

## What's new in v2.0.8

`v2.0.8` separates Pitch Tuning and Timing Alignment into the dedicated per-track **Tune & Align** workflow, hardens Review **Apply All** partial-success and applied-state tracking, and prevents macOS startup conflicts when port 8791 is busy (see [CHANGELOG.md](CHANGELOG.md)):

- **Pitch & Timing Separated from Review Apply All (`dawreview.py`, `review.js`):** **Apply All** now runs Mix, Cleanup & Audio Repair fixes only — never batch-tuning or time-warping takes. Pitch and timing cards in Review open straight into **Tune & Align** per track with a 1-click **Open in Tune & Align…** button.
- **Balanced Start Screen, Project Loading Screen & Large-Session Playback Relief (`live.css`, `app.js`, `live.js`):** fixed the Start screen 3-button layout, added an immediate animated loading screen while opening/creating projects, and scaled HTTP meter/state polling on `24+`-track sessions to prevent WebKit/engine CPU spikes during playback.
- **macOS Auto-Fallback Port (`macapp/Hypnomix.swift`):** if another app holds port 8791, HypnoDAW automatically picks the next free local port instead of failing to start.
- **Clean Partial-Success Apply All & Persistent Applied State (`review.js`, `dawreview.py`, `daw_tune_align.py`):** partial-success snapshots still offer **Open snapshot** and mark all succeeded fixes applied, `applied_ids()` tracks audio repairs and tuned vocals across snapshots, and isolated harmony tracks like `Gvoxharmony` are no longer blocked from tuning.

## What's new in v2.0.7

`v2.0.7` delivers **0 WCAG AA text-contrast violations across all 4 themes**, **0.0 fps stopped idle across all 7 views**, major DSP/analysis RAM & CPU speedups, macOS ARM64 DMG `codesign` & `SIGTERM` fixes, and 200+ deep stability fixes across the DAW, importers, updater, Live Help, and CLI engines (see [CHANGELOG.md](CHANGELOG.md)):

- **0 WCAG AA Contrast Violations & Complete Safari 15.6 Support:** fixed every text-contrast and Session-Classic focus-ring violation across Dark, Light, Paper, and Session Classic, lifted `.strip .peak.clip` to `5.62:1`, restored macOS WebKit `Option+Tab` keyboard focus, unified `.toast` `z-index: 1060`, and added Safari 15.6 `@container` + solid popover fallbacks on macOS 12.7.6.
- **True 0.0 FPS Idle & Huge RAM/CPU Wins:** eliminated Looper (`62.3 → 0 fps`) and Transport poll idle wakes, sped up `dsp.true_peak()` **9.8×** (`compare.true_peak` **30×**), streamed large XML read-backs (`+3.7 GB → +18 MB`), and wired lossless `float32` loading across `ears/`, `session/`, and `studio/` (`audio_to_midi` **`954 MB → 42 MB`**, `sections −460 MB`, `spectrogram −360 MB`).
- **Bulletproof macOS & Windows Packaging, Updater & Live Help:** stripped AppleDouble `._*` entries before signing ARM64/Intel DMGs (`CodeResources` verified), fixed `SIGTERM` clean quit on macOS, fixed Windows double-click launch race & semver update loops, protected Live Help tokens on redirects, and added 45-minute stem-separation timeout + cancel.
- **Cross-DAW Importer & Editing Polish:** trimmed session ranges cleanly at musical song end (keeping take-lane filler clips after the Filler marker), fixed 31 Arrange/Mixer/Piano Roll/Automation editing bugs, upgraded Review A/B & Apply All progress, added 1-click `"Switch Layout to HypnoDAW Native"` inside the theme picker, and fixed 150+ crash/hang/NaN/timeout bugs across `studio/`, `session/`, `live/`, `reaper/`, `logic/`, `engineer/`, and `store/`.

## What's new in v2.0.6

`v2.0.6` is a massive speed, import-accuracy, layout-unification, and stability release across macOS 12.7.6 (Intel Monterey), Apple Silicon, and Windows 10/11 (see [CHANGELOG.md](CHANGELOG.md)):

- **Exact Ableton 12 Variable-Tempo Import & Parallel Time-Stretching:** multi-WarpMarker timing accuracy down to `<0.02 ms`, soloed tracks inside groups keep their bus & Master audible across Ableton/REAPER/Logic/DAWproject imports, and parallel `rubberband` stretching + skipping unused take-lane filler stretches cuts Intel Mac import time dramatically.
- **Unified HypnoDAW Toolbar Across All 6 DAW Layout Modes:** Ableton, Logic, PT, GB, FL, and REAPER layouts now share one clean, deduplicated HypnoDAW topbar showing only what each layout's own bar lacks, with `More ▾` menu folders and working Theme/Zoom pickers at 1024×768–1440×900.
- **0 FPS Idle CPU & Faster Intel Mac Performance:** paused all idle 60 fps canvas/meter/visualizer loops when stopped or hidden, cached Rosetta checks (`207 ms → 0.4 ms`), added server-side pre-stripped Safari 15 CSS (`0.02 ms`/req, zero FOUC), cut 80-track Mixer switches by `>2.4×`, and added RAM-aware stem-render caps on ≤8 GB Macs.
- **macOS 12.7.6 / Safari 15.6 & UX Polish:** fixed transparent hover tooltips/popovers (`color-mix()` fallback across 109+ elements), fixed the floating AI Assistant minimizing cleanly on load, added native macOS & Windows `.ardour` double-click file opening, 24-hour Live Help mode, smooth import progress, actionable **Apply All** diagnostics, and 300+ bug fixes across Review, Remix Mode, Modular Rack, MIDI/MPE, Lua/JSFX DSP, and Studio tools.

## What's new in v2.0.5

`v2.0.5` is a major cross-OS reliability, performance, and compatibility release across macOS 12.7.6 (Intel Monterey), Apple Silicon, and Windows 10/11 (see [CHANGELOG.md](CHANGELOG.md)):

- **Locked 60 FPS on large 80-track / 400-clip sessions:** eliminated per-frame `measureText` / `getComputedStyle` thrashing in Arrangement, batched Mixer `ResizeObserver` name fitting, and stopped duplicate engine poll loops on reconnect.
- **Reliable native plug-in windows:** raised `plugin_editor_open` timeout to 20 s with state recovery, and added real-engine plugin-editor soak testing + 80-track Playwright stress gates in CI.
- **macOS 12.7.6 Monterey & Apple Silicon polish:** fixed main-window close/reopen and double-quit handling, Safari 15.6 CSS compatibility, `MACOSX_DEPLOYMENT_TARGET=12.0` wheel resolution, and pre-signed Lua script bundling.
- **Windows 10/11 hardening:** PID image verification before `taskkill`, Windows Defender auto-update rename retries, process-tree cleanup, symlink fallbacks, `MinVersion=10.0.17763`, and Windows CLI crash smoke testing in CI.
- **Bug fixes across Review, Settings, Stems, Piano Roll, Step Sequencer, Looper & Remote Support:** fixed Cue Volume dB scaling, Review live apply/undo, headless stem-import pipe deadlock, Step Sequencer printed MIDI visibility, and atomic Remote Support hotfix rollback.

## What's new in v2.0.4

`v2.0.4` rolls up four fix releases on top of `v2.0.0` (see [CHANGELOG.md](CHANGELOG.md)):

- **AI Assistant works with a fresh Google Gemini key:** the Assistant now uses `gemini-flash-latest`. Google no longer offers the old default model to new keys.
- **Release files and the Gemini Listener work without Homebrew:** they used to need `ffprobe`, which the app doesn't include. They now use the app's own ffmpeg.
- **Sound on Intel Macs:** plugging or unplugging headphones switches the output by itself, the app falls back to the Mac's own sample rate when 48 kHz is refused, and choosing Built-in Output brings Studio back from a silent output.
- **Open projects from the Browse button:** project files (`.band`, `.als`, `.rpp`, `.dawproject`, `.mid` and `.ardour`) can be picked again on a Mac.
- **No more freezes when turning on HypnoMaster and the other Hypno plug-ins** during playback or Master Listen.
- **Remote Support (Help → Remote Support…):** an opt-in 15-minute session with a one-time code. It can share a read-only diagnostic report, and it can apply a signed fix only after you click Apply, with one-click Revert.

## Earlier: what's new in v2.0.0

- **Song Remixer (`Remix` · `⌘8`):** full two-mode remix studio with **Live Looping / Performance Mode** (instant Session View scenes + up to 64-pad Push 3 Sampler kit + 1-click jump bar to Session, 32-Track Looper, and DJ Mode) and **Studio / Deep Arrangement Mode** (Fast / Medium / Slow, an option that keeps the peaks of the new parts below clipping, a Step-1 Song Cleanup, Non-Destructive Editable Tracks + real MIDI companion instruments, 8 Selective Structure-Aware DJ & Transition FX that snap dry on drops, Custom Vibe Direction + Reference Track steering, and Remix A/B compare).
- **Universal Right-Click "✦ Ask AI About Selection…" & Context Menus Everywhere:** right-click any clip, multi-clip selection, highlighted timeline section, Piano Roll grid, track header, mixer channel strip, Session View scene/track/Return, Device Rack, or topbar control to send context-rich edits straight to the AI Assistant or trigger pertinent studio tools in one click.
- **File Menu `Open Recent` & `Autosaved & Recovery Sessions` (macOS Native + In-App):** live-updating `Open Recent` and `Autosaved & Recovery Sessions` submenus in both the native macOS `File` menu bar and in-app `File ▾` menu listing recent sets, `.pending` crash-recovery files, `.ardour.bak` autosaves, and snapshots with 12-hour timestamps and safe non-destructive restore.
- **Mixer Console Instant Role Filter Pills & Ultra-Condensed `A REV` / `B DLY` Bus Knobs:** 1-click `All | Vox | Drums | Bass | Gtr | Keys | Bus` filter pills in the Mixer toolbar (synced with Arrange's active filter clear badge & `⇧⌘P` Command Palette) plus single-row `A REV` / `B DLY` send knobs that double fader height while keeping 0 dB unity alignment razor-flat across every strip.
- **Modular Rack as a Standard Plug-in + Compact Eurorack Layout:** opens full-screen showing both main module rows at once and docks cleanly into the lower half of the screen while keeping the top bar clean for `Remix` (`⌘8`).
- **Gain Staging & Headroom Assistant (`⌥⇧W`), MIDI Humanize, Strum & Scale-Snap (`⌥⇧Z`), Chord Pads (`⌥⇧C`), Tap Tempo Studio (`⌥⇧J`), Send & Sidechain Matrix (`⌥⇧Y`) & Session Diagnostics (`⌥⇧I`):** complete pro mixing, MIDI feel, routing, and latency toolset — all 1-step undoable and indexed in `⇧⌘P`.
- **Polyrhythmic Step Sequencer (`Steps` · `⌥⇧Q`):** 8-row tactile pattern grid with per-row step lengths (4–32), Euclidean rhythm fills, per-step Velocity, Probability, and Ratchets (1×–4×), Swing, built-in WebAudio drum preview, and 1-click Print to MIDI Clip.
- **Reference Track A/B Deck (`⌥⇧R`) & Master Analyzer Studio (`⌥⇧M`):** load up to 4 commercial reference tracks (or Pink Noise calibration), auto-match loudness, jump between 4 section cue points, and inspect your master with a 48-band log spectrum + genre tonal target curves, stereo vectorscope, phase correlation bar, and 60s LUFS history.
- **Chromatic Tuner & Signal Generator (`⌥⇧U`), Delay & Reverb BPM Calculator (`⌥⇧D`) & Camelot Wheel (`⌥⇧K`):** live YIN pitch tuner down to bass E1 across 44.1/48/96 kHz, safety-limited Sine/Pink/White calibration tones, tempo-locked delay/reverb ms & Hz tables, and an interactive 24-key harmonic mixing wheel with diatonic chord audition.
- **Arrangement Sections (`⌥⇧A`), Timeline Right-Click Section/Scene Capture, BPM Speed Trainer (`⌥⇧B`), VCA Faders (`⌥⇧G`), Mix Notes (`⌥⇧N`), Track Freeze (`⌥⇧F`), Track Auto-Organizer (`⌥⇧O`) & Strip Silence (`⌃X`):** highlight any timeline range and right-click to name a song section or send it to a Session Scene, practice tight takes with progressive tempo ramping, mix with 4-bank VCA faders & 1-click -6 dB headroom trim, auto-color stems by role, keep timestamped revision checklists, and clean silent clip gaps with auto-fades.
- **Mix Snapshots A/B/C/D (`⌥⇧X`), Interactive Frequency & EQ Guide (`⌥⇧E`) & Monitor Translation / Mono Check (`⌥⇧L`):** store and instantly compare 4 full mixer states (Faders, Pan, Mute/Solo) with 1-step Undo, audition all 7 mixing frequency zones with per-instrument EQ tips, and check Mono/Dim & Laptop/Phone/Car/Club Sub translation curves.
- **Review User-Edit Protection:** manual mix or plugin tweaks made after applying a review are automatically protected so future scans never overwrite your changes via default **Apply All** — instead asking whether to **Allow AI Override** or **Keep My Edits**.
- **Streaming Loudness Targets, Pre-Bounce Check & Release Metadata Export (`⇧⌘R`):** export masters straight to `-14 / -16 / -9 / -23 LUFS` with a 4× oversampled true-peak ceiling guard, accidental-solo pre-bounce warnings, and embedded release metadata tags.
- **HypnoBass Dubstep Mode, Push 3 Remote Controls & The Hypnotizer DJ Dubstep FX:** HypnoBass adds 27 Dubstep Mode parameters (120 total) with 7 bass modes, beat-quantized Feel Lock wobble curves, 6-bank Push 3 Remote Controls, MIDI Auto-Express for non-MPE tracks, 177 synth presets, and 25 DJ FX chains; The Hypnotizer adds a 6-style DJ Dubstep Audio FX deck with sub-around-OTT mono low-end preservation, 8-stage Disperser, Hilbert Bode shift, and Push 3 Remote Controls across CLAP/VST3/AU, Max for Live, and Web Portal.
- **13-Theme Contrast, UI Polish & Expanded CI:** fixed contrast across Light, Paper, Session-Classic, and High-Contrast themes, unified rounded button corners across all 7 DAW layouts, middle-truncated long mixer track names, and added 8 new real-browser Playwright & static CI gates.

## What's new in v1.7.0

`v1.7.0` adds three big Studio tools and polishes the whole interface (see [CHANGELOG.md](CHANGELOG.md)):

- **Tune & Align:** see every sung note, fix pitch gently (never snapped to a grid), drag notes for pitch or timing, split and join them, and line a double up with its lead, all non-destructive with one-step Undo.
- **Chord Track:** a chord lane above your song. Start from a genre, detect chords from audio, hear and transpose them, and send them to MIDI as pads, strums, arpeggios or comping, with the Piano Roll showing the chord tones.
- **FX Chain library:** load a whole vocal, drum or mix-bus chain onto a track in one click, compare it with bypass, and save your own.
- **A calmer, more polished Studio:** refined toolbars, mixer, dialogs and Simple mode, bigger click targets, and faster view switches.
- **Many more automatic checks** on every change, so fewer bugs reach you.

## Earlier: what's new in v1.6.0

`v1.6.0` brings Rubber Band inside the installers and a big polish pass on Studio's DAW-style layouts (see [CHANGELOG.md](CHANGELOG.md)):

- **Rubber Band comes with the app:** tuning, vocal alignment, formant shifts and tempo-matched renders work right after install on Mac and Windows, with no Homebrew or extra download. It is the official GPL program by Breakfast Quay, run on its own; HypnoMix stays MIT.
- **DAW-style layouts that feel like home:** the Ableton-, Logic-, PT-, GB-, FL- and REAPER-style layouts get their own mixers, track headers, browsers and automation lane names, an FL-style 16-step Channel Rack (F6), fixed hotkeys, faders that line up at 0 dB, and no cut-off buttons or labels, in Dark and Light themes.
- **Looper and Modular fit small laptop screens:** loops 1-8 fit without scrolling, and Modular names sit above the patch cables.
- **Checked in a real browser on every change:** Studio and all six layouts are measured in Chromium for overlaps, clipping and hotkeys.

## Earlier: what's new in v1.5.2

`v1.5.2` fixes the pitch crash in `v1.5.1` and adds release checks so a crash like it cannot ship again (see [CHANGELOG.md](CHANGELOG.md)):

- **Pitch tools work again:** `tune`, `vocalign --pitch`, `alignset --pitch` and the pitch checks failed in `1.5.1` with the newest `librosa`; they work again, with the same pitch path librosa finds. If you are on `1.5.1`, please update.
- **Crash smoke test before every release:** `tools/smoke_cli.py` runs the real pitch and timing commands (and `--help` for every command) on made-up audio on every push, daily with the newest libraries, inside the built Mac app after each installer build, and before every publish, where it can never be skipped.
- **Studio and Mac app polish:** Settings and Studio menus in the macOS menu bar, a steadier EQ display, MPE stems found on import, clean solo resets, and `als2ardour` audio stems for MIDI tracks (`--no-midi-stems` to leave them out).

## Earlier: what's new in v1.3.2

`v1.3.2` is the first public `1.3` release with 100% green macOS and Windows CI, delivering the `1.2.0` and `1.3.0` Studio upgrades plus a major v1.3.2 wave of AI bandmate, stem/MIDI, Modular, Looper, Clip, Plug-in, Assistant, and `.logicx` import upgrades (see [CHANGELOG.md](CHANGELOG.md)):

- **HypnoJam panel (Magenta RealTime 3), engine not released yet:** **Create ▾ → AI Jam Track (HypnoJam)...** opens the panel of a local live AI bandmate, with human-tempo drum/bass/keys/full-band presets, live conditioning sliders, and 1-click zero-feedback jam & record routing.
- **1-Click AI Stem Separation & Basic Pitch Audio-to-MIDI:** right-click any audio clip in Studio's Arrangement to split into 4-stem (Drums/Bass/Vocals/Other), 6-stem (+Guitar/Piano), or Vocals/Instrumental color-coded, bar-aligned tracks in one undo step, or transcribe Drums, Melody, or Harmony directly to editable MIDI clips with Spotify Basic Pitch (plus seamless built-in fallback).
- **MIDI Track Freeze, MPE Move & Clip / Plug-in Workflow Polish:** 1-click reversible **MIDI Track Freeze** (`❄`) frees CPU on instrument tracks; **MPE Move** keeps per-note pitch bend, slide, and pressure lanes locked to moved notes; **Clip Editor** adds live audible **Clip Gain** drag + a **Clip Mute (`M`)** button (paired with `0`); **Library → Device Chain** plug-in drag-and-drop, multi-word 300-item plug-in picker search, automatic **VST3/AU deduplication**, incremental **Plug-in Auto-Scan** on engine start & window focus, and **native floating VST3/AU plug-in editor windows** (`Open Window`).
- **Modular Rack Full-Screen + Song MIDI/WAV I/O & Looper Pad-Controller Guided Tour:** clean-room 10-module Eurorack **Modular Rack** (Tools menu) with braided Verlet patch cables now opens full-screen with a collapsible audition keyboard (**Keys**), **Follow Song MIDI Track**, and **Record to Song Track** stereo WAV capture; the expandable **32-track Smart-FX Loop Station** (`⌘9`) adds a first-time 5-step **Guided Tour** popup tailored to connected Push 3, Push 2, or external MIDI pad controllers (`? Tour` replays anytime).
- **Closed-Loop Assistant Measurement, Compare-and-Set Protection & Locked Studio DSP:** the Assistant's `measure_mix` (with auto-revert and mix re-read) and `daw_render_and_measure` report ITU-R BS.1770 LUFS, 4× true peak, crest factor, stereo correlation, DC offset, and 32-band spectrum; manual fader/pan/mute/solo moves are protected from stale proposals; and Studio's built-in Lua effects (**The Entrancer**, **Genre FX**, **Dubstep Mode**) sound identical at any host buffer size.
- **Dedicated `.band` Importer, `.logicx` Upgrades & Multi-Format Audio Import:** `hypnomix import` now ships a dedicated `.band` importer (modern binary, mobile/iOS root binary, legacy plain/gzipped XML, `.band.zip`, built-in `.band` plug-in stand-ins, automatic `.m4a`/`.caf` transcoding, and `Media/Freeze Files/` carry-over) alongside deeper `.logicx` imports (AU/VST3 instruments & effects, trimmed/looped MIDI, region mute, crossfades, Track & Master automation, matched Aux reverb buses & sends, Song Start marker). First Pass scanning and Studio drag-and-drop (including onto brand-new empty timelines) now accept any audio file format (`.m4a`, `.aac`, `.opus`, `.wma`, `.mp3`, `.flac`, `.wav`, `.aiff`, `.ogg`, `.caf`, `.mp4`, etc.) with automatic lossless 24-bit WAV conversion.
- **Simple Mode Default, Unified DAW Emulators & Top-Bar `Tools ▾` Menu:** HypnoDAW opens in a clean, voice-first **Simple Mode** (condensed toolbar with the AI Assistant as the only open sidebar/bottom bar) with a 1-click **Simple / Advanced** toggle (`⌥⇧S`), a unified **`Layout ▾`** menu offering **GB-style (Home Studio)**, **Logic-style**, **PT-style**, **Ableton Live (Live 12)**, and **HypnoMix Native**, and all 14 custom HypnoMix tools consolidated cleanly under the top menu bar's **`Tools ▾`** menu.
- **Omniscient AI Assistant, Voice Mode & 2-Step Free Google Gemini Setup:** on first launch, an inline **Turn on Free AI (Google Gemini)** card right inside the Studio Assistant window gets you live in two clicks (`$0` free tier, no card, or 1-click local CLI). Talk directly to the AI (mic button or `⌥⇧V` / `Alt+Shift+V`) with optional **Read Replies Aloud**, ask where any button or tool lives, or tell the AI to switch views, layouts, emulators, panels, or dialogs directly without clicking — while mutating session edits still wait for your explicit approval click.
- **Two Separate Installers (HypnoDAW & HypnoMix):** choose **HypnoDAW** (full desktop DAW installer — includes the verified, signed HypnoDAW engine so the DAW opens immediately with zero mandatory engine download step) or **HypnoMix** (Plugin Suite and DAW companion — pure MIT installer without the engine, for Ableton Live, REAPER, or other DAW users, with HypnoDAW still available on demand from Setup), paired with a simplified **New Project / Open Existing Session** start screen and one-choice-at-a-time guided Setup.
- **Performance, RAM/CPU, Low-Latency & Oversampled DSP Pass:** zero-allocation Looper AudioWorklet (`10–15×` faster), interactive WebAudio latency, zero-idle-CPU background tab throttling, pre-gzipped HTTP + `TCP_NODELAY`, `3×` faster / `8×` lower-RAM mix measurement, 4×/8× Kaiser FIR oversampled Python saturators, and **Engine 0.5.2** (Apple Silicon) with crash-free floating VST3/AU plug-in editor windows plus automatic Rosetta fallback on macOS 12.7 Monterey.
- **Ableton Push 3 Pedalboard LCD, Full-Screen Companion, Hardware Craft + P31 CRT, DJ Console & Live `.logicx` Control (beta):** sub-2 ms SSE MIDI bridge and up-to-60 Hz 960×160 USB LCD display for Ableton Push 3 (plus Push 2 and external USB MIDI knob boxes), full-screen Control Surface Companion (`⌥⇧P`), 24-pad 3D MPE Drum Kit (10 kits), 40-patch MPE & Classic Synth with live hardware Scale Selector, two-way Arrangement ↔ Session Copy/Cut/Paste (`⌘C`/`⌘X`/`⌘V`), responsive Device Bar scaling, brushed aluminum & walnut hardware faceplates with P31 CRT metering across Studio devices and DJ Mode (`⌘6`), `hypnomix logic status | read | set` (beta), and Intel macOS 12.7.6 (Monterey) compatibility.

## What it takes off your plate

The slow, technical jobs get found for you, explained in plain words, and fixed only with your yes. That
leaves your time for playing, dialling in sounds and listening.

| the chore | what HypnoMix does | commands |
|---|---|---|
| Hunting clicks, pops and level jumps | Finds clicks at clip edges and loop seams, jumps where one comped clip cuts to the next, plosives and spikes, and eases each with a short fade or dip. It also catches the opposite mistake: a fade or comp edit that cuts into a word. | `smooth`, `edges`, `clicks` |
| Finding the hit that's late | Detects the song's own grid (straight, triplets or a mix), locks the low end first (bass to the drums), compares every hit with the rest of the band, and nudges only the clear outliers part of the way. Drums go first, then the bass toward the corrected drums, then everything else. Audio gets warp markers you can still drag; MIDI drums and bass are checked too. One pass of a loop can be nudged on its own. It also finds whole clips (or a drifting stretch) that sit out of time with their own player's usual feel, vocal parts against the middle of the stack, and moves them only part of the way back, never per hit (`timing --clips`). | `timing`, `tighten`, `unroll` |
| Tuning a vocal note by note | Measures the song's real tuning and key (section by section), then moves only each note's centre. Vibrato, scoops and slides stay as sung. It checks the chord under every note, and asks when the target clashes with it or the key is unsure; those notes stay as sung until you answer. | `tune`, `key` |
| Lining up doubles and harmonies | Works syllable by syllable: only the syllables clearly out of time with the other parts move, the rest stay bit-exact. Optional pitch matching (a harmony keeps its interval, the chord is checked) and formant for width. In Live it writes warp markers on your own clips; in REAPER, stretch markers or new takes on your own items; always into a new set or project. The same from inside Live (the HypnoMix Align device) or from the HypnoMix Align panel in REAPER. | `vocalign`, `alignset`, `aligndevice`, `reaper align` |
| Balancing a harmony stack | Lists each part with its note and level, asks which one leads, and turns down only the parts that overshadow it, by the amount you pick or the spacing you use in your own finished songs. It is judged as heard, after each track's effects, and written as volume automation. | `voices`, `cliplevel` |
| Keeping the vocal level even, line to line | Measures the vocal as heard, one lyric line at a time: a line that drops away or jumps out, and an upper harmony louder than the melody. Run it in the first pass and again before every final export, because edits since then can change it. Fixes are written as volume automation into a new set, only if you ask: approving one in the review writes nothing by itself, `vocallevel --apply` does. | `vocallevel` |
| Chasing hiss, hum, breaths and "s" sounds | Spectral de-hiss, hum and rumble removal, breaths turned down (not off), a split-band de-esser that lists every "s" it touched, clipped peaks rebuilt. `cleanup` rescues a rough demo with the same gentle hand. | `prep`, `dehiss`, `deess`, `breaths`, `cleanup` |
| Evening out clips recorded on different days | Matches the loudness and tone of clips recorded at different preamp gain or mic distance, so a part sounds like one performance. On files, or on a track in your Live set, where it can set each clip's Clip Gain. | `clipmatch` |
| Setting your level, picking the take | Listens to your interface input and says how to set the preamp before you record, with a live meter. Afterwards it ranks takes by clipping, noise, hum, pitch and timing and writes a comp list: the best take for each section. The numbers find problems; you pick the performance. | `soundcheck`, `takes` |
| Finding what's distorting | Clipped takes, drive set too hot, limiters working too hard, compressors releasing faster than a bass note: each named with its track, bar and a setting to try. | `distortion` |
| Setting up sidechains and ducking | Measures how deep each sidechain ducks and whether it recovers in time, proposes settings for the style you want, and can make the vocal reverb and delay step back while the singer sings. | `sidechain`, `duck` |
| Naming, ordering and tidying 40 tracks | Names every track by how it sounds, puts them in working order (drums, bass, keys and guitars, vocals) and puts each harmony on the track for its pitch, so one fader is one voice. Switched-off old takes are retired after a full archive copy of the set is saved, and one instrument's clips go on one track. | `name`, `order`, `tidy` |
| Checking every compressor and gate | In a Live set, plays each track through its own chain and judges every stock device on the signal it really gets: a compressor that barely works, squashes, or lets go too fast for a bass note; a gate that chops words. It suggests threshold, attack and release for that part and tempo. | `devices` |
| Giving MIDI a groove | Reads the timing and accents of a MIDI clip or an audio loop as a 1- or 2-bar groove and applies it gently (halfway by default, never a hard quantise) to a Live set or REAPER project as a new file, or to a HypnoDAW region in one undo step. | `groove` |
| Mapping a song or take played without a click | Maps human tempo changes, meter changes and free time on whole songs or multitrack projects, writes `--click` and `--unsure-click` ear checks, and makes Live, HypnoDAW or REAPER follow the players (or conforms one take to the grid). Fixed-grid songs get one exact tempo. | `tempomap`, `loops` |
| Making a looped song feel alive | Small tempo pushes into choruses, filter sweeps and delay throws in the style of your own automation, and unused takes or loops from the original project offered on new, switched-off tracks. Live sets. | `breathe`, `motion`, `variations`, `borrow` |
| A song that sounds the same throughout | Finds the parts that repeat themselves section after section (measured: tone and texture) and proposes a new colour for the repeat: width, grit, space, movement or an octave copy. Each is a chain of stock effects on a switched-off copy of the part, with a before and after clip. Live sets and REAPER projects. | `colour` |
| Loops and turnarounds: loopset | Loops mode: finds the sections that loop best across a song's stems (or, with `--takes SET.als`, in long recorded takes), cuts them on clean edges, makes variations and combos, and with `--apply NEW.als` puts them in Session scenes of a new Live set (never overwrites a file). | `loopset` |
| Loops and turnarounds: loopedges | Trims a loop (audio or MIDI) so its first downbeat sits at the clip start and nothing of the next bar leaks in. | `loopedges` |
| Loops and turnarounds: turnaround | Offline preview of the Turnaround fills (repeats, stutters, reverses, echoes) on a loop file. | `turnaround` |
| Loops and turnarounds: turnarounddevice | Makes the HypnoMix Turnaround Max for Live device: periodic turnarounds and fills on a loop while Live plays. Ableton only. | `turnarounddevice` |
| Working out which parts clash | Which two parts fight over which frequencies, how often, and the exact cut that fixes it, written once you approve it as a band on the part's EQ, or on a new EQ added to its chain if it has none (EQ Eight in Live, ReaEQ in REAPER). Mic pairs checked for phase and polarity. | `masking`, `align`, `stems` |
| Stems in, song out | Give it a folder of stems: it cleans them, works out what each one is, EQs, compresses, de-esses, balances, pans, adds one shared reverb and masters the result. MIX NOTES.md explains every move in plain words. With `--plan`, every move becomes a finding you approve first. | `automix` |
| A first balance of a folder of stems | One fader move per part, with the measurement behind it: its role, how loud it plays, and how the vocal sits against the band, compared with your own fader range when you have a profile. Faders only: no EQ or compression. Anchor part, vocal level and per-role offsets are yours to set. | `balance` |
| Getting loud without wrecking it | A mastering chain set by measurement, test-encoded to AAC and MP3 so it won't clip after upload, built offline or inside Live from stock devices, or as an editable rack on HypnomixMain that you save as your own template. | `master`, `chain` |
| Mastering to your sound | Target tone ranges built from your own releases or records you choose; a tonal stabilizer, dynamic EQ, width by band, limiter character, harshness taming, dither and an overall amount. Turn the vocal, drums or bass up or down in a finished mix, true-peak safe. Hear it as MP3 or AAC. Match a reference with Matchering (an extra). | `tonal`, `harsh`, `rebalance`, `reference` |
| The pre-release checklist | Phone, earbuds, car and mono checks; how much each streaming service will turn it down; silence, true peak, phase and format. Section by section: "the second chorus is 2 LU quieter than the first". Your mix against a song you love, as proposals. | `translate`, `qc`, `sections`, `match` |
| Packaging the release | One folder to upload: your master as 24-bit WAV (untouched), a dithered 16-bit WAV, MP3 320 and AAC 256 with tags and cover, and a report that measures every file, including the true peak after the lossy ones are decoded. `--check` first. | `release` |
| Instrumental, a cappella, TV mix, radio edit | From your own exported stems, no separation. Checks the stems really add up to your mix, matches each version to its loudness with gain only, crossfades the cuts of a radio edit (to bar lines with `--bpm`) and runs the release checks on every file. | `versions` |
| Is the new bounce better than the last one? | Lines the two up and says in plain words what changed: loudness, peaks, dynamics, tone and stereo width by band, each section, with level-matched A/B clips of the three spots that differ most. | `compare` |
| Making an EP or album sit together | The songs side by side in plain words: which sit apart in level (judged on the loudest section as well as the whole, so a quiet ballad may be quieter), which are brighter, darker or boomier and by how much, the gap each pair could have, and order options. Any trim, gentle tilt or silence change is a finding you approve, applied into new files. | `album` |
| Checking the files before you start | Mixed sample rates or bit depths and which file is the odd one out, stems of different length or that start apart, duplicates, fake stereo, silent or clipped files, lossy sources, missing files, names that will not travel. Report first; `prep` repairs what it can. | `preflight` |
| A second opinion by ear | A cloud AI model listens to a bounce and writes notes with timestamps, checked against HypnoMix's own measurements. It needs your own key, sends a reduced mono copy, and only when you say so: in a terminal `critique` prints the length, model and estimated cost and asks y/N, anywhere else it refuses unless `--yes`, and `--estimate` only prints. Its notes are an opinion; the numbers stay measurements. | `critique` |
| Splitting a song, or turning audio into notes | Splits a finished song into stems, or turns audio into MIDI (and into a Live clip). Both are optional extras and run on your computer. | `separate`, `midi` |
| Learning the loop on nothing of your own | A 40-second synthetic song with six labelled problems (a click, a level jump, hiss, clipped peaks, a drifting harmony, late hits), as stems or a REAPER project. The REAPER project (`demo --kind reaper`) is the one that gives the full loop: scan it, hear each fix, apply two. The folder of stems has fewer fixes you can apply. | `demo` |
| Finding every problem in a song at once | Runs every check on a Live set, a REAPER project, a HypnoDAW session or a folder of recordings, changes nothing, and writes one review list, most severe first. What looks deliberate (your automation, a long reverb tail) is listed as a question, never fixed on its own. | `scan` |
| Hearing a fix before you say yes | A before and after clip for every fix it can preview, level-matched, so the louder one does not win. In Live, every fix as a switched-off B next to your own device (A / B / Blind), or offline through your own VST3 and AU plug-ins. | `ab`, `abset`, `plugrender` |
| Deciding 100+ findings | Amounts per fix, the same decision for the ones like this, a question budget, why each technique, notes and a collaborator's review merged. `fix` writes only what you approved into one new set, and every version is kept and can be undone. | `review`, `fix`, `history` |
| What's left to do by hand | Turns the by-hand list into a checklist in your DAW's words, in song order, with what to listen for, and puts a marker at each spot: locators in a new Live set, markers in a new REAPER project, or a MIDI and CSV marker file for any other DAW. | `handoff` |
| Re-checking after every change | A quick scan in seconds, only the tracks you changed, or on every save. | `watch` |
| Learning how you mix | Asks your targets once, reads your own finished songs for your standards and taste calls, and shows where you could improve, with the evidence. Once you have built a profile, `scan --mix` also compares the mix with your own ranges (`--no-profile` skips it). Everything stays on your computer. | `prefs`, `taste`, `profile` |
| Knowing which plug-ins you have | Lists what is installed (VST3, Audio Units, CLAP, LV2), marks the free ones HypnoMix knows, loads each one safely (a plug-in that crashes or hangs is reported, not fatal) and keeps the list in your preferences so proposals only name what you have. | `plugins` |
| Measuring every track while you play | A Max for Live probe last on each track measures it after all its plug-ins; one play of the song is a deep scan, no renders or exports. | `probe` |
| Looking at the numbers | Loudness, true peak, bands, stereo, tempo and key as data; a spectrogram; pitch and loudness difference between two captures; transient punch and pumping at matched loudness. | `measure`, `spectrogram`, `pitchcheck`, `punch` |
| Looking inside a project, checking what was written | Tracks, folders, items, takes, plug-ins and automation of a REAPER, HypnoDAW or Live project without opening the DAW, and every track rendered to a full-length file. Tempo, key, routing and plug-in chains of a set; stacked limiters and bypassed devices; missing files; automation envelopes. Every set HypnoMix writes gets a structure check and a plain list of what changed. `reaper` talks to the REAPER that is open. | `project`, `render`, `reaper`, `mine`, `audit`, `refs`, `automation`, `check`, `diff` |
| Hands on the open Live set | Faders in exact dB, any device or plug-in parameter, transport, snapshots, arming and punch recording. Play bars, record, measure and compare for one-change A/Bs. Solo every group in the loudest section to see who owns the sub, the bass and the vocal band. | `live`, `loop`, `diagnose` |
| Working with no terminal | The whole first pass in a window on your own computer: choose a song, hear each fix, approve, apply. A Max for Live device steps through the findings inside Live and jumps Live to each one. | `app`, `device` |
| Getting free plug-ins and sounds | 121 free plug-ins, synths, instruments, drum kits and sample packs (101 open source), including Ye Chopper (MIT, Apple-silicon macOS VST3/AU varispeed sample slicer), from their publishers' own downloads, each with its licence and source; 12 carry an MPE mark: 7 where the maker documents per-note pitch bend, pressure and slide, 4 marked "MPE (partial)" where the maker only hints at it or you build it yourself, and 1 MIDI tool. The plug-in downloads are Mac only for now; the sounds install on Windows and Linux too. Nothing downloaded is run, and a download that cannot be checked against a SHA-256 is refused unless you confirm it. | `store` |
| Adding HypnoDAW | Adds or removes HypnoDAW, our full desktop DAW, an add-on for HypnoMix (Plugin Suite and DAW companion) installs (engine 0.6.2 on Apple-silicon Macs; beta on Intel Macs and Windows; already built into the HypnoDAW installer). Report first: nothing is fetched or changed without --yes; a fetch is checked against a SHA-256 before it is used and can be removed again. | `engine` |
| Checking MPE clips | In a HypnoDAW session, the scan reads each MIDI track's MPE setting and its MIDI files and lists, in plain words, what may spoil per-note bend, pressure and slide: a clip squashed onto one channel, a channel filter that merges or drops notes, notes on the zone's manager channel, a bend range that differs from the track's, set-up messages that will be lost, more notes at once than member channels, bends at the end of their range, values not reset after a note, notes with no starting value, values at the very start of a clip, and bend, pressure and slide stored so that they glide. Only the glide has a fix: approve it and a new snapshot holds the values instead of gliding. Read from the files only: nothing was played on a controller or listened to. The track MPE setting, playback, recording and the glide fix were measured on engine 0.2.0 with a made-up MPE file and the engine's MIDI output looped back to its input; nothing has been tried with real MPE controllers. | `scan`, `fix` |
| Moving a project from another DAW into HypnoMix | Brings a .als, .logicx, .band, .dawproject or .rpp project, or a .mid file with every channel message kept (MPE too) (and, with HypnoDAW's add-on, which is for Apple-silicon Macs, with a beta for Intel Macs and Windows, a .ptx session or an .aaf export) across as a NEW HypnoDAW session: tracks and their regions with the audio copied, and what each file type holds of faders, pans, mutes and tempo, with a report of what was left out. The project is only read. | `import` |
| Working in the open .logicx project (beta) | Reads the project open in the DAW whose projects are .logicx packages, live: tracks with fader, pan, mute and solo, tempo, markers, and on request each track's inserts and the readable stock plug-in settings, beside HypnoMix's read of the saved file, with every disagreement flagged. Makes one fader, pan or mute move at a time: previewed, approved, written, read back and reported as verified or not; at most 3 dB per move, never saved. A beta: needs the separately built logic-pro-mcp server and macOS Accessibility and Automation permissions; tested against a stand-in server only. | `logic` |
| Moving a Live song into HypnoDAW | Brings a Live set across as a NEW HypnoDAW session (`.ardour`): tracks, clips, fades, gain, automation, tempo, with the audio copied, and a report of everything that was not carried. The Live project is only read. | `als2ardour` |
| Listening to your versions, and talking about them | Without HypnoDAW the app opens with a chat beside the Listening Zone: play your songs, switch versions at the same second, give stars, write notes at a moment, ask your AI about what you hear, or order a better version and hear it when it is ready. No sound file is changed. | `app` |
| Giving notes on remixes from your phone | Songs from your renders folder on your phone, over Studio Link: listen, leave a note at a second, give stars, or order a fix or a new remix. If you allow it, an order starts an AI agent in a project folder you chose, and its new version waits for your approval. Two switches, both off at first. | `remix-desk` |
| Learning audio production as you go | The app's Teacher tab is a free course in your own DAW (Live, REAPER or HypnoDAW): the complete course from what sound is to releasing a song (14 chapters, 153 to 159 lessons depending on your DAW, with audio examples, exercises, quizzes and a glossary), a 101 crash course, or a tour of HypnoMix for engineers. In Live and REAPER a step can do the hands-on part for you, after saying what it will change. | `app` |
| Setting up, and checking your setup | Copies the AbletonOSC remote script into Live's User Library and walks you through the rest, then checks ffmpeg and Rubber Band, and (if you use Live) Live, AbletonOSC, BlackHole and plug-in parameter access, saying what to fix. | `install`, `doctor` |
| Reporting a problem | Writes a bug report, or the record of a crash, on your computer and shows it to you first, with your paths, names and keys hidden as far as HypnoMix can tell (read it before you share it). Copy it, save it, or open the project's issue page and paste it yourself: HypnoMix has no server and never sends anything. | `report` |
| Writing the song down before you add to it | Reads a recording, a Live set, a REAPER project or a HypnoDAW session into a **lead sheet**: the real bar lines and tempo map, the key of each part, the chord of every bar with how sure the reader was, the sections and how hard each plays, how your own players sit against the grid, where the drums hit and where the singer rests. What it is unsure of comes as numbered questions you answer, and nothing is built on chords you have not approved. Or make one from a few typed lines. Chord reading is about 80 percent right on clean pop harmony: check it. | `leadsheet`, `chords`, `feel` |
| Adding a part that plays along | A drum, bass, pad, chord, arpeggio, counter-melody or hook for your song, as editable MIDI takes to choose from, made by rule (no AI model). The bass locks to your kick, the pad moves smoothly between your chords, a counter-melody rests while the singer sings. Timing and velocity come from how your own players sit (measured, never quantised). Each take is heard in your song at a matched level with a click, and the ones you keep land in a new copy of your session on switched-off tracks. | `drums`, `part`, `humanise`, `hear`, `land` |
| Textures and new sounds from your own audio | Clouds of grains, a recording re-cut on its own hits, a clip played as an instrument, a choir or doubles built from one vocal, a sound that gates or pumps with your own kick, loops found on a local shelf or cut from your own song, and ready-made chains of these. Only your audio goes in and only your audio comes out, level-matched and true-peak safe. | `granulate`, `chop`, `sampler`, `stack`, `pulse`, `loopbox`, `recipe` |
| Space and wear, in time with the song | A reverb or an echo rendered offline as a new file, with delay times in note values through your song's tempo map, and a worn-tape or lo-fi copy of a part. The grain, echo and reverb also ship as real-time effects for REAPER. | `reverb`, `echo`, `degrade` |

What stays yours: the playing, the sounds, the effects, the arrangement and every taste call. It learns your
habits from your own finished songs (`taste`, `voices --learn`, `motion --learn`, `profile`) and from what you
approve and skip (`prefs`), so proposals start from your standards.

### Checked where

- The Live devices and the Live fix paths were tested in Live 12.
- REAPER support was tested in REAPER 7.86.
- Everything newest passes unit tests and HypnoMix's own structure checks on synthetic data. That is the new commands (`balance`, `handoff`, `plugins`, `colour`, `release`, `compare`, `versions`, `album`, `preflight`, `demo`), masking cuts written as an EQ band, `ab` previews of timing nudges and device changes, and `fix` on a HypnoDAW scan. The REAPER files the newest code writes (the demo project, a project written by `fix` with an item fade and a volume-envelope dip, masking cuts as ReaEQ bands, the hand-off marker and the A/B project) were opened in REAPER 7.86 on 2026-11-26 and read back through its API: no offline media, and everything matched what HypnoMix wrote. Still unchecked: the new Live sets (hand-off locators, the EQ Eight band, colour chains) have not been opened in Live, the new `.ardour` snapshots have not been opened in a released DAW, the new tools have not been run on real songs, and nothing new has been judged by ear. Where a page says "new", read it that way: keep your original and listen.
- The newest REAPER parts were tried on 2026-11-26 in REAPER 7.86 (a private instance on one Mac) on a two-track test project, never a real song, and nothing was judged by ear: the HypnoMix Probe, HypnoMix Main, Review and Align windows opened and their guides were captured by screenshot (not clicked through by hand); `reaper snapshot`, `diff` and `restore` were exact; `reaper loop --ab "nudge Bass -3"` measured B at -1.4 LU and `--revert` put the mix back; `reaper diagnose` put every solo back (no project with folders was tried); a ReaComp written by `fix` read back at -17 dB, 4:1, 15 ms, 250 ms; the `vocallevel --apply` envelopes opened again (106 points, all within +-3 dB; written before the 2026-11-27 change that leaves untouched points as they are and refuses hot envelopes, which is unit-tested only); and the Teacher's reverb (Wet 0 dB, Dry off) and saturation (Amount 20%) steps read back. Not checked: clicking the windows by hand, Windows, a real song, listening, ReaGate and ReaLimit settings, and `diagnose` on a project with folders.
- DAW mode (the HypnoMix engine, the DAW view and the Assistant on it) was tested against stand-in engines in the unit tests and against the real engine on its silent test backend only. Not tried: sound through a real sound card, recording, the native File menu of a test build, the add-on's download and unpacking from the published release by an installed app, signing and notarisation of the engine, real MPE controllers, and Intel Macs (the Intel engine is a beta built by CI and not yet tried on an Intel Mac). Round 2 (take lanes and comping, groups and sidechains, the meter stream, the Session view's cue slots, the A/B session, and the `--engine` / `--cues` forms of `tidy`, `order`, `duck`, `loops` and `variations`) was tested against stand-in engines in the unit tests and against a development build of the engine on its silent test backend with a made-up session. Not verified: the meter stream inside the Mac app's own window (a same-origin WebSocket under the page's `connect-src 'self'`; if that window refuses it, the meters fall back to polling) and its reconnect after an engine restart, any of it on Windows or with real audio hardware, and anything by ear (comp crossfades, cue launches, the A/B level match, the duck and sidechain settings). The Store, `als2ardour`, `import` and `chain --ardour` are checked by unit tests on synthetic data and stand-in servers only (for `import`: checked: .als through als2ardour's own tests; .logicx decoded from real packages saved by version 10.7, with fader values, mutes, plug-in names and region places compared with the window image each package stores of itself (the program that made them was not run), and one of them imported, opened in the HypnoMix engine on its silent test backend and its tracks, faders and regions read back; .dawproject, .rpp, .ptx and .aaf only with files made by the tests or stand-in readers. No imported session has been opened in a released DAW): no session written by `als2ardour` or `import` has been opened in a released DAW.
- The 18 Workshop commands (listed under "What's in the box") are checked by measurement on synthetic songs with known chords, timing and rests, and nothing they make was judged by ear. Chord reading has not been measured on real recordings, the Live path of `land` has not been opened in Live, and the real-time REAPER effects were checked as text and by arithmetic, not inside REAPER.

## No terminal, no AI: the app and the Live device

```
hypnomix app        # a web app on your own computer: choose a song, hear each fix, approve, apply
hypnomix device     # optional: a Max for Live device to step through the findings inside Live
hypnomix probe device # optional: HypnomixProbe (every track) and HypnomixMain (Main): meters, what each track is,
                      #   the song card (genre, key, chords, loudness), an editable mastering chain of
                      #   Live's own devices (Build, Match target, Save), record and review before export
hypnomix abset DIR    # optional: every fix as a switch in Live: A / B / Blind on the device (docs/LIVE.md)
hypnomix aligndevice  # optional: HypnoMix Align, a Max for Live device to align a vocal stack (docs/ALIGN.md)
hypnomix reaper align # optional: the same in REAPER, as the HypnoMix Align panel (a new .rpp; yours untouched)
macapp/build.sh     # optional: build your own Hypnomix.app (a Dock icon around the same web app)
hypnomix app --daw  # only with the HypnoMix engine (the add-on; Apple-silicon Macs, a beta for Intel Macs and Windows): HypnoDAW's window on it (docs/APP.md)
```

The app runs the scan, builds the before / after clips, shows the review with play buttons, and writes only
what you approved into a new set. Every other command is on its Tools screen with a form. The device sits on
any track in your Live set, shows the finding you are on, and moves Live to it: track selected, playhead and
loop brace on the spot, clip open. See [docs/APP.md](docs/APP.md).

New to audio? The app's **Teacher** tab is a free course in your own DAW (Live, REAPER or HypnoDAW): the complete course from what sound is to releasing a song
(153 to 159 lessons depending on your DAW, with audio examples, exercises, quizzes and a glossary), a 101 crash course, or a tour of HypnoMix for engineers. Turn it on in the app's guided setup.

### The Assistant: chat with an AI inside the app, your own key or installed CLI

No extra API key needed if you already have an AI subscription CLI (`claude`, `codex`, or `gemini`) installed and signed in, or bring your own API key. Open the app's chat settings (or **Setup**), choose **Installed AI CLI (subscription, no API key)** or an API provider, and talk about your song. HypnoMix never reads or stores CLI credentials; it runs the CLI as a subprocess using your existing login, and all HypnoMix approval cards stay active.
song: "do a first pass on this set", "what does the review say about the vocals?", "apply what I approved".
The assistant runs HypnoMix for you and explains each finding.

- **Any provider:** Claude (Anthropic), OpenAI, Google Gemini, OpenRouter (many models on one key), Groq,
  Mistral, any other service with an OpenAI-compatible address, or a free model running on your own computer
  in Ollama (no key at all). **List models** shows what your key can use.
- **Your key and your audio stay with you:** the key is kept in `~/.hypnomix/ai.json` and
  sent only to the provider you chose. On a Mac only your account can read that file. On Windows the file sits in your own user folder, which Windows keeps to your account and the computer's administrators; HypnoMix adds no lock of its own there. The assistant reads HypnoMix's text reports, not the audio.
- **A Listener (optional, off by default):** a second model, with its own key, that can *hear* a bounce and give
  notes by ear with timestamps (arrangement, energy, balance, vocal clarity, low-end feel), checked against
  HypnoMix's own measurements. The chat model stays whatever you like (say Claude); the listener is a Google model,
  with a Google Gemini key (aistudio.google.com/apikey, free tier available) or an OpenRouter key. Click **Set up a
  listener** under the chat settings. **List models** shows the models your key can send audio to; the default,
  `gemini-4-carbon`, had the best ear in our test (tempo, lyric timing and arrangement all right on a known song),
  with `gemini-4-hydrogen` and `gemini-3.5-flash` as faster, cheaper picks. Each listen shows the song, its length and rough cost, and waits for **Send it**.
  Only a reduced mono copy goes out (Gemini hears 16 kHz mono anyway), at about 25 tokens a second: a 4-minute
  song is around a cent. It can't judge stereo width, air or exact loudness by ear; those stay HypnoMix's numbers.
- **Nothing changes without your click:** reading, scanning and measuring run straight away. Anything that
  writes a set (an `--apply`, `fix --approved`, an `.als` output) shows the exact command with **Run it /
  Don't**. Every write is still a new set next to the original.
- **With the Live device loaded**, it can point Live at a finding (track selected, playhead and loop there).

```
# the installers already include it; from source, in the hypnomix folder:
uv pip install -e ".[assistant]"      # the two official SDKs it talks through
hypnomix app                          # the chat is the first thing you see (with HypnoDAW: the Assistant)
```

## First pass on a new song

```
hypnomix prefs                                   # once: your targets, protected tracks, how you like to review
hypnomix scan "Song.als" --mix "Song.wav"        # every check at once; changes nothing
hypnomix scan "Song.rpp"                         # or a REAPER project (REAPER can stay open)
hypnomix scan "Song/"                            # or a HypnoDAW session folder (or its Song.ardour)
hypnomix scan "raw takes/"                       # or a folder of recordings / stems from any DAW
#   → REVIEW.md: clicks, cuts, spikes, timing, vocal pitch, distortion, sidechains, loudness, noise…
hypnomix ab     <scan folder>                    # before/after clips for each fix, level-matched
hypnomix review <scan folder> --serve            # a page: play A and B, click approve / skip / change
hypnomix fix  <scan folder> --decide smooth-3=approve,timing-7=skip      # or record decisions by hand
hypnomix fix  <scan folder> --approved --out "Song (fixed).als"          # apply only what you approved
```

**REAPER:** `hypnomix project Song.rpp` shows what is in a project (folders, items, takes, plug-ins, automation)
and `--render` renders its tracks without opening REAPER. `scan` on an `.rpp` checks missing files, item edges and
comp cuts, spikes, item edges that cut into a word, vocal pitch and doubles, plug-ins, the source recordings,
boosted noise and automation, each ReaComp against its own track's signal (the `devices` group: ReaGate and
ReaLimit are listed, not judged), the project file itself and the faders (the `structure` group), and names default-named tracks and
puts them in working order.
`fix … --out "Song (fixed).rpp"` writes what you approved into **one new project**: item fades, volume eases at
comp cuts and dips over spikes (as track volume automation), item edges opened to give a word back its first
consonant, track names and order (folders and sends kept), the suggested threshold, ratio, attack and release on
each approved ReaComp, and tuned vocals as **new takes** on your own items,
so the original take is one click away. Checked against REAPER 7.86's own renders.
`hypnomix automation list/show/offset/dip` works on an `.rpp` (and a HypnoDAW `.ardour`) as on a Live set:
`offset` and `dip` write a new project beside the original, with S-curve ramps and moves of at most 3 dB, and never
on a folder or send-fed track that carries anything but vocals.
`hypnomix reaper start` runs a small bridge inside the REAPER that is open (nothing is installed; every change is
one undo step), and `hypnomix chain master BOUNCE.wav --reaper --verify` builds the mastering chain on REAPER's
master from stock plug-ins only (ReaEQ, ReaComp, ReaLimit, JS Mid/Side for a clean bass-mono), then has REAPER
render the song and trims it to your loudness target and true-peak ceiling. `hypnomix reaper snapshot` saves every
fader, pan, mute, solo, send and plug-in setting (and `restore` / `diff`), `hypnomix reaper loop --bars 33-40`
renders and measures a stretch (with a one-change A/B, `--ab`, and `--revert`), and `hypnomix reaper diagnose`
solos each folder in the loudest bars and says who owns the sub, the bass and the vocal band: all three were run
in REAPER 7.86 on a two-track test project only, not on a real song. The REAPER guide:
`docs/guides/08-inside-reaper.md`; how it works underneath: `docs/REAPER.md`.

**HypnoDAW:** the same for a HypnoDAW session (`.ardour`; the wiki article "HypnoDAW" says what that is): `hypnomix project "Song/"` lists tracks, buses,
regions, plug-ins and automation, `--render` plays the regions the way the DAW layers them (upper regions cover
lower ones, with their own fade curves and gain envelopes), and `scan` runs the same checks as on an `.rpp`.
`hypnomix fix` writes approved region fades, gain, dips, fader/pan/mute moves, ACE Compressor settings (devices, sidechain) and masking cuts (on a free band of an ACE EQ already on the track) into ONE new `.ardour` snapshot next to the original (written and re-read by HypnoMix; not yet opened in a released DAW); the rest is listed to do by hand.

The scan runs every check below in parallel and writes one review list, most severe first. You (or an AI agent,
item by item with you) approve what to fix; `fix` writes only those changes into **one new set** next to the
original, then measures the new set again and tells you which problems are gone. It refuses to run if the set
changed since the scan, never overwrites a file, and won't touch tracks you marked as protected without asking
again. Every set it writes gets a structure check (`hypnomix check`) and a plain list of what changed
(`hypnomix diff`). `prep`, `automix` and `master` take `--plan`: instead of doing everything at once, each move
becomes a finding you approve or skip. `prefs` remembers what you usually approve and skip, so each review starts closer to how you work.
See [docs/WORKFLOW.md](docs/WORKFLOW.md). What comes next is opening everything the newest release added in real DAWs and on real songs; after that, colour for HypnoDAW, then readers for more DAWs: [docs/ROADMAP.md](docs/ROADMAP.md).

## Make new parts and textures

The **Workshop** tools make something new for a song you have, or for one you are starting
from a few chords, **from the song itself**. A drum take that sits where your drummer sits. A bass that locks to your
kick. A pad that glides between your chords. A cloud made of your own vocal, a choir built from one voice, a room for a
dry part. Each gives you takes to choose from, as plain MIDI and audio files, and none of it is made by an AI model: the
notes and sounds come from rules, the song's own facts and a seed, so the same seed gives the same file.

```
hypnomix leadsheet mix.wav --drums drums.wav --vocal vocal.wav --name "Song" --out lead     # the song on one page, with questions
hypnomix leadsheet lead/leadsheet-1/sheet.json --answer 1=ok --answer 2=ok --answer 3=F --answer 4=C --answer 5=ok --approve --out lead   # answer EVERY question, then approve
hypnomix part --sheet lead/leadsheet-2/sheet.json --role bass --out takes                    # four bass takes (report first without --out)
hypnomix hear --from takes --sheet lead/leadsheet-2/sheet.json --song mix.wav --out hear    # each take in your song, level-matched, with a click
hypnomix land takes --sheet lead/leadsheet-2/sheet.json --song "Song.rpp" --out landed       # a NEW project with the part on a muted track
```

The `--answer` numbers are the ones for the test song: give one for every question your own report lists, then `--approve`.

Every command is **report first** (no `--out` prints what it would make and writes nothing), writes **new files only**,
and the ones that make something take `--seed`, `--takes`, `--lock` (keep the bars you like) and `--sheet` (the readers, `chords`,
`feel`, `leadsheet`, `hear` and `land`, make one result and say in one sentence which of these they refuse). The two places a
command writes outside `--out` say so in their first lines: `land` puts a new project beside your original (never over anything),
and `loopbox` keeps its shelf index under the hypnomix home (or the file you name with `--shelf`). Human feel comes only from what was
measured in your own song, plus a little white jitter that never exceeds your players' own looseness: nothing you played
is quantised, and no timing drift is generated. A sketch you hear is a plain synthesised stand-in, **not your
instrument**. The guide [docs/guides/10-making-new-parts.md](docs/guides/10-making-new-parts.md) walks through a song
from nothing and a song you have, one command at a time; [docs/CREATE.md](docs/CREATE.md) is the reference for people and
agents who change the code. The app's **Workshop** tab does the same with sliders, and the Assistant can ask for a part in plain words.

**Checked, and not.** The Workshop tools are checked by measurement on synthetic songs with known chords, sections, feel and
rests: lengths, chord tones, positions against the bar lines, loudness, true peak, and that the same seed gives the same
bytes. Chord reading is about 80 percent right on clean pop harmony and has not been measured on real recordings. The Live
path of `land` has not been opened in Live, the real-time REAPER effects were checked as text and by arithmetic, not inside
REAPER, no Workshop tool has been run on a real song, and **nothing was judged by ear**.

## What's in the box

**Engineer: stems in, song out**

| command | what it does |
|---|---|
| `automix` | Stems → balanced mix → master. Per stem: role detection, clean-up EQ (resonances, mud, harshness), tone EQ, compression set by gain reduction, de-essing, loudness-based balance, panning, shared plate reverb, drum bus glue. Then it finds frequency fights between stems and carves the less important part. |
| `balance` | A first fader balance for a folder of stems, as proposals: one move per part with its role, its loudness while it plays and the vocal-to-band relation, compared with your own fader range when you have a profile. Faders only (no EQ, compression or pan: that is `automix`). Options: anchor part, vocal level against the band, per-role offsets. `--plan` sends the moves to the review. |
| `master` | Subsonic clean-up, optional reference tone match, glue compression, mono low end, true-peak limiter to a LUFS target. It test-encodes AAC/MP3 and lowers the ceiling if they would clip, then tops and tails. |
| `chain` | **No paid plug-ins needed.** Builds the mastering chain on Live's Main track from stock devices (EQ Eight → Glue Compressor → Utility → Saturator → Limiter), dials in every value from an analysis of your bounce, then records the result from Live and trims the Limiter until it measures on target. `chain strips` builds channel strips, return buses and aux sends from an automix recipe (in HypnoDAW over MCP with `--ardour`, or into a new snapshot with `--session`). |
| `sidechain` | Makes sidechain compression sound good. Finds every Compressor and Glue Compressor in a set with its sidechain on (Glue suggestions snap to its menu values), simulates it on the trigger (audio tracks render straight from the set; drum racks and synths come from an individual-track export via `--stems`) and measures each hit: how deep it ducks, how much has come back by the next hit, how even it is, and whether the release is so short it distorts the bass's low end. Then it suggests settings for a style: `clarity` (2-4 dB, back before the next hit), `pump` (6-10 dB, back right on the next hit) or `vocal-duck` (delay and reverb returns duck under the singer and bloom in the gaps). Writes a gain-reduction plot on the beat grid and before/after previews; `--apply` writes the settings to a new set; `--glue-to-compressor` swaps sidechained Glue Compressors for Live's Compressor with lookahead (same routing, makeup and dry/wet). |
| `masking` | Which stems fight over which frequencies, how often, and the exact cut that fixes it. Approved in a `--deep` scan, `fix` writes the cut as one band on the part's EQ, or on a new EQ added to its chain if it has none, in a new set / project (EQ Eight, ReaEQ). |
| `align` | Phase, polarity and time offset between mics on one source (kick in/out, DI + amp, snare top/bottom). |
| `translate` | Mono fold-down, phone, earbuds and car simulations, how much each streaming service turns it down, clipping after encoding. `--render` to listen. |
| `qc` | Release checklist: format, head/tail silence, cut-off endings, DC, clipping, true peak, loudness, phase, codecs. Exits 1 on failure. |
| `release` | Turns a finished master into the folder you upload, always a new folder: your master as a 24-bit WAV (byte for byte when it already is one), a dithered 16-bit / 44.1 kHz WAV, MP3 320 and AAC 256 with title, artist, album, track, year, genre, ISRC and cover, and a plain-words report on every file, including the true peak after the lossy files are decoded. `--check` first. |
| `versions` | The other versions a release asks for, from your own exported stems (no separation): instrumental, a cappella, TV mix and radio edit. Checks the stems add up to your mix, matches loudness with gain only, crossfades radio-edit cuts, and runs the release checks on every file. `--check` first. To check a delivered stems folder against its mix on its own (any DAW), run `python -m hypnomix.session.stemcheck STEMS --mix MIX.wav` (not a listed command yet): residual overall and per section, the likely cause, and the result in `stems.json`. |
| `compare` | This bounce against the previous one: lines them up, then says in plain words what changed (loudness, peaks, dynamics, tone and stereo width by band, each section), with level-matched A/B clips of the three spots that differ most. |
| `album` | An EP or album as a whole: which songs sit apart in level (judged on the loudest section as well as the whole), which are brighter, darker or boomier, the gap each pair could have, order options. Writes `ALBUM.md`; report first, and `--plan` turns any trim, tilt or silence change into a finding you approve. |

**Studio: from raw takes to mix-ready stems**

| command | what it does |
|---|---|
| `prep` | The assistant-engineer pass: rebuilds clipped peaks, repairs clicks and pops, removes plosive thumps, turns breaths down, removes hum and hiss (only where present), silences gaps with fades, fades every edge, converts dual-mono to mono, matches formats and lengths, gain-stages, names files in mix order. Every fix is logged with a timestamp. |
| `vocalign` | Timing for doubles and harmonies, pitch untouched. With a stack (2+ parts) it asks what the parts line up to and never assumes: `--to-average` (every part is nudged toward the group's average timing) or `--to-lead` (the parts follow the lead, which is never moved; `--lead NAME` names it); save the answer with `hypnomix prefs set harmony.reference=average` (or `=lead`). To the average it works **syllable by syllable**: every part's syllable starts are found (level rising in bands, the sound changing, the voice starting), matched across the parts so a missed one can't shift the rest, and measured against the group's middle (the median; `--lead-weight` lets the lead count more). Within 8 ms nothing moves (`--keep-ms`); past that a syllable moves a share that grows smoothly from 10% (`--stack-strength`) to 80% (`--fix-strength`) as it gets clearly off (beyond the song's own looseness, at least 30 ms: `--fix-over-ms`), less where the onset is unsure, never more than 60 ms (`--cap-ms`). Shared cut-offs are pulled together too (`--no-ends` leaves them). Each part gets one smooth warp: consonants and attacks copied as they are, the stretch in the vowels and gaps within ±25% (`--max-stretch`), and every stretch that doesn't move keeps its original audio sample for sample. With `--bpm` the targets lean 30% (`--grid`) toward the song's grid. Nobody is forced onto one lead. `--preset tight-stack` is the same at full strength (to within 5 ms of the group's middle, up to 150 ms). The report gives the spread per syllable before and after and names the problem areas. `--to-lead` aligns every part to the lead instead. Every result is measured again with an independent check (onset envelopes, per 2 s) and a part that would not end up tighter is left as it was; with both engines available it keeps whichever measures better. **Presets** (`--preset natural-double`, `tight-pop`, `loose-folk`, `rap-doubles`, `gentle-stack`, `tight-stack`), **protected areas** (`--protect 1:02-1:10`, kept sample for sample) and **sync points** (`--sync 1:31.2`, lined up exactly, measured to a fraction of a millisecond). **Pitch matching** (`--pitch 0.35`, off by default): a double's notes move toward the guide's, a harmony keeps its interval and only loses the drift; as gentle as `tune` and the chord under every note is checked first. **Formant / transpose** (`--formant "Dbl L.wav=0.4"`) for a wider stack. `alignset` does it all inside a saved Live set and writes the timing as warp markers on the parts' own clips in a new set (within 1.5 ms of the checked preview on a real song); the **HypnoMix Align** device (`aligndevice`) runs it from inside Live. See [docs/ALIGN.md](docs/ALIGN.md). |
| `tune` | Natural pitch correction for a vocal take. Finds every sung note and moves only its centre to the nearest semitone in the **song's** tuning (measured from `--ref MIX.wav`, not assumed A=440), so vibrato, scoops and slides stay as sung. The key only settles notes sung near a quarter-tone; `--guide LEAD.wav` settles harmony notes toward a consonant interval, and every part locked to the same grid matches the others. Extremely gentle by default: `--amount 0.35` (how far to pull), notes within `--tolerance` 20 cents untouched, never more than `--max` 25 cents moved (no note becomes another), undecidable notes flagged rather than changed. **Chord check (default):** before any note moves, the chord the instruments play under it is read from `--chords INSTRUMENTAL.wav` (the song without vocals; else the `--ref` mix). A note whose nearest semitone clashes with that chord while the other neighbour fits it (B sung sharp over a C chord: C was likely meant) is left as sung and listed as ASK with the chord and the suggestion; you answer with `--note-answer 0:15.32=C`. Flagged notes carry the chord's suggestion too. Correcting without a chord source is refused (`--no-chord-check` to override); `scan --backing INSTRUMENTAL.wav` passes it on, and `fix` lays the chords into each take's own time through the comp clips. A note's pitch is read from its settled part (not the scoop into it or the fall off it), and how far that can be trusted scales the move: a note too short or unsteady to measure is listed as UNSURE and left alone, a half-sure one is moved part of the way. Rubber Band (formants kept) shifts each stretch with a moved note, and only those stretches are replaced: everything else stays the original take bit for bit. Each correction glides in and out as an S-curve (80 ms, longer for a larger move), stays shifted across short gaps between moved notes, and is joined to the take where its waveform lines up with the original, so a join has no click, level dip or pitch jump. Output lines up with the input sample-for-sample and keeps float overs. Writes a note-by-note report and a pitch plot. From a Live set, `fix` tunes the take files under a track's comp clips (one `--key`) and points those clips at the tuned takes in the new set: the comp stays the person's own clips, natively in Live, and no rendered copy of the track is made. On a real harmony: median 25 → 6 cents off, notes within ±15 cents 30% → 83%, syllable timing unchanged (median 0 ms). |
| `clipmatch` | Evens out clips recorded at different gain or mic positions: loudness and tone. Works on files, on a track in your Live set (`--als`), or on a REAPER / HypnoDAW project (`--project`, writing matching gains into a new project file). |
| `takes` | Ranks takes by clipping, noise, hum, pitch and timing, and writes a comp list: the best take for each section. With the take tracks named and `--comp-into SET.als` (dry run by default, `--apply` writes a NEW set), writes a comp track made of clip edits on your own take clips (never rendered copies), with 10 ms crossfades moved off word-initial consonants and `--pick SECTION=TAKE` overrides. |
| `soundcheck` | Listens to your interface input and tells you how to set the preamp before you record. `--watch` gives a live meter. |
| `cleanup` | Demo rescue: hum, steady noise, rumble, DC, silence. |
| `vocallevel` | Vocal level line to line: does the vocal stay even from one lyric line to the next, and do the upper parts sit under the melody (1.5 dB by default)? Measured as heard (solo exports) or from renders. Run it in the first scan and again before every final export, because edits made since (restored comps, re-tuned notes, fader moves) can change it. `--apply` writes the fixes as volume automation in a new set, or as volume envelope points in a new REAPER project (unit-tested; on 2026-11-26 the envelopes were opened in REAPER 7.86 on a two-track test project and read back; not run on a real song, not judged by ear). |
| `dehiss` | Spectral de-hiss plus a smart gate for one track: learns the hiss from the quietest moments, turns down only the frequency bins that sit at hiss level (smoothed so it never sounds watery), and fades the gaps with look-ahead so note attacks and tails stay natural. The gate has hysteresis and a 150 ms hold, so soft note tails can't make it chatter (which sounds like crackle). |
| `voices` | Balances vocal harmonies around the part **you** choose. Run it with the stems first: it lists the parts (usual note, level, how long they sing together) and asks. Then `--anchor lead|lowest|highest|TRACK` (left as it is), `--reduce above|below|both`, `--above-db` / `--below-db` per step (0, 1, 1.5, 3, 4.5, 6 or any value), `--spread ladder|flat`, `--max-cut`: only turns parts down, bar by bar, where they sing together, into balanced copies. Spacing can also be stated: `--root-step 4 --upper-step 5.5` (the lowest harmony is the basis, the next one up 4 dB under it, higher ones 5.5 dB under it), saved as your default with `voices --confirm`. The suggested setting is `--tame`: harmonies stay a little under the lead (at least 1.5 dB, `--lead-margin`), a higher part more than 1.5 dB louder than the part below it (`--tolerance`) comes down to that edge, the lead is never turned down, and it reports where the harmonies sit at one level (no space between them); nothing goes further unless you choose a step size. With raw renders, `--fader NAME=dB` compares the parts as heard; better, `--set SET.als` measures each part after its track's compressors and fader (loudness per window, BS.1770) and `--apply-set NEW.als` writes the spacing as track volume automation, which comes after the chain and lands exactly. Where the parts above would need more than the cut limit, the lowest harmony comes up instead (`--root-raise`, never closer to the lead than the margin). It reports the spacing it actually achieved. `--split` re-arranges the stems into Voice 1 (lowest) … Voice N (highest) so one fader per voice sets each step of the stack; the voices add up to the inputs exactly. Use post-chain stems (Live: Export → All Individual Tracks). |

**First pass and review**

| command | what it does |
|---|---|
| `scan` | Runs every check on a Live set, a REAPER project, a HypnoDAW session or a folder of recordings (with a plain-text session-info export beside them, read for track names, clip positions and markers). Changes nothing; writes `REVIEW.md`. |
| `preflight` | Sanity of the files before any work: mixed sample rates or bit depths, stems of different length, duplicates, fake stereo, silent or clipped files, lossy sources, missing files, names that will not travel. Report first; `prep` repairs what it can. |
| `demo` | A 40-second synthetic song with six labelled problems, as a folder of stems or a REAPER project (`--kind reaper`, the one with the full scan, hear, apply loop), to try it on nothing of your own. |
| `handoff` | Turns the by-hand list into your DAW's own words: `HANDOFF.md`, a checklist in song order, plus markers (a new Live set with locators, a new REAPER project with markers, or a MIDI marker file and CSV for any DAW). |
| `import` | Brings a project from another DAW across as a NEW HypnoDAW session folder: `import PROJECT OUTDIR` (`--sr`, `--from`, `--allow-outside`). Reads .als sets, .logicx projects (.band too), .dawproject files (the open format several DAWs save), .rpp projects and .mid files (every channel message kept: bend, controllers, pressure, so MPE comes across whole); .ptx / .ptf / .pts sessions and .aaf exports are read by two readers that come with HypnoDAW's add-on, which is for Apple-silicon Macs, with a beta for Intel Macs and Windows, so without it those cannot be imported. The project is only read, and only audio inside it is copied (`--allow-outside`, or the app's 'Also copy audio from outside the project', takes the rest; a .als set copies its samples wherever they are, as `als2ardour` does, and lists the ones from outside). The written session is read back by HypnoMix's own session reader before it is kept. `IMPORT-REPORT.md` lists what was left out or changed and what each reader knew it could not carry; plug-ins are listed by name where the file type has them (a .logicx import carries installed third-party AU effects and instruments — or an installed VST3 twin with converted JUCE state — plus Gain, Channel EQ, Compressor and Reverb stand-ins, trimmed MIDI lengths & loop unrolling, region mute, overlapping crossfades, Track & Master Volume/Pan/Mute automation, matched Aux reverb return buses & sends, and a Song Start marker). What each file type carries is in the wiki article on HypnoDAW. Checked: .als through als2ardour's own tests; .logicx decoded from real packages saved by version 10.7 and 13.0, with fader values, mutes, solo, region gain/fades, output routing, plug-in names/settings and region places verified, and imported into HypnoDAW; .dawproject, .rpp, .ptx and .aaf only with files made by the tests or stand-in readers. No imported session has been opened in a released DAW. |
| `export-project` | Exports a HypnoDAW session (`.ardour`) to a NEW `.dawproject` file or `.rpp` project: `export-project SESSION.ardour OUT(.dawproject|.rpp)`. Carries tracks, buses/folders, fader, pan, mute, solo, colour, audio regions (position, start, length, gain, fades, mute), MIDI regions with notes, aux sends, markers and ranges, tempo map, time signature and volume/pan automation. Plug-ins are named, never translated, and `EXPORT-REPORT.md` next to the output lists everything not carried. Audio paths are written relative to the output; nothing is written into the session folder. |
| `als2ardour` | Brings a Live set across as a NEW HypnoDAW session folder (`.ardour`; tracks, clips, fades, gain, automation, tempo; the audio is copied): `als2ardour SET.als OUTDIR`. The Live project is only read, and EQ Eight, Glue Compressor, Saturator, Utility and Limiter come across as ACE EQ, ACE Compressor, HypnoMix Saturator, HypnoMix Utility and HypnoMix Limiter with their settings; `IMPORT-REPORT.md` lists what they could not take and everything that was not carried (other devices, plug-ins, warp maps, Session clips). Written and re-read by HypnoMix; not yet opened in a released DAW. |
| `studiodefaults` | Writes a NEW numbered copy of a HypnoDAW session (`.ardour` or session folder) with the default HypnoMix plug-ins before the fader on every audio/bus track (ACE EQ, ACE Compressor) and Main (ACE EQ, ACE Compressor, HypnoMix Limiter); the original is only read. |
| `inventory` | Read-only inventory of every device, rack chain/macro, Max for Live patch, and third-party plug-in parameter in a Live set (`.als`), as JSON (`--json`) and Markdown (`--md`): `inventory SET.als [--json OUT] [--md OUT]`. Opaque plug-in state blobs are reported only as byte count and SHA-256, never guessed. Checked by unit tests on synthetic `.als` sets. |
| `remix-desk` | Notes and orders for remixes from a paired phone, and how an AI agent answers them: `feedback [--song SLUG]` and `jobs` list them, `progress`, `add`, `done` and `fail` report on one order (docs/APP.md, "Remix Desk") |
| `store` | Free and open-source plug-ins, synths, instruments, drum kits and sample packs, installed from their publishers' own downloads (`store search reverb`, `info`, `install`, `uninstall`, `updates`; `--mpe` keeps only the items whose maker documents MPE). **Plug-ins are Mac only for now**: on Windows and Linux it installs the sounds, and for a plug-in it names its publisher's page. Nothing downloaded is run: an installer package, whether inside a disk image or the download itself, is kept and opened in Apple's Installer for you to click through. A download that cannot be checked against a published SHA-256 is refused unless you pass `--unverified`. The app's Store tab does the same, with an MPE mark and filter. |
| `engine` | HypnoDAW, the add-on for HypnoMix (Plugin Suite and DAW companion) installs (engine 0.6.2 on Apple-silicon Macs, a beta on Intel Macs and Windows; already bundled in the HypnoDAW installer): `engine` and `engine status` say what is added, `engine where` the folder, `engine install` and `engine remove` report what they would do and change nothing until you add `--yes`. The address and SHA-256 come only from the manifest shipped inside the app; the download is checked before anything is unpacked; the engine is a separate program under the GNU General Public License (version 2 or later). |

**Workshop: new parts, textures and spaces from your own song** (report first, new files only; see [docs/guides/10-making-new-parts.md](docs/guides/10-making-new-parts.md))

| command | what it does |
|---|---|
| `leadsheet` | The song on one page (bars, tempo map, key, chords with how sure each is, sections and energy, feel, drum hits, vocal phrases and rests), read from a recording, a Live set, a REAPER project or a HypnoDAW session, or made from a few typed lines. Unsure things become numbered questions; `--set` and `--answer` correct into a new sheet, `--approve` says you checked it, `--click` plays the bar lines and chord roots over your song. |
| `chords` | The chords of a song bar by bar, each with its confidence and its nearest alternatives; the bar lines are checked against the chords first. About 80 percent right on clean pop harmony: check it. |
| `feel` | How your own players sit against the grid, per instrument and slot of the beat, with swing, accents and looseness, in milliseconds; from a drum stem, a mix, stems or MIDI. Nothing is quantised. |
| `humanise` | Gives a MIDI part made elsewhere the feel measured from your song: swing, the instrument's habit, a little white jitter capped at your own looseness. |
| `drums` | A drum part from a style that follows your sections and feel, or `--around` to add only what your own drums leave free. MIDI takes plus a sketch. |
| `part` | One instrument at a time: bass (locked to your kick), pad, chords, arpeggio, counter-melody (only in the vocal's gaps) or hook. MIDI takes plus a sketch. |
| `pulse` | A sound gated, pumped or chopped by your own drum hits, or a drone from the key; optionally the pattern as MIDI. |
| `chop` | A recording re-cut on its own hits and played in a new order on your song's groove (`--chaos 0` is the original). |
| `granulate` | A recording turned into clouds of grains: ten presets, key lock, bursts on your own kick. |
| `sampler` | A short clip of yours played as an instrument by a MIDI part. |
| `stack` | A choir that follows the chords, in-key harmonies or a wall of doubles, built from one vocal take; the lead is never touched. |
| `reverb` | A reverb (hall, plate or made impulse response) rendered as a new file, with its decay measured against what you asked, and tied to the song's tempo if you like. |
| `echo` | A delay in note values through the song's tempo map, each repeat darker, feedback below 1, optional throws on the last word of a phrase. |
| `degrade` | A worn-tape or lo-fi copy of a part: wobble, tone loss, dropouts, bit depth, noise, level-matched. |
| `loopbox` | A local shelf of your own loops: `index`, `search`, `fit` to the song's tempo and key, `make` a starter pack, or cut loops `from` your own song. |
| `recipe` | Sixteen ready-made chains of the tools above, each a place to start (a choir from one voice, a frozen swell into each chorus, glitch percussion, a kick-gated drone). |
| `hear` | Audition a part in your song: four level-matched files per take (song alone, with the part, the part alone, with a click), starting on a bar line. |
| `land` | Put the parts you kept where you work: files with import notes, a NEW REAPER project or Live set beside yours with switched-off tracks. Never in place. The Live path has not been opened in Live. |

**Live: hands on the set** (through a patched [AbletonOSC](https://github.com/ideoforms/AbletonOSC), bundled)

| command | what it does |
|---|---|
| `live` | Faders in exact dB, sends, pans, mute and solo; any device or VST/AU parameter, raw or in displayed units ("2.5 kHz", "-3 dB"); transport; snapshots; input routing, arming, monitoring and punch recording with take lanes. |
| `loop` | Plays bars, records them, measures them, and compares with the previous take and your profile. `--ab "db Lead -2" --revert` for one-change A/Bs. |
| `diagnose` | Solos each group in the loudest section of a song: who owns the sub, the bass and the vocal band. |
| `probe` | Max for Live meters on every track, after their plug-ins: loudness (BS.1770), peak, 8 bands, width, low-end mono, ten times a second with the bar. Each probe says what its track is, its priority and whether it is protected; HypnomixMain on Main carries the song card, builds an editable mastering chain of Live's own devices in a rack (Build chain; Match target turns its Limiter to your loudness target; Save keeps your edited chain or your own rack as a template) and records Main for a review before export. `probe listen` / the app's Live tab turn one play of the song into a review. See docs/LIVE.md. |
| `abset` | One new set with every proposed fix next to what you have, switched off (a copy of the changed device, or a muted copy of the track): the HypnoMix device switches A / B / Blind instantly with every plug-in, loudness-matched from the probe on Main. |
| `plugrender` | Renders tracks from a set offline through their real VST3/AU plug-ins, restored from the state Live saved (optional `plugins` extra, pedalboard). Live's Utility, Compressor, Glue and Limiter are modelled; other devices are named as skipped. `ab --plugins` previews device fixes through the chain. |
| `plugins` | Lists the plug-ins installed on this computer in the standard folders (VST3, Audio Units, CLAP, LV2), marks the ones on the free list below, and with `--check` loads each VST3 / AU without its window, each in its own process with a time limit (optional `plugins` extra). `--save` keeps the list in your preferences (`tools.plugins`); `--json` for agents. Read-only apart from your preferences file. |
| `plugrecs` | Recommends plug-ins per track and for Main, for a `.als`, `.rpp` or `.ardour` project: the jobs still open (EQ, compressor, de-esser, noise reduction, limiter, loudness meter) from each track's role and, with `--scan DIR`, the scan's findings, leaving out what a switched-on device already does. It names what you have installed first, then the DAW's own device, then a free Store item. Advice only: it writes `plugrecs.json` and `PLUGRECS.md` and never touches the project; `--json` for agents. See [docs/PLUGINS.md](docs/PLUGINS.md). |

**Session files** (a saved `.als`, with Live open or closed; every change goes into a new set)

- `render` turns tracks in a `.als` into full-length stems without opening Live (clip gain, clip fades and warps baked in, warped clips stretched **without changing pitch** like Live does; `--sources` swaps in cleaned files, `--tighten` silences the hiss around each clip's performance).
- `name` names every track and group by how it sounds: drums, kick, bass, guitar (notes that die away), strings (held notes, steady tone), lead vocal and harmonies (moving vowels), keys, pads; text clues from names, files and presets first; unsure tracks become "Instrument" and are listed for you; `--apply` renames them in the open set, `--undo` puts them back.
- `motion` keeps repetitive sections alive before the final mixdown: it learns the effect moves you draw by hand (`--learn` your finished songs) and offers risers, low-pass dips, slow filter drifts, reverb swells, delay throws, outro washes, drum stutter rolls, gate chops and drop-outs on the sends, filters and racks the set already has, each an option with fine controls (length, depth, dB, pattern), written as automation or clip slices in a new set.
- `devices` checks every Live device on every track by what it actually does to that track's audio (rendered from the set and played through the chain in order): compressors and Glue (reduction while the part plays, squashing, releases faster than the bass notes, attacks that clamp drum transients; a suggested threshold fitted to the usual amount for that kind of part, with attack and release for the part and the tempo), gates (threshold against the noise floor and the phrases), limiters on tracks, and missing low cuts on parts that aren't bass. Space checks, by hand and as options only: a delay that is not synced and is more than about 5 % off the nearest note value at the song's tempo (1/4, 1/8, dotted, triplets; anything shorter than a 1/16 triplet is a doubling and is left alone) gets the nearest value in ms and notes, and a reverb with no low cut, or one under about 150 Hz on a return, gets a low cut around 200-400 Hz suggested; a reverb on a bass or kick track gets a note. In REAPER the settings saved inside ReaDelay and ReaVerbate are not read yet, so ReaDelay times are not judged and only a ReaEQ high pass on the track counts as a reverb's low cut. In HypnoDAW ACE Reverb has no low cut of its own, so an ACE EQ high pass or an ACE High/Low Pass Filter on the same track or bus counts. Checked on small test projects, not on real songs. Third-party plug-ins are skipped (their settings aren't readable); suggestions are options, written to a new set when approved. `duck` keeps the vocal reverb and delay out of the way of the words: for each reverb or delay return the vocals send to, it measures the ducking you already have (from the vocals, rendered from the set) and proposes a re-tune when it barely ducks, ducks too hard or doesn't let go in the gaps, or proposes adding a sidechained Compressor at the end of the return, fed by the vocal group (Post FX), ratio 4, ~1 ms attack, ~205 ms release, threshold fitted to about 3 dB while the singer sings (reverbs lighter); options only, part of the vocals scan.
- `cliplevel` finds clips of the lower harmonies sitting well under the rest of their track (more than 4 dB, as heard with the fader) and offers clip-gain raises up to the track's usual level, never closer than 1.5 dB to the lead, never applied unless approved (the vocals scan proposes them).
- `borrow` offers loops the song's original project had and the new version no longer plays (MIDI and audio, Arrangement or Session view) as layers on new switched-off tracks; a MIDI loop is the window that already sits in the song's groove, only where its notes fit the section's scale, nudged as a whole so its first note lands with the song's downbeats.
- `order` puts tracks in working order (drums, bass, keys/guitar/synth, vocals, other melodic; lowest to highest pitch inside each, groups as blocks) and, in a vocal stack, moves each part onto the track for its pitch so one fader sets one voice (level kept with clip gain; comped clips are listed by hand); on by default in the first pass, `hypnomix prefs set cleanup.order=off` to opt out.
- `tidy` retires switched-off tracks (old takes, replaced originals, copies: removed, or `--mode bottom` to move them down renamed "old: …") after writing a full "(archive, all takes)" copy, and consolidates one instrument's clips onto one track where two neighbouring tracks sound the same (same devices, sends, pan, output; fader difference made up with clip gain). Clips may overlap only where the overlap is silence: one clip is then cut back to the other's edge, and only when the part cut off renders under `--silence-db` (-55 dBFS), so no sound is overwritten; on by default in the first pass (`cleanup.retire=off` / `cleanup.consolidate=off` to opt out). Afterwards `check --allow-removed` treats the retired and merged tracks as expected.
- `edges` finds clip edges and fades that cut into a word. Main check: **consonants**. Each take is rendered with its edges opened and the track as it plays. An "s", "sh" or "t" (a 30-300 ms run where 3.5-10 kHz is within 25 dB of the take's own high-band peak and dominates the sound) that the comp plays 6 dB or more down is flagged, but only where the comp goes on with the word right after it; where the comp leaves the word out, adding its first consonant would leave a stray "s". Fixes, in order: shorten the fade that eats it; move the start to 10 ms before it (trimming a clip that ends right there and any muted clip under it); move a comp switch later when a take sings the consonant across it. They are re-checked until clean, then render-compared: a change is undone if the peak rises more than 2.5 dB beyond what it restores (two takes doubling). It also lists long fades that duck the start of a word, and sound running across a clip edge (listen-only). Switched-off comp originals are checked too. It runs in the scan's `clips` group.
- `check NEW --against OLD` matches tracks by id: a new order or new names (from `order`, `name`) are reported as info, not errors.
- `timing` first detects the song's grid from where the hits land, bar by bar (straight 16ths, 8th- or 16th-note triplets, or a mix; conservative: straight unless triplets are clearly there, triplet sections of 2+ bars), so a triplet is never nudged onto a 16th; then it finds instrument hits (audio and MIDI: drum racks and synth bass too; a MIDI fix moves the note, and a note in a looped clip only if it is off the same way on every pass, while one that is identical on every pass is marked as probably a programmed feel). The low end comes first: bass is checked against the drums on every beat and downbeat with a tight tolerance (at least 12 ms) and moved 70% toward them, drums are the reference (never pulled toward the band), and bass and drum findings rank first; `--apply` works in passes: the drums first (against the other drums or the grid), then the bass measured again against the corrected drums, then everything else against the band as corrected (a hit that no longer needs a fix is skipped); a hit on a looped clip can be fixed with `--unroll-loops` (the loop becomes one copy per pass, checked to play sample for sample the same, and only the copy holding the outlier is nudged; `hypnomix unroll` does just the unrolling); optional items (melodic parts, notes that look deliberate) only with `--ids` or `--all-listed`; it finds instrument hits that are out of time with the band and nudges only those: each hit is compared with the other instruments on the same 16th (or the grid plus that player's own push/lay-back), tolerances follow the song's own looseness and are tightest on downbeats and loosest on 16ths, and `--apply` adds a few warp markers around each fixed hit in a new set (editable in Live, nothing quantized); hits too crowded to stretch cleanly are listed as needing a hand.
- `smooth` finds sudden volume jumps on Arrangement audio clips: clicks at clip edges and loop seams, level jumps where one clip cuts to the next mid-phrase (comped vocals), and short spikes such as pops and plosives; it skips drum-like tracks, switched-off tracks and repeated loop copies, and `--apply` writes a new set with short fades, quick dips and eased ramps that scale your existing automation.
- `distortion` finds audible distortion and proposes a fix for each case: in the recordings (clipped, flat-topped takes with count and bar; clicks and crackle; possible saturation, where a source's loud passages carry far more odd harmonics than its own quieter ones; aliasing; true-peak overs in renders and the mix) and in the device chains (it estimates the level hitting every device from the clip audio and each gain change before it, then flags Saturator, Dynamic Tube, Amp, Overdrive, Drum Buss and Roar driven hard, Limiters doing heavy gain reduction, compressors and limiters releasing faster than a bass cycle, Glue Compressor's Soft Clip pushed by its makeup, extreme EQ boosts and limiters stacked in series). Give it Live's individual-track export with `--post` and it confirms each finding: every audio track's clips are rendered without devices and compared with its stem. A linear path (EQ, delay, gain riding) is fitted on the quiet passages, and whatever the loud passages add beyond it is distortion. `--apply` writes only the pure parameter fixes (for example Saturator Drive 18 dB → 4 dB) to a new set in the same folder, skipping automated parameters; declipping, re-recording and new devices stay as advice. `scan()` returns the findings for scripts.
- `unroll` turns a looped Arrangement clip into one copy per pass (same sound, checked by rendering before and after), so a single pass can be nudged or changed on its own.
- Also `mine`, `audit`, `automation`, `refs`, `profile`.

**Ears:** `measure`, `key` (the song's key, section by section, with a confidence), `sections`, `match`, `tonal` (a tone target from your own songs), `harsh` (harsh 2-6 kHz build-ups), `compare` (this bounce against the last), `spectrogram`, `punch`, `stems`, `separate` (a mix into stems), `midi` (audio to MIDI), `pitchcheck` (pitch and loudness difference between two captures: run it after any re-render), `clicks` (finds clicks and crackle). Run `hypnomix` for the full list and `hypnomix <command> -h` for each one.

**Tempo and variety** ([docs/TEMPO.md](docs/TEMPO.md))

| command | what it does |
|---|---|
| `tempomap` | Maps human tempo changes, bar lines, meter changes and free time on whole mixes or multitrack projects (Live `.als`, HypnoDAW `.ardour`, REAPER `.rpp`), writing one exact tempo for fixed-grid songs. `--follow` keeps your audio untouched; `--click` and `--unsure-click` check by ear first. |
| `loops` | Finds the best 1, 2, 4 and 8 bar loops in a free-played take, grouped by groove, and lines them up in Session slots to try. |
| `tighten` | A gentle quantise: hits move part of the way to the click, close ones stay put, a full snap is refused. Works on Live sets and REAPER projects (stretch markers). |
| `breathe` | Small tempo changes by section for a song recorded to a rigid click, with a preview of your mix bent along the new tempo. |
| `variations` | Finds parts that loop the same bars over and over, and unused takes of the same part that fit; adds them on new, switched-off tracks next to each part. |
| `colour` | Proposes new timbres where a part sounds the same throughout (measured per section: tone in six bands, texture in notes a bar): width, grit, space, movement, an octave copy, or `double` (Live sets only: a new switched-off MIDI track with Live's Drift playing the line transcribed by machine with `midi`, unquantised, 6-10 dB under the part; check it by ear), as a chain of stock effects (Live's library presets, REAPER's stock JSFX or HypnoDAW's own devices) on a new, switched-off copy of the part beside it, holding only the bars concerned, each with a before / after clip. Options: `--part`, `--family`, `--max`, `--amount`, `--static`, `--block`. Proposals only: `--apply NEW.als|.rpp|.ardour --ids colour-1,…` writes the ones you pick (into a new project, or a new snapshot in the same HypnoDAW session folder), `--plan` puts them in the review. Live sets, REAPER projects and HypnoDAW sessions; installed free plug-ins are named as alternatives, never written into a project. |

## Install

**Two separate installers — pick what you need:**
- **HypnoDAW** (full desktop DAW): bundles the verified **HypnoDAW** audio engine inside the app so it opens straight into HypnoDAW with zero extra engine download step.
- **HypnoMix** (Plugin Suite and DAW companion — pure MIT, smaller download): for Ableton Live, REAPER, or any other DAW — no engine bundled (you can still add HypnoDAW later from Setup with one click, about 29 MB / about 105 MB once unpacked on Apple-silicon Mac, checked against a SHA-256 fingerprint before unpacking).

It is built on Ardour, a free open-source DAW under the GNU General Public License.
HypnoDAW is young: its engine runs on Apple-silicon Macs, with a beta for Intel Macs and Windows. Steps written here for it were written against Ardour 8 or 9, the free DAW it is built on, and not every one has been tried in HypnoDAW yet. HypnoDAW is for Apple-silicon Macs (macOS 13+), and a beta for Intel Macs (macOS 12+) and Windows 10/11 (64-bit). HypnoDAW is coming later for Linux; HypnoMix (Plugin Suite and DAW companion) works with Live, REAPER or another DAW. There is **no engine for Linux yet**: there the app says HypnoDAW is not available for that computer yet and downloads nothing. Its engine is a separate program under the GNU General Public License (version 2 or later), shipped with `COPYING` and `SOURCE.txt`; HypnoMix itself stays MIT and contains none of the engine's code (see [THIRD_PARTY.md](THIRD_PARTY.md)).
The engine's source is public at https://github.com/drtranceypants/hypnomix-daw.

**The easy way: download an installer.** Every installer carries its own Python, ffmpeg and Rubber Band (the official GPL program, run on its own; its licence and source are in the app's `licenses/rubberband` folder and attached to every release), so there is nothing else to set up.

**HypnoMix's own plug-ins come inside the app.** HypnoBass, HypnoBoard, HypnoHarmony, HypnoJam (Apple-silicon Mac only), HypnoMaster, HypnoChannel, HypnoVocal, HypnoBalance, HypnoSampler, HypnoDrumGate, HypnoShimmer and The Hypnotizer (CLAP and VST3 on Mac and Windows, plus Audio Unit on a Mac; source in [`native/`](native/)) are inside every installer. The first time the app opens after Setup it asks **Install the HypnoMix plug-ins (recommended)**: **Install all**, **Install chosen** or **Not now** (the same list is in Setup, Extras). They are copied into your own plug-in folders, so no password is needed, and anything with the same name is saved to `~/.hypnomix/plugin-backups/` first. Restart your music program afterwards so it finds them. HypnoJam's AI engine and model (about 1.9 GB, `mrt.cpp` + Magenta RealTime 3) are not bundled in the installer; download them on demand from **Setup → Extras → HypnoJam AI Bandmate** (Apple Silicon Metal, Windows CUDA/Vulkan, or Linux Vulkan). To build the native plug-ins yourself: `tools/build_native_plugins.sh` (Mac) or `tools\build_native_plugins.ps1` (Windows).

| platform | **HypnoDAW** (Full Free Desktop DAW) | **HypnoMix** (Plugin Suite & DAW Companion, pure MIT) |
|---|---|---|
| Mac with Apple silicon (M1 and later) | [Hypnomix-mac-arm64.dmg](https://github.com/drtranceypants/hypnomix/releases/latest/download/Hypnomix-mac-arm64.dmg) (macOS 13+) | [Hypnomix-Standalone-mac-arm64.dmg](https://github.com/drtranceypants/hypnomix/releases/latest/download/Hypnomix-Standalone-mac-arm64.dmg) (macOS 12+) |
| Mac with an Intel chip (macOS 12+ / Rosetta on macOS 12) | [Hypnomix-mac-intel.dmg](https://github.com/drtranceypants/hypnomix/releases/latest/download/Hypnomix-mac-intel.dmg) (beta engine) | [Hypnomix-Standalone-mac-intel.dmg](https://github.com/drtranceypants/hypnomix/releases/latest/download/Hypnomix-Standalone-mac-intel.dmg) (macOS 12+) |
| Windows 10 / 11 (64-bit) | [Hypnomix-windows-setup.exe](https://github.com/drtranceypants/hypnomix/releases/latest/download/Hypnomix-windows-setup.exe) (beta engine) | [Hypnomix-Standalone-windows-setup.exe](https://github.com/drtranceypants/hypnomix/releases/latest/download/Hypnomix-Standalone-windows-setup.exe) |

The installers are not yet signed, so the first time macOS or Windows asks you to allow it (the download page at
[hypnomix.bradfieldenterprises.org](https://hypnomix.bradfieldenterprises.org) shows how). On first open the Mac app offers to copy the
AbletonOSC remote script into Live (on Windows it is a box to tick in the installer); then restart Live and pick **Control Surface: AbletonOSC**. The installed app also sets up the `hypnomix` command, the `AI agent` folder (with Claude Code skills and MCP config) and every optional extra from Setup. The app's guided setup and the four ways to work
with AI (just the app, an AI key, a local model, a desktop AI app), with costs: [Setting up, and choosing an AI](docs/guides/09-setup-and-ai.md).
Building the installers yourself: [packaging/README.md](packaging/README.md).

**From source** (the command line, Claude Code, and every extra). Needs macOS or Windows 10/11 (Windows is newer and less tested; the unit tests run on both for every change). Linux: HypnoMix may run from source there, but the project does not test on Linux. Python 3.9+ (the Assistant's Claude provider needs 3.10+: Anthropic's library does not support 3.9, and the other providers work there), ffmpeg, Rubber Band 3+ (for `tune`, and for `vocalign`'s formant and transpose options; on a Mac `brew install ffmpeg rubberband`), and Ableton Live 11 or 12 for the Live features (a set saved by a newer major version of Live is read with one warning, and the tools that write a new set refuse it unless forced). The file tools work without Live; REAPER projects and HypnoDAW sessions are read directly.

```bash
git clone https://github.com/drtranceypants/hypnomix && cd hypnomix
uv venv && uv pip install -e .
source .venv/bin/activate        # puts `hypnomix` on your path; do it in each new terminal (Windows: .venv\Scripts\activate)
hypnomix install                 # only if you use Ableton Live
hypnomix doctor
```

`hypnomix install` copies the AbletonOSC remote script into Live's User Library and walks you through the rest. Then restart Live and choose **Settings → Link, Tempo & MIDI → Control Surface: AbletonOSC**.

To give HypnoMix access to more of your plug-ins' parameters, run `hypnomix install --plugin-params`. It adds one line to Live's `Options.txt`.

`loop` and `diagnose` record what Live plays through [BlackHole](https://github.com/ExistentialAudio/BlackHole). `hypnomix install` explains the two-minute setup.

Optional features. In the installed app, Setup → Extras installs `reference`, `ml` and `plugins` on a click; the installers already include `assistant` and `critique`. From source, run the install line in the `hypnomix` folder:

| extra | adds | install |
|---|---|---|
| `reference` | `hypnomix reference` (Matchering; GPL-3.0, kept separate so HypnoMix stays MIT) | `uv pip install -e ".[reference]"` |
| `ml` | `hypnomix separate` (split a finished song into stems) and `hypnomix midi` (audio → MIDI) | `uv pip install -e ".[ml]"` |
| `plugins` | `hypnomix plugrender` and `ab --plugins`: render through your real VST3 / AU chains (pedalboard; GPL-3.0) | `uv pip install -e ".[plugins]"` |
| `assistant` | the app's chat: with your own key from Anthropic, OpenAI or any OpenAI-compatible service, or a model on your own computer (already in the installers) | `uv pip install -e ".[assistant]"` |
| `critique` | `hypnomix critique` (a cloud model listens and writes notes by ear; Gemini or OpenRouter key, from the app's settings or `GEMINI_API_KEY` / `OPENROUTER_API_KEY`) | `uv pip install -e ".[critique]"` |

## With Claude Code

Open the repo in Claude Code and ask for what you want:

> "Mix the stems in ~/Music/Bounces/Night Drive. Make it sound like this reference."
>
> "I'm about to record acoustic guitar on input 2. Set up a track and check my levels."
>
> "Align the harmonies to the lead vocal and tell me what you changed."
>
> "Master this for Spotify and check it'll survive on a phone."

Nine skills ship in `skills/`: **first-pass** (ask your preferences once, scan a whole song with parallel subagents, then review and apply fixes one at a time), **mix-engineer**, **mastering-engineer**, **tracking-session**, **live-mixing**, **create-parts** (build the lead sheet first, show its questions, make takes by rule, hear them before landing), **harmony-balance** (`voices --learn` measures how far your harmonies sit under the lead and from each other in your own finished songs; `--tame` then only corrects what falls outside your habits), and the on-demand **remix-production** playbook (non-destructive remix snapshots, vocal/harmony preservation, short-section auditioning, and pre-flight bounce checks), and **taste-memory** (read what HypnoMix learned about your taste, start from it, and add to it in your own words). `agents/` holds the **hypnomix-scanner** subagent the first pass uses. They teach Claude the workflows, the safety rules (snapshot before touching your set, respect automation, ask before taste calls), and how to explain each move.

To use the skills from any project, add the repo as a plugin marketplace: `/plugin marketplace add drtranceypants/hypnomix`.

`.mcp.json` also connects the [Ableton MCP](https://github.com/ahujasid/ableton-mcp) (telemetry off), which lets Claude create tracks and load devices. Together with `hypnomix live` it can rebuild an automix inside your set from `recipe.json`.

**Other AI agents** (Codex, Cursor, Aider…): start with [AGENTS.md](AGENTS.md): setup, the loop every job follows, the safety rules, the command map and how to extend the code. [docs/LESSONS.md](docs/LESSONS.md) lists the mistakes those rules come from.

## Only free, open-source or stock tools

HypnoMix never needs a paid plug-in. Its own processing is built in, and everything it does offline it can also build inside Live from the devices every Live Standard or Suite owner already has:

```bash
hypnomix chain master "Song bounce.wav" --target -14 --reference "reference.wav" --verify
```

```
| EQ Eight        | low cut 22 Hz; low shelf 90 Hz +0.8 dB; bell 550 Hz -1.8 dB; high shelf 9 kHz +1.8 dB |
| Glue Compressor | threshold -20.3 dB, 2:1, attack 30 ms, release 0.2 s                                  |
| Utility         | bass mono below 120 Hz                                                                 |
| Limiter         | gain +4.6 dB, ceiling -1.0 dB                                                          |
```

Plug-ins already on the Main track are never deleted: `--existing bypass` switches them off, `--existing keep` adds the chain after them. A mixer snapshot is saved first.

### Free plug-ins that work with HypnoMix

HypnoMix controls a plug-in through the parameters Live exposes for it (`hypnomix live params <track> <plug-in>`), so any VST3 or AU works the same way as a stock device. These free and open-source ones are part of the setup HypnoMix is developed with:

| plug-in | type | use it for |
|---|---|---|
| [TDR Nova](https://www.tokyodawn.net/tdr-nova/) | free | dynamic EQ: resonances and harshness that come and go. **Verified:** all 256 parameters reachable from HypnoMix |
| [TDR Kotelnikov](https://www.tokyodawn.net/tdr-kotelnikov/) | free | transparent mix-bus and mastering compression |
| [LoudMax](https://loudmax.blogspot.com/) | free | look-ahead mastering limiter |
| [Airwindows Consolidated](https://www.airwindows.com/consolidated/) | open source (MIT) | hundreds of small processors: saturation, console emulation, dithering |
| [CHOWTapeModel](https://chowdsp.com/products.html#tape) | open source | tape saturation and warmth |
| [Dragonfly Reverb](https://michaelwillis.github.io/dragonfly-reverb/) (Hall, Room, Plate, Early Reflections) | open source (GPL-3) | natural reverbs; the Plate matches automix's send |
| [Surge XT](https://surge-synthesizer.github.io/) (Effects) | open source (GPL-3) | multi-effects, plus a full synth |
| [SPAN](https://www.voxengo.com/product/span/) | free | spectrum analyser for checking HypnoMix's EQ moves by eye |
| [Youlean Loudness Meter 2](https://youlean.co/youlean-loudness-meter/) | free version | LUFS and true-peak metering in Live |
| [sfizz](https://sfz.tools/sfizz/) | open source | SFZ sampler for instrument parts |

Plug-ins with more parameters than Live shows by default need `hypnomix install --plugin-params` (or Live's Configure button) before HypnoMix can reach all of them.

## How it decides

Everything is measurement plus rules an engineer would use. There are no black-box models in the mixing chain, so every decision can be written down and argued with. Read [GUIDE.md](GUIDE.md) for the craft behind each tool and the workflows.

Its checks measure; they don't listen. The optional Listener (or `critique`) can add notes by ear from a cloud model, but those are an opinion, and the numbers stay measurements. Treat the automix as a strong first pass by an assistant, then make the taste calls yourself.

## Contributing

Bug reports, ideas and pull requests are welcome, and so is building with your own AI coding agent: the repo is set up for one (`AGENTS.md`). [CONTRIBUTING.md](CONTRIBUTING.md) has the bug report form, the feature idea form and the steps, from forking to testing on your own songs to opening a pull request. No GitHub account? Use the [feedback form](https://hypnomix.bradfieldenterprises.org/feedback/).

## Licence

MIT. Bundles AbletonOSC (MIT, © its contributors) with small patches marked `hypnomix patch`; see [THIRD_PARTY.md](THIRD_PARTY.md). Not affiliated with Ableton. The HypnoMix engine that DAW mode runs (bundled in the HypnoDAW installer, or added from Setup in HypnoMix, for Apple-silicon Macs with a beta for Intel Macs and Windows) is a separate program, a rebranded fork of Ardour, the free open-source DAW that HypnoDAW is built on, under the GNU General Public License (version 2 or later): HypnoMix contains none of its code and starts it as its own process. Its source is at https://github.com/drtranceypants/hypnomix-daw.

### Tempo Map & Live Follower (`hypnomix tempomap` / `hypnomix tempofollower`)
`hypnomix tempomap SOURCE [--guide TRACK] [--click CHECK.wav] [--unsure-click UNSURE.wav] [--follow|--conform] [--apply NEW]` maps human-played songs (tempo drift, ramps, meter changes, odd bars, free-time passages, or fixed-grid single tempo) into Live `.als`, HypnoDAW `.ardour`, or REAPER `.rpp`. Add `--live [--feel tight|relaxed]` (or use `hypnomix tempofollower`) to run the causal frame-by-frame follower; REAPER also ships `hypnomix_tempofollower.jsfx`.
