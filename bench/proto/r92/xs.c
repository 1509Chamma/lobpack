/* Round 92: one streaming pass over the ITCH 5.0 day (stdin, 2-byte length-prefixed messages), order events only (A F E C X D U).
   For each target stock, per event: ts, type, add_ts of the referenced order (0 for A/F or unknown), and for each group g:
   k_g = number of group events from other stocks since the target's previous event, last_g = ts of the group's latest event
   (from another stock when k_g > 0), and for the market group the locate of the latest other event.
   usage: xs OUTDIR < stream     writes OUTDIR/<sym>.xs (packed records) and OUTDIR/summary.txt */
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
typedef uint64_t u64; typedef uint32_t u32; typedef uint16_t u16;
static inline u64 be(const unsigned char *p, int n) { u64 v = 0; for (int i = 0; i < n; i++) v = (v << 8) | p[i]; return v; }
#define NG 7
static const char *GN[NG] = {"MKT", "QQQFAM", "QQQCON", "QQQALL", "GOOGP", "METALS", "SPYFAM"};
static int gmem[NG][20] = {
    {-1},
    {6449, 7752, 7302, 6441, 6437, 6320, -1},
    {6449, 14, 5217, 381, 3420, 3419, 2728, 4118, 1718, 1515, 6016, 5430, 5628, 85, -1},
    {6449, 7752, 7302, 6441, 6437, 6320, 14, 5217, 381, 3420, 3419, 2728, 4118, 1718, 1515, 6016, 5430, 5628, 85, -1},
    {3419, 3420, -1},
    {2, 497, 1308, 4475, 1470, 8524, 2769, 5607, -1},
    {7291, 4252, 8236, -1}};
#define NT 8
static int tloc[NT] = {6449, 2, 1, 3419, 3420, 7291, 14, 7752};
static const char *tsym[NT] = {"QQQ", "AA", "A", "GOOG", "GOOGL", "SPY", "AAPL", "TQQQ"};
static int tidx[65536]; static u32 ingrp[65536];          /* bitmask of groups (bit 0 = market, always) */
static u64 C[NG], L[NG]; static u16 Lloc;                 /* group counts, last ts; last market locate */
static u64 Cat[NT][NG]; static FILE *nxf[NT][NG]; static u32 pend[NT][NG]; static u64 hsame[2001], hdiff[2001]; static u16 prevloc; static u64 prevts; static int havep;                                    /* group count right after the target's previous event */
#pragma pack(push, 1)
typedef struct { u64 ts, add_ts; uint8_t type; u16 mloc; u32 k[NG]; u64 last[NG]; } rec_t;
#pragma pack(pop)
/* hash ref -> add ts, target stocks only */
typedef struct { u64 key, ts; } ent_t;
#define HBITS 25
static ent_t *H; static const u64 HM = (1ULL << HBITS) - 1; static u64 hcnt;
static inline u64 hs(u64 k) { k ^= k >> 33; k *= 0xff51afd7ed558ccdULL; k ^= k >> 33; return k; }
static inline ent_t *hget(u64 k) { u64 i = hs(k) & HM; while (H[i].key != ~0ULL) { if (H[i].key == k) return &H[i]; i = (i + 1) & HM; } return NULL; }
static inline void hput(u64 k, u64 ts) { u64 i = hs(k) & HM; while (H[i].key != ~0ULL && H[i].key != k) i = (i + 1) & HM;
    if (H[i].key == ~0ULL) { if (++hcnt * 4 > 3 * (HM + 1)) { fprintf(stderr, "hash full\n"); exit(3); } } H[i].key = k; H[i].ts = ts; }
static inline void hdel(ent_t *e) { u64 i = (u64)(e - H), j = i; hcnt--;
    for (;;) { j = (j + 1) & HM; if (H[j].key == ~0ULL) break; u64 h = hs(H[j].key) & HM; if (((j - h) & HM) >= ((j - i) & HM)) { H[i] = H[j]; i = j; } }
    H[i].key = ~0ULL; }
