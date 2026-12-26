cmake_minimum_required(VERSION 3.21)
if(APPLE AND NOT CMAKE_OSX_ARCHITECTURES)
  set(CMAKE_OSX_ARCHITECTURES "arm64;x86_64" CACHE STRING "Universal macOS build (Apple Silicon + Intel 12.7.6+)" FORCE)
endif()
project(HypnoBass VERSION 2.1.0 LANGUAGES C CXX)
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

set(HB_SRC src/hb_clap.c)
if(APPLE)
  list(APPEND HB_SRC src/hb_gui_macos.mm)
endif()
set(HB_ART "${CMAKE_BINARY_DIR}/HypnoBass_artefacts")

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

function(hb_bundle_ui_resources TARGET_NAME BUNDLE_PATH)
  if(APPLE)
    add_custom_command(TARGET ${TARGET_NAME} POST_BUILD
      COMMAND ${CMAKE_COMMAND} -E make_directory "${BUNDLE_PATH}/Contents/Resources/hypnobass-root/ui"
      COMMAND ${CMAKE_COMMAND} -E make_directory "${BUNDLE_PATH}/Contents/Resources/hypnobass-root/presets"
      COMMAND ${CMAKE_COMMAND} -E make_directory "${BUNDLE_PATH}/Contents/Resources/hypnobass-root/assets/midi"
      COMMAND ${CMAKE_COMMAND} -E copy_directory "${CMAKE_CURRENT_SOURCE_DIR}/ui" "${BUNDLE_PATH}/Contents/Resources/hypnobass-root/ui"
      COMMAND ${CMAKE_COMMAND} -E copy_directory "${CMAKE_CURRENT_SOURCE_DIR}/presets" "${BUNDLE_PATH}/Contents/Resources/hypnobass-root/presets"
      COMMAND ${CMAKE_COMMAND} -E copy_directory "${CMAKE_CURRENT_SOURCE_DIR}/assets/midi" "${BUNDLE_PATH}/Contents/Resources/hypnobass-root/assets/midi"
    )
  endif()
endfunction()

# --- CLAP ---
add_library(HypnoBass_clap MODULE ${HB_SRC})
target_compile_definitions(HypnoBass_clap PRIVATE HB_OBJC_SUFFIX=CLAP_v2)
target_include_directories(HypnoBass_clap PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")
target_link_libraries(HypnoBass_clap PRIVATE clap)
if(NOT WIN32)
  target_link_libraries(HypnoBass_clap PRIVATE m)
endif()
if(APPLE)
  target_link_libraries(HypnoBass_clap PRIVATE "-framework Cocoa" "-framework WebKit")
  set_target_properties(HypnoBass_clap PROPERTIES BUNDLE TRUE BUNDLE_EXTENSION clap
    OUTPUT_NAME "HypnoBass" MACOSX_BUNDLE_GUI_IDENTIFIER org.hypnomix.hypnobass
    MACOSX_BUNDLE_BUNDLE_NAME "HypnoBass" MACOSX_BUNDLE_BUNDLE_VERSION "2.1.0"
    MACOSX_BUNDLE_SHORT_VERSION_STRING "2.1.0" LIBRARY_OUTPUT_DIRECTORY "${HB_ART}")
  hb_bundle_ui_resources(HypnoBass_clap "${HB_ART}/HypnoBass.clap")
  hx_finalize_bundle(HypnoBass_clap "${HB_ART}/HypnoBass.clap")
else()
  set_target_properties(HypnoBass_clap PROPERTIES OUTPUT_NAME "HypnoBass" SUFFIX ".clap" PREFIX ""
    LIBRARY_OUTPUT_DIRECTORY "${HB_ART}")
endif()

# --- VST3 ---
add_library(HypnoBass_vst3 MODULE ${HB_SRC})
target_compile_definitions(HypnoBass_vst3 PRIVATE HB_OBJC_SUFFIX=VST3_v2)
target_include_directories(HypnoBass_vst3 PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")
target_link_libraries(HypnoBass_vst3 PRIVATE clap)
if(APPLE)
  target_link_libraries(HypnoBass_vst3 PRIVATE "-framework Cocoa" "-framework WebKit")
endif()
if(NOT WIN32)
  target_link_libraries(HypnoBass_vst3 PRIVATE m)
endif()
target_add_vst3_wrapper(TARGET HypnoBass_vst3 OUTPUT_NAME "HypnoBass"
  BUNDLE_IDENTIFIER "org.hypnomix.hypnobass.vst3" BUNDLE_VERSION "${PROJECT_VERSION}")
set_target_properties(HypnoBass_vst3 PROPERTIES LIBRARY_OUTPUT_DIRECTORY "${HB_ART}")
hb_bundle_ui_resources(HypnoBass_vst3 "${HB_ART}/HypnoBass.vst3")
hx_finalize_bundle(HypnoBass_vst3 "${HB_ART}/HypnoBass.vst3")

# --- AUv2 (macOS): instrument type "aumu", subtype "HxBs" ---
if(APPLE)
  add_library(HypnoBass_auv2 MODULE ${HB_SRC})
  target_compile_definitions(HypnoBass_auv2 PRIVATE HB_OBJC_SUFFIX=AUV2_v2)
  target_include_directories(HypnoBass_auv2 PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")
  target_link_libraries(HypnoBass_auv2 PRIVATE clap m "-framework Cocoa" "-framework WebKit")
  target_add_auv2_wrapper(TARGET HypnoBass_auv2
    OUTPUT_NAME "HypnoBass"
    BUNDLE_IDENTIFIER "org.hypnomix.hypnobass"
    BUNDLE_VERSION ${PROJECT_VERSION}
    MANUFACTURER_NAME "HypnoMix"
    MANUFACTURER_CODE "HxMx"
    SUBTYPE_CODE "HxBs"
    INSTRUMENT_TYPE "aumu")
  set_target_properties(HypnoBass_auv2 PROPERTIES LIBRARY_OUTPUT_DIRECTORY "${HB_ART}")
  hb_bundle_ui_resources(HypnoBass_auv2 "${HB_ART}/HypnoBass.component")
  hx_finalize_bundle(HypnoBass_auv2 "${HB_ART}/HypnoBass.component")
endif()

add_custom_target(HypnoBass_all DEPENDS HypnoBass_clap HypnoBass_vst3)
if(APPLE)
  add_dependencies(HypnoBass_all HypnoBass_auv2)
endif()

get_property(_hx_fin GLOBAL PROPERTY HX_FINALIZE_TARGETS)
if(_hx_fin)
  add_dependencies(HypnoBass_all ${_hx_fin})
endif()

# --- C tests (CTest): built by default, run with `ctest --output-on-failure` from the build folder ---
option(HYPNOBASS_BUILD_TESTS "Build the HypnoBass C tests and register them with CTest" ON)
if(HYPNOBASS_BUILD_TESTS)
  enable_testing()
  find_package(Threads REQUIRED)
  # Tests run on this machine, so build them for the host architecture only (the plug-in stays universal).
  function(hb_add_c_test NAME)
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
    add_test(NAME ${NAME} COMMAND ${NAME})
  endfunction()

  hb_add_c_test(test_hypnobass_dsp)
  hb_add_c_test(test_hypnobass_robust)
  hb_add_c_test(test_hypnobass_quality)   # locked audio-quality limits
  hb_add_c_test(test_hypnobass_clap)
  hb_add_c_test(test_hypnobass_audit)
  set_tests_properties(test_hypnobass_quality PROPERTIES TIMEOUT 600)
endif()
