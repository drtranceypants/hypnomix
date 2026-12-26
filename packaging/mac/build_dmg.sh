#!/bin/bash
# Build the Mac installers:
#   - HypnoMix (DAW, --edition daw):        Hypnomix-<version>-mac-<arch>.dmg — bundles the verified HypnoDAW
#     engine (built on Ardour, a separate program under the GNU General Public License, version 2 or later, with COPYING
#     and SOURCE.txt) inside Hypnomix.app/Contents/Resources/engine so Studio opens immediately with zero download step.
#   - HypnoMix Standalone (--edition standalone): Hypnomix-Standalone-<version>-mac-<arch>.dmg — pure MIT app for Ableton
#     Live, REAPER or any other DAW (no engine inside; Studio can still be added later from Setup).
#
#   packaging/mac/build_dmg.sh [arm64|x86_64] --edition daw [--engine-kit DIR | --engine-archive FILE]
#   packaging/mac/build_dmg.sh [arm64|x86_64] --edition standalone
#   packaging/mac/build_dmg.sh x86_64 --app-only DIR   # just DIR/Hypnomix.app, no disk image
#   packaging/mac/build_dmg.sh --bundle-native-plugins DIR   # put HypnoMix's own plug-ins (from tools/build_native_plugins.sh) inside
#                                                             # Hypnomix.app/Contents/Resources/plugins/{CLAP,VST3,Components}
#                                                             # (and DIR/lib/libhypnoamp.dylib, the amp engine, beside the app's code)
#   packaging/mac/build_dmg.sh --hypnoamp-lib FILE           # that amp engine from another place (built from native/hypnoamp)
#   packaging/mac/build_dmg.sh --ace-server DIR              # the AI Arranger's music program: DIR/ace-server and DIR/LICENCES.txt,
#                                                             # made by packaging/acestep/fetch_or_build.py for the same processor
#
# Optional native plug-ins staging (zero effect when unset):
#   HYPNOMIX_NATIVE_PLUGINS_DIR=/path/to/plugins   same as --bundle-native-plugins (plug-ins go INSIDE the app; the app offers to install them)
#   HYPNOMIX_LOOSE_PLUGINS=1                       also leave a loose copy in a 'HypnoMix Plugins' folder beside the app in the disk image
#
# Needs uv and the Swift compiler (xcode-select --install). Output goes to packaging/dist/.
#
# Signing (optional; without it the app is signed ad hoc and macOS asks people to allow it once):
#   HYPNOMIX_SIGN_ID="Developer ID Application: Name (TEAMID)"   sign with your Developer ID
#   HYPNOMIX_NOTARY_PROFILE=hypnomix                             then notarise and staple, using a profile saved
#                                                               with: xcrun notarytool store-credentials hypnomix
#   HYPNOMIX_NOTARY_KEYCHAIN=FILE                                the keychain that profile is in (default: the login keychain)
set -euo pipefail
arch="" appout="" edition="standalone" engine_kit="" engine_archive="" native_plugins_dir="${HYPNOMIX_NATIVE_PLUGINS_DIR:-}" hypnoamp_lib="" ace_dir=""
here="$(cd "$(dirname "$0")" && pwd)"
while [ $# -gt 0 ]; do
  case "$1" in
    --edition) edition="${2:?--edition needs daw or standalone}"; shift 2 ;;
    --edition=*) edition="${1#--edition=}"; shift ;;
    --daw) edition="daw"; shift ;;
    --standalone) edition="standalone"; shift ;;
    --engine-kit) engine_kit="${2:?--engine-kit needs a directory}"; edition="daw"; shift 2 ;;
    --engine-kit=*) engine_kit="${1#--engine-kit=}"; edition="daw"; shift ;;
    --engine-archive) engine_archive="${2:?--engine-archive needs a file}"; edition="daw"; shift 2 ;;
    --engine-archive=*) engine_archive="${1#--engine-archive=}"; edition="daw"; shift ;;
    --app-only) appout="${2:?--app-only needs a folder for Hypnomix.app}"; shift 2 ;;
    --bundle-native-plugins)
      if [ $# -ge 2 ] && [ "${2#-}" = "$2" ] && [ "$2" != "arm64" ] && [ "$2" != "x86_64" ] && [ "$2" != "aarch64" ]; then
        native_plugins_dir="$2"; shift 2
      else
        native_plugins_dir="${native_plugins_dir:-$here/../../build/native-plugins}"
        shift 1
      fi
      ;;
    --bundle-native-plugins=*) native_plugins_dir="${1#--bundle-native-plugins=}"; shift ;;
    --hypnoamp-lib) hypnoamp_lib="${2:?--hypnoamp-lib needs a file}"; shift 2 ;;
    --hypnoamp-lib=*) hypnoamp_lib="${1#--hypnoamp-lib=}"; shift ;;
    --ace-server) ace_dir="${2:?--ace-server needs a folder}"; shift 2 ;;
    --ace-server=*) ace_dir="${1#--ace-server=}"; shift ;;
    -h|--help) sed -n '2,29p' "$0"; exit 0 ;;
    -*) echo "unknown option $1"; exit 1 ;;
    *) arch="$1"; shift ;;
  esac
