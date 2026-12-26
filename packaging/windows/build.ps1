# Build the Windows installers:
#   - HypnoMix (DAW, -Edition daw):             packaging\dist\Hypnomix-<version>-windows-x64-setup.exe
#     Bundles the verified HypnoDAW engine (separate GPLv2 program, with COPYING and SOURCE.txt) inside engine\
#     so Studio opens straight away with zero download step.
#   - HypnoMix Standalone (-Edition standalone): packaging\dist\Hypnomix-Standalone-<version>-windows-x64-setup.exe
#     Pure MIT install (no engine inside) for Ableton Live, REAPER, or any other DAW; Studio can still be added later from Setup.
#
#   powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1 -Edition daw
#   powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1 -Edition standalone
#   powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1 -Edition daw -NativePluginsDir build\native-plugins
#
# Optional native plug-ins staging (zero effect when unset or folder absent):
#   -NativePluginsDir <dir> or HYPNOMIX_NATIVE_PLUGINS_DIR=<dir>
#     Puts the native plug-ins (from tools\build_native_plugins.ps1) in <app>\plugins\{CLAP,VST3}; the app offers to install them
#     <dir>\lib\hypnoamp.dll, the compiled amp engine (native\hypnoamp), goes beside the app's own code
#   -AceServerDir <dir>
#     Puts the AI Arranger's music program (ace-server.exe, its DLLs and LICENCES.txt, made by packaging\acestep\fetch_or_build.py)
#     in <app>\bin\acestep
#
# Needs uv (https://docs.astral.sh/uv/) and Inno Setup 6 (iscc.exe; preinstalled on GitHub's Windows runners).
# Optional signing: set HYPNOMIX_SIGNTOOL to a full signtool command line, e.g.
#   signtool sign /fd sha256 /tr http://timestamp.digicert.com /td sha256 /f cert.pfx /p PASSWORD
param(
  [ValidateSet("standalone", "daw")]
  [string]$Edition = "standalone",
  [string]$EngineArchive = "",
  [string]$EngineKit = "",
  [string]$NativePluginsDir = $env:HYPNOMIX_NATIVE_PLUGINS_DIR,
  [string]$AceServerDir = ""
)
$ErrorActionPreference = "Stop"
$PyVer = if ($env:HYPNOMIX_PYTHON) { $env:HYPNOMIX_PYTHON } else { "3.12" }
$Extras = "assistant,critique"
$RbVer = "4.0.0"                       # Rubber Band, bundled as its own program (GPL); packaging/rubberband-SOURCE.txt
$RbWinSha256 = "f2d47fc64dbb42f6cc62edf7933ac4fa89d8f0ef8b9cf97b6afc263a7fe05644"

$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Repo = (Resolve-Path "$Here\..\..").Path
$Version = (Select-String -Path "$Repo\pyproject.toml" -Pattern '^version = "(.*)"').Matches[0].Groups[1].Value
$Work = "$Repo\packaging\build\windows-x64-$Edition"
$App = "$Work\Hypnomix"
$Dist = "$Repo\packaging\dist"
$OutputBase = if ($Edition -eq "daw") { "Hypnomix-$Version-windows-x64-setup" } else { "Hypnomix-Standalone-$Version-windows-x64-setup" }
Write-Host "== HypnoMix $Version ($Edition) for Windows x64"
if (Test-Path $Work) { Remove-Item -Recurse -Force $Work }
New-Item -ItemType Directory -Force -Path $App, $Dist, "$App\bin" | Out-Null

