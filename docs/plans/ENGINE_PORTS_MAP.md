# HypnoMix Studio Engine Ports Map: Intel Mac and Windows

Engineering plan for `docs/ROADMAP.md:210-213` (item 6: "next is an engine for Intel Macs and Windows").

Today, HypnoMix Studio ships a single engine add-on archive: `mac-arm64` (`hypnomix/app/engine_addon.json:6-10`, ~29.5 MB `.tar.gz`, ~105 MB unpacked). Intel Macs (`mac-intel`) and Windows (`windows-x64`) are already recognised by `platform_key()` (`hypnomix/app/engine_addon.py:114-123`) and `PLATFORMS` (`hypnomix/app/engine_addon.py:70`), but have no manifest entries yet (`hypnomix/app/engine_addon.json:5-11`), so Setup reports that HypnoMix Studio is not available there yet (`hypnomix/app/engine_addon.py:136-144`).

All engine fork paths below are relative to the public engine repository (https://github.com/drtranceypants/hypnomix-daw, checked at `wt-round3`). All app paths are relative to this repository.

---

## 1. Current baseline (`mac-arm64`)

- **Build system**: Waf (`wscript:409` builds `hypnomix/engine`; `hypnomix/engine/wscript:13-47` builds the headless `hypnomix-engine` C++ binary).
- **Dependencies**: Homebrew on Apple Silicon (`/opt/homebrew`), configured by `hypnomix/env.sh:1-12` (`libsigc++@2`, `glibmm@2.66`, `cairomm@1.14`, `pangomm@2.46`, `libxml2`, `libarchive`, plus standard formula deps for `UUID`, `FLAC`, `FONTCONFIG`, `GLIBMM`, `GIOMM`, `GTHREAD`, `OGG`, `CURL`, `DL`, `XML`, `FFTW3F`, `LO`, `TAGLIB`, `LILV`, `RUBBERBAND`, `AUBIO`, `LRDF`, `ARCHIVE`, `VAMPSDK`, `VAMPHOSTSDK` in `hypnomix/engine/wscript:34-35`).
- **Kit assembly**: `tools/osx_packaging/osx_build --hypnomix` (`tools/osx_packaging/osx_build:83-93,537-555,762-767`) copies `hypnomix-engine` into the bundle and invokes `hypnomix/fix_bundle.py --engine-kit HypnomixEngine` (`hypnomix/fix_bundle.py:209-270`), which:
  - Copies `lib/hypnomix-engine`, module dirs (`surfaces`, `panners`, `backends`, `LV2`), and extra libs (`libardourvampplugins.dylib`, `libardourvamppyin.dylib`, `ardour-exec-wrapper`) (`hypnomix/fix_bundle.py:186-187,222-228`).
  - Computes the Mach-O dependency closure, rewrites Homebrew/`@rpath`/`@loader_path` references to `@executable_path/../lib/<name>`, strips external `LC_RPATH` entries, and ad-hoc signs all Mach-O files (`hypnomix/fix_bundle.py:98-164,231-264`).
  - Writes `bin/hypnomix-engine` as a POSIX `sh` launcher that sets `ARDOUR_DATA_PATH`, `ARDOUR_CONFIG_PATH`, `ARDOUR_INSTANT_XML_PATH`, `ARDOUR_DLL_PATH`, `VAMP_PATH`, `LADSPA_PATH`, clears `DYLD_*` and `ARDOUR_*_PATH` overrides, and `exec`s `lib/hypnomix-engine` (`hypnomix/fix_bundle.py:168-183`).
- **Archive & manifest**: `packaging/mac/build_engine_archive.sh:1-51` runs `packaging/mac/check_kit.sh:20-53` (checks `bin/hypnomix-engine`, `lib/hypnomix-engine`, `COPYING`, `SOURCE.txt`, no symlinks, no builder home path/login name), then packs a deterministic `.tar.gz` via `hypnomix/app/engine_addon.py:605-641` (`pack()`).
- **App install & launch**: `hypnomix/app/engine_addon.py:467-522` downloads over HTTPS, verifies SHA-256 before unpacking, unpacks into `<HYPNOMIX_HOME>/engine/<version>/`, runs `kit_problems()` (`hypnomix/app/engine_addon.py:380-417`), and swaps into place atomically. `hypnomix/app/daw.py:585-604` spawns `bin/hypnomix-engine --port N --parent-pid <pid> ...`.

---

## 2. Target A: Intel Mac (`mac-intel`, `x86_64`)

### 2.1 Architecture choice: separate `x86_64` archive vs Universal (`arm64` + `x86_64`)

**Recommendation: separate `mac-intel` (`x86_64`) archive**, not a universal binary.

- `engine_addon.py:114-123` already distinguishes `mac-arm64` and `mac-intel` and downloads only the matching archive.
- `packaging/mac/build_engine_archive.sh:26-33` already detects `x86_64` via `lipo -archs` and names the output `HypnoMix-engine-<ver>-mac-intel.tar.gz`.
- A universal kit would double the download (~30 MB → ~60 MB) and unpacked size (~105 MB → ~210 MB) for every Apple-silicon user with zero benefit, and would require running `lipo -create` across ~100+ Mach-O dylibs and LV2 plugins.

### 2.2 Dependency stack and where to get it

- **Source**: Homebrew for Intel (`/usr/local`) on an `x86_64` macOS runner (or under Rosetta 2 on Apple Silicon, though a native `macos-15-intel` CI runner avoids dual-Homebrew conflicts).
- **Exact formula set**: Same as `mac-arm64` (`hypnomix/env.sh:4-6`, `hypnomix/engine/wscript:34-35`):
  - Keg-only: `libsigc++@2`, `glibmm@2.66`, `cairomm@1.14`, `pangomm@2.46`, `libxml2`, `libarchive`.
  - Standard: `boost`, `glib`, `flac`, `libogg`, `libsndfile`, `fftw`, `liblo`, `taglib`, `lilv`, `rubberband`, `aubio`, `liblrdf`, `vamp-plugin-sdk`, `curl`, `fontconfig`, `pkg-config`.
- **Deployment target**: Set `MACOSX_DEPLOYMENT_TARGET=11.0` (or `12.0` to match the oldest macOS supported by Homebrew bottles) so `x86_64` binaries run on older Intel Macs without missing-symbol crashes.

### 2.3 Audio backend and licensing

- **Backend**: `CoreAudio` + `CoreMidi` (built-in macOS frameworks, `wscript:1101-1102`, `hypnomix/engine/wscript:42-44`), plus `None (Dummy)` for headless tests.
- **Licensing**: Identical to `mac-arm64` — GPLv2+ for the engine and bundled GPL/LGPL libraries; Apple system frameworks are covered by the GPL system-library exception. `COPYING` and `SOURCE.txt` remain required (`packaging/mac/check_kit.sh:27-38`).

### 2.4 Required changes in build scripts and app code

1. **`hypnomix/fix_bundle.py` (engine fork)**:
   - Line 39 hardcodes `BREW = Path("/opt/homebrew")`. On Intel Mac, Homebrew lives at `/usr/local`. While line 112 checks `d.startswith("/usr/local/")`, `find_in_brew()` (lines 77-82) only searches `BREW` (`/opt/homebrew`), so `@rpath/` lookups for Intel Homebrew dylibs fail.
   - **Fix**: Resolve `BREW` dynamically via `brew --prefix` (or `os.environ.get("HOMEBREW_PREFIX")`, falling back to `/opt/homebrew` on `arm64` and `/usr/local` on `x86_64`).
2. **`tools/osx_packaging/osx_build` (engine fork)**:
   - Lines 779-786 already detect `x86_64` and set `OSX_ARCH=x86_64`. Verify that `--hypnomix --nodmg` works cleanly on `x86_64` without invoking `harvid`/`xjadeo` or `arm64`-only flags.
3. **`packaging/mac/build_engine_archive.sh` (this repo)**:
   - Already supports `mac-intel` (`packaging/mac/build_engine_archive.sh:28,31`). No code change needed.
4. **`hypnomix/app/engine_addon.py` and `hypnomix/app/daw.py` (this repo)**:
   - **No code changes needed** for `mac-intel`. `platform_key()` returns `"mac-intel"` (`engine_addon.py:118`), `program()` returns `bin/hypnomix-engine` (`engine_addon.py:156-157`), `audio_args()` uses `CoreAudio` + `system_profiler` (`daw.py:146-176`), and `start_new_session=True` / `SIGTERM` / `--parent-pid` work identically on Intel macOS.
   - Only `hypnomix/app/engine_addon.json` needs the new `"mac-intel"` entry (`url`, `sha256`, `size`).

### 2.5 Signing and notarisation (macOS)

- **Unsigned / ad-hoc**: `hypnomix/fix_bundle.py:89-94,264` ad-hoc signs every Mach-O file (`codesign --force --sign -`). Because the app downloads the archive via Python (`engine_addon.py:495`), the unpacked files carry no `com.apple.quarantine` extended attribute (`packaging/README.md:113`), so ad-hoc signed binaries run on both Apple Silicon and Intel Macs.
- **Developer ID + notarisation** (for `docs/ROADMAP.md:216`, item 8): Sign every Mach-O in `HypnomixEngine/lib/` innermost-first with `codesign --force --timestamp --options runtime --sign "$HYPNOMIX_SIGN_ID"` (matching `tools/osx_packaging/osx_build:1057-1062` and `packaging/README.md:111-114`), zip and submit to `xcrun notarytool submit --wait` (`tools/osx_packaging/osx_build:1082`). Note: a `.tar.gz` cannot be stapled, so notarisation tickets are checked online by Gatekeeper on first run if quarantined, or bypassed when downloaded by the app without quarantine.

---

## 3. Target B: Windows (`windows-x64`)

### 3.1 Toolchain choice: MinGW-w64 (cross-compile or MSYS2) vs MSVC

**Recommendation: MinGW-w64 (`x86_64-w64-mingw32`), matching upstream.**

- **How upstream builds Windows**: Upstream builds Windows releases exclusively with **MinGW-w64** (`tools/x-win/README:1-3`, `tools/x-win/compile.sh:12-16,54-86`), cross-compiling from Linux (Debian) using `x86_64-w64-mingw32-gcc`/`g++` and `--dist-target=mingw` (`tools/x-win/compile.sh:82`), with a prebuilt dependency stack (`win-stack-w64`, built by upstream's `ardour-build-tools/win/x-mingw.sh`).
- **Why not MSVC**:
  - `wscript` has partial MSVC definitions (`wscript:979-981,1289-1295`; `wscript:1233-1244` is the MinGW block), and `hypnomix/engine/wscript:15` has an `if bld.env['build_target'] != 'msvc'` guard, but upstream does not maintain MSVC builds for the full audio/LV2/glibmm/rubberband/aubio/lilv/vamp stack. Building those 25+ autotools/meson/waf C/C++ libraries under MSVC is a multi-week maintenance burden.
  - **Two viable MinGW-w64 options**:
    1. **MSYS2 `MINGW64` (or `UCRT64`) natively on `windows-latest` CI** — pre-built pacman packages for almost every dependency (no 2-hour from-scratch dependency stack build), native Windows test execution on the same runner.
    2. **Linux cross-compile (`tools/x-win/compile.sh`)** — matches upstream's exact release pipeline, but requires maintaining `win-stack-w64` (built from source, ~1–2 hours, cached in CI) and still needs a `windows-latest` runner to run smoke tests.
  - **Recommended path**: Start with **MSYS2 `UCRT64` on `windows-latest`** (modern UCRT runtime, prebuilt packages for `glibmm`, `libsigc++`, `libxml2`, `libarchive`, `fftw`, `flac`, `libogg`, `libsndfile`, `curl`, `taglib`, `rubberband`, `portaudio`, `boost`, `aubio`, `lilv`). Fall back to Linux `x-win/compile.sh` only if a specific MSYS2 package has ABI/version mismatches (e.g. `glibmm-2.4` vs `glibmm-2.68` — note `hypnomix/env.sh:4` uses `glibmm@2.66`, which is the `glibmm-2.4` ABI!).

### 3.2 Dependency stack and where to get it

| Dependency | MSYS2 (`mingw-w64-ucrt-x86_64-*`) | Notes |
|---|---|---|
| Compiler & build | `gcc`, `pkgconf`, `python` | Plus Waf (`./waf`) |
| GLib / C++ bindings | `glib2`, `glibmm` (2.66 / 2.4 ABI), `libsigc++` (2.x) | Verify `glibmm-2.4.pc` and `sigc++-2.0.pc` (not 2.68/3.0) |
| Audio I/O & codecs | `portaudio`, `flac`, `libogg`, `libsndfile`, `fftw`, `rubberband`, `aubio`, `taglib`, `vamp-plugin-sdk` | `portaudio` in MSYS2 ships with WASAPI, DirectSound, MME, WDM-KS |
| LV2 & metadata | `lilv`, `serd`, `sord`, `sratom`, `lv2`, `liblrdf`, `liblo` | `liblrdf` / `raptor2` may need building from source if absent in MSYS2 |
| Archive / HTTP / XML | `libarchive`, `curl`, `libxml2`, `fontconfig`, `libusb` | `hypnomix/engine/wscript:34-40` |

### 3.3 Audio backend and licensing (WASAPI vs ASIO)

- **Backend in engine**: `PortAudio` (`wscript:1470,1590`, `libs/backends/portaudio/`), plus `None (Dummy)` for tests.
- **WASAPI (default, recommended for V1)**:
  - Supported out of the box by PortAudio on Windows (shared and exclusive mode), with zero proprietary SDKs and no licensing friction (PortAudio is MIT).
  - MIDI on Windows uses WinMME (`libs/backends/portaudio/winmmemidi_io.cc`), also built-in with no extra licence.
- **ASIO (licensing blocker — defer or omit)**:
  - `libs/backends/portaudio/wscript:14` enables ASIO only when `pa_asio.h` is present (`WITH_ASIO`), and `tools/x-win/compile.sh:27-28` checks for `${PREFIX}/include/pa_asio.h`.
  - **Licensing (to check before shipping ASIO)**: the ASIO SDK was long offered only under its own proprietary licence, which does not allow the headers to be redistributed with GPL source. Its publisher has since also offered it under GPLv3 (https://www.steinberg.net/developers/); the engine is GPLv2-or-later, so a GPLv3 build may be possible, but that has not been checked here. Note that upstream's cross-compile builds the PortAudio backend only when `pa_asio.h` is in the dependency stack (`tools/x-win/compile.sh:27-30`), so upstream's own Windows builds do use ASIO.
  - **Decision**: Ship Windows V1 with **PortAudio (WASAPI + DirectSound + MME + WDM-KS) and Dummy only**, with `WITH_ASIO` disabled. Document this clearly so Windows users know WASAPI is used (and can use WASAPI exclusive mode for low latency).

### 3.4 Required changes in the engine fork (`hypnomix-daw`)

1. **Default backend on Windows** (`hypnomix/engine/hypnomix_engine.cc:420-421,508-509`):
   - Currently `#ifdef __APPLE__` sets `o.backend = "CoreAudio"`, and every other build defaults to `"JACK/Pipewire"` (`hypnomix/engine/hypnomix_engine.cc:510-511`), which a Windows kit does not ship.
   - **Fix**: Add `#elif defined(PLATFORM_WINDOWS)` → `o.backend = "PortAudio"`.
2. **POSIX signals & `--parent-pid` on Windows** (`hypnomix/engine/hypnomix_engine.cc:865-868,907-917`):
   - `SIGHUP` and `SIGPIPE` (lines 867-868) do not exist on Windows; guard with `#ifndef PLATFORM_WINDOWS`.
   - `kill((pid_t) parent, 0)` (line 909) is POSIX-only. On Windows, replace with `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, (DWORD)parent)` + `GetExitCodeProcess` checking `code != STILL_ACTIVE` (mirroring `hypnomix/app/engine_addon.py:233-244`).
   - **Graceful shutdown on Windows**: Windows has no `SIGTERM` delivery to another process (`subprocess.Popen.terminate()` calls `TerminateProcess`, which kills immediately without running `on_signal` or `--save-on-exit`). A console event (`CTRL_BREAK_EVENT`) is not a reliable answer: it only reaches a process that shares the sender's console, the Windows app runs under `pythonw.exe` with no console (`packaging/windows/hypnomix.iss:46`), and a child started with `CREATE_NO_WINDOW` has none either. **Use a stop request over MCP instead**: add an MCP tool that sets the same flag as the existing "Common/Quit" access action (`hypnomix/engine/hypnomix_engine.cc:251-254`, which sets `quit_requested`), so the main loop ends and `--save-on-exit` runs (`hypnomix/engine/hypnomix_engine.cc:926-928`). The MCP surface has no quit tool today (`libs/surfaces/mcp_http/` has no "Quit"), so this is new engine code. A stdin-EOF trigger is the other option, but `daw.py:599-601` starts the engine with `stdin=subprocess.DEVNULL`.
3. **Windows kit builder** (new `hypnomix/make_win_kit.py` or extending `tools/x-win/package.sh`):
   - Windows resolves DLLs from the **executable's own directory** (`bin/`), not `../lib/`. Put `hypnomix-engine.exe` and all required `.dll` files in `bin/` (or keep `lib/` for loadable modules `surfaces/`, `panners/`, `backends/`, `LV2/` and set `ARDOUR_DLL_PATH` + `PATH` or place DLLs next to `bin/hypnomix-engine.exe`).
   - Collect the DLL closure with `ntldd -R` (MSYS2) or `objdump -p | grep "DLL Name"` (cross-compile), excluding Windows system DLLs (`KERNEL32.dll`, `USER32.dll`, `ADVAPI32.dll`, `WS2_32.dll`, `OLE32.dll`, `WINMM.dll`, `SHELL32.dll`, `ucrtbase.dll`, `msvcrt.dll`, etc.).
   - A Windows kit has no `sh` launcher, so the variables it sets (`ARDOUR_DATA_PATH`, `ARDOUR_DLL_PATH`, `VAMP_PATH` and the rest, `hypnomix/fix_bundle.py:168-183`) must be set another way: by `engine_env()` in `hypnomix/app/daw.py` on Windows, or by a small `.cmd` launcher (which `program()` would then name instead of the `.exe`). Decide this in step 6 and test it with the kit outside the build tree.
   - Include `COPYING` and `SOURCE.txt` at the kit root, strip/verify no builder home path (`C:\Users\...` or `/home/...` or `/c/Users/...`).

### 3.5 Required changes in the app's add-on & supervisor code (this repo)

| File & lines | Current behaviour | Change needed for `windows-x64` |
|---|---|---|
| `hypnomix/app/engine_addon.py:47,156-157` | `NAME = "hypnomix-engine"`; `program(ver)` returns `root() / ver / "bin" / NAME` | Return `bin/hypnomix-engine.exe` when `os.name == "nt"` (or `platform_key().startswith("windows")`). |
| `hypnomix/app/engine_addon.py:339` | `HOME_PATH = re.compile(rb"/Users/(?!Shared/)[A-Za-z0-9._-]+/")` | Also match Windows/Linux builder paths: `rb"[A-Za-z]:[/\\]Users[/\\][A-Za-z0-9._-]+[/\\]"` and `rb"/home/[A-Za-z0-9._-]+/"` (excluding placeholders like `runner`/`runneradmin` if needed, or building in `C:\build` so no user path is ever embedded). |
| `hypnomix/app/engine_addon.py:389-392` | `kit_problems()` checks both `bin/hypnomix-engine` and `lib/hypnomix-engine` with `os.access(p, os.X_OK)` | On Windows kits, check `bin/hypnomix-engine.exe` (and `lib/surfaces`, `lib/backends`, `share/`), without requiring a separate `lib/hypnomix-engine` wrapper binary. |
| `hypnomix/app/engine_addon.py:487` | `arc = stage / "engine.tar.gz"` | Keep `.tar.gz` for Windows too! Python's `tarfile` + `gzip` (`hypnomix/store/install.py:514`) unpacks `.tar.gz` natively on Windows with no external tools, and `engine_addon.pack()` already produces deterministic `.tar.gz` archives. |
| `hypnomix/app/daw.py:65,103,183` | `NAME = "hypnomix-engine"`, `os.access(c, os.X_OK)` | Use `hypnomix-engine.exe` on Windows (`os.name == "nt"`). |
| `hypnomix/app/daw.py:164-176` | `audio_args()` only handles `sys.platform == "darwin"` | On Windows, either let `hypnomix-engine.exe` default to PortAudio/WASAPI default output, or pass `-b PortAudio` and handle Dummy fallback when `NO_AUDIO` matches (`daw.py:120-121`). Update the Dummy fallback notice (`daw.py:646`) so it says Windows Sound settings on Windows instead of "System Settings → Sound". |
| `hypnomix/app/daw.py:599-601` | `subprocess.Popen(..., start_new_session=True, ...)` | Python ignores `start_new_session` on Windows (it is an unused argument of the Windows `_execute_child`), so the engine gets no process group of its own there and a console window may open. On `os.name == "nt"`, pass `creationflags=subprocess.CREATE_NEW_PROCESS_GROUP \| subprocess.CREATE_NO_WINDOW`. |
| `hypnomix/app/daw.py:705,729-736` | `_signal()` calls `p.terminate()` on Windows (`TerminateProcess`) | On Windows, send the engine's new MCP stop request first (section 3.4, item 2) and wait, falling back to `p.kill()` after `timeout`. Not `signal.CTRL_BREAK_EVENT`: the app runs under `pythonw.exe` with no console (`packaging/windows/hypnomix.iss:46`), so a console event cannot be sent from it. |
| `hypnomix/app/engine_addon.json` | Only `mac-arm64` | Add `"mac-intel"` and `"windows-x64"` entries with `url`, `sha256`, `size`. |
| `packaging/windows/build_engine_archive.ps1` (or cross-platform `packaging/build_engine_archive.py`) | `packaging/mac/build_engine_archive.sh` is macOS-only (`lipo`, `check_kit.sh`) | Reuse `packaging/mac/pack_engine.py`, which already calls `engine_addon.pack()` and uses nothing Mac-only (`packaging/mac/pack_engine.py:1-25`); only the `lipo` step and `check_kit.sh` in the shell wrapper are Mac-only. Move it to `packaging/` (or add a small Windows wrapper) so both archives are built and checked with the same rules. |

### 3.6 Signing (Windows)

- **Unsigned**: Works when downloaded by the app (no Mark-of-the-Web `Zone.Identifier` ADS is written by Python's downloader, unlike a browser download), though antivirus scanners (Microsoft Defender, VirusTotal) may still flag unsigned `.exe`/`.dll` files (as seen in `packaging/README.md:136`).
- **Authenticode signing** (`packaging/README.md:156-157`): Sign `bin/hypnomix-engine.exe` and all bundled `.dll` files in the kit before packing with `signtool sign /fd SHA256 /tr <timestamp server> /td SHA256` (using `HYPNOMIX_SIGNTOOL`, matching `packaging/README.md:156`). An OV certificate builds SmartScreen reputation over time; an EV certificate avoids SmartScreen immediately.
- **Release scan**: Add the engine archives to `.github/workflows/scan-release.yml` (Defender, ClamAV, VirusTotal) before publishing, matching the existing installer scan policy (`packaging/README.md:131-138`).

---

## 4. CI runners, size, and build-time estimates

| Target | GitHub Actions runner | Build time (cold / cached) | Archive `.tar.gz` size (est.) | Unpacked size (est.) |
|---|---|---|---|---|
| `mac-arm64` (current) | `macos-15` (Apple Silicon) | ~25–35 min / ~10–15 min (ccache + brew cache) | ~29.5 MB (`engine_addon.json:9`) | ~105 MB (`engine_addon.py:50`) |
| `mac-intel` (`x86_64`) | `macos-15-intel` (note: GitHub is phasing out Intel macOS runners; verify availability or use Rosetta 2 on `macos-15` as fallback) | ~35–50 min / ~15–20 min | ~30–35 MB | ~105–120 MB |
| `windows-x64` (MSYS2 UCRT64) | `windows-latest` (`windows-2022` / `windows-2025`) | ~45–60 min / ~15–25 min (ccache + pacman cache) | ~35–45 MB (MinGW C++ DLLs + PortAudio) | ~120–150 MB |
| `windows-x64` (Linux cross-compile) | `ubuntu-latest` (build) + `windows-latest` (smoke test) | ~90–120 min cold (dep stack) / ~15–20 min cached | ~35–45 MB | ~120–150 MB |

*(Note: `tests/test_repo_rules.py:615-626` restricts `.github/workflows/tests.yml` in this repo to `macos-latest` and `windows-latest` only; engine builds belong in the `hypnomix-daw` repository's own workflow, so they do not conflict with this repo's `tests.yml` rule.)*

---

## 5. Risks and mitigations

1. **Intel macOS CI runner deprecation**: GitHub has deprecated `macos-13` and is sunsetting Intel macOS runners. *Mitigation*: Test `macos-15-intel` first; keep a documented fallback of building `x86_64` under Rosetta 2 (`arch -x86_64 /usr/local/bin/brew`) on an Apple-silicon Mac.
2. **Homebrew `x86_64` `@rpath` and deployment target**: Homebrew bottles are built for the runner's macOS version; a binary linked against a macOS 15 bottle may fail on macOS 12/13 Intel Macs. *Mitigation*: Check `otool -l` (`LC_BUILD_VERSION` / `minos`) on every dylib in the kit, and document the minimum supported macOS version.
3. **MSYS2 `glibmm` / `libsigc++` ABI mismatch**: Upstream requires `glibmm-2.4` + `sigc++-2.0` (`hypnomix/env.sh:4`), not `glibmm-2.68` / `sigc++-3.0`. *Mitigation*: Verify `pkg-config --modversion glibmm-2.4 sigc++-2.0` in Step 2.1 before committing to MSYS2; if MSYS2 has dropped 2.4/2.0, use upstream's `tools/x-win/compile.sh` cross-compile stack.
4. **No process group for the engine on Windows**: `hypnomix/app/daw.py:601` relies on `start_new_session=True`, which Python silently ignores on Windows, and `_signal()` falls back to `TerminateProcess` (no `--save-on-exit`). A console event is no fix, because the app has no console under `pythonw.exe`. *Mitigation*: Add the MCP stop request to the engine, make `daw.py` use it on Windows, and add a Windows-compatible unit test in `tests/test_daw.py` before any Windows engine is published.
5. **Windows antivirus false positives**: Unsigned MinGW `.exe`/`.dll` binaries frequently trigger Defender/ML heuristics (`packaging/README.md:136`). *Mitigation*: Run `scan-release.yml` (Defender + ClamAV + VirusTotal) on every engine archive before adding its SHA-256 to `engine_addon.json`, and sign with Authenticode once a publisher certificate is available.
6. **ASIO licensing**: the SDK's licence terms have to be checked before an ASIO build is published. *Mitigation*: Build PortAudio without `pa_asio.h` (`WITH_ASIO` off) and use WASAPI for V1; note that `tools/x-win/compile.sh:27-30` then leaves PortAudio out unless `ARDOURCFG` is set by hand.
7. **Builder path leakage**: Windows/MSYS2 builds can embed `C:\Users\<runner>\...` or `/c/Users/...` into debug info or `config_text`. *Mitigation*: Build in a neutral path (`C:\b\h` or `/b/h`), pass `-ffile-prefix-map`, and extend `engine_addon.py:339` `HOME_PATH` to catch Windows and Linux home paths.

---

## 6. Step-by-step plan with tests per step

### Phase 1: Intel Mac (`mac-intel`) — lowest risk, fastest win

1. **Fix Homebrew prefix in `hypnomix/fix_bundle.py`** (in `hypnomix-daw`):
   - Replace hardcoded `BREW = Path("/opt/homebrew")` (`fix_bundle.py:39`) with dynamic `brew --prefix` detection.
   - *Test*: Run `python3 hypnomix/fix_bundle.py --check-kit <kit>` on both `arm64` and `x86_64` kits; verify zero `/usr/local` or `/opt/homebrew` references remain.
2. **Build `mac-intel` kit** (on `macos-15-intel` or Rosetta 2):
   - Source `hypnomix/env.sh`, run `./waf configure --with-backends=coreaudio,dummy` (plus `-ffile-prefix-map`), `./waf`, and `tools/osx_packaging/osx_build --hypnomix --nodmg`.
   - *Test*: Run `hypnomix/tests/engine_smoke.sh` (Dummy backend) and `hypnomix/tests/engine_kit_test.py tools/osx_packaging/HypnomixEngine` on `x86_64`. Verify `lipo -archs HypnomixEngine/lib/hypnomix-engine` prints `x86_64`.
3. **Pack, check, and publish `mac-intel` archive** (in this repo):
   - Run `packaging/mac/build_engine_archive.sh <kit> mac-intel`.
   - Upload `HypnoMix-engine-<ver>-mac-intel.tar.gz` to the draft release, run `scan-release.yml`, paste the `"mac-intel"` entry into `hypnomix/app/engine_addon.json`.
   - *Test*: Run `tests.test_engine_addon`, `tests.test_repo_rules`, and an end-to-end `hypnomix engine install --yes` + DAW view smoke test on an Intel Mac (or Rosetta 2).

### Phase 2: Windows (`windows-x64`) — app & engine portability

4. **Make `hypnomix/app/daw.py` and `hypnomix/app/engine_addon.py` Windows-ready** (in this repo):
   - `daw.py`: Handle `hypnomix-engine.exe`, pass `creationflags=CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW` on `os.name == "nt"` (`start_new_session=True` is ignored there), send the MCP stop request before `p.kill()`, update Dummy fallback notice for Windows.
   - `engine_addon.py`: Handle `bin/hypnomix-engine.exe`, Windows kit layout in `kit_problems()`, and Windows/Linux home-path regex in `HOME_PATH`.
   - *Test*: Run `tests.test_daw`, `tests.test_engine_addon`, `tests.test_repo_rules` on both `macos-latest` and `windows-latest` in `.github/workflows/tests.yml` (using a synthetic stand-in `hypnomix-engine.exe` or `.cmd` stub on Windows).
5. **Port `hypnomix_engine.cc` to Windows** (in `hypnomix-daw`):
   - Default backend `"PortAudio"` under `#elif defined(PLATFORM_WINDOWS)`.
   - Guard `SIGHUP`/`SIGPIPE`, implement Windows `--parent-pid` check via `OpenProcess`/`GetExitCodeProcess`, and add the MCP stop request (it sets `quit_requested`, like "Common/Quit").
   - *Test*: Compile `hypnomix-engine.exe` on MSYS2 `UCRT64` (`--with-backends=portaudio,dummy`, `WITH_ASIO` off) and run the engine smoke suite on Dummy backend (create session, MCP `session_save`, MCP stop request gives a clean exit with `SAVED` under `--save-on-exit`, `--parent-pid` orphan exit), started from `pythonw.exe` the way the app starts it.
6. **Build Windows engine kit & cross-platform packager**:
   - Write `hypnomix/make_win_kit.py` (in `hypnomix-daw`) to gather `bin/hypnomix-engine.exe`, DLL closure, `lib/{surfaces,panners,backends,LV2}`, `share/`, `COPYING`, `SOURCE.txt`.
   - Pack with `engine_addon.pack()` into `HypnoMix-engine-<ver>-windows-x64.tar.gz`.
   - *Test*: Unpack the `.tar.gz` on a clean `windows-latest` runner with MSYS2 removed from `PATH`; verify `hypnomix-engine.exe -b "None (Dummy)"` starts, answers MCP, exports audio, and stops cleanly.
7. **Real-hardware WASAPI check & release**:
   - Test on a physical Windows machine with a real audio output device (WASAPI default output, playback, bounce, sample-rate change, unplugging device → Dummy fallback).
   - Scan with `scan-release.yml`, add `"windows-x64"` to `hypnomix/app/engine_addon.json`, and update `README.md`, `docs/ROADMAP.md`, `packaging/README.md`, and the wiki articles (`18-daw.html`, `28-ardour.html`).
   - *Test*: Full `tests.test_repo_rules`, `tests.test_wiki`, `tests.test_engine_addon`, and `tests.test_daw` on macOS and Windows.

---

## 7. Outside sources

The claims not tied to a file in either repository come from: GitHub-hosted runner images and their retirement notices (https://github.com/actions/runner-images), MSYS2 package lists (https://packages.msys2.org), PortAudio host APIs (https://www.portaudio.com), Python's `subprocess` on Windows (https://docs.python.org/3/library/subprocess.html#windows-popen-helpers), Windows console events only reaching processes on the sender's console (https://learn.microsoft.com/en-us/windows/console/generateconsolectrlevent) and the ASIO SDK licence (https://www.steinberg.net/developers/). The CI times and sizes in section 4 are estimates, not measurements.
