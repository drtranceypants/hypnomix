#!/usr/bin/env bash
# Build HypnoMix's own native plug-ins (CLAP, VST3, AUv2) from native/ into build/native-plugins/.
#
#   tools/build_native_plugins.sh [arm64|x86_64|universal]     (default: universal)
#
# Output layout (what packaging/mac/build_dmg.sh --bundle-native-plugins expects):
#   build/native-plugins/CLAP/*.clap   build/native-plugins/VST3/*.vst3   build/native-plugins/Components/*.component
# macOS deployment target is 11.0, so Intel Macs on macOS 12 can load them.
# CLAP SDK, clap-wrapper and the VST3 SDK are fetched by CMake at the versions pinned in native/*/CMakeLists.txt
# (clap-wrapper's own pins for the VST3/AU SDKs); nothing is vendored. Set CPM_SOURCE_CACHE to reuse downloads.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/.." && pwd)"
arch="${1:-universal}"
case "$arch" in
  arm64) archs="arm64" ;;
  x86_64) archs="x86_64" ;;
  universal) archs="arm64;x86_64" ;;
  *) echo "usage: $0 [arm64|x86_64|universal]" >&2; exit 2 ;;
esac
[ "$(uname -s)" = "Darwin" ] || { echo "This script is for macOS; on Windows use tools/build_native_plugins.ps1" >&2; exit 2; }

out="$root/build/native-plugins"
work="$root/build/native-cmake-${arch}"
export CPM_SOURCE_CACHE="${CPM_SOURCE_CACHE:-$root/build/native-cpm-cache}"
export MACOSX_DEPLOYMENT_TARGET=11.0
jobs="$(sysctl -n hw.ncpu 2>/dev/null || echo 4)"

# folder under native/ : CMake "all" target : artefact folders it produces
plugins=(
  "hypnobass:HypnoBass_all:HypnoBass_artefacts"
  "hypnoboard:HypnoBoard_all:HypnoBoard_artefacts"
  "hypnoharmony:HypnoHarmony_all:HypnoHarmony_artefacts"
  "hypnojam:HypnoJam_all:HypnoJam_artefacts"
  "hypnorack:HypnoRack_all:HypnoRack_artefacts"
  "the-hypnotizer-daw:TheHypnotizer_all:TheHypnotizer_artefacts"
  "ableton-sampler:HypnoSampler_all:HypnoSampler_artefacts"
  "hypnodrumgate:HypnoDrumGate_all:HypnoDrumGate_artefacts"
  "hypnoshimmer:HypnoShimmer_all:HypnoShimmer_artefacts"
)

rm -rf "$out"; mkdir -p "$out/CLAP" "$out/VST3" "$out/Components" "$work"
start=$(date +%s)
ccache_args=()
if command -v ccache >/dev/null 2>&1; then
  ccache_args=(-DCMAKE_C_COMPILER_LAUNCHER=ccache -DCMAKE_CXX_COMPILER_LAUNCHER=ccache)
fi
# Build up to 3 plug-ins concurrently so single-threaded CMake configure/link steps overlap.
max_parallel=3
if [ "$jobs" -lt "$max_parallel" ]; then max_parallel="$jobs"; fi
per_plugin_jobs=$(( (jobs + max_parallel - 1) / max_parallel ))
if [ "$per_plugin_jobs" -lt 1 ]; then per_plugin_jobs=1; fi

build_one() {
  local entry="$1"
  local dir target art
  IFS=: read -r dir target art <<<"$entry"
  local log="$work/${dir}.log"
  {
    echo "== $dir ($target, $archs, -j $per_plugin_jobs)"
    cmake -S "$root/native/$dir" -B "$work/$dir" -DCMAKE_BUILD_TYPE=Release \
      -DCMAKE_OSX_ARCHITECTURES="$archs" -DCMAKE_OSX_DEPLOYMENT_TARGET=11.0 \
      "${ccache_args[@]}" \
      -DHYPNOBASS_BUILD_TESTS=OFF -DHYPNOBOARD_BUILD_TESTS=OFF -DHYPNOHARMONY_BUILD_TESTS=OFF \
      -DHYPNOJAM_BUILD_TESTS=OFF -DHYPNORACK_BUILD_TESTS=OFF -DHYPNOTIZER_BUILD_TESTS=OFF \
      -DHYPNOSAMPLER_BUILD_TESTS=OFF -DHYPNODRUMGATE_BUILD_TESTS=OFF -DHYPNOSHIMMER_BUILD_TESTS=OFF
    cmake --build "$work/$dir" --config Release --target "$target" -j "$per_plugin_jobs"
  } >"$log" 2>&1
}

pids=()
dirs=()
failed=0
for entry in "${plugins[@]}"; do
  IFS=: read -r dir _ _ <<<"$entry"
  build_one "$entry" &
  pids+=("$!")
  dirs+=("$dir")
  if [ "${#pids[@]}" -ge "$max_parallel" ]; then
    if ! wait "${pids[0]}"; then
      echo "::error::Plug-in build failed for ${dirs[0]}" >&2
      cat "$work/${dirs[0]}.log" >&2
      failed=1
    else
      echo "== ${dirs[0]} OK"
    fi
    pids=("${pids[@]:1}")
    dirs=("${dirs[@]:1}")
  fi
done
for i in "${!pids[@]}"; do
  if ! wait "${pids[$i]}"; then
    echo "::error::Plug-in build failed for ${dirs[$i]}" >&2
    cat "$work/${dirs[$i]}.log" >&2
    failed=1
  else
    echo "== ${dirs[$i]} OK"
  fi
done
[ "$failed" -eq 0 ] || exit 1

for entry in "${plugins[@]}"; do
  IFS=: read -r dir target art <<<"$entry"
  found=0
  while IFS= read -r b; do
    case "$b" in
      *.clap)      cp -R "$b" "$out/CLAP/" ;;
      *.vst3)      cp -R "$b" "$out/VST3/" ;;
      *.component) cp -R "$b" "$out/Components/" ;;
    esac
    found=$((found + 1))
  done < <(find "$work/$dir" -maxdepth 3 -path "*/$art/*" \( -name '*.clap' -o -name '*.vst3' -o -name '*.component' \) -prune -print | sort)
  [ "$found" -gt 0 ] || { echo "No plug-in bundles produced by $dir" >&2; exit 1; }
done
python3 "$here/native_manifest.py" "$out"
echo "Built in $(( $(date +%s) - start )) s into $out"
find "$out" -mindepth 2 -maxdepth 2 | sort