done
case "$edition" in daw|standalone) ;; *) echo "unknown --edition $edition (daw or standalone)"; exit 1 ;; esac

# >>> appledouble-guard (tests/test_dawfix_packaging.py runs this block on its own)
# AppleDouble "._name" sidecars, Finder's .DS_Store and __MACOSX folders must never be sealed into the signature: copying
# the app from the HFS+ disk image to an APFS disk drops the "._" files, and `codesign --verify --deep --strict` then fails
# with "a sealed resource is missing or invalid" (seen on 2.0.6: engine archives packed on a Mac carried ._valueknob.js,
# ._libmp3lame.0.dylib and more). COPYFILE_DISABLE keeps cp, tar, ditto and hdiutil from writing new ones.
export COPYFILE_DISABLE=1 COPY_EXTENDED_ATTRIBUTES_DISABLE=1
strip_appledouble() {
  local dir="$1"
  [ -d "$dir" ] || return 0
  find "$dir" \( -name '._*' -o -name '.DS_Store' -o -name '__MACOSX' \) -prune -exec rm -rf {} +
}
assert_no_appledouble() {
  local dir="$1" n first
  n="$(find "$dir" \( -name '._*' -o -name '.DS_Store' -o -name '__MACOSX' \) -print | wc -l | tr -d ' ')"
  if [ "$n" != "0" ]; then
    first="$(find "$dir" \( -name '._*' -o -name '.DS_Store' -o -name '__MACOSX' \) -print -quit)"
    echo "$n AppleDouble/.DS_Store file(s) left in $dir, e.g. $first: they would be sealed into the signature"
    return 1
  fi
}
assert_seal_has_no_appledouble() {
  local app="$1" hits
  hits="$(find "$app" -path '*/_CodeSignature/CodeResources' -type f -exec grep -HE '(>|/)\._|\.DS_Store<|__MACOSX' {} + || true)"
  if [ -n "$hits" ]; then
    echo "the signature seals AppleDouble/.DS_Store files (an APFS copy would fail codesign --verify):"
    printf '%s\n' "${hits:0:2000}"
    return 1
  fi
}
# <<< appledouble-guard

