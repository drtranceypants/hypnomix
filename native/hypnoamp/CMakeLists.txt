# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Dr. Trance and hypnomix contributors
cmake_minimum_required(VERSION 3.16)

# macOS: run on 12.0 (Monterey) and later, like HypnoMix itself, not only on the system of this Mac.
# This must come before project(). -DCMAKE_OSX_DEPLOYMENT_TARGET=..., the MACOSX_DEPLOYMENT_TARGET
# environment variable and a parent project all win over it; Windows and Linux ignore it.
# Universal library: -DCMAKE_OSX_ARCHITECTURES="arm64;x86_64"
if(CMAKE_SOURCE_DIR STREQUAL CMAKE_CURRENT_SOURCE_DIR
    AND (NOT CMAKE_SYSTEM_NAME OR CMAKE_SYSTEM_NAME STREQUAL "Darwin")
    AND NOT CMAKE_OSX_DEPLOYMENT_TARGET AND NOT DEFINED ENV{MACOSX_DEPLOYMENT_TARGET})
  set(CMAKE_OSX_DEPLOYMENT_TARGET "12.0" CACHE STRING "Oldest macOS the library runs on" FORCE)
endif()
project(HypnoAmp VERSION 1.1.0 LANGUAGES C)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS OFF)

# The filters and the convolver rely on compiler vectorisation: never default to an -O0 build
get_property(HYPNOAMP_MULTI_CONFIG GLOBAL PROPERTY GENERATOR_IS_MULTI_CONFIG)
if(NOT HYPNOAMP_MULTI_CONFIG AND NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
endif()

if(MSVC)
  set(HYPNOAMP_WARNINGS /W4 /WX)
else()
  set(HYPNOAMP_WARNINGS -Wall -Wextra -Werror)
endif()

function(hypnoamp_setup target)
  target_include_directories(${target} PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}/src")
  target_compile_options(${target} PRIVATE ${HYPNOAMP_WARNINGS})
  if(NOT MSVC)
    target_compile_options(${target} PRIVATE $<$<CONFIG:Release>:-O3>)
  endif()
endfunction()

# Static DSP core library (cross-platform: macOS, Windows, Linux)
add_library(hypnoamp_core STATIC
  src/hx_hypnoamp_core.c
  src/hx_hypnoamp_core.h
)
set_target_properties(hypnoamp_core PROPERTIES POSITION_INDEPENDENT_CODE ON)
hypnoamp_setup(hypnoamp_core)
if(NOT MSVC)
  target_link_libraries(hypnoamp_core PUBLIC m)
endif()

# Shared library for the Python ctypes preview / DAW bridge
option(HYPNOAMP_BUILD_SHARED "Build libhypnoamp shared library for DAW bridge" ON)
if(HYPNOAMP_BUILD_SHARED)
  add_library(hypnoamp SHARED src/hx_hypnoamp_core.c)
  # HX_AMP_API marks the public functions. On Windows CMake also exports every symbol, so a function
  # that misses the macro still reaches the DLL; elsewhere anything without the macro stays hidden.
  set_target_properties(hypnoamp PROPERTIES
    WINDOWS_EXPORT_ALL_SYMBOLS ON
    C_VISIBILITY_PRESET hidden
  )
  if(WIN32)
    set_target_properties(hypnoamp PROPERTIES PREFIX "") # hypnoamp.dll with MinGW too
  endif()
  target_compile_definitions(hypnoamp PRIVATE HX_AMP_BUILD_SHARED INTERFACE HX_AMP_USE_SHARED)
  hypnoamp_setup(hypnoamp)
  if(NOT MSVC)
    target_link_libraries(hypnoamp PRIVATE m)
  endif()
endif()

# C11 Unit Tests (HX_CHECK stays active in every configuration, including Release)
option(HYPNOAMP_BUILD_TESTS "Build HypnoAmp DSP unit tests" ON)
option(HYPNOAMP_ENFORCE_CPU "Fail the tests when the convolver needs 3% of a core or more" OFF)
if(HYPNOAMP_BUILD_TESTS)
  enable_testing()
  add_executable(test_hypnoamp_dsp tests/test_hypnoamp_dsp.c)
  hypnoamp_setup(test_hypnoamp_dsp)
  target_link_libraries(test_hypnoamp_dsp PRIVATE hypnoamp_core)
  if(HYPNOAMP_ENFORCE_CPU)
    target_compile_definitions(test_hypnoamp_dsp PRIVATE HX_TEST_ENFORCE_CPU)
  endif()
  if(MSVC)
    # The tests use a few standard C functions that MSVC marks as deprecated
    target_compile_definitions(test_hypnoamp_dsp PRIVATE _CRT_SECURE_NO_WARNINGS)
  else()
    # Adds the two-thread live-edit stress test
    set(THREADS_PREFER_PTHREAD_FLAG ON)
    find_package(Threads)
    if(CMAKE_USE_PTHREADS_INIT)
      target_link_libraries(test_hypnoamp_dsp PRIVATE Threads::Threads)
      target_compile_definitions(test_hypnoamp_dsp PRIVATE HX_TEST_PTHREADS)
    endif()
  endif()
  add_test(NAME hypnoamp_dsp COMMAND test_hypnoamp_dsp)

  if(HYPNOAMP_BUILD_SHARED)
    # Loads the finished shared library the way the Python bridge does and looks up every public
    # function by name. The list comes from the header, so a new function is covered by itself.
    set(HYPNOAMP_HEADER "${CMAKE_CURRENT_SOURCE_DIR}/src/hx_hypnoamp_core.h")
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${HYPNOAMP_HEADER}")
    file(STRINGS "${HYPNOAMP_HEADER}" HYPNOAMP_PROTOTYPES REGEX "^[A-Za-z].*hx_[a-z0-9_]+\\(")
    set(HYPNOAMP_PUBLIC_API "")
    foreach(line IN LISTS HYPNOAMP_PROTOTYPES)
      if(NOT line MATCHES "^HX_AMP_API ")
        message(FATAL_ERROR "Public function without HX_AMP_API: ${line}")
      endif()
      string(REGEX REPLACE "^.*[ *](hx_[a-z0-9_]+)\\(.*$" "\\1" name "${line}")
      string(APPEND HYPNOAMP_PUBLIC_API "HX_SYMBOL(${name})\n")
    endforeach()
    file(GENERATE OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/generated/hx_public_api.inc"
         CONTENT "${HYPNOAMP_PUBLIC_API}")
    add_executable(test_hypnoamp_exports tests/test_hypnoamp_exports.c)
    hypnoamp_setup(test_hypnoamp_exports)
    target_include_directories(test_hypnoamp_exports PRIVATE "${CMAKE_CURRENT_BINARY_DIR}/generated")
    target_link_libraries(test_hypnoamp_exports PRIVATE ${CMAKE_DL_LIBS})
    if(NOT MSVC)
      target_link_libraries(test_hypnoamp_exports PRIVATE m)
    endif()
    add_dependencies(test_hypnoamp_exports hypnoamp)
    add_test(NAME hypnoamp_exports COMMAND test_hypnoamp_exports "$<TARGET_FILE:hypnoamp>")
  endif()
endif()
