cmake_minimum_required(VERSION 3.21)
if(APPLE AND NOT CMAKE_OSX_ARCHITECTURES)
  set(CMAKE_OSX_ARCHITECTURES "arm64;x86_64" CACHE STRING "Universal macOS build (Apple Silicon + Intel 12.7.6+)" FORCE)
endif()
project(HypnoBoard VERSION 1.6.0 LANGUAGES C CXX)
if(APPLE)
  enable_language(OBJC)
  enable_language(OBJCXX)
endif()

set(CMAKE_C_STANDARD 11)
set(CMAKE_CXX_STANDARD 17)
if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
  set(CMAKE_BUILD_TYPE Release CACHE STRING "" FORCE)
endif()
if(APPLE AND NOT CMAKE_OSX_DEPLOYMENT_TARGET)
  set(CMAKE_OSX_DEPLOYMENT_TARGET "11.0" CACHE STRING "" FORCE)
endif()

set(CLAP_WRAPPER_DOWNLOAD_DEPENDENCIES TRUE CACHE BOOL "Fetch VST3/AUv2 SDKs" FORCE)
include(FetchContent)

# Reuse the clap / clap-wrapper checkouts already cached by The Hypnotizer build (offline-friendly)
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

set(HB_SRC src/hb_clap.c)
if(APPLE)
  list(APPEND HB_SRC src/hb_gui_macos.mm)
endif()
# Strict warnings on OUR sources only (wrapper/SDK sources keep their own flags)
set_source_files_properties(${HB_SRC} PROPERTIES COMPILE_OPTIONS "-Wall;-Wextra;-Werror")
set(HB_ART "${CMAKE_BINARY_DIR}/HypnoBoard_artefacts")
set(HB_BUNDLE_ID "org.bradfieldenterprises.hypnoboard")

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

function(hb_bundle_ui TARGET_NAME BUNDLE_PATH)
  if(APPLE)
    add_custom_command(TARGET ${TARGET_NAME} POST_BUILD
      COMMAND ${CMAKE_COMMAND} -E make_directory "${BUNDLE_PATH}/Contents/Resources/hypnoboard-root/ui"
      COMMAND ${CMAKE_COMMAND} -E copy_directory "${CMAKE_CURRENT_SOURCE_DIR}/ui" "${BUNDLE_PATH}/Contents/Resources/hypnoboard-root/ui"
    )
  endif()
endfunction()

