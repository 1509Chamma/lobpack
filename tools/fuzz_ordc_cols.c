#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include "../lobpack/experimental/ordc.c"
/* the column entry point on mutated streams, and its output checked against the struct entry point on clean ones */
int main(int argc, char **argv) {
    FILE *f = fopen(argv[1], "rb"); fseek(f, 0, SEEK_END); long n = ftell(f) / 34; fseek(f, 0, SEEK_SET);
    ev_t *e = malloc(n * 34); fread(e, 34, n, f); fclose(f);
    uint64_t *S[NS]; int64_t cnt[NS]; for (int k = 0; k < NS; k++) S[k] = malloc((n + 1) * 8);
    if (ordc_transform(e, n, 100, S, cnt) < 0) { puts("transform failed"); return 1; }
    uint64_t *ts = malloc(n * 8), *ref = malloc(n * 8), *nr = malloc(n * 8); uint32_t *sh = malloc(n * 4), *px = malloc(n * 4); uint8_t *ty = malloc(n), *sd = malloc(n);
    ev_t *out = malloc(n * sizeof(ev_t));
    if (ordc_inverse_cols(n, 100, e[0].ts, (const uint64_t **)S, cnt, ts, ref, nr, sh, px, ty, sd) < 0 || ordc_inverse(n, 100, e[0].ts, (const uint64_t **)S, cnt, out) < 0) { puts("clean decode failed"); return 1; }
    long diff = 0; for (long i = 0; i < n; i++) diff += ts[i] != out[i].ts || ref[i] != out[i].ref || nr[i] != out[i].new_ref || sh[i] != out[i].shares || px[i] != out[i].price || ty[i] != out[i].type || sd[i] != out[i].side;
    srand(2); int bad = 0, ok = 0;
    for (int it = 0; it < 2000; it++) {
        uint64_t *T[NS]; int64_t c2[NS];
        for (int k = 0; k < NS; k++) { T[k] = malloc((cnt[k] + 1) * 8); memcpy(T[k], S[k], cnt[k] * 8); c2[k] = cnt[k]; }
        int m = 1 + rand() % 4;
        for (int j = 0; j < m; j++) { int k = rand() % NS; if (!c2[k]) continue; int64_t p = rand() % c2[k];
            switch (rand() % 3) { case 0: T[k][p] ^= 1ULL << (rand() % 64); break; case 1: T[k][p] = rand(); break; case 2: c2[k] = p; break; } }
        long nn = (it % 7 == 0) ? (rand() % (n + 1)) : n;       /* also wrong event counts, including multiples of the chunk size */
        if (ordc_inverse_cols(nn, 100, e[0].ts, (const uint64_t **)T, c2, ts, ref, nr, sh, px, ty, sd) < 0) bad++; else ok++;
        for (int k = 0; k < NS; k++) free(T[k]);
    }
    printf("clean: %ld rows differ from the struct path; 2000 mutated sets: %d rejected, %d decoded, no crash\n", diff, bad, ok);
    return 0;
}
