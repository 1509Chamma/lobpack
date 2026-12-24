/* Portable stand-ins for the compiler extensions the C core uses, so that it builds with GCC, Clang and MSVC, on x86-64 and on
   ARM. GCC and Clang keep their builtins (the same instructions as before); MSVC gets its intrinsics; anything else, or a build
   with LOBPACK_GENERIC defined, gets plain C. Every helper gives the same value on every path, so files are the same bytes
   whichever compiler wrote them. LOBPACK_GENERIC exists to test the plain C helpers on a machine whose compiler has the builtins. */
#ifndef LOBPACK_PORTABLE_H
#define LOBPACK_PORTABLE_H
#include <stdint.h>

/* the formats are little-endian and the readers load them with memcpy, so a big-endian machine would read wrong numbers */
#if defined(__BYTE_ORDER__) && defined(__ORDER_LITTLE_ENDIAN__) && __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__
#error "lobpack needs a little-endian machine"
#endif

#if defined(__x86_64__) || defined(_M_X64) || defined(__i386__) || defined(_M_IX86)
#define LP_X86 1
#include <immintrin.h>
#endif

#if defined(_MSC_VER) && !defined(__clang__)
#define LP_MSVC 1
#include <intrin.h>
#endif

#if (defined(__GNUC__) || defined(__clang__)) && !defined(LOBPACK_GENERIC)
#define LP_GNU 1
#endif

/* ---- attributes */
#if defined(__GNUC__) || defined(__clang__)
#define LP_NOINLINE __attribute__((noinline))
#define LP_INLINE static inline __attribute__((always_inline))
#define LP_ALIGN(n) __attribute__((aligned(n)))
#elif defined(_MSC_VER)
#define LP_NOINLINE __declspec(noinline)
#define LP_INLINE static __forceinline
#define LP_ALIGN(n) __declspec(align(n))
#else
#define LP_NOINLINE
#define LP_INLINE static inline
#define LP_ALIGN(n) _Alignas(n)
#endif
/* functions the Python side calls through ctypes: Windows exports only what is marked */
#ifdef _WIN32
#define LP_EXPORT __declspec(dllexport)
#else
#define LP_EXPORT
#endif
#if defined(_MSC_VER) && !defined(__clang__) && !defined(__STDC_VERSION__)
#define restrict __restrict      /* MSVC before /std:c11 has no restrict keyword */
#endif

#ifdef LP_GNU
#define LP_EXPECT(x, v) __builtin_expect((x), (v))
#else
#define LP_EXPECT(x, v) (x)
#endif