Write-Host "-- Python $PyVer (python-build-standalone, through uv)"
$PyCache = "$Repo\packaging\build\.pythons"
New-Item -ItemType Directory -Force -Path $PyCache | Out-Null
function Remove-StalePythonLink([string]$Path) {
  $Item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
  if (-not $Item) { return }
  if ($Item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
    try { [System.IO.Directory]::Delete($Path, $false) } catch { [System.IO.File]::Delete($Path) }
  } elseif (-not $Item.PSIsContainer) {
    Remove-Item -LiteralPath $Path -Force
  } elseif (-not (Test-Path (Join-Path $Path "python.exe") -PathType Leaf)) {
    Remove-Item -LiteralPath $Path -Recurse -Force
  }
}
function Find-CachedPython([string]$CacheDir, [string]$Ver) {
  Get-ChildItem $CacheDir -Directory -ErrorAction SilentlyContinue |
    Where-Object {
      -not ($_.Attributes -band [IO.FileAttributes]::ReparsePoint) -and
      ($_.Name -like "cpython-$Ver.*-windows-x86_64-none" -or $_.Name -eq "cpython-$Ver-windows-x86_64-none") -and
      (Test-Path (Join-Path $_.FullName "python.exe") -PathType Leaf)
    } | Sort-Object Name -Descending | Select-Object -First 1
}
$MinorLink = Join-Path $PyCache "cpython-$PyVer-windows-x86_64-none"
# actions/cache on Windows can restore uv's minor-version junction as a broken link/file, making uv fail with os error 267.
Remove-StalePythonLink $MinorLink
$Src = Find-CachedPython $PyCache $PyVer
if ($Src) {
  & (Join-Path $Src.FullName "python.exe") -c "import sys; want = tuple(int(x) for x in '$PyVer'.split('.')[:2]); sys.exit(0 if sys.version_info[:2] == want else 1)" 2>$null
  if ($LASTEXITCODE -ne 0) {
    Remove-Item -LiteralPath $Src.FullName -Recurse -Force -ErrorAction SilentlyContinue
    $Src = $null
  }
}
if (-not $Src) {
  Remove-StalePythonLink $MinorLink
  $env:UV_PYTHON_INSTALL_DIR = $PyCache
  try {
    uv python install --no-bin "cpython-$PyVer-windows-x86_64-none" | Out-Null
    if ($LASTEXITCODE) { throw "uv python install failed" }
  } finally {
    Remove-Item Env:UV_PYTHON_INSTALL_DIR -ErrorAction SilentlyContinue
  }
  Remove-StalePythonLink $MinorLink
  $Src = Find-CachedPython $PyCache $PyVer
}
if (-not $Src) { throw "uv did not install Python $PyVer" }
Copy-Item -Recurse $Src.FullName "$App\python"
$Py = "$App\python\python.exe"
Remove-Item -Force -ErrorAction SilentlyContinue "$App\python\Lib\EXTERNALLY-MANAGED"
# tkinter and tcl are left out on purpose (about 15 MB, and the app is a local web page): the installed Windows app's Choose
# buttons open the system's own dialogs through Windows PowerShell (hypnomix/app/picker.py), so it does not need them.
foreach ($d in "test", "idlelib", "tkinter", "turtledemo", "ensurepip") {
  Remove-Item -Recurse -Force -ErrorAction SilentlyContinue "$App\python\Lib\$d"
}
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue "$App\python\tcl"

Write-Host "-- HypnoMix and its packages"
uv pip install --quiet --python $Py --only-binary llvmlite --only-binary numba "$Repo[$Extras]" imageio-ffmpeg pip   # pip: Setup -> Extras installs the other extras with it
if ($LASTEXITCODE) { throw "uv pip install failed" }

Write-Host "-- ffmpeg"
$Ff = Get-ChildItem "$App\python\Lib\site-packages\imageio_ffmpeg\binaries" -Filter "ffmpeg-*.exe" | Select-Object -First 1
if (-not $Ff) { throw "no ffmpeg binary in imageio-ffmpeg" }
Copy-Item $Ff.FullName "$App\bin\ffmpeg.exe"
uv pip uninstall --quiet --python $Py imageio-ffmpeg

Write-Host "-- Rubber Band $RbVer (the official GPL command-line program, run as a separate program)"
# Pinned and checked; the launcher and hypnomix (core/tools.py add_bundled_bin) put <app>\bin first on PATH.
$RbCache = "$Repo\packaging\build\.rubberband"
New-Item -ItemType Directory -Force -Path $RbCache | Out-Null
$RbZip = "$RbCache\rubberband-$RbVer-gpl-executable-windows.zip"
if (-not (Test-Path $RbZip)) {
  Invoke-WebRequest -UseBasicParsing -Uri "https://breakfastquay.com/files/releases/rubberband-$RbVer-gpl-executable-windows.zip" -OutFile $RbZip
}
if ((Get-FileHash -Algorithm SHA256 $RbZip).Hash.ToLower() -ne $RbWinSha256) {
  Remove-Item -Force -ErrorAction SilentlyContinue $RbZip
  throw "Rubber Band download does not match its checksum"
}
Expand-Archive -Force $RbZip "$Work\rubberband-x"
$RbDir = "$Work\rubberband-x\rubberband-$RbVer-gpl-executable-windows"
Copy-Item "$RbDir\rubberband.exe", "$RbDir\sndfile.dll" "$App\bin\"
New-Item -ItemType Directory -Force -Path "$App\licenses\rubberband" | Out-Null
Copy-Item "$RbDir\COPYING.txt" "$App\licenses\rubberband\COPYING.txt"
(Get-Content -Raw "$Repo\packaging\rubberband-SOURCE.txt").Replace("@RB_VER@", $RbVer) | Set-Content -Encoding utf8 "$App\licenses\rubberband\SOURCE.txt"
Remove-Item -Recurse -Force "$Work\rubberband-x"
& "$App\bin\rubberband.exe" --version
if ($LASTEXITCODE) { throw "bundled rubberband does not run" }
Remove-Item -Force -ErrorAction SilentlyContinue "$App\python\Scripts\hypnomix.exe"   # points at this build folder

