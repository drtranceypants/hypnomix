# Third-party code

## AbletonOSC (bundled) & LiveOSCQuery (optional transport, not bundled)
`hypnomix/remote_script/AbletonOSC` is [AbletonOSC](https://github.com/ideoforms/AbletonOSC) by its contributors,
MIT licence (its copyright notice and licence are in its `LICENSE.md`, which stays with it). It includes python-osc (Unlicense).

`hypnomix/live/oscquery.py` also supports [LiveOSCQuery](https://github.com/gluon/LiveOSCQuery) by Julien Bayle
(MIT licence, Ableton Live 12.1+, HTTP/WS port 7120 + UDP port 7121) as an optional auto-detected transport with
targeted-subtree queries and a 2 MiB response guard; LiveOSCQuery itself is installed separately by the user.

HypnoMix's changes, each marked `hypnomix patch` in the source:
- `abletonosc/resolve.py`: negative track ids address the master (-1) and return tracks (-2, -3, …)
- `abletonosc/track.py`: `/live/track/get/volume_string` (fader value as Live displays it, for exact dB);
  arrangement clip gain get/set, gain display strings and end times
- `abletonosc/osc_server.py`: listens on 127.0.0.1 only

## logic-pro-mcp (not bundled)
`hypnomix logic` starts the [logic-pro-mcp](https://github.com/MongLong0214/logic-pro-mcp) server by its contributors (MIT
licence), which the person builds and keeps outside HypnoMix; none of its code is in this repository. HypnoMix's client
(`hypnomix/logic/`) follows its design: its tools and resources, and its Honest Contract (a write is State A only when
it was read back). Its copyright notice and licence stay with it, in its `LICENSE`.

## Airwindows BezEQ4 (MIT port)
`hypnomix/core/dsp.py` (`bez_eq4`) includes a zero-latency 4-band Bezier-spline tone-shaping EQ ported from
[Airwindows BezEQ4](https://github.com/airwindows/airwindows/tree/master/plugins/LinuxVST/src/BezEQ4) by Chris Johnson
(Airwindows), MIT licence.

## Open-source Dubstep DSP Toolchest (reference repositories, not bundled)
HypnoBass Dubstep Mode and The Hypnotizer DJ Dubstep Audio FX were developed and benchmarked against open-source DSP
reference repositories (kept outside this MIT repository; none of their GPL source code is bundled in HypnoMix):
- [SST Filters](https://github.com/surge-synthesizer/sst-filters), [SST Waveshapers](https://github.com/surge-synthesizer/sst-waveshapers), and [SST Effects](https://github.com/surge-synthesizer/sst-effects) by the Surge Synthesizer Team (Paul Walker and contributors, GPL-3.0)
- [BYOD](https://github.com/Chowdhury-DSP/BYOD) by Jatin Chowdhury / Chowdhury DSP (GPL-3.0)
- [Airwindows](https://github.com/airwindows/airwindows) by Chris Johnson (MIT)
- [Diopser](https://github.com/robbert-vdh/diopser) by Robbert van der Helm (GPL-3.0)
- [Vital](https://github.com/mtytel/vital) by Matt Tytel (GPL-3.0)

## SuperDuper DSP (reference algorithm benchmark, not bundled)
`hypnomix/engineer/masking.py` (`is_return_stem`, `buried_parts`, `sum_deficit_db`) draws inspiration from the open-source
mix-map masking and median-normalized sum-deficit phase cancellation concepts in
[SuperDuper DSP](https://github.com/fortunto2/superduper-dsp) (`synth-core/src/mixmap.rs`, MIT licence); none of its
Rust source code or binaries are bundled in HypnoMix.

## MuScriptor & Dettato (optional local Audio-to-MIDI engines, not bundled)
`hypnomix/ears/midi.py` and `hypnomix/studio/audio_to_midi.py` can optionally invoke:
- [Dettato](https://github.com/kobimusic/dettato) by KobiMusic / Nathan Mills (**Apache-2.0** code and model weights,
  optional `dettato` extra, Python 3.10+) for local multi-instrument + drum transcription.
- A user-installed [MuScriptor](https://github.com/muscriptor/muscriptor) CLI (MIT code by Kyutai and Mirelo; model
  weights downloaded separately by the user under their own CC BY-NC 4.0 licence).
Neither engine's code nor model weights are bundled in HypnoMix.

## HypnoMix's own plug-ins: SDKs fetched at build time (`native/`)
The plug-ins in `native/` (HypnoBass, HypnoBoard, HypnoHarmony, HypnoJam, HypnoMaster, HypnoChannel, HypnoVocal,
HypnoBalance, The Hypnotizer) are MIT code written for HypnoMix. They are built in CI and carried inside the installers. CMake
downloads these at the pinned versions while building; none of their source is stored in this repository:
- [CLAP](https://github.com/free-audio/clap) 1.2.11 by Alexandre Bique and contributors (free-audio), MIT licence.
- [clap-wrapper](https://github.com/free-audio/clap-wrapper) v0.11.0 by defiantnerd, Paul Walker and contributors
  (free-audio), MIT licence. It wraps a CLAP plug-in as VST3 and Audio Unit, and fetches the two SDKs below at the versions it pins.
  `native/tools/patch_clap_wrapper_au_defaults.cmake` and `native/the-hypnotizer-daw/cmake/patch_clap_wrapper_clump_race.cmake`
  patch two bugs in it at configure time (each patch is explained in its file).
- [VST3 SDK](https://github.com/steinbergmedia/vst3sdk) v3.8.0_build_66 by Steinberg Media Technologies GmbH, used by the VST3
  builds. From version 3.8 it is licensed under the MIT licence (its `LICENSE.txt`). It is fetched with its submodules at
  build time, pinned in one place (`native/tools/hypnomix_vst3_sdk.cmake`). "VST" is a trademark of Steinberg Media
  Technologies GmbH.
- [AudioUnitSDK](https://github.com/apple/AudioUnitSDK) 1.1.0 by Apple Inc., Apache-2.0 licence, used by the Audio Unit
  builds on macOS.
- HypnoJam's separate AI engine (`native/hypnojam/daemon`) would use Google's Magenta RealTime model, TensorFlow Lite, MLX,
  Abseil and SentencePiece (Apache-2.0 each). The engine and the model are not built in CI and are not in the installers; they
  are an optional download, so their notices ship with that download.

## stems.cpp (optional native stem-separation CLI, MIT)
`hypnomix/ears/separate.py` and `hypnomix/app/daw_stems.py` automatically use a locally installed
[stems.cpp](https://github.com/betweentwomidnights/stems.cpp) (`stems-split`) binary and MIT-licensed GGUF checkpoints
when present in `~/.hypnomix/bin/` and `~/.hypnomix/models/stems/` (zero Python ML dependencies at inference time):
- **stems.cpp** by `ath (tinycrops)` and `betweentwomidnights` (`thepatch`), built on GGML — **MIT licence**.
- **HTDemucs v4** (`htdemucs`, `htdemucs_6s`) by Meta Research — **MIT licence**.
- **Mel-Band RoFormer** (`mel_band_roformer_kim`) by KimberleyJSN — **MIT licence**.
- Neither `stems.cpp` source nor model weights are checked into this repository; HypnoMix stays **MIT** and invokes `stems-split` as a separate CLI process when installed.

## Dependencies
numpy, scipy (BSD) · soundfile (BSD) · sounddevice (MIT) · pyloudnorm (MIT) · librosa (ISC) ·
matplotlib (PSF-based) · python-osc (Unlicense) · noisereduce (MIT).

Optional extras install separately and keep their own licences: matchering (GPL-3.0),
audio-separator / BS-RoFormer (MIT; optional `ml` extra for vocal/instrumental and stem separation, alongside Demucs, MIT, when used for 4-/6-stem separation),
basic-pitch (Apache-2.0; Spotify Audio Intelligence Lab, optional `ml` extra for audio-to-MIDI transcription),
pedalboard (GPL-3.0; Spotify Audio Intelligence Lab, optional `plugins` extra used by `hypnomix plugrender` to host VST3 and AU plug-ins).

External and companion open-source audio tools and standards supported by HypnoMix (installed separately by the user or bundled in the Studio engine kit under their own licences):
- [Rubber Band Library](https://breakfastquay.com/rubberband/) (GPL-2.0 or later) — time-stretching and pitch-shifting (`tune`, `vocalign`, warp rendering)
- [sfizz](https://sfz.tools/sfizz/) (BSD-2-Clause) — SFZ instrument sampler (`sfizz.lv2` in the Studio engine kit)
- [Dragonfly Reverb](https://michaelwillis.github.io/dragonfly-reverb/) (GPL-3.0) — open-source Hall, Room, Plate and Early Reflections reverb suite
- [Ableton Link](https://ableton.github.io/link/) (GPL-2.0 or later) — local network tempo, beat and phase sync
- [CLAP](https://github.com/free-audio/clap) (MIT) — open audio plug-in standard

## Embedded HypnoJam: Magenta RealTime 3 & mrt.cpp (optional local accompaniment engine)
HypnoDAW's embedded **HypnoJam** accompaniment mode (`hypnomix/app/daw_hypnojam.py`) runs open-weights **Magenta RealTime 3 (MRT3)** locally via **`mrt.cpp` v0.5.0** (Apple Silicon Metal, Windows CUDA/Vulkan, Linux Vulkan) or the optional local Apple Silicon MLX sidecar:
- **Magenta RealTime 3 (MRT3)** by the Google DeepMind Magenta Team — code under the **Apache License 2.0**, open model weights under **Creative Commons Attribution 4.0 International (CC-BY-4.0)**. Model card, code, and paper: https://magenta.withgoogle.com/mrt3 · https://github.com/magenta/magenta-realtime · https://arxiv.org/abs/2508.04651.
- **Apple MLX** by Apple ML Research (`ml-explore`) — **MIT licence**, optional Apple Silicon array/inference runtime: https://github.com/ml-explore/mlx.
- **mrt.cpp** (`v0.5.0`) by Kev (`betweentwomidnights` / The Patch) — **MIT licence**, cross-platform GGML runtime (`darius` / `mrt-generate` / `libmrt-runtime`) for Magenta RealTime 3 across Apple Silicon Metal, Windows CUDA/Vulkan, and Linux Vulkan: https://github.com/betweentwomidnights/mrt.cpp · GGUF weights: https://huggingface.co/thepatch/Magenta-RealTime-3-GGUF.
- Neither the MRT3 model weights nor the MLX/GGML runtime binaries are checked into this repository; HypnoMix itself stays **MIT** and only supervises a locally installed sidecar when the person opens HypnoJam.

## In the installers (packaging/)
The Mac .dmg and Windows setup .exe also carry, unchanged, each under its own licence:
- CPython (PSF License), as built by [python-build-standalone](https://github.com/astral-sh/python-build-standalone)
  (MIT / Apache-2.0), with the packages above and the `assistant` and `critique` extras (anthropic, openai: MIT / Apache-2.0)
- an FFmpeg program (`bin/ffmpeg`) from [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg)'s builds. FFmpeg is
  LGPL/GPL software run as a separate program; its source is at https://ffmpeg.org/download.html and the build scripts
  at https://github.com/imageio/imageio-binaries
- the **Rubber Band** command-line program (`bin/rubberband`, `bin\rubberband.exe`), version 4.0.0, the official build by
  Chris Cannam / Particular Programs Ltd (Breakfast Quay), https://breakfastquay.com/rubberband/. It is **GPL-2.0-or-later**
  software, shipped unchanged and run as a separate program (HypnoMix calls it by name for tune, vocal alignment, formant
  shifts and warp renders), so HypnoMix itself stays MIT. Its licence text and the source offer are in
  `licenses/rubberband/` inside the app (`COPYING`, `SOURCE.txt`); the exact source, `rubberband-4.0.0.tar.bz2`, is attached
  to every GitHub release next to the installers and is at https://breakfastquay.com/files/releases/rubberband-4.0.0.tar.bz2.
  On Windows it comes with `sndfile.dll` (libsndfile, LGPL-2.1 or later, https://github.com/libsndfile/libsndfile)
- libsndfile (LGPL-2.1 or later), inside the soundfile wheel (`_soundfile_data`); its licence text is `COPYING` there
- soxr (LGPL-2.1 or later), a librosa dependency
- PortAudio (MIT), inside the sounddevice wheel (`_sounddevice_data`)
- numba and llvmlite (BSD-2-Clause), with librosa
- Pillow (HPND licence), a matplotlib dependency
- DejaVu fonts (Bitstream Vera licence, with DejaVu's additions in the public domain), shipped in matplotlib's `mpl-data`
- pip (MIT), so Setup's extras install with the app's own Python

## HypnoDAW: built on Ardour (HypnoDAW installer & HypnoMix add-on)
HypnoDAW is our full desktop DAW, built on **Ardour** (https://ardour.org), a free open-source DAW under the GNU General
Public License. This is the notice of that origin and of its licence. Two separate installers ship per platform:
**HypnoDAW** (which bundles the verified engine kit inside the app alongside its `COPYING` and `SOURCE.txt` so the DAW opens
immediately) and **HypnoMix** (Plugin Suite and DAW companion — pure MIT, with no engine bundled; HypnoDAW remains available on demand from Setup).
The engine is a separate program, a rebranded fork of Ardour, under the **GNU General Public License, version 2 or later**
(plus the licences of the libraries in its kit, GPL and LGPL ones among them). HypnoMix itself stays **MIT**.

- It is a program of its own, started by the app as a separate process and spoken to over a local connection (MCP over
  HTTP on this computer, loopback only). HypnoMix contains none of the engine's code and none of its libraries, and
  nothing of HypnoMix is linked into it. The HypnoMix installer does not carry it; the HypnoDAW installer bundles the verified
  kit as a separate program alongside `COPYING` and `SOURCE.txt`. `hypnomix/app/engine_addon.py` fetches it on demand in
  Standalone installs (https, a size limit and a deadline, only from the address and with the SHA-256 in the manifest shipped
  inside the app, checked before anything is unpacked), unpacks it safely and puts it under `engine/<version>/` in HypnoMix's
  own folder (`~/.hypnomix` unless `HYPNOMIX_HOME` says otherwise); `hypnomix/app/daw.py` only starts, watches and stops it.
- The kit is built in the engine's own source tree (`tools/osx_build --hypnomix`, which writes `HypnomixEngine`).
  `packaging/mac/build_engine_archive.sh` and `packaging/fetch_engine_kit.py` refuse to package or bundle a kit unless it
  carries its licence text (`COPYING`) and a source notice (`SOURCE.txt`), and refuse a kit with the builder's home path or
  login name inside it; the app checks the licence text and the source notice again on what it downloaded, and does not put
  the engine in place without them.
- **Source:** the engine's source is public at https://github.com/drtranceypants/hypnomix-daw (GNU General Public
  License, version 2 or later). The archives — engine 0.5.2 for Apple-silicon Macs (`mac-arm64`) and 0.5.1 beta for Intel Macs
  (`mac-intel`) and Windows (`windows-x64`) — are on the HypnoMix release page; there is no engine for Linux yet. Each
  archive's `SOURCE.txt` says where the exact source of that build is.
- Not checked yet, and said so in the docs: playback and recording through a real sound card, real MPE controllers, signing and
  notarising the engine, and Intel Macs.

## Sounds in HypnoDAW's browser
The built-in loops, kits and hits are synthesised by HypnoMix's own code (`hypnomix/app/daw_sounds.py`) when asked for:
no recording by anyone else is in them, so they carry no licence of their own and are free to use in anything. A
built-in kit written as a SoundFont file for a drum track is made the same way.

**Starter Hip Hop Drums** (`hypnomix/app/sounds/starter-hip-hop-drums/`, 52 FLAC files, 1,861,470 bytes) comes with the
app. Licence: Creative Commons 0 1.0 (public domain dedication), no credit required. Source: the samples bundled with
Sonic Pi, <https://github.com/sonic-pi-net/sonic-pi>, folder `etc/samples`, commit
`25baaed3c28003bf141f591081217136194b0d69`; that folder's README states that the samples "are from freesound.org and have
also been placed in the public domain via the Creative Commons 0 License". The files are byte-for-byte as published
there; only their names were changed to say what each one is. `MANIFEST.json` in the pack lists every file's published
name, size and SHA-256, and `NOTES.txt` carries the licence statement. One file of the approved list was left out
because the README marks its source link as dead. Some of the hits were probably recorded from drum machines by the
people who published them as CC0; that could not be checked further.

A sound pack that is added later lives in its own folder (`sounds/packs/<pack>/` in HypnoMix's folder) with a
`pack.json` naming its `name`, `licence`, `credit` and `url`; the browser shows that licence and credit beside each of
its sounds. Sounds listed from other music programs on the person's computer are only read where they are; their own
programs' terms apply to them.


### Optional Local Generative AI Models (User-Installed via Setup → Extras / Store)
- **ACE-Step 1.5, native** (AI Arranger). Its program, `ace-server`, comes with the installers; its models are downloaded only when
  the person asks. All licence texts: `hypnomix/app/notices/ace-step-native.txt` (shown before the download, copied beside the
  program and the models).
  - **ACE-Step 1.5**, the model: MIT, by ACE-Step (<https://github.com/ace-step/ACE-Step-1.5>). The GGUF files are a conversion
    published at <https://huggingface.co/Serveurperso/ACE-Step-1.5-GGUF>, revision `666ac70204440867d8c01ba4b119cc79c95b370a`.
  - **acestep.cpp** (<https://github.com/ServeurpersoCom/acestep.cpp>, commit `dea01b490beb0a58dfd6d4b8d37bfb8392236176`, with the
    patch in `packaging/acestep/`) and **GGML** in it: MIT. The small libraries inside it are listed in the notices file.
  - **Qwen3-Embedding-0.6B**, the text encoder: Apache 2.0, by Alibaba Cloud.
- **MusicGen-Melody**, the model: **CC-BY-NC-4.0, no commercial use**, by Meta AI
  (<https://huggingface.co/facebook/musicgen-melody>, revision `68d653a95788ec0d2b0abccab22c0b3a200c2d90`). An experimental option
  of the remix renderer with no button on the page. It is never part of an installer; it is fetched only when the person has
  the Python packages for it (`transformers`, Apache 2.0) and has said that they read this licence. Music made with it must not
  be used commercially.
- **ACE-Step 1.5, Python version** (`https://github.com/ace-step/ACE-Step-1.5`) — MIT, by ACE-Step. Installed from its makers only when
  the person asks.
