/* Round 84b: one streaming pass over a whole ITCH 5.0 day (stdin, length-prefixed messages).
   Per stock: live set as a bitmap over that stock's add sequence numbers + Fenwick tree over the bitmap's words
   (so recency rank = live - prefix(seq) + 1, the ordc.c definition, and survivors since a checkpoint = prefix(seq at that checkpoint)).
   Globally: one open-addressing hash (linear probing, backward-shift deletion) ref -> (seq, remaining shares).
   usage: mkt itch COUNTS.tsv OUTDIR < itch_stream
          mkt ev   COUNTS.tsv OUTDIR LOC file.ev        (validation on one extracted stock) */
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef uint64_t u64; typedef uint32_t u32;
static inline u64 be(const unsigned char *p, int n) { u64 v = 0; for (int i = 0; i < n; i++) v = (v << 8) | p[i]; return v; }

/* ---- global hash */
typedef struct { u64 key; u32 seq; u32 shares; } ent_t;
#define HBITS 26
static ent_t *H; static const u64 HMASK = (1ULL << HBITS) - 1; static u64 hcnt = 0, hmax = 0;
static inline u64 hs(u64 k) { k ^= k >> 33; k *= 0xff51afd7ed558ccdULL; k ^= k >> 33; return k; }
static inline ent_t *hget(u64 k) { u64 i = hs(k) & HMASK; while (H[i].key != ~0ULL) { if (H[i].key == k) return &H[i]; i = (i + 1) & HMASK; } return NULL; }
static inline void hput(u64 k, u32 seq, u32 sh) {
    u64 i = hs(k) & HMASK; while (H[i].key != ~0ULL && H[i].key != k) i = (i + 1) & HMASK;
    if (H[i].key == ~0ULL) { hcnt++; if (hcnt > hmax) hmax = hcnt; if (hcnt * 4 > 3 * (HMASK + 1)) { fprintf(stderr, "hash too full\n"); exit(3); } }
    H[i].key = k; H[i].seq = seq; H[i].shares = sh;
}
static inline void hdel(ent_t *e) {
    u64 i = (u64)(e - H), j = i;
    hcnt--;
    for (;;) {
        j = (j + 1) & HMASK; if (H[j].key == ~0ULL) break;
        u64 home = hs(H[j].key) & HMASK;
        if (((j - home) & HMASK) >= ((j - i) & HMASK)) { H[i] = H[j]; i = j; }
    }
    H[i].key = ~0ULL;
}

/* ---- per stock */
typedef struct {
    u64 n, cap_bits; u32 seq, live, peak, end_live; u64 peak_ts; u64 *w; u32 *f; u64 nw;
    /* checkpoints: [0] K=2^14, [1] K=2^16 */
    u32 pseq[2], plive[2]; int have[2];
    u64 nck[2], nck_nz[2]; double ssurv[2]; u64 surv_num[2], surv_den[2], dbits[2], fbits[2], sumL[2];
    u64 nref, le64, le128, miss, adds, sd64, sd128;
} stk_t;
static stk_t S[65536]; static u64 expect[65536]; static int dec[65536], top[65536]; static char sym[65536][9];
static inline void fadd(stk_t *s, u64 wi, int v) { for (u64 i = wi + 1; i <= s->nw; i += i & -i) s->f[i] += v; }
static inline u64 fsum(stk_t *s, u64 nwords) { u64 r = 0; for (u64 i = nwords; i > 0; i -= i & -i) r += s->f[i]; return r; }
static inline u64 prefix(stk_t *s, u64 q) {   /* live seqs in [0, q] */
    u64 wi = q >> 6; return fsum(s, wi) + __builtin_popcountll(s->w[wi] & (((q & 63) == 63) ? ~0ULL : ((2ULL << (q & 63)) - 1)));
}
static void sinit(stk_t *s, u64 n) {
    s->cap_bits = n + 130; s->nw = (s->cap_bits >> 6) + 1; s->w = calloc(s->nw, 8); s->f = calloc(s->nw + 1, 4);
    if (!s->w || !s->f) { fprintf(stderr, "oom\n"); exit(3); }
}
static inline void bset(stk_t *s, u64 q) { s->w[q >> 6] |= 1ULL << (q & 63); fadd(s, q >> 6, 1); }
static inline void bclr(stk_t *s, u64 q) { s->w[q >> 6] &= ~(1ULL << (q & 63)); fadd(s, q >> 6, -1); }

#define HB (1 << 20)
static u32 *hist;  /* [30 + 5][HB + 1]: 10 activity deciles, 20 top stocks, 5 event types (E C X D U) market-wide */
static u64 g_live = 0, g_peak = 0, g_peak_ts = 0, n_dup_add = 0;
static FILE *curve; static u64 next_sample = 0; static u32 nlive_stocks = 0;
static const char *TY = "ECXDU";

