# patch_clap_wrapper_au_defaults.cmake
#
# clap-wrapper v0.11.0 (0c23f5e) publishes the wrong AU parameter default:
# src/wrapasauv2.cpp sets `defaultValue = min_value` (or 0.0 when min < 0) and
# ignores the CLAP `info.default_value`. auval then warns "Parameter's Published
# defaultvalue does not fall within [min, max] range" and some Audio Unit hosts reset
# (option-click) every parameter to the wrong value, e.g. a gate threshold to 0 dB.
#
# Include this file AFTER FetchContent_MakeAvailable(clap-wrapper) and call
#   hx_patch_clap_wrapper_au_defaults()
# It rewrites the fetched (or shared, cached) wrapasauv2.cpp in place. It is
# idempotent: it only writes when the buggy block is still there, so the file's
# timestamp (and therefore incremental rebuilds) is untouched once patched.
# Configure fails loudly if neither the buggy nor the fixed form is found, so a
# clap-wrapper bump cannot silently drop the fix.

function(hx_patch_clap_wrapper_au_defaults)
  set(_src "")
  if(DEFINED clap-wrapper_SOURCE_DIR AND EXISTS "${clap-wrapper_SOURCE_DIR}/src/wrapasauv2.cpp")
    set(_src "${clap-wrapper_SOURCE_DIR}/src/wrapasauv2.cpp")
  elseif(ARGC GREATER 0 AND EXISTS "${ARGV0}/src/wrapasauv2.cpp")
    set(_src "${ARGV0}/src/wrapasauv2.cpp")
  endif()
  if(_src STREQUAL "")
    message(WARNING "hx_patch_clap_wrapper_au_defaults: clap-wrapper source not found; AU defaults NOT patched")
    return()
  endif()

  file(READ "${_src}" _txt)
  set(_fixed "outParameterInfo.defaultValue = info.default_value; // HX patch: publish the CLAP default")
  string(FIND "${_txt}" "${_fixed}" _already)
  if(NOT _already EQUAL -1)
    message(STATUS "clap-wrapper AU default patch: already applied (${_src})")
    hx_patch_clap_wrapper_vst3_tail_changed(${ARGN})
    return()
  endif()

  # Match the buggy block regardless of indentation / line endings.
  set(_re "outParameterInfo\\.defaultValue = info\\.min_value;[ \t\r\n]*if \\(info\\.min_value < 0\\.0\\)[ \t\r\n]*{[ \t\r\n]*outParameterInfo\\.defaultValue = 0\\.0;[ \t\r\n]*}")
  string(REGEX MATCH "${_re}" _hit "${_txt}")
  if(_hit STREQUAL "")
    message(FATAL_ERROR "hx_patch_clap_wrapper_au_defaults: wrapasauv2.cpp changed upstream; "
                        "neither the buggy defaultValue block nor the HX patch was found in ${_src}. "
                        "Check that clap-wrapper now publishes info.default_value and update this patch.")
  endif()
  string(REGEX REPLACE "${_re}" "${_fixed}" _txt "${_txt}")
  file(WRITE "${_src}" "${_txt}")
  message(STATUS "clap-wrapper AU default patch: APPLIED to ${_src}")
  hx_patch_clap_wrapper_vst3_tail_changed(${ARGN})
endfunction()

# VST3 audio-thread tail_changed() deadlock fix (v2.0.1):
# clap-wrapper v0.11.0 maps CLAP's audio-thread `host_tail->changed()` directly to
# `componentHandler->restartComponent(Vst::RestartFlags::kLatencyChanged)` inside `wrapasvst3.cpp`.
# That violates Steinberg VST3's UI-thread-only rule for `restartComponent()` AND causes some hosts /
# HypnoDAW (`vst3_plugin.cc`) to delegate `deactivate(); activate();` on the disk-streaming butler
# thread mid-playback — freezing multi-track sessions when HypnoMaster / HypnoChannel / HypnoVocal /
# HypnoHarmony / The Hypnotizer adjust release/decay or finish Master Listen.
# Latency has not changed on a tail update, and VST3 hosts query `getTailSamples()` directly.
function(hx_patch_clap_wrapper_vst3_tail_changed)
  set(_vsrc "")
  if(DEFINED clap-wrapper_SOURCE_DIR AND EXISTS "${clap-wrapper_SOURCE_DIR}/src/wrapasvst3.cpp")
    set(_vsrc "${clap-wrapper_SOURCE_DIR}/src/wrapasvst3.cpp")
  elseif(ARGC GREATER 0 AND EXISTS "${ARGV0}/src/wrapasvst3.cpp")
    set(_vsrc "${ARGV0}/src/wrapasvst3.cpp")
  endif()
  if(_vsrc STREQUAL "")
    return()
  endif()
  file(READ "${_vsrc}" _vtxt)
  set(_vfixed "void ClapAsVst3::tail_changed()\n{\n  // HX patch (v2.0.1): never call restartComponent(kLatencyChanged) from audio thread on tail change\n}")
  string(FIND "${_vtxt}" "HX patch (v2.0.1): never call restartComponent(kLatencyChanged)" _valready)
  if(NOT _valready EQUAL -1)
    message(STATUS "clap-wrapper VST3 tail_changed patch: already applied (${_vsrc})")
    return()
  endif()
  set(_vre "void ClapAsVst3::tail_changed\\(\\)[ \t\r\n]*\\{[ \t\r\n]*// TODO:[^\r\n]*[\r\n]+[ \t]*this->componentHandler->restartComponent\\(Vst::RestartFlags::kLatencyChanged\\);[ \t\r\n]*\\}")
  string(REGEX MATCH "${_vre}" _vhit "${_vtxt}")
  if(NOT _vhit STREQUAL "")
    string(REGEX REPLACE "${_vre}" "${_vfixed}" _vtxt "${_vtxt}")
    file(WRITE "${_vsrc}" "${_vtxt}")
    message(STATUS "clap-wrapper VST3 tail_changed patch: APPLIED to ${_vsrc}")
  endif()
endfunction()