int main(int argc, char **argv) {
    if (argc < 2) return 2;
    for (int i = 0; i < 65536; i++) { tidx[i] = -1; ingrp[i] = 1; }
    for (int t = 0; t < NT; t++) tidx[tloc[t]] = t;
    for (int g = 1; g < NG; g++) for (int j = 0; gmem[g][j] >= 0; j++) ingrp[gmem[g][j]] |= 1u << g;
    H = malloc((HM + 1) * sizeof(ent_t)); memset(H, 0xff, (HM + 1) * sizeof(ent_t));
    FILE *out[NT]; char path[4096];
    for (int t = 0; t < NT; t++) { snprintf(path, sizeof path, "%s/%s.xs", argv[1], tsym[t]); out[t] = fopen(path, "wb"); setvbuf(out[t], NULL, _IOFBF, 1 << 22); }
    for (int t = 0; t < NT; t++) for (int g = 0; g < NG; g++) { snprintf(path, sizeof path, "%s/%s.nx%d", argv[1], tsym[t], g); nxf[t][g] = fopen(path, "wb"); setvbuf(nxf[t][g], NULL, _IOFBF, 1 << 20); }
    static unsigned char buf[1 << 16]; unsigned char hdr[2]; setvbuf(stdin, NULL, _IOFBF, 1 << 24);
    u64 nmsg = 0, nev = 0, nback = 0, nmiss = 0, lastts = 0;
    while (fread(hdr, 1, 2, stdin) == 2) {
        unsigned len = (hdr[0] << 8) | hdr[1]; if (!len) continue;
        if (fread(buf, 1, len, stdin) != len) { fprintf(stderr, "cut short\n"); break; }
        nmsg++; unsigned char ty = buf[0];
        if (!strchr("AFECXDU", ty) || !ty) continue;
        int lc = (int)be(buf + 1, 2); u64 ts = be(buf + 5, 6), ref = be(buf + 11, 8); nev++;
        if (ts < lastts) nback++; lastts = ts;
        int t = tidx[lc];
        if (t >= 0) {
            rec_t r; memset(&r, 0, sizeof r); r.ts = ts; r.type = ty; r.mloc = Lloc;
            if (ty == 'A' || ty == 'F') hput(ref, ts);
            else {
                ent_t *e = hget(ref);
                if (e) { r.add_ts = e->ts; if (ty == 'D' || ty == 'U') hdel(e); } else nmiss++;
                if (ty == 'U') hput(be(buf + 19, 8), ts);
            }
            for (int g = 0; g < NG; g++) { r.k[g] = (u32)(C[g] - Cat[t][g]); r.last[g] = L[g]; }
            fwrite(&r, sizeof r, 1, out[t]);
        }
        if (havep) { u64 d = ts - prevts; if (d > 2000) d = 2000; if ((int)prevloc == lc) hsame[d]++; else hdiff[d]++; }
        havep = 1; prevts = ts; prevloc = (u16)lc;
        u32 m = ingrp[lc];
        /* first group event from another stock after each pending target event: write its ts once per pending event */
        for (int tt = 0; tt < NT; tt++) if (tt != t) for (int g = 0; g < NG; g++) if ((m >> g & 1) && pend[tt][g]) { for (u32 q = 0; q < pend[tt][g]; q++) fwrite(&ts, 8, 1, nxf[tt][g]); pend[tt][g] = 0; }
        if (t >= 0) for (int g = 0; g < NG; g++) pend[t][g]++;
        for (int g = 0; g < NG; g++) if (m >> g & 1) { C[g]++; L[g] = ts; }
        Lloc = (u16)lc;
        if (t >= 0) for (int g = 0; g < NG; g++) Cat[t][g] = C[g];
    }
    for (int t = 0; t < NT; t++) { fclose(out[t]); for (int g = 0; g < NG; g++) { u64 big = ~0ULL; for (u32 q = 0; q < pend[t][g]; q++) fwrite(&big, 8, 1, nxf[t][g]); fclose(nxf[t][g]); } }
    snprintf(path, sizeof path, "%s/gaphist.tsv", argv[1]); FILE *gh = fopen(path, "w"); fprintf(gh, "gap_ns\tsame_stock\tdiff_stock\n");
    for (int d = 0; d <= 2000; d++) fprintf(gh, "%d\t%llu\t%llu\n", d, (unsigned long long)hsame[d], (unsigned long long)hdiff[d]); fclose(gh);
    snprintf(path, sizeof path, "%s/summary.txt", argv[1]); FILE *s = fopen(path, "w");
    fprintf(s, "messages %llu\norder_events %llu\nts_backwards %llu\nref_miss %llu\nhash_left %llu\nrecord_bytes %zu\n", (unsigned long long)nmsg,
            (unsigned long long)nev, (unsigned long long)nback, (unsigned long long)nmiss, (unsigned long long)hcnt, sizeof(rec_t));
    for (int g = 0; g < NG; g++) fprintf(s, "group %s events %llu\n", GN[g], (unsigned long long)C[g]);
    fclose(s); return 0;
}
