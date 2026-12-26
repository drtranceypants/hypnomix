cmake_minimum_required(VERSION 3.21)
if(APPLE AND NOT CMAKE_OSX_ARCHITECTURES)
  set(CMAKE_OSX_ARCHITECTURES "arm64;x86_64" CACHE STRING "Universal macOS build (Apple Silicon + Intel 12.7.6+)" FORCE)
endif()
project(HypnoShimmer VERSION 1.1.0 LANGUAGES C CXX)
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
if(NOT DEFINED FETCHCONTENT_SOURCE_DIR_CLAP AND EXISTS "${HX_DEPS}/clap-src")
  set(FETCHCONTENT_SOURCE_DIR_CLAP "${HX_DEPS}/clap-src" CACHE PATH "" FORCE)
endif()
if(DEFINED FETCHCONTENT_SOURCE_DIR_CLAP_WRAPPER AND NOT DEFINED FETCHCONTENT_SOURCE_DIR_CLAP-WRAPPER)
  set(FETCHCONTENT_SOURCE_DIR_CLAP-WRAPPER "${FETCHCONTENT_SOURCE_DIR_CLAP_WRAPPER}" CACHE PATH "" FORCE)
elseif(NOT DEFINED FETCHCONTENT_SOURCE_DIR_CLAP-WRAPPER AND EXISTS "${HX_DEPS}/clap-wrapper-src")
  set(FETCHCONTENT_SOURCE_DIR_CLAP-WRAPPER "${HX_DEPS}/clap-wrapper-src" CACHE PATH "" FORCE)
endif()

FetchContent_Declare(clap GIT_REPOSITORY https://github.com/free-audio/clap.git GIT_TAG 1.2.11)
FetchContent_Declare(clap-wrapper GIT_REPOSITORY https://github.com/free-audio/clap-wrapper.git GIT_TAG v0.11.0)
include("${CMAKE_CURRENT_SOURCE_DIR}/../tools/hypnomix_vst3_sdk.cmake")
FetchContent_MakeAvailable(clap clap-wrapper)
include("${CMAKE_CURRENT_SOURCE_DIR}/../tools/patch_clap_wrapper_au_defaults.cmake")
hx_patch_clap_wrapper_au_defaults()
include("${CMAKE_CURRENT_SOURCE_DIR}/../the-hypnotizer-daw/cmake/patch_clap_wrapper_clump_race.cmake")
hx_patch_clap_wrapper_clump_race()

set(HX_SRC src/hx_shimmer_clap.c)
set(HX_ART "${CMAKE_BINARY_DIR}/HypnoShimmer_artefacts")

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

# --- CLAP ---
add_library(HypnoShimmer_clap MODULE ${HX_SRC})
target_include_directories(HypnoShimmer_clap PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")
target_link_libraries(HypnoShimmer_clap PRIVATE clap)
if(NOT WIN32)
  target_link_libraries(HypnoShimmer_clap PRIVATE m)
endif()
if(APPLE)
  set_target_properties(HypnoShimmer_clap PROPERTIES BUNDLE TRUE BUNDLE_EXTENSION clap
    OUTPUT_NAME "HypnoShimmer" MACOSX_BUNDLE_GUI_IDENTIFIER org.hypnomix.hypnoshimmer
    MACOSX_BUNDLE_BUNDLE_NAME "HypnoShimmer" MACOSX_BUNDLE_BUNDLE_VERSION "1.1.0"
    MACOSX_BUNDLE_SHORT_VERSION_STRING "1.1.0" LIBRARY_OUTPUT_DIRECTORY "${HX_ART}")
  hx_finalize_bundle(HypnoShimmer_clap "${HX_ART}/HypnoShimmer.clap")
else()
  set_target_properties(HypnoShimmer_clap PROPERTIES OUTPUT_NAME "HypnoShimmer" SUFFIX ".clap" PREFIX ""
    LIBRARY_OUTPUT_DIRECTORY "${HX_ART}")
endif()

# --- VST3 ---
add_library(HypnoShimmer_vst3 MODULE ${HX_SRC})
target_include_directories(HypnoShimmer_vst3 PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")
target_link_libraries(HypnoShimmer_vst3 PRIVATE clap)
if(NOT WIN32)
  target_link_libraries(HypnoShimmer_vst3 PRIVATE m)
endif()
target_add_vst3_wrapper(TARGET HypnoShimmer_vst3 OUTPUT_NAME "HypnoShimmer"
  BUNDLE_IDENTIFIER "org.hypnomix.hypnoshimmer.vst3" BUNDLE_VERSION "${PROJECT_VERSION}")
set_target_properties(HypnoShimmer_vst3 PROPERTIES LIBRARY_OUTPUT_DIRECTORY "${HX_ART}")
hx_finalize_bundle(HypnoShimmer_vst3 "${HX_ART}/HypnoShimmer.vst3")

# --- AUv2 (macOS): effect type "aufx", subtype "HxSh" ---
if(APPLE)
  add_library(HypnoShimmer_auv2 MODULE ${HX_SRC})
  target_include_directories(HypnoShimmer_auv2 PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")
  target_link_libraries(HypnoShimmer_auv2 PRIVATE clap m)
  target_add_auv2_wrapper(TARGET HypnoShimmer_auv2
    OUTPUT_NAME "HypnoShimmer"
    BUNDLE_IDENTIFIER "org.hypnomix.hypnoshimmer"
    BUNDLE_VERSION ${PROJECT_VERSION}
    MANUFACTURER_NAME "HypnoMix"
    MANUFACTURER_CODE "HxMx"
    SUBTYPE_CODE "HxSh"
    INSTRUMENT_TYPE "aufx")
  set_target_properties(HypnoShimmer_auv2 PROPERTIES LIBRARY_OUTPUT_DIRECTORY "${HX_ART}")
  hx_finalize_bundle(HypnoShimmer_auv2 "${HX_ART}/HypnoShimmer.component")
endif()

add_custom_target(HypnoShimmer_all DEPENDS HypnoShimmer_clap HypnoShimmer_vst3)
if(APPLE)
  add_dependencies(HypnoShimmer_all HypnoShimmer_auv2)
endif()
get_property(_hx_fin GLOBAL PROPERTY HX_FINALIZE_TARGETS)
if(_hx_fin)
  add_dependencies(HypnoShimmer_all ${_hx_fin})
endif()

option(HYPNOSHIMMER_BUILD_TESTS "Build the HypnoShimmer C tests and register them with CTest" ON)
if(HYPNOSHIMMER_BUILD_TESTS)
  enable_testing()
  find_package(Threads REQUIRED)
  add_executable(test_hypnoshimmer_clap tests/test_hypnoshimmer_clap.c)
  target_include_directories(test_hypnoshimmer_clap PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")
  target_link_libraries(test_hypnoshimmer_clap PRIVATE clap Threads::Threads)
  if(NOT WIN32)
    target_link_libraries(test_hypnoshimmer_clap PRIVATE m)
  endif()
  if(NOT MSVC)
    target_compile_options(test_hypnoshimmer_clap PRIVATE -Wall -Wextra -Werror -UNDEBUG)
  endif()
  if(APPLE)
    set_target_properties(test_hypnoshimmer_clap PROPERTIES OSX_ARCHITECTURES "${CMAKE_HOST_SYSTEM_PROCESSOR}")
  endif()
  add_test(NAME test_hypnoshimmer_clap COMMAND test_hypnoshimmer_clap)
endif()