static inline void add_order(int loc, stk_t *s, u64 ref, u32 sh, u64 ts) {
    if (!s->w) sinit(s, expect[loc] ? expect[loc] : 1024);
    s->seq++; if (s->seq >= s->cap_bits) { fprintf(stderr, "stock %d: more adds than expected\n", loc); exit(3); }
    ent_t *e = hget(ref); if (e) { n_dup_add++; }       /* should not happen in ITCH */
    hput(ref, s->seq, sh); bset(s, s->seq); s->adds++;
    if (s->live == 0) nlive_stocks++;
    s->live++; g_live++;
    if (s->live > s->peak) { s->peak = s->live; s->peak_ts = ts; }
    if (g_live > g_peak) { g_peak = g_live; g_peak_ts = ts; }
}
static inline void remove_order(stk_t *s, ent_t *e) { bclr(s, e->seq); hdel(e); s->live--; g_live--; if (s->live == 0) nlive_stocks--; }

static inline void on_event(int loc, char t, u64 ts, u64 ref, u64 new_ref, u32 sh) {
    stk_t *s = &S[loc]; s->n++;
    while (ts >= next_sample) { fprintf(curve, "%llu\t%llu\t%u\n", (unsigned long long)(next_sample / 1000000000ULL), (unsigned long long)g_live, nlive_stocks); next_sample += 60ULL * 1000000000ULL; }
    if (t == 'A' || t == 'F') add_order(loc, s, ref, sh, ts);
    else {
        ent_t *e = hget(ref);
        if (!e) s->miss++;
        else {
            if (!s->w) { fprintf(stderr, "ref without stock state\n"); exit(3); }
            u64 rank = (u64)s->live - prefix(s, e->seq) + 1;
            s->nref++; if (rank <= 64) s->le64++; if (rank <= 128) s->le128++;
            { u64 sd = (u64)s->seq - e->seq + 1; if (sd <= 64) s->sd64++; if (sd <= 128) s->sd128++; }
            u64 b = rank > HB ? HB : rank;
            hist[(u64)dec[loc] * (HB + 1) + b]++;
            if (top[loc] >= 0) hist[(u64)(10 + top[loc]) * (HB + 1) + b]++;
            hist[(u64)(30 + (strchr(TY, t) - TY)) * (HB + 1) + b]++;
            if (t == 'E' || t == 'C' || t == 'X') { if (sh >= e->shares) remove_order(s, e); else e->shares -= sh; }
            else remove_order(s, e);   /* D, U */
        }
        if (t == 'U') add_order(loc, s, new_ref, sh, ts);
    }
    for (int k = 0; k < 2; k++) {
        u64 K = k ? 65536 : 16384;
        if (s->n % K) continue;
        if (s->have[k] && s->w) {
            u64 surv = s->pseq[k] ? prefix(s, s->pseq[k]) : 0, L = s->live;
            s->nck[k]++; s->sumL[k] += L;
            if (L) { s->nck_nz[k]++; s->ssurv[k] += (double)surv / L; }
            s->surv_num[k] += surv; s->surv_den[k] += L;
            s->dbits[k] += s->plive[k] + 35 * (L - surv); s->fbits[k] += 35 * L;
        }
        s->have[k] = 1; s->pseq[k] = s->seq; s->plive[k] = s->live;
    }
}

