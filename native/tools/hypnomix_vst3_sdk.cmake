# hypnomix_vst3_sdk.cmake
# One shared place that pins the VST3 SDK for every HypnoMix plug-in.
# VST3 SDK 3.8.0 and newer is MIT licensed (3.7.x was dual Steinberg / GPL-3).
# clap-wrapper's cmake/base_sdks.cmake uses VST3_SDK_ROOT when it is already set,
# so include this file BEFORE FetchContent_MakeAvailable(clap-wrapper).
include_guard(GLOBAL)
include(FetchContent)

# MSVC (Windows): one C runtime for the plug-ins, the VST3 SDK and clap-wrapper, set before any of them is created.
# The VST3 SDK builds with the static runtime (/MT); plug-ins in the same DLL must match, and a static runtime also
# means users need no Visual C++ redistributable.
# C11 atomics (<stdatomic.h>) need /experimental:c11atomics on MSVC, and only on the C files. Neither CMAKE_C_FLAGS nor a
# per-language generator expression reaches a Visual Studio project that mixes .c and .cpp (the VST3 targets), so the flag
# is set on each .c source once the plug-in's targets exist (a deferred call at the end of the plug-in's CMakeLists).
if(MSVC)
  set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>" CACHE STRING "" FORCE)
  function(hx_msvc_c11_atomics_on_c_sources)
    get_property(_targets DIRECTORY "${CMAKE_SOURCE_DIR}" PROPERTY BUILDSYSTEM_TARGETS)
    foreach(_t IN LISTS _targets)
      get_target_property(_type ${_t} TYPE)
      if(_type STREQUAL "INTERFACE_LIBRARY" OR _type STREQUAL "UTILITY")
        continue()
      endif()
      get_target_property(_srcs ${_t} SOURCES)
      foreach(_s IN LISTS _srcs)
        if(_s MATCHES "\\.c$")
          set_source_files_properties("${_s}" DIRECTORY "${CMAKE_SOURCE_DIR}" TARGET_DIRECTORY ${_t}
            PROPERTIES COMPILE_OPTIONS "/experimental:c11atomics")
        endif()
      endforeach()
    endforeach()
  endfunction()
  cmake_language(DEFER DIRECTORY "${CMAKE_SOURCE_DIR}" CALL hx_msvc_c11_atomics_on_c_sources)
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
