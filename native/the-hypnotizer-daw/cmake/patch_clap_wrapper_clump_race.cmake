# patch_clap_wrapper_clump_race.cmake
#
# clap-wrapper v0.11.0 AUv2 crash (pluginval "Plugin state restoration", SIGSEGV in
# free_audio::auv2_wrapper::Clumps::addClump):
#   * our state_load() calls host->params->rescan(), which the AU wrapper maps to
#     WrapAsAUV2::param_rescan() -> setupParameters() -> _clumps.reset() (std::map::clear)
#     on whatever thread the host restored the state on, then posts ParameterList changes;
#   * the host's message thread answers those with GetParameterInfo() -> _clumps.addClump(),
#     inserting into the same std::map at the same time -> freed tree nodes -> crash.
# Only plug-ins that publish CLAP param `module` paths (AU clumps) hit it: HypnoBass and
# HypnoBoard today. Fix: lock the clump map, and never clear it on a rescan (module paths are
# stable and addClump() is idempotent per path, so the ids and getClump() pointers stay valid).
#
# Second crash, same test (pluginval "Plugin state restoration", EXC_BREAKPOINT/SIGTRAP in CF_IS_OBJC <-
# CFStringGetLength <- juce::String::fromCFString <- AudioUnitPluginInstance::updateParameterInfo):
#   * GetParameterInfo() handed the host a *borrowed* cfNameString (Parameter::_cfstring, no
#     kAudioUnitParameterFlag_CFNameRelease), but Parameter::resetInfo() - run by every rescan, i.e. every
#     state restore - CFRelease()d that string and made a new one, on the restoring thread;
#   * the host's message thread, answering the ParameterList/ParameterInfo change, was still reading the old
#     pointer -> use-after-free -> CF traps on the freed isa. Every one of our AUs that rescans on state load
#     is exposed (all 9 reproduce under scratch harness au_cfname_race); HypnoBass is the one pluginval hit.
# Fix: Parameter keeps its info + name under a mutex, only rebuilds the CFString when the name really changes
# (releasing the old one after unlocking), and GetParameterInfo() returns a CFRetain()ed copy with
# kAudioUnitParameterFlag_CFNameRelease, so the host owns its reference and a rescan can never free it.
#
# Include after FetchContent_MakeAvailable(clap-wrapper) and call hx_patch_clap_wrapper_clump_race().
# Idempotent (writes only while the unpatched code is present, so incremental builds are untouched);
# configure fails loudly if neither form is found, so a clap-wrapper bump cannot drop the fix silently.

# Replace OLD with NEW in variable VAR; fail configure when OLD is gone (upstream changed).
function(_hx_clump_sub VAR OLD NEW)
  string(FIND "${${VAR}}" "${OLD}" _at)
  if(_at EQUAL -1)
    message(FATAL_ERROR "hx_patch_clap_wrapper_clump_race: auv2_base_classes.h changed upstream "
                        "(could not find: ${OLD}); re-check the AU clump race and update this patch.")
  endif()
  string(REPLACE "${OLD}" "${NEW}" _out "${${VAR}}")
  set(${VAR} "${_out}" PARENT_SCOPE)
endfunction()

# Same as _hx_clump_sub, for the CFName lifetime edits (FILE names the source in the error).
function(_hx_cfname_sub VAR FILE OLD NEW)
  string(FIND "${${VAR}}" "${OLD}" _at)
  if(_at EQUAL -1)
    message(FATAL_ERROR "hx_patch_clap_wrapper_clump_race: ${FILE} changed upstream "
                        "(could not find: ${OLD}); re-check the AU cfNameString lifetime and update this patch.")
  endif()
  string(REPLACE "${OLD}" "${NEW}" _out "${${VAR}}")
  set(${VAR} "${_out}" PARENT_SCOPE)
endfunction()