Write-Host "-- launcher and icon"
Copy-Item "$Here\launcher.pyw" "$App\launcher.pyw"
& $Py "$Repo\macapp\icon.py" "$App\hypnomix.ico"
if ($LASTEXITCODE) { throw "icon failed" }
Copy-Item "$Repo\LICENSE" "$App\LICENSE.txt"
Copy-Item "$Repo\THIRD_PARTY.md" "$App\THIRD_PARTY.txt"

Write-Host "-- compiling Python files ahead"
Get-ChildItem -Path "$App\python" -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
& $Py -m compileall -q -j 0 "$App\python\Lib" | Out-Null

if ($Edition -eq "daw") {
  Write-Host "-- bundling HypnoDAW engine kit (windows-x64, separate GPLv2 program)"
  $FetchArgs = @("$Repo\packaging\fetch_engine_kit.py", "--platform", "windows-x64", "--dest", "$App\engine")
  if ($EngineKit) { $FetchArgs += @("--kit", $EngineKit) }
  if ($EngineArchive) { $FetchArgs += @("--archive", $EngineArchive) }
  & $Py @FetchArgs
  if ($LASTEXITCODE) { throw "fetch_engine_kit.py failed" }
  # Pre-sync Lua DSP scripts into the bundled engine before packaging so the app never mutates its own install folder at runtime.
  & $Py -c "from hypnomix.ardour import sync_studio_scripts; assert sync_studio_scripts(r'$App\engine') is not None, 'sync_studio_scripts did not recognize kit'"
  if ($LASTEXITCODE) { throw "sync_studio_scripts failed" }
}

if ($NativePluginsDir -and (Test-Path $NativePluginsDir -PathType Container)) {
  Write-Host "-- HypnoMix plug-ins inside the app ($NativePluginsDir)"
  # {app}\plugins\{CLAP,VST3} + manifest.json: the app offers to copy them into the person's own plug-in folders on first launch
  if (-not (Test-Path "$NativePluginsDir\manifest.json")) { throw "$NativePluginsDir has no manifest.json (run tools\build_native_plugins.ps1)" }
  $PlugDst = "$App\plugins"
  New-Item -ItemType Directory -Force -Path $PlugDst | Out-Null
  $Staged = 0
  foreach ($Kind in "CLAP", "VST3") {
    if (-not (Test-Path "$NativePluginsDir\$Kind")) { continue }
    New-Item -ItemType Directory -Force -Path "$PlugDst\$Kind" | Out-Null
    # ._X.clap is a Mac AppleDouble sidecar (a folder copied from a Mac), not a plug-in
    foreach ($Item in (Get-ChildItem -Path "$NativePluginsDir\$Kind" -Force | Where-Object { -not $_.Name.StartsWith("._") -and $_.Name -ne ".DS_Store" })) {
      Copy-Item -Recurse -Force $Item.FullName "$PlugDst\$Kind\$($Item.Name)"
      $Staged++
    }
  }
  Copy-Item -Force "$NativePluginsDir\manifest.json" "$PlugDst\manifest.json"
  if (-not $Staged) { throw "no plug-in bundles in $NativePluginsDir" }
  Write-Host "   $Staged plug-in bundle(s) inside $PlugDst"
} elseif ($NativePluginsDir) {
  Write-Host "-- native plug-ins directory '$NativePluginsDir' not found; skipping native plug-ins staging"
}