/* ---- bit operations. clz and ctz are undefined for 0, as the builtins are; callers never pass 0. */
LP_INLINE int lp_clz64(uint64_t x) {
#if defined(LP_GNU)
  return __builtin_clzll(x);
#elif defined(LP_MSVC) && (defined(_M_X64) || defined(_M_ARM64))
  unsigned long i; _BitScanReverse64(&i, x); return 63 - (int)i;
#else
  int n = 0; if (!(x >> 32)) { n += 32; x <<= 32; } if (!(x >> 48)) { n += 16; x <<= 16; } if (!(x >> 56)) { n += 8; x <<= 8; }
  if (!(x >> 60)) { n += 4; x <<= 4; } if (!(x >> 62)) { n += 2; x <<= 2; } if (!(x >> 63)) n += 1; return n;
#endif
}
LP_INLINE int lp_clz32(uint32_t x) {
#if defined(LP_GNU)
  return __builtin_clz(x);
#else
  return lp_clz64(x) - 32;
#endif
}
LP_INLINE int lp_ctz64(uint64_t x) {
#if defined(LP_GNU)
  return __builtin_ctzll(x);
#elif defined(LP_MSVC) && (defined(_M_X64) || defined(_M_ARM64))
  unsigned long i; _BitScanForward64(&i, x); return (int)i;
#else
  int n = 0; while (!(x & 1)) { x >>= 1; n++; } return n;
#endif
}
/* MSVC's __popcnt64 is the POPCNT instruction, which baseline x86-64 lacks, so MSVC gets it only in an AVX2 build */
LP_INLINE int lp_popcount64(uint64_t x) {
#if defined(LP_GNU)
  return __builtin_popcountll(x);
#elif defined(LP_MSVC) && defined(_M_X64) && defined(__AVX2__)
  return (int)__popcnt64(x);
#else
  x = x - ((x >> 1) & 0x5555555555555555ull); x = (x & 0x3333333333333333ull) + ((x >> 2) & 0x3333333333333333ull);
  x = (x + (x >> 4)) & 0x0f0f0f0f0f0f0f0full; return (int)((x * 0x0101010101010101ull) >> 56);
#endif
}
LP_INLINE uint64_t lp_bswap64(uint64_t x) {
#if defined(LP_GNU)
  return __builtin_bswap64(x);
#elif defined(LP_MSVC)
  return _byteswap_uint64(x);
#else
  x = ((x & 0x00ff00ff00ff00ffull) << 8) | ((x >> 8) & 0x00ff00ff00ff00ffull);
  x = ((x & 0x0000ffff0000ffffull) << 16) | ((x >> 16) & 0x0000ffff0000ffffull); return (x << 32) | (x >> 32);
#endif
}
/* BMI2 (bzhi, pdep) where the build targets it. GCC and Clang say so with __BMI2__. MSVC has no such macro; its AVX2 builds are
   lobpack's x86-64-v3 copy, which lobpack/_cpu.py loads only on processors with BMI2 as well, and LOBPACK_NATIVE builds (every
   processor with AVX2 has BMI2). */
#if defined(LP_X86) && !defined(LOBPACK_GENERIC) && (defined(__BMI2__) || (defined(LP_MSVC) && defined(__AVX2__)))
#define LP_BMI2 1
#endif
/* the low n bits of x (n at most 64): BMI2's bzhi where the build targets it */
LP_INLINE uint64_t lp_bzhi(uint64_t x, unsigned n) {
#if defined(LP_BMI2)
  return _bzhi_u64(x, n);
#else
  return n >= 64 ? x : (x & ((1ull << n) - 1));
#endif
}

/* ---- 128-bit arithmetic for the writer's dollar-value tests. lp_u128 holds a 128-bit number modulo 2^128, the way
   unsigned __int128 does; lp_mul_s64 gives the signed product of two 64-bit numbers in that form (two's complement). */
#if defined(__SIZEOF_INT128__) && !defined(LOBPACK_GENERIC)
typedef unsigned __int128 lp_u128;
LP_INLINE lp_u128 lp_mul_s64(int64_t a, int64_t b) { return (lp_u128)a * (lp_u128)b; }
LP_INLINE int lp_u128_gt(lp_u128 a, lp_u128 b) { return a > b; }
LP_INLINE lp_u128 lp_u128_sub(lp_u128 a, lp_u128 b) { return a - b; }
LP_INLINE uint64_t lp_u128_lo(lp_u128 a) { return (uint64_t)a; }
LP_INLINE int lp_u128_ge_2_62(lp_u128 a) { return (a >> 62) != 0; }
/* (a*b + 5e9) / 1e10, rounded toward zero, kept to its low 64 bits */
LP_INLINE int64_t lp_dollars(int64_t a, int64_t b) { return (int64_t)((a * (__int128)b + 5000000000ll) / 10000000000ll); }
#else
typedef struct { uint64_t lo, hi; } lp_u128;
LP_INLINE lp_u128 lp_mulu64(uint64_t a, uint64_t b) {
  uint64_t a0 = (uint32_t)a, a1 = a >> 32, b0 = (uint32_t)b, b1 = b >> 32;
  uint64_t p00 = a0 * b0, p01 = a0 * b1, p10 = a1 * b0, p11 = a1 * b1;
  uint64_t mid = (p00 >> 32) + (uint32_t)p01 + (uint32_t)p10;
  lp_u128 r; r.lo = (mid << 32) | (uint32_t)p00; r.hi = p11 + (p01 >> 32) + (p10 >> 32) + (mid >> 32); return r; }
