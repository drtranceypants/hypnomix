# Installers

One-click installers for people who don't use a terminal. Each one carries its own Python
([python-build-standalone](https://github.com/astral-sh/python-build-standalone), fetched by `uv`), HypnoMix with
the `assistant` and `critique` extras, and an ffmpeg program. The GPL extras (`reference`, `plugins`) and the large
`ml` extra stay out: they are for source installs.

| file | built by | what it is |
|---|---|---|
| `Hypnomix-<v>-mac-arm64.dmg` / `-mac-x86_64.dmg` | `packaging/mac/build_dmg.sh [arm64\|x86_64] --edition daw` | **HypnoDAW (DAW installer)**: drag-to-Applications disk image; `Hypnomix.app` bundles Python, ffmpeg, and the verified HypnoMix Studio engine (`Contents/Resources/engine/` with GPLv2 `COPYING` + `SOURCE.txt`) so Studio opens straight away |
| `Hypnomix-Standalone-<v>-mac-arm64.dmg` / `-mac-x86_64.dmg` | `packaging/mac/build_dmg.sh [arm64\|x86_64] --edition standalone` | **HypnoMix (Plugin Suite and DAW companion)**: pure MIT drag-to-Applications disk image (no engine bundled) for Ableton Live, REAPER, or other DAW users; Studio can still be added later from Setup |
| `HypnoMix-engine-<engine version>-<platform>.tar.gz` | `packaging/mac/build_engine_archive.sh KIT` | the **HypnoMix Studio engine archive**, uploaded to a release and both bundled into the DAW installers by `packaging/fetch_engine_kit.py` and offered on demand in Setup for HypnoMix installs |
| `Hypnomix-<v>-windows-x64-setup.exe` | `packaging/windows/build.ps1 -Edition daw` (on Windows; Inno Setup 6) | **HypnoDAW (DAW installer)**: per-user install to `%LOCALAPPDATA%\Programs\Hypnomix` with bundled `engine\` (GPLv2 `COPYING` + `SOURCE.txt`) so Studio opens straight away |
| `Hypnomix-Standalone-<v>-windows-x64-setup.exe` | `packaging/windows/build.ps1 -Edition standalone` (on Windows; Inno Setup 6) | **HypnoMix (Plugin Suite and DAW companion)**: pure MIT per-user install (no engine bundled), Start menu entries, optional Live setup |

Output lands in `packaging/dist/` (ignored by git). Both Mac architectures build on one Apple silicon Mac; all Mac DMGs target macOS 12 (`LSMinimumSystemVersion = 12.0`, including Intel macOS 12.7.6 Monterey, verified at most `minos 12.7` by `packaging/mac/check_minos.py`), while the bundled Apple-silicon engine inside the arm64 DAW DMG targets macOS 13 (`minos 13.0`) and is skipped automatically on macOS 12 so Apple-silicon Monterey users fall back cleanly to the Intel Rosetta add-on.

## HypnoDAW installer, HypnoMix installer & the engine add-on

There are **two separate installers per platform** (above): **HypnoDAW** (which bundles the verified engine so DAW users open straight into the Studio view with zero download step) and **HypnoMix** (the Plugin Suite and DAW companion: pure MIT, no engine bundled, for people who use Ableton Live, REAPER, or another DAW). The release asset names keep their old spelling (`Hypnomix-<v>-…` for HypnoDAW, `Hypnomix-Standalone-<v>-…` for HypnoMix) so the updater and old links still find them; what people see says HypnoDAW or HypnoMix. The DAW, built on Ardour, a free open-source DAW, is also available as an optional add-on inside HypnoMix (**Add HypnoMix Studio**, on a click in Setup, or with `hypnomix engine install --yes`). The engine archives — engine **0.6.2** on **Apple-silicon Macs** (`mac-arm64`, macOS 13 or later) and **0.6.2** as **beta** builds for **Intel Macs** (`mac-intel`, macOS 11 or later) and **Windows 10/11** (`windows-x64`) — are published on the HypnoMix release page, and `hypnomix/app/engine_addon.json` names each archive's address, size, and SHA-256. `packaging/fetch_engine_kit.py` fetches, SHA-256-verifies, safely unpacks, and runs `kit_problems()` before bundling the engine into the DAW installers. There is no engine for Linux yet: there the manifest names no archive, the app says "HypnoMix Studio is not available for <place> yet" and downloads nothing.

**Licence.** The engine is a separate program under the GNU General Public License (version 2 or later), a rebranded
fork of Ardour; HypnoMix stays MIT and contains none of its code. The app starts the engine as a process of its own and
talks to it over the loopback connection. An archive that carries the engine must carry its licence and say where its
source is, so `packaging/mac/build_engine_archive.sh` **refuses to package** a kit unless it has, at its top level,
`COPYING` (the GNU General Public License text) and `SOURCE.txt` (the source notice: the licence, where the exact source
of that build is, the same for the libraries in the kit), has no symbolic links, and has no home path or login name of
the builder inside any file (a build writes its configuration into the program; that would then be public). The check
is `packaging/mac/check_kit.sh KIT` (exit 1 when the kit is not fit). The app runs the same checks again, in Python
(`engine_addon.kit_problems`), on what it downloaded, before anything is put in place. The engine's source is public at
https://github.com/drtranceypants/hypnomix-daw, and `SOURCE.txt` in every archive says where the exact source of that
build is.

### Making a release that carries an engine

1. Build the engine kit in the engine's own repository: `tools/osx_build --hypnomix` writes
   `tools/osx_packaging/HypnomixEngine` (`bin/hypnomix-engine`, a launcher that runs only from the kit, plus `lib/` and
   `share/`; about 105 MB, no links, every Mach-O signed), with `COPYING` and `SOURCE.txt` at its top level and no build
   path inside. It must be built for the Mac it is for (Apple silicon: `mac-arm64`, Intel: `mac-intel`).
2. Set `"engine"` in `hypnomix/app/engine_addon.json` to the engine's version (it names the folder
   `engine/<version>/` the engine is put in, and the version the app works with). Give every new archive a new version
   string, so people see it as an update. (If a rebuilt kit is ever published under the same string, an app that
   already has that version notices that the fingerprint in the manifest is not the one it was added from, says a rebuilt
   one is published, and fetches it again on a click; it is never replaced while the engine runs.)
3. `packaging/mac/build_engine_archive.sh /path/to/HypnomixEngine [mac-arm64|mac-intel] [OUT]` runs the kit check, writes
   `OUT/HypnoMix-engine-<version>-<platform>.tar.gz` (default OUT: `packaging/dist`) and prints its size and SHA-256 and
   the line to paste into the manifest. The archive is deterministic: sorted entries, one fixed time, no owners, plain
   modes, no name or time in the gzip header, so the same kit always gives the same bytes. **It never uploads anything**
   and does not touch the manifest.
4. Upload the archive to the release by hand (the draft of the tag the line names).
5. Paste the line under `"platforms"` in `engine_addon.json`: `{"url": "https://github.com/drtranceypants/hypnomix/releases/download/<tag>/<file>", "sha256": "…", "size": N}`
   (the address is https only; `tests/test_engine_addon.py` checks that any address in the manifest is the project's own
   release page). Then tag the release as usual (below).

An app that names a newer engine than the one a person has says so in the DAW view and in Setup and offers the new one;
the old engine is kept until the new one has run once, then removed. Updating the app never touches the engine folder
(`~/.hypnomix/engine`), and an app that was an old test build with the engine inside it updates to the ordinary app and
finds its engine at the add-on's place, or is offered it from Setup.

What the add-on does (`hypnomix/app/engine_addon.py`): downloads over https with a size limit (the manifest's size plus a
megabyte) and a deadline (30 minutes), checks the SHA-256 **before** anything is unpacked (a mismatch deletes the download),
unpacks with the Store's protections (no entry outside the folder, no link pointing out, entry and size limits), checks
the kit, and moves it into place in one step; a failed or interrupted add leaves nothing half-added and can simply be
run again. The address and the fingerprint come only from the manifest shipped in the app, never from a request.

What is different when the engine is there (everything else is the same app: its own Python, ffmpeg, the guided setup,
the updater, the Assistant):

- The supervisor (`hypnomix/app/daw.py`) finds `engine/<version>/bin/hypnomix-engine` in the HypnoMix folder; nothing needs
  configuring. The Studio tab appears when an engine is found. It reopens the session that was open last time (`daw.json`
  "last"); the first time there is none and the view says to make or open one.
- The window (`macapp/Hypnomix.swift`) always has a **File** menu: **New Session…** (⌘N), **Open Session…** (⌘O) and
  **Import Project…**. Its items are dimmed until HypnoMix Studio has been added. A test build made with
  `macapp/build.sh --daw KIT` carries a kit inside the app (`Contents/Resources/engine`) and opens on the DAW view; the
  supervisor still finds that kit for one more version, and nothing depends on it; the installer does not carry it.
- Audio: CoreAudio on the Mac's default output (System Settings → Sound), with no input device, so macOS never holds
  the engine's start on the microphone question (to record, give `--input-device NAME` in `daw.json` "args"; the app's
  microphone text says HypnoMix Studio records from the input you choose, as well as what the Assistant records). If no
  device starts, or the device never answers (seen with a loopback driver as the first device in the list), the engine
  is started again on the Dummy backend and the DAW view says so plainly: no sound, everything else works; Restart
  tries the device again. If another program changes the device's sample rate while a session is open, the engine sets
  it back by itself, and stops with a clear message only if the device refuses or the two programs keep changing it.
- **Unsaved work.** The server tracks whether the open session has changes nobody saved (`dirty` in
  `GET /api/daw/state`, any changing engine call from the page or the Assistant since the last save). **Install and
  restart** answers 409 and installs nothing while that is so (save in the Studio tab first). **Quit** (⌘Q, closing the
  window) asks the server, and if it is dirty offers Save / Don't Save / Cancel (Save is `POST /api/daw/save`; if it
  fails, or if the server does not answer the question at all, the quit is not done unless you say to quit anyway), then stops the server and **waits for it to exit**
  (it stops the engine first, up to about 15 s) before the app quits. The update helper waits for the app, the server
  and the engine (45 s, then it stops what is left, the engine's whole process group included) before it swaps the
  bundle. A SIGTERM sent to the app (the helper, a logout) quits without the question.
- The bundle id stays **`org.hypnomix.app`**: one product, one `/Applications/Hypnomix.app`, which the updater swaps in
  place and whose version it checks. A second copy for testing runs with `open -n` and its own `HYPNOMIX_PORT`,
  `HYPNOMIX_PROBE_PORT` and homes, not a second id.
- Checked for the first archive: `packaging/mac/build_engine_archive.sh` ran the kit check (`COPYING` and `SOURCE.txt`
  present, no links, no builder home path or login name) before writing it, its size and SHA-256 are the ones in the
  manifest, and the app checks the SHA-256 again before unpacking and the kit again before putting it in place.
  Run on an Apple-silicon Mac with a fresh HypnoMix home and the archive supplied from disk in place of the download:
  the add from Setup's own call, the fingerprint check, the unpack and kit check, the engine started by the app from
  `engine/0.1.0/`, a new session, an imported tone, play, a bounce with the tone in it, save, stop and remove, on the
  silent test backend and on CoreAudio with a virtual loopback device; the DAW view connected to it in a browser; in a
  test copy of the app, File listed its three items and Open Session… opened its chooser.
- Not verified yet: the download itself from the release page (it can only run once the release is public), playing through a real sound card and recording from an input (the silent backend and a virtual loopback device have been run), choosing a session through the native File menu's chooser inside the installed app,
  opening a session from Finder (double-click, Open With, `open -a Hypnomix.app song.ardour`: the app now declares its
  document types in `packaging/mac/document-types.xml` and handles `application(_:open:)`, checked by compiling only),
  signing and notarising the engine, Intel Macs (the Intel engine is beta and was not tried), and MPE with real MPE controllers (the
  engine's MPE passed its automated tests only).
- Signing: every Mach-O inside the app (Python, its packages, ffmpeg) is signed innermost first, then the app;
  `codesign --verify --deep --strict` must pass, ad hoc or with a Developer ID. The engine's own Mach-O files are signed
  in the kit (`osx_build --hypnomix`); a file the app downloads carries no quarantine mark, and a Developer ID build with
  the engine added has not been tried yet.
- `macapp/build.sh --daw KIT` does the same for a developer build that runs this checkout's `.venv` (it passes the
  kit to the server as `HYPNOMIX_ENGINE`).

## Releases

`.github/workflows/installers.yml` builds all three. Run it from the Actions tab for test builds (downloadable
artifacts), or push a tag to publish a release.

Test the release commit before you tag it, so a red test never means moving a tag:

1. Put the release on a branch, `release/X.Y.Z` (version bump, CHANGELOG, README), and push it. The `tests` workflow
   runs on it (tag pushes do not run `tests`).
2. Run `tools/release_preflight.sh X.Y.Z`. It checks the version in every file, runs the real-browser geometry tests
   with Playwright's own Chromium as CI does (`tools/browser_ci_check.py`; on a Mac the tests otherwise use Google
   Chrome, which hides Chromium-only layout bugs), and says whether the branch's `tests` run succeeded.
3. When it says ready, fast-forward main to the branch and tag it:

```bash
git switch main && git merge --ff-only release/X.Y.Z && git push origin main
git tag -a vX.Y.Z -m vX.Y.Z && git push origin vX.Y.Z
```

The push to main does not test the commit again (the `already-tested` job in `tests.yml` sees the branch's
successful run and skips the rest), and `publish-release.yml` accepts any successful `tests` run for the tag's
commit, so a later nightly run on the same commit cannot hold the release back.

The release also gets stable names for both installers: `Hypnomix-mac-arm64.dmg`, `Hypnomix-mac-intel.dmg`, `Hypnomix-windows-setup.exe` (HypnoDAW) and `Hypnomix-Standalone-mac-arm64.dmg`, `Hypnomix-Standalone-mac-intel.dmg`, `Hypnomix-Standalone-windows-setup.exe` (HypnoMix),
so `https://github.com/drtranceypants/hypnomix/releases/latest/download/<name>` always points at the newest one. The
Windows job installs both editions silently, checks that the app answers (and that the DAW edition bundles `engine\bin\hypnomix-engine.exe`), and uninstalls them.

A tagged release starts as a **draft**, so nobody gets it yet. Once `SHA256SUMS.txt` is signed offline and
`SHA256SUMS.txt.sig` is uploaded to the draft (see below), `.github/workflows/publish-release.yml` verifies the
publisher key and signature and publishes the draft as the latest release, the one the download page and the app's
updater follow. The tag you give it must look like `v1.0.0` (an optional `-suffix` is allowed); anything else is
refused. To publish a verified draft by hand: `gh release edit vX.Y.Z --draft=false --latest`.

The workflows are locked down because they build and publish what people install: the build jobs get a read-only
token, only the release job can write, and every action is pinned to an exact commit (the version is in the comment
beside it). To update an action, look up the new release's commit and change both together. The optional Ableton
connector in `.mcp.json` is likewise pinned to one version of `ableton-mcp`.

### Signing `SHA256SUMS.txt` (publisher update key)

The app's updater verifies an Ed25519 signature (`SHA256SUMS.txt.sig`) over `SHA256SUMS.txt` using the public key
shipped in `hypnomix/app/update.py` (`PUBLISHER_PUBLIC_KEY`). Never store the private key in this repository.

1. One-time key setup (keep the private key file offline, outside the repo):
   `python tools/sign_sums.py --keygen /path/to/publisher.key` — writes the 32-byte hex seed with mode `0600` and
   prints the 64-character hex public key to paste into `PUBLISHER_PUBLIC_KEY` in `hypnomix/app/update.py`.
2. Before cutting a release, confirm the placeholder key has been replaced:
   `python tools/sign_sums.py --check-release-key` (exits 1 while the placeholder is still in place).
3. After the draft release has `SHA256SUMS.txt`, download it, sign it offline, and upload `SHA256SUMS.txt.sig` to the
   same release:
   ```bash
   python tools/sign_sums.py SHA256SUMS.txt --key /path/to/publisher.key
   python tools/sign_sums.py --verify SHA256SUMS.txt --sig SHA256SUMS.txt.sig
   gh release upload vX.Y.Z SHA256SUMS.txt.sig
   ```
4. `publish-release.yml` only publishes the draft when the tagged source's key is not the placeholder and the draft's
   `SHA256SUMS.txt.sig` verifies against it (it runs `tools/sign_sums.py --check-release-key` and `--verify`). Upload
   the signature, then run `publish-release` from the Actions tab for the tag. A release without a signature would break
   one-click updates for every signed copy of the app, so it is never published.

## Signing

Unsigned installers work, but macOS Gatekeeper and Windows SmartScreen ask people to allow them once.

- **Mac**: with an Apple Developer ID (Apple Developer Program, $99 a year) set `HYPNOMIX_SIGN_ID` and
  `HYPNOMIX_NOTARY_PROFILE` (see the top of `build_dmg.sh`), or add the secrets listed at the top of the workflow.
  `mac/entitlements.plist` holds the hardened-runtime exceptions Python needs. In CI all six secrets must be set, or none
  (`mac/check_signing_secrets.sh`), and `mac/notarize.sh` fails the build with Apple's log unless Apple accepted it.
  Try it with **Run workflow** before pushing a tag: that signs and notarises without making a release.
  When Apple needs longer than the job waits, the job fails, prints the submission ID and keeps the disk image as the artifact
  `failed-mac-…`. Do not build again: ask with `xcrun notarytool info ID`, and once it says Accepted, staple that disk image with
  `HYPNOMIX_NOTARY_SUBMISSION=ID mac/notarize.sh FILE.dmg --keychain-profile NAME`.
- **Windows**: set `HYPNOMIX_SIGNTOOL` to a signtool command line with a code-signing certificate. An OV
  certificate still shows SmartScreen until the file builds reputation; an EV certificate does not.

## What the app does on first run

The app opens its **guided setup** (`hypnomix/app/setup.py` + `setup.js`): how you want to work (the app alone, an
AI key, a local model, or a desktop AI app such as Claude Code), which DAW you use (Ableton Live, REAPER, HypnoMix Studio or
something else: choosing HypnoMix Studio shows what the add-on is and an **Add HypnoMix Studio** button on an Apple-silicon
Mac (and on an Intel Mac or Windows, marked beta), or, where no archive is published for the computer (Linux), says it is not available there yet and
remembers the choice; nothing is downloaded without that click), the provider and key, a connection test, the
Ableton Live connection (`hypnomix install`, on a click), and for desktop AI apps a `hypnomix` command plus an
agent folder. On Windows the installer's "Set up Ableton Live" box also runs `hypnomix install`.

## Updates

`hypnomix/app/update.py` asks the GitHub API for the latest release (at most daily; `~/.hypnomix/update.json`),
downloads this platform's stable-named asset into `~/.hypnomix/updates/`, and checks it against the release's
`SHA256SUMS.txt`. Installing starts a helper outside the server: on a Mac it mounts the `.dmg`, quits the app,
swaps `Hypnomix.app` in place and reopens it; on Windows it runs the setup with `/VERYSILENT` over the install
(Inno Setup keeps the folder and tasks) and starts the launcher with `--quiet`. The helper logs to
`~/.hypnomix/updates/update.log`. The helper waits for the app, the server and the audio engine to be gone (up to 45 s,
longer than the engine's own stop) before it swaps the bundle, and **Install and restart** is refused while a DAW
session has unsaved changes (see "HypnoMix Studio, the add-on"). The Windows CI job tests an in-place update after its smoke test. For a local
test beside a running copy, `HYPNOMIX_PORT` and `HYPNOMIX_UPDATE_URL` (a releases JSON) point the app elsewhere; while
`HYPNOMIX_UPDATE_URL` is set, `http://127.0.0.1` and `http://localhost` addresses are also accepted, nothing else.

What the check protects against: a damaged download, a file swapped on GitHub's download servers, and a hijacked GitHub
release or token publishing an installer the publisher never signed (`SHA256SUMS.txt` must carry a valid Ed25519 signature in `SHA256SUMS.txt.sig` verified against
`PUBLISHER_PUBLIC_KEY` in the app; the installer's SHA-256 must match that signed list; the app hashes the file again
right before it runs the helper, and the helper once more before it opens the image). Release names must be a plain
version (ASCII digits and dots), and asset, checksum and signature addresses must be https on github.com in that same
release's download folder, `/drtranceypants/hypnomix/releases/download/<tag>/<file>`, with no encoded dots, slashes or
`;` (redirects must stay on https and end on github.com or `*.githubusercontent.com`; the system proxy settings are
used). On a Mac the helper runs `codesign --verify --deep --strict` on the new app and compares its
`CFBundleShortVersionString` with the release version, and keeps the old app if either fails: that shows the bundle is
whole and is the version claimed, not who made it. What it does **not** protect against: someone who holds the
publisher's offline signing key itself, a build compromised before `SHA256SUMS.txt` is signed, or a rollback: the
signed list names no version, so whoever controls the GitHub release can re-upload an older release's installer, list
and signature under a newer tag (the Mac version check refuses it; Windows installs the older version). Nothing in the
updater touches quarantine attributes.

