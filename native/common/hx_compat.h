/*
 * hx_compat.h - the few places where MSVC (Windows) needs a stand-in for what GCC and Clang give for free.
 *
 * On Clang/GCC (macOS, Linux, MinGW) this file does nothing, so the Mac build compiles exactly what it did before.
 * On MSVC it supplies:
 *   - the GCC/Clang __atomic_* builtins and __sync_synchronize, built on MSVC intrinsics (4- and 8-byte values and
 *     pointers; the memory-order argument is accepted and the strongest needed order is always used)
 *   - strcasecmp / strncasecmp (MSVC calls them _stricmp / _strnicmp) and strdup
 *   - M_PI and friends (_USE_MATH_DEFINES), when <math.h> is included after this header
 * Include it first (before <math.h> if you want M_PI).
 */
#ifndef HX_COMPAT_H
#define HX_COMPAT_H

#if defined(_MSC_VER) && !defined(__clang__)

#ifndef _USE_MATH_DEFINES
#define _USE_MATH_DEFINES 1
#endif
#include <intrin.h>
#include <stdint.h>
#include <string.h>

#ifndef strcasecmp
#define strcasecmp _stricmp
#endif
#ifndef strncasecmp
#define strncasecmp _strnicmp
#endif
#ifndef strdup
#define strdup _strdup
#endif

#define __ATOMIC_RELAXED 0
#define __ATOMIC_CONSUME 1
#define __ATOMIC_ACQUIRE 2
#define __ATOMIC_RELEASE 3
#define __ATOMIC_ACQ_REL 4
#define __ATOMIC_SEQ_CST 5

/* x86/x64 only reorder a store after a later load, which the full fence below also stops; ARM needs a real barrier. */
#if defined(_M_ARM64) || defined(_M_ARM)
#define HX_CPU_BARRIER() __dmb(0xB)
#define __sync_synchronize() __dmb(0xB)
#else
#define HX_CPU_BARRIER() _ReadWriteBarrier()
#define __sync_synchronize() do { _ReadWriteBarrier(); _mm_mfence(); _ReadWriteBarrier(); } while (0)
#endif


/* acquire loads / release stores of 4- and 8-byte values (raw bits; pointers use the 8-byte one on 64-bit) */
static __forceinline uint32_t hx_ld32(const volatile void *p) {
  uint32_t v = (uint32_t)__iso_volatile_load32((const volatile int *)p);
  HX_CPU_BARRIER();
  return v;
}
static __forceinline void hx_st32(volatile void *p, uint32_t v) {
  HX_CPU_BARRIER();
  __iso_volatile_store32((volatile int *)p, (int)v);
}
#if defined(_WIN64)
static __forceinline uint64_t hx_ld64(const volatile void *p) {
  uint64_t v = (uint64_t)__iso_volatile_load64((const volatile __int64 *)p);
  HX_CPU_BARRIER();
  return v;
}
static __forceinline void hx_st64(volatile void *p, uint64_t v) {
  HX_CPU_BARRIER();
  __iso_volatile_store64((volatile __int64 *)p, (__int64)v);
}
static __forceinline void *hx_ld_ptr(const volatile void *p) { return (void *)(uintptr_t)hx_ld64(p); }
static __forceinline void hx_st_ptr(volatile void *p, void *v) { hx_st64(p, (uint64_t)(uintptr_t)v); }
#else
static __forceinline uint64_t hx_ld64(const volatile void *p) { return (uint64_t)(uintptr_t)hx_ld32(p); }
static __forceinline void hx_st64(volatile void *p, uint64_t v) { hx_st32(p, (uint32_t)v); }
static __forceinline void *hx_ld_ptr(const volatile void *p) { return (void *)(uintptr_t)hx_ld32(p); }
static __forceinline void hx_st_ptr(volatile void *p, void *v) { hx_st32(p, (uint32_t)(uintptr_t)v); }
#endif
static __forceinline float hx_ld_f32(const volatile void *p) {
  uint32_t u = hx_ld32(p); float f; memcpy(&f, &u, sizeof f); return f;
}
static __forceinline void hx_st_f32(volatile void *p, float f) {
  uint32_t u; memcpy(&u, &f, sizeof u); hx_st32(p, u);
}

