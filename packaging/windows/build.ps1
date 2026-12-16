# Build the Windows installers:
#   - HypnoMix (DAW, -Edition daw):             packaging\dist\Hypnomix-<version>-windows-x64-setup.exe
#     Bundles the verified HypnoMix Studio engine (separate GPLv2 program, with COPYING and SOURCE.txt) inside engine\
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
#     Copies native plug-in bundles (.clap, .vst3, .lv2, .dll) and hypnomix-mrt3d.exe into HypnoMix Plugins\
#
# Needs uv (https://docs.astral.sh/uv/) and Inno Setup 6 (iscc.exe; preinstalled on GitHub's Windows runners).
# Optional signing: set HYPNOMIX_SIGNTOOL to a full signtool command line, e.g.
#   signtool sign /fd sha256 /tr http://timestamp.digicert.com /td sha256 /f cert.pfx /p PASSWORD
param(
  [ValidateSet("standalone", "daw")]
  [string]$Edition = "standalone",
  [string]$EngineArchive = "",
  [string]$EngineKit = "",
  [string]$NativePluginsDir = $env:HYPNOMIX_NATIVE_PLUGINS_DIR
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
$env:UV_PYTHON_INSTALL_DIR = "$Work\pythons"
uv python install --no-bin "cpython-$PyVer-windows-x86_64-none" | Out-Null
if ($LASTEXITCODE) { throw "uv python install failed" }
$Src = Get-ChildItem "$Work\pythons" -Directory | Where-Object Name -like "cpython-$PyVer*-windows-x86_64-none" | Select-Object -First 1
if (-not $Src) { throw "uv did not install Python $PyVer" }
Copy-Item -Recurse $Src.FullName "$App\python"
Remove-Item -Recurse -Force "$Work\pythons"
Remove-Item Env:UV_PYTHON_INSTALL_DIR
$Py = "$App\python\python.exe"
Remove-Item -Force -ErrorAction SilentlyContinue "$App\python\Lib\EXTERNALLY-MANAGED"
# tkinter and tcl are left out on purpose (about 15 MB, and the app is a local web page): the installed Windows app's Choose
# buttons open the system's own dialogs through Windows PowerShell (hypnomix/app/picker.py), so it does not need them.
foreach ($d in "test", "idlelib", "tkinter", "turtledemo", "ensurepip") {
  Remove-Item -Recurse -Force -ErrorAction SilentlyContinue "$App\python\Lib\$d"
}
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue "$App\python\tcl"

Write-Host "-- HypnoMix and its packages"
uv pip install --quiet --python $Py --no-cache --only-binary llvmlite --only-binary numba "$Repo[$Extras]" imageio-ffmpeg pip   # pip: Setup -> Extras installs the other extras with it
if ($LASTEXITCODE) { throw "uv pip install failed" }

Write-Host "-- ffmpeg"
$Ff = Get-ChildItem "$App\python\Lib\site-packages\imageio_ffmpeg\binaries" -Filter "ffmpeg-*.exe" | Select-Object -First 1
if (-not $Ff) { throw "no ffmpeg binary in imageio-ffmpeg" }
Copy-Item $Ff.FullName "$App\bin\ffmpeg.exe"
uv pip uninstall --quiet --python $Py imageio-ffmpeg

Write-Host "-- Rubber Band $RbVer (the official GPL command-line program, run as a separate program)"
# Pinned and checked; the launcher and hypnomix (core/tools.py add_bundled_bin) put <app>\bin first on PATH.
$RbZip = "$Work\rubberband-$RbVer-gpl-executable-windows.zip"
Invoke-WebRequest -UseBasicParsing -Uri "https://breakfastquay.com/files/releases/rubberband-$RbVer-gpl-executable-windows.zip" -OutFile $RbZip
if ((Get-FileHash -Algorithm SHA256 $RbZip).Hash.ToLower() -ne $RbWinSha256) { throw "Rubber Band download does not match its checksum" }
Expand-Archive -Force $RbZip "$Work\rubberband-x"
$RbDir = "$Work\rubberband-x\rubberband-$RbVer-gpl-executable-windows"
Copy-Item "$RbDir\rubberband.exe", "$RbDir\sndfile.dll" "$App\bin\"
New-Item -ItemType Directory -Force -Path "$App\licenses\rubberband" | Out-Null
Copy-Item "$RbDir\COPYING.txt" "$App\licenses\rubberband\COPYING.txt"
(Get-Content -Raw "$Repo\packaging\rubberband-SOURCE.txt").Replace("@RB_VER@", $RbVer) | Set-Content -Encoding utf8 "$App\licenses\rubberband\SOURCE.txt"
Remove-Item -Recurse -Force "$Work\rubberband-x", $RbZip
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
  Write-Host "-- bundling HypnoMix Studio engine kit (windows-x64, separate GPLv2 program)"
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
  Write-Host "-- staging native plug-ins from $NativePluginsDir"
  $PlugDst = "$App\HypnoMix Plugins"
  $Staged = 0
  # ._X.clap is a Mac AppleDouble sidecar (a folder copied from a Mac), not a plug-in
  $Items = Get-ChildItem -Path $NativePluginsDir -Force | Where-Object {
    (-not $_.Name.StartsWith("._")) -and
    ($_.Extension -in @(".clap", ".vst3", ".lv2", ".dll") -or $_.Name -in @("hypnomix-mrt3d.exe", "hypnomix-mrt3d"))
  }
  foreach ($Item in $Items) {
    New-Item -ItemType Directory -Force -Path $PlugDst | Out-Null
    $Target = Join-Path $PlugDst $Item.Name
    if (Test-Path $Target) { Remove-Item -Recurse -Force $Target }
    if ($Item.PSIsContainer) {
      Copy-Item -Recurse -Force $Item.FullName $Target
    } else {
      Copy-Item -Force $Item.FullName $Target
    }
    $Staged++
  }
  Write-Host "   staged $Staged native plug-in artifact(s) into $PlugDst"
} elseif ($NativePluginsDir) {
  Write-Host "-- native plug-ins directory '$NativePluginsDir' not found; skipping native plug-ins staging"
}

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
