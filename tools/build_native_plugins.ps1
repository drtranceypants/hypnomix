# Build HypnoMix's own native plug-ins (CLAP + VST3) from native\ into build\native-plugins\ on Windows.
#
#   powershell -ExecutionPolicy Bypass -File tools\build_native_plugins.ps1
#
# Output layout (what packaging\windows\build.ps1 -NativePluginsDir expects):
#   build\native-plugins\CLAP\*.clap     build\native-plugins\VST3\*.vst3
# The CLAP SDK, clap-wrapper and the VST3 SDK are fetched by CMake at the versions pinned in native\*\CMakeLists.txt;
# set CPM_SOURCE_CACHE to reuse downloads. Needs CMake and Visual Studio Build Tools (both on GitHub's Windows runners).
$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Repo = (Resolve-Path "$Here\..").Path
$Out = "$Repo\build\native-plugins"
$Work = "$Repo\build\native-cmake-win"
if (-not $env:CPM_SOURCE_CACHE) { $env:CPM_SOURCE_CACHE = "$Repo\build\native-cpm-cache" }

# folder under native\ : CMake "all" target
$Plugins = @(
  @("hypnobass", "HypnoBass_all"),
  @("hypnoboard", "HypnoBoard_all"),
  @("hypnoharmony", "HypnoHarmony_all"),
  @("hypnojam", "HypnoJam_all"),
  @("hypnorack", "HypnoRack_all"),
  @("the-hypnotizer-daw", "TheHypnotizer_all"),
  @("ableton-sampler", "HypnoSampler_all"),
  @("hypnodrumgate", "HypnoDrumGate_all"),
  @("hypnoshimmer", "HypnoShimmer_all")
)

if (Test-Path $Out) { Remove-Item -Recurse -Force $Out }
New-Item -ItemType Directory -Force -Path "$Out\CLAP", "$Out\VST3", $Work | Out-Null
foreach ($p in $Plugins) {
  $dir, $target = $p
  Write-Host "== $dir ($target)"
  cmake -S "$Repo\native\$dir" -B "$Work\$dir" -DHYPNOBASS_BUILD_TESTS=OFF -DHYPNOBOARD_BUILD_TESTS=OFF `
    -DHYPNOHARMONY_BUILD_TESTS=OFF -DHYPNOJAM_BUILD_TESTS=OFF -DHYPNORACK_BUILD_TESTS=OFF -DHYPNOTIZER_BUILD_TESTS=OFF `
    -DHYPNOSAMPLER_BUILD_TESTS=OFF -DHYPNODRUMGATE_BUILD_TESTS=OFF -DHYPNOSHIMMER_BUILD_TESTS=OFF
  if ($LASTEXITCODE) { throw "cmake configure failed for $dir" }
  cmake --build "$Work\$dir" --config Release --target $target --parallel
  if ($LASTEXITCODE) { throw "cmake build failed for $dir" }
  $found = 0
  $all = Get-ChildItem -Path "$Work\$dir" -Recurse -Force | Where-Object { $_.FullName -match "_artefacts" -and $_.Extension -in ".clap", ".vst3" }
  foreach ($item in $all) {
    # a .vst3 folder holds a .vst3 DLL inside it: only take the outermost one
    $inner = $all | Where-Object { $_.FullName -ne $item.FullName -and $item.FullName.StartsWith($_.FullName + "\") }
    if ($inner) { continue }
    $dest = if ($item.Extension -eq ".clap") { "$Out\CLAP" } else { "$Out\VST3" }
    Copy-Item -Recurse -Force $item.FullName $dest
    $found++
  }
  if (-not $found) { throw "No plug-in bundles produced by $dir" }
}
python "$Here\native_manifest.py" "$Out"
if ($LASTEXITCODE) { throw "writing manifest.json failed" }
Write-Host "Built into $Out"
Get-ChildItem "$Out\CLAP", "$Out\VST3" | ForEach-Object { Write-Host "  $($_.FullName)" }
