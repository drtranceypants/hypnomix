cmake_minimum_required(VERSION 3.21)
if(APPLE AND NOT CMAKE_OSX_ARCHITECTURES)
  set(CMAKE_OSX_ARCHITECTURES "arm64;x86_64" CACHE STRING "Universal macOS build (Apple Silicon + Intel 12.7.6+)" FORCE)
endif()
project(HypnoHarmony VERSION 1.1.0 LANGUAGES C CXX)
if(APPLE)
  enable_language(OBJC)
  enable_language(OBJCXX)
endif()

set(CMAKE_C_STANDARD 11)
set(CMAKE_CXX_STANDARD 17)
if(APPLE AND NOT CMAKE_OSX_DEPLOYMENT_TARGET)
  set(CMAKE_OSX_DEPLOYMENT_TARGET "11.0" CACHE STRING "" FORCE)
endif()

set(CLAP_WRAPPER_DOWNLOAD_DEPENDENCIES TRUE CACHE BOOL "Fetch VST3/AUv2 SDKs" FORCE)
include(FetchContent)

set(HX_DEPS "${CMAKE_CURRENT_SOURCE_DIR}/../the-hypnotizer-daw/build/_deps")
if(EXISTS "${HX_DEPS}/clap-src")
  set(FETCHCONTENT_SOURCE_DIR_CLAP "${HX_DEPS}/clap-src" CACHE PATH "" FORCE)
endif()
if(EXISTS "${HX_DEPS}/clap-wrapper-src")
  set(FETCHCONTENT_SOURCE_DIR_CLAP-WRAPPER "${HX_DEPS}/clap-wrapper-src" CACHE PATH "" FORCE)
endif()