int main(int argc, char **argv) {
    if (argc < 4) { fprintf(stderr, "usage\n"); return 2; }
    int evmode = !strcmp(argv[1], "ev");
    /* counts, deciles, top 20 */
    FILE *cf = fopen(argv[2], "r"); int loc; char sy[64]; unsigned long long c; int nst = 0; static int locs[65536];
    while (fscanf(cf, "%d\t%63[^\t]\t%llu\n", &loc, sy, &c) == 3) { expect[loc] = c; snprintf(sym[loc], 9, "%s", sy); for (char *p = sym[loc]; *p; p++) if (*p == ' ') *p = 0; locs[nst++] = loc; }
    fclose(cf);
    for (int i = 0; i < 65536; i++) top[i] = -1;
    /* sort locs by count ascending (simple insertion sort on 8.7k is fine) */
    for (int i = 1; i < nst; i++) { int x = locs[i], j = i - 1; while (j >= 0 && (expect[locs[j]] > expect[x] || (expect[locs[j]] == expect[x] && locs[j] > x))) { locs[j + 1] = locs[j]; j--; } locs[j + 1] = x; }
    for (int i = 0; i < nst; i++) dec[locs[i]] = (int)((long long)i * 10 / nst);
    for (int i = 0; i < 20 && i < nst; i++) top[locs[nst - 1 - i]] = i;
    H = malloc((HMASK + 1) * sizeof(ent_t)); memset(H, 0xff, (HMASK + 1) * sizeof(ent_t));
    hist = calloc((u64)35 * (HB + 1), 4);
    char path[4096]; snprintf(path, sizeof path, "%s/curve.tsv", argv[3]); curve = fopen(path, "w");
    u64 nmsg = 0;
    if (evmode) {
#pragma pack(push, 1)
        typedef struct { u64 ts, ref, new_ref; u32 shares, price; uint8_t type, side; } ev_t;
#pragma pack(pop)
        int L = atoi(argv[4]); FILE *f = fopen(argv[5], "rb"); ev_t e;
        while (fread(&e, sizeof e, 1, f) == 1) { nmsg++; on_event(L, e.type, e.ts, e.ref, e.new_ref, e.shares); }
    } else {
        static unsigned char buf[1 << 16]; unsigned char hdr[2];
        setvbuf(stdin, NULL, _IOFBF, 1 << 24);
        while (fread(hdr, 1, 2, stdin) == 2) {
            unsigned len = (hdr[0] << 8) | hdr[1]; if (!len) continue;
            if (fread(buf, 1, len, stdin) != len) { fprintf(stderr, "cut short\n"); break; }
            nmsg++; unsigned char t = buf[0]; int lc = (int)be(buf + 1, 2); u64 ts = be(buf + 5, 6);
            switch (t) {
                case 'A': case 'F': on_event(lc, t, ts, be(buf + 11, 8), 0, (u32)be(buf + 20, 4)); break;
                case 'E': case 'C': case 'X': on_event(lc, t, ts, be(buf + 11, 8), 0, (u32)be(buf + 19, 4)); break;
                case 'D': on_event(lc, t, ts, be(buf + 11, 8), 0, 0); break;
                case 'U': on_event(lc, t, ts, be(buf + 11, 8), be(buf + 19, 8), (u32)be(buf + 27, 4)); break;
                default: break;
            }
        }
    }
    fprintf(curve, "end\t%llu\t%u\n", (unsigned long long)g_live, nlive_stocks); fclose(curve);
    snprintf(path, sizeof path, "%s/stocks.tsv", argv[3]); FILE *o = fopen(path, "w");
    fprintf(o, "loc\tsym\tdecile\ttop\tn\tadds\tpeak\tpeak_s\tend_live\tnck14\tnz14\tssurv14\tsnum14\tsden14\tdbits14\tfbits14\tsumL14\tnck16\tnz16\tssurv16\tsnum16\tsden16\tdbits16\tfbits16\tsumL16\tnref\tle64\tle128\tmiss\tsd64\tsd128\n");
    for (int l = 0; l < 65536; l++) { stk_t *s = &S[l]; if (!s->n) continue;
        fprintf(o, "%d\t%s\t%d\t%d\t%llu\t%llu\t%u\t%.3f\t%u", l, sym[l], dec[l], top[l], (unsigned long long)s->n, (unsigned long long)s->adds, s->peak, s->peak_ts / 1e9, s->live);
        for (int k = 0; k < 2; k++) fprintf(o, "\t%llu\t%llu\t%.6f\t%llu\t%llu\t%llu\t%llu\t%llu", (unsigned long long)s->nck[k], (unsigned long long)s->nck_nz[k], s->ssurv[k], (unsigned long long)s->surv_num[k], (unsigned long long)s->surv_den[k], (unsigned long long)s->dbits[k], (unsigned long long)s->fbits[k], (unsigned long long)s->sumL[k]);
        fprintf(o, "\t%llu\t%llu\t%llu\t%llu\t%llu\t%llu\n", (unsigned long long)s->nref, (unsigned long long)s->le64, (unsigned long long)s->le128, (unsigned long long)s->miss, (unsigned long long)s->sd64, (unsigned long long)s->sd128);
    }
    fclose(o);
    snprintf(path, sizeof path, "%s/hist.bin", argv[3]); FILE *hb = fopen(path, "wb"); fwrite(hist, 4, (u64)35 * (HB + 1), hb); fclose(hb);
    snprintf(path, sizeof path, "%s/summary.txt", argv[3]); FILE *sm = fopen(path, "w");
    fprintf(sm, "messages %llu\nglobal_peak %llu\nglobal_peak_ts_s %.3f\nend_live %llu\nhash_max %llu\ndup_add %llu\n", (unsigned long long)nmsg, (unsigned long long)g_peak, g_peak_ts / 1e9, (unsigned long long)g_live, (unsigned long long)hmax, (unsigned long long)n_dup_add);
    fclose(sm);
    fprintf(stderr, "done: %llu messages, global peak %llu\n", (unsigned long long)nmsg, (unsigned long long)g_peak);
    return 0;
}
