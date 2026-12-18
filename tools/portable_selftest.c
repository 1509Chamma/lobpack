/* Checks that the plain C helpers in lobpack/portable.h, which MSVC and other compilers use, give the same values as the GCC and
   Clang builtins and 128-bit integers they stand in for, on edge cases and random numbers. Run tools/portable_selftest.sh: it
   compiles this file twice (once with LOBPACK_GENERIC, as side G; once without, as side N) and a third time as the driver. */
#include <stdio.h>
#include <stdint.h>
#ifdef SIDE
#include "../lobpack/portable.h"
#define CAT_(a, b) a##_##b
#define CAT(a, b) CAT_(a, b)
#define F(n) CAT(n, SIDE)
int64_t F(dollars)(int64_t a, int64_t b) { return lp_dollars(a, b); }
int F(prod)(int64_t a, int64_t b, int64_t c, int64_t d, int64_t e, int64_t f, uint64_t *lo) {
    /* the writer's same-dollar test: |a*b - c*d| against e*f, and whether a*b reaches 2^62 */
    lp_u128 x = lp_mul_s64(a, b), y = lp_mul_s64(c, d), t = lp_mul_s64(e, f);
    lp_u128 df = lp_u128_gt(x, y) ? lp_u128_sub(x, y) : lp_u128_sub(y, x);
    *lo = lp_u128_lo(df) ^ lp_u128_lo(x) * 3; return lp_u128_gt(df, t) * 4 + lp_u128_ge_2_62(x) * 2 + lp_u128_gt(x, y); }
void F(bits)(uint64_t x, uint64_t *o) {     /* x is never 0 */
    o[0] = lp_clz64(x); o[1] = lp_ctz64(x); o[2] = lp_popcount64(x); o[3] = lp_bswap64(x); o[4] = lp_clz32((uint32_t)x | 1);
    o[5] = lp_bzhi(x, (unsigned)(x % 70)); o[6] = (uint64_t)lp_cmov((int64_t)(x & 2), 7, 9); }
#else
#define DECL(s) int64_t dollars_##s(int64_t, int64_t); int prod_##s(int64_t, int64_t, int64_t, int64_t, int64_t, int64_t, uint64_t *); \
    void bits_##s(uint64_t, uint64_t *);
DECL(G) DECL(N)
static uint64_t st = 88172645463325252ull;
static uint64_t rnd(void) { st ^= st << 13; st ^= st >> 7; st ^= st << 17; return st; }
static int64_t pick(void) {
    static const int64_t edge[] = {0, 1, -1, INT64_MAX, INT64_MIN, INT64_MIN + 1, 5000000000ll, -5000000000ll, 10000000000ll, 4999999999ll, 9};
    switch (rnd() % 6) {
        case 0: return (int64_t)rnd();
        case 1: return -(int64_t)(rnd() >> (rnd() % 64));
        case 2: return edge[rnd() % (sizeof edge / sizeof edge[0])];
        default: return (int64_t)(rnd() >> (1 + rnd() % 62)); } }
int main(void) {
    long bad = 0, n = 5000000;
    for (long i = 0; i < n; i++) {
        int64_t a = pick(), b = pick(), c = pick(), d = pick(), e = pick(), f = pick(); uint64_t l1, l2, o1[7], o2[7];
        if (dollars_G(a, b) != dollars_N(a, b) && bad++ < 5) printf("lp_dollars(%lld, %lld) differs\n", (long long)a, (long long)b);
        if ((prod_G(a, b, c, d, e, f, &l1) != prod_N(a, b, c, d, e, f, &l2) || l1 != l2) && bad++ < 5) printf("128-bit products differ\n");
        uint64_t x = (uint64_t)a | 1ull << (rnd() % 64); bits_G(x, o1); bits_N(x, o2);
        for (int k = 0; k < 7; k++) if (o1[k] != o2[k] && bad++ < 5) printf("bit helper %d differs at %llx\n", k, (unsigned long long)x); }
    printf("%ld cases, %ld differences\n", n, bad); return bad != 0; }
#endif
