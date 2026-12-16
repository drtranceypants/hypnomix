# hypnomix_vst3_sdk.cmake
# One shared place that pins the VST3 SDK for every HypnoMix plug-in.
# VST3 SDK 3.8.0 and newer is MIT licensed (3.7.x was dual Steinberg / GPL-3).
# clap-wrapper's cmake/base_sdks.cmake uses VST3_SDK_ROOT when it is already set,
# so include this file BEFORE FetchContent_MakeAvailable(clap-wrapper).
include_guard(GLOBAL)
include(FetchContent)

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
