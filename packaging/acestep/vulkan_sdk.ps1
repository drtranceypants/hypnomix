# Installs the Vulkan SDK the Windows build of ace-server needs (headers, the loader's import library and the shader
# compiler), from LunarG, one fixed version, checked by SHA-256. For a build computer only: nothing of it goes into the app.
$ErrorActionPreference = "Stop"
$Version = "1.4.309.0"
$Sha = "48b132169b64fe65cdb0f20970195335a65354e73f1ea5373032c2a8bbad4297"
$File = "VulkanSDK-$Version-Installer.exe"
$Dir = Join-Path ([IO.Path]::GetTempPath()) "vulkan-sdk-setup"
New-Item -ItemType Directory -Force -Path $Dir | Out-Null
$Setup = Join-Path $Dir $File
$ProgressPreference = "SilentlyContinue"
Invoke-WebRequest -Uri "https://sdk.lunarg.com/sdk/download/$Version/windows/$File" -OutFile $Setup
$Got = (Get-FileHash -Algorithm SHA256 $Setup).Hash.ToLower()
if ($Got -ne $Sha) { throw "SHA-256 mismatch for ${File}: got $Got expected $Sha" }
$Root = "C:\VulkanSDK\$Version"
$P = Start-Process -FilePath $Setup -ArgumentList "--root", $Root, "--accept-licenses", "--default-answer", "--confirm-command", "install" -Wait -PassThru
if ($P.ExitCode -ne 0) { throw "the Vulkan SDK setup ended with code $($P.ExitCode)" }
if (-not (Test-Path "$Root\Bin\glslc.exe")) { throw "glslc.exe is missing after the setup" }
# ggml also asks CMake for the package "SPIRV-Headers", which this SDK does not bring: the same version's headers, one commit
$SpirvPin = "09913f088a1197aba4aefd300a876b2ebbaa3391"   # tag vulkan-sdk-1.4.309.0
$SpirvSrc = Join-Path $Dir "spirv-headers"
$Spirv = "$Root\spirv-headers"
git init -q $SpirvSrc
git -C $SpirvSrc fetch -q --depth 1 https://github.com/KhronosGroup/SPIRV-Headers.git $SpirvPin
git -C $SpirvSrc checkout -q FETCH_HEAD
if ((git -C $SpirvSrc rev-parse HEAD) -ne $SpirvPin) { throw "SPIRV-Headers is not at the pinned commit" }
cmake -S $SpirvSrc -B "$SpirvSrc\build" "-DCMAKE_INSTALL_PREFIX=$Spirv" -DSPIRV_HEADERS_ENABLE_TESTS=OFF
cmake --install "$SpirvSrc\build" --config Release
if (-not (Test-Path "$Spirv\share\cmake\SPIRV-Headers\SPIRV-HeadersConfig.cmake")) { throw "SPIRV-Headers was not installed" }
$env:CMAKE_PREFIX_PATH = $Spirv
$env:VULKAN_SDK = $Root
$env:PATH = "$Root\Bin;$env:PATH"
if ($env:GITHUB_ENV) {
  "CMAKE_PREFIX_PATH=$Spirv" | Out-File -FilePath $env:GITHUB_ENV -Append -Encoding utf8
  "VULKAN_SDK=$Root" | Out-File -FilePath $env:GITHUB_ENV -Append -Encoding utf8
  "$Root\Bin" | Out-File -FilePath $env:GITHUB_PATH -Append -Encoding utf8
}
Remove-Item -Recurse -Force $Dir