stage_native_plugins() {
  local src_dir="$1" dst_stage="$2"
  [ -n "$src_dir" ] && [ -d "$src_dir" ] || return 0
  local plug_dst="$dst_stage/HypnoMix Plugins"
  local count=0 item base
  while IFS= read -r -d '' item; do
    [ -e "$item" ] || continue
    mkdir -p "$plug_dst"
    base="$(basename "$item")"
    rm -rf "$plug_dst/$base"
    if [ -d "$item" ]; then
      ditto "$item" "$plug_dst/$base" 2>/dev/null || cp -R "$item" "$plug_dst/$base"
    else
      cp "$item" "$plug_dst/$base"
      chmod +x "$plug_dst/$base"
    fi
    count=$((count + 1))
  done < <(find "$src_dir" -maxdepth 3 \( -name '*.clap' -o -name '*.vst3' -o -name '*.component' -o -name 'hypnomix-mrt3d' \) ! -name '._*' -prune -print0)   # ._X.clap is an AppleDouble sidecar, not a plug-in
  if [ "$count" -gt 0 ]; then
    echo "   staged $count native plug-in artifact(s) into HypnoMix Plugins/"
  fi
}
# Put the plug-ins INSIDE the app so the first-run question can install them (hypnomix/app/native_plugins.py).
# Each bundle is signed on its own below; only big add-ons (HypnoJam's model) stay out of the app.
bundle_native_plugins_into_app() {
  local src_dir="$1" dst="$2" f count=0
  [ -n "$src_dir" ] && [ -d "$src_dir" ] || return 0
  [ -f "$src_dir/manifest.json" ] || { echo "$src_dir has no manifest.json (run tools/build_native_plugins.sh)"; exit 1; }
  mkdir -p "$dst"
  for kind in CLAP VST3 Components; do
    [ -d "$src_dir/$kind" ] || continue
    mkdir -p "$dst/$kind"
    while IFS= read -r -d '' f; do
      ditto "$f" "$dst/$kind/$(basename "$f")"
      count=$((count + 1))
    done < <(find "$src_dir/$kind" -maxdepth 1 -mindepth 1 ! -name '._*' ! -name '.DS_Store' -print0)
  done
  cp "$src_dir/manifest.json" "$dst/manifest.json"
  [ "$count" -gt 0 ] || { echo "no plug-in bundles in $src_dir"; exit 1; }
  echo "   $count plug-in bundle(s) inside the app ($(du -sh "$dst" | cut -f1))"
}
# >>> hypnoamp-stage (tests/test_hypnoamp_installer_packaging.py runs this block on its own)
# The compiled amp engine (native/hypnoamp) goes beside the app's own code, where hypnomix/app/daw_amp_modeler.py looks first.
# Without it previews still work, on the slower NumPy version, so installers.yml checks each app (check_installed.py).
stage_hypnoamp_into_app() {
  local lib="$1" py_lib="$2" pkg count=0 dst=""
  [ -f "$lib" ] || { echo "no HypnoAmp library at $lib"; return 1; }
  for pkg in "$py_lib"/python*/site-packages/hypnomix/app; do
    [ -d "$pkg" ] || continue
    dst="$pkg/native"; count=$((count + 1))
  done
  [ "$count" = 1 ] || { echo "expected one hypnomix/app folder under $py_lib, found $count"; return 1; }
  mkdir -p "$dst"
  cp "$lib" "$dst/libhypnoamp.dylib"
  chmod 755 "$dst/libhypnoamp.dylib"
  echo "   $dst/libhypnoamp.dylib"
}
# <<< hypnoamp-stage
# >>> acestep-stage (tests/test_acestep_packaging.py runs this block on its own)
# The program that runs the AI Arranger's music model gets a folder of its own, where hypnomix/app/ace_native.py looks first.
# Without it the app says that the program is missing, so installers.yml checks each app.
stage_ace_server_into_app() {
  local from="$1" dst="$2/acestep"
  [ -f "$from/ace-server" ] || { echo "no ace-server in $from"; return 1; }
  [ -s "$from/LICENCES.txt" ] || { echo "no LICENCES.txt in $from"; return 1; }
  mkdir -p "$dst"
  cp "$from/ace-server" "$from/LICENCES.txt" "$dst/"
  chmod 755 "$dst/ace-server"
  echo "   $dst/ace-server"
}
# <<< acestep-stage
arch="${arch:-$(uname -m)}"
case "$arch" in arm64|aarch64) arch=arm64; pyarch=aarch64; target=arm64-apple-macos12; plat=aarch64-apple-darwin ;;
                x86_64)        pyarch=x86_64; target=x86_64-apple-macos12; plat=x86_64-apple-darwin ;;
                *) echo "unknown architecture $arch (arm64 or x86_64)"; exit 1 ;; esac
