cmake_minimum_required(VERSION 3.21)
if(APPLE AND NOT CMAKE_OSX_ARCHITECTURES)
  set(CMAKE_OSX_ARCHITECTURES "arm64;x86_64" CACHE STRING "Universal macOS build (Apple Silicon + Intel 12.7.6+)" FORCE)
endif()
project(HypnoRackSuite VERSION 1.1.0 LANGUAGES C CXX)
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
# AUv2 state-restore crashes (clump-map race + borrowed cfNameString freed by a rescan): see the file below
include("${CMAKE_CURRENT_SOURCE_DIR}/../the-hypnotizer-daw/cmake/patch_clap_wrapper_clump_race.cmake")
hx_patch_clap_wrapper_clump_race()

set(HR_SRC src/hr_clap_plugin.c)
if(APPLE)
  list(APPEND HR_SRC src/hr_gui_macos.mm)
endif()
set(HR_ART "${CMAKE_BINARY_DIR}/HypnoRack_artefacts")

# --- Bundle finalize (macOS), runs on EVERY build (same as HypnoBass) ---
# Re-running CMake rewrites <bundle>/Contents/Info.plist as a plain 'APPL' plist and clap-wrapper only copies its
# AudioComponents plist into the .component as a pre-link step, so a reconfigure with nothing to relink left the AU
# without AudioComponents. The linker's ad-hoc signature also covers only the binary, never the bundle. This
# always-run step restores the generated AU plist (if any) and ad-hoc signs the bundle whenever it is not validly
# signed; it runs after the bundle's own POST_BUILD resource copies, so nothing touches the bundle after signing.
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

function(hr_bundle_ui TARGET_NAME BUNDLE_PATH)
  if(APPLE)
    add_custom_command(TARGET ${TARGET_NAME} POST_BUILD
      COMMAND ${CMAKE_COMMAND} -E make_directory "${BUNDLE_PATH}/Contents/Resources/hypnorack-root/ui"
      COMMAND ${CMAKE_COMMAND} -E copy_directory "${CMAKE_CURRENT_SOURCE_DIR}/ui" "${BUNDLE_PATH}/Contents/Resources/hypnorack-root/ui"
    )
  endif()
endfunction()