LP_INLINE lp_u128 lp_mul_s64(int64_t a, int64_t b) {
  lp_u128 r = lp_mulu64((uint64_t)a, (uint64_t)b);      /* the unsigned product, then the corrections for negative factors */
  if (a < 0) r.hi -= (uint64_t)b;
  if (b < 0) r.hi -= (uint64_t)a;
  return r; }
LP_INLINE int lp_u128_gt(lp_u128 a, lp_u128 b) { return a.hi != b.hi ? a.hi > b.hi : a.lo > b.lo; }
LP_INLINE lp_u128 lp_u128_sub(lp_u128 a, lp_u128 b) { lp_u128 r; r.lo = a.lo - b.lo; r.hi = a.hi - b.hi - (a.lo < b.lo); return r; }
LP_INLINE uint64_t lp_u128_lo(lp_u128 a) { return a.lo; }
LP_INLINE int lp_u128_ge_2_62(lp_u128 a) { return a.hi != 0 || (a.lo >> 62) != 0; }
LP_INLINE int64_t lp_dollars(int64_t a, int64_t b) {
  lp_u128 x = lp_mul_s64(a, b), c; c.lo = 5000000000ull; c.hi = 0;
  uint64_t lo = x.lo + c.lo; x.hi += lo < x.lo; x.lo = lo;            /* x + 5e9 */
  int neg = (int64_t)x.hi < 0;
  if (neg) { x.lo = ~x.lo + 1; x.hi = ~x.hi + (x.lo == 0); }        /* |x| */
  /* |x| / 1e10 by long division in 16-bit digits: the remainder stays below 1e10 < 2^34, so no step passes 2^50 */
  uint64_t q = 0, rem = 0;
  for (int s = 112; s >= 0; s -= 16) {
    uint64_t d = (s >= 64 ? x.hi >> (s - 64) : x.lo >> s) & 0xffff;
    rem = (rem << 16) | d; q = (q << 16) | (rem / 10000000000ull); rem %= 10000000000ull; }
  return (int64_t)(neg ? 0 - q : q); }
#endif

/* ---- c ? a : b without a branch (x86-64 GCC/Clang: cmov; elsewhere the compiler decides) */
#if defined(LP_GNU) && (defined(__x86_64__))
LP_INLINE int64_t lp_cmov(int64_t c, int64_t a, int64_t b) { __asm__("test %1,%1\n\tcmovne %2,%0" : "+r"(b) : "r"(c), "r"(a) : "cc"); return b; }
#else
LP_INLINE int64_t lp_cmov(int64_t c, int64_t a, int64_t b) { return c ? a : b; }
#endif

/* ---- what the processor can run, for lobpack/_cpu.py to choose between the baseline and the x86-64-v3 copy of a library.
   Asked with cpuid, which every x86-64 processor has; AVX2 also needs the operating system to save the 256-bit registers on a
   task switch, which xgetbv tells. Elsewhere (ARM) the answer is 0. */
#define LP_CPU_AVX2 1
#define LP_CPU_BMI1 2
#define LP_CPU_BMI2 4
#define LP_CPU_LZCNT 8
#define LP_CPU_POPCNT 16
#define LP_CPU_OS_AVX 32       /* the OS saves the AVX registers */
#define LP_CPU_SLOW_PDEP 64    /* AMD Zen 1 and Zen 2 (family 17h), where pdep is microcode taking hundreds of cycles */
#define LP_CPU_X86_64 128
#if defined(__x86_64__) || defined(_M_X64)
#if defined(_MSC_VER) && !defined(__clang__)
#include <intrin.h>
static void lp_cpuid(unsigned leaf, unsigned sub, unsigned r[4]) { int x[4]; __cpuidex(x, (int)leaf, (int)sub); for (int i = 0; i < 4; i++) r[i] = (unsigned)x[i]; }
static uint64_t lp_xgetbv0(void) { return _xgetbv(0); }
#else
static void lp_cpuid(unsigned leaf, unsigned sub, unsigned r[4]) {
  __asm__ volatile("cpuid" : "=a"(r[0]), "=b"(r[1]), "=c"(r[2]), "=d"(r[3]) : "a"(leaf), "c"(sub)); }
