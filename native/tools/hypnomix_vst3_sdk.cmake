# hypnomix_vst3_sdk.cmake
# One shared place that pins the VST3 SDK for every HypnoMix plug-in.
# VST3 SDK 3.8.0 and newer is MIT licensed (3.7.x was dual Steinberg / GPL-3).
# clap-wrapper's cmake/base_sdks.cmake uses VST3_SDK_ROOT when it is already set,
# so include this file BEFORE FetchContent_MakeAvailable(clap-wrapper).
include_guard(GLOBAL)
include(FetchContent)

# MSVC (Windows): one C runtime for the plug-ins, the VST3 SDK and clap-wrapper, set before any of them is created.
# The VST3 SDK builds with the static runtime (/MT); plug-ins in the same DLL must match, and a static runtime also
# means users need no Visual C++ redistributable. C11 atomics (<stdatomic.h>) need an extra switch on MSVC.
if(MSVC)
  set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>" CACHE STRING "" FORCE)
  # CMAKE_C_FLAGS (not a per-language generator expression): Visual Studio ignores those for targets that mix .c and .cpp
  string(APPEND CMAKE_C_FLAGS " /experimental:c11atomics")
endif()

set(HX_VST3_SDK_TAG "v3.8.0_build_66")
FetchContent_Declare(hx_vst3sdk
  GIT_REPOSITORY https://github.com/steinbergmedia/vst3sdk.git
  GIT_TAG ${HX_VST3_SDK_TAG}
  GIT_SHALLOW TRUE
  GIT_SUBMODULES base pluginterfaces public.sdk cmake
  SOURCE_SUBDIR hx_download_only_no_cmake_here)
FetchContent_MakeAvailable(hx_vst3sdk)
set(VST3_SDK_ROOT "${hx_vst3sdk_SOURCE_DIR}" CACHE PATH "VST3 SDK (MIT, ${HX_VST3_SDK_TAG})" FORCE)
message(STATUS "HypnoMix: VST3 SDK ${HX_VST3_SDK_TAG} at ${VST3_SDK_ROOT}")