function(hr_add_plugin PLUG_NAME PLUG_MACRO BUNDLE_ID SUBTYPE_CODE)
  # --- CLAP ---
  add_library(${PLUG_NAME}_clap MODULE ${HR_SRC})
  target_compile_definitions(${PLUG_NAME}_clap PRIVATE ${PLUG_MACRO}=1 HR_OBJC_SUFFIX=${PLUG_NAME}_CLAP)
  target_include_directories(${PLUG_NAME}_clap PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")
  target_link_libraries(${PLUG_NAME}_clap PRIVATE clap)
  if(NOT WIN32)
    target_link_libraries(${PLUG_NAME}_clap PRIVATE m)
  endif()
  if(APPLE)
    target_link_libraries(${PLUG_NAME}_clap PRIVATE "-framework Cocoa" "-framework WebKit")
    set_target_properties(${PLUG_NAME}_clap PROPERTIES BUNDLE TRUE BUNDLE_EXTENSION clap
      OUTPUT_NAME "${PLUG_NAME}" MACOSX_BUNDLE_GUI_IDENTIFIER "${BUNDLE_ID}"
      MACOSX_BUNDLE_BUNDLE_NAME "${PLUG_NAME}" MACOSX_BUNDLE_BUNDLE_VERSION "1.1.0"
      MACOSX_BUNDLE_SHORT_VERSION_STRING "1.1.0" LIBRARY_OUTPUT_DIRECTORY "${HR_ART}")
    hr_bundle_ui(${PLUG_NAME}_clap "${HR_ART}/${PLUG_NAME}.clap")
    hx_finalize_bundle(${PLUG_NAME}_clap "${HR_ART}/${PLUG_NAME}.clap")
  else()
    set_target_properties(${PLUG_NAME}_clap PROPERTIES OUTPUT_NAME "${PLUG_NAME}" SUFFIX ".clap" PREFIX ""
      LIBRARY_OUTPUT_DIRECTORY "${HR_ART}")
  endif()

  # --- VST3 ---
  add_library(${PLUG_NAME}_vst3 MODULE ${HR_SRC})
  target_compile_definitions(${PLUG_NAME}_vst3 PRIVATE ${PLUG_MACRO}=1 HR_OBJC_SUFFIX=${PLUG_NAME}_VST3)
  target_include_directories(${PLUG_NAME}_vst3 PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")
  target_link_libraries(${PLUG_NAME}_vst3 PRIVATE clap)
  if(NOT WIN32)
    target_link_libraries(${PLUG_NAME}_vst3 PRIVATE m)
  endif()
  if(APPLE)
    target_link_libraries(${PLUG_NAME}_vst3 PRIVATE "-framework Cocoa" "-framework WebKit")
  endif()
  target_add_vst3_wrapper(TARGET ${PLUG_NAME}_vst3 OUTPUT_NAME "${PLUG_NAME}"
    BUNDLE_IDENTIFIER "${BUNDLE_ID}.vst3" BUNDLE_VERSION "${PROJECT_VERSION}")
  set_target_properties(${PLUG_NAME}_vst3 PROPERTIES LIBRARY_OUTPUT_DIRECTORY "${HR_ART}")
  hr_bundle_ui(${PLUG_NAME}_vst3 "${HR_ART}/${PLUG_NAME}.vst3")
  hx_finalize_bundle(${PLUG_NAME}_vst3 "${HR_ART}/${PLUG_NAME}.vst3")

  # --- AUv2 (macOS aufx) ---
  if(APPLE)
    add_library(${PLUG_NAME}_auv2 MODULE ${HR_SRC})
    target_compile_definitions(${PLUG_NAME}_auv2 PRIVATE ${PLUG_MACRO}=1 HR_OBJC_SUFFIX=${PLUG_NAME}_AUV2)
    target_include_directories(${PLUG_NAME}_auv2 PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")
    target_link_libraries(${PLUG_NAME}_auv2 PRIVATE clap m "-framework Cocoa" "-framework WebKit")
    target_add_auv2_wrapper(TARGET ${PLUG_NAME}_auv2
      OUTPUT_NAME "${PLUG_NAME}"
      BUNDLE_IDENTIFIER "${BUNDLE_ID}"
      BUNDLE_VERSION ${PROJECT_VERSION}
      MANUFACTURER_NAME "HypnoMix"
      MANUFACTURER_CODE "HxMx"
      SUBTYPE_CODE "${SUBTYPE_CODE}"
      INSTRUMENT_TYPE "aufx")
    set_target_properties(${PLUG_NAME}_auv2 PROPERTIES LIBRARY_OUTPUT_DIRECTORY "${HR_ART}")
    hr_bundle_ui(${PLUG_NAME}_auv2 "${HR_ART}/${PLUG_NAME}.component")
    hx_finalize_bundle(${PLUG_NAME}_auv2 "${HR_ART}/${PLUG_NAME}.component")
  endif()
endfunction()

hr_add_plugin(HypnoMaster  HR_PLUGIN_MASTER  "org.bradfieldenterprises.hypnomaster"  "HxMs")
hr_add_plugin(HypnoChannel HR_PLUGIN_CHANNEL "org.bradfieldenterprises.hypnochannel" "HxCh")
hr_add_plugin(HypnoVocal   HR_PLUGIN_VOCAL   "org.bradfieldenterprises.hypnovocal"   "HxVc")
hr_add_plugin(HypnoBalance HR_PLUGIN_BALANCE "org.bradfieldenterprises.hypnobalance" "HxBl")

add_custom_target(HypnoRack_all DEPENDS
  HypnoMaster_clap  HypnoMaster_vst3
  HypnoChannel_clap HypnoChannel_vst3
  HypnoVocal_clap   HypnoVocal_vst3
  HypnoBalance_clap HypnoBalance_vst3
)
if(APPLE)
  add_dependencies(HypnoRack_all
    HypnoMaster_auv2 HypnoChannel_auv2 HypnoVocal_auv2 HypnoBalance_auv2
  )
endif()
get_property(_hx_fin GLOBAL PROPERTY HX_FINALIZE_TARGETS)
if(_hx_fin)
  add_dependencies(HypnoRack_all ${_hx_fin})
endif()

# --- C tests (CTest): built by default, run with `ctest --output-on-failure` from the build folder ---
option(HYPNORACK_BUILD_TESTS "Build the HypnoRack C tests and register them with CTest" ON)
if(HYPNORACK_BUILD_TESTS)
  enable_testing()
  find_package(Threads REQUIRED)
  # Tests run on this machine, so build them for the host architecture only (the plug-ins stay universal).
  function(hr_add_c_test NAME SRC)
    add_executable(${NAME} "tests/${SRC}")
    target_include_directories(${NAME} PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")
    target_link_libraries(${NAME} PRIVATE clap Threads::Threads)
    if(NOT WIN32)
      target_link_libraries(${NAME} PRIVATE m)
    endif()
    if(NOT MSVC)
      # -UNDEBUG: the tests check with assert(), which a Release build would otherwise compile out
      target_compile_options(${NAME} PRIVATE -Wall -Wextra -Werror -UNDEBUG)
    endif()
    if(ARGN)
      target_compile_definitions(${NAME} PRIVATE ${ARGN})
    endif()
    if(APPLE)
      set_target_properties(${NAME} PROPERTIES OSX_ARCHITECTURES "${CMAKE_HOST_SYSTEM_PROCESSOR}")
    endif()
    add_test(NAME ${NAME} COMMAND ${NAME})
  endfunction()

  hr_add_c_test(test_hypnorack_dsp test_hypnorack_dsp.c)
  hr_add_c_test(test_hypnorack_robust test_hypnorack_robust.c)
  hr_add_c_test(test_hypnorack_clap_automation test_hypnorack_clap_automation.c) # HypnoMaster
  foreach(HR_P MASTER CHANNEL VOCAL BALANCE)
    string(TOLOWER ${HR_P} HR_PL)
    hr_add_c_test(test_hypnorack_state_${HR_PL} test_hypnorack_state.c HR_PLUGIN_${HR_P}=1)
    hr_add_c_test(test_hypnorack_audit_${HR_PL} test_hypnorack_audit.c HR_PLUGIN_${HR_P}=1)
  endforeach()
  foreach(HR_P CHANNEL VOCAL) # the two that find and cut rings
    string(TOLOWER ${HR_P} HR_PL)
    hr_add_c_test(test_hypnorack_rings_${HR_PL} test_hypnorack_rings.c HR_PLUGIN_${HR_P}=1)
  endforeach()
endif()