PYVER="${HYPNOMIX_PYTHON:-3.12}"
EXTRAS="assistant,critique"            # the GPL extras (reference, plugins) and the big ml one stay out
RB_VER="4.0.0"                         # Rubber Band, bundled as its own program (GPL); packaging/rubberband-SOURCE.txt
RB_MAC_SHA256="0dc91509a31a94c1144436cc20e6f1d165bdab39fe125f9be7d46139921b733f"

repo="$(cd "$here/../.." && pwd)"
version="$(sed -n 's/^version = "\(.*\)"/\1/p' "$repo/pyproject.toml" | head -1)"
dist="$repo/packaging/dist"
work="$repo/packaging/build/mac-$arch-$edition"
app="$work/Hypnomix.app"
res="$app/Contents/Resources"
if [ "$edition" = "daw" ]; then
  dmg="$dist/Hypnomix-$version-mac-$arch.dmg"
  brand="HypnoDAW"
  volname="HypnoDAW"
else
  dmg="$dist/Hypnomix-Standalone-$version-mac-$arch.dmg"
  brand="HypnoMix"
  volname="HypnoMix"
fi
min_os="12.0"
# Keep LSMinimumSystemVersion at 12.0 for ALL editions (including arm64 DAW) so existing macOS 12
# Apple-silicon installs upgrading via the one-click updater still launch cleanly and automatically
# fall back to the macOS 11+ Intel (Rosetta) engine add-on at runtime instead of failing to open.

echo "== HypnoMix $version ($edition) for macOS $arch"
rm -rf "$work"; mkdir -p "$res" "$app/Contents/MacOS" "$dist"

echo "-- Python $PYVER (python-build-standalone, through uv)"
pycache="$repo/packaging/build/.pythons"
mkdir -p "$pycache"
UV_PYTHON_INSTALL_DIR="$pycache" uv python install --no-bin "cpython-$PYVER-macos-$pyarch-none" >/dev/null
src="$(find "$pycache" -maxdepth 1 -type d -name "cpython-$PYVER*-macos-$pyarch-none" | head -1)"
[ -n "$src" ] || { echo "uv did not install Python $PYVER for $pyarch"; exit 1; }
cp -R "$src" "$res/python"
py="$res/python/bin/python3"
rm -f "$res/python/lib/python$PYVER/EXTERNALLY-MANAGED"
rm -rf "$res/python/lib/python$PYVER/"{test,idlelib,tkinter,turtledemo,ensurepip} "$res/python/lib/"{tcl*,tk*,itcl*,thread*} 2>/dev/null || true

echo "-- HypnoMix and its packages"
export MACOSX_DEPLOYMENT_TARGET="$min_os"
# numba/llvmlite: wheels only (newer llvmlite has no Intel Mac wheel; the resolver picks one that does)
uv pip install --quiet --python "$py" --python-platform "$plat" --only-binary llvmlite --only-binary numba "$repo[$EXTRAS]" imageio-ffmpeg pip   # pip: Setup → Extras installs the other extras with it

echo "-- ffmpeg"
mkdir -p "$res/bin"
ff="$(find "$res/python/lib/python$PYVER/site-packages/imageio_ffmpeg/binaries" -name 'ffmpeg-*' -type f | head -1)"
[ -n "$ff" ] || { echo "no ffmpeg binary in imageio-ffmpeg"; exit 1; }
cp "$ff" "$res/bin/ffmpeg"; chmod +x "$res/bin/ffmpeg"
uv pip uninstall --quiet --python "$py" imageio-ffmpeg

