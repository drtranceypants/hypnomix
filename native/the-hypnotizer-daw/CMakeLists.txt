cmake_minimum_required(VERSION 3.21)
if(APPLE AND NOT CMAKE_OSX_ARCHITECTURES)
  set(CMAKE_OSX_ARCHITECTURES "arm64;x86_64" CACHE STRING "Universal macOS build (Apple Silicon + Intel 12.7.6+)" FORCE)
endif()
project(TheHypnotizerDAW VERSION 1.1.0 LANGUAGES C CXX)
if(APPLE)
  enable_language(OBJC)
  enable_language(OBJCXX)
endif()

# DSP core is verified as strict C99 by tests; clap headers (gui.h) need C11 anonymous unions.
set(CMAKE_C_STANDARD 11)
set(CMAKE_CXX_STANDARD 17)
if(APPLE AND NOT CMAKE_OSX_DEPLOYMENT_TARGET)
  set(CMAKE_OSX_DEPLOYMENT_TARGET "11.0" CACHE STRING "" FORCE)
endif()

# MIT CLAP + clap-wrapper (pinned the same in every plug-in here) compile one C99 DSP core
# (src/hx_hypnotizer_core.h) into CLAP, VST3 and AUv2 (aufx / HxHy) audio-effect bundles.
#   cmake -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build --config Release
set(CLAP_WRAPPER_DOWNLOAD_DEPENDENCIES TRUE CACHE BOOL "Fetch VST3/AUv2 SDKs" FORCE)
include(FetchContent)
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

set(HX_SRC src/hx_hypnotizer_clap.c)
if(APPLE)
  list(APPEND HX_SRC src/hx_gui_macos.mm)
endif()
set(HX_ART "${CMAKE_BINARY_DIR}/TheHypnotizer_artefacts")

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

function(hx_configure_macos_gui tgt suffix)
  if(APPLE)
    target_compile_definitions(${tgt} PRIVATE HX_ENABLE_GUI=1 HX_OBJC_SUFFIX=${suffix})
    target_link_libraries(${tgt} PRIVATE "-framework Cocoa" "-framework WebKit")
    add_custom_command(TARGET ${tgt} POST_BUILD
      COMMAND ${CMAKE_COMMAND} -E make_directory "$<TARGET_BUNDLE_CONTENT_DIR:${tgt}>/Resources/ui"
      COMMAND ${CMAKE_COMMAND} -E copy_if_different "${CMAKE_CURRENT_SOURCE_DIR}/ui/index.html"
        "$<TARGET_BUNDLE_CONTENT_DIR:${tgt}>/Resources/ui/index.html")
  endif()
endfunction()

# --- CLAP ---
add_library(TheHypnotizer_clap MODULE ${HX_SRC})
target_include_directories(TheHypnotizer_clap PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")
target_link_libraries(TheHypnotizer_clap PRIVATE clap)
hx_configure_macos_gui(TheHypnotizer_clap Clap)
if(NOT WIN32)
  target_link_libraries(TheHypnotizer_clap PRIVATE m)
endif()
if(APPLE)
  set_target_properties(TheHypnotizer_clap PROPERTIES BUNDLE TRUE BUNDLE_EXTENSION clap
    OUTPUT_NAME "The Hypnotizer" MACOSX_BUNDLE_GUI_IDENTIFIER org.hypnomix.hypnotizer
    MACOSX_BUNDLE_BUNDLE_NAME "The Hypnotizer" MACOSX_BUNDLE_BUNDLE_VERSION "1.1.0"
    MACOSX_BUNDLE_SHORT_VERSION_STRING "1.1.0" LIBRARY_OUTPUT_DIRECTORY "${HX_ART}")
  hx_finalize_bundle(TheHypnotizer_clap "${HX_ART}/The Hypnotizer.clap")
else()
  set_target_properties(TheHypnotizer_clap PROPERTIES OUTPUT_NAME "The Hypnotizer" SUFFIX ".clap" PREFIX ""
    LIBRARY_OUTPUT_DIRECTORY "${HX_ART}")
endif()

# --- VST3 ---
add_library(TheHypnotizer_vst3 MODULE ${HX_SRC})
target_include_directories(TheHypnotizer_vst3 PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")
target_link_libraries(TheHypnotizer_vst3 PRIVATE clap)
hx_configure_macos_gui(TheHypnotizer_vst3 Vst3)
if(NOT WIN32)
  target_link_libraries(TheHypnotizer_vst3 PRIVATE m)
endif()
target_add_vst3_wrapper(TARGET TheHypnotizer_vst3 OUTPUT_NAME "The Hypnotizer"
  BUNDLE_IDENTIFIER "org.hypnomix.hypnotizer.vst3" BUNDLE_VERSION "${PROJECT_VERSION}")
set_target_properties(TheHypnotizer_vst3 PROPERTIES LIBRARY_OUTPUT_DIRECTORY "${HX_ART}")
hx_finalize_bundle(TheHypnotizer_vst3 "${HX_ART}/The Hypnotizer.vst3")

# --- AUv2 (macOS): effect type "aufx", subtype "HxHy" ---
if(APPLE)
  add_library(TheHypnotizer_auv2 MODULE ${HX_SRC})
  target_include_directories(TheHypnotizer_auv2 PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")
  target_link_libraries(TheHypnotizer_auv2 PRIVATE clap m)
  hx_configure_macos_gui(TheHypnotizer_auv2 Au)
  target_add_auv2_wrapper(TARGET TheHypnotizer_auv2
    OUTPUT_NAME "The Hypnotizer"
    BUNDLE_IDENTIFIER "org.hypnomix.hypnotizer"
    BUNDLE_VERSION ${PROJECT_VERSION}
    MANUFACTURER_NAME "HypnoMix"
    MANUFACTURER_CODE "HxMx"
    SUBTYPE_CODE "HxHy"
    INSTRUMENT_TYPE "aufx")
  set_target_properties(TheHypnotizer_auv2 PROPERTIES LIBRARY_OUTPUT_DIRECTORY "${HX_ART}")
  hx_finalize_bundle(TheHypnotizer_auv2 "${HX_ART}/The Hypnotizer.component")
endif()

add_custom_target(TheHypnotizer_all DEPENDS TheHypnotizer_clap TheHypnotizer_vst3)
if(APPLE)
  add_dependencies(TheHypnotizer_all TheHypnotizer_auv2)
endif()

get_property(_hx_fin GLOBAL PROPERTY HX_FINALIZE_TARGETS)
if(_hx_fin)
  add_dependencies(TheHypnotizer_all ${_hx_fin})
endif()

# --- C tests (CTest): built by default, run with `ctest --output-on-failure` from the build folder ---
option(HYPNOTIZER_BUILD_TESTS "Build the C unit / fuzz / block tests and register them with CTest" ON)
if(HYPNOTIZER_BUILD_TESTS)
  enable_testing()
  find_package(Threads REQUIRED)
  # Tests run on this machine, so build them for the host architecture only (the plug-ins stay universal).
  function(hx_add_c_test NAME)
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

  hx_add_c_test(test_hypnotizer_dsp)
  hx_add_c_test(test_hypnotizer_robust)
  hx_add_c_test(test_hypnotizer_blocks)
  hx_add_c_test(test_hypnotizer_clap)
  hx_add_c_test(test_hypnotizer_clap_fuzz)
endif()

