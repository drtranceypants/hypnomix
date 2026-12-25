/* SPDX-License-Identifier: MIT
 * Copyright (c) 2026 Dr. Trance and hypnomix contributors */
/*
 * HypnoAmp shared-library export test.
 *
 * Loads the built library at run time (hypnoamp.dll, libhypnoamp.dylib or .so), exactly as the
 * Python ctypes bridge does, looks up every public function by name and plays audio through it.
 * CMake writes hx_public_api.inc from the HX_AMP_API lines of the header.
 *
 *   test_hypnoamp_exports <path to the shared library>
 */

#include "hx_hypnoamp_core.h" /* types only: nothing here links against the library */

#include <math.h>
#include <stdio.h>
#include <string.h>

#if defined(_WIN32)
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
typedef HMODULE lib_t;
typedef FARPROC sym_t;
/* CMake passes forward slashes; LoadLibrary asks for backslashes. */
static lib_t lib_open(const char *path) {
  char native[1024];
  size_t n = 0u;
  for (; path[n] != '\0'; ++n) {
    if (n + 1u >= sizeof(native)) return NULL;
    native[n] = path[n] == '/' ? '\\' : path[n];
  }
  native[n] = '\0';
  return LoadLibraryA(native);
}
static sym_t lib_symbol(lib_t lib, const char *name) { return GetProcAddress(lib, name); }
static int lib_close(lib_t lib) { return FreeLibrary(lib) ? 0 : -1; }
#else
#include <dlfcn.h>
typedef void *lib_t;
typedef void *sym_t;
static lib_t lib_open(const char *path) { return dlopen(path, RTLD_NOW | RTLD_LOCAL); }
static sym_t lib_symbol(lib_t lib, const char *name) { return dlsym(lib, name); }
static int lib_close(lib_t lib) { return dlclose(lib); }
#endif

static const char *const k_public_api[] = {
#define HX_SYMBOL(name) #name,
#include "hx_public_api.inc"
#undef HX_SYMBOL
};
#define PUBLIC_COUNT (sizeof(k_public_api) / sizeof(k_public_api[0]))

/* Copies the address: ISO C has no cast from an object pointer to a function pointer. */
static int bind(lib_t lib, const char *name, void *fn, size_t fn_size) {
  const sym_t s = lib_symbol(lib, name);
  if (!s || fn_size != sizeof(s)) {
    fprintf(stderr, "[FAIL] cannot bind %s\n", name);
    return -1;
  }
  memcpy(fn, &s, sizeof(s));
  return 0;
}
#define BIND(fn, name) (bind(lib, name, &(fn), sizeof(fn)) == 0)

#define FRAMES 4096u

static int play(lib_t lib) {
  int (*abi_version)(void) = NULL;
  hx_hypnoamp_t *(*create)(float) = NULL;
  void (*destroy)(hx_hypnoamp_t *) = NULL;
  int (*load_cab)(hx_hypnoamp_t *, hx_amp_cab_id_t) = NULL;
  void (*prime)(hx_hypnoamp_t *) = NULL;
  void (*process)(hx_hypnoamp_t *, const float *, const float *, float *, float *, uint32_t) = NULL;
  static float in[FRAMES], out_l[FRAMES], out_r[FRAMES];

  if (!BIND(abi_version, "hx_amp_abi_version") || !BIND(create, "hx_amp_create") ||
      !BIND(destroy, "hx_amp_free") || !BIND(load_cab, "hx_amp_load_builtin_cab") ||
      !BIND(prime, "hx_amp_prime") || !BIND(process, "hx_amp_process_stereo")) {
    return -1;
  }
  if (abi_version() != HX_AMP_ABI_VERSION) {
    fprintf(stderr, "[FAIL] library ABI %d, header ABI %d\n", abi_version(), HX_AMP_ABI_VERSION);
    return -1;
  }
  for (uint32_t i = 0u; i < FRAMES; ++i) in[i] = 0.25f * sinf(6.2831853f * 220.0f * (float)i / 48000.0f);
  hx_hypnoamp_t *amp = create(48000.0f);
  if (!amp || load_cab(amp, (hx_amp_cab_id_t)0) != 0) {
    fprintf(stderr, "[FAIL] create / load cab through the library\n");
    if (amp) destroy(amp);
    return -1;
  }
  prime(amp);
  process(amp, in, in, out_l, out_r, FRAMES);
  destroy(amp);
  float peak = 0.0f;
  for (uint32_t i = 0u; i < FRAMES; ++i) {
    const float a = fabsf(out_l[i]), b = fabsf(out_r[i]);
    if (!(a <= 4.0f) || !(b <= 4.0f)) {
      fprintf(stderr, "[FAIL] output is not finite and bounded at frame %u\n", i);
      return -1;
    }
    if (a > peak) peak = a;
    if (b > peak) peak = b;
  }
  if (peak < 1e-3f) {
    fprintf(stderr, "[FAIL] silent output\n");
    return -1;
  }
  printf("[PASS] ABI %d, create -> cab -> process -> free through the library (peak %.3f)\n",
         HX_AMP_ABI_VERSION, (double)peak);
  return 0;
}

int main(int argc, char **argv) {
  if (argc != 2) {
    fprintf(stderr, "usage: test_hypnoamp_exports <shared library>\n");
    return 2;
  }
  lib_t lib = lib_open(argv[1]);
  if (!lib) {
    fprintf(stderr, "[FAIL] cannot load %s\n", argv[1]);
    return 1;
  }
  unsigned missing = 0u;
  for (size_t i = 0u; i < PUBLIC_COUNT; ++i) {
    if (!lib_symbol(lib, k_public_api[i])) {
      fprintf(stderr, "[FAIL] not exported: %s\n", k_public_api[i]);
      ++missing;
    }
  }
  if (missing == 0u) printf("[PASS] all %u public functions are exported\n", (unsigned)PUBLIC_COUNT);
  const int rc = (missing == 0u) ? play(lib) : -1;
  if (lib_close(lib) != 0) return 1;
  return rc == 0 ? 0 : 1;
}