echo "-- Rubber Band $RB_VER (the official GPL command-line program, run as a separate program)"
# Pinned and checked: tune, vocal alignment, formant and warp renders call `rubberband` by name, and hypnomix puts
# Resources/bin first on PATH (hypnomix/core/tools.py add_bundled_bin). Its GPL text and source link go beside it.
rbcache="$repo/packaging/build/.rubberband"; mkdir -p "$rbcache"
rbtar="$rbcache/rubberband-$RB_VER-gpl-executable-macos.tar.bz2"
[ -f "$rbtar" ] || curl -fsSL -o "$rbtar" "https://breakfastquay.com/files/releases/rubberband-$RB_VER-gpl-executable-macos.tar.bz2"
echo "$RB_MAC_SHA256  $rbtar" | shasum -a 256 -c - >/dev/null || { echo "Rubber Band download does not match its checksum"; rm -f "$rbtar"; exit 1; }
rbx="$work/rubberband-x"; rm -rf "$rbx"; mkdir -p "$rbx"; tar -xjf "$rbtar" -C "$rbx"
rbd="$rbx/rubberband-$RB_VER-gpl-executable-macos"
lipo "$rbd/rubberband" -thin "$arch" -output "$res/bin/rubberband"; chmod +x "$res/bin/rubberband"   # universal upstream; keep this Mac's half
mkdir -p "$res/licenses/rubberband"
cp "$rbd/COPYING" "$res/licenses/rubberband/COPYING"
sed "s/@RB_VER@/$RB_VER/g" "$repo/packaging/rubberband-SOURCE.txt" > "$res/licenses/rubberband/SOURCE.txt"
rm -rf "$rbx"
"$res/bin/rubberband" --version >/dev/null 2>&1 || [ "$arch" != "$(uname -m | sed s/aarch64/arm64/)" ] || { echo "bundled rubberband does not run"; exit 1; }
find "$res/python" -name '__pycache__' -type d -prune -exec rm -rf {} +
rm -f "$res/python/bin/"{hypnomix,pip*,idle*,pydoc*,2to3*} 2>/dev/null || true   # their #! lines point at this build folder

echo "-- the window (Swift)"
swiftc -O -target "$target" -o "$app/Contents/MacOS/Hypnomix" "$repo/macapp/Hypnomix.swift" -framework Cocoa -framework WebKit -framework Speech -framework AVFoundation
iconpy="$repo/.venv/bin/python"; [ "$arch" = "$(uname -m | sed s/aarch64/arm64/)" ] && iconpy="$py"
[ -x "$iconpy" ] || iconpy="$py"
"$iconpy" "$repo/macapp/icon.py" "$res/Hypnomix.icns" >/dev/null 2>&1 || echo "   (no icon: continuing)"
find "$res/python" -name '__pycache__' -type d -prune -exec rm -rf {} +

if [ "$edition" = "daw" ]; then
  mictext="HypnoDAW records audio from the input you choose and captures loopback audio for mix checks."
else
  mictext="HypnoMix records what your DAW plays (through BlackHole) for loop and diagnose, and records from the audio input you choose."
fi
# the document types macOS hands to application(_:open:) (Finder double-click, Open With, `open -a Hypnomix.app x.ardour`)
doctypes="$(cat "$here/document-types.xml")"
cat > "$app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>$brand</string>
  <key>CFBundleDisplayName</key><string>$brand</string>
  <key>CFBundleIdentifier</key><string>org.hypnomix.app</string>
  <key>CFBundleExecutable</key><string>Hypnomix</string>
  <key>CFBundleIconFile</key><string>Hypnomix</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$version</string>
  <key>CFBundleVersion</key><string>$version</string>
  <key>LSMinimumSystemVersion</key><string>$min_os</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
  <key>NSAppleEventsUsageDescription</key><string>$brand shows a file chooser so you can pick a song.</string>
  <key>NSDesktopFolderUsageDescription</key><string>$brand reads and exports audio mixes, stems, and project files stored on your Desktop when you choose them.</string>
  <key>NSDocumentsFolderUsageDescription</key><string>$brand stores scan reviews and reads project files in your Documents folder.</string>
  <key>NSMicrophoneUsageDescription</key><string>$mictext</string>
  <key>NSSpeechRecognitionUsageDescription</key><string>$brand uses Apple Speech Recognition so you can talk to the AI Assistant in Voice Mode.</string>
