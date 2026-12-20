# Build HypnoMix's own native plug-ins (CLAP + VST3) from native\ into build\native-plugins\ on Windows.
#
#   powershell -ExecutionPolicy Bypass -File tools\build_native_plugins.ps1
#
# Output layout (what packaging\windows\build.ps1 -NativePluginsDir expects):
#   build\native-plugins\CLAP\*.clap     build\native-plugins\VST3\*.vst3
# The CLAP SDK, clap-wrapper and the VST3 SDK are fetched by CMake at the versions pinned in native\*\CMakeLists.txt;
# set CPM_SOURCE_CACHE to reuse downloads. Needs CMake and Visual Studio Build Tools (both on GitHub's Windows runners).
# -Strict: fail when no plug-in builds at all (by default the installer then ships without them).
param([switch]$Strict)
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

# MSVC compiles C11 <stdatomic.h> only with this switch (Visual Studio 2022 17.5 and later); CMake adds /std:c11 itself.
$env:CFLAGS = "/experimental:c11atomics"
if (Test-Path $Out) { Remove-Item -Recurse -Force $Out }
New-Item -ItemType Directory -Force -Path "$Out\CLAP", "$Out\VST3", $Work | Out-Null
# One plug-in that will not build on Windows (HypnoJam needs POSIX shared memory) must not stop the others: each failure
# is listed in the job summary and in not-built.txt, and the manifest leaves it out, so the installer offers what was built.
$Failed = @()
foreach ($p in $Plugins) {
  $dir, $target = $p
  Write-Host "== $dir ($target)"
  try {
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
  } catch {
    Write-Warning "$dir did not build on Windows: $_"
    $Failed += $dir
  }
}
Set-Content -Path "$Out\not-built.txt" -Value ($Failed -join "`n") -Encoding utf8
if ($Failed.Count -eq $Plugins.Count) {
  # The plug-in sources still use GCC/Clang-only atomics and POSIX headers, so MSVC builds none of them yet. The Windows
  # installer then ships without them, as every Windows release before 2.1.0 did: no manifest.json, and the installer job
  # sees that and leaves the plug-ins out instead of failing the release. -Strict turns this back into an error.
  $msg = "No HypnoMix plug-in builds on Windows yet (MSVC): the Windows installer ships without them."
  if ($Strict) { throw $msg }
  Write-Host "::warning title=Windows plug-ins::$msg"
  if ($env:GITHUB_STEP_SUMMARY) { Add-Content -Path $env:GITHUB_STEP_SUMMARY -Value "### Native plug-ins (Windows)`n$msg" }
  exit 0
}
if ($env:GITHUB_STEP_SUMMARY) {
  $note = if ($Failed.Count) { "Not built on Windows: " + ($Failed -join ", ") } else { "Every plug-in built." }
  Add-Content -Path $env:GITHUB_STEP_SUMMARY -Value "### Native plug-ins (Windows)`n$note"
}
python "$Here\native_manifest.py" "$Out" --allow-missing
if ($LASTEXITCODE) { throw "writing manifest.json failed" }
Write-Host "Built into $Out"
Get-ChildItem "$Out\CLAP", "$Out\VST3" | ForEach-Object { Write-Host "  $($_.FullName)" }