function(hx_patch_clap_wrapper_clump_race)
  if(NOT DEFINED clap-wrapper_SOURCE_DIR)
    message(WARNING "hx_patch_clap_wrapper_clump_race: clap-wrapper source not found; AU clump race NOT patched")
    return()
  endif()
  set(_h "${clap-wrapper_SOURCE_DIR}/src/detail/auv2/auv2_base_classes.h")
  set(_c "${clap-wrapper_SOURCE_DIR}/src/wrapasauv2.cpp")
  if(NOT EXISTS "${_h}" OR NOT EXISTS "${_c}")
    message(WARNING "hx_patch_clap_wrapper_clump_race: ${_h} or ${_c} missing; AU clump race NOT patched")
    return()
  endif()

  # --- 1. auv2_base_classes.h: mutex around the clump map ---
  file(READ "${_h}" _ht)
  string(FIND "${_ht}" "HX patch: clump map lock" _hdone)
  if(_hdone EQUAL -1)
    # (one call per edit: the C++ text holds ';', which a CMake list would split)
    _hx_clump_sub(_ht "#include <map>\n"
      "#include <map>\n#include <mutex> // HX patch: clump map lock\n")
    _hx_clump_sub(_ht "  UInt32 _lastclump = 0;\n  std::map<std::string, UInt32> _clumps;\n"
      "  UInt32 _lastclump = 0;\n  std::map<std::string, UInt32> _clumps;\n  std::mutex _mx; // HX patch: clump map lock (rescan vs GetParameterInfo on two threads)\n")
    _hx_clump_sub(_ht "void Clumps::reset()\n{\n"
      "void Clumps::reset()\n{\n  std::lock_guard<std::mutex> lk(_mx);\n")
    _hx_clump_sub(_ht "const char* Clumps::getClump(UInt32 id)\n{\n"
      "const char* Clumps::getClump(UInt32 id)\n{\n  std::lock_guard<std::mutex> lk(_mx);\n")
    _hx_clump_sub(_ht "UInt32 Clumps::addClump(const char* fullpath)\n{\n"
      "UInt32 Clumps::addClump(const char* fullpath)\n{\n  std::lock_guard<std::mutex> lk(_mx);\n")
    file(WRITE "${_h}" "${_ht}")
    message(STATUS "clap-wrapper AU clump lock patch: APPLIED to ${_h}")
  endif()

  # --- 2. wrapasauv2.cpp: do not clear the clump map on a parameter rescan ---
  file(READ "${_c}" _ct)
  string(FIND "${_ct}" "HX patch: keep clumps on rescan" _cdone)
  if(_cdone EQUAL -1)
    set(_old "  auto guarantee_mainthread = _plugin->AlwaysMainThread();\n  // creating parameters.\n\n  _clumps.reset();\n")
    set(_new "  auto guarantee_mainthread = _plugin->AlwaysMainThread();\n  // creating parameters.\n\n  // HX patch: keep clumps on rescan. Clearing here raced GetParameterInfo() on the host's\n  // message thread; module paths are stable and addClump() is idempotent per path.\n")
    string(FIND "${_ct}" "${_old}" _at)
    if(_at EQUAL -1)
      message(FATAL_ERROR "hx_patch_clap_wrapper_clump_race: wrapasauv2.cpp setupParameters() changed upstream; "
                          "re-check the AU clump race and update this patch.")
    endif()
    string(REPLACE "${_old}" "${_new}" _ct "${_ct}")
    file(WRITE "${_c}" "${_ct}")
    message(STATUS "clap-wrapper AU clump rescan patch: APPLIED to ${_c}")
  endif()

  # --- 3. CFName lifetime: parameter.h / parameter.cpp / GetParameterInfo() ---
  set(_ph "${clap-wrapper_SOURCE_DIR}/src/detail/auv2/parameter.h")
  set(_pc "${clap-wrapper_SOURCE_DIR}/src/detail/auv2/parameter.cpp")
  if(NOT EXISTS "${_ph}" OR NOT EXISTS "${_pc}")
    message(FATAL_ERROR "hx_patch_clap_wrapper_clump_race: ${_ph} or ${_pc} missing; AU cfNameString lifetime NOT patched")
  endif()

  file(READ "${_ph}" _pht)
  string(FIND "${_pht}" "HX patch: CFName lifetime" _phdone)
  if(_phdone EQUAL -1)
    _hx_cfname_sub(_pht "${_ph}" "#include <clap/clap.h>\n"
      "#include <clap/clap.h>\n#include <mutex> // HX patch: CFName lifetime\n")
    _hx_cfname_sub(_pht "${_ph}" "  const CFStringRef CFString() const\n  {\n    return _cfstring;\n  }\n"
      "  const CFStringRef CFString() const\n  {\n    return _cfstring;\n  }\n  // HX patch: CFName lifetime. A +1 copy of the name (caller CFRelease()s it; may be NULL) and a\n  // consistent copy of the info, both read under the lock resetInfo() swaps them under. Use these from\n  // any thread a host may call in on (GetParameterInfo), never the borrowed CFString() above.\n  CFStringRef copyCFString() const;\n  clap_param_info_t infoSnapshot() const;\n")
    _hx_cfname_sub(_pht "${_ph}" "  clap_param_info_t _info;\n  CFStringRef _cfstring;\n"
      "  clap_param_info_t _info;\n  CFStringRef _cfstring;\n  mutable std::mutex _mx;  // HX patch: CFName lifetime (rescan vs GetParameterInfo on two threads)\n")
    file(WRITE "${_ph}" "${_pht}")
    message(STATUS "clap-wrapper AU cfNameString lifetime patch: APPLIED to ${_ph}")
  endif()

  file(READ "${_pc}" _pct)
  string(FIND "${_pct}" "HX patch: CFName lifetime" _pcdone)
  if(_pcdone EQUAL -1)
    _hx_cfname_sub(_pct "${_pc}" "#include \"parameter.h\"\n"
      "#include \"parameter.h\"\n#include <cstring> // HX patch: CFName lifetime\n")
    _hx_cfname_sub(_pct "${_pc}" "void Parameter::resetInfo(const clap_param_info_t &i)\n{\n  _info = i;\n  CFRelease(_cfstring);\n  _cfstring = CFStringCreateWithCString(NULL, _info.name, kCFStringEncodingUTF8);\n}\n"
      "void Parameter::resetInfo(const clap_param_info_t &i)\n{\n  // HX patch: CFName lifetime. Swap under the lock, rebuild the name only when it changed, and release the\n  // old string after unlocking. Hosts hold their own +1 copies (copyCFString), so this never frees theirs.\n  CFStringRef old = nullptr;\n  {\n    std::lock_guard<std::mutex> lk(_mx);\n    const bool renamed = !_cfstring || std::strncmp(_info.name, i.name, CLAP_NAME_SIZE) != 0;\n    _info = i;\n    if (renamed)\n    {\n      old = _cfstring;\n      _cfstring = CFStringCreateWithCString(NULL, _info.name, kCFStringEncodingUTF8);\n    }\n  }\n  if (old) CFRelease(old);\n}\n\nCFStringRef Parameter::copyCFString() const\n{\n  std::lock_guard<std::mutex> lk(_mx);\n  return _cfstring ? (CFStringRef)CFRetain(_cfstring) : nullptr;\n}\n\nclap_param_info_t Parameter::infoSnapshot() const\n{\n  std::lock_guard<std::mutex> lk(_mx);\n  return _info;\n}\n")
    _hx_cfname_sub(_pct "${_pc}" "Parameter::~Parameter()\n{\n  CFRelease(_cfstring);\n}\n"
      "Parameter::~Parameter()\n{\n  if (_cfstring) CFRelease(_cfstring);  // HX patch: CFName lifetime (name may not be valid UTF-8)\n}\n")
    file(WRITE "${_pc}" "${_pct}")
    message(STATUS "clap-wrapper AU cfNameString lifetime patch: APPLIED to ${_pc}")
  endif()

  file(READ "${_c}" _ct)
  string(FIND "${_ct}" "HX patch: CFName lifetime" _gdone)
  if(_gdone EQUAL -1)
    _hx_cfname_sub(_ct "${_c}" "      auto f = pi->second.get();\n      const auto info = f->info();\n"
      "      auto f = pi->second.get();\n      const auto info = f->infoSnapshot();  // HX patch: CFName lifetime (copy under the lock)\n")
    _hx_cfname_sub(_ct "${_c}" "      outParameterInfo.cfNameString = f->CFString();\n"
      "      // HX patch: CFName lifetime. Give the host its own +1 reference and tell it to release it. The\n      // borrowed Parameter::_cfstring was freed by resetInfo() when a state restore rescanned on another\n      // thread while the host was still reading it (pluginval: CFStringGetLength SIGTRAP).\n      outParameterInfo.cfNameString = f->copyCFString();\n      if (outParameterInfo.cfNameString)\n        outParameterInfo.flags |= kAudioUnitParameterFlag_CFNameRelease;\n      else\n        outParameterInfo.flags &= ~kAudioUnitParameterFlag_HasCFNameString;\n")
    file(WRITE "${_c}" "${_ct}")
    message(STATUS "clap-wrapper AU cfNameString lifetime patch: APPLIED to ${_c}")
  endif()
endfunction()