static uint64_t lp_xgetbv0(void) { unsigned lo, hi; __asm__ volatile("xgetbv" : "=a"(lo), "=d"(hi) : "c"(0)); return ((uint64_t)hi << 32) | lo; }
#endif
static int lp_cpu_features(void) {
  unsigned r[4], v[4], f = LP_CPU_X86_64; lp_cpuid(0, 0, v); unsigned top = v[0];
  if (top < 1) return (int)f;
  lp_cpuid(1, 0, r);
  if (r[2] >> 23 & 1) f |= LP_CPU_POPCNT;
  if ((r[2] >> 27 & 1) && (r[2] >> 28 & 1) && (lp_xgetbv0() & 6) == 6) f |= LP_CPU_OS_AVX;     /* OSXSAVE, AVX, XMM and YMM state */
  unsigned family = (r[0] >> 8 & 15) + ((r[0] >> 8 & 15) == 15 ? (r[0] >> 20 & 255) : 0);
  if (v[1] == 0x68747541u && v[3] == 0x69746e65u && v[2] == 0x444d4163u && family == 0x17) f |= LP_CPU_SLOW_PDEP;   /* "AuthenticAMD" */
  if (top >= 7) { lp_cpuid(7, 0, r); if (r[1] >> 5 & 1) f |= LP_CPU_AVX2; if (r[1] >> 3 & 1) f |= LP_CPU_BMI1; if (r[1] >> 8 & 1) f |= LP_CPU_BMI2; }
  lp_cpuid(0x80000000u, 0, r);
  if (r[0] >= 0x80000001u) { lp_cpuid(0x80000001u, 0, r); if (r[2] >> 5 & 1) f |= LP_CPU_LZCNT; }
  return (int)f; }
#else
static int lp_cpu_features(void) { return 0; }
#endif

/* ---- run a function once, however many threads ask at the same time: lp_once returns only when that one run is complete */
#if defined(_WIN32)
typedef void *lp_once_t;                    /* the same layout as INIT_ONCE; declared here so that windows.h and its macros stay out */
#define LP_ONCE_INIT 0
__declspec(dllimport) int __stdcall InitOnceExecuteOnce(void *once, int(__stdcall *run)(void *, void *, void **), void *arg, void **context);
static int __stdcall lp_once_run(void *once, void *fill, void **context) { (void)once; (void)context; (*(void (**)(void))fill)(); return 1; }
static void lp_once(lp_once_t *once, void (*fill)(void)) { InitOnceExecuteOnce(once, lp_once_run, &fill, 0); }
#else
#include <pthread.h>
typedef pthread_once_t lp_once_t;
#define LP_ONCE_INIT PTHREAD_ONCE_INIT
static void lp_once(lp_once_t *once, void (*fill)(void)) { pthread_once(once, fill); }
#endif

/* ---- a spin lock around the small pool of reusable buffers, held for a few instructions at a time. The atomic exchange is what makes
   it a lock; volatile alone would not, and is here only because it is the type _InterlockedExchange takes. */
#if defined(LP_MSVC)
LP_INLINE void lp_lock(volatile long *l) { while (_InterlockedExchange(l, 1)) ; }
LP_INLINE void lp_unlock(volatile long *l) { _InterlockedExchange(l, 0); }
#else
LP_INLINE void lp_lock(volatile long *l) { while (__sync_lock_test_and_set(l, 1)) ; }
LP_INLINE void lp_unlock(volatile long *l) { __sync_lock_release(l); }
#endif
#endif