# >>> hypnoamp-stage (tests/test_hypnoamp_installer_packaging.py runs this block on its own)
# The compiled amp engine (native\hypnoamp) goes where hypnomix\app\daw_amp_modeler.py looks first. Without it previews still
# work, on the slower NumPy version, so installers.yml checks each installed app (native\hypnoamp\check_installed.py).
$HypnoAmpDll = if ($NativePluginsDir) { "$NativePluginsDir\lib\hypnoamp.dll" } else { "" }
if ($HypnoAmpDll -and (Test-Path $HypnoAmpDll -PathType Leaf)) {
  Write-Host "-- HypnoAmp, the compiled amp engine"
  $AmpPkg = "$App\python\Lib\site-packages\hypnomix\app"
  if (-not (Test-Path $AmpPkg -PathType Container)) { throw "no hypnomix\app folder in the app's Python: $AmpPkg" }
  New-Item -ItemType Directory -Force -Path "$AmpPkg\native" | Out-Null
  Copy-Item -Force $HypnoAmpDll "$AmpPkg\native\hypnoamp.dll"
} else {
  Write-Host "-- no HypnoAmp library given: amp previews in this app use the slower NumPy version"
}
# <<< hypnoamp-stage

# >>> acestep-stage (tests/test_acestep_packaging.py runs this block on its own)
# The program that runs the AI Arranger's music model, with its DLLs, gets a folder of its own, where
# hypnomix\app\ace_native.py looks first. Without it the app says that the program is missing, so installers.yml checks each app.
if ($AceServerDir) {
  Write-Host "-- the AI Arranger's music program (acestep.cpp)"
  foreach ($Need in "ace-server.exe", "LICENCES.txt") {
    if (-not (Test-Path "$AceServerDir\$Need" -PathType Leaf)) { throw "no $Need in $AceServerDir" }
  }
  New-Item -ItemType Directory -Force -Path "$App\bin\acestep" | Out-Null
  Copy-Item -Force "$AceServerDir\ace-server.exe", "$AceServerDir\*.dll", "$AceServerDir\LICENCES.txt" "$App\bin\acestep\"
} else {
  Write-Host "-- no ace-server given: the AI Arranger in this app cannot run its music model"
}
# <<< acestep-stage

Write-Host "-- removing Mac leftovers (._* AppleDouble, .DS_Store, __MACOSX) from the install folder"
# Engine kits and plug-in folders packed on a Mac can carry them; on Windows they are junk files the installer would copy
# (a "._x.dll" even looks like a library to a plug-in scan). Folders first, so nothing inside them is walked twice.
Get-ChildItem -Path $App -Recurse -Force -Directory -Filter "__MACOSX" -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force
Get-ChildItem -Path $App -Recurse -Force -ErrorAction SilentlyContinue |
  Where-Object { $_.Name.StartsWith("._") -or $_.Name -eq ".DS_Store" } |
  Sort-Object { $_.FullName.Length } -Descending | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
$Left = @(Get-ChildItem -Path $App -Recurse -Force -ErrorAction SilentlyContinue |
  Where-Object { $_.Name.StartsWith("._") -or $_.Name -eq ".DS_Store" -or $_.Name -eq "__MACOSX" })
if ($Left.Count) { throw "Mac leftovers still in the install folder, e.g. $($Left[0].FullName)" }

Write-Host "-- installer (Inno Setup)"
$Iscc = (Get-Command iscc.exe -ErrorAction SilentlyContinue).Source
if (-not $Iscc) { $Iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" }
if (-not (Test-Path $Iscc)) { throw "Inno Setup 6 (iscc.exe) not found: https://jrsoftware.org/isdl.php" }
$SignArgs = @()
if ($env:HYPNOMIX_SIGNTOOL) { $SignArgs = @("/Ssigntool=$($env:HYPNOMIX_SIGNTOOL) `$f", "/DSIGN=1") }
& $Iscc /Q "/DAppVersion=$Version" "/DSourceDir=$App" "/DOutDir=$Dist" "/DOutputBase=$OutputBase" "/DEdition=$Edition" @SignArgs "$Here\hypnomix.iss"
if ($LASTEXITCODE) { throw "iscc failed" }
$Out = "$Dist\$OutputBase.exe"
Write-Host ("built $Out ({0:N0} MB)" -f ((Get-Item $Out).Length / 1MB))