/* read-modify-write, sized by the target (4 or 8 bytes); returns the old value */
static __forceinline uint64_t hx_rmw(volatile void *p, size_t sz, int op, uint64_t v) {
  if (sz == 4) {
    long o = op == 0 ? _InterlockedExchangeAdd((volatile long *)p, (long)v)
           : op == 1 ? _InterlockedAnd((volatile long *)p, (long)v)
           :           _InterlockedOr((volatile long *)p, (long)v);
    return (uint32_t)o;
  }
#if defined(_WIN64)
  return (uint64_t)(op == 0 ? _InterlockedExchangeAdd64((volatile __int64 *)p, (__int64)v)
                  : op == 1 ? _InterlockedAnd64((volatile __int64 *)p, (__int64)v)
                  :           _InterlockedOr64((volatile __int64 *)p, (__int64)v));
#else
  return 0;
#endif
}
static __forceinline void *hx_xchg_ptr(volatile void *p, void *v) {
  return _InterlockedExchangePointer((void *volatile *)p, v);
}
static __forceinline int hx_cas(volatile void *p, void *expected, uint64_t desired, size_t sz) {
  if (sz == 4) {
    long e = *(long *)expected;
    long o = _InterlockedCompareExchange((volatile long *)p, (long)desired, e);
    if (o == e) return 1;
    *(long *)expected = o;
    return 0;
  }
#if defined(_WIN64)
  {
    __int64 e = *(__int64 *)expected;
    __int64 o = _InterlockedCompareExchange64((volatile __int64 *)p, (__int64)desired, e);
    if (o == e) return 1;
    *(__int64 *)expected = o;
  }
#endif
  return 0;
}

/* pick the load/store by the pointed-to type (any const/volatile mix); any other pointer type is treated as a pointer */
#define HX_Q4(T, F) T *: F, const T *: F, volatile T *: F, const volatile T *: F
#define __atomic_load_n(p, mo) _Generic((p), \
    HX_Q4(uint32_t, hx_ld32), HX_Q4(int32_t, hx_ld32), HX_Q4(long, hx_ld32), HX_Q4(unsigned long, hx_ld32), \
    HX_Q4(uint64_t, hx_ld64), HX_Q4(int64_t, hx_ld64), HX_Q4(float, hx_ld_f32), default: hx_ld_ptr)(p)
#define __atomic_store_n(p, v, mo) _Generic((p), \
    HX_Q4(uint32_t, hx_st32), HX_Q4(int32_t, hx_st32), HX_Q4(long, hx_st32), HX_Q4(unsigned long, hx_st32), \
    HX_Q4(uint64_t, hx_st64), HX_Q4(int64_t, hx_st64), HX_Q4(float, hx_st_f32), default: hx_st_ptr)((p), (v))
#define __atomic_store(p, vp, mo) __atomic_store_n((p), *(vp), (mo))
#define __atomic_fetch_add(p, v, mo) hx_rmw((p), sizeof(*(p)), 0, (uint64_t)(v))
#define __atomic_fetch_and(p, v, mo) hx_rmw((p), sizeof(*(p)), 1, (uint64_t)(v))
#define __atomic_fetch_or(p, v, mo)  hx_rmw((p), sizeof(*(p)), 2, (uint64_t)(v))
#define __atomic_exchange_n(p, v, mo) hx_xchg_ptr((p), (void *)(v))   /* only used on pointers */
#define __atomic_compare_exchange_n(p, e, d, weak, so, fo) hx_cas((p), (e), (uint64_t)(d), sizeof(*(p)))

#endif /* _MSC_VER */
#endif /* HX_COMPAT_H */
