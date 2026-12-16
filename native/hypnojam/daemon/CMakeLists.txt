cmake_minimum_required(VERSION 3.27)
set(CMAKE_OSX_DEPLOYMENT_TARGET "14.0" CACHE STRING "Minimum OS X deployment version" FORCE)

project(HypnoMixMRT3Daemon VERSION 1.0.0 LANGUAGES C CXX OBJCXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_OBJCXX_STANDARD 20)
set(ABSL_INTERNAL_AT_LEAST_CXX20 ON CACHE BOOL "Force Abseil C++20 support")
set(ABSL_PROPAGATE_CXX_STD ON)

get_filename_component(MAGENTART_ROOT "${CMAKE_CURRENT_SOURCE_DIR}/../../../vendor/magenta-realtime" ABSOLUTE)
get_filename_component(HYPNOJAM_SRC "${CMAKE_CURRENT_SOURCE_DIR}/../src" ABSOLUTE)

# 1. Use prebuilt MLX 0.32.1 from the venv wheel (exact version matching .mlxfn exports,
#    includes precompiled libmlx.dylib + mlx.metallib so no full Xcode `metal` compiler is required).
set(MLX_WHEEL_DIR "${MAGENTART_ROOT}/.venv-cmake/lib/python3.12/site-packages/mlx")
find_package(MLX REQUIRED HINTS
  "${MLX_WHEEL_DIR}/share/cmake/MLX"
  /opt/homebrew/opt/mlx/share/cmake/MLX
  NO_DEFAULT_PATH
)

include(FetchContent)

# 2. Abseil
FetchContent_Declare(
  absl
  GIT_REPOSITORY https://github.com/abseil/abseil-cpp.git
  GIT_TAG        d38452e1ee03523a208362186fd42248ff2609f6
  OVERRIDE_FIND_PACKAGE
)
FetchContent_MakeAvailable(absl)

# 3. SentencePiece (linked against Abseil)
set(SPM_ABSL_PROVIDER "package" CACHE STRING "Provider of absl library" FORCE)
set(SPM_ENABLE_SHARED OFF CACHE BOOL "" FORCE)
FetchContent_Declare(
  sentencepiece
  GIT_REPOSITORY https://github.com/google/sentencepiece.git
  GIT_TAG        v0.2.0
  GIT_SHALLOW    ON
)
FetchContent_GetProperties(sentencepiece)
if(NOT sentencepiece_POPULATED)
  FetchContent_Populate(sentencepiece)
  if(NOT EXISTS "${sentencepiece_SOURCE_DIR}/third_party/absl.org")
    file(RENAME "${sentencepiece_SOURCE_DIR}/third_party/absl" "${sentencepiece_SOURCE_DIR}/third_party/absl.org")
    execute_process(COMMAND ${CMAKE_COMMAND} -E create_symlink "${absl_SOURCE_DIR}/absl" "${sentencepiece_SOURCE_DIR}/third_party/absl")
  endif()
  add_subdirectory("${sentencepiece_SOURCE_DIR}" "${sentencepiece_BINARY_DIR}")
endif()

# 4. TensorFlow Lite (with XNNPACK for fast MusicCoCa CPU encoding)
FetchContent_Declare(
  tensorflow-lite
  GIT_REPOSITORY https://github.com/tensorflow/tensorflow.git
  GIT_TAG        v2.21.0
  SOURCE_SUBDIR  tensorflow/lite
  GIT_SHALLOW    ON
)
set(TFLITE_ENABLE_XNNPACK ON CACHE BOOL "Enable XNNPACK delegate" FORCE)
set(TFLITE_ENABLE_GPU OFF CACHE BOOL "Disable GPU delegate" FORCE)
set(TFLITE_BUILD_TESTS OFF CACHE BOOL "Disable tests" FORCE)
set(FETCHCONTENT_SOURCE_DIR_TENSORFLOW "${CMAKE_BINARY_DIR}/_deps/tensorflow-lite-src" CACHE PATH "" FORCE)
FetchContent_MakeAvailable(tensorflow-lite)

# 5. magentart::core static library
add_subdirectory("${MAGENTART_ROOT}/core" "${CMAKE_BINARY_DIR}/magentart_core")

set(A2A_DIR "${MAGENTART_ROOT}/examples/hello_a2a")
set(COMMON_CPP_DIR "${MAGENTART_ROOT}/examples/common/cpp")

add_executable(hypnomix-mrt3d
  hypnomix_mrt3d.mm
  "${A2A_DIR}/HelloA2aProcessor.mm"
  "${A2A_DIR}/HelloA2aLiveStyle.cc"
  "${A2A_DIR}/calibration/sweep_generator.cc"
  "${A2A_DIR}/calibration/matched_filter.cc"
  "${A2A_DIR}/calibration/calibration_engine.cc"
  "${COMMON_CPP_DIR}/magenta_paths.cpp"
)

# HelloA2aProcessor.mm uses manual retain/release
set_source_files_properties("${A2A_DIR}/HelloA2aProcessor.mm" PROPERTIES COMPILE_OPTIONS "-fno-objc-arc")
set_source_files_properties(hypnomix_mrt3d.mm PROPERTIES COMPILE_OPTIONS "-fno-objc-arc")

target_include_directories(hypnomix-mrt3d PRIVATE
  "${HYPNOJAM_SRC}"
  "${A2A_DIR}"
  "${A2A_DIR}/calibration"
  "${COMMON_CPP_DIR}"
)

target_link_libraries(hypnomix-mrt3d PRIVATE
  magentart::core
  "-framework Accelerate"
  "-framework Foundation"
  "-framework AudioToolbox"
)

# Ensure rpath finds MLX 0.32.1 libmlx.dylib + mlx.metallib
set_target_properties(hypnomix-mrt3d PROPERTIES
  BUILD_RPATH "${MLX_WHEEL_DIR}/lib;/opt/homebrew/opt/mlx/lib"
  INSTALL_RPATH "${MLX_WHEEL_DIR}/lib;/opt/homebrew/opt/mlx/lib"
)
