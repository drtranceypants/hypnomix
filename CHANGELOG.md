# Changelog

All notable changes to HypnoMix are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the version numbers follow [Semantic Versioning](https://semver.org/).

## [2.4.0] - 2027-01-01

### Added
- **PhaseIt v1.0 Tempo Map Integration & Producer Style-DNA Studio UI (`hypnomix/session/tempomap.py`, `hypnomix/app/daw_tempo_map.py`, `style_dna_panel.js`, `style_dna_panel.css`):**
  - Wires optional **PhaseIt v1.0** (`Alluja-LLC/PhaseIt`, Apache-2.0) directly into `detect_tempo_map(..., backend="auto"|"dsp"|"phaseit", phaseit_opt_in=False)`, CLI `hypnomix tempomap --backend {auto,dsp,phaseit}`, and `/api/daw/tempo-map/analyze` & `/first-file` with quarter-note BPM alignment across odd meters (`5/4`, `6/8`, `7/8`) and `GET /api/daw/tempo-map/phaseit/status`. Existing DSP path remains default with zero auto-downloads.
  - Adds the **Producer Style-DNA & PhaseIt** Studio drawer (`⌘⇧P` → *Producer Style-DNA & PhaseIt*) to scan folders of Ableton Live (`.als`), REAPER (`.rpp`), `.flp`, and `.hypnomix` projects, inspect summary metrics and `MUSIC.md` preview safely, save Taste Memory profiles into `HYPNOMIX_HOME/profiles/`, and view live PhaseIt v1.0 readiness.
- **Synth Patch JSON IPC Agent Control & Studio Drawer (`hypnomix/app/daw_synth_ipc.py`, `synth_patch_agent.js`, `synth_patch_agent.css`, `/api/daw/synth-patches*`):**
  - Structured versioned synth patch schema (`osc`, `filter`, `env`, `lfo`, `macros`) with strict clamping/validation, 6 built-in starter patches (`Warm Sub`, `Acid Squelch Line`, `Neuro Reese Wall`, `Wobble Bass`, `FM Glass Pluck`, `Glass Pad`), exact 1:1 parameter mapping onto `HypnoBass` (`hb_params_gen.h`), and confined atomic `PatchBankStore` (`HYPNOMIX_HOME/patches/`, `O_EXCL|O_NOFOLLOW`, Windows reserved-name & slug guards).
  - Adds the **Synth Patch Agent** Studio drawer (`⌘⇧P` → *Synth Patch Agent*) with instant A/B compare, live JSON delta tweaking, parameter diff chips, and bank save/delete.
- **Clean-Room Countermelody Generator, Installed-Plugin Auto-Pick & Scala `.scl` Microtuning (`hypnomix/create/countermelody.py`, `hypnomix/create/scala_tuning.py`, `hypnomix/app/daw_countermelody.py`, `/api/daw/countermelody/generate`, `/api/daw/scala/parse`):**
  - Deterministic voice-led companion MIDI generation across 4 roles (`countermelody`, `harmony_3rd`, `bass_counterpoint`, `arp_pad`) preferring contrary/oblique motion, avoiding parallel perfect 5ths/8ves, and capping input notes (`4,096`) and chords (`1,024`).
  - Installed-plugin instrument auto-picker (`pick_installed_instrument`) that filters out FX/utilities/drums and falls back honestly (`installed=False`) when no matching instrument is installed.
  - Clean-room ASCII-strict Scala `.scl` parser (`MAX_SCL_BYTES = 64 KB`, 1–128 monotonic steps, 5 offline presets: `12tet`, `just_5limit`, `pythagorean`, `bohlen_pierce`, `quarter_tone_24`) and MPE 14-bit pitch-bend / frequency mapper.
- **Live Audio Restoration Engine Clip Swap (`hypnomix/app/daw_restoration.py`, `audio_restoration.js`, `POST /api/daw/restoration/swap-live`):**
  - Imports the applied restored take onto the clip's track via real shipped engine tools (`region_get_info`, `region_get_warp`, `session_import_audio`, `region_resize_samples`, `region_move_to_sample`, `region_set_gain_db`, `region_set_fades`, `region_mute`), matching position, trim, gain, and fades while keeping the original region non-destructively muted.
  - Honestly falls back to a local take when no engine is connected or when the clip is muted, warped, has clip FX, or has an active gain line; rolls back on partial failure; reconciles early Undo races and chains consecutive Applies cleanly against the active region ID.

### Hardened
- Enforced unconditional `X-Hypnomix` page-token authorization on `GET /api/daw/phaseit/status` and `GET /api/daw/synth-patches*`, `405 Method Not Allowed` on wrong HTTP methods across all new routes, `\A...\Z` fullmatch slug anchoring (blocking trailing-newline bypasses), `OverflowError` guards on huge JSON integers (`10**400`), case-insensitive `preview` path refusal, and `soundfile.info` audio-header verification before live swap.

### Tested / Not yet tried
- Verified on Apple Silicon (`MacBook-Pro.local`) with full unit, CSS/JS hygiene, engine-tool contract, portability, and repo-rules test suites; independent adversarial security/math audit (all 5 HIGH + 5 MEDIUM + key LOW findings closed with regression tests); and live real Google Chrome QA (`1440×900` & `1280×800`, 0 errors, 0 horizontal overflow, all new routes, drawers, Command Palette entries, and Wiki updated).
- Not yet tried by hand: executing a live trimmed-clip Apply → Undo → Redo swap inside a running native audio engine session, or downloading/running the real 78.5 MB `phaseit.onnx` weights with `onnxruntime` installed.

## [2.3.4] - 2027-01-01

### Added
- **PhaseIt v1.0 optional neural beat-grid & odd-meter backend (`Alluja-LLC/PhaseIt`, Apache-2.0, optional extra `phaseit`):**
  - Installable from **Setup → Extras** (`hypnomix[phaseit]`, zero auto-downloads on import or startup; explicit `download_phaseit_model()` pinned to `v1.0.0` with exact size `82,314,602` bytes, SHA-256 verification, `O_EXCL|O_NOFOLLOW` temp file creation, and atomic replace).
  - Exact 2-channel 50 FPS Slaney log-mel preprocessing (`SAMPLE_RATE = 22050`, `HOP_LENGTH = 441`, `N_FFT_HARM = 2048`, `N_FFT_PERC = 256`, active-region `-14 dB` RMS normalization, `log1p(1000 * mel)`), real `onnxruntime.InferenceSession` inference in `hypnomix/session/phaseit_grid.py` (`analyze_audio`), `log(beats/sec)` tempo decoding, `to_tempo_map()` adapter, and read-only `GET /api/daw/phaseit/status`.
- **Producer Style-DNA Analyzer & `MUSIC.md` profile export (`hypnomix/session/style_dna.py`, `hypnomix/app/daw_style_dna.py`, `/api/daw/style-dna/*`):**
  - Scans folders of Ableton Live (`.als`), REAPER (`.rpp`), binary `.flp` projects, and HypnoMix (`.hypnomix`/`.json`) files using pure Python stdlib (`struct` binary `.flp` parser, UTF-8/UTF-16 `<!DOCTYPE`/`<!ENTITY` XML refusal, 25 MB gzip-bomb cap, `os.lstat` symlink/reparse skip).
  - Renders structured **`MUSIC.md`** producer style profiles (DAW mix, tempo sweet spot & histogram, meters, keys, track density, signature plugins, recurring sections) and saves strictly inside `HYPNOMIX_HOME/profiles/<slug>_MUSIC.md` with atomic `O_EXCL|O_NOFOLLOW` writes and path-traversal refusal.
- **Ye Chopper `v1.0.0` (MIT, Vibe Audio) in the Free Plugin Store (`120 → 121` items):**
  - 16-slice varispeed sampler and 4-bar (64-step) chop sequencer (`VST3` + `AU`, macOS Apple Silicon `arm64`-only, pinned to `v1.0.0` with exact SHA-256 and `11,054,561`-byte check), mirrored across `hypnomix/store/catalogue.json`, `foss_catalog.js`, `daw_plugins.py`, `18-store.html`, and `README.md`.
- **Score-First ABC → MIDI Sketch, Command Palette Clip Actions & ACE Music V1 Flash `v0.4.4` cover options (`hypnomix/create/abc_midi.py`, `hypnomix/app/daw_generate.py`, `command_palette.js`, `POST /api/daw/generate/abc-midi`):**
  - Deterministic fractional-time ABC notation parser (`hypnomix/create/abc_midi.py`) with key signatures, accidentals, chords, ties, tuplets, broken-rhythm guards, and input/output DoS caps, exposed via `daw_generate.abc_to_midi_sketch` and `POST /api/daw/generate/abc-midi`.
  - Adds **Replace Part… (AI Arranger: Redo a Section)** (`act:clipReplacePart`) and unified `clip actions` discovery keywords across Command Palette (`⇧⌘P`) without duplicate entries.
  - Adds `ace_flash_v044_cover_options()` and `vram_fallback_tier()` supporting Cover BPM control (explicit or extracted from prompt), 20-second vocal/style reference windows, 1-switch Instrumental covers, and honest GPU VRAM fallback guidance.

### Tested / Not yet tried
- Verified on Apple Silicon (`MacBook-Pro.local`) with **397 combined unit & hygiene tests** passing across all 4 new suites, `test_repo_rules`, `test_engine_tool_calls`, `test_fix_portability`, and `test_test_hygiene`; independent `Claude Opus 5.5 High` adversarial security/DSP audit (all 2 HIGH + 6 MEDIUM + key LOW findings closed with regression tests); and live real Google Chrome QA (`1440×900` & `1280×800`, 0 errors, 0 horizontal overflow, all new routes + Store + Setup → Extras + Wiki + DAW Command Palette verified).
- Not yet tried by hand: downloading and running the real 78.5 MB `phaseit.onnx` weights with `onnxruntime` installed, or loading the `Ye Chopper` AU/VST3 bundle inside a live audio engine session.

## [2.3.3] - 2026-12-31

### Added
- **Meta Stem Fission optional backend & Vocal De-Reverb (`facebookresearch/stem-fission`, MIT code & MIT weights, optional extra `stem-fission`, Python 3.11+):** installable from **Setup → Extras** (`hypnomix[stem-fission]`, zero auto-downloads on startup). Adds three new separation modes across `hypnomix/ears/separate.py`, `hypnomix/app/daw_stems.py`, and HypnoDAW's Stem Separation & Batch Splitter drawers:
  - `fission_fast` (`v1-Small`, ~1.8 GB, 4 GB VRAM, ~40× faster 4-stem separation)
  - `fission_studio` (`v1-Large`, ~4.1 GB, 7 GB VRAM, studio-grade 4-stem separation with single-stem `vocals` subset optimization)
  - `fission_dereverb` (`dereverb-v1-Large`, ~3.6 GB, dedicated neural Vocal De-Reverb splitting dry vocals and room tail)
  - All Stem Fission outputs carry `.separated_stem.json` markers so the human-first slice-to-sampler guard applies seamlessly.
- **12 curated SuperDuper DSP `v0.23.0` (MIT) MCP-controllable plugins in the Free Plugin Store (`hypnomix/store/catalogue.json`, `foss_catalog.js`, `daw_plugins.py`):** expands the Store from 108 → **120** items (100 open source, 96 direct-installable on Apple Silicon Macs, tagged `mcp`): `SuperDuper Limiter`, `LinEQ`, `Multiband`, `Spectrum`, `Saturator`, `Vocal`, `Tune`, `Supermass`, `Double`, `Vocoder`, `MidSide`, and `Morph`.
- **Bar-Marked Scoped AI Edits (`hypnomix/app/daw_scoped_edits.py`, `ask_ai_selection.js`, `ask_ai_selection.css`, `/api/daw/scoped-edit/*`):** clean-room human-first scoped edit workflow inside **Ask AI About Selection** with:
  - Explicit **Scope Pills** (`Moment (marked bars)` · `Track (whole track)` · `Whole Song` explicit opt-in) embedded as a structured contract in prompts sent to the Assistant.
  - **`Try 3 Variations`** toggle, docked single-row **Mark Review Bar** (`B` Before/After A/B toggle, `X` Take Back with manual-edit guard, `1`/`2`/`3` variant chips, persistent **Check Now** button), and automatic multi-card **Dry-Lane Reach Check** verifying zero unauthorized changes outside the marked bars or tracks.
  - Reversible `HX.commit` (`scopedSnapshot`) undo integration that preserves live clip waveform `peaks` in-place and strips display caches before HTTP transport (`~51 KB` payloads).
- **Clean-room DSP Measurement Bench (`tools/dsp_bench.py`) & Unified Audio Restoration Drawer (`hypnomix/app/daw_restoration.py`, `audio_restoration.js`, `audio_restoration.css`, `/api/daw/restoration/*`):**
  - `tools/dsp_bench.py` provides 8 deterministic audio measurement families (impulse/FR, phase/group delay, THD/aliasing, SMPTE IMD, dynamic transfer curve, attack/release ballistics, noise floor/DC/denormal safety, stereo correlation) with JSON/CSV export and `--compare-wavs dry.wav wet.wav`.
  - **Audio Restoration** drawer (`⌘⇧P` → *Audio Restoration*) unifies non-destructive Clip Fix, De-Click, De-Hiss, De-Plosive, and Vocal De-Reverb (using Stem Fission `dereverb-v1-Large` when installed, or a click-free reflect-padded tail trim otherwise) onto new takes under `restored/` without touching original files.

### Hardened
- **Path, symlink, and decode safety:** added component-level `lstat` / `O_NOFOLLOW` / `os.path.lexists` symlink & reparse defenses across `daw_scoped_edits.py`, `daw_restoration.py`, and `separate.py`, pre-read `soundfile.info` decoded-sample caps in `daw_restoration.py` to block compressed FLAC memory bombs, bounded LRU(64) scoped-edit store caching, `--` argument separation before source paths in `separate.py`, and `HYPNOMIX_STEM_FISSION_MODELS_DIR` documentation in `docs/APP.md`.

### Tested / Not yet tried
- Verified on Apple Silicon (`MacBook-Pro.local`) with **339/339** combined unit & hygiene tests passing (`tests.test_stem_fission`, `test_extras`, `test_superduper_store`, `test_daw_foss_catalog`, `test_store`, `test_daw_plugins`, `test_v170_catalog_tune_chords`, `test_scoped_ai_edits`, `test_dsp_bench_and_restoration`, `test_page_clip_commands`, `test_macos12_compat`, `test_test_hygiene`, `test_repo_rules`), two independent `Claude Opus 5.5 High` adversarial security/math audits, and live real Google Chrome QA (`1440×900` & `1280×800`, 0 errors, 0 px overflow/overlap).
- Not yet tried by hand: running a full real GPU download/inference of Meta Stem Fission weights (`v1-Small`/`v1-Large`/`dereverb-v1-Large`), installing SuperDuper DSP CLAP bundles on a clean Mac, or swapping restored WAV audio directly into a running engine session (engine `region_replace_source` tool is scoped for a follow-up; Audio Restoration currently writes the non-destructive take and updates the page/undo ledger cleanly).

## [2.3.2] - 2026-12-29

### Added
- **Multi-instrument + drum Audio-to-MIDI via Dettato (Apache-2.0, optional extra `dettato`, Python 3.10+):** installable
  from **Setup → Extras** (`hypnomix[dettato]`). Transcribes polyphonic instruments and drums together in a single neural
  inference pass (`mode="multitrack"`), with **Split by Instrument (Dettato)** in HypnoDAW's clip menu and Clip Inspector
  creating per-instrument MIDI tracks (including channel-10 `is_drum_mode` drums) in one reversible Undo step, plus
  instrument breakdown toasts and automatic fallback when Dettato is not installed.
- **Auto-detected LiveOSCQuery transport (MIT, port 7120):** `hypnomix/live/oscquery.py` adds a zero-dependency
  targeted-subtree client for Ableton Live 12.1+'s LiveOSCQuery with root `/` fetch protection (`RootTreeGuardError`),
  a 2 MiB streaming response cap (`ResponseTooLargeError`), loopback/DNS/redirect guards, automatic detection alongside
  AbletonOSC in `connect_live()` and `hypnomix live status`, plus visibility in `hypnomix doctor` and the app's Live tab.
- **Masking & phase sum-deficit upgrades (`buried-*` and `phase-sum-*`):** `hypnomix masking` and `hypnomix scan` now
  exclude return/reverb/delay/aux stems from clash false positives, detect leads buried under louder parts (`buried-*`),
  and flag correlated stereo sum-deficit phase cancellations (`phase-sum-*`), with DAW-specific steps in `handoff`
  (Ableton Live, REAPER, HypnoDAW) and dedicated **Buried part** / **Phase sum deficit** badges in both standalone
  `REVIEW.html` and the in-app Review view.
- **`hypnomix colour --family double` for REAPER (`.rpp`) & HypnoDAW (`.ardour`):** writes a switched-off MIDI doubling
  track directly into REAPER projects (`<SOURCE MIDI>`) and HypnoDAW sessions (`interchange/<session>/midifiles/*.mid`)
  in a new snapshot beside your project (never in place).
- **`hypnomix land --to ardour|hypnodaw`:** Workshop parts can now land directly into a new HypnoDAW (`.ardour`) snapshot
  with MIDI and audio placed under `interchange/<session>/` (structure-checked and read back via `project.load`).

### Performance
- **7.4× faster `session/render` import (`669 ms → 90 ms`):** lazy-loaded `scipy.signal` on first resample instead of
  module import.
- **3× fewer STFT/FFT passes in `masking` / `scan`:** shared `compute_band_frames()` across collision, buried-part, and
  phase-sum analysis.
- **Up to 12 s faster HypnoJam status polling on Windows/Linux:** cached GPU probe subprocess results (`nvidia-smi` /
  `vulkaninfo`) for 60 s.
- **Single-pass Dettato multi-track transcription:** halves inference time on mixed melodic + drum clips by returning both
  in one model pass instead of two.

### Fixed & Hardened
- **NumPy 2.6 / Numba compatibility (`pyproject.toml`):** capped `numpy>=1.23,<2.6` until Numba supports NumPy 2.6
  (NumPy 2.6.0 removed `np.row_stack`, causing resolvers to backtrack to `numba 0.63.0b1` and break `librosa`), and
  pinned Playwright CI jobs to Python 3.12.
- **macOS WKWebView 100% zoom horizontal overflow (`1615 > 1444`):** `app.js` now runs `syncTransportOverflow(true)`
  synchronously on `scale`, `theme`, and `emulator` changes so `#transport` buttons never overhang after `70% → 100%`
  zoom transitions.
- **Security & confinement hardening:**
  - Confined `/api/daw/audio-to-midi` and `/api/daw/slice-pad-instrument` to the open session and non-symlinked managed
    directories with file-size (256 MB) and frame-count caps (including 24-bit WAV pre-decode header checks).
  - Confined `/api/daw/amp-modeler/tone-match` `audio_path` to the open song folder and validated sample rates before
    reading audio.
  - Hardened `colour_ardour` and `land` `.ardour` media paths with component-level `lstat` symlink/reparse checks so an
    adversarial `<Session name>` or symlinked `interchange/` cannot write outside the session folder.
  - Made `access.py` `issue_unlock_code` atomic under `_LOCK` (preventing concurrent-load eviction), allowed the owner's
    full token to bypass the 5-guess unlock rate limit over HTTP, limited Studio Link to 8 concurrent connections per
    remote device (with counter/semaphore release on thread-start failure), scoped Remix Desk `Idempotency-Key` storage
    per device (caching 2xx only, capped at 2000 files), and fixed a background-thread `StopIteration` in `remix_desk.py`.
- **Stem batch & HypnoJam reliability:** fixed corrupted batch JSON recovery, `~nosuchuser` 400 handling, pre-read 200-clip
  folder cap, paused-batch lock release, stuck resume state, NUL-byte prompt rejection, partial WAV cleanup on render
  failure/timeout, and absolute-path CLI invocation in `daw_hypnojam.py`.
- **Accurate HypnoJam copy:** updated `native/plugins.json`, store catalogue, `README.md`, `daw_hypnojam.py`, and Wiki
  pages (`18-setup.html`, `26-features.html`, `20-install.html`, `18-daw.html`) to reflect the shipped 1.9 GB optional
  `Setup → Extras` download instead of the older "25 GB / not released yet" text.
- **Eliminated all Python 3.12+ `SyntaxWarning` escape sequences** across `hypnomix/`, `tests/`, and `tools/`.

### Tested / Not yet tried
- Verified on Apple Silicon (`MacBook-Pro.local`) with real Dettato MPS transcription (`12.56 s` warm on a 20 s song,
  splitting guitar + drums), native `WKWebView` & real Google Chrome (`1440×900` & `1280×800`, 0 px overflow, 0 errors),
  independent cross-model security/code audits (`Grok 4.7 High` GO + `Gemini Neon High` Chrome QA), and full macOS +
  Windows CI.
- Not yet tried by hand: opening the newly generated REAPER/HypnoDAW `colour --family double` and `land --to ardour`
  snapshots in live REAPER/HypnoDAW, or driving a live Ableton Live 12.1+ session over LiveOSCQuery.

## [2.3.1] - 2026-12-27

### Added
- **HypnoJam engine via `mrt.cpp` v0.5.0 (MIT) + Magenta RealTime 3 (CC-BY-4.0 weights):** HypnoJam now has a working
  optional 1.9 GB download in **Setup → Extras** (**HypnoJam AI Bandmate**) for Apple Silicon Macs (Metal), Windows PCs
  with an NVIDIA CUDA or Vulkan GPU, and Linux PCs with a Vulkan GPU. Every archive and quantized GGUF model is verified
  against pinned SHA-256 checksums before unpacking, including Metal `.metallib` shaders and `mrt-generate` / `darius-server`.
- **Offline bar-aligned MRT3 accompaniment (`POST /api/daw/hypnojam/render` + HypnoJam drawer):** render drums, bass,
  keys/pads, rhythm section, or full-band accompaniment that follows your human-played audio clip or guide WAV onto a new
  non-destructive stereo 48 kHz WAV in `hypnojam-renders/`, with optional `--prime-bars` and `--prime-bpm`. Benchmarked on
  an Apple M1 Max (Metal): 10 s offline render runs faster than real time (`0.71×` audio length, `~2.1 GB` RAM); live 40 ms
  streaming sits near the 40 ms budget on M1 Max (`39.2 ms` median / `42.2 ms` p95) and is best suited to Pro/Max Macs or
  desktop CUDA/Vulkan GPUs.
- **MRT2 MIDI-to-Audio (`POST /api/daw/hypnojam/generate` + HypnoJam drawer):** render audio directly from MIDI notes (or
  continue from a clip) when an optional Magenta RealTime 2 GGUF checkpoint is placed in `models/mrt3/`.
- **Silent Guide Track routing:** tick **Silent Guide Track** (or choose **New "HypnoJam Guide" Track (Silent)**) in the
  HypnoJam drawer to feed a muted chord, bass, or click guide track pre-fader (`postFader=false`) into `HypnoJam AI` while
  keeping the guide silent at the Master bus so only HypnoJam is heard in your mix.
- **Native `hypnomix-mrt3d-ggml` Metal/CUDA/Vulkan daemon builds:** defaults to `--backend metal` on Apple Silicon and
  builds/probes `libmrt-runtime` C ABI v1 on macOS arm64, Windows x64, and Linux x64 in CI.

### Fixed
- **Windows Vulkan detection (`has_vulkan_gpu`):** checks for an actual hardware discrete or integrated Vulkan GPU instead
  of treating Windows' `vulkan-1.dll` loader alone as a supported GPU.
- **Windows file-handle leak in `daw_clip_line.py`:** wraps `ET.iterparse()` in `with open(session_file, "rb")` so reading
  a track's effect chain never leaves the session file open on Windows.
- **Self-hosted runner collab browser test:** routes Playwright's local guest page to `AppServer`'s `127.0.0.1` address
  rather than the host LAN IP.

### Tested / Not yet tried
- Verified end-to-end on Apple Silicon (M1 Max Metal): real `Setup → Extras` download, SHA-256 verification, offline MRT3
  render, and `hypnomix-mrt3d-ggml --probe`, plus 48/48 macOS & Windows CI tests and macOS/Windows/Linux C ABI probes.
- Not yet tried by hand on a real Windows CUDA/Vulkan GPU or with an MRT2 checkpoint on disk.

## [2.3.0] - 2026-12-25

### Added
- **The Human-First AI Studio:** you play and decide, and the AI backs you up. New parts, split stems and bandmates' takes
  arrive on new tracks or as new files, so your recordings are never written over. **Human Feel Profile** (Tools menu) sets
  how closely new parts follow your timing, and buttons such as Too Busy, Too Robotic and Keep My Timing shape the next ones.
- **New parts for just the bars you select:** ask for drums, bass, guitar, keys and more, up to three takes, each on its
  own new track. They follow the chords of those bars and the timing of your drums, at about the level of your own parts.
- **Remix a clip on your own computer:** the AI Arranger has a new free engine that needs no Python setup. **Remix** plays a
  clip, or a mix of tracks, again in another style and puts it on a new track. Choose Close, Free or Freest; Close keeps
  your notes and your beat. Remix mode has a button for it. The download is 2.6 or 3.7 GB, can be stopped and continued,
  and works without the internet afterwards. It needs 8 GB of memory. It does not add new instrument parts or redo a
  section yet. The Python engine still does both, for people who have it, and it no longer hands over a part that is mostly
  another instrument.
- **Deep Stem Splits:** split drums into kick, snare, toms, hi-hat, crash and ride, split a vocal into lead and backing,
  or take the room sound off a vocal. Your original stays in the song, muted, and one Undo puts everything back. The
  splitting models are an optional extra (Setup → Extras).
- **Split the stems of many clips at once:** select several audio clips, right-click and choose **Split Stems for N Clips**,
  or give it files or a whole folder. They are split one after another in the background while you work, with Pause, Cancel
  (what is finished stays) and Try again for one that failed. The stems of each clip come in their own folded group at the
  clip's place, the clips stay in the song, muted, and one Undo takes the whole batch back. It tells you the disk space it
  needs before it starts. If you close the app in the middle, it offers to go on next time you open the song.
- **Time Travel:** save a milestone before you try something bold, then restore it or turn it into a second version of the
  song. Restoring always saves a backup of your current mix first. If the song isn't saved yet, Time Travel asks you to
  save it first, and shows a Practice Preview timeline where you can try branching and restoring without touching any
  files.
- **Amp & Tone Studio:** find a guitar or bass sound with ready-made rigs and seven familiar knobs, load a `.nam` amp
  capture or your own cabinet file (IR), and let Tone Match suggest a start from a clip you love. A badge says whether you
  hear the capture itself or a close stand-in. Audition Tone previews either your selected audio clip or the built-in test
  riff without changing your song, and **Print to New Track** renders the tone non-destructively onto a new track while
  muting the dry track (reversible with one Undo).
- **Auto-Mix & Master Genres:** 20 gentle starting points, from Indie Folk to Orchestral Score, that add tone shaping and
  gentle compression to the Master. **Preserve Human Dynamics** starts at 80%, and a picture shows what the preset would do
  before you click Add to Master.
- **Voice Convert (early feature):** hear your vocal in another voice, on your own computer, with your timing, vibrato and
  breaths leading. It always makes a new file, and connects to an optional free local voice engine you install yourself via
  the terminal.
- **Wavetables for Surge XT:** the Custom Instrument builder and the Assistant write a wavetable script in one of eight
  styles into Surge XT's own wavetable folder, when you click Save. It needs the free Surge XT 1.4.0 or newer.
- **Bounce Track in Place** puts the sound of a track on a new track beside it. The original is kept, muted, and one Undo has it
  back.
- **Next-step suggestions in the Assistant:** up to three buttons picked from what is in your song, such as "Add bass to
  my groove" or "Save Time Travel milestone". Each opens a tool; none changes a take by itself.
- **Share & Mobile Collab:** make a link and QR code, and bandmates on the same Wi-Fi hear the song in the browser on an
  iPhone or Android phone, while HypnoDAW is open. HypnoDAW prepares one part per track, so they can mute parts to
  practise, and they can pin notes to a moment. No app store, no account. Recording on the phone needs a Remote Bandmates
  link instead: that one goes through a collab site that somebody runs, and you need its address and host key. Recorded
  takes land on their own new tracks. The effects on your Master are not in the parts.
- **Disk care finds identical audio in your projects** and lets the copies share the same disk space, where your disk can.
  Every file keeps its name, dates and tags, and sounds the same.
- **Studio Link (off by default):** let the HypnoMix app on your phone or tablet play, stop and mix the session that is
  open on this computer. Turn it on in Preferences → Studio Link (or for one run with `hypnomix app --studio-link`), show a
  pairing code there and type it in the app. The app itself still listens on this computer only: Studio Link is a second,
  separate server with six routes of its own, on your private network addresses only, and every device needs its own token.
- **Remix Desk (off by default):** with Studio Link on, a paired phone can play the remixes in your renders folder, leave notes
  at a second, stars and recordings, and order a fix or a new remix. A second switch lets an order start an AI agent (T3 Code)
  in a project folder you choose on this computer. The agent reports with the new `hypnomix remix-desk` command, and its
  version waits for your approval. No sound file is changed or deleted. See docs/APP.md.
- **Chat and listen side by side:** HypnoMix without HypnoDAW opens on the new Workspace: a chat with your AI beside your songs,
  with one player for the whole app. Answers appear while they are written, with the thinking and each step to open. You can
  write the next message meanwhile. Beginner shows a little, Advanced shows more, and a reload loses nothing.
- **The Listening Zone:** play your songs, and what you mixed, mastered or exported. Switch versions at the same second, give
  stars, and write or speak a note at a moment. Ask the chat about what you are hearing: the AI is told which file and which
  second to measure. **Send to fix** orders a better version. If you allow it, that starts an AI agent (T3 Code), and the new
  version waits for your approval. The versions of a song play equally loud, so the louder one does not seem better: **Same
  loudness** shows by how much a version is turned, and switches it off. A file the browser does not know gets a copy it can
  play. No sound file is changed.
- **HypnoDAW tells you when an AI agent has finished a version.** A small card says so, and **Listen and decide** opens the
  Listening Zone in a window: Approve, **Not this one**, or send it back with a note. It is also under Tools → Listening Zone.
- **A first start that talks to you:** a short guide in the chat finds the AI programs on your computer, connects one or takes a
  key, asks for your music program and adds a first song. It needs no AI itself, and every step can be skipped. HypnoDAW keeps
  its own setup.
- **Human-first starting taste:** before the app knows your preferences, every feature starts from six plain defaults — your
  song's own parts stay and are heard, separated stems are for measuring only (never sound in the result unless you ask),
  natural and organic sounds with few effects, your players' timing as the grid (nothing you played is quantized), added parts
  level with or up to 3 dB under yours (clear of the lead voice, per section without pumping), and nothing changed for good.
  Your own lessons and choices always win, and any line can be switched off under **Memory & Tastes → What the app starts with**.
- **Remix Mode starts human-first:** keeps all tracks and song structure by default, adds light layers around your playing
  (following a drummer who drifts), puts no second bass and no separated stems in the remix unless asked, measures added parts
  beside yours with `hypnomix levels`, and states what it will do in three plain lines. Moving a fader afterwards keeps it
  yours and teaches Taste Memory. Bold choices (replace, flip, rearrange, club) stay one click away; existing users keep their
  chosen settings and see one line about the new start once.
- **"What can it do?":** a new page in the Help menu and in setup shows what you can do here, from recording and remixing to
  mixing, mastering and sharing. Every entry has a button that opens the tool. Setup's welcome and first messages now tell
  the whole story too, not only how to find problems in a mix.
- **Guided first sessions:** on your first three remixes, mixes, masters, fixes or new parts, the Assistant, Remix Mode,
  `hypnomix guide` (`next`, `answer`) and `hypnomix mcp` (`guide_next`, `guide_answer`) ask one short question at a time with
  2 or 3 clickable options, a recommended start, and a one-line explanation of what each does to the sound — then taper off.
  **You decide** starts with the default and stores no signal; **Stop asking me** (or **Guide me** in Memory & Tastes) turns
  guidance off everywhere at once. New commands: `hypnomix guide` and `hypnomix levels`.
- **Taste Memory:** the app remembers what you say and do about the sound, on your computer: stars on remixes and on the
  Assistant's changes, undos, what you approve or skip in Review, and what you say in the chat. The same thing twice, on
  separate occasions, becomes a lesson, such as "less bass". The next remix, timing or tuning fix then starts there and says why,
  with **Undo this lesson** beside it. A lesson never changes your song, and never answers a question of taste for you.
- **Memory & Tastes shows all of it:** every lesson with how often you said it, what you said and did, **What the app starts
  with**, and four switches. You can edit or forget each entry, or export everything as one file. An undone lesson stays undone
  until you say it twice again.
- **A note in the chat when your notes go along:** with a cloud AI, your notes and lessons are part of what is sent. That is
  on by default, the Assistant says so once per conversation, and one switch turns it off.
- **Connect my agent (Setup):** what to paste so that Claude Code, Codex, Gemini CLI, Antigravity or Cursor knows your taste
  and can read your scan reports. It works over MCP without opening a port and can't change a song. What an agent suggests
  waits for your OK, and never counts as your word. New commands: `hypnomix memory` and `hypnomix mcp`.
- **The AI agent folder comes with the app:** instructions, skills and the MCP file for your AI program are in
  `AI agent` inside your songs folder after the first start, and are brought up to date with the app. A file you changed is kept.
- **More dubstep:** nine new Dubstep Mode styles and seven new bass effects in DJ Mode, where growl, drive and pump move
  together, and twenty-three new HypnoBass sounds in two packs ("Coupled-Mod Dubstep Lab" and "Sunburst FM Dubstep Lab"), with eight
  automation clips and four DJ chains. HypnoBass now has 200 sounds.
- **Find rings in HypnoChannel and HypnoVocal:** a room, a drum or a microphone can ring at one pitch while the music moves on.
  Play the song and press Find rings. After three seconds the plug-in marks up to eight of these tones and cuts them gently.
  One knob, Amount, sets how much. You can listen to one tone alone at a safe level, click it to switch its cut off, or clear
  all, and Undo takes a search back. It would rather miss a ring than cut a note, so it finds most in drums, voices and room
  recordings, and less under dense chords. Songs you already made sound as they did, and it adds no delay. The plug-ins' own
  window is on Mac only: on Windows, Find Rings, Ring Amount and Listen to Ring are in the list of controls your DAW shows.
- **Type a value in the plug-in windows:** in HypnoBass, The Hypnotizer, HypnoMaster, HypnoChannel, HypnoVocal and
  HypnoBalance, click the number under a knob, type, and press Enter. A double click on the knob still brings back its normal
  setting, and the names of sounds and presets have more room.
- **The app offers the new HypnoBass, HypnoMaster, HypnoChannel, HypnoVocal, HypnoBalance, HypnoHarmony, HypnoShimmer,
  HypnoSampler and The Hypnotizer** as an update when you already have the older ones.
- **One Assistant chat in every view:** the same conversation follows you from Arrange to Review. Answers appear while they
  are written, long jobs show their progress and can be paused or cancelled, and you can queue, edit or resend a message.
  Dock the chat left, right or at the bottom, or let it float; HypnoDAW remembers the place for each view. Suggestions
  change with the view and with what you have selected.
- **Guided Review with Quick Listen:** Review opens as one guided chat. **Quick Listen** scans the song if it has no scan yet,
  ranks what was found, measures your bounce (loudness and true peak), and runs a deeper scan in the background from a
  snapshot, so you can keep working. The scan reads your project and recordings and never writes to them, and it waits while
  you record. The fixes come one by one, the ones HypnoDAW can make for you first: **Approve · Skip · Change it · Undo**.
  Nothing changes until you press **Put it in the song**, and **Take it out** brings the old sound back. A repaired recording
  goes into a new version beside your song; for most of them you can hear before and after at the same loudness first. A cloud AI listens only after you agree to a card that says what is sent, to whom and what it costs; what
  it hears and no measurement confirms is marked *"heard, not measured"*. The earlier layout is one click away (**Advanced
  layout**), and people who already used Review keep it. In a terminal: `hypnomix review`.
- **Talk to the Assistant:** the mic button, or hold `⌥⇧V` (`Alt+Shift+V`), works wherever the chat is. Your words appear as you
  speak, and you choose whether they are sent at once or after you read them. For before and after clips you can say "play A",
  "play B", "next", "skip", "louder", "softer" or "stop"; saying "approve" only highlights the button. The mic is off while a
  track records, and playback gets quieter while you talk.
- **Drop audio into the chat:** single files, several files, a folder, a video (its sound), or a Live, REAPER or HypnoDAW set.
  Your originals stay where they are; the chat works with a copy. Each file shows its waveform, loudness and key, with
  buttons to use it as a reference, bring it in at the playhead, make it an instrument, scan it or remix it.
- **Make an instrument from slices:** pick a recorded clip or a whole track, type `/slice` or click the suggestion, and cut it at
  its transients, notes or beats. Listen to every slice, ask for more or fewer cuts, and play them from the keyboard
  with **HypnoSampler** (up to 64 slices, saved with the song).
- **A tempo map for songs played by people (`hypnomix tempomap`):** it follows drift, speeding up, slowing down and changes of
  meter in a mix, a single take, or a Live, HypnoDAW or REAPER project, says how sure it is of every bar, and marks passages
  without a beat instead of inventing one. It writes the map into REAPER, Live and HypnoDAW projects. `--guide TRACK` chooses the
  track to follow, and `--unsure-click` makes a click for only the spots worth checking by ear.
- **Ten dubstep styles in Remix Mode and the Assistant:** five that add only a bass and keep every part of your song (the default),
  and five with a whole new drop, played by HypnoBass and HypnoDAW's built-in drums.
- **Three more free plug-ins in the Store:** Neural Amp Modeler (NAM), OpenHorn (wind and brass) and Vorago (drones). The
  Store in HypnoDAW now shows how far an install is, asks when it needs your answer, and says when something went wrong.
- **Clip commands in the Command Palette (`⇧⌘P`):** select an audio clip and type "separate", "melody", "slice" or "remix" to
  split it into stems, turn it into notes, cut it into slices or remix it. **HypnoJam** opens from there too.

### Changed
- **Setup, the first Wiki page, the guides and the course tell what the app really does:** record, write parts, remix, sample,
  jam, mix, master, learn and share. **What HypnoDAW can do** (or HypnoMix) shows it on one page with a button to each part, and
  eight new short lessons cover the big new features.
- The Store shows your own stars and our picks. The earlier rating and popularity numbers were our own estimates, not votes, so they are gone.
- **Reading an open Ableton Live set is much faster.** `hypnomix live snapshot`, `restore`, `tracks` and `params` ask for
  all the values together and not one at a time. With 30 tracks and two returns a snapshot takes about half a second where
  it took about 16 (measured against a stand-in for Live). There is nothing to install.
- **One name for the DAW: HypnoDAW.** The window title, menus, help and setup used to mix it with "HypnoMix Studio". It is
  the same program, and your songs and settings stay where they are. HypnoMix is still the name of the plug-ins and the
  companion for the DAW you already use.
- **Remixes listen to your song.** Remix Desk and the Gen AI panel follow the song's own chords, tempo and bars, also in a
  song people played, and cut the chops from your own tracks. When there is nothing to listen to, they say so.
- **The chops are an instrument:** a sampler track with up to 64 pads and notes you can edit, ready for a pad controller,
  instead of a finished audio clip.
- **Every style has a drum kit that fits it:** played kits for rock, pop, hip-hop, jazz and indie, machine kits for club styles, the
  same kit as audio and as notes. Before, every style shared one.
- **New parts sit level with yours or a little under.** Each one is measured beside your tracks before you hear it. Parts that
  would double one of yours come in muted, and your drums are lowered by 3 dB at most and never filtered.
- **"Transform My Tracks" really changes the sound:** 19 styles set the app's own effects for drums, bass, keys, guitars,
  strings and voices, and every track stays as loud as it was.
- **One Undo takes back a whole remix**, or everything the Gen AI panel added, and older edits can still be undone after it. A
  remix that fails leaves nothing behind.
- **The Gen AI panel starts gently:** it adds to your song and leaves your beat and bass alone unless you ask.
- **Pads and presets are named after what they do.** Songs saved with the old names still open.
- **Duplicate Track makes a true copy:** clips, effects with their settings, sends, volume and pan, and the pads of HypnoMix
  Sampler, with one Undo. It tells you what could not come along.
- **Split stems sound like the clip did.** They keep its gain, fades and warp, and their group has the track's effects, sends,
  fader and pan. Only the clip you split is muted. Amp prints and new voices keep the track's sound in the same way.
- **The automation under a clip goes with it** when you move or duplicate it, and one Undo takes both back. Switch on Lock
  Envelopes to leave it where it is.
- **The colours of clips are kept with the song,** so they are there on another computer.
- **With no AI connected, the Assistant says so** and offers to connect one. It understands short wishes such as "the drums are
  too loud" by itself, and offers **Make a beat** in an empty song.
- **Without an AI, a wish is still answered with the tool that needs none.** "Add drums", "make a remix" or "make it sound better"
  opens the right place, with a button for each step. Questions such as
  "Where is the metronome?" or "How do I add a track?" get their answer first, and Ask AI says which part works without one.
- **The Assistant forgets or learns a note only when you click.** It shows a card, and a note it kept by itself has an Undo.
- **One name for the last channel: Master.** Some labels said Main. Our own plug-ins read "HypnoMix …" in every list.
- **The open song's name stands in the row of menus** and in the window's title, with a dot when something is not saved.
- **HypnoHarmony needs less of your computer,** above all with small audio buffers.
- The Store puts the plug-in whose name you typed first.
- **Review says who measured your song and who heard it.** The Advanced layout listed ten "AI scanners" that nothing ran,
  with invented reports. Now one row says what is true: the scan measures on your computer, and an optional Listener
  (Google Gemini, OpenRouter or a trial model on your own computer) is off until you set one up. **Ask the Listener…** shows
  what would be sent, to whom and roughly what it costs, and waits for your yes; it is also told what you answered before
  the scan. **What the scan found** names the first things to fix from the real findings, in plain words.

### Fixed
- **Review no longer promises a "listening agent".** Genre is guessed from track names and the measured sound, and Apply All
  measures the mix again after each step; the questions before a scan now say so. Adding a reference song never uploaded it,
  so the button no longer says "Upload". Findings no longer show command lines, and long reports keep their lines.
- **The Listener's question can always be seen and answered.** Without an AI set up for the Assistant it waited unseen, and in
  the guided Review it did not say what would be sent. It now says in one sentence what goes where and what it costs, with the
  details to open, and for a song over 12 minutes both ways to say yes work.
- **Review counts on your song's own tempo.** In a song that follows people's playing, a player who was right on the beat could be
  called late, and findings stood at the wrong bars. A finding about a tone no longer lands thousands of bars after the end.
- **More things can be undone:** changes on the pads and zones of a sampler, gain, pan, mute and solo from a paired phone, and notes
  sent from the Chord Track (one step now). Undo works on after you delete a track or take back a variant from the AI Arranger.
- **"Print to MIDI clip" in the Step Sequencer never goes over a clip that is already there.** It takes another drum track.
- **Tracks that play to nowhere are named.** When a song opens with a track whose output is not connected, HypnoDAW says which one
  and connects it to the Master with one click.
- **Dubstep Mode and the genre effects are no louder than your part was.**
- **Record is off after Stop,** as it is in the engine, so the next press records again. With no track armed, Record says so.
- **New parts fit songs that start with a pickup.** They were written in bars as short as the first one. The first files you bring
  into an empty song land at its start, not at the playhead.
- **Export shows its progress and where the finished file is,** also on a small screen. It says what the file
  really is: an MP3 has a bit rate and no bit depth.
- **Songs with several tempos stay right.** Tempo and time signature changes go with their bars when you insert, delete,
  duplicate or paste time, MIDI clips are shown where they play, the BPM field shows the tempo at the playhead, and Undo and
  Redo put everything back in its place.
- **One song open in two copies of the app or on two computers:** the last save no longer erases the other version. It is kept
  beside the song, and HypnoDAW tells you its name.
- **A full or read-only disk is named.** When a song cannot be saved, autosaved or imported because the disk is full, read-only
  or not there, HypnoDAW says so.
- **Work autosaved right after a save is offered after a crash.** A damaged settings file is kept as `.corrupt` before a new one is
  written.
- **A fader, pan, send or knob you drag always leaves its last value in the song,** also on a busy computer, and Undo and Redo
  pressed quickly take one step for each press.
- **Undo of Ungroup brings the group back with its channel.** Deleting a group's channel ungroups its tracks instead of leaving
  them silent, and grouping again after an export no longer stops the audio engine.
- **Freeze on a MIDI track** keeps its level, pan, sends and what rings on. It can be undone, and unfrozen after you open the
  song again.
- **Clip edits do what the picture shows:** Cut and Paste, Delete or Duplicate of a selection in the middle of a clip, and
  stretching a clip by its edge. The gain line you draw in a clip is the one you hear, also after you cut or trim it.
- **The tail you set for a mix export is in the file.**
- **Songs with very many clips are calmer.** With more than 900 clips in view, HypnoDAW asked for the same waveforms again and
  again for as long as the song was open.
- **Takes from bandmates go into the song their link was made for,** and into no other. The link, its QR code, notes, ratings
  and takes are still there after the page is loaded again.
- **Names are read as names.** The name of a song folder, a file or a track in somebody else's session can no longer pass as an
  instruction from you, neither in the Assistant nor in a remix order.
- **Files from other people never make Windows sign in to an unknown computer.** A song, set or kit can name a sound on another
  computer. HypnoMix no longer looks for it there by itself. HypnoDAW asks before it opens such a song.
- **An order from a phone you have removed does not start.** The list says why.
- **MusicGen asks first.** Its model may not be used commercially, so the licence is shown before anything is downloaded.
- **Downloaded stem models are checked.** Each file must match a known checksum, and a damaged or cut-short download is not kept.
- **The live support log hides more:** the same keys, sign-ins, e-mail addresses and account names as the problem reports. A
  signed repair can only be used for seven days after it was made.
- **Disk care and Time Travel are more careful:** audio counts as used however its name is spelled, also when only an older
  Time Travel version uses it. Moved files keep their 14 days on a full disk too.
- **A bypassed HypnoMaster, HypnoChannel, HypnoVocal or HypnoBalance passes the sound through exactly as it came in,** and The
  Hypnotizer keeps its settings when a song is saved at the moment playback is reset.
- **A sampler kit from a file can no longer make a pad louder than +24 dB.**
- **HypnoJam no longer promises what it can not do.** Its engine is not released yet: the panel says so, and nothing silent is
  added to your song.
- **Menu entries that did nothing or left your song:** Create → AI Compose / Add Instrument Part and Open Full Compose Studio
  now open when Generative Music is switched off, and Tools → Free Plug-In Store opens over your song.
- **Setup is no longer hidden behind an open side panel** in HypnoDAW.
- **On Windows and Linux the Store no longer copies a Mac plug-in into your plug-in folder,** where it could never load. The
  sounds install as before, and each plug-in has a button to its publisher's page.
- **The keyboard focus stays where it was** when the top bar rearranges its buttons, for example after the text size changes.
- **An open HypnoDAW window is found on a busy computer too.** The app gave up after a second and a half.
- **HypnoDAW's first screen comes at once on Windows** when no engine is running. Looking for an open engine window took
  about two seconds each time, and the page looked again every three.
- **A music model you just added is noticed at once on Windows**, too.
- **The app opens whole on a busy computer.** When many of its files were asked for at once, some could be held up for
  seconds or get lost, and a panel stayed empty until you reloaded.
- **Escape closes the panel you are in.** While the offer of the first tour was on the screen, the key answered the offer
  with "Not now" and the panel stayed open.
- **The tempo map lines up with the audio,** also for recordings that were moved, trimmed or cut, or opened again later. Typing
  a tempo no longer changes how long your recordings are drawn.
- **Stems recorded to a click get that click's tempo,** even when the drummer drags for a few bars.
- **Bar numbers follow the tempo map everywhere:** in dialogs, exports, markers, takes, lyrics, slices, section detection,
  key maps, hand-off bar lists, automation bar positions, tempo-based Review checks, and the Share & Mobile Collab bandmate
  phone page (including non-`/4` meters such as `6/8`).
- **DAW tools read played tempo and bar lines from the tempo map:** Piano Roll, Groove Pool, Groove Drummer, Chord Track,
  Step Sequencer, Capture MIDI, Slip/Humanize, Automation Shapes, arrow navigation, and tempo-synced instruments follow the
  song's tempo map, and tools that require one steady tempo (Speed Trainer, Arranger loop cutting) say so clearly instead of
  overwriting or mis-cutting the song.
- **A typed tempo or time signature can be undone.** It was missing from the Undo list, and Undo then refused the edits before
  it. In a song whose tempo changes, another time signature now leaves every beat on the music.
- **MIDI clips are as long as you asked in songs whose tempo changes.** Their last notes could be cut off.
- **Slicing, audio to MIDI, playable pads, Voice Convert, Tune & Align, chord detection, lyrics and the groove tools work on
  songs you open again and on cut clips.** Slicing never makes up notes, and lyrics appear where the voice is in the song.
  Chords are found, and sent to MIDI, on the bars of songs whose tempo changes or that are not in 4/4.
- **A remix's bass, pads and chops are really heard,** and its sections, markers and scenes start on the right bar.
- **A drum kit you double-click in the Library plays.** The new drum track, and an imported one without an instrument, stayed
  silent. One Undo takes the new track away again.
- **New beats hear your kick, snare and hats as they are.** Every eighth note could be taken for a snare.
- **Reverb and Delay returns, the HypnoMix Synth and Looper buttons, and the Step Sequencer's "print to MIDI clip" work.** The
  Assistant can add a plug-in to several tracks at once.
- **Redo of an import brings the tracks back,** and making new parts again after an Undo works.
- **The Remix page shows only this song's remixes,** counts their tracks correctly, and says when the song itself, not the
  remix, is too loud.
- **Import audio starts with "Choose files",** Tour and Help stay on the screen on laptops, long messages can be read to the
  end, and the Undo and Redo icons are visible.
- **Windows and reliability fixes:** cleaned up cached Windows installer Python links, tightened Dubstep output-limiter
  aliasing at 3 kHz without loosening checks, blocked Windows NT-prefix network paths in Live sample readers, cleaned up
  cancelled Guided Review scan folders on Windows, and kept rapid chat sends and queued messages in order.

## [2.2.0] - 2026-12-21

### Added
- **Custom AI Instruments and FX Racks build for real in HypnoDAW:** describe a sound ("heavy dubstep growl bass",
  "warm vocal chain") and HypnoDAW builds it from its own plug-ins as a rack with 8 named knobs. An instrument gets its
  own MIDI track; an effect goes on the track you picked, after its plug-ins. Checked against a real HypnoDAW engine.
- **If a custom device build can't finish, HypnoDAW removes what it added**, says why in plain words and saves
  nothing, so trying again never piles up tracks or Library entries. "Built" only shows when it really is, and a build
  that worked but couldn't be saved to the Library says so.
- **Lyric Scanner, Editor, Timeline Lane & `.txt` Export (`daw_lyrics.py`, `lyrics.js`, `export_dialog.js`):** scan any vocal track or selected audio clip for lyrical content with bar and second timestamps (uses local `mlx-whisper` / `faster-whisper` / `whisper` / macOS Speech when available, with built-in offline vocal-phrase alignment fallback), edit lines or raw text directly, toggle a synced **Lyrics** lane on the Arrangement timeline, click **Ask AI** on any line (or let the Assistant call `studio_control` `lyrics_find`) to pinpoint fixes by lyric phrase, and export editable lyrics to a `.txt` file (plain or timestamped with bars) right from the Lyrics Editor or the Export Audio dialog.
- **Engine contract tests:** checks that run against a real HypnoDAW headless engine (render stub check, the Sampler's
  filter-Off warning, missing plug-ins, measured renders, wet stem import, `importcheck`), and a CI job that runs them on
  the pinned engine.
- **Layout checks for every Max for Live device:** the background sits behind the controls, the device fits its 169 px
  height, text fits its box, no controls overlap.

### Changed
- **The HypnoDAW Remix judge hears your session as it plays:** it used to compare the remix with the song's files added together at full level from the start. Now every clip sits at its place, from its trim, for its length, at its track fader plus clip gain and pan, and muted or soloed-out tracks are left out. A centred mono track plays 3 dB down, as HypnoDAW's equal-power panner plays it. Plug-in effects can't be reproduced, and the judge's note says so. Before, a vocal with its fader at -10 dB was judged 10 dB too loud.
- **Faster Release Gate true peak:** it oversamples only the parts of the song that could hold the peak, with the same answer to the last bit. On a 4-minute song, 1.45 s → 0.32 s of CPU time. The Remix judge runs it on every pass.
- **Faster Release Gate:** its ten checks run side by side, so the Remix self-check is about a third faster, with the
  same results.
- **Faster Remix:** HypnoDAW makes and levels the remix parts side by side, about 30% faster, and it sounds exactly the
  same. A long remix still levels its parts one at a time, so it never needs more memory than before.
- **Plainer messages** when HypnoDAW's engine isn't on the computer yet (add it in Setup → Extras) and when a plug-in
  was switched off (it froze the audio, crashed, or isn't installed). Try again now says the plug-in "can load again the
  next time you open the session".
- **Engine 0.6.2 blocklist entries carry the engine version** (for example `0.6.2 (…)`). Entries left by older engines
  are cleared once, the first time 0.6.2 starts.
- **Tests:** the test runner runs a file once more on its own after a native crash and says so (CRASH RETRY); a second
  crash still fails the run.

### Fixed
- **Forgetting one note can't remove another:** the same text saved as a general note and in a project used to share one id, so forgetting it removed both. Ids are now unique (general notes keep theirs). An id that still matches two notes removes nothing, and the Assistant lists both with their project.
- **The HypnoRemix critic won't judge a capture under 3 seconds:** it says "Too short to judge" and moves nothing. A 0.25 s capture used to get a 2.5 dB fader move.
- **HypnoRemix shows its controls in Live:** its card backdrop was drawn over every control and label, so in Live 12 the device looked like five empty boxes. The backdrop now sits behind them. A long critic message is shortened to fit its box (Max's console keeps all of it), and the score no longer runs into Sync Set. Checked in Live 12.
- **A render says when a plug-in did nothing in it:** HypnoDAW's headless engine leaves a plug-in that hung or crashed it before out of a session it opens, keeping an empty stand-in, so every move on it is skipped without a sound. Review scans, measured renders, wet stem imports and Remix runs now name each one on a track you hear ("ACE EQ on Vocal Bus (it hung the audio thread earlier)"), and a plug-in that is not installed too, and say so when they could not check; the Release Gate and the Remix self-check list them too. HypnoDAW engine 0.6.2, which comes with this release, reports those stand-ins (`missingPlugins` in `track_get_info`); with an older engine the report says its blocklist holds plug-ins it cannot match to the session.
- **Sampler cutoff automation with the filter Off is flagged:** the HypnoMix Sampler's cutoff does nothing while its filter type is Off, and a render now says so and which filter types to pick.
- **The session map's Ollama check ignores a proxy setting:** asking an Ollama on this computer for its context window now always goes straight to it.
- **The Assistant keeps your session map on small local models:** Ollama and custom models get the full map with every message (they drop old messages when their window fills). A hosted model gets it again once the last copy is far back. The app now asks Ollama for the model's real context window.
- **The Remix judge loads its checks safely when two renders start at once.**
- **Found why key detection's fast split gave a different answer on a 0.05 s clip in 2.1.2:** the median filter librosa uses (scipy) reads just past the start of the data when a clip is only 2 or 3 frames long, so librosa itself can answer differently from run to run there. HypnoMix's own filter had no threading bug. It now hands anything it isn't proven on to scipy and gives the same answer every run on those tiny clips. The fast split stays off for now; CI checks it against librosa on Apple-silicon Macs again.
- **A busy computer no longer switches off a plug-in:** a moment when the whole computer froze (busy, swapping or
  asleep) used to bypass whichever plug-in was running. Only a plug-in that is really slow is bypassed now.
- **A plug-in that crashes HypnoDAW while loading goes on the blocklist straight away**, as it already did in the
  background engine.
- **The engine reports its real version (0.6.2).** The 0.6.0 and 0.6.1 engines said 0.5.2.
- **Slow engine starts are waited for:** wet stem import, `hypnomix import` and an engine on the silent (Dummy) backend
  wait up to 5 minutes for an engine that is slow because the computer is busy, with a note each minute, instead of giving
  up after 1 or 2 minutes. `importcheck` no longer waits forever on an engine that never says it's ready, stops an engine
  that reports an error, and isn't stalled by a stray non-text byte in the engine's log.
- **Stem import no longer says "the engine is still starting"** about an engine that has already answered.
- **The Assistant in a small or zoomed-in HypnoDAW window folds to a one-line bar** so Remix, Mixer and the other pages
  keep their room. Click it or drag its top edge to open it. Changing the Zoom menu re-checks it, an Assistant you opened
  in a short window doesn't stay open in the next one, and the Logic-style layouts' toolbars count toward the room. The
  folded bar names its buttons for screen readers and doesn't open when you only Tab onto it.
- **The Session bar's Fit button and the Mixer's More ▾ stay whole and on screen** on a narrow page, beside an Assistant
  docked at the side, also in macOS 12's Safari.
- **HypnoRemix in Live:** the bridge line, the Loudness menu and the status line fit their boxes; Turnaround's weight dial
  names fit. The "Python 3 is not installed" status says what to do.
- **A launched clip in HypnoDAW's Session view no longer blinks off for a moment** when a status check started just
  before the engine switched.
- **Create says when a tool crashed** ("it crashed … Try it again") instead of showing the last line the tool printed.
- **Release Gate:** the command line exits 2 when it couldn't check a file (missing or not audio), so 1 always means a
  real FAIL, and `--json` reports `"status": "ERROR"`. A click in the first or last 3 ms of a file is now found.
- **HypnoRemix's first Generate no longer waits several seconds** for the audio libraries to load.
- **A very short clip gets the same chord reading and instrument guess every time** (before, it could differ from run to
  run or come out empty).
- **A `daw.json` whose `engine` or `args` has the wrong type** no longer stops HypnoDAW from finding its engine.
- **If the HypnoMix folder can't be written to**, HypnoMix says so in plain words instead of showing a bug report.
- **Windows:** the "HypnoMix did not start" box shows the reason from the server log.
- **The HypnoDAW Welcome card no longer covers the Assistant's buttons and input box.**
- **Tests and tools:** the assistant save test and the resized Theme popover test no longer fail on a busy computer;
  `tools/browser_groups.py --from-run` works on a developer's computer again.
- **Remix Mode follows the song's own chords:**
  - MIDI chords take the lowest note as the root, so Am7, power chords and a bass line read as themselves (before, an
    Am7 could read as C).
  - A MIDI track named "Bass" no longer stops the Pad, Strings and Synth MIDI tracks from being sent.
  - A borrowed chord (an Ab in C major, say) must be heard in the upper parts, not only in the bass, so a stray or
    distorted bass note no longer makes a chord that isn't there.
  - The Remix panel's one-step flow keeps those borrowed chords instead of pulling them back into the key.
  - A held bass note is kept in key half a bar at a time.
- **Remix drops come from the real drums:** only drum tracks or drum MIDI choose the drop, so a snare roll in the
  build-up isn't the drop and a one-bar count-in changes nothing. The drums set the sections only when they were heard
  to the end of the song. Otherwise, the sections come from the harmony as before.
- **MIDI chord clips that stop early repeat to the end of the song** in the sidebar's Analyze Song, so the remix doesn't
  go quiet after the first clips.
- **One-step Remix works on a full-length song:** a song longer than about 180 bars used to stop with "that request
  is too large". Checked on a 495 s song (248 bars) with a real engine.
- **Remix's sample-flip tracks get their sound:** the reverse swells, guitar chops and string swells are saved with the
  other remix parts. Before, one-step Remix left those tracks empty and saved their audio (and two folders) in the
  folder HypnoMix was started from.
- **Go to start (Home) also moves the insert marker**, so Play after Go to start starts at the start.
- **The Remix panel says when the Release Gate didn't run, and why**, and "peaks are too loud" now says "close to
  clipping or over it".
- **A start that can't save its files leaves nothing running:** HypnoMix checks its folder before it starts any helper.

### Known issues
- Windows: a plug-in that crashes the engine while loading isn't caught yet (no crash handler there).
- The Welcome card above the Assistant can still cover the bottom of the track list in a short window.
- macOS 12's Safari is checked by simulation here, not on a real Monterey Mac.
- Remix Mode: with a separate Bass track, about 1 in 20 half-bar chord shapes changes (for example G to Gsus4), all in
  the key. These haven't been ear-checked yet. The chord reading still assumes one key and 4/4 time for the whole song.
- Remix Mode on a long song: the app can use about 10 GB of memory while it renders (checked on a 495 s song), takes
  longer than the panel's estimate (11 min against "1–3 min"), and the window may not answer for up to about 25 s while
  it builds.
- Custom AI devices: linking their 8 knobs to a hardware MIDI controller is not in this release. A custom instrument
  saved to the Library also shows in FX Chains, where it loads as plain inserts without its knobs. If a plug-in takes
  more than 20 s to load during a build, it can be left on the track.

## [2.1.2] - 2026-12-20

### Added
- **HypnoDAW Remix checks its own mix with the Release Gate (`daw_remix.judge_remix_mix`):** the same checks the HypnoRemix Live device runs. Before it adds the new remix tracks it settles their levels (never more than 3 dB from where they started, at most 4 passes), and its last pass only listens, so you get the levels it heard. A short sentence in the Remix panel says how it went; `judge_mix: false` skips it.
- **Memory & Tastes shows what waits for your OK:** suggestions the Assistant wants to remember appear in the tab under "Waiting for your OK", with Remember and × buttons, not only in the chat.
- **Test hygiene checks:** Node.js time limits go through one CI-aware helper (`tests/_timeouts.py`), and static checks catch `mock.patch` inside a thread, a raw Node.js limit, and a browser test class that re-runs another file's tests. Browser and unittest CI logs print each file's seconds, and `tools/browser_groups.py --from-run RUN` rebalances the browser groups from a real run.

### Changed
- **The Remix judge uses less memory and time:** it writes the mix in blocks and skips a song loudness measurement it never used. Measured on a 4-minute 48 kHz stereo test song with 2 remix stems and 3 passes (best of 3): peak memory 1.47 GB → 1.25 GB, 12.44 s → 11.55 s (CPU 12.30 s → 11.46 s). The files the gate hears and its faders, verdicts and findings are unchanged.
- **The HypnoRemix critic stops chasing your song's own problems:** it measures the song on its own first and leaves alone anything the song already has (peaks, mud, a quiet vocal, a thin or heavy low end), unless the remix makes it more than 1 dB worse, and then fixes only that difference. It follows each part of the tone separately and stops for good on a move that changed nothing, so it needs fewer passes and makes gentler moves (a song that's too hot: 4 passes and a 2 dB cut before, 1 pass and no move now).
- **Faster pitch tracking** (Tune & Align, vocals, track names): pitch candidates are found for many frames at once, about 30% less work, identical results (`HYPNOMIX_FAST_PYIN=0` turns it off).
- **Faster HypnoDAW Remix renders:** the filter sweep, reverb, pad and limiter do the same work in fewer passes; a 21-bar render takes about 40% less time (8.1 s to 4.9 s) and the stems come out the same.
- **The Assistant's session map is lighter:** an unchanged map isn't sent again with every message (one short line says it's unchanged), and reading it gives up after 2 seconds instead of 8, so a busy engine never holds up your message.
- **Smaller CI jobs:** the browser tests run as 9 Mac and 6 Windows groups instead of 2 and 2, so the slowest job is much shorter; the hit-target and view-switch files no longer re-run four chaos tests each, and install probes give up after 3 seconds.

### Fixed
- **Remix:** a quiet, unmastered song gets a loudness note, never "the mix sounds squashed"; a thin low end lifts only bass layers, never a pad; with no vocal track to lift, the vocal fix makes the whole move; the vocal is always part of the judged mix, however many clips the song has (above 12 it dropped out); empty or silent stems give a plain reason instead of a crash or "needs a listen".
- **Remix "Extreme" pass:** it softens only the peaks (everything under -4 dBFS passes through untouched) instead of turning quiet parts down too.
- **HypnoRemix critic ignores failed measurements:** a reading that came out as "not a number" or infinite no longer makes the biggest fader move; it is skipped, and a capture made only of such samples counts as silent, so nothing moves.
- **HypnoRemix Live device:** it reads the faders again after every move, ignores a second click while a capture runs, and its note says "turned up" when tracks were lifted.
- **A damaged Assistant memory file is kept, not overwritten:** it's moved aside as `memory.corrupt-<date>.json` and a fresh one starts; a file saved with a byte-order mark now reads.
- **Forgetting is safer:** forgetting by part of a note needs at least 3 letters, so "forget a" no longer wipes every note with an "a"; notes saved without an id keep a stable one and can be forgotten.
- **HypnoDAW's side column can't stay hidden after a startup error:** the first-paint stand-in that hides it while the Assistant docks is now lifted 2 seconds after the page loads even if an app script failed first.
- **The Assistant reads your session's real name** and shows playing or stopped (not a raw value); a slow engine read keeps the name it had, so the cached system prompt stays the same.
- **Long global notes no longer hide the open project's notes** or the suggestions waiting for your OK.
- **Long project notes no longer hide the suggestions waiting for your OK:** the open project's notes now share the Assistant's memory space too, newest first, so a suggestion and its id always reach the Assistant.
- **Forgetting a note never takes more than one by accident:** if your words match several notes, nothing is forgotten and the Assistant lists them and asks which one; when it has a note's id, it forgets only that note (before, "forget the" removed every note with "the" in it).
- **Claude, Codex and Gemini command-line tools are found** under a current fnm, a moved nvm, asdf or mise folder (`FNM_DIR`, `NVM_DIR`, `ASDF_DATA_DIR`, `MISE_DATA_DIR`, `XDG_DATA_HOME`) and fnm on Windows.
- **Memory and Past Chats tabs:** a failed click says why, a half-typed note survives a redraw, Open, Delete and New Chat ignore double clicks, the × buttons have names for screen readers, and New Chat or switching chats waits while the Assistant is busy.
- **Release Gate:** no crash on 6- or 8-channel or empty files; clips under half a second are measured with proper loudness weighting; check 9 keeps to its listen-list limit.
- **HypnoDAW opens straight into its Simple layout** without the panels jumping a moment after the page appears.
- **Readable in every theme:** clip names, lit buttons, warnings, the Review key badge and menu shortcut hints meet the WCAG AA contrast minimum (4.5:1) in all 12 themes; Session clip names switch to white or near-black ink when the theme's colour is too faint.
- **Empty Session and Mixer help you start:** an empty Session keeps its scene column, and both say "No tracks yet" with a + Audio track button (⌘T).
- **Mixer:** Fit no longer stretches strips past 220 px, and in a 1280x800 window the send, pan and width knobs stay 16 px.
- **Top bar in a small window:** the song name shortens with "…" or hides instead of showing a bare "/ |", and the logo steps aside so More stays whole.
- **Arrangement:** rows below the visible lanes are no longer drawn.
- **CI:** the frame-loop "second loop" and idle-view checks compare against the browser's own frame rate in the same sample, so a slow runner no longer fails them (the limits are unchanged).

## [2.1.1] - 2026-12-20

### Added
- **Release Gate (`hypnomix.ears.release_gate`):** a 10-check audio check on a finished mix or master: sample rate and length, silence and accidental mutes, clicks, clipping and true peak, loudness and punch (crest), sudden volume jumps, tonal balance, compressor wobble, stereo and mono safety, vocal level, and how the song starts and ends. It was tuned on 14 approved album masters and remix finals (all pass) and catches all 8 faults planted into copies of them (clipping, a 1.5 s mute, clicks, a polarity flip, a harsh or muddy boost, a 6 dB volume slip, a fast wobble). What only an ear can judge, such as a big build or a long quiet intro, comes back as a short list of times to listen to instead of a failure. With a reference track, it compares against the reference. It uses about 0.5 GB of memory for a 6-minute song, down from almost 5 GB.
- **HypnoRemix's critic learns from the Release Gate:** every pass runs the full gate on a 20-second section and moves only your vocals and HypnoRemix's own layers, about halfway to the target and never more than 3 dB in total from your saved mix: less true peak, a tamer sub or harsh band, the vocal back on top. Loudness before mastering is a note, not a failure, because Master sets it. When what's left needs your hands or ears, the ratchet stops instead of capturing again, and the Max console lists every note. **Master** now runs the Release Gate on the finished master, decodes the MP3 again to measure its true peak, and tells you if the MP3 goes over 0 dBTP.
- **The Assistant knows your session from the first message, and costs less in a long chat (`chat.py`, `ai_memory.py`):** with a HypnoDAW session open, each message you send carries a short map of it (name, tempo, sample rate, the tracks with mute and solo, and a warning if a track is soloed), so it doesn't spend its first steps looking around; **measure_mix** warns when a soloed track would make a bounce leave out the rest of the mix. The fixed part of its instructions is kept apart from your saved preferences, so saving one no longer makes the next message re-read everything at full price. Specialist playbooks load only when needed, starting with a new **remix-production** playbook (snapshot first, keep the vocals and harmonies, audition short sections, check before you bounce). The Assistant can also suggest something to remember about how you work, and saves it only after you approve it.

### Fixed
- **HypnoMix's own plug-ins now come inside the Windows installers too.** HypnoBass, HypnoBoard, HypnoHarmony, HypnoJam, HypnoMaster, HypnoChannel, HypnoVocal, HypnoBalance, The Hypnotizer, HypnoSampler, HypnoDrumGate and HypnoShimmer (CLAP and VST3) now build with Windows' own compiler (`native/common/hx_compat.h`, one static C runtime, a Windows file mapping for HypnoJam) and every installer build loads each one in a small test host and runs audio through it; a build that is missing any of the 12 stops instead of shipping without it. Setup offers them on Windows as it does on a Mac, and they are copied into your own `Programs\Common\CLAP` and `VST3` folders, so no admin password is needed. HypnoJam is built too, but Setup only installs it on an Apple-silicon Mac (see Changed). The Mac plug-ins are built from the same code and sound the same (the same output in the load test).
- **Silent drum kits in older HypnoDAW sessions (`drum_kit.py`, `daw.py`):** sessions imported before v1.1.0 could load an Ableton drum kit built as SFZ into the SoundFont player, pointing at a `.sf2` file that was never written, so the drums played nothing. Opening such a session now switches those kits to the SFZ player with the kit that is really there, keeps a copy of the session as it was (`<name>.ardour.pre-kit-repair.bak`) and says so in a notice. Checked by rendering a broken session with HypnoDAW's engine: silent before, drums back after.
- **Codex in the Assistant (`cli_provider.py`):** Codex now gets HypnoMix's tool instructions, so it runs session tools instead of saying it can't find them, and the app finds `codex` and `gemini` installed with nvm, fnm, asdf or mise when it is opened from the Dock.
- **Voice Mode on a Mac:** if the microphone or speech permission prompt is hidden behind another window, Voice Mode says so after 2.5 seconds instead of waiting silently.
- **Windows:** the scene Follow Action button in Session view is at least 16 px wide (Windows draws its arrow narrower, so it was a 13.7 px target), and the five browser test files that ran only on the Mac run on Windows too. Three of them served the page from a one-at-a-time test server, and Windows turned away the connections that had to wait, so some of the page's scripts never loaded in those tests; the app's own server was never affected.

### Changed
- **HypnoJam is only offered on Apple-silicon Macs.** On Windows, Intel Macs and Linux, Setup shows HypnoJam and its engine download greyed out with "Needs an Apple-silicon Mac", and it is never installed, updated or offered there (not by Install all, by name, or by the plug-in update offer), because its engine runs only on Apple silicon and the plug-in would otherwise install and stay silent.
- **Faster lead sheet, same chords (`daw_harmonic.py`, `ears/key.py`):** the harmonic separation is librosa's own, to the last bit on every machine, with only its two median filters run in parallel: a 3-minute song takes 1.9 s instead of 9.2 s. (2.1.0 had backed out an earlier block-by-block version whose last-bit differences on GitHub's Macs could flip a near-tie chord label; `tests/test_exact_speedups.py` checks the new one equals librosa exactly.)

## [2.1.0] - 2026-12-19

Supersedes the unpublished `v2.0.9` draft (includes all `v2.0.9` vocal tuning/alignment, gentler plosives, loop-brace import, remix snapshots, and review-round upgrades plus the full `v2.1.0` integration).

### Added
- **Review recommends HypnoMix's own plug-ins on every track and Master (`dawrecs.py`, `review_recs.js`, `dawreview.py`):** after any Review scan (not only Quick Mix & Master) the **Recommended plug-ins** list offers HypnoVocal on vocals, HypnoChannel on instruments (plus a Drum Buss on kick/snare/drums, a gentle Saturator on bass, a Multiband for low-end or tonal findings, EQ Eight when there is no HypnoChannel), the HypnoBalance meter, HypnoMaster and the limiter on Master, driven by a role chain table (`ROLE_CHAINS`). Only plug-ins the engine lists as installed are offered (bundle files are checked when the engine is off); the stock EQ, compressor and de-esser are the fallback. HypnoMaster, HypnoHarmony and the optional Saturators start unticked, a ticked HypnoMaster replaces the separate limiter, instruments and creative plug-ins are never offered, and the A copies of an A | B pair never get one. Review **Apply All** now adds the ticked plug-ins too.
- **Whole-song A | B in Arrange (`ardour_ab.py`, `ab_switch.js`):** Review **Apply All** now also puts a muted "<track> (A)" copy of your original into the new snapshot for every track the fixes changed. When such a snapshot is open, an **A | B** button (or **⌥⇧`**) in the Arrange toolbar flips the whole song between your original (A) and the fixed mix (B) instantly, even while it plays, with no reload. Your own mutes and solos are put back when you return to B.
- **HypnoMix's own plug-ins now come inside the installers.** The sources (HypnoBass, HypnoBoard, HypnoHarmony, HypnoJam, HypnoMaster, HypnoChannel, HypnoVocal, HypnoBalance, The Hypnotizer) moved into `native/` and are built in CI (`tools/build_native_plugins.sh` and `.ps1`; universal Mac builds for macOS 11 or newer) and put inside the Mac app (`Contents/Resources/plugins`). The Windows installer doesn't include them yet (they don't build with Windows' own compiler yet), so Setup on Windows doesn't offer them. The first time the app opens after Setup it asks **Install the HypnoMix plug-ins (recommended)** with Install all, Install chosen or Not now; the same list is in Setup, Extras. Installing copies into your own plug-in folders, saves any same-name plug-in to `~/.hypnomix/plugin-backups/` first, and a newer app offers the update with the other plug-in updates. HypnoJam's AI engine and model (about 25 GB) is never bundled: it is an optional, unticked download with progress, Cancel, resume and a SHA-256 check. THIRD_PARTY.md credits the CLAP SDK, clap-wrapper, the VST3 SDK and the Audio Unit SDK.

### Fixed
- **Plug-in install (`native_plugins.py`, `setup.js`):** backups never collide or overwrite (each install gets its own folder), Install all skips a plug-in whose installed version is newer, a CLAP-ok/VST3-failed install is reported as partly installed and recorded as what is really on disk, the old bundle is renamed aside (not deleted first) so a locked folder keeps the old one, and the HypnoJam download resume counts the part already downloaded for disk space and progress.
- **Plug-in install, round 2:** an install that stopped halfway puts the old copy back first and clears leftovers; a retry no longer calls HypnoMix's own copy "not put there by HypnoMix"; the HypnoJam download's progress never goes below zero; **Update everything** lists a native plug-in that only partly updated as failed, naming the format.
- **Whole-song A | B, round 2:** fixes applied live now count: A comes from a copy of your session saved before the first live fix or added plug-in. The side you're on is found again after a reload. A second Apply All keeps the pairs, also after you rename a track, and never makes a second copy of it. Switching is done one step at a time.
- **Recommended plug-ins, round 2:** Master gets only one limiter, and it stays last. Undo checks the name of the plug-in it is about to remove. A plug-in you already took away by hand counts as undone. A record from an older version that can't be matched is cleared without removing anything, so Apply is never blocked for good.
- **Tune & Align keeps to 25 cents:** no note is moved more than 25 cents unless you turn on **Allow bigger moves**. A value sent with the request can no longer raise the limit, and Tight mode never suggests more than it will apply.
- **Adding a plug-in to Master:** it goes just before the limiter and meters at the end of the chain. A meter at the top of the chain no longer pulls new plug-ins up to the top. Names like "Life Span Delay" or "De-Limiter" no longer count as end-of-chain plug-ins.
- **Ableton import:** Compressor's automatic Makeup is carried as extra Makeup (limited to +18 dB, and the report says so when it is), but not on a sidechain-keyed (ducking) compressor. Max for Live reverbs are recognised from their own name, not their folder's. An AU that isn't in HypnoDAW's plug-in list yet gets a note to rescan. A Live Reverb on a return keeps the measured −7 dB trim after it (an untrimmed return was 7 dB louder than Live's own export).
- **Round 3 checks:** plug-in install never deletes an old copy an earlier install left behind; it goes into that run's backup folder, and if the plug-in is missing, the newest one goes back. The **A | B** button no longer hides when a deleted twin is listed before a live one. **Undo** finishes when the whole track was deleted. Tune & Align's **Gentle** and **Natural** scale the full suggested move before the 25-cent limit. A Dither or Utility after the limiter stays at the end of Master. Max for Live device names like "Gated Delay", "MultiComp" or "Compression" aren't taken for reverbs, and "Compact Hall" still is.
- **Round 4 checks:** **Undo** treats a step as done for a deleted track only when the engine says the track is not found, the same session file is open and the track list confirms it's gone. A newly added dither stays after the limiter. "Reverb Comp" or "Reverb Gate" counts as a reverb only by its controls, and a folder name never does. **Reveal** shows an app bundle in Finder instead of opening it.
- **Round 5 checks (64-pad kit and Ableton import):** the 64-pad kit is built in a temporary folder first and only then replaces the old pads, so a failed build (or a full disk partway through) leaves your last kit as it was. It removes only the pad files the old kit listed (a HypnoRemix kit in the same folder included), never writes through a link someone left in the kit folder, and skips any source longer than 15 minutes or that it can't read, such as some .m4a files (the result lists what it skipped and why). Audio previews over 200 MB are refused, and FLAC and AIFF previews get the right file type. "Compander" counts as a compressor, and a name like "Plate Reverb (Gate)" is judged by its controls. **Reveal** shows any bundle-style item (plug-ins, Logic projects, packages) in Finder instead of opening it.
- **HypnoRemix helper safety:** web pages can no longer send commands to HypnoRemix's helper. It refuses cross-site requests and any POST from another site's page. `--allow-remote` now needs a shared password (`HYPNOREMIX_TOKEN`, sent as `X-HypnoRemix-Token`). Audio paths in a request must be real audio files, which are opened by their full path. Audio over 15 minutes is refused before it's read. Copying a kit into your kits folder never writes through a link, shares a lock with the app's 64-pad kit, and replaces the old pads (the app's included) only after every new pad is copied. A capture you haven't made yet still says "press Play/Capture first".
- **HypnoRemix, AI Arranger and AI Chat in Live:** HypnoRemix and AI Chat now read and set track volumes below −18 dB on Live's own fader curve (read back from Live 12; before, a fader near −40 dB could be off by up to 6.6 dB). Group tracks are no longer asked for arrangement clips, which put an error in Max's console every 6 seconds, and with the HypnoMix app closed the devices check for it every 4.5 seconds instead of every 0.9.
- **Windows updates:** when the silent update stops because HypnoMix was still closing (setup exit 5), the updater now stops the app, waits until nothing runs from the install folder (up to 20 seconds) and runs the setup once more. If it still fails, the last lines of the setup's own log are kept with the update log.
- **Faster Review checklist and 64-pad kit:** Review's plug-in checklist reads the session once instead of three times. The 64-pad kit finds where each stem starts without scanning the whole file. True peak needs less memory, about 40% less on long takes.
- **Faster true peak (`create/audio.py`):** blocks that can't hold the peak are skipped, so long files are measured about 3–6x faster. The reading is exactly the same; a test checks it against measuring every block.
- **Ableton devices (v2.1.0 suite):** Chat's "ask first" setting is now enforced by the app, not only the page: only an **Apply** click can run a change it holds back, old answers never re-run when you reopen the device, and Undo Turn removes or restores exactly what it changed. The Arranger puts its clip on the track it just made. Snapshot A-B recalls by track and device (not by position), tells you when a slot is empty, and its **Cap** buttons are now called **Store**. Card titles no longer show stray `&middot;` text.
- **Assistant safety and honesty:** Undo Turn stops at the first change it can't undo (save and export steps are passed over and named), counts engine errors as failures, and cards say **partial** when only some steps ran. Opening, creating or loading a session, pasting tracks, changing the audio device and importing audio always ask first, and so does any tool the app doesn't recognize. The Claude helper runs without tools of its own, and none of the command-line helpers can mistake your message for one of their options.
- **Review rounds:** if the new render can't be measured, Review puts your mix back and says so. Notes like "the vocal is fine and the low end is muddy" keep both parts. Undo all moves Master back by the trim Review made, from wherever the fader is now. Long files are read in pieces, so memory stays low.
- **Remix versions:** switching versions stays inside the open project's folder and doesn't switch if saving your current version failed. Google Lyria downloads refuse redirects and other hosts.
- **Stuck "Exporting 0 %" note fixed (`live.js`):** if the export check was skipped while polling was paused (or the engine went away), the transport stayed disabled with "Exporting" showing after the export had finished; it now checks again a second later, and clears at once when no engine is connected.
- Importing a project you already imported now offers to open the earlier session (with its fixes) instead of silently making another numbered copy; Import again is still one click. New imports write `import-source.json`; older Live imports are recognised from `IMPORT-REPORT.md`.

### Changed
- **Faster analysis, same decisions (`stacktime.py`, `daw_sample_flip.py`):** vocal-stack warping finds its repeat points with an FFT and then re-checks every close call with the exact sum (about 3x faster on a 90 s part); sample-pad window scoring screens in float32 and re-scores near-ties in float64 (about 1.3x). Chosen offsets and pad slices are unchanged: `tests/test_exact_speedups.py` compares old and new on synthetic singing, tones, noise, clicks, silence and tied peaks.

## [2.0.9] - 2026-12-16

Major vocal tuning & vocal group timing alignment quality upgrade, gentler default pop/plosive/loud-B/P handling, Ableton Loop Brace import focus fix, plus Remix Mode snapshots, Review Rounds/Intake improvements, and stereo HypnoMix Delay import carry.

### Added & Improved
- **Chord-Context Vocal Tuning & Glitch-Free Vocal Group Alignment (`harmony.py`, `tune.py`, `stacktime.py`, `vocalign.py`, `_rbalign.py`, `daw_tune_align.py`):**
  - Added harmonic-gravity target selection (`harmony.choose_pleasant`, `--targets pleasant`) that nudges vocals toward the most consonant chord/scale tones instead of blindly snapping to the nearest semitone, while exempting the song tonic over `sus4` chords.
  - Upgraded isolated single-note pitch shifts to offline two-pass Rubber Band R3 (`-3 -F -p`, ~2× lower HF grain than realtime `--pitchmap`), combined pitch + timing edits into a single offline Rubber Band R3 pass in `daw_tune_align.py`, widened male-vocal period join search (`12–14 ms`), and added cubic-spline phase-locked joins with silence pre-ringing protection.
  - Added Stage-1 zero-stretch phrase macro alignment (`stacktime.macro_phrase_align`, p95-normalized envelope correlation + lag regularizer + `protect` safety) and Stage-3 synchronized phrase release tapering (`stacktime.sync_phrase_releases`), plus rigid consonant attack protection (`35/55 ms`) and raised-cosine `keep_still()` crossfades.
- **Gentler Default Vocal Pops, Plosives & Loud B/P Handling (`smooth.py`, `scan_project.py`, `dawreview.py`, `fix_ardour.py`, `fix_project.py`, `prep.py`):**
  - Lowered default plosive cap (`PLOSIVE_MAX_DIP`) from `3.0 dB` → `1.5 dB`, added vocal spike cap (`VOCAL_SPIKE_MAX_DIP = 2.5 dB`) and non-vocal spike cap (`SPIKE_MAX_DIP = 4.0 dB`), lowered `PLOSIVE_SHARE` (`0.60 → 0.45`), smoothed dip ramps to `≥ 30 ms`, and made `prep.deplosive()` gently attenuate sub-120 Hz thumps (`strength=0.45`) instead of removing 100% below 150 Hz.
- **Remix Mode Snapshots, Sample Flip & Review Rounds/Intake (`daw_remix.py`, `daw_remix_snapshots.py`, `daw_sample_flip.py`, `dawreview_rounds.py`, `dawintake.py`, `daw_app_tools.py`, `als_devices.py`):**
  - Added Remix Mode snapshot management, Sample Flip & Push 3 workflow improvements, Review Rounds/Intake upgrades, and native stereo `HypnoMix Delay` carry for Ableton Delay/Echo.

### Fixed
- **Ableton Loop Brace & Session Range Focus on Import (`als2ardour.py`):** Preserved Ableton's arrangement Loop Brace as HypnoDAW's `IsAutoLoop` range and focused `IsSessionRange` + `Song Start` on the active Loop Brace when a song starts after empty scratch bars, so opening and pressing Play immediately lands on the song.

## [2.0.8] - 2026-12-16

Workflow & reliability release separating Pitch Tuning and Timing Alignment out of Review **Apply All** into the dedicated per-track **Tune & Align** workflow, fixing partial-success snapshot handling and applied-state tracking, and auto-selecting a free local port on macOS if port 8791 is held by another program.

### Changed
- **Pitch Tuning & Timing Alignment Separated from Review Apply All (`dawreview.py`, `review.js`):**
  - **Apply All** now applies **Mix, Cleanup & Audio Repair** fixes only (levels, EQ/masking, dynamics, de-ess, breaths, de-hiss, fades/clicks, vocal level rides) and never batch-tunes or time-warps takes.
  - Pitch (`tune`) and timing (`timing`, `vocalign`) findings remain visible in Review as diagnostic cards with a direct **Open in Tune & Align…** button that jumps straight to the track/clip in **Tune & Align** for deliberate per-track editing and auditioning.
  - Backend `POST /api/dawreview/apply` enforces the same safeguard by default so previously approved pitch/timing items are never silently batch-applied.

### Fixed
- **Start Screen 3-Column Hero Layout & Project Loading Screen (`live.css`, `app.js`):** fixed the landing screen hero row wrapping `New Project` into a stretched full-width second row (now a balanced 3-column grid with accent styling on `Import Project`); added an immediate animated **Opening project…** loading screen with stage text whenever opening, creating, or restoring a session so heavy sessions never appear frozen while loading.
- **Large-Session Playback CPU & Glitch Relief (`live.js`):** paced fallback HTTP meter/refresh polling on large sessions (`24+` tracks: `66–100 ms` playing / `500 ms` stopped, and `18 s` background state refreshes while playing) so 40 Hz HTTP polling never saturates the engine or WebKit during playback.
- **macOS Startup Auto-Fallback When Port 8791 Is Busy (`macapp/Hypnomix.swift`):** if another unrelated process (such as a local dev server) is listening on `127.0.0.1:8791`, HypnoDAW now automatically picks the next free loopback port (`8792–8815`) instead of showing `"HypnoDAW did not start"`.
- **Review Apply All Partial-Success Snapshot Handling (`review.js`, `dawreview.py`):** when a multi-fix Apply All repairs audio and writes a structure-checked snapshot (`check structure OK`) while 1–2 items cannot run, HypnoDAW now still offers **Open snapshot**, marks every succeeded fix as applied, runs `_carry_live_review_to_snapshot`, and displays only the exact skipped item reasons cleanly instead of showing raw CLI stdout.
- **Persistent Applied State for Audio Repairs & Tuned Vocals (`dawreview.py`):** fixed `applied_ids()` stopping at the first `###` heading in `fix-log.md` so all `### rec-* ...: written` audio repairs and `- tune-*:` entries stay marked applied across reloads; updated `_carry_live_review_to_snapshot()` to copy `fix-log.md` after writing `findings.json` so applied fixes carry over cleanly when opening the new snapshot.
- **Isolated Harmony Track Tuning (`daw_tune_align.py`):** narrowed `_MIXED_VOCAL_BUS_RE` so isolated harmony tracks such as `Gvoxharmony` or `Vox Harmony 1` are no longer falsely rejected as mixed lead+harmony buses.

## [2.0.7] - 2026-12-16

Deep polish, accessibility (0 WCAG AA text-contrast violations across all 4 themes), macOS ARM64 DMG codesign & SIGTERM quit reliability, massive audio/analysis RAM & CPU speedups (`true_peak` 9.8× faster, `compare.true_peak` 30× faster, `audio_to_midi` 22.7× less RAM), and 200+ bug fixes across the DAW UI, importers, Review/Assistant, Studio/Session/Live/REAPER/Logic engines, updater, and Live Help.

### Added & Improved (Performance & Accessibility)
- **Zero WCAG AA Text-Contrast Violations & Crisp Keyboard Focus (`app.css`, `hit_targets.css`, `settings.css`, `live_parity.css`, `assistant.js`, `shortcuts.js`):**
  - Eliminated every WCAG AA (<4.5:1) text-contrast violation across Dark, Light, Paper, and Session Classic (`Dark 3→0`, `Light 7→0`, `Paper 4→0`, `Session-Classic 11→0`), lifted `.strip .peak.clip` to `5.62:1` across all themes, fixed Session-Classic focus rings (`6→0` below 3:1), and raised `#asQuickAiCard` contrast (`1.03–4.19:1 → 10.56–14.66:1`).
  - Unclipped the keyboard-focused clip chip in Arrange (`live_parity.css`), restored macOS WebKit `Option+Tab` keyboard focus traversal (`shortcuts.js`), reduced crowded small targets (`Arrange 2→0`, `DJ 5→0`, `Session 45→31`), and unified `.toast` `z-index: 1060 !important` across `app.css` and `settings.css`.
- **True 0.0 FPS Stopped Idle Across All 7 Views (`looper_view.js`, `transport.js`):** stopped the Looper view's idle 62 fps animation loop (`62.3 → 0 fps`) and eliminated periodic stopped-state Transport status-poll wakes (`2 fps / 4 wakes → 0 fps / 0 wakes` across all 7 views on Chromium & WebKit).
- **Major DSP, Analysis & Session RAM/CPU Speedups (`core/dsp.py`, `core/safeio.py`, `core/gz.py`, `ears/*.py`, `studio/*.py`, `session/*.py`):**
  - Optimized `dsp.true_peak()` **9.8× faster** (`3.43 s → 0.35 s`, RAM `+279 → +5–6 MB`, bit-identical) and wired it into `compare.py` (**30× faster**, `3.6 s → 0.12 s`).
  - Streamed `safeio.py` XML read-back (`9.0 s / +3.7 GB → 2.7 s / +18 MB` on large sets), halved `gz.py` peak RAM (`589 → 296 MB`), and wired lossless `float32` loading across `ears/` (`sections −460 MB`, `spectrogram −360 MB`, `measure −274 MB`, `key −231 MB`), `session/` (`render`, `cliplevel`, `groove`), and `studio/` (`audio_to_midi` **`954 MB → 42 MB`**, `dehiss` `466 → 339 MB`, `vocalign` `116 → 32 MB`, `tune` `32 → 11 MB`).
- **macOS 12.7.6 / Safari 15.6 Completeness (`app.css`, `server.py`, `daw.py`, `daw_stems.py`):** added complete `@supports not (container-type: inline-size)` fallbacks for all 13 remaining `@container` rules plus solid Safari 15.6 backgrounds on 14 glass popovers; preserved `Vary: User-Agent, Accept-Encoding` on 200 and 304 responses (`merge_vary()`), passed request headers explicitly to `daw.handle_get()`, and added a 45-minute stem-separation watchdog + `POST /api/daw/stems/cancel`.
- **HypnoDAW Brand Alignment & Wiki Updates (`wiki/articles/*.html`, `ui.py`, `setup.js`, `setup.py`, `teacher.py`):** renamed 273+ remaining `"HypnoMix Studio"` references in wiki articles, UI, Setup, and Teacher to **HypnoDAW** and documented the new `hypnomix live` safety guards.

### Fixed
- **macOS ARM64 DMG `codesign` & Clean `SIGTERM` Quit (`packaging/mac/build_dmg.sh`, `packaging/windows/build.ps1`, `macapp/Hypnomix.swift`):** stripped `._*` AppleDouble / `.DS_Store` / `__MACOSX` entries with `COPYFILE_DISABLE=1` before signing and asserted zero AppleDouble entries inside `_CodeSignature/CodeResources`, fixing `codesign --verify` after APFS copies; fixed `Hypnomix.swift` `SIGTERM` modal dismissal (`forceTerminate()`) and `stopServer` synchronous-reply hang.
- **Cross-DAW Importers & Filler Timeline Trimming (`als2ardour.py`, `als.py`, `ardour.py`, `reaper.py`, `importer.py`, `import_dawproject.py`, `import_logic.py`, `import_band.py`, `smooth.py`, `automation.py`):** trimmed session end range cleanly at the musical song end instead of extending to unused take-lane filler clips (`329.4 s → 8.0 s` while preserving filler clips after the Filler marker); fixed 100B-loop REAPER `ISBUS` hangs, A↔B bus feedback loops, damaged DAWproject/`.band` zip members, truncated Logic plists, missing `PointeeId`/`BeatTime` fields, and damaged `.ardour` XML reporting (`ProjectReadError`).
- **DAW Editing, Review, Assistant, Emulator & Mixer Polish (`arrange.js`, `automation.js`, `mixer.js`, `clips.js`, `regions.js`, `pianoroll.js`, `review.js`, `assistant.js`, `tune_align.js`, `themes.js`, `emulator.js`):** fixed 31 editing bugs (bar-anchored odd-meter & 2/4/8-bar snap, multi-clip Nudge in 1 undo step, Escape/pointercancel drag rollback, filtered/folded Mixer strip reorder, distinct Reverb/Delay sends, chord-preserving Piano Roll moves); isolated Review A/B audio players with 1-click rebuild, live Apply All progress bar respecting rejected/noted items, Assistant scroll-hold & `"■ Stop"` button, and Emulator `#themePopover` layout-color banner with 1-click `"Switch Layout to HypnoDAW Native"`.
- **Auto-Updater, Live Help Security & Windows Reliability (`update.py`, `updates.js`, `remote_support.py`, `launcher.pyw`, `sign_sums.py`, `tools/fasttest.py`, `core/atomic.py`):** fixed trailing-zero semver update loops (`2.1` vs `2.1.0`), access-code update reload, single-poll download drops, Live Help same-origin redirect token protection + 401/410 stop + 413 trimmed diagnostics retry, Windows double-click launch race, Windows Defender atomic rename retries, and isolated per-group Windows `NUMBA_CACHE_DIR` in CI.
- **Studio, Session, Live, REAPER, Logic, Engineer & Store Hardening (`hypnomix/{studio,session,live,reaper,logic,engineer,store,ardour,cli,install}`):** fixed 150+ crash, hang, cycle, NaN, zero-BPM, non-atomic write, and subprocess timeout bugs across 90 Python modules (including Rubber Band timeouts, REAPER 2 s crash detection instead of 600 s hang, Live duplicate-track/Master/restore-rollback safeguards, silent-mix no-boost guard, streamed Store archive hashing, and Logic MCP reader-thread shutdown).

## [2.0.6] - 2026-12-16

Major cross-OS speed, Ableton 12 import accuracy, DAW layout toolbar unification, macOS 12.7.6 Monterey Safari 15.6 compatibility, and 300+ stability fixes across HypnoDAW, HypnoMix, DSP plugins, and importers.

### Added
- **Unified Deduplicated HypnoDAW App Bar Across All 6 DAW Layout Modes (`emulator.js`, `layout_mode.js`, `emulator.css`, `app.js`):** every DAW layout (`ableton`, `logic`, `pt`, `gb`, `fl`, `reaper`) now displays a single clean HypnoDAW topbar showing only the views and controls not already provided by that layout's own bar, grouping secondary menus (`Create ▾`, `View ▾`, `Options ▾`) into a `More ▾` folder while keeping `Edit ▾`, `Help ▾`, `✦ Scan`, `Theme`, `Zoom`, and `Assistant ▾` one click away with zero clipping at 1024×768–1440×900.
- **Native `.ardour` File Association on macOS & Windows (`Hypnomix.swift`, `packaging/mac/document-types.xml`, `packaging/windows/hypnomix.iss`, `launcher.pyw`):** double-clicking a `.ardour` session in Finder/Explorer or running `open -a Hypnomix.app session.ardour` opens directly in HypnoDAW with an unsaved-changes guard.
- **24-Hour Live Help Mode & Start-Screen Landing (`remote_support.py`, `app.js`, `server.py`):** opt-in 24-hour Live Help streaming with automatic boot resume, an in-place status dialog that preserves typed notes across polls, a clickable status-bar pill, and a clean Start screen (`Import`, `Open Project`, `New Project`) on launch.
- **Smooth Import Progress Bar & Actionable Apply All Diagnostics (`app.js`, `review.js`, `dawreview.py`):** smooth monotonic progress bar resilient to temporary poll blips, explicit `#rvApplyWhy` explanation whenever **Apply All** has 0 eligible fixes, a dedicated red `silent_warning` banner for silent bounces, and clear A/B playback error toasts.

### Changed & Improved (Performance)
- **True 0 FPS Idle CPU Across the Entire DAW (`transport.js`, `devices.js`, `crt_meters.js`, `stock_visualizers.js`, `dj_hardware.js`, `master_analyzer.js`, `cpu_meter.js`):** paused all 60 fps animation loops when stopped, folded, hidden, or behind the Start screen (with automatic wake on live input/playback/edits and a 30 fps fallback on slow CPUs).
- **macOS 12.7.6 Intel Mega-Speedups (`engine_addon.py`, `als2ardour.py`, `daw.py`, `daw_ai_audio.py`, `daw_palette.py`, `scan_project.py`, `ab.py`):**
  - Cached `_is_rosetta()` (`207.6 ms → 0.4 ms` per `/api/daw/state` poll).
  - Parallelized `rubberband` time-stretching across bounded worker threads (`3.5×` faster, bit-identical output) and skipped stretching unused take-lane filler clips.
  - Added server-side cached pre-stripped Safari 15 `bundle.css` (`0.02 ms`/req, `Vary: User-Agent`, eliminating both the 320 ms client strip and the second 1.29 MB fetch on macOS 12.7.6).
  - Lazy-loaded heavy ML libraries in `daw_ai_audio.py`, cached system plug-in scans for 20 s in `daw_palette.py`, capped parallel Review stem renders to 2 tracks on ≤8 GB Macs, vectorized MIDI bar feature extraction `19×` faster, and cut 80-track Mixer view switches by `>2.4×` (Chromium `~228 → ~85 ms`, WebKit `~992 → ~416 ms`).
  - **Audio Analysis & Review Scan Speedup (`hypnomix/ears/`):** chunked K-weighted loudness, parallel `ffmpeg` analysis, float32 section/spectrogram pipelines, and vectorized punch/naturalness/MIDI analysis cut 10-minute stereo analysis from `51 s → 14.7 s` (`measure.py`, RAM `4.8 → ~2 GB`), `38.6 s → 7.8 s` (`punch.py`), `32.5 s → 6.5 s` (`spectrogram.py`), `20.8 s → 11.6 s` (`sections.py`), and halved per-stem peak RAM (`stems.py`).

### Fixed
- **Ableton Live 12 Variable-Tempo Multi-WarpMarker Import (`als2ardour.py`, `importer.py`):** piecewise-linear `warp_interp` + `warp_span_metrics` reduced multi-tempo clip timing drift from `17.64 s` to `<0.02 ms`, propagated soloed-track group/return bus audibility (`Writer._propagate_solo`) across Ableton/REAPER/Logic/DAWproject imports so soloed tracks inside groups never load with a silent Master, and handled degenerate warp markers cleanly.
- **macOS 12.7.6 / Safari 15.6 Transparent Hover Tooltips & Popovers (`index.html`, `daw.py`, `app.css`, all feature CSS):** eliminated the Safari 15.6 `color-mix()` + `var()` cascade bug that turned tooltips, hover menus, and cards transparent across 109+ UI selectors; fixed 92+ WCAG contrast issues across Light, Paper, and Session Classic themes, raised undersized controls to `≥18 px`, and unified popover/modal/tooltip z-index stacking.
- **Popup AI Assistant Minimize & Emulator Theme/Zoom Pickers (`app.css`, `app.js`, `themes.js`):** fixed the floating AI Assistant painting over the Start screen and refusing to minimize on load, fixed `#emuBtnTheme`/`#emuBtnZoom` immediately closing their popovers in all 6 DAW layouts, and clamped dynamic top-bar menus (`Assistant ▾`, `View ▾`, `File ▾`) on-screen at every zoom up to 130%.
- **Modular Rack, Lua DSP, JSFX, MIDI/MPE, Creative Modes & Studio Tools (`modular_rack.js`, `modular_audio.js`, `hypnomix_dubstep.lua`, `hypnomix_genre.lua`, `reaper/jsfx/`, `remix_mode.js`, `dj.js`, `chord_track.js`, `looper_view.css`, `strip_silence.js`, `vca_gang.js`, `export_dialog.js`, `mpe_synth.js`, `launch_modes.js`, `shortcuts.js`, `mcp.js`, `live.js`):** fixed Modular Rack UI↔engine unit conversion + wired Octave/Decay/Ping-Pong + debounced reverb IR rebuilds; fixed Dubstep Lua 96 kHz buffers & NaN DC lockup; fixed Remix Mode exponential re-copying (`4/8/16 → 4/4/4`); fixed Strip Silence cuts reaching the real engine; fixed Glissando page freeze, stuck Gate/Repeat pads, `AbletonOSC` Windows UDP drops & `/live/api/reload` crash, and 200+ edge-case crashes across `daw/`, `workflow/`, `create/`, and `app/`.

## [2.0.5] - 2026-12-15

Stability, heavy-session performance, and cross-OS (macOS 12.7.6 Intel Monterey, Apple Silicon, Windows 10/11) reliability release.

### Fixed
- **80-track / 400-clip UI performance (`arrange.js`, `mixer.js`, `assistant.js`, `store.js`):** cached canvas text measurements with binary-search truncation (`measureTextWidth`/`fitClipLabel`), cached `--mono` fonts in `readColors()`, batched `drawRealWave()` fills, removed per-note `clientWidth` layout reads, added zero-alloc fast paths in `HX.preview`, batched `ResizeObserver` name fitting in Mixer strips, and switched large clip selections + unknown track lookups to `Set`-backed O(1) caches.
- **Engine polling & plugin editor reliability (`live.js`, `mcp.js`, `devices.js`):** added generation tokens to `tick`, `refreshLoop`, and `devLoop` so reconnects/visibility changes never spawn duplicate polling loops; raised `plugin_editor_open` timeout to 20 s with `plugin_editor_state` recovery on abort.
- **macOS 12.7.6 Monterey & Apple Silicon compatibility (`Hypnomix.swift`, `build_dmg.sh`, `app.css`, `settings.css`, `modular_plugin.css`, `gain_staging.css`):** fixed main-window `isReleasedWhenClosed = false` + `applicationShouldHandleReopen` and double-quit hang; exported `MACOSX_DEPLOYMENT_TARGET=12.0` before wheel installs; pre-synced bundled Lua DSP scripts before `codesign` (never mutating signed `.app` bundles at runtime); fixed Safari 15.6 unitless SVG `r` rules, undefined CSS tokens (`--topbar-h`, `--err`, `--ac`, `--ln0`), and modal/context-menu/tooltip `z-index` layering.
- **Windows 10/11 reliability & installer hardening (`launcher.pyw`, `hypnomix.iss`, `build.ps1`, `update.py`, `daw.py`, `daw_audio.py`, `measure.py`, `installers.yml`):** verified PID image path via `QueryFullProcessImageNameW` before `taskkill`; added `MinVersion=10.0.17763` and `CloseApplications=force`; added Windows Defender rename retry in auto-updater and `taskkill /T /F` process-tree cleanup; added Windows symlink fallback in External Projects; fixed Windows `use_au` / `PortAudio` defaults and `ffmpeg` `no_window_kwargs`; enabled Windows CLI crash smoke test in CI.
- **Review, Settings, Stems, Step Sequencer, Piano Roll, Looper & Remote Support (`review.js`, `settings.js`, `stem_import.py`, `daw_stems.py`, `step_sequencer.js`, `pianoroll.js`, `looper_view.js`, `remote_support.py`, `store.js`, `core/tools.py`):** fixed `applyLive`/`undoLive` `ReferenceError` and Safari 15.6 `playAB()` `InvalidStateError`; fixed Settings Cue Volume fraction-to-dB conversion and `1/32` Launch Quantization; fixed headless stem-import pipe deadlock and `SystemExit` stuck jobs; fixed Step Sequencer printed MIDI note schema, Piano Roll right-to-left velocity ramp, Looper hold-to-delete countdown ring, atomic Remote Support hotfix rollback, CSP inline handler in Store, and non-dict `ffprobe` fallback.
- **Release & CI gates (`tests.yml`, `installers.yml`, `publish-release.yml`, `test_daw_heavy_load_stress_browser.py`, `test_daw_engine_plugin_soak.py`):** added 80-track/400-clip Playwright performance gate and live engine plugin-editor soak test; hardened `installers.yml` against overwriting published releases and verified all 6 stable-named installers + signed `SHA256SUMS.txt` in `publish-release.yml`.

## [2.0.4] - 2026-12-14

Feature & supportability release adding opt-in **Remote Support** (Tier 1 read-only diagnostics + Tier 2 Ed25519-signed remote hotfixes with 1-click approval and revert).

### Added
- **Help → Remote Support… (`remote_support.py`, `daw.py`, `index.html`, `app.js`, `Hypnomix.swift`, `tools/support_cli.py`):** opt-in 15-minute remote support session with a one-time 6-character pairing code (`HX-XXX-XXX`) backed by `hypnodaw.bradfieldenterprises.org/api/support/*`.
  - **Tier 1 (Read-Only Diagnostics):** uploads secret-scrubbed engine state/logs, macOS CoreAudio device list, bundled backend arch check, sanitized `daw.json`, and latest crash excerpt.
  - **Tier 2 (Ed25519-Signed Hotfixes):** verifies incoming hotfixes against the bundled Ed25519 publisher public key + SHA-256 + strict package-path allowlist, requires explicit user click (**Apply Hotfix** / **Decline**), backs up originals under `~/.hypnomix/hotfix-backups/`, and provides **1-click Revert Last Hotfix**.

### Fixed
- **AI Assistant with a Google Gemini key (`chat.py`):** Gemini now defaults to `gemini-flash-latest`. Setup saves the key but not a model, and the old default (`gemini-2.5-pro`) is refused for new Google keys, so the Assistant didn't answer after Setup.
- **Release and the Gemini Listener without Homebrew (`core/tools.py`, `critique.py`, `release.py`, `drum_kit.py`, `als2ardour.py`):** the app bundles ffmpeg but not ffprobe, so on a computer without Homebrew `hypnomix release` refused to run and the Listener failed. File length, sample rate and cover size are now read with ffprobe when it's installed, or from `ffmpeg -i` when it isn't.
- **Automix (`automix.py`):** pointing it at a folder that doesn't exist gives a plain message instead of a crash report.

## [2.0.3] - 2026-12-13

Hotfix release fixing automatic recovery out of the silent Dummy backend when selecting a real CoreAudio output (e.g. `Built-in Output` on Intel Macs).

### Fixed
- **Dummy Backend → CoreAudio Recovery (`daw.py`):** prevented `audio_live_swap()` from sending real CoreAudio device names (like `Built-in Output`) to an engine that fell back to `None (Dummy)` (which previously threw `No output device named 'Built-in Output' (available: Silence, Sine Wave, ...)` and blocked restarting onto CoreAudio); `POST /api/daw/audio` now automatically restarts the engine out of Dummy fallback onto CoreAudio when there are no unsaved edits, or prompts for **Apply & Restart Engine** when unsaved changes exist.

## [2.0.2] - 2026-12-13

Emergency hotfix release fixing macOS project file browsing (`.band`, `.als`, `.logicx`, `.rpp`, `.dawproject`, `.mid`, `.ardour`) and Intel Mac 3.5mm headphone output playback.

### Fixed
- **macOS Browse / Open Button for DAW Projects (`Hypnomix.swift`, `picker.py`, `daw.py`, `server.py`, `app.js`):** enabled `canChooseDirectories = true` alongside `canChooseFiles = true` and `treatsFilePackagesAsDirectories = false` across native `NSOpenPanel` and AppKit fallback pickers, removed broken macOS `of type` UTI / `<input accept>` filters that greyed out `.band`, `.als`, `.rpp`, `.dawproject`, and `.ardour` files, added `.band`/`.mid` to native drop handling, and routed `File → Open` on importable projects straight into `HX.importProject`.
- **Intel Mac 3.5mm Headphone Output Playback (`daw_audio.py`, `daw.py`):** added a lightweight macOS default-output watcher so plugging or unplugging 3.5mm headphones automatically live-swaps CoreAudio output when Studio Output Device is `Default`, and added automatic native-sample-rate (`44.1 kHz` / `512` buffer) fallback when CoreAudio rejects `48 kHz` during engine startup or live device swaps.

## [2.0.1] - 2026-12-13

Hotfix release resolving native VST3 plugin activation & Master Listen freezes across **HypnoMaster**, **HypnoChannel**, **HypnoVocal**, **HypnoBalance**, **HypnoHarmony**, and **The Hypnotizer**, plus HypnoDAW UI device-activation re-entrancy guards.

### Fixed
- **HypnoMaster & Hypno Suite VST3 Audio-Thread Deadlock (`clap-wrapper` `tail_changed()`):** patched `ClapAsVst3::tail_changed()` so tail updates never synchronously call `IComponentHandler::restartComponent(kLatencyChanged)` from the real-time audio thread (which previously forced the engine's disk-streaming butler thread into mid-playback `deactivate(); activate()` loops when activating `HypnoMaster`, finishing **Master Listen**, or adjusting release/decay on multi-track sessions).
- **Safe `pl_activate()` State Preservation (HypnoRack & The Hypnotizer):** preserved the live lock-free SPSC GUI queue (`gui_q`) and avoided zeroing active analyzer/queue structs across same-sample-rate reactivations so activating a plugin while its editor window is open cannot corrupt main-thread telemetry reads.
- **Native macOS `WKWebView` Telemetry Backpressure:** guarded the 30 Hz `NSTimer` `evaluateJavaScript` telemetry loop in `hr_gui_macos.mm` with an in-flight completion latch and closing check to prevent unbounded WebContent IPC pile-up during heavy multi-track playback.
- **HypnoDAW Device Rack Power & Native Editor Re-Entrancy Guards (`devices.js`):** added per-device `_editor.busy` and `_onBusy` guards on native plugin editor open/close and power-toggle clicks so rapid clicks cannot stack overlapping `plugin_editor_open` / `plugin_set_enabled` engine calls.

## [2.0.0] - 2026-12-13

`2.0.0` is a major milestone release adding a full Song Remixer (Remix Mode), Universal Right-Click "Ask AI About Selection", File Menu `Open Recent` & `Autosaved & Recovery Sessions` (macOS native + in-app), Mixer Console Instant Role Filter Pills, HypnoBass Dubstep Mode + Push 3 Remote Controls, The Hypnotizer DJ Dubstep Audio FX, Polyrhythmic Step Sequencer, Loudness-Matched Reference Track A/B Deck, Master Analyzer & Loudness Studio, Chromatic Tuner & Signal Generator, Delay & Reverb BPM Calculator, Arrangement Sections Track, VCA Faders & Gain Staging, MIDI Humanize & Strum, Mix Notes, Track Freeze Manager, Strip Silence, Streaming Loudness & File-Size Preview Export, 13-theme WCAG contrast polish, uniform button corners across every DAW layout, and a broader real-browser CI suite (continuing to bundle **Engine `0.6.0`**).

### Added
- **Bon Iver Workshop Presets & Live Clip/Loop → 16-Pad Push 3 Sampler Instrument (`hypnomix/create/pad_sampler.py`, `slice_midi.js`, `looper_view.js`):** right-click any audio clip or click **Slice → Pads** in the Live Looper to slice audio into a record-armed 16-pad `HypnoMix Sampler` track (`C1–D#2`) with 6 signature sampler flavors (*OP-1 Varispeed, Messina Pads, Cavern Delay, Broken Tape, Micro-Stutter, Clean Chops*) and instant Push 3 pad mode; added 6 Bon Iver Workshop presets across `chop`, `degrade`, and `granulate`.
- **191+ Track Arrange Viewport-Capped Scroll & Chord-Aware Harmonic-Gravity Vocal Tuning:** capped Arrange View's lane canvas backing store to the visible viewport (`~8 MB` vs `~278 MB` on 191-track Retina sessions) with `content-visibility: auto` headers for silky 60fps vertical scrolling; upgraded Tune & Align with chord-tone harmonic gravity, half-step collision guards, and plain-English review callouts.
- **File Menu `Open Recent` & `Autosaved & Recovery Sessions` (macOS Native + In-App) & Crash-Safe Session Sync:** added live-updating `Open Recent` and `Autosaved & Recovery Sessions` menus to both the native macOS `File` menu bar (`Hypnomix.swift`) and the in-app `File ▾` dropdown, scanning `~/Music/HypnoMix/` and `daw.json` for recent sets, `.pending` crash-recovery files, `.ardour.bak`/`.autosave.ardour` autosaves, and snapshots with 12-hour timestamps and safe non-destructive restore (`POST /api/daw/recovery-restore`); `session_save_as` and snapshot switches now immediately persist `last` & `recent` in `daw.json`; added a `track_add_send` MIDI↔Audio media-type guard to prevent engine crashes.
- **Mixer Console Instant Role Filter Pills & Arrange Clear-Filter Pill:** added compact 1-click `All | Vox | Drums | Bass | Gtr | Keys | Bus` filter pills in the Mixer toolbar (and `⇧⌘P` Command Palette) with an automatic Arrange active-filter clear badge (`Filter: Vox ×`) and automatic reset on session switch.
- **Export Dialog Live Output Size Preview (`⇧⌘R`):** displays live estimated output size across WAV/FLAC/MP3, mono/stereo, sample rate, bit depth, tail seconds, and multi-track stem counts.
- **Idle CPU & Battery Optimization:** eliminated idle 60fps `requestAnimationFrame` loops in Chromatic Tuner and Master Analyzer when stopped/inactive (waking cleanly on `meter-frame`, transport, resize, and theme changes) and RAF-coalesced Gain Staging repaints.
- **HypnoBass Dubstep Mode & Native Push 3 Remote Controls:** added 27 Dubstep Mode parameters (`120` total, 100% backwards-compatible) with 7 bass modes (*Brostep Growl, Trench Riddim, Tearout Gun, Colour Bass, Neuro Reese, Deep 140, Live Morph*), beat-quantized Feel Lock, 10 MSEG wobble curves, multiband distortion, Hilbert Bode frequency shifter, Riddim Room & Crystal Colour Bass resonator, MIDI Auto-Express for standard non-MPE tracks, 6-bank `CLAP_EXT_REMOTE_CONTROLS` Push 3 mapping, a 2-tab flagship UI (`DUBSTEP / PUSH 3` | `FULL SYNTH`), `177` synth presets, and `25` DJ FX chains.
- **The Hypnotizer DJ Dubstep Audio FX (Cross-Version Parity):** added 7 parameters (`47` total, bit-exact default bypass) introducing a 6-style DJ Dubstep Audio FX deck (*Classic LP, Vowel Yoi, Riddim Comb, Tearout Shift, Neuro Notch, Colour Chord*) with 6 MSEG wobble curves, Feel Lock, 8-stage TPT Disperser, Hilbert Bode Metal Shift, Yoi SR Crush, phase-coherent 3-band LR4 OTT preserving mono `<135 Hz` kick+sub, 2-page Push 3 Remote Controls, and 4 new DJ presets — synced across the native CLAP/VST3/AU plugin, Max for Live device (`The Hypnotizer.amxd`), and Web Portal.
- **MIDI Humanize, Strum & Scale-Snap (`Options ▾ → MIDI Humanize, Strum & Scale…` · `⌥⇧Z`):** micro-timing & velocity humanization, up/down guitar & piano chord strumming, 1-click Song Key & Scale quantize, Staccato/Legato gate shaping, and `-1/+1` octave transpose — all 1-step undoable and directly accessible from the MIDI clip right-click menu.
- **Gain Staging & Headroom Assistant (`Options ▾ → Gain Staging & Headroom…` · `⌥⇧W`):** live per-track peak & fader headroom bars against `-6 dB / -12 dB / -18 dB` targets, hot/quiet track flags, per-track `-3/+3 dB` trims, and 1-click proportional mix-preserving headroom trim (`All -3 dB`, `Balance to Target`, `Zero All`) in one undoable `HX.commit` step.
- **Tap Tempo & Metronome Pattern Studio (`Options ▾ → Tap Tempo & Metronome Studio…` · `⌥⇧J`):** tactile tap-tempo pad with live jitter readout (`±ms`), ½×/2× time buttons, lookahead-scheduled WebAudio click audition (Woodblock / Studio Beep / Soft Rim across 4/4, 3/4, 6/8, 5/4, 7/8 and 1/4–1/8T subdivisions), and explicit **Apply BPM**.
- **Chord Pads & Progression Builder (`Options ▾ → Chord Pads & Progression Builder…` · `⌥⇧C`):** 8 key-locked tactile chord pads with live warm WebAudio audition, Triad/7th/9th/Open Spread voicings, 1-click hit progression presets, and 1-click **Insert to MIDI Track**.
- **Universal Right-Click "Ask AI About Selection" (`ask_ai_selection.js`):** right-click any clip, multi-clip selection, highlighted timeline section, track header, or mixer channel strip and pick **`✦ Ask AI…`** to open a context-aware prompt modal with tailored quick ideas and dispatch edits straight to the bottom AI Assistant.
- **Remix Mode (`Remix` in the top bar · `⌘8`):** full Song Remixer studio with Step-1 Song Cleanup & Track Audit, Per-Track Override Table & Inline Rename, 3-tier Speed & Quality modes (`Fast · Live` / `Medium · Studio` / `Slow · Deep Craft`) plus an optional Extreme End-to-End Mix & Master pass, Sample-Flip Only vs. Hybrid vs. Full Generative policies, granular Allowed New Instrument toggles, Non-Destructive Editable Tracks copy (`region_copy_to_bbt`, zero shared-bus bleed) + real editable MIDI companion instruments (`HypnoBass` / `HypnoMix Synth`), Companion Balance (`Tucked` / `Balanced` / `Replace`), Custom Vibe Direction + Reference Track steering, **8 Selective Structure-Aware DJ & Transition FX** (Washout Riser, LP/HP Filter Sweep, Stutter Gate Fill, Tape Brake Stop, Dub Delay Throws, Breakdown Shimmer, Drop Drive Swell, DJ Wobble Fill — applied strictly inside scheduled build-ups, breakdowns & turnarounds with hard dry cuts on drops), parallel multi-core sample-flip DSP, 16-pad Drum Rack kit auto-load, Remix A/B compare, side-by-side stacking (`Remix #1, #2, #3…`), and bar-exact Session View scene slicing.
- **Ultra-Condensed Mixer Bus Knobs & Always-Available `A REV` / `B DLY` Sends:** collapsed each mixer send onto a single compact row and compacted Master's `Solo | Mono | Dim` monitor strip to double fader height while keeping 0 dB unity alignment razor-flat across every track, return, and Master; sessions with no Return buses yet still display ready-to-use virtual `A REV` and `B DLY` knobs that lazily create the Reverb/Delay return bus, plugin, and send on first drag.
- **Send & Sidechain Routing Matrix (`Options ▾ → Send & Sidechain Matrix…` · `⌥⇧Y`):** compact console grid of Track → Return sends with undoable dB sliders, Pre/Post fader toggles, 1-click Sidechain Ducking presets (`Kick → Bass`, `Vocal → Keys`, `Vocal → Reverb`), and batch `All Post-Fader` / `Reset Sends`.
- **Session Diagnostics & Latency Manager (`Options ▾ → Session Diagnostics & Latency…` · `⌥⇧I`):** live per-track overview of clip counts, active/bypassed plugins, latency (ms/samples), solo/mute hygiene, sortable track table, and 1-click Low-Latency Mode & Clear Solos actions.
- **Modular Rack as a Standard Plug-in + Compact Eurorack Layout + Top-Bar `Remix` Tab:** Modular Rack is now a standard built-in instrument plug-in (accessible from Library → Instruments, Device Picker, `Tools ▾`, and `Create ▾`) that opens full-screen with compact modules showing both main rows at once and can be dragged down (or toggled) to dock in the lower half of the screen. The top bar now reserves `Remix` (`⌘8`) in its place.
- **Polyrhythmic Step Sequencer (`Steps` in the status bar · `⌥⇧Q`):** tactile 8-row drum & synth pattern grid with
  per-row polyrhythmic step lengths (4–32 steps), per-step Velocity, Probability (%), and Ratchet (1×/2×/3×/4×),
  per-row Euclidean rhythm generator, Swing, 8 genre presets, zero-latency WebAudio drum preview, and 1-click
  **Print to MIDI Clip**.
- **Reference Track A/B Deck (`Options ▾ → Reference Track A/B Deck…` · `⌥⇧R`):** load up to 4 local reference tracks
  (or built-in Pink Noise tonal calibration), auto-match loudness to target LUFS, instant-toggle Mix ↔ Reference
  (automatically muting the mix while auditioning the reference), store and jump between 4 section cue points
  (Intro / Verse / Chorus / Drop), and view a live Reference FFT Spectrum.
- **Master Analyzer & Loudness Studio (`Options ▾ → Master Analyzer & Loudness Studio…` · `⌥⇧M`):** real-time
  48-band log-frequency spectrum with genre tonal target curves (Modern Pop, EDM/Club, Hip-Hop/Trap, Modern Rock,
  Acoustic/Jazz, Pink Noise), Lissajous stereo vectorscope (M/S field), phase correlation bar, Momentary/Short-Term/True-Peak
  KPIs, Freeze/Reset, and a 60-second rolling LUFS history graph.
- **Chromatic Tuner & Calibration Signal Generator (`Options ▾ → Chromatic Tuner & Signal Generator…` · `⌥⇧U`):**
  sub-cent YIN pitch detector supporting 44.1 / 48 / 96 kHz down to low bass E1, A4 calibration (432–444 Hz),
  Guitar/Drop-D/Bass/Ukulele reference string auditioning, and a click-free safety-limited (-6 dBFS max) Sine / Pink /
  White noise generator.
- **Delay, Reverb & Pitch-BPM Sync Calculator (`Options ▾ → Delay & Reverb BPM Calculator…` · `⌥⇧D`):** live-synced
  to the session tempo with 1-click copyable Straight, Dotted, and Triplet ms & Hz LFO values, tempo-locked reverb
  pre-delay/decay presets, and a Sample Pitch ↔ BPM stretch converter.
- **Camelot Wheel & Harmonic Compass (`Options ▾ → Camelot Wheel & Harmonic Compass…` · `⌥⇧K`):** interactive 24-key
  SVG harmonic mixing wheel highlighting Energy Up (+1), Energy Down (-1), Relative Major/Minor, and Energy Boost (+2)
  transitions, with 1-click WebAudio diatonic chord auditioning and Sync to Song Key.
- **Arrangement Sections Track (`⌥⇧A`) & Timeline Right-Click Section / Scene Capture:** color-coded song structure bar
  (Intro, Verse, Pre-Chorus, Chorus, Bridge, Outro) with song templates, bar-accurate playhead jump & auto-loop, section
  reorder/duplicate tools, and timeline-range right-click to **Create & Name Song Section** or **Add Range to Session
  View Scene** in one click.
- **BPM Speed Trainer & Practice Loop (`Options ▾ → BPM Speed Trainer…` · `⌥⇧B`):** gradually ramp session tempo from a
  starting percentage (e.g. 60%) to 100% by configurable step increments every N loops for nailing tight takes.
- **Mix Snapshots A/B/C/D (`Options ▾ → Mix Snapshots A/B/C/D…` · `⌥⇧X`):** store and instantly recall up to 4
  complete mixer states (Faders, Pan, Mute/Solo with scope toggles) as a single ⌘Z-undoable commit with live track diff
  and max dB delta readouts.
- **Interactive Frequency & EQ Reference (`Options ▾ → Frequency & EQ Reference…` · `⌥⇧E`):** visual 7-band mixing
  frequency chart with per-instrument EQ cheat sheets (Vocals, Kick & Bass, Drums, Guitars/Keys, Master Bus) and
  click-free band-pass pink-noise auditioning.
- **Monitor Translation & Mono Check (`Options ▾ → Monitor Translation & Mono…` · `⌥⇧L`):** 1-click Master Mono Sum and
  Studio Dim (`-12 / -18 / -24 dB`) wired to `HX.cueMon`, plus 6 real-world speaker translation profiles (Flat Studio,
  Laptop, Phone, Car Stereo, Club Sub, Small Single-Cone Cube) with live log-frequency response curves, translation
  checklists, and click-free calibration audition.
- **Review User-Edit Protection:** any manual mix or plugin adjustment you make after applying a review is automatically
  tracked and protected — subsequent reviews never overwrite your manual changes via default **Apply All**, instead
  showing a clear protection banner asking whether to **Allow AI Override** or **Keep My Edits**.
- **VCA Faders & Gain Staging (`⌥⇧G`):** 4-bank VCA fader desk (Drums, Bass, Vocals, Synths) with auto-assignment,
  1-click -6 dB Mix Headroom Trim, pre-VCA mute preservation, and undoable level edits.
- **Mix Notes & Timestamped Markers (`⌥⇧N`), Track Freeze Manager (`⌥⇧F`) & Track Auto-Organizer (`⌥⇧O`):** persistent
  revision checklists that jump the playhead to exact bars/beats, per-track recall notepads, centralized undoable
  Track Freeze, and 1-click Auto-Color by Role + Clear Solos / Unmute All / Disarm All session hygiene.
- **Strip Silence & Dynamic Split (`⌃X` or Command Palette):** analyze selected audio clips with live waveform
  threshold preview, adjustable Threshold (dB), Min Silence (ms), Pre/Post Pad (ms), Min Clip Length, and Auto Fade
  In/Out (beats), advancing each kept slice's source offset cleanly.
- **Streaming Loudness Targets & Release Metadata in Export Audio (`⇧⌘R`):** master exports now support ITU-R BS.1770
  K-weighted loudness targets (`-14 LUFS` streaming, `-16 LUFS` podcast/streaming, `-9 LUFS` Club/EDM, `-23 LUFS`
  Broadcast) with a 4× oversampled true-peak ceiling guard (`-1.0 / -0.5 / -0.1 dBTP`), plus optional release metadata
  tagging (Title, Artist, Album, BPM, Key, ISRC).
- **Expanded Real-Browser & Static CI Pipeline:** added permanent Playwright Chromium gates for all 13 themes' WCAG
  contrast (`test_theme_contrast_browser.py`), button corner consistency across all 7 DAW layouts
  (`test_button_corners.py`), Step Sequencer / Reference Deck / Strip Silence (`test_step_sequencer_browser.py`),
  Arrangement Sections / VCA / Mix Notes (`test_arranger_vca_notes_browser.py`), Chromatic Tuner & Signal Generator
  (`test_tuner_gen_browser.py`), Master Analyzer (`test_master_analyzer_browser.py`), Delay/Reverb BPM Calculator
  (`test_tempo_calc_browser.py`), full 7-view × 8-menu `elementFromPoint` hit-testing (`test_full_app_7views_8menus_browser.py`),
  Review User-Edit Protection (`test_review_user_edit_protection_browser.py`), interactive menu/modal/DOM hygiene
  (`test_interactive_controls_ci_v180.py`), and Node JS syntax + Option+Shift shortcut collision detection
  (`test_shortcuts_and_js_hygiene.py`).

### Changed
- Tune & Align: playing the same preview again (switching Original/Tuned, replaying a note) answers at once from
  the last render instead of rendering it again; any change to the notes, the span, the options or the file renders anew.
- Faster releases: the release commit is tested on a `release/X.Y.Z` branch before it is tagged (`tools/release_preflight.sh`,
  which also runs the browser layout tests with Playwright's own Chromium as CI does: `tools/browser_ci_check.py`). Tag
  pushes and Dependabot branch pushes no longer run the tests, a commit that already passed is not tested again, and the
  release gate accepts any successful test run for the tag's commit. Python 3.9 on the Mac runs nightly only. Dependabot
  groups its updates into one pull request per week per ecosystem. The light Mac jobs can run on our own Mac (`MAC_RUNNER`),
  for pushes only, never for pull requests.

### Fixed
- **13-Theme WCAG Contrast:** fixed low-contrast controls across Light, Paper, Session-Classic, and High-Contrast themes
  (DJ knob On buttons, Looper wheel hub labels, Modular Rack toolbar native-load button, Paper automation/monitor pills,
  and High-Contrast active toolbar & silver Eurorack jack labels).
- Every button has the same rounded corners in every view and DAW layout. Before, several DAW emulator
  layouts drew many buttons square, Demo, Simple, Ask AI and the Assistant's suggestions were pills, and Mute, Solo and
  Arm were round, next to buttons rounded anywhere from 1 to 7 px. Circles drawn on purpose (the Looper's record wheel,
  the microphone button, lights) stay round.
- Mixer track names that do not fit are shortened in the middle, so the end that tells similar tracks apart stays:
  "1-Fly Situation Kit (Stem)" shows as "1-Fly…(Stem)" instead of "1-Fly Si…", the same as the kit next to it, and
  "Harmony 4 CLEAN" keeps its "4 CLEAN". Hover for the whole name; widening the strips shows it again.

## [1.7.0] - 2026-12-12

`1.7.0` adds Tune & Align, a Chord Track and an FX Chain library to Studio, polishes the whole interface, and adds a much
larger set of automatic checks (continuing to bundle **Engine `0.6.0`**).

### Added

- **Tune & Align (Studio):** a pitch and timing editor for vocal clips, from a clip's menu or the Clip tab. It shows every
  sung note against the song's chords, suggests gentle fixes (only notes more than 20 cents out, moved part of the way,
  25 cents at most unless you allow bigger moves; never snapped to a grid), and lets you drag a note up or down for pitch
  or sideways for its start (up to 80 ms), split and join notes, and pull a double's timing halfway toward a guide clip
  ("Align to…"). Original/Tuned A/B keeps the playhead, "Play with mix" hears the fix in the song, "Keep voice character"
  preserves the formants, and Apply writes a new "(tuned)" clip and mutes the original, undone in one step.
- **Chord Track (Studio):** a chord lane above the Arrangement. Start from 12 genre progressions, detect chords from an
  audio clip, or click to add; drag to move or resize, double-click for the picker (root, quality, bass note and an
  in-key chord row), hear each chord as you pick it, transpose the whole track, and step through it with the keyboard.
  "Send to MIDI…" makes a MIDI track with your choice of voicing (smooth voice-leading, close, root position, open) and
  pattern (block, pad, strum, arpeggio, rhythmic comp), with gentle humanise. The Piano Roll shades the chord tones under
  each chord ("Chord tones").
- **FX Chain library (Studio):** six built-in effect chains (vocals, drums, bass, keys, mix bus) and your own, saved from
  any track. Append or Replace on load (one Undo), bypass the loaded chain to compare, edit names, tags and descriptions,
  and export or import chains. Waits for a plug-in scan instead of calling devices missing.
- **Made by HypnoMix in the Store:** our own nine plug-ins in their own section, with HypnoBoard and HypnoHarmony in the
  plug-in catalogue.
- **More free tools:** Unracked, INTERSECT and NeuralNote in the Store; a 4-band Bezier tone EQ ported from Airwindows
  BezEQ4 (MIT); optional multi-instrument audio-to-MIDI through a user-installed MuScriptor; audio-separator 0.49.1 for
  stems.

### Changed

- **Interface polish across Studio:** segmented view tabs and toolbars, a calmer top bar, Simple mode's two toolbars in one
  row on desktop, Mixer strips, Session clip cards, Review, export and other dialogs, the Theme Picker and popover key
  badges; every small control now has a click area of at least 16 pixels.
- **Faster:** entering DJ mode no longer rebuilds its toolbars, view switches only re-measure toolbars whose width changed,
  and a page with no Push controller sends nothing to it on view switches.
- **Sturdier engine link:** batched engine calls share one deadline and report partial results; pausing the engine for a
  Max for Live device waits for the engine's current job and checks the save; very large projects are refused with a plain
  message instead of filling memory; an unknown audio-device rate is no longer taken as 48 kHz.

### Fixed

- Chords sent to a new MIDI track made an empty clip (the engine's answer and note format were misread).
- The Warm Vocal Chain reverb was silently clamped; a narrow device rack cut off the compressor's tabs; several requests
  with odd values crashed with a 500 instead of a plain 400.
- Tune & Align and chord detection could not open a clip after the session was reloaded (the clip's file was known by
  name only); they now find the file in the session's audio folders.
- Scanning a project with two same-named tracks could fail on Windows (both renders were written to one file at once).
- HypnoMaster: turning the Maximizer on or off no longer shifts the audio by about two samples (its reported latency
  now includes the true-peak stage).
- Studio opens faster: the generator status no longer loads the audio-analysis libraries on every page load.
- Piano Roll: notes read from the engine showed a "1%" chance label, and setting a note's chance was refused by the
  engine (it counts chance from 0 to 1, the page from 0 to 100); both directions are converted now.
- Devices in the narrow rack: long plug-in reading names (Gain Reduction, Input Level, Output Level) wrap onto two
  lines instead of being cut off. Chain Library: the bypass button keeps its full label ("Turn chain on").
- Song key: a key the Chord Track knows (detected or chosen) becomes the song key in the top bar and Piano Roll when the
  song names no key of its own; before, the Piano Roll kept showing the last key used (often A Minor). Keys are written
  the way musicians write them (Db Major, Bb Minor), and Tune & Align's note names follow the key's sharps or flats.
- Tune & Align: the panel opens taller on big screens, and its top edge can be dragged (or moved with the arrow keys) to
  make it taller or shorter; the height is remembered, double-click resets it. When the analysis fails, its message is
  shown (before, the panel stayed on "Listening to the notes…").

### Testing

- Every push now also runs: an API fuzz and access test, a browser chaos and performance check (view-switch speed, memory
  growth, long tasks), a Safari 15 CSS check, a start-up time budget, wiki link checks, per-view switch budgets and a
  click-target size check; the full suite runs nightly in shuffled order with crash forensics, and every job has a
  time limit.

## [1.6.0] - 2026-12-11

`1.6.0` bundles Rubber Band in the installers and polishes Studio's DAW-style layouts (continuing to bundle **Engine `0.6.0`**).

### Added

- **Rubber Band in every installer (Mac Apple silicon and Intel, both editions, and Windows):** the official Rubber Band 4.0.0 command-line program by Breakfast Quay, pinned by checksum, in `Contents/Resources/bin` (Mac) and `bin\` (Windows), so `tune`, `vocalign`, `alignset --pitch`, formant shifts and tempo-matched renders work right after install. It is GPL-2.0-or-later software shipped unchanged and run as a separate program; HypnoMix stays MIT. Its licence text and source offer are in the app's `licenses/rubberband/` folder, `THIRD_PARTY.md` credits it, and its exact source (`rubberband-4.0.0.tar.bz2`) is attached to every release. On Windows it comes with `sndfile.dll` (libsndfile, LGPL-2.1+).
- **The installed app finds its own programs first (`core/tools.py` `add_bundled_bin`):** importing HypnoMix from the app's own Python puts its `bin` folder first on `PATH`, from the window, a Terminal or a worker. A source checkout is left alone.
- **FL-style 16-step Channel Rack (F6 / Rack)** with Swing and a Group filter; GB-style Sound Library, Logic-style Patch Library, FL-style Browser tree and REAPER-style Media Explorer.
- **Real-browser layout checks in CI:** Studio and all six DAW-style layouts are measured in Chromium on every push (overlaps, clipped buttons and labels, mixer 0 dB alignment, popover hit areas, plug-and-play hotkeys).

### Changed

- **DAW-style layouts:** each layout has its own mixer (FL-style Master on the left, Logic-style Bus and Stereo Out, PT-style I/O, Auto and Pan order, REAPER-style sends), track headers, automation lane names and colours, default workspace and device titles; Light theme keeps the hardware dark with studio-silver meters; clip titles meet WCAG contrast; crossfade and fade handles show on hover.
- **Looper** fits loops 1-8 on small laptop screens; **Modular** names sit above the patch cables; Session scenes fit the whole row.

### Fixed

- Ableton-style `Shift+Tab` detail toggle, GB-style `E` Editors tab and REAPER-style `F` FX Chain toggle.
- Track header overlaps, squashed muted lanes, clipped dB readouts and buttons, EQ/VU label collisions and ruler bar numbers cut off at the right edge; fader caps sit dead centre at 0 dB in every layout.
- **Installers:** the built Mac app's crash smoke now requires Rubber Band (it can no longer skip the pitch commands), and the Windows installer check fails if the app does not find its own Rubber Band or its licence text.

## [1.5.2] - 2026-12-11

`1.5.2` fixes the pitch-tracking crash in `1.5.1` and adds release checks so a crash like it cannot ship again (continuing to bundle **Engine `0.6.0`**).

### Fixed

- **Pitch tracking crashed in 1.5.1 (`studio/tune.py`):** with `librosa 1.0.1` (what the installers bundle), every pitch track failed with `banded_viterbi() got an unexpected keyword argument 'transition_min_prob'`, so `tune`, `vocalign --pitch`, `alignset --pitch` and the pitch checks stopped. The fast decoder now takes that option and keeps only the moves librosa keeps (the same pitch path, checked at every setting), and hands any option it does not know to librosa's own decoder.
- **Fast-decoder fallback (`core/fastviterbi.py`):** calls librosa 1.0's 4-argument decoder correctly when it falls back to it.
- **Studio:** the real-track EQ display no longer bounces between two spectra; MPE stems are found by themselves on import; the top menu bar uses one font size; stale solo latches are cleared with Clear All Solos.
- **Layout menu wording:** the layouts are named by style everywhere (Logic-style, PT-style, GB-style, FL-style).

### Added

- **Mac app menus:** Settings and Studio menus moved into the macOS menu bar, and the duplicate in-window bar items are gone.
- **`als2ardour`:** every MIDI track (drums too) also gets an audio stem track, playing, with the MIDI track muted, so the song sounds right at once; `--no-midi-stems` leaves them out.
- **Crash smoke test (`tools/smoke_cli.py`):** runs the real pitch and timing commands (and `--help` for every command) on made-up audio. It runs on every push and daily with the newest libraries, inside the built Mac app's own Python after each installer build, and before every publish, where `skip_checks` cannot skip it. Run it yourself with `python tools/smoke_cli.py` (add `--python /Applications/Hypnomix.app/Contents/Resources/python/bin/python3` to check an installed app).
- **Tests:** every HypnoMix replacement for a library function must accept every option the original takes (the cause of the 1.5.1 crash).

## [1.5.1] - 2026-12-11

`1.5.1` is a fast hotfix release on top of `1.5.0` (continuing to bundle **Engine `0.6.0`**).

### Fixed

- **Python 3.12 / `librosa 1.0.1` pitch-detection crash (`core/fastviterbi.py`):** updated the patched `_viterbi` wrapper to accept `librosa 1.0.1`'s 4th `log_trans_threshold` argument, fixing `TypeError` failures on pitch, tuning, bassline extraction, and humanity checks in bundled Python 3.12 installers.
- **Import parity for bypassed return Reverbs (`project/als_devices.py`):** only append the `-7 dB` return Reverb trim Utility when the Reverb itself is active (`_on(d)`).
- **UI & portability polish (`daw/css/simple_mode.css`, `daw/js/create.js`, `daw/js/settings.js`, `app/daw_generate.py`, `project/importcheck.py`):** raised `.rvi-opt-tag` to the `10.5px` font floor, hid the un-wired Lyria generator option until live audio synthesis is hooked up, added explicit `encoding="utf-8"` for Windows text I/O, and documented `HYPNOMIX_NO_BUNDLE` in `docs/APP.md`.

## [1.5.0] - 2026-12-11

`1.5.0` is a major milestone for **HypnoMix Studio** and the **AI Mixing & Mastering Engine** (continuing to bundle **Engine `0.6.0`**), delivering complete Ableton Live 12 workflow parity, **7 authentic DAW layout emulators** (adding **FL-style** and **REAPER**), a Universal Command Palette (`⇧⌘P`), 1.8× faster boot & sub-frame view/emulator switching, Review Intake & Taste learning, and the **Humanity Budget** gate.

### Added

- **7 Authentic DAW Layout Emulators (`daw/css/emulator_fl.css`, `daw/css/emulator_reaper.css`, `daw/js/emulator.js`, `daw/js/emulator_behaviors.js`):** added full **FL-style** (`PAT/SONG`, Playlist tools `P/B/D/T/C/E/Z`, `F5–F9` window shortcuts, dynamic Hint Panel, emerald mute LEDs) and **REAPER** (dark transport LCD, `X-Fade/Ripple/Snap/Lock/Env` toolbar, `L` lock) alongside overhauled **Ableton Live 12**, **Logic-style** (interactive Dual Channel Strip), **PT-style** (`F6+F7` Smart Tool), **GB-style**, and **HypnoMix Native**.
- **Universal DAW Command Palette (`⇧⌘P`, `daw/js/command_palette.js`):** instant fuzzy search across all 208 Browser devices (Audio FX, MIDI FX, Instruments, HypnoMix tools), views, all 7 layout emulators, themes, tracks, locators, and 14+ pro Live 12 actions with atomic undo.
- **Full Ableton Live 12 Feature Parity (`daw/js/tuning_systems.js`, `daw/js/pianoroll.js`, `daw/js/devices.js`, `daw/js/browser.js`):**
  - **Tuning Systems & Microtonality:** 13 built-in tuning presets, Scala `.scl` parser/importer, and custom A4 reference Hz.
  - **All 22 Live 12 Piano Roll Transforms & Generators:** wired Glissando, Ornament (Hits/Trill/Scale-Aware), Span (Stretch/Fixed/Legato/Offset/Variation), and Connect (Passing Notes/Rate/Density/Scale-Aware) with atomic undo.
  - **Live 12 Device, Browser & Session Tools:** `⌘D` Duplicate Device with parameter copy, inline Device A/B compare, Rack Zones & Macro lock/rename, Mixer Performance Impact CPU meters, `⇧⌘I` Consolidate Time to New Scene, 36 Song Key scales + MIDI FX scale awareness, Headphone Auto-Preview, Smart Filter Facets, Saved Browser Views, Master `Mono/Dim` (`dimDb`), and 1-click Export Quick Presets.
- **Ultimate Customization Suite & Beginner Quick-Start (`daw/js/themes.js`, `daw/js/shortcuts.js`, `daw/css/simple_mode.css`):** live Custom Theme Color Builder, UI Density (`Compact / Default / Cozy`), JSON theme import/export, Shortcut Search/Rebind/Export, Custom Saved Workspaces, Track Header field toggles, and Simple Mode beginner Quick-Start bar (`+ Audio`, `+ Instrument`, `Sounds & FX`).
- **Humanity Budget Check & Gate (`hypnomix humanity`):** checks whether pitch/timing fixes kept the human feel in vocal, instrument, and mix takes, with an automatic gate in `fix` that shrinks or drops tuned takes that cost too much feel.
- **Clip-Level Timing Offset & Drift Findings (`workflow/timing.py`):** detects per-clip timing offset and drift with A/B previews and scan flags.
- **Review intake and "Train on my taste" (`daw/js/review_intake.js`, `app/dawintake.py`):** before a scan Review asks a few plain questions (genre guessed from the song, polish, pitch, timing, loudness, vocal level, brightness, optional reference songs), pre-filled from the song's last answers and your most common recent ones. Simple Mode shows two questions and one "Make it release-ready" button; Advanced Mode shows the full set, per-tool amounts and a "Work with me" switch. Answers go to the scan folder as `intake.json` and map onto the existing tuning/timing amounts, loudness target and `--like`. "Train on my taste" reads your projects and finished songs and lists your habits in plain words, each with a keep switch; kept habits pull targets part-way toward yours. Undo: delete `review-intake.json` / `review-taste.json` in the HypnoMix home folder, or switch the habits off.
- **The intake answers now steer the tools (`workflow/intake.py`, `--intake` on `balance`, `automix`, `master`, `vocallevel` and `tonal check`):** Vocal level moves the lead -1.5 / 0 / +1.5 dB against the band; Brightness leans the master's tonal target and the tonal check by -1 / 0 / +1 dB (a tilted copy in the scan folder, nothing without a target); Genre only pre-fills loudness and brightness (your answer or a 3-of-5 habit wins); kept taste habits (vocal vs band level, pan width, reverb send, loudness, harmony depth) move defaults half-way toward your own range, never past it. Taste also reads REAPER and HypnoMix Studio projects (faders, pans, plug-in names). Way back: choose the middle answers, untick a habit or forget the taste; the tools run unchanged without `--intake`.

### Changed

- **~1.8× Faster DAW Boot, Sub-Frame Switching & Zero-Alloc 60 FPS Hot Loops (`daw/js/arrange.js`, `daw/js/clips.js`, `daw/js/devices.js`, `daw/js/mixer.js`, `app/daw.py`):** cold boot `840 ms → ~460 ms`, 45-switch stress `25.4 ms → ~13.2 ms`, warm view/emulator switches `0.5–12.9 ms` / `6.4–11.1 ms`, lazy offscreen rendering, hidden-tab rAF/timer pause, eliminated `/mcp` RPC triple JSON serialization, cached `daw.json`, and hardened CoreAudio ctypes bindings.
- **Faster first scan, same findings (`session/render.py`, `session/names.py`, `workflow/scan.py`, `workflow/scan_project.py`, `core/fastviterbi.py`):** a track's clips render side by side (`HYPNOMIX_RENDER_JOBS`, `1` = one at a time), `hypnomix name` measures audio tracks in worker processes (`--jobs 1` = one after the other), the recordings check warms the source files' sound in worker processes, the slowest checks start first, librosa's pitch decoder skips work that cannot change its answer (`HYPNOMIX_FAST_VITERBI=0` = librosa's own; path and probability identical), and the render cache cap is 6 GB when the disk has 24 GB or more free (2 GB otherwise; a 40-track song needs 2 to 3 GB, so the old cap re-rendered every scan).

### Fixed

- **Zero-Overflow Mixers, Unclipped Automation Headers & 13-Theme WCAG AA Polish:** collapsed 161px dead Master spacer (`mxOverflowY: 0`, 3× taller Master fader), unclipped `+6` scale tick, styled `.auto-add-sub` (`20×22px`) & unclipped `● Fader | Shape… | Read` across all 7 emulators, portaled overflowed `.top-pop` submenus (`#songKeyPop` inside `More ▾`), fixed `Simple ↔ Advanced` `#transport` overflow, eliminated deferred Mixer scroll-reset race, eradicated 118 contrast defects across all 13 themes, and replaced `.innerHTML` SVG sinks with pure DOM `createElementNS`.
- **Import Reverb Trim:** trimmed return Live Reverb by `-7 dB` (measured against Live's own export) for closer Ableton `.als` import parity.

## [1.4.1] - 2026-12-10

`1.4.1` is a fast UI polish and release-pipeline update on top of `1.4.0` (continuing to bundle **Engine `0.6.0`**).

### Fixed

- **Removed redundant floating Info View pill (`daw/css/live_parity.css`, `daw/css/simple_mode.css`, `daw/js/arrange.js`):** hid `#hxInfoView` by default across Simple and Advanced modes (native hover tooltips already describe every control), skipped idle hover work while closed, and fixed `.hx-iv-toggle` wrapping if ever opened programmatically.
- **Minimalist, spacious Simple Mode (`daw/css/simple_mode.css`):** hid `#transportExtras` (stopping 10 advanced transport controls — Follow, Draw, Clear Solo, Punch In/Out, KEY, MIDI Kbd, Link, S/S, Sync — from leaking back into Simple Mode) and hid advanced Arrangement sub-bar toggles in Simple Mode while keeping Advanced Mode 100% full-featured.
- **Faster release builds & CI reliability (`packaging/mac/build_dmg.sh`, `.github/workflows/*`):** switched macOS DMGs to Apple `ULFO` (LZFSE) compression with shared `uv` Python/wheel caching, added `stage-release-assets.yml` datacenter asset mirroring, defaulted Mac workflows to `macos-15` with `vars.MAC_RUNNER` override, and bumped Windows headless Edge smoke check to 60s with retry.

## [1.4.0] - 2026-12-10

`1.4.0` delivers full Ableton Live 12 workflow parity across **HypnoMix Studio** and **Engine `0.6.0`** (Apple Silicon `mac-arm64`, Intel `mac-intel`, and `windows-x64`), alongside in-app unified plug-in/engine updates, oversampled DSP upgrades, and a vastly expanded 7-layer pre-deployment QA gate.

### Added

- **HypnoMix Studio Engine `0.6.0` (10 New Native C99 RT-Safe LV2 Stock Devices, 8 Real-Time Lua MIDI Effects & DSP Upgrades):**
  - **10 new bundled C99 LV2 plug-ins** (`hx-eq8` 8-band parametric EQ with M/S & L/R modes, `hx-delay` Stereo/Ping-Pong/Echo with filter/modulation/freeze, `hx-tuner` YIN pitch & cents tuner, `hx-conv` partitioned FFT convolution reverb, `hx-shifter` Pitch/Frequency/Ring-Mod shifter, `hx-autopan` stereo Auto-Pan & Tremolo, `hx-drumbuss` Drum Buss transient/boom/drive/crunch/damp, `hx-looper` real-time audio Looper with Record/Overdub/Undo/Reverse/Half-Speed, `hx-synth` 16-voice polyphonic Dual-Wavetable + 4-Op FM + Sub + Dual-Filter MPE Synth, and `hx-vocoder` 20-band Vocoder with noise/pitch/external carrier).
  - **8 real-time Lua MIDI FX** (`hx_midi_pitch`, `hx_midi_velocity`, `hx_midi_notelength`, `hx_midi_random`, `hx_midi_echo`, `hx_midi_cc`, `hx_midi_mpe`, `hx_midi_microtuner`) inserted pre-instrument on MIDI tracks.
  - **Upgraded bundled LV2s**: Compressor (`a-comp`) adds optional soft-clipper & sidechain HPF/LPF; Simpler (`hx-simpler`) adds transpose, detune, Vel→Vol, LFO pitch/filter/amp targets, pan, and reverse.
  - **Core Engine `0.6.0` capabilities**: Rubber Band `complex` and `complex_pro` (`OptionFormantPreserved`) warp & per-clip transpose/detune (`region_set_pitch`), aubio transient detection (`region_detect_transients`), 16-macro `MacroBank` with Variations & Randomize, real-time audio-thread `ModulatorBank` (LFO, Envelope Follower, Shaper, Cross-Track), parallel Audio/Instrument/Drum Racks with chains & Chain Selector, 64 Session scenes with per-scene tempo/follow actions, `pre_fx` sidechain tapping, MIDI Groups & nested subgroups, MIDI Freeze/Unfreeze & Flatten-in-Place, MIDI Take Comping (`comp_range`), MIDI Note Probability & Velocity Range, Record Quantize, Reduced Latency Monitoring, Split L/R Stereo Pan + Width, 4 Crossfader curves (`constant_power`, `linear`, `transition`, `cut`), Export sample-rate / dither / mono / `via_master` stems, Ableton Link `audioBeat`/`audioPhase` persistence, custom metronome click sounds & subdivisions, Windows native Win32 HWND floating VST3 plug-in editors, and full save/reopen persistence.
- **Ableton Live 12 Studio UI Parity (`daw/js/*`, `daw/css/*`, `app/*`):**
  - **Racks, 16 Macros, Modulators & Stock Visualizers**: parallel Audio/Instrument/Drum Racks with Chain List, Key/Vel/Chain Zone editors & presets; 16-macro panel with Variations & Randomize; live LFO, Envelope Follower & Shaper modulators; upgraded 128-pad Drum Rack with Choke groups & Slice-to-Drum-Rack; 64-zone Sampler; live EQ Eight M/S curve & spectrum, Delay/Conv/Vocoder/Drum Buss/Shifter/Auto-Pan/Tuner/Synth visualizers + Goniometer vectorscope; and full Clip Envelopes (-48 to +12 dB gain, pan, transpose, device params) with Lock Envelopes & editable Tempo lane.
  - **Piano Roll, MIDI Generators, Transforms & Scales/Tunings**: 36 built-in scales with Scale Fold & Highlight, 9 microtonal tuning systems (`.scl`/`.tun`), Arpeggiate & Chop tools, generative Shape & Stacks MIDI Generators, Recombine / Time Warp / Velocity Shaper MIDI Transforms, Note Probability & Velocity Range lanes, and Record Quantize.
  - **Session, Arrangement, Groove Pool, Browser & Hardware**: 64-scene Session grid with per-scene Tempo & Follow Actions, Arrangement Mixer drawer (`⌥⌘M`), Linked-Track Editing, Arrangement Video Window, Groove Pool with `.agr`/extract/commit, Multi-word Browser search with custom Tags, Color Collections, Back/Forward history, Hot-Swap (`Q`), tempo-synced preview, Find Similar Sound, Missing File Manager, Collapsible Info View (`?`), Control Surface Setup, External MIDI Clock/MTC/Sync preferences, Ableton Push 3 C++ surface updates, WKWebView-safe MIDI Map & External MIDI Learn, and all 4 Lua rigs upgraded to 20–999 BPM.
- **Radar v1.4.0 Upgrades**: reversible MCP mix transaction batching (`mcp.runReversibleBatch`), human-first MIDI Co-Pilot ops (downbeat-preserving humanize, overlap repair, voice leading), and REAPER MCP inspection schema.
- **Update the app and every installed plug-in from inside HypnoMix** (`app/plugin_updates.py`, `app/update.py`, `app/update.js`, `app/daw/js/updates.js`): HypnoMix now notices when an installed Max for Live device, the REAPER effects, the AbletonOSC remote script or the added Studio engine is older than the app, and offers **Update all**; **Update app and plug-ins** installs the new version and brings the plug-ins up to date on its first start. Old files are kept in `~/.hypnomix/backups`, nothing that wasn't installed is added, and a part updated by a newer version is never put back. The check repeats while the app stays open (GitHub is still asked at most once a day), and the Studio view now shows update notices too.
- **7-Layer Pre-Deployment QA Gate** (`tests/test_mcp_contract_strict.py`, `tests/test_daw_live_engine_audio_truth.py`, `tests/test_daw_full_browser_e2e_qa.py`, `tests/test_macapp_wkwebview_and_shortcuts.py`, `tests/test_v140_*`): strict C++ MCP schema/argument contract validation, real compiled Engine 0.6.0 WAV audio truth tests (RMS, FFT pitch, EQ Eight M/S, all 10 LV2s + YIN Tuner, all 8 Lua MIDI FX, RT Env Follower, stems, reopen), real headless Google Chrome E2E across 3 viewports × Simple/Advanced × 7 views × 4 emulators × 3 themes with zero-error budget & popover `elementFromPoint()` hit-testing, WKWebView & macOS shortcut parity checks, and locked Lua DSP quality verification.

### Fixed

- **Crash-Pinpointing Safe Load, Calm Scan Failure Toast & Deferred Plug-in Scan**: pinpoints crashing plug-ins from macOS `.ips` crash logs to isolate only the crashing plug-in while keeping every other plug-in active, summarizes background scan failures in one calm toast instead of spamming modal dialogs, and defers background AU/VST3/LV2 auto-scanning until the session is live and idle.
- **Pre-Deployment Engine & UI Bug Fixes**: fixed `GET /api/dawreview/state` 500 when snapshot lists contain strings; fixed `#toolsPop` clipping bottom menu items at default `1.5×` UI scale; fixed Missing File Manager "Relink Matched Files" action and non-blocking async scan; fixed attached-mode `/api/daw/meta` 404 console spam; eliminated 44,000-node DOM rebuild lag in `syncSrClipMirror` and hidden `renderArrangeMixer` on 100-track / 2,000-region sessions (`20` fader edits `647 ms → <50 ms`, passing `test_daw_big_session` in `0.635 s`); fixed Looper Light-theme WCAG AA contrast on WebAudio/Native badges; fixed `daw_sounds.py` temp-dir prefix for Disk Care; fixed Link multi-tempo map protection; and hardened Windows MinGW Win32/C99 portability (`LoadCursorW`, `M_PI`).
- **Cleaner saturation in the Entrancer (HypnoMix Studio):** the Tape and Warm modes, and Warmth with either of them selected, now run at twice the sample rate, so driving them folds far less false tone back into the audible band (about 25 to 30 dB less on high notes at full drive). The very top is a little brighter than before, and these modes use somewhat more processor. Tube mode sounds exactly as before.
- **Cleaner Warmth in the Entrancer (REAPER):** Warmth now runs at twice the sample rate too, so driving it folds about 5 to 12 dB less false tone back into high notes. With Warmth off the effect sounds exactly as before.
- **Cleaner saturation and Warmth in the Entrancer (Ableton Live):** the device's Tape and Console Warmth saturation, and Warmth with either, now run at twice the sample rate, which folds about 18 to 34 dB less false tone back into high notes at the same level, with no added delay. With everything at full, the range above 14 kHz is about 1 dB softer, as the false tone that padded it is gone. Triode Tube sounds as before. Run `hypnomix entrancerdevice` again to update the installed device.
- **Anti-aliased Entrancer reverb tank, Genre FX 4× oversampled drive/limiter/shimmer, and Dubstep Mode DSP hardening (HypnoMix Studio):** added a half-band anti-alias filter around the Entrancer reverb tank (`-96` to `-105 dBFS` 15 kHz alias suppression) and sample-rate/block-invariant envelope detection; upgraded Genre FX with 4× oversampled Tape/Tube/Softclip/Fuzz drive (`-79` to `-82 dBFS` 11→15 kHz aliasing), sample-rate-invariant limiter release, and click-free shimmer reverb; and hardened Dubstep Mode with asymmetric growl DC blocking (`< -94 dBFS`), Cavern Reverb Nyquist image suppression (`-98.8 dBFS`), stereo wobble crosstalk isolation (`-84.4 dBFS`), exact zero silence, and NaN/Inf guards (`tests/test_swarm133_lua_dsp.py`).

## [1.3.2] - 2026-12-09

`1.3.2` builds on `1.3.1` with 100% green macOS and Windows CI (no `skip_checks`), consolidating the full Studio v1.3.2 feature, UX, dual-installer, and Engine `0.5.2` wave below.

### Added

- **Embedded Zero-Daemon HypnoJam (Magenta RealTime 3)** (`app/daw_hypnojam.py`, `daw/js/hypnojam.js`, `daw/css/hypnojam.css`, `/api/daw/hypnojam/*`): open **Create ▾ → AI Jam Track (HypnoJam)...** for a live local Apple Silicon MLX accompaniment bandmate that follows your human tempo, auto-supervises `hypnomix-mrt3d` and shuts down cleanly when Studio stops, with role presets (Drums, Analog Synth Bass, Keys/Pads/Chords, Bass + Drums, Full Band, Texture), live conditioning sliders (`Audio Follow`, `Role Strength`, `Style Strength`, `Creativity`), vibe chips, and 1-click zero-feedback jam & record track routing.
- **1-Click AI Stem Separation & Basic Pitch Audio-to-MIDI** (`app/daw_stems.py`, `daw/js/stem_separate.js`, `studio/audio_to_midi.py`, `daw/js/slice_midi.js`): right-click any audio clip in Arrangement to split into 4-stem (Drums/Bass/Vocals/Other), 6-stem (+Guitar/Piano), or Vocals/Instrumental color-coded, bar-aligned tracks in one undo step, or transcribe Drums, Melody, or Harmony via Spotify Basic Pitch (with seamless built-in fallback, automatic session audio path resolution, and real engine MIDI region/note writes).
- **MIDI Track Freeze, MPE Move & Equal-Power Mixer Crossfader** (`daw/js/mixer.js`, `daw/js/pianoroll.js`): 1-click reversible **MIDI Track Freeze** (`❄`) bounces heavy software-instrument tracks to audio to free CPU and restores the original MIDI/plug-ins on unfreeze; **MPE Move** keeps per-note Pitch Bend, Slide, and Pressure lanes aligned with moved MIDI notes (with Undo/Redo); and the Mixer A/B crossfader applies real equal-power engine gain curves.
- **Modular Rack Full-Screen Workspace, Song MIDI Follow & WAV Capture** (`daw/js/modular_rack.js`, `daw/js/modular_audio.js`, `app/daw.py`): Modular view (`⌘8`) collapses the Library, Devices bar, and Assistant dock on entry (restoring all three on exit), hides the 2-octave audition mini-keyboard behind a toolbar **Keys** toggle by default (while QWERTY `A–K` and `Z`/`X` always play), and adds **Follow Song MIDI Track** and **Record to Song Track** stereo WAV capture.
- **Looper First-Time Pad-Controller Guided Tour** (`daw/js/controller_companion.js`, `daw/js/looper_view.js`): detects connected Ableton Push 3, Push 2, and external USB MIDI pad controllers on entering Looper mode (`⌘9`) and offers a 5-step controller-tailored guided tour once per controller (replayable anytime via **? Tour**), alongside the expandable 32-track Smart-FX Loop Station.
- **Clip Editor Live Clip Gain, Clip Mute (`M`), Plug-in Drag-and-Drop, Multi-Word Search, Deduplication, Auto-Scan & Native Editor Windows** (`daw/js/devices.js`, `daw/js/browser.js`, `daw/js/live.js`, `app/daw_plugins.py`, `app/daw.py`): live audible Clip Gain dragging with single-step undo on release, a Clip Mute (`M`) button in the Clip header (paired with `0`), **Library → Device Chain** plug-in drag-and-drop, multi-word 300-item plug-in picker search, automatic **VST3/AU deduplication** (preferring working LV2 → VST3 → AU), incremental background **Plug-in Auto-Scan** on engine start & window focus (`POST /api/daw/plugins/check-new`), native floating VST3/AU plug-in editor windows via **Open Window** (`/api/daw/focus-engine`), and rich metadata cards for all 7 native HypnoMix plug-ins.
- **Closed-Loop Assistant Measurement & Mix Protection** (`app/measure_mix.py`, `app/daw_measure_render.py`, `app/chat.py`, `daw/js/assistant.js`): `measure_mix` bounces up to 30 seconds of the mix (after your click) and reports integrated LUFS, true peak, sample peak, RMS, and clipping — optionally trying mixer settings, putting them back automatically, re-reading the mix so no tried value lingers on screen, and tagging clipping cards **CLIPS** — alongside read-only `daw_render_and_measure` (ITU-R BS.1770 LUFS, 4× true peak, crest factor, stereo correlation, DC offset, and 32-band spectrum). Compare-and-set protection ensures the Assistant never overwrites a fader, pan, mute, or solo you moved since it read it.
- **`.logicx` Importer Upgrades** (`project/import_logic.py`, `project/importer.py`): carries installed third-party AU (and automatic VST3 twin) software instruments and effects, trimmed MIDI region lengths with loop unrolling, region mute flags, overlapping crossfades (plus 10 ms de-click fades on raw hard cuts), Track and Master Volume/Pan/Mute automation, matched Aux reverb return buses and sends (with 100%-wet HypnoMix Reverb stand-ins using preset decay times), and an automatic **Song Start** marker for cycle-offset arrangements.
- **Dedicated `.band` Project Importer** (`project/import_band.py`, `project/import_project.py`, `project/stem_import.py`): full support for modern macOS binary `.band` packages (`Alternatives/*/ProjectData`), mobile/iOS root-level binary bundles, legacy plain/gzipped XML `projectData`, and zipped `.band.zip` archives, with `.band` stock plug-in stand-ins, automatic lossless WAV transcoding for `.m4a` / compressed `.caf` bundle media, `Media/Freeze Files/` carry-over, safe `Output/`/`Media/` fallback, and traversal/zip-bomb protection.
- **Multi-Format Audio File Import & Empty-Timeline Drag-and-Drop** (`core/audio_convert.py`, `workflow/scan.py`, `app/ui.py`, `app/server.py`, `app/daw.py`, `daw/js/arrange.js`, `daw/js/app.js`, `macapp/Hypnomix.swift`): accept any audio format (`.m4a`, `.aac`, `.opus`, `.wma`, `.mp4`, `.webm`, `.mp3`, `.flac`, `.wav`, `.aiff`, `.ogg`, `.caf`, etc.) in **First pass on a song** (via picker or drag-and-drop) and when dragging directly onto an open or brand-new empty Studio timeline, transcoding non-native formats atomically to lossless 24-bit WAV without ever modifying original files.
- **Two Separate Installers (HypnoMix DAW & HypnoMix Standalone)** (`packaging/mac/build_dmg.sh`, `packaging/windows/build.ps1`, `packaging/windows/hypnomix.iss`, `packaging/fetch_engine_kit.py`, `hypnomix/app/update.py`, `.github/workflows/installers.yml`): every platform now ships both **HypnoMix** (with the verified HypnoMix Studio engine + GPLv2 `COPYING`/`SOURCE.txt` bundled inside so Studio opens immediately with zero engine download step) and **HypnoMix Standalone** (pure MIT, smaller download for Ableton Live, REAPER, or other DAW users, with Studio still available on demand from Setup), with edition-matched one-click updates.
- **Simplified Studio Intro Screen & Open Existing Session Popup** (`app/daw.py`, `daw/js/app.js`, `daw/css/live.css`): cleaner, zero-fine-print DAW start screen with an immediate **New Project** button (`auto_name` auto-creates `Untitled` / `Untitled 2` … in one click) and an **Open Existing Session** popup offering **Scan Local Projects** (scans compatible `.ardour`, `.als`, `.logicx`, `.band`, `.rpp`, `.dawproject`, `.mid`, `.ptx`, `.aaf` projects), **Browse Files…**, and direct **Drag & Drop** for both projects and audio files.
- **Simple Mode Default, Unified DAW Emulator Layouts (`GB-style`, `Logic-style`, `PT-style`, `Ableton Live`) & Top-Bar `Tools ▾` Menu** (`daw/index.html`, `daw/css/simple_mode.css`, `daw/js/layout_mode.js`, `daw/css/emulator_gb.css`, `daw/css/emulator*.css`, `daw/js/emulator.js`, `daw/js/emulator_behaviors.js`): Studio now opens in a clean, voice-first **Simple Mode** (condensed toolbar with the AI Assistant as the sole open sidebar/bottom bar) with a 1-click **Simple / Advanced** toggle (`⌥⇧S`), a unified **`Layout ▾`** menu spanning Simple, Advanced, Native, a new **GB-style (Home Studio)** emulator, **Logic-style**, **PT-style**, and **Ableton Live (Live 12)** (with 8 cross-layout CSS/z-index/viewport-clamping glitches fixed and verified across 75 headless Chrome checks), and all 14 custom HypnoMix tools consolidated cleanly in the top menu bar's **`Tools ▾`** menu.
- **Omniscient AI Assistant & Inline 2-Step Free Google Gemini Quick Setup** (`app/studio_guide.py`, `app/chat.py`, `daw/js/assistant.js`): on first launch with no AI configured, the Studio Assistant displays a guided **Turn on Free AI (Google Gemini)** card (`Get Free Google API Key ↗` → paste key → **Activate Free AI**, with optional Listener toggle and 1-click local CLI activation). New `studio_help` and allowlisted `studio_ui_action` tools let users ask where any button/tool/shortcut lives or instruct the AI to execute safe Studio UI actions directly without clicking, while preserving explicit-click approval gates on every mutating session edit.
- **AI Assistant Voice Mode & Read Replies Aloud** (`app/voice.js`, `daw/js/assistant.js`, `app/chat.js`, `macapp/Hypnomix.swift`, `daw/js/shortcuts.js`): click the mic button (or press `⌥⇧V` / `Alt+Shift+V`) in either the Studio Assistant window or Standalone Assistant tab to speak directly to the AI instead of typing (native Apple Speech Recognition in the macOS app + browser Web Speech API on Chrome/Edge/Safari/Windows, live interim transcript streaming, auto-send on pause, optional **Read Replies Aloud** speaker toggle with barge-in cancellation, zero idle mic/CPU cost, and explicit-click approval gates preserved).
- **One-Choice-at-a-Time Guided Setup & macOS 12.7 Monterey Studio Polish** (`app/engine_addon.py`, `app/setup.js`, `app/ui.py`, `daw/js/app.js`): simplified the Setup walkthrough to one question per screen with immediate auto-advance on click (skipping unused Connect/Teacher steps automatically), added a Home **Add HypnoMix Studio** prompt when no engine is installed, added live download progress inside Studio's no-engine screen, routed Apple Silicon macOS 12.x machines to the `minos 11.0` Intel engine kit via Rosetta 2, and hardened **Engine `0.5.2`** (Apple Silicon) native VST3/AU floating plug-in editor windows (Metal/OpenGL `SIGSEGV` fix, VST3 resize delegate, lock-free teardown).
- **Performance, RAM/CPU Efficiency & Low-Latency Pass** (`daw/js/looper_worklet.js`, `looper_audio.js`, `modular_audio.js`, `modular_rack.js`, `devices.js`, `browser.js`, `mixer.js`, `live.js`, `dj.js`, `app/daw_measure_render.py`, `app/server.py`, `app/daw.py`): zero-allocation Looper AudioWorklet (`10–15×` faster), `latencyHint: 'interactive'` across WebAudio contexts, 100% idle `requestAnimationFrame` & hidden-tab poll pause, pre-indexed O(1) Browser/Devices lookups, pre-gzipped ETag HTTP caching + `TCP_NODELAY`, shared server watchdog replacing per-request timer threads, and chunked `daw_measure_render` (`2.96×` faster, `8×` lower peak RAM, `0.000000 dB` delta).
- **Oversampled Python DSP Anti-Aliasing & Native Plug-in Validation** (`core/dsp.py`, `create/degrade.py`): upgraded Python saturators to 4×/8× Kaiser FIR oversampling (`> 100 dB` alias suppression), chunked 4× true-peak limiting, 8th-order zero-phase bitcrush anti-aliasing, and NaN/Inf guards; fixed native HypnoRack CLAP/VST3/AU GUI automation event flushing and HypnoJam subnormal handling so all 5 native plug-ins pass `clap-validator`, `pluginval --strictness-level 8`, and `auval`.
- **Ableton Live Parity, Shortcuts Overlay, Starter Templates & Docs Sync** (`daw/js/shortcuts.js`, `daw/js/templates.js`, `daw/index.html`, `docs/`, `hypnomix/app/wiki/`, `THIRD_PARTY.md`): completed the `?` Shortcuts overlay with Modular Rack, Looper, Session quantise/follow-action, `⇧⌘M`, `⇧⌘G`, `⌘+`/`⌘−`/`⌘0`, `⇧⌘E`, `⌥⌘G`, and HypnoJam entries (fixing the split `Assistant`/`Interface` group), sharpened plain-English starter template descriptions with keyboard focus restore, documented all v1.3.2 features across the wiki and docs, and added Magenta RealTime 3 & Apple MLX notices to `THIRD_PARTY.md`.
- **Isolated 5-Layer Release E2E Gate** (`scripts/release_e2e_gate.py`, `tests/test_daw_live_e2e_controls.py`, `tests/test_studio_lua_quality.py`): added automated end-to-end verification across UI, API, importers, and locked Lua DSP quality tests (with Lua installed on macOS CI runners).

### Fixed

- **Same sound at any buffer size (HypnoMix Studio):** the Entrancer, Genre FX, and Dubstep Lua effects carry their 32-sample control block cleanly across host buffers so arbitrary buffer sizes (such as 441 or 1000 samples) sound identical to 64/128/256/512 renders, locked by `tests/test_studio_lua_quality.py`.
- **Studio UI, WebAudio, Seam, API & Importer Audit Fixes:** fixed cross-module `HX.*` seams, Arrangement/Session track-type copy/paste guards, Modular/Looper/emulator shortcut collision guards, Safari 15.6.1 drag-selection prefixing, default `-12 dB` metronome click gain, and Assistant post-measurement mix refresh.
- **CI test isolation:** updated `tests/test_daw.py` (`test_a_new_session_goes_after_the_double_dash`) to inspect the first three engine log lines so GitHub-hosted macOS VMs with a CoreAudio virtual audio bridge notice on line 0 don't mask the `--new -- ` argv line, and updated `tests/test_review3_paths.py` to scrub the temporary directory path before asserting `"bug"` is absent from CLI errors.

## [1.3.1] - 2026-12-09

`1.3.0` was superseded before public release so `1.3.1` is the first public `1.3` release with green macOS and Windows CI.

### Fixed

- **CI test runner compatibility:** converted `tests/test_push3_pedalboard.py` to pure stdlib `unittest.TestCase` (removing the `pytest` import and using `json.dumps` for Windows JS file paths) so all macOS and Windows Python 3.9–3.12 test shards run cleanly without optional test dependencies.

## [1.3.0] - 2026-12-09

`1.2.0` was superseded before public release, making `1.3.0` the first public release delivering both the `1.2.0`
features (**HypnoMix Modular Rack**, **Hardware Craft + P31 CRT** metering, **DJ Hardware Console**, live `.logicx`
DAW readback/control beta, and **Intel macOS 12.7.6 Monterey** compatibility) and the `1.3.0` additions below.

### Added

- **Ableton Push 3 USB Display & MIDI Bridge, Pedalboard LCD Cards, Full-Screen Companion, MPE Instruments & 32-Track Loop Station**
  (`app/push3_bridge.py`, `app/push3_display.py`, `app/push3_midi.py`, `app/push_pedalboard.py`, `daw/js/push_bridge.js`,
  `daw/js/push_pedalboard.js`, `daw/js/controller_companion.js`, `daw/js/mpe_drums.js`, `daw/js/mpe_synth.js`,
  `daw/js/looper_audio.js`, `daw/js/looper_worklet.js`, `daw/js/looper_view.js`):
  - Sub-2 ms Server-Sent Events (`/api/daw/push/stream`) MIDI/encoder event bridge + flicker-free up-to-60 Hz USB LCD
    frame stream (`0xFF 0xCC 0xAA 0x88` display header, raw binary BGR565 upload via `/api/daw/push/frame-raw`,
    event-driven USB wake, 19 px top encoder-label strip across all modes) and Live Port 1 MIDI bridge with
    hardware-calibrated RGB pad LEDs and External Port 3/USB MIDI Learn.
  - 960×160 guitar-pedalboard-style device cards with a live browser mirror, Close-Up full plug-in editors,
    On-Screen Setup/Options overlay, 5-style Rainbow Visualizer, and an 8-pedal DJ Mode stompbox rack
    (**FILTER, WASHOUT, REVERB, DELAY, PUMP, DRIVE, GATE, TRANCE**) pre-loaded into the top 8 knobs with per-pedal
    8-knob Detail Screens wired directly to the live Entrancer engine plug-in (with wider encoder detents for stepped
    mode/timing parameters and stronger default **Pump** and **Trance** DSP response).
  - Full-screen **Control Surface Companion** (`⌥⇧P`, plus an auto-lighting **Controllers ▾** status-bar pill that
    left-clicks straight into the Companion when connected and right-clicks for the device menu, supporting Push 3,
    Push 2, and external USB MIDI knob boxes) exposing 10 Companion pad layouts in its `Layout ▾` switcher alongside
    11 mode pills, 13 Push 3 hardware layouts in `app/push3_midi.py`, Board/Parallel pedalboard routing views,
    a **Show LCD** toggle in Looper mode, and a mode-adaptive Touch Strip ribbon.
  - 24-pad 3D **MPE Drum Kit** (3 rows of 8 pads across **10 kits** with X/Y/Z expression, buzz-roll, and a 1.2 s
    hold-to-edit 3-page Drum Sound Editor on the 960×160 LCD / Companion, 450 ms in the Looper drawer) and a **40-patch** polyphonic 3D
    **MPE & Classic Synth** (20 expressive MPE + 20 locked-pitch Classic patches across Bass, Leads, Pads, Strings/Keys)
    browsable directly via Push 3's left scroll wheel (`CC 70`) on an isomorphic 4ths pad grid with a hardware
    **Scale Selector** (`Scale` button `CC 58`, 12 roots × 12 scales + In-Key/Chromatic + octave).
  - Expandable **32-track Loop Station** (`⌘9`, auto-opening the Controller Looper when Push 3 is connected):
    Page Left / Page Right (`CC 62` / `CC 63`) dynamically reveal additional loop tracks for live audio inputs and
    instruments, with first-hit Armed Loop Recording, zero-click crossfaded instant loop boundaries, Grid vs Freeform
    master-cycle timing, zero-bleed Drums / Synth / IN1 / IN2 / ST1+2 bus routing, **Undo Delete** & **Clear-All Undo**,
    crash-safe IndexedDB session autosave, **Per-Track Smart FX** (`Add Device` `CC 52` / `✦ Track FX`: Smart EQ,
    Smart Comp, Drive, Filter, Width, Smart Delay, Smart Reverb, Pump), and **Master Session DJ FX** (`Master` `CC 28`
    / `◆ Master DJ FX`: Filter, Reverb, Delay, Pump, Trance Gate, Drive, Bitcrush, Width + instant `DROP!`).
- **DJ Mode Full-Screen FX Focus, Top-Bar MIDI Panic & Arrangement Ergonomics**:
  - DJ Mode hides the Dual-Deck Hardware Console by default behind a 1-click **Decks** toggle so full-screen DJ FX
    knobs and the Master Arrangement strip stay prominent; added a top-bar **Panic** (All Notes Off) button, hid the
    redundant Record tab, wired double-clicking an Arrangement clip to open the Clip Editor, and fixed Arrangement
    clip drag-move and cross-track copy/paste.
- **Two-way Copy / Cut / Paste (`⌘C` / `⌘X` / `⌘V`) between Arrangement view and Session view (and within Session view)**:
  copying a click-drag time range across one or more tracks in Arrangement and pasting into a Session scene
  consolidates/slices each track into one exact-length loopable clip in its respective scene slot without altering the
  Arrangement; copying individually selected clips stacks them per track; copying or cutting Session slots pastes into
  other Session slots or back onto the Arrangement timeline (`cue_capture_to_arrangement`), all undoable in one step.

### Fixed

- **Responsive Device Bar scaling**: stock visualizers, P31 CRT scopes, Simpler/Sampler waveforms, LFO canvases, and
  knob grids now stretch proportionally to fill the full available height and width across skinny, compact, normal, and
  tall resized bottom Device bars (`>= 220px` minimum height scaling with UI zoom) with unclipped tabs and no
  second-row wrapping.
- **Packaging & CI**: updated `packaging/mac/build_dmg.sh` (and `packaging/README.md` / `tests/test_macos12_compat.py`)
  to pass `--max-minos 12.7` to `packaging/mac/check_minos.py` so `scipy` arm64 wheels (12.3) pass macOS 12.7.6
  Monterey verification, and added cross-platform Windows `.cmd` spawning and process-tree teardown in
  `hypnomix/logic/mcp.py` (`_spawn_argv`, `Stdio.close()`) and `tests/test_logic_live.py`.

## [1.2.0] - 2026-12-08

Brings a clean-room Eurorack **HypnoMix Modular Rack**, photorealistic studio hardware craft + **P31 Phosphor CRT**
metering across Studio synth/FX cards and **DJ Mode**, live `.logicx` DAW readback/control (beta), and **Intel macOS
12.7.6 (Monterey)** WKWebView compatibility.

### Added

- **HypnoMix Modular Rack** (`Studio → Modular` / `⌘8`, `Create → Open Modular Rack…`, and `Workshop → Open Modular Rack →`):
  a self-contained clean-room Eurorack modular synthesizer (`daw/js/modular_audio.js`, `daw/js/modular_cables.js`,
  `daw/js/modular_rack.js`, `daw/css/modular_rack.css`) with 22-node Verlet physics braided patch cables (color-coded
  live signal-flow pulses for audio/CV/gate, drag jack-to-jack, right-click or double-click unplug, 50-step undo/redo),
  10 core modules arranged in a compact proportional 20-track Eurorack grid (Unison VCO + Sub + FM, LFO, ADSR Envelope,
  24dB/12dB Filter with live frequency response curve, Analog Drum Synth, Ping-Pong Tape Delay, Chamber Reverb, 4-Ch
  Mixer, P31 Phosphor CRT Monitor with Scope/FFT/VU, and a full-width horizontal 16-step Sequencer going left-to-right),
  native MIDI/tempo/preset wiring, 5 built-in presets, and JSON preset import/export.
- **Photorealistic Hardware Craft & P31 CRT Metering** (`daw/js/crt_meters.js`, `daw/css/hardware_craft.css`,
  `daw/assets/hw/*.webp` — 9 original clean-room WebP sprites totaling 79.6 KB): upgrades Studio's synth and FX device
  cards with brushed anodized aluminum faceplates, oiled walnut accent cheeks, rotating CNC knurled knobs, 3.5mm patch
  jack badges, jeweled amber pilot lamps, and live P31 green phosphor CRT scope/FFT/VU widgets while preserving
  `--ui-scale` (70%–130% zoom) and zero-clipping layout invariants across all themes.
- **DJ Mode Hardware Console** (`daw/js/dj_hardware.js`, `daw/css/dj_hardware.css`): upgrades DJ Mode with brushed
  aluminum & walnut deck/mixer faceplates, dual machined jog wheels with live illuminated platter rings, backlit
  Play/Cue/Sync and 4× Hot-Cue pads per deck, CNC knurled EQ/filter/FX knobs, machined channel faders and crossfader,
  and warm LED + P31 CRT stereo metering.
- `hypnomix logic status | read | set` (beta): a live link to the project open in the DAW whose projects are `.logicx`
  packages. `read` lists tracks (fader in dB, pan, mute, solo), tempo and markers, optionally each track's inserts and
  the readable stock plug-in parameters, beside HypnoMix's own read of the saved package, with every disagreement
  flagged. `set` makes one fader, pan or mute move: previewed, approved, written, read back, and reported as State A
  (written and read back), B (not verified) or C (failed); a fader move is at most 3 dB and a pan move 0.25 per run, the
  value before is re-checked, nothing is saved, and each run prints the command that puts it back. It runs the
  logic-pro-mcp server (MIT, built separately, not shipped) and needs Accessibility and Automation permissions. dB use
  the DAW's fader law measured step by step on a live project; pan reads as the DAW shows it (C at centre); live
  tracks pair with the saved file by position when names repeat, with internal objects listed apart. Operations that
  can fall back to keystrokes (mute) are refused unless the DAW is the app in front, and HypnoMix never brings it
  forward or saves. Checked live: fader and pan moves written, read back and put back; see `docs/LOGIC.md`.
- Roadmap: live control for that DAW is in progress (beta), and a new later entry for a pattern-based DAW driven
  through the flstudio-mcp controller script.
- Intel macOS 12.7.6 (Monterey) compatibility: replaced Studio JS RegExp lookbehinds that failed to parse in macOS 12's
  system WKWebView (Safari 15.6.1), precomputed `--glass-pop` theme tokens, added Safari 15.6.1 fallbacks for every
  `color-mix()` rule, `-webkit-backdrop-filter` prefixes on modal overlays, and `@supports not (container-type: inline-size)`
  responsive layout fallbacks. Added `packaging/mac/check_minos.py` to `packaging/mac/build_dmg.sh` so Mac installers fail
  the build if any Mach-O exceeds `minos 12.0` or lacks the target architecture slice.

## [1.1.1] - 2026-12-07

Fixes the four known issues from 1.1.0, makes clip launching feel instant, and polishes how Studio looks, feels and
sounds. HypnoMix Studio gets engine 0.5.1. Windows and Intel Mac fixes from a platform audit, and the test runs are
green on macOS and Windows again.

### Fixed (the 1.1.0 known issues)

- Recording takes as FLAC is back. Engine 0.5.1 writes a second FLAC take recorded while the first one plays, and
  takes that peak above 0 dBFS no longer stop the write. FLAC has no 32-bit float, so a 32-bit FLAC choice records 24-bit.
- Auto Scenes names its scenes from the song's markers (Verse, Chorus…), and falls back to numbered names.
- After a session is opened again, the Session view's scene panel shows the scenes' saved names.
- On the very first load, the setup wizard no longer blocks Studio. It waits as a small card at the bottom right and
  steps aside when a Studio dialog opens.

### Session view

- A launched clip or scene shows as queued at once, instead of about a tenth of a second later. If the engine
  refuses the launch, the slot goes back.
- Stopping a clip whose launch quantise is None stops it at once, as in Live.
- Undo and redo never wait forever: if an edit is still on its way to the engine they say so and you can try again.
  Undo during a fader drag waits for the drag to end.
- Copying, moving and inserting in one tab no longer says "That slot changed in another window" by mistake.
- Clips and scenes can't be launched while an export is running.

### Look, feel and sound

- The "New here?" tour offer sits at the bottom right, clear of the Library, and Esc dismisses it.
- Keyboard: fine-adjust and reset faders and pans in the Mixer, move through the launch options popover, and
  browse the Library with the arrow keys. A missing Library folder can be found again.
- Studio fits phone screens down to 320 px wide without sideways scrolling. Plainer error messages in export, Compose
  and DJ dialogs.
- The demo song no longer clips (it peaks at -1.5 dBTP). Previews, the metronome, sound demos and A/B pairs start and
  end without clicks and stay under -1 dBTP. High-sample-rate previews are resampled cleanly. The metronome's
  downbeat is accented.

### Windows and Intel Mac

- Engine signatures are checked without OpenSSL, so they verify on Windows and on stock macOS.
- Folder and song names that Windows reserves (CON, NUL, COM1…) are made safe.
- Installing over a running copy on Windows no longer hangs on an unsaved-session prompt during silent updates.
- The Windows engine's helper tools find their own libraries. Swapping in a new engine retries when antivirus holds
  the folder.
- Rosetta is detected even when `/usr/sbin` is not on the path. Prerelease engine versions sort correctly.
- Audio previews answer every kind of byte-range request browsers send.

## [1.1.0] - 2026-12-06

HypnoMix Studio gets engine 0.5.0: new record formats, MIDI controller lanes, live warping, Simpler and Sampler, and stems as FLAC or MP3. Auto Scenes, the Workshop and a DJ tab in the Session view are new. A QA pass fixed 49 bugs.

The Session view now works like Live's: clicks during playback launch on the quantise boundary, every playing track lights up, a track keeps its Arrangement until you launch one of its clips, and Arrangement Record captures a Session performance. An overnight break-it pass hardened the app and engine against freezes and crashes.

### Session view and reliability

- Launching, stopping and scenes follow Live's timing during playback, with every playing track, group and scene shown as playing.
- Back to Arrangement and Arrangement Record behave as in Live, including per-track handover and record across loops.
- Stopping takes about 50 ms. Undo, edits and transport stay responsive and recover by themselves when the engine is slow.
- Edits from two open tabs no longer overwrite each other.
- The engine no longer crashes on quit after reopening a session, or when recording starts.

### Added

- Engine 0.5.0 in HypnoMix Studio. Record takes as WAV or AIFF at 16, 24 or 32-bit float, with or without short fades.
- MIDI controller lanes. Pitch bend, slide and pressure lanes write real MIDI controllers. Duplicating notes copies their lanes.
- Live warping. Pick a warp mode by Live's names, including Re-Pitch, which you hear as varispeed. Tempo changes follow the warp.
- HypnoMix Simpler and Sampler. Load a sample from the Browser, see its waveform, set start and end, and choose a mode.
- Stems export as FLAC or MP3, as well as WAV.
- Switch the audio device while the engine runs, when the engine supports it. No restart needed.
- Auto Scenes. Studio finds the song's sections and slices them into Session scenes you can launch.
- The Workshop: tools and a Workshop tab that make new parts, textures and spaces from your own song, by rule. Its Sampler card plays a kept part (or a .mid file) on a sound made from a short recording.
- Studio's generative view is now called Compose (✦ Compose, ⌘7).
- A DJ Mode tab under the Session view's clip grid.
- A fill timeline for HypnoMix Turnaround.
- `colour` works on HypnoMix Studio sessions. `colour double` adds an instrument doubling a line in Live sets.
- `cliplevel` and `clipmatch --project` work on REAPER projects and HypnoMix Studio sessions.
- Autosave in Studio, an Ableton Push 3 preset in the MIDI Map panel, and rainbow track colours. A group bus wears its first track's colour.
- Studio engines for Windows x64 and Intel Macs (BETA).

### Changed

- HypnoMix Studio needs macOS 13 or later on Apple silicon. Intel Mac and Windows Studio engines are BETA.
- Monitoring reads In, Auto and Off everywhere. Crop Clip trims only.
- A group's tracks sit together under its bus.
- The Store drops entries that broke its rules. Browser entries for removed Store items are gone too.
- DJ Mode adds The Entrancer to the bus only when you turn DJ Mode on, never on page load.

### Fixed

- From 1.1.0 on, opening an older copy of HypnoMix no longer deletes a newer HypnoMix Studio engine: it removes only older engines (copies of 1.0.x can still remove a newer engine, so delete old app copies after updating). A prerelease engine now counts as older than its final version.
- 49 bugs from the 1.0.3 QA pass, across clip editing, the Session view, DJ Mode, review and the web app.
- A session opens clean: it is not marked unsaved just by opening it.
- Discarded or saved work no longer comes back from a recovery copy.
- Enter in a dialog's text box presses its OK button.
- The phone layout's status bar wraps instead of running off the screen.

### Known issues

- Recording takes as FLAC is turned off for now: with engine 0.5.0 a second FLAC take recorded while the first one plays is not written to disk. Takes are recorded as WAV (or AIFF); a saved FLAC choice records WAV. Exporting as FLAC works. Fixed in 1.1.1.
- Auto Scenes does not use the song's markers to name its scenes. Fixed in 1.1.1.
- After a session is opened again, the Session view's scene panel shows "Scene 1", "Scene 2"… instead of the scenes' names. Fixed in 1.1.1.
- On the very first load, the setup wizard stays over Studio and blocks its dialogs until you finish or skip it. Fixed in 1.1.1.

## [1.0.3] - 2026-12-05

Intel Mac installers are back alongside Apple silicon and Windows, plus Bluetooth CoreAudio support, DAW Emulator modes, 12 distinct themes, lower-latency meters, multi-instrument pitch review sub-options, and Arrange/Mixer workflow upgrades.

### Added

- Intel Mac (`x86_64`) installer builds restored alongside Apple silicon (`arm64`) and Windows.
- Automatic macOS CoreAudio output bridge (`ensure_coreaudio_output_bridge`) with real-time sample-rate conversion for Bluetooth speakers/cars and automatic fallback when a saved device is unavailable.
- DAW Emulator Mode (`⇧⌘E`) switching UI layout, hotkeys, and timeline behaviors.
- Expanded theme collection: Session Classic (mid-gray), Session Mid-Dark, Deep Midnight, Cool Slate, Analog Console, Forest, Crimson, Psychedelic Future, and Maximum Rainbow.
- Multi-instrument pitch checking (vocals, strings/violins, brass, guitar, bass, keys, or individual session tracks) and expandable per-category sub-options in Review.
- Live-style Insert Marker playhead behavior (single-click sets insert marker without jumping playhead; double-click or ruler scrubs playhead), `Shift+A` automation toggle, `Shift+scroll` vertical track height, `⇧⌘G` ungroup, `⇧⌘M` insert empty MIDI clip, global `⌘U` quantize, Crop Clip, Session-view clip keys, and 16px double-click-to-expand mini-bars for muted tracks.

### Fixed

- Unblocked WKWebView's loopback WebSocket meter stream in CSP (`connect-src`), enabled `TCP_NODELAY` on the meter relay, removed double-smoothing and per-frame allocations, and throttled peak readout DOM writes for snappier mixer meters.
- Fixed mixer strip minimum-width overlap, moved M/S/Arm/Freeze and A/B buttons cleanly beneath the shortened fader, and expanded track names to full strip width.
- Condensed plugin device cards by removing unused latency diagnostic side columns and tightening visualizer/parameter padding.
- Fixed DJ Mode Slow-Mo popover shifting left when opened, track-delete crash after generator history entries, duplicate `⌘L` loop sync, Solo latch key lookup, and failed undo/redo stack preservation.

## [1.0.2] - 2026-12-04

Dubstep Mode in DJ Mode, a one-click start for the Generative AI sidebar, a clearer AI Listener report and mixer fixes. Mac installers are now for Apple silicon only.

### Added

- Dubstep Mode was rebuilt: it is off until switched on, defaults to the Bass bus working on bass and drums (vocals untouched), skips muted bass tracks, sits before the mastering plug-in or limiter on the Master, and adds a disperser, a Phrase Morph slider and presets in the style of well-known bass-music artists.
- Arrange: select part of a clip by time and copy, cut or paste over it; a centre handle bends fade curves; Shift + two-finger scroll zooms around the pointer.
- Mixer: an optional Rainbow meter from the fader or meter right-click menu. Right-click the LL button for Ultra Low-Latency, which bypasses heavy plug-ins on every track.
- DJ Mode: choose which instruments the DJ Filter touches. Session view can fill its scenes from the song.
- A new app icon.
- Dubstep Mode inside DJ Mode, played through the new HypnoMix Dubstep effect (`hypnomix/ardour/lua/hypnomix_dubstep.lua`, with an offline twin in `hypnomix/session/dubstep_fx.py`): rhythmic wobble filter with an automatic pattern, talking growl, grit, chop, sidechain pump, throw delay, reverb and a soft ceiling, with presets. The sub bass stays clean and mono.
- DJ Mode knobs: draggable Min/Max dots on each knob's arc, an always-shown Auto toggle, and a Slow-Mo speed per knob.
- Generative AI sidebar: built-in and saved presets and a One-Click Auto-Remix button.
- AI Listener in Studio's Review view: a summary card with separate mix and mastering recommendations.

### Fixed

- The mixer's meter scale lines up with the fader, and strips fill the full height.
- Third-party plug-in windows come to the front when opened.
- Saving clears the unsaved mark reliably, and AI-made tracks always route to the Master.
- Turning DJ Mode or Dubstep Mode off turns off every one of its effects, on the Master and on tracks.
- Studio mixer: footer buttons no longer overflow when the mixer is narrow, strips line up the same way on tracks, buses and Master, the latency pill is gone, and the track name sits under the fader.
- The engine pop-up's footer buttons no longer run off its left edge.

### Changed

- The installer workflow builds Mac installers for Apple silicon only. Intel Macs stay on v1.0.0 or run from source; `packaging/mac/build_dmg.sh` can still build x86_64.
- The tests workflow caches its Python dependencies.

## [1.0.1] - 2026-12-03

A reliability release with one new experimental feature, the Generative AI sidebar. It adds safer saving, a sturdier HypnoMix Studio engine and fixes found by a full review of 1.0.0.

### Fixed

- Sets that HypnoMix writes are saved safely: a crash or a full disk can no longer leave half a file. An older file with the same name is kept as `.prev`, and the set you started from is never written over.
- Every set HypnoMix writes now gets the same Live version check, not only the first.
- `render` keeps the pitch of looped clips with several warp markers, on a computer without Rubber Band and when Rubber Band fails. A clip that still cannot is named in the render report.
- Scans no longer crash with exit 139 when several commands run together. Compiled code is cached once per library version, one command writes it at a time, a command that crashes is run once more, and one that hangs is stopped after an hour.
- Studio crash autosave now saves for real. It writes a checked file, says "Autosaved" only when the file exists, and is offered when the engine starts again. Slow tools get 35 seconds before they time out.
- The Studio CPU meter shows a percent, not 100 times too much, and shows a count of dropouts next to it.
- Studio says why the engine stopped, keeps recovered work marked as unsaved, and never offers the same work twice.
- Studio text prompts work in the Mac app. Tab switches views only when no field is focused. A broken panel no longer stops the others from updating. The metronome stays in time.
- The app's pages load faster and show clear "stopped" and "restarted" banners and an error state per tab.
- The Entrancer in HypnoMix Studio no longer clicks when its filters, delay or reverb change.
- Entrancer for REAPER: the reverb never adds gain, the output has a soft ceiling at 0 dBFS, and bar length follows the time signature.
- Turnaround for REAPER: a preset applies only when you move the Preset slider, not when a project loads. Buffers follow the sample rate, and 3/4 and 6/8 work.
- HypnoMix Main for REAPER shows integrated loudness and true peak.
- The Live remote script is sturdier: it limits its work per tick, keeps running after an error, and answers the program that asked.
- Windows: if the installer fails, HypnoMix does not open a half-installed app, and an offered version that is not newer is refused. Backups of the Live remote script are kept in the HypnoMix folder, not in Live's.

### Changed

- The wiki now includes the changelog and the security notes, and its links from the docs to the guides work.
- Publishing a release now checks that the tests and installers passed for that commit.

### Added

- Generative AI sidebar in HypnoMix Studio (experimental): analyses a song and builds a remix around it in sixteen styles, as key-locked stems blended to the song's loudness, as editable MIDI tracks, or by transforming the existing tracks with effects. Works with installed synth plug-ins or with built-in sound. Not offered for REAPER.
- DJ Mode: a Wet/Dry level for each knob, with recommended starting values, and Slow-Mo refinements.
- Wiki articles for the tempo follower and the Live chat device.
- Studio's browser lists External Projects from other DAWs, linked or copied.
- The Studio assistant panel can be resized by dragging.
- A security policy and a licence list for the bundled libraries.

### Studio engine 0.4.0 (Apple-silicon Macs only)

- Before the engine stops by itself (device lost, sample-rate change, a hung plug-in, an error), it writes a recovery copy. Your unsaved work is back when it restarts.
- Autosave now runs during playback too.
- A very long track name no longer crashes the engine, and a tool that fails now answers with an error instead of taking the engine down.
- CPU load and the dropout count are reported to the app.
- Looped MPE notes no longer stick or keep old expression when a loop wraps.
- A metronome and count-in.
- MIDI note add and edit, MIDI controllers, pitch bend and pressure, and MIDI file import.
- Session templates, Save As that leaves linked audio where it is, and time insert and delete.
- Region tools: rename, reverse, slip, consolidate and track delay.
- Plug-in presets: list, load and save. Track gain in dB.
- A map of how each plug-in format reads per-note expression.
- Moving or switching off the loop while playing no longer leaves stuck or doubled MIDI notes, and notes you are playing live are not cut when the loop wraps.
- Editing a session from the assistant or the app while it plays is safer: every edit now runs on the engine's main thread.
- Audio meters and devices that are removed are no longer freed while the audio thread may still use them.

### Known limits

- The installers are not code-signed. See the release notes for how to open the app.
- Studio's engine 0.4.0 is for Apple-silicon Macs only. Intel Macs and Windows keep HypnoMix Standalone.
- Without Rubber Band, hits on clips with several warp markers can land up to about 15 ms off. The pitch is kept.
- The REAPER JSFX changes and the Live remote script changes were checked by tests and models, not all by ear in the DAW.

## [1.0.0] - 2026-12-02

- DJ Mode drives the real HypnoMix Entrancer Lua plug-in, with Turnaround presets and Fill Now in the Browser.
- HypnoMix Studio gets an Arranger panel and an assistant tool that drives it.
- Importing a Live set now carries Compressor, Delay, Echo, Reverb, Channel EQ, Gate, Multiband, Auto Filter, Chorus and racks, and the default drum kit plays.
- Loop sets find song parts, fill 8-scene rows, and score tune and timing.
- Studio settings, reactive stock visualisers, an opt-in generative music mode and a low-latency mode.
- Review offers several AI Listeners, with the Hybrid listener as the default, and per-model reports.
- Studio gets clip and MIDI editors, a Session mixer, marquee selection and a 145% default zoom.
- The installed AI CLI provider supports the Antigravity (Neon) CLI.
- Mac app: live engine fixes and a WKWebView test harness.
- Publishing a release checks the publisher signature before the draft goes public.

## [0.4.5] - 2026-11-29

- Version bump.

## [0.4.4] - 2026-11-29

- Version bump.

## [0.4.3] - 2026-11-29

- Engine 0.3.0 manifest for Apple silicon updated, with sfizz.lv2 included.

## [0.4.2] - 2026-11-27

- Automation and tempo round, harmony tools, top bar; engine 0.2.0.