FetchContent_Declare(clap GIT_REPOSITORY https://github.com/free-audio/clap.git GIT_TAG 1.2.11)
FetchContent_Declare(clap-wrapper GIT_REPOSITORY https://github.com/free-audio/clap-wrapper.git GIT_TAG v0.11.0)
# VST3 SDK 3.8 (MIT), pinned in one shared place
include("${CMAKE_CURRENT_SOURCE_DIR}/../tools/hypnomix_vst3_sdk.cmake")
FetchContent_MakeAvailable(clap clap-wrapper)
# AU parameter defaults: clap-wrapper publishes min/0 instead of the CLAP default (P0-1)
include("${CMAKE_CURRENT_SOURCE_DIR}/../tools/patch_clap_wrapper_au_defaults.cmake")
hx_patch_clap_wrapper_au_defaults()
# AUv2 state-restore crash (rescan vs GetParameterInfo race on the clump map): see the file below
include("${CMAKE_CURRENT_SOURCE_DIR}/../the-hypnotizer-daw/cmake/patch_clap_wrapper_clump_race.cmake")
hx_patch_clap_wrapper_clump_race()

set(HH_SRC src/hh_clap.c)
if(APPLE)
  list(APPEND HH_SRC src/hh_gui_macos.mm)
endif()
set(HH_ART "${CMAKE_BINARY_DIR}/HypnoHarmony_artefacts")

# --- Bundle finalize (macOS), runs on EVERY build ---
# Re-running CMake (configure/generate) rewrites <bundle>/Contents/Info.plist as a plain 'APPL' plist, and
# clap-wrapper only copies its AudioComponents plist into the .component as a pre-link step. After a reconfigure
# with nothing to relink the AU lost its AudioComponents, so auval / hosts could not find it. The linker's ad-hoc
# signature also covers only the binary, never the bundle ("code object is not signed at all"). This always-run
# step restores the generated AU plist (if any) and ad-hoc signs the bundle whenever it is not validly signed;
# it runs after the bundle's own POST_BUILD resource copies, so nothing touches the bundle after signing.
function(hx_finalize_bundle TARGET_NAME BUNDLE_PATH)
  if(NOT APPLE)
    return()
  endif()
  set(_cmds "")
  set(_plist "${CMAKE_CURRENT_BINARY_DIR}/${TARGET_NAME}-build-helper-output/auv2_Info.plist")
  if(TARGET ${TARGET_NAME}-build-helper)
    list(APPEND _cmds COMMAND ${CMAKE_COMMAND} -E copy_if_different "${_plist}" "${BUNDLE_PATH}/Contents/Info.plist")
  endif()
  add_custom_target(${TARGET_NAME}_finalize ALL
    ${_cmds}
    COMMAND /bin/sh -c "/usr/bin/codesign --verify --strict \"$1\" 2>/dev/null || /usr/bin/codesign --force --sign - --timestamp=none \"$1\"" hx-sign "${BUNDLE_PATH}"
    COMMENT "Finalizing ${BUNDLE_PATH} (AU plist + ad-hoc signature)"
    VERBATIM)
  add_dependencies(${TARGET_NAME}_finalize ${TARGET_NAME} ${ARGN})
  set_property(GLOBAL APPEND PROPERTY HX_FINALIZE_TARGETS ${TARGET_NAME}_finalize)
endfunction()

function(hh_bundle_ui TARGET_NAME BUNDLE_PATH)
  if(APPLE)
    add_custom_command(TARGET ${TARGET_NAME} POST_BUILD
      COMMAND ${CMAKE_COMMAND} -E make_directory "${BUNDLE_PATH}/Contents/Resources/hypnoharmony-root/ui"
      COMMAND ${CMAKE_COMMAND} -E copy_directory "${CMAKE_CURRENT_SOURCE_DIR}/ui" "${BUNDLE_PATH}/Contents/Resources/hypnoharmony-root/ui"
    )
    # Editor-only edits (ui/*.html/js/css) don't relink the plug-in, so also copy on every build
    add_custom_target(${TARGET_NAME}_ui ALL
      COMMAND ${CMAKE_COMMAND} -E copy_directory "${CMAKE_CURRENT_SOURCE_DIR}/ui" "${BUNDLE_PATH}/Contents/Resources/hypnoharmony-root/ui"
      DEPENDS ${TARGET_NAME}
    )
    set_property(GLOBAL APPEND PROPERTY HH_UI_TARGETS ${TARGET_NAME}_ui)
    hx_finalize_bundle(${TARGET_NAME} "${BUNDLE_PATH}" ${TARGET_NAME}_ui) # sign after the UI copy
  endif()
endfunction()

# --- CLAP ---
add_library(HypnoHarmony_clap MODULE ${HH_SRC})
target_compile_definitions(HypnoHarmony_clap PRIVATE HH_OBJC_SUFFIX=CLAP_v1)
target_include_directories(HypnoHarmony_clap PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")
target_link_libraries(HypnoHarmony_clap PRIVATE clap)
if(NOT WIN32)
  target_link_libraries(HypnoHarmony_clap PRIVATE m)
endif()
if(APPLE)
  target_link_libraries(HypnoHarmony_clap PRIVATE "-framework Cocoa" "-framework WebKit")
  set_target_properties(HypnoHarmony_clap PROPERTIES BUNDLE TRUE BUNDLE_EXTENSION clap
    OUTPUT_NAME "HypnoHarmony" MACOSX_BUNDLE_GUI_IDENTIFIER org.hypnomix.hypnoharmony
    MACOSX_BUNDLE_BUNDLE_NAME "HypnoHarmony" MACOSX_BUNDLE_BUNDLE_VERSION "1.1.0"
    MACOSX_BUNDLE_SHORT_VERSION_STRING "1.1.0" LIBRARY_OUTPUT_DIRECTORY "${HH_ART}")
  hh_bundle_ui(HypnoHarmony_clap "${HH_ART}/HypnoHarmony.clap")
else()
  set_target_properties(HypnoHarmony_clap PROPERTIES OUTPUT_NAME "HypnoHarmony" SUFFIX ".clap" PREFIX ""
    LIBRARY_OUTPUT_DIRECTORY "${HH_ART}")
endif()

# --- VST3 ---
add_library(HypnoHarmony_vst3 MODULE ${HH_SRC})
target_compile_definitions(HypnoHarmony_vst3 PRIVATE HH_OBJC_SUFFIX=VST3_v1)
target_include_directories(HypnoHarmony_vst3 PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")
target_link_libraries(HypnoHarmony_vst3 PRIVATE clap)
if(NOT WIN32)
  target_link_libraries(HypnoHarmony_vst3 PRIVATE m)
endif()
if(APPLE)
  target_link_libraries(HypnoHarmony_vst3 PRIVATE "-framework Cocoa" "-framework WebKit")
endif()
target_add_vst3_wrapper(TARGET HypnoHarmony_vst3 OUTPUT_NAME "HypnoHarmony"
  BUNDLE_IDENTIFIER "org.hypnomix.hypnoharmony.vst3" BUNDLE_VERSION "${PROJECT_VERSION}")
set_target_properties(HypnoHarmony_vst3 PROPERTIES LIBRARY_OUTPUT_DIRECTORY "${HH_ART}")
hh_bundle_ui(HypnoHarmony_vst3 "${HH_ART}/HypnoHarmony.vst3")

# --- AUv2 (macOS 'aumf' music effect: Stereo In + Sidechain -> Stereo Out, with MIDI in) ---
# 'aumf' (not 'aufx') so Logic/Live route MIDI to the vocoder / Harmony Hold. clap-wrapper builds its
# buses from the CLAP audio ports for every type, so the sidechain input is kept (same as HypnoBoard).
if(APPLE)
  add_library(HypnoHarmony_auv2 MODULE ${HH_SRC})
  target_compile_definitions(HypnoHarmony_auv2 PRIVATE HH_OBJC_SUFFIX=AUV2_v1)
  target_include_directories(HypnoHarmony_auv2 PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")
  target_link_libraries(HypnoHarmony_auv2 PRIVATE clap m "-framework Cocoa" "-framework WebKit")
  target_add_auv2_wrapper(TARGET HypnoHarmony_auv2
    OUTPUT_NAME "HypnoHarmony"
    BUNDLE_IDENTIFIER "org.hypnomix.hypnoharmony"
    BUNDLE_VERSION ${PROJECT_VERSION}
    MANUFACTURER_NAME "HypnoMix"
    MANUFACTURER_CODE "HxMx"
    SUBTYPE_CODE "HxHm"
    INSTRUMENT_TYPE "aumf")
  set_target_properties(HypnoHarmony_auv2 PROPERTIES LIBRARY_OUTPUT_DIRECTORY "${HH_ART}")
  hh_bundle_ui(HypnoHarmony_auv2 "${HH_ART}/HypnoHarmony.component")
  # (the AudioComponents Info.plist is restored and the bundle re-signed on every build by hx_finalize_bundle)
endif()

add_custom_target(HypnoHarmony_all DEPENDS HypnoHarmony_clap HypnoHarmony_vst3)
get_property(_hh_ui_targets GLOBAL PROPERTY HH_UI_TARGETS)
if(_hh_ui_targets)
  add_dependencies(HypnoHarmony_all ${_hh_ui_targets})
endif()
if(APPLE)
  add_dependencies(HypnoHarmony_all HypnoHarmony_auv2)
endif()

get_property(_hx_fin GLOBAL PROPERTY HX_FINALIZE_TARGETS)
if(_hx_fin)
  add_dependencies(HypnoHarmony_all ${_hx_fin})
endif()

# --- C tests (CTest): built by default, run with `ctest --output-on-failure` from the build folder ---
option(HYPNOHARMONY_BUILD_TESTS "Build the C unit / fuzz / block tests and register them with CTest" ON)
if(HYPNOHARMONY_BUILD_TESTS)
  enable_testing()
  find_package(Threads REQUIRED)
  # Tests run on this machine, so build them for the host architecture only (the plug-ins stay universal).
  function(hh_add_c_test NAME)
    add_executable(${NAME} "tests/${NAME}.c")
    target_include_directories(${NAME} PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")
    target_link_libraries(${NAME} PRIVATE clap Threads::Threads)
    if(NOT WIN32)
      target_link_libraries(${NAME} PRIVATE m)
    endif()
    if(NOT MSVC)
      # -UNDEBUG: the tests check with assert(), which a Release build would otherwise compile out
      target_compile_options(${NAME} PRIVATE -Wall -Wextra -Werror -UNDEBUG)
    endif()
    if(APPLE)
      set_target_properties(${NAME} PROPERTIES OSX_ARCHITECTURES "${CMAKE_HOST_SYSTEM_PROCESSOR}")
    endif()
    add_test(NAME ${NAME} COMMAND ${NAME} WORKING_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}")
  endfunction()

  hh_add_c_test(test_hh_dsp)
  hh_add_c_test(test_hh_robust)
  hh_add_c_test(test_hh_quality)
  hh_add_c_test(test_hh_blocks)
  hh_add_c_test(test_hh_arranger)
  hh_add_c_test(test_hh_clap)
  hh_add_c_test(test_hh_midi_mono)
  hh_add_c_test(test_hh_clap_fuzz)
endif()