$doctypes
</dict></plist>
PLIST

echo "-- compiling Python files ahead (the app never writes inside itself)"
"$py" -m compileall -q -j 0 "$res/python/lib" >/dev/null 2>&1 || "$py" -m compileall -q "$res/python/lib" >/dev/null 2>&1 || true
# an Intel build made on Apple silicon runs its Python through Rosetta, or not at all: then it ships without .pyc

if [ "$edition" = "daw" ]; then
  echo "-- bundling HypnoDAW engine kit (darwin-$arch, separate GPLv2 program)"
  fetch_args=(--platform "darwin-$arch" --dest "$res/engine")
  [ -n "$engine_kit" ] && fetch_args+=(--kit "$engine_kit")
  [ -n "$engine_archive" ] && fetch_args+=(--archive "$engine_archive")
  python3 "$repo/packaging/fetch_engine_kit.py" "${fetch_args[@]}"
  # Pre-sync Lua DSP scripts into the bundled engine BEFORE codesign so the app never mutates its own signed bundle at runtime.
  PYTHONPATH="$repo" python3 -c "from hypnomix.ardour import sync_studio_scripts; assert sync_studio_scripts('$res/engine') is not None, 'sync_studio_scripts did not recognize kit'"
  bash "$here/check_kit.sh" "$res/engine"
fi

if [ -n "$native_plugins_dir" ]; then
  echo "-- HypnoMix plug-ins inside the app"
  bundle_native_plugins_into_app "$native_plugins_dir" "$res/plugins"
fi

if [ -z "$hypnoamp_lib" ] && [ -n "$native_plugins_dir" ] && [ -f "$native_plugins_dir/lib/libhypnoamp.dylib" ]; then
  hypnoamp_lib="$native_plugins_dir/lib/libhypnoamp.dylib"
fi
if [ -n "$hypnoamp_lib" ]; then
  echo "-- HypnoAmp, the compiled amp engine"      # before the slice check and the signing below: both cover it
  stage_hypnoamp_into_app "$hypnoamp_lib" "$res/python/lib" || exit 1
else
  echo "-- no HypnoAmp library given: amp previews in this app use the slower NumPy version"
fi

if [ -n "$ace_dir" ]; then
  echo "-- the AI Arranger's music program (acestep.cpp)"      # before the slice check and the signing below, too
  stage_ace_server_into_app "$ace_dir" "$res/bin" || exit 1
else
  echo "-- no ace-server given: the AI Arranger in this app cannot run its music model"
fi

echo "-- verifying macOS minimum OS and $arch slices"
if [ "$edition" = "daw" ] && [ "$arch" = "arm64" ]; then
  python3 "$here/check_minos.py" --max-minos 12.7 --arch "$arch" --exclude Contents/Resources/engine "$app"
  python3 "$here/check_minos.py" --max-minos 13.0 --arch "$arch" "$res/engine"
else
  python3 "$here/check_minos.py" --max-minos 12.7 --arch "$arch" "$app"
fi

echo "-- removing AppleDouble (._*), .DS_Store and __MACOSX files before signing"
strip_appledouble "$app"
xattr -cr "$app" 2>/dev/null || true      # resource forks and Finder info are "detritus" codesign refuses; provenance stays (it can't go)
assert_no_appledouble "$app" || exit 1

