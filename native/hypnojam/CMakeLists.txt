cmake_minimum_required(VERSION 3.21)
if(APPLE AND NOT CMAKE_OSX_ARCHITECTURES)
  set(CMAKE_OSX_ARCHITECTURES "arm64;x86_64" CACHE STRING "Universal macOS build (Apple Silicon + Intel 12.7.6+)" FORCE)
endif()
project(HypnoJam VERSION 1.0.0 LANGUAGES C CXX)
if(APPLE)
  enable_language(OBJC)
  enable_language(OBJCXX)
endif()

set(CMAKE_C_STANDARD 11)
set(CMAKE_CXX_STANDARD 17)
if(APPLE AND NOT CMAKE_OSX_DEPLOYMENT_TARGET)
  set(CMAKE_OSX_DEPLOYMENT_TARGET "11.0" CACHE STRING "" FORCE)
endif()

# Reuse existing clap / clap-wrapper FetchContent caches from the-hypnotizer-daw if present,
# otherwise fetch clean from GitHub.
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

set(HX_SRC src/hx_hypnojam_clap.c)
if(APPLE)
  list(APPEND HX_SRC src/hj_gui_macos.mm)
endif()
set(HX_ART "${CMAKE_BINARY_DIR}/HypnoJam_artefacts")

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

function(hj_configure_macos_gui tgt suffix)
  if(APPLE)
    target_compile_definitions(${tgt} PRIVATE HJ_ENABLE_GUI=1 HJ_OBJC_SUFFIX=${suffix})
    target_link_libraries(${tgt} PRIVATE "-framework Cocoa" "-framework WebKit")
    add_custom_command(TARGET ${tgt} POST_BUILD
      COMMAND ${CMAKE_COMMAND} -E make_directory "$<TARGET_BUNDLE_CONTENT_DIR:${tgt}>/Resources/ui"
      COMMAND ${CMAKE_COMMAND} -E copy_if_different "${CMAKE_CURRENT_SOURCE_DIR}/ui/index.html"
        "$<TARGET_BUNDLE_CONTENT_DIR:${tgt}>/Resources/ui/index.html")
  endif()
endfunction()

# --- CLAP ---
add_library(HypnoJam_clap MODULE ${HX_SRC})
target_include_directories(HypnoJam_clap PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")
target_link_libraries(HypnoJam_clap PRIVATE clap)
if(NOT WIN32)
  target_link_libraries(HypnoJam_clap PRIVATE m)
endif()
hj_configure_macos_gui(HypnoJam_clap Clap)
if(APPLE)
  set_target_properties(HypnoJam_clap PROPERTIES
    BUNDLE TRUE
    BUNDLE_EXTENSION clap
    OUTPUT_NAME "HypnoJam"
    MACOSX_BUNDLE_GUI_IDENTIFIER org.hypnomix.hypnojam
    MACOSX_BUNDLE_BUNDLE_NAME "HypnoJam"
    MACOSX_BUNDLE_BUNDLE_VERSION "1.0.0"
    MACOSX_BUNDLE_SHORT_VERSION_STRING "1.0.0"
    LIBRARY_OUTPUT_DIRECTORY "${HX_ART}")
  hx_finalize_bundle(HypnoJam_clap "${HX_ART}/HypnoJam.clap")
else()
  set_target_properties(HypnoJam_clap PROPERTIES
    OUTPUT_NAME "HypnoJam"
    SUFFIX ".clap"
    PREFIX ""
    LIBRARY_OUTPUT_DIRECTORY "${HX_ART}")
endif()

# --- VST3 ---
add_library(HypnoJam_vst3 MODULE ${HX_SRC})
target_include_directories(HypnoJam_vst3 PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")
target_link_libraries(HypnoJam_vst3 PRIVATE clap)
if(NOT WIN32)
  target_link_libraries(HypnoJam_vst3 PRIVATE m)
endif()
hj_configure_macos_gui(HypnoJam_vst3 Vst3)
target_add_vst3_wrapper(TARGET HypnoJam_vst3 OUTPUT_NAME "HypnoJam"
  BUNDLE_IDENTIFIER "org.hypnomix.hypnojam.vst3" BUNDLE_VERSION "${PROJECT_VERSION}")
set_target_properties(HypnoJam_vst3 PROPERTIES LIBRARY_OUTPUT_DIRECTORY "${HX_ART}")
hx_finalize_bundle(HypnoJam_vst3 "${HX_ART}/HypnoJam.vst3")

# --- AUv2 (macOS): effect type "aufx", subtype "HxJm" ---
if(APPLE)
  add_library(HypnoJam_auv2 MODULE ${HX_SRC})
  target_include_directories(HypnoJam_auv2 PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")
  target_link_libraries(HypnoJam_auv2 PRIVATE clap m)
  hj_configure_macos_gui(HypnoJam_auv2 Au)
  target_add_auv2_wrapper(TARGET HypnoJam_auv2
    OUTPUT_NAME "HypnoJam"
    BUNDLE_IDENTIFIER "org.hypnomix.hypnojam"
    BUNDLE_VERSION ${PROJECT_VERSION}
    MANUFACTURER_NAME "HypnoMix"
    MANUFACTURER_CODE "HxMx"
    SUBTYPE_CODE "HxJm"
    INSTRUMENT_TYPE "aufx")
  set_target_properties(HypnoJam_auv2 PROPERTIES LIBRARY_OUTPUT_DIRECTORY "${HX_ART}")
  hx_finalize_bundle(HypnoJam_auv2 "${HX_ART}/HypnoJam.component")
endif()

add_custom_target(HypnoJam_all DEPENDS HypnoJam_clap HypnoJam_vst3)
if(APPLE)
  add_dependencies(HypnoJam_all HypnoJam_auv2)
endif()

get_property(_hx_fin GLOBAL PROPERTY HX_FINALIZE_TARGETS)
if(_hx_fin)
  add_dependencies(HypnoJam_all ${_hx_fin})
endif()

# --- C tests (CTest): built by default, run with `ctest --output-on-failure` from the build folder ---
option(HYPNOJAM_BUILD_TESTS "Build the C unit / fuzz / block tests and register them with CTest" ON)
if(HYPNOJAM_BUILD_TESTS)
  enable_testing()
  find_package(Threads REQUIRED)
  # Tests run on this machine, so build them for the host architecture only (the plug-ins stay universal).
  function(hj_add_c_test NAME)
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

  hj_add_c_test(test_hypnojam_rt)
  hj_add_c_test(test_hypnojam_shm)
  hj_add_c_test(test_hypnojam_subnormals)
  hj_add_c_test(test_hypnojam_clap_fuzz)
endif()