function(hb_common TARGET_NAME SUFFIX)
  target_compile_definitions(${TARGET_NAME} PRIVATE HB_OBJC_SUFFIX=${SUFFIX})
  target_include_directories(${TARGET_NAME} PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")
  target_link_libraries(${TARGET_NAME} PRIVATE clap)
  if(NOT WIN32)
    target_link_libraries(${TARGET_NAME} PRIVATE m)
  endif()
  if(APPLE)
    target_link_libraries(${TARGET_NAME} PRIVATE "-framework Cocoa" "-framework WebKit")
  endif()
endfunction()

# --- CLAP ---
add_library(HypnoBoard_clap MODULE ${HB_SRC})
hb_common(HypnoBoard_clap CLAP_v1)
if(APPLE)
  set_target_properties(HypnoBoard_clap PROPERTIES BUNDLE TRUE BUNDLE_EXTENSION clap
    OUTPUT_NAME "HypnoBoard" MACOSX_BUNDLE_GUI_IDENTIFIER ${HB_BUNDLE_ID}
    MACOSX_BUNDLE_BUNDLE_NAME "HypnoBoard" MACOSX_BUNDLE_BUNDLE_VERSION "${PROJECT_VERSION}"
    MACOSX_BUNDLE_SHORT_VERSION_STRING "${PROJECT_VERSION}" LIBRARY_OUTPUT_DIRECTORY "${HB_ART}")
  hb_bundle_ui(HypnoBoard_clap "${HB_ART}/HypnoBoard.clap")
  hx_finalize_bundle(HypnoBoard_clap "${HB_ART}/HypnoBoard.clap")
else()
  set_target_properties(HypnoBoard_clap PROPERTIES OUTPUT_NAME "HypnoBoard" SUFFIX ".clap" PREFIX ""
    LIBRARY_OUTPUT_DIRECTORY "${HB_ART}")
endif()

# --- VST3 ---
add_library(HypnoBoard_vst3 MODULE ${HB_SRC})
hb_common(HypnoBoard_vst3 VST3_v1)
target_add_vst3_wrapper(TARGET HypnoBoard_vst3 OUTPUT_NAME "HypnoBoard"
  BUNDLE_IDENTIFIER "${HB_BUNDLE_ID}.vst3" BUNDLE_VERSION "${PROJECT_VERSION}")
set_target_properties(HypnoBoard_vst3 PROPERTIES LIBRARY_OUTPUT_DIRECTORY "${HB_ART}")
hb_bundle_ui(HypnoBoard_vst3 "${HB_ART}/HypnoBoard.vst3")
hx_finalize_bundle(HypnoBoard_vst3 "${HB_ART}/HypnoBoard.vst3")

# --- AUv2 (macOS 'aumf': music effect, stereo in/out, so hosts deliver MIDI CC) ---
if(APPLE)
  add_library(HypnoBoard_auv2 MODULE ${HB_SRC})
  hb_common(HypnoBoard_auv2 AUV2_v1)
  target_add_auv2_wrapper(TARGET HypnoBoard_auv2
    OUTPUT_NAME "HypnoBoard"
    BUNDLE_IDENTIFIER ${HB_BUNDLE_ID}
    BUNDLE_VERSION ${PROJECT_VERSION}
    MANUFACTURER_NAME "HypnoMix"
    MANUFACTURER_CODE "HxMx"
    SUBTYPE_CODE "HxPb"
    INSTRUMENT_TYPE "aumf")
  set_target_properties(HypnoBoard_auv2 PROPERTIES LIBRARY_OUTPUT_DIRECTORY "${HB_ART}")
  hb_bundle_ui(HypnoBoard_auv2 "${HB_ART}/HypnoBoard.component")
  hx_finalize_bundle(HypnoBoard_auv2 "${HB_ART}/HypnoBoard.component")
endif()

add_custom_target(HypnoBoard_all DEPENDS HypnoBoard_clap HypnoBoard_vst3)
if(APPLE)
  add_dependencies(HypnoBoard_all HypnoBoard_auv2)
endif()

get_property(_hx_fin GLOBAL PROPERTY HX_FINALIZE_TARGETS)
if(_hx_fin)
  add_dependencies(HypnoBoard_all ${_hx_fin})
endif()

# Offline render CLI: plain C11, no dependencies beyond libm (same engine as the plug-in).
add_executable(hb_render_cli src/hb_render_cli.c)
target_include_directories(hb_render_cli PRIVATE src)
target_compile_options(hb_render_cli PRIVATE -Wall -Wextra -Werror)
target_compile_definitions(hb_render_cli PRIVATE HB_VERSION_STRING="${PROJECT_VERSION}")
set_target_properties(hb_render_cli PROPERTIES C_STANDARD 11 C_STANDARD_REQUIRED ON
  RUNTIME_OUTPUT_DIRECTORY "${HB_ART}")
if(NOT WIN32)
  target_link_libraries(hb_render_cli PRIVATE m)
endif()

# --- C tests (CTest): built by default, run with `ctest --output-on-failure` from the build folder ---
option(HYPNOBOARD_BUILD_TESTS "Build the C unit / fuzz / block tests and register them with CTest" ON)
if(HYPNOBOARD_BUILD_TESTS)
  enable_testing()
  find_package(Threads REQUIRED)
  # Tests run on this machine, so build them for the host architecture only (the plug-ins stay universal).
  function(hbt_add_c_test NAME)
    add_executable(${NAME} "tests/${NAME}.c")
    target_include_directories(${NAME} PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")
    target_include_directories(${NAME} PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/tests")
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

  hbt_add_c_test(test_hb_dsp)
  hbt_add_c_test(test_hb_blocks)
  hbt_add_c_test(test_hb_latency_perf)
  hbt_add_c_test(test_hb_midi_cc)
  hbt_add_c_test(test_hb_clap_fuzz)
  set_tests_properties(test_hb_dsp PROPERTIES TIMEOUT 900)
  set_tests_properties(test_hb_blocks PROPERTIES TIMEOUT 900)
endif()