echo "-- signing"
# every Mach-O inside (Python, its packages and ffmpeg), innermost first, then the app; with a Developer ID under the hardened runtime, otherwise ad hoc
machos() {
  find "$res" -path "$res/plugins" -prune -o -type f \( -name '*.so' -o -name '*.dylib' -o -perm -u+x \) -print0 |
    while IFS= read -r -d '' f; do if file -b "$f" | grep -q Mach-O; then printf '%s\t%s\0' "$(echo "$f" | tr -cd / | wc -c)" "$f"; fi; done |
    sort -z -t $'\t' -k1,1nr | while IFS= read -r -d '' l; do printf '%s\0' "${l#*$'\t'}"; done
}
# each plug-in bundle is its own signed unit (the seal covers its resources), signed whole, before the app that holds it
plugin_bundles() {
  if [ -d "$res/plugins" ]; then   # not `[ -d ] && find`: without plug-ins that returns 1, and pipefail ends the build with no message
    find "$res/plugins" -mindepth 2 -maxdepth 2 \( -name '*.clap' -o -name '*.vst3' -o -name '*.component' \) -print0
  fi
}
if [ -n "${HYPNOMIX_SIGN_ID:-}" ]; then
  ent="$here/entitlements.plist"
  # Independent files are signed at the same time (Apple's timestamp server is slow to answer), then the plug-in bundles, then
  # the app around them. codesign_retry.sh asks that server again when it refuses.
  machos | xargs -0 -n 1 -P 8 "$here/codesign_retry.sh" --options runtime --entitlements "$ent"
  plugin_bundles | xargs -0 -n 1 -P 4 "$here/codesign_retry.sh" --options runtime
  "$here/codesign_retry.sh" --options runtime --entitlements "$ent" "$app"
else
  macho_list="$work/.machos.nul"
  machos > "$macho_list"
  n="$(tr -cd '\0' < "$macho_list" | wc -c | tr -d ' ')"
  if [ "$n" -gt 0 ]; then
    xargs -0 -n 1 -P 8 codesign --force --sign - < "$macho_list" 2>/dev/null || { echo "could not sign a Mach-O file"; exit 1; }
  fi
  rm -f "$macho_list"
  plugin_bundles | xargs -0 -n 1 -P 4 codesign --force --sign - 2>/dev/null || { echo "could not sign a plug-in bundle"; exit 1; }
  codesign --force --sign - "$app"
  echo "   ad hoc: $n Mach-O files, then the app (set HYPNOMIX_SIGN_ID to sign with a Developer ID)"
fi
codesign --verify --deep --strict "$app"
assert_seal_has_no_appledouble "$app" || exit 1

if [ -n "$appout" ]; then
  mkdir -p "$appout"
  rm -rf "$appout/Hypnomix.app"
  ditto "$app" "$appout/Hypnomix.app"
  codesign --verify --deep --strict "$appout/Hypnomix.app"
  rm -rf "$work"
  echo "built $appout/Hypnomix.app ($(du -sh "$appout/Hypnomix.app" | cut -f1)); no disk image (--app-only)"
  exit 0
fi

echo "-- disk image"
stage="$work/dmg"; mkdir -p "$stage"
mv "$app" "$stage/"
ln -s /Applications "$stage/Applications"
if [ -n "$native_plugins_dir" ] && [ "${HYPNOMIX_LOOSE_PLUGINS:-}" = "1" ]; then
  stage_native_plugins "$native_plugins_dir" "$stage"      # a second, loose copy: off by default (it would double the download)
fi
strip_appledouble "$stage"               # the staged plug-ins too; the app itself was checked before signing
assert_no_appledouble "$stage" || exit 1
rm -f "$dmg"
# ULFO (Apple LZFSE, supported since macOS 10.11; well below our macOS 12 minimum): ~3x faster and smaller than UDZO zlib-9
hdiutil create -quiet -volname "$volname" -srcfolder "$stage" -fs HFS+ -format ULFO "$dmg"
if [ -n "${HYPNOMIX_SIGN_ID:-}" ]; then
  "$here/codesign_retry.sh" "$dmg"
  if [ -n "${HYPNOMIX_NOTARY_PROFILE:-}" ]; then
    login=(--keychain-profile "$HYPNOMIX_NOTARY_PROFILE")
    [ -z "${HYPNOMIX_NOTARY_KEYCHAIN:-}" ] || login+=(--keychain "$HYPNOMIX_NOTARY_KEYCHAIN")
    "$here/notarize.sh" "$dmg" "${login[@]}"
  fi
fi
echo "built $dmg ($(du -h "$dmg" | cut -f1))"
