/* Book-aware per-order codec, C port of bench/proto/ordc.py (the executable spec): the event table <-> 16 integer streams.
   Streams, in order: type gap a_side a_price a_shares a_ref which esc_ref full shares match c_flag c_price u_ref u_shares u_price.
   Age rank of an order (which, 1 = newest live order) comes from a Fenwick tree over add sequence numbers; refs are found with
   an open-addressing hash table (linear probing, backward-shift deletion). The inverse checks every index it reads and
   returns -1 on damaged input instead of reading out of bounds. */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "../portable.h"
#ifndef LOBPACK_BUILD
#define LOBPACK_BUILD 0
#endif
/* pdep finds the k-th set bit in one instruction, except on AMD Zen 1 and Zen 2, where it is slow microcode. A build for those
   (-march=native there) leaves it out; the x86-64-v3 copy, which runs on any processor with BMI2, keeps it and lobpack/_cpu.py
   turns it off through ordc_use_pdep on those two. The answer is the same either way. */
#if defined(LP_BMI2) && !defined(__znver1__) && !defined(__znver2__)
#define LP_ORDC_PDEP 1
static int ordc_pdep = 1;
LP_EXPORT void ordc_use_pdep(int on) { ordc_pdep = on != 0; }
#else
LP_EXPORT void ordc_use_pdep(int on) { (void)on; }
#endif
/* how this copy was built, for lobpack.cpu_features(): bits 0-3 the kind setup.py gave (0 baseline, 1 x86-64-v3, 2 native),
   bit 4 BMI2 instructions, bit 5 pdep in use */
LP_EXPORT int ordc_build(void) {
  int b = LOBPACK_BUILD;
#ifdef LP_BMI2
  b |= 16;
#endif
#ifdef LP_ORDC_PDEP
  b |= ordc_pdep ? 32 : 0;
#endif
  return b; }

#pragma pack(push, 1)
typedef struct { uint64_t ts, ref, new_ref; uint32_t shares, price; uint8_t type, side; } ev_t;
#pragma pack(pop)

enum { S_TYPE, S_GAP, S_ASIDE, S_APRICE, S_ASHARES, S_AREF, S_WHICH, S_ESCREF, S_FULL, S_SHARES, S_MATCH, S_CFLAG, S_CPRICE, S_UREF, S_USHARES, S_UPRICE, NS };
static const char TYPES[] = "AFECXDU";

static inline uint64_t zz(int64_t x) { return ((uint64_t)x << 1) ^ (uint64_t)(x >> 63); }
static inline int64_t uz(uint64_t u) { return (int64_t)((u >> 1) ^ (0 - (u & 1))); }

/* ---- Fenwick tree over sequence numbers 1..n */
typedef struct { int64_t n, lg; int32_t *t; } fen_t;
static void fen_init(fen_t *f, int64_t n) { f->n = n; f->t = calloc(n + 1, sizeof(int32_t)); f->lg = 1; while ((f->lg << 1) <= n) f->lg <<= 1; }
static inline void fen_add(fen_t *f, int64_t i, int v) { for (; i <= f->n; i += i & -i) f->t[i] += v; }
static inline int64_t fen_sum(fen_t *f, int64_t i) { int64_t s = 0; for (; i > 0; i -= i & -i) s += f->t[i]; return s; }
static inline int64_t fen_kth(fen_t *f, int64_t k) {          /* smallest i with prefix sum >= k (k >= 1) */
    int64_t pos = 0;
    for (int64_t b = f->lg; b; b >>= 1) if (pos + b <= f->n && f->t[pos + b] < k) { pos += b; k -= f->t[pos]; }
    return pos + 1;
}

/* ---- live set as a two-level bitmap over sequence numbers: rank counted from the newest end, so the common case (a recent
   order) touches one or two words */
typedef struct { int64_t nw, nb; uint64_t *w; int32_t *c; } bm_t;      /* c: live count per block of 64 words (4096 seqs) */
static void bm_init(bm_t *b, int64_t n) { b->nw = (n >> 6) + 2; b->nb = (b->nw >> 6) + 2; b->w = calloc(b->nw, 8); b->c = calloc(b->nb, 4); }
static inline void bm_set(bm_t *b, int64_t s) { b->w[s >> 6] |= 1ULL << (s & 63); b->c[s >> 12]++; }
static inline void bm_clr(bm_t *b, int64_t s) { b->w[s >> 6] &= ~(1ULL << (s & 63)); b->c[s >> 12]--; }
static inline int64_t bm_above(bm_t *b, int64_t s, int64_t top) {     /* live seqs in (s, top] */
    int64_t r = 0, wi = s >> 6, wt = top >> 6;
    if (wi == wt) return lp_popcount64(b->w[wi] & (~0ULL << (s & 63) << 1) & (((top & 63) == 63) ? ~0ULL : ((2ULL << (top & 63)) - 1)));
    r += lp_popcount64(b->w[wi] & ((s & 63) == 63 ? 0 : (~0ULL << ((s & 63) + 1))));
    int64_t w = wi + 1;
    while (w < wt && (w & 63)) r += lp_popcount64(b->w[w++]);
    while (w + 64 <= wt) { r += b->c[w >> 6]; w += 64; }
    while (w < wt) r += lp_popcount64(b->w[w++]);
    r += lp_popcount64(b->w[wt] & (((top & 63) == 63) ? ~0ULL : ((2ULL << (top & 63)) - 1)));
    return r;
}
static inline int64_t bm_kth_newest(bm_t *b, int64_t k, int64_t top) { /* the k-th live seq counting down from top (k >= 1), -1 if none */
    if (k < 1) return -1;
    int64_t w = top >> 6; uint64_t x = b->w[w] & (((top & 63) == 63) ? ~0ULL : ((2ULL << (top & 63)) - 1));
#if defined(LP_ORDC_PDEP)
    if (ordc_pdep && w >= 1) {      /* the two newest words at once, picked without a branch (they hold the order in 84% of lookups) */
        uint64_t x1 = b->w[w - 1]; int64_t c0 = lp_popcount64(x), c1 = c0 + lp_popcount64(x1);
        if (k <= c1) { int64_t i = k > c0; uint64_t y = i ? x1 : x; int64_t kk = k - (i ? c0 : 0);
            return ((w - i) << 6) + lp_ctz64(_pdep_u64(1ULL << (lp_popcount64(y) - kk), y)); }
        k -= c1; w -= 1; x = 0;      /* falls into the loop below with both words used up (x = 0 counts nothing) */
    }
#endif
    for (;;) {
        int pc = lp_popcount64(x);
        if (pc >= k) {
#if defined(LP_ORDC_PDEP)
            if (ordc_pdep) return (w << 6) + lp_ctz64(_pdep_u64(1ULL << (pc - k), x));      /* the (pc-k+1)-th lowest set bit */
#endif
            for (int i = 1; i < k; i++) x &= ~(1ULL << (63 - lp_clz64(x))); return (w << 6) + 63 - lp_clz64(x);
        }
        k -= pc; if (--w < 0) return -1;
        while ((w & 63) == 63 && w >= 63 && b->c[w >> 6] < k) { k -= b->c[w >> 6]; w -= 64; if (w < 0) return -1; }
        x = b->w[w];
    }
}

/* ---- hash table ref -> slot */
typedef struct { uint64_t cap, mask, cnt; uint64_t *key; int32_t *val; } ht_t;   /* val -1 = empty */
/* The table grows with the live orders instead of being sized for every order of the file; on QQQ it stays a few
   hundred KB (in cache) instead of 96 MB. Same lookups, same answers. */
static void ht_init(ht_t *h, int64_t n) { (void)n; uint64_t c = 1024; h->cap = c; h->mask = c - 1; h->cnt = 0; h->key = malloc(c * 8); h->val = malloc(c * 4); memset(h->val, 0xff, c * 4); }
static inline uint64_t hs(uint64_t k) { k ^= k >> 33; k *= 0xff51afd7ed558ccdULL; k ^= k >> 33; return k; }
static inline int32_t ht_get(ht_t *h, uint64_t k) { uint64_t i = hs(k) & h->mask; while (h->val[i] >= 0) { if (h->key[i] == k) return h->val[i]; i = (i + 1) & h->mask; } return -1; }
static void ht_grow(ht_t *h) {
    uint64_t oc = h->cap, *ok = h->key; int32_t *ov = h->val; uint64_t c = oc * 2;
    h->cap = c; h->mask = c - 1; h->key = malloc(c * 8); h->val = malloc(c * 4); memset(h->val, 0xff, c * 4);
    for (uint64_t j = 0; j < oc; j++) if (ov[j] >= 0) { uint64_t i = hs(ok[j]) & h->mask; while (h->val[i] >= 0) i = (i + 1) & h->mask; h->key[i] = ok[j]; h->val[i] = ov[j]; }
    free(ok); free(ov);
}
static inline void ht_put(ht_t *h, uint64_t k, int32_t v) {
    uint64_t i = hs(k) & h->mask; while (h->val[i] >= 0 && h->key[i] != k) i = (i + 1) & h->mask;
    if (h->val[i] < 0) { if (2 * (h->cnt + 1) > h->cap) { ht_grow(h); ht_put(h, k, v); return; } h->cnt++; }
    h->key[i] = k; h->val[i] = v; }
static inline void ht_del(ht_t *h, uint64_t k) {
    uint64_t i = hs(k) & h->mask; while (h->val[i] >= 0 && h->key[i] != k) i = (i + 1) & h->mask;
    if (h->val[i] < 0) return;
    h->cnt--; uint64_t j = i;
    for (;;) {                                                   /* backward-shift deletion */
        j = (j + 1) & h->mask; if (h->val[j] < 0) break;
        uint64_t home = hs(h->key[j]) & h->mask;
        if (((j - home) & h->mask) >= ((j - i) & h->mask)) { h->key[i] = h->key[j]; h->val[i] = h->val[j]; i = j; }
    }
    h->val[i] = -1;
}

typedef struct { uint64_t ref; int32_t shares; uint32_t price; } ord_t;   /* per add sequence number (16 bytes; the index is the seq) */

LP_EXPORT int64_t ordc_transform(const ev_t *e, int64_t n, uint64_t g, uint64_t **S, int64_t *cnt) {
    for (int k = 0; k < NS; k++) cnt[k] = 0;
    int TIX[256]; for (int i = 0; i < 256; i++) TIX[i] = -1; for (int i = 0; TYPES[i]; i++) TIX[(uint8_t)TYPES[i]] = i;      /* no strchr per event */
#define DIVG(v) (g == 1 ? (v) : (v) / g)
    bm_t f; bm_init(&f, n + 2); ht_t h; ht_init(&h, n); ord_t *o = malloc((n + 1) * sizeof(ord_t));
    int64_t seq = 0, live = 0; int64_t last_px[256]; int has_px[256] = {0}; int64_t prev_ref = 0, prev_match = 0, prev_ts = n ? (int64_t)e[0].ts : 0;
#define PUT(k, v) (S[k][cnt[k]++] = (uint64_t)(v))
    for (int64_t i = 0; i < n; i++) {
        const ev_t *x = &e[i]; int ti = TIX[(uint8_t)x->type];
        if (ti < 0) { free(f.w); free(f.c); free(h.key); free(h.val); free(o); return -1; }
        PUT(S_TYPE, ti); PUT(S_GAP, zz((int64_t)x->ts - prev_ts)); prev_ts = (int64_t)x->ts;
        if (x->type == 'A' || x->type == 'F') {
            int64_t p = (int64_t)DIVG(x->price);
            PUT(S_ASIDE, x->side); PUT(S_APRICE, zz(p - (has_px[x->side] ? last_px[x->side] : 0))); last_px[x->side] = p; has_px[x->side] = 1;
            PUT(S_ASHARES, x->shares); PUT(S_AREF, zz((int64_t)x->ref - prev_ref)); prev_ref = (int64_t)x->ref;
            seq++; o[seq] = (ord_t){x->ref, (int32_t)x->shares, x->price}; ht_put(&h, x->ref, (int32_t)seq); bm_set(&f, seq); live++;
            continue;
        }
        int32_t s = ht_get(&h, x->ref); ord_t *q = s > 0 ? &o[s] : NULL;
        if (!q) { PUT(S_WHICH, 0); PUT(S_ESCREF, x->ref); }
        else PUT(S_WHICH, 1 + bm_above(&f, q - o, seq));
        if (x->type == 'E' || x->type == 'C' || x->type == 'X') {
            int full = q && (int64_t)x->shares == (int64_t)q->shares; PUT(S_FULL, full);
            if (!full) PUT(S_SHARES, x->shares);
            if (x->type != 'X') { PUT(S_MATCH, zz((int64_t)x->new_ref - prev_match)); prev_match = (int64_t)x->new_ref; }
            if (x->type == 'C') { PUT(S_CFLAG, x->side); int64_t base = q ? (int64_t)DIVG(q->price) : 0; PUT(S_CPRICE, zz((int64_t)DIVG(x->price) - base)); }
            if (q) { q->shares -= x->shares; if (q->shares <= 0) { bm_clr(&f, q - o); live--; ht_del(&h, x->ref); } }
        } else if (x->type == 'D') {
            if (q) { bm_clr(&f, q - o); live--; ht_del(&h, x->ref); }
        } else {                                                 /* U */
            int64_t base = q ? (int64_t)DIVG(q->price) : 0;
            PUT(S_UREF, zz((int64_t)x->new_ref - prev_ref)); prev_ref = (int64_t)x->new_ref; PUT(S_USHARES, x->shares); PUT(S_UPRICE, zz((int64_t)DIVG(x->price) - base));
            if (q) { bm_clr(&f, q - o); live--; ht_del(&h, x->ref); }
            seq++; o[seq] = (ord_t){x->new_ref, (int32_t)x->shares, x->price}; ht_put(&h, x->new_ref, (int32_t)seq); bm_set(&f, seq); live++;
        }
    }
    free(f.w); free(f.c); free(h.key); free(h.val); free(o); return 0;
}

typedef struct { uint64_t *ts, *ref, *new_ref; uint32_t *shares, *price; uint8_t *type, *side; } cols_t;
#define CH 2048
static void flush_cols(const ev_t *b, int64_t m, int64_t at, const cols_t *c) {
    for (int64_t j = 0; j < m; j++) { const ev_t *x = &b[j]; int64_t k = at + j;
        c->ts[k] = x->ts; c->ref[k] = x->ref; c->new_ref[k] = x->new_ref; c->shares[k] = x->shares; c->price[k] = x->price; c->type[k] = x->type; c->side[k] = x->side; }
}
/* out != NULL: events into the array of structs; cols != NULL: into seven column arrays, through a small buffer that stays in cache */
static int64_t inv_core(int64_t n, uint64_t g, uint64_t first, const uint64_t **S, const int64_t *cnt, ev_t *out, const cols_t *cols) {
    int64_t pos[NS] = {0}; int rc = 0; ev_t buf[CH];
#define GET(k, v) do { if (pos[k] >= cnt[k]) { rc = -1; goto done; } (v) = S[k][pos[k]++]; } while (0)
    bm_t f; bm_init(&f, n + 2); int32_t *slot = malloc((n + 2) * sizeof(int32_t)); int64_t cap = 1024, nfree = 0, used = 0;
    ord_t *o = malloc(cap * sizeof(ord_t)); int32_t *fr = malloc(cap * sizeof(int32_t));
    int64_t seq = 0, live = 0; uint64_t last_px[256] = {0}; uint64_t prev_ref = 0, prev_match = 0, ts = first;   /* unsigned: damaged input wraps instead of overflowing */
    for (int64_t i = 0; i < n; i++) {
        if (cols && i && (i % CH) == 0) flush_cols(buf, CH, i - CH, cols);
        uint64_t u, v; ev_t *x = cols ? &buf[i % CH] : &out[i]; x->ref = x->new_ref = 0; x->shares = x->price = 0; x->side = 0;
        GET(S_TYPE, u); if (u > 6) { rc = -1; goto done; } x->type = TYPES[u];
        GET(S_GAP, u); ts += (uint64_t)uz(u); x->ts = ts;
        if (x->type == 'A' || x->type == 'F') {
            GET(S_ASIDE, u); if (u > 255) { rc = -1; goto done; } x->side = (uint8_t)u;
            GET(S_APRICE, v); uint64_t p = last_px[x->side] + (uint64_t)uz(v); last_px[x->side] = p; x->price = (uint32_t)(p * g);
            GET(S_ASHARES, u); x->shares = (uint32_t)u; GET(S_AREF, u); prev_ref += (uint64_t)uz(u); x->ref = prev_ref;
            seq++; { int32_t sl; if (nfree) sl = fr[--nfree]; else { if (used == cap) { cap *= 2; o = realloc(o, cap * sizeof(ord_t)); fr = realloc(fr, cap * sizeof(int32_t)); } sl = (int32_t)used++; }
              slot[seq] = sl; o[sl] = (ord_t){x->ref, (int32_t)x->shares, (uint32_t)p}; } bm_set(&f, seq); live++;      /* price kept in units of g: no division later */
            continue;
        }
        ord_t *q = NULL; int64_t qs = 0; GET(S_WHICH, u);
        if (u == 0) { GET(S_ESCREF, v); x->ref = v; }
        else { if (u > (uint64_t)live) { rc = -1; goto done; } int64_t sq = bm_kth_newest(&f, (int64_t)u, seq); if (sq < 1) { rc = -1; goto done; } qs = sq; q = &o[slot[sq]]; x->ref = q->ref; }
        if (x->type == 'E' || x->type == 'C' || x->type == 'X') {
            GET(S_FULL, u); if (u && !q) { rc = -1; goto done; }
            if (u) x->shares = (uint32_t)q->shares; else { GET(S_SHARES, v); x->shares = (uint32_t)v; }
            if (x->type != 'X') { GET(S_MATCH, v); prev_match += (uint64_t)uz(v); x->new_ref = prev_match; }
            if (x->type == 'C') { GET(S_CFLAG, v); x->side = (uint8_t)v; GET(S_CPRICE, v); uint64_t base = q ? q->price : 0; x->price = (uint32_t)((base + (uint64_t)uz(v)) * g); }
            if (q) { q->shares = (int32_t)((uint32_t)q->shares - x->shares); if (q->shares <= 0) { { bm_clr(&f, qs); fr[nfree++] = slot[qs]; }; live--; } }
        } else if (x->type == 'D') {
            if (q) { { bm_clr(&f, qs); fr[nfree++] = slot[qs]; }; live--; }
        } else {
            uint64_t base = q ? q->price : 0;
            GET(S_UREF, v); prev_ref += (uint64_t)uz(v); x->new_ref = prev_ref; GET(S_USHARES, v); x->shares = (uint32_t)v;
            GET(S_UPRICE, v); uint64_t up = base + (uint64_t)uz(v); x->price = (uint32_t)(up * g);
            if (q) { { bm_clr(&f, qs); fr[nfree++] = slot[qs]; }; live--; }
            seq++; { int32_t sl; if (nfree) sl = fr[--nfree]; else { if (used == cap) { cap *= 2; o = realloc(o, cap * sizeof(ord_t)); fr = realloc(fr, cap * sizeof(int32_t)); } sl = (int32_t)used++; }
              slot[seq] = sl; o[sl] = (ord_t){x->new_ref, (int32_t)x->shares, (uint32_t)up}; } bm_set(&f, seq); live++;
        }
    }
    for (int k = 0; k < NS; k++) if (pos[k] != cnt[k]) { rc = -1; break; }
    if (cols && rc == 0 && n > 0) { int64_t m = n % CH ? n % CH : CH; flush_cols(buf, m, n - m, cols); }
done:
    free(f.w); free(f.c); free(o); free(fr); free(slot); return rc;
}
/* event i goes to row i - o0 of the columns; events before o0 are replayed but not written (a range read starts at a checkpoint
   before its first event) */
#define PUTC(i) do { if (all || (i) >= o0) { int64_t k_ = (i) - o0; cols->ts[k_] = x->ts; cols->ref[k_] = x->ref; cols->new_ref[k_] = x->new_ref; cols->shares[k_] = x->shares; cols->price[k_] = x->price; cols->type[k_] = x->type; cols->side[k_] = x->side; } } while (0)
/* straight into the seven columns: no event buffer */
/* Checkpoints: the replay state at event i0 = stream positions, running sums and the live orders in arrival order (their
   ranks depend only on that order). A reader with two threads replays [0, i0) and [i0, n) at once; the first half must end at exactly
   the checkpoint's stream positions and live count, so a checkpoint that does not match the file is reported as damage. */
typedef struct { int64_t pos[NS]; uint64_t ts, prev_ref, prev_match, last_px[256]; int64_t L; uint64_t *ref; int32_t *shares; uint32_t *price; } ck_t;
/* Marks for the writer of the index (ordc_marks): stream positions and live counts at every page boundary, and the full state at
   every multiple of K, all in one replay instead of one replay call per page. */
typedef struct { int64_t P, K, nck, next; int64_t *pos, *live; ck_t *cks; } mk_t;
/* the state into c: the live orders in arrival order (increasing sequence number), found a bitmap word at a time */
static int ck_fill(ck_t *c, const int64_t *pos, uint64_t ts, uint64_t prev_ref, uint64_t prev_match, const uint64_t *last_px, int64_t live,
                   int64_t seq, const bm_t *f, const ord_t *o, const int32_t *slot) {
    for (int k = 0; k < NS; k++) c->pos[k] = pos[k];
    c->ts = ts; c->prev_ref = prev_ref; c->prev_match = prev_match; memcpy(c->last_px, last_px, sizeof c->last_px);
    c->ref = malloc(8 * (live + 1)); c->shares = malloc(4 * (live + 1)); c->price = malloc(4 * (live + 1)); c->L = 0;
    if (!c->ref || !c->shares || !c->price) return -1;
    int64_t Lc = 0;
    for (int64_t w = 0; w <= (seq >> 6); w++) for (uint64_t x = f->w[w]; x; x &= x - 1) {
        int64_t s2 = (w << 6) + lp_ctz64(x); if (s2 < 1 || s2 > seq || Lc >= live) return -1;
        const ord_t *q = &o[slot[s2]]; c->ref[Lc] = q->ref; c->shares[Lc] = q->shares; c->price[Lc] = q->price; Lc++; }
    c->L = Lc; return Lc == live ? 0 : -1;
}
/* all = 1: every event is written (o0 <= i0); a constant at each call, so the whole-file replay has no per-event test */
LP_INLINE int64_t seg_body(int64_t n, uint64_t g, uint64_t first, const uint64_t **S, const int64_t *cnt,
                        const cols_t *cols, int64_t o0, const int all, int64_t i0, int64_t i1, const ck_t *ck, ck_t *ck_out, const ck_t *ck_expect,
                        mk_t *mk) {
    int64_t pos[NS] = {0}; int rc = 0; if (i0 < 0 || i1 > n || i0 > i1) return -1; if (ck) for (int k = 0; k < NS; k++) { if (ck->pos[k] < 0 || ck->pos[k] > cnt[k]) return -1; pos[k] = ck->pos[k]; }
    if (ck && (ck->L < 0 || ck->L > n)) return -1;
#define GET(k, v) do { if (pos[k] >= cnt[k]) { rc = -1; goto done; } (v) = S[k][pos[k]++]; } while (0)
    /* sequence numbers count the checkpoint's live orders and then the orders added in [i0, i1): a segment's tables are sized
       by the segment, not by the whole file */
    int64_t nseq = (ck ? ck->L : 0) + (i1 - i0) + 2;
    bm_t f; bm_init(&f, nseq); int32_t *slot = malloc(nseq * sizeof(int32_t)); int64_t cap = 1024, nfree = 0, used = 0;
    ord_t *o = malloc(cap * sizeof(ord_t)); int32_t *fr = malloc(cap * sizeof(int32_t));
    int64_t seq = 0, live = 0; uint64_t last_px[256] = {0}; uint64_t prev_ref = 0, prev_match = 0, ts = first;
    if (ck) {
        ts = ck->ts; prev_ref = ck->prev_ref; prev_match = ck->prev_match; memcpy(last_px, ck->last_px, sizeof last_px);
        for (int64_t j = 0; j < ck->L; j++) { if (used == cap) { cap *= 2; o = realloc(o, cap * sizeof(ord_t)); fr = realloc(fr, cap * sizeof(int32_t)); }
            seq++; slot[seq] = (int32_t)used; o[used++] = (ord_t){ck->ref[j], ck->shares[j], ck->price[j]}; bm_set(&f, seq); live++; } }   /* unsigned: damaged input wraps instead of overflowing */
    for (int64_t i = i0; i < i1; i++) {
        if (mk && i == mk->next) {      /* a page boundary (never event i0): positions and live count, and the state every K events */
            int64_t b = i / mk->P; for (int k = 0; k < NS; k++) mk->pos[b * NS + k] = pos[k]; mk->live[b - 1] = live; mk->next += mk->P;
            if (i % mk->K == 0 && i / mk->K - 1 < mk->nck && ck_fill(&mk->cks[i / mk->K - 1], pos, ts, prev_ref, prev_match, last_px, live, seq, &f, o, slot)) { rc = -1; goto done; } }
        uint64_t u, v; ev_t xe; ev_t *x = &xe; x->ref = x->new_ref = 0; x->shares = x->price = 0; x->side = 0;      /* a local: the compiler keeps it in registers */
        GET(S_TYPE, u); if (u > 6) { rc = -1; goto done; } x->type = TYPES[u];
        GET(S_GAP, u); ts += (uint64_t)uz(u); x->ts = ts;
        if (x->type == 'A' || x->type == 'F') {
            GET(S_ASIDE, u); if (u > 255) { rc = -1; goto done; } x->side = (uint8_t)u;
            GET(S_APRICE, v); uint64_t p = last_px[x->side] + (uint64_t)uz(v); last_px[x->side] = p; x->price = (uint32_t)(p * g);
            GET(S_ASHARES, u); x->shares = (uint32_t)u; GET(S_AREF, u); prev_ref += (uint64_t)uz(u); x->ref = prev_ref;
            seq++; { int32_t sl; if (nfree) sl = fr[--nfree]; else { if (used == cap) { cap *= 2; o = realloc(o, cap * sizeof(ord_t)); fr = realloc(fr, cap * sizeof(int32_t)); } sl = (int32_t)used++; }
              slot[seq] = sl; o[sl] = (ord_t){x->ref, (int32_t)x->shares, (uint32_t)p}; } bm_set(&f, seq); live++;      /* price kept in units of g: no division later */
            PUTC(i); continue;
        }
        ord_t *q = NULL; int64_t qs = 0; GET(S_WHICH, u);
        if (u == 0) { GET(S_ESCREF, v); x->ref = v; }
        else { if (u > (uint64_t)live) { rc = -1; goto done; } int64_t sq = bm_kth_newest(&f, (int64_t)u, seq); if (sq < 1) { rc = -1; goto done; } qs = sq; q = &o[slot[sq]]; x->ref = q->ref; }
        if (x->type == 'E' || x->type == 'C' || x->type == 'X') {
            GET(S_FULL, u); if (u && !q) { rc = -1; goto done; }
            if (u) x->shares = (uint32_t)q->shares; else { GET(S_SHARES, v); x->shares = (uint32_t)v; }
            if (x->type != 'X') { GET(S_MATCH, v); prev_match += (uint64_t)uz(v); x->new_ref = prev_match; }
            if (x->type == 'C') { GET(S_CFLAG, v); x->side = (uint8_t)v; GET(S_CPRICE, v); uint64_t base = q ? q->price : 0; x->price = (uint32_t)((base + (uint64_t)uz(v)) * g); }
            if (q) { q->shares = (int32_t)((uint32_t)q->shares - x->shares); if (q->shares <= 0) { { bm_clr(&f, qs); fr[nfree++] = slot[qs]; }; live--; } }
        } else if (x->type == 'D') {
            if (q) { { bm_clr(&f, qs); fr[nfree++] = slot[qs]; }; live--; }
        } else {
            uint64_t base = q ? q->price : 0;
            GET(S_UREF, v); prev_ref += (uint64_t)uz(v); x->new_ref = prev_ref; GET(S_USHARES, v); x->shares = (uint32_t)v;
            GET(S_UPRICE, v); uint64_t up = base + (uint64_t)uz(v); x->price = (uint32_t)(up * g);
            if (q) { { bm_clr(&f, qs); fr[nfree++] = slot[qs]; }; live--; }
            seq++; { int32_t sl; if (nfree) sl = fr[--nfree]; else { if (used == cap) { cap *= 2; o = realloc(o, cap * sizeof(ord_t)); fr = realloc(fr, cap * sizeof(int32_t)); } sl = (int32_t)used++; }
              slot[seq] = sl; o[sl] = (ord_t){x->new_ref, (int32_t)x->shares, (uint32_t)up}; } bm_set(&f, seq); live++;
        }
        PUTC(i);
    }
    if (ck_out && ck_fill(ck_out, pos, ts, prev_ref, prev_match, last_px, live, seq, &f, o, slot)) rc = -1;
    if (ck_expect) { for (int k = 0; k < NS; k++) if (pos[k] != ck_expect->pos[k]) rc = -1;
        if (live != ck_expect->L || ts != ck_expect->ts || prev_ref != ck_expect->prev_ref || prev_match != ck_expect->prev_match) rc = -1;
        if (memcmp(last_px, ck_expect->last_px, sizeof last_px)) rc = -1;
        if (!rc) { int64_t j = 0;      /* the live orders themselves, in arrival order: a checkpoint that differs in any way is damage */
            for (int64_t w = 0; w <= (seq >> 6) && !rc; w++) for (uint64_t x = f.w[w]; x && !rc; x &= x - 1) {      /* a bitmap word at a time */
                int64_t s2 = (w << 6) + lp_ctz64(x); if (s2 < 1 || s2 > seq) { rc = -1; break; } ord_t *q2 = &o[slot[s2]];
                if (j >= ck_expect->L || q2->ref != ck_expect->ref[j] || q2->shares != ck_expect->shares[j] || q2->price != ck_expect->price[j]) rc = -1; j++; }
            if (j != ck_expect->L) rc = -1; } }
    if (i1 == n) { for (int k = 0; k < NS; k++) if (pos[k] != cnt[k]) { rc = -1; break; } }
done:
    free(f.w); free(f.c); free(o); free(fr); free(slot); return rc;
}
static int64_t seg_core(int64_t n, uint64_t g, uint64_t first, const uint64_t **S, const int64_t *cnt, const cols_t *cols, int64_t o0,
                        int64_t i0, int64_t i1, const ck_t *ck, ck_t *ck_out, const ck_t *ck_expect) {
    return o0 <= i0 ? seg_body(n, g, first, S, cnt, cols, o0, 1, i0, i1, ck, ck_out, ck_expect, NULL)
                    : seg_body(n, g, first, S, cnt, cols, o0, 0, i0, i1, ck, ck_out, ck_expect, NULL);
}
/* One replay of the whole table for the writer of the index: pos ((n - 1) / P + 1 rows of NS) gets the stream positions at every page
   boundary after the first (row b for event b P), live the live orders there (entry b - 1), and cks[j] for j < nck the state at
   event (j + 1) K (K a multiple of P; free each with ordc_ck_free, also after a failure). Returns 0, or -1 for damaged streams. */
LP_EXPORT int64_t ordc_marks(int64_t n, uint64_t g, uint64_t first, const uint64_t **S, const int64_t *cnt, int64_t P, int64_t K,
                   int64_t *pos, int64_t *live, ck_t *cks, int64_t nck) {
    if (P < 1 || K < P || K % P) return -1;
    for (int64_t j = 0; j < nck; j++) { cks[j].ref = NULL; cks[j].shares = NULL; cks[j].price = NULL; cks[j].L = 0; }
    mk_t mk = {P, K, nck, P, pos, live, cks}; cols_t c = {0};
    return seg_body(n, g, first, S, cnt, &c, n, 0, 0, n, NULL, NULL, NULL, &mk);
}
LP_EXPORT int64_t ordc_inverse(int64_t n, uint64_t g, uint64_t first, const uint64_t **S, const int64_t *cnt, ev_t *out) {
    return inv_core(n, g, first, S, cnt, out, NULL);
}
LP_EXPORT int64_t ordc_inverse_cols(int64_t n, uint64_t g, uint64_t first, const uint64_t **S, const int64_t *cnt,
                          uint64_t *ts, uint64_t *ref, uint64_t *new_ref, uint32_t *shares, uint32_t *price, uint8_t *type, uint8_t *side) {
    cols_t c = {ts, ref, new_ref, shares, price, type, side};
    return seg_core(n, g, first, S, cnt, &c, 0, 0, n, NULL, NULL, NULL);
}

/* ---- whole-number stream decoders (the formats written by lobpack.columns.enc; see lobpack/legacy/kraken.py _enc/_dec) */
/* mode 0: n values as 7-bit groups, low group first, high bit set on every byte but a value's last */
LP_EXPORT int64_t ws_unvar(const uint8_t *a, int64_t len, int64_t n, uint64_t *out) {
    int64_t i = 0, k = 0;
    while (k < n) {
        uint64_t v = 0; int sh = 0;
        for (;;) {
            if (i >= len || sh > 63) return -1;
            uint8_t c = a[i++]; v |= (uint64_t)(c & 127) << sh; sh += 7;
            if (c < 128) break;
        }
        out[k++] = v;
    }
    return i == len ? 0 : -1;
}
/* mode 2: one symbol 4*b+sub per value, then the raw low bits of all values back to back, low bit first */
LP_EXPORT int64_t ws_bins(const uint8_t *sym, int64_t n, const uint8_t *bits, int64_t nbytes, uint64_t tot, uint64_t *out) {
    /* bits must be followed by at least 8 readable bytes (the caller pads) */
    uint64_t pos = 0; if ((tot + 7) >> 3 > (uint64_t)nbytes) return -1;
    for (int64_t k = 0; k < n; k++) {
        int b = sym[k] >> 2, sub = sym[k] & 3; if (b > 61) return -1;
        int nraw = b > 2 ? b - 2 : 0; uint64_t low = 0;
        if (nraw) {
            if (pos + nraw > tot) return -1;
            uint64_t w; memcpy(&w, bits + (pos >> 3), 8); int off = pos & 7;
            low = w >> off; if (nraw + off > 64) { low |= (uint64_t)bits[(pos >> 3) + 8] << (64 - off); }
            low &= (nraw == 64) ? ~0ULL : ((1ULL << nraw) - 1); pos += nraw;
        }
        out[k] = (b >= 2 ? ((uint64_t)(4 + sub) << nraw) | low : (1ULL << b) + sub) - 1;
    }
    return pos == tot ? 0 : -1;
}
/* mode 1: a high part per value (one byte, 255 = escape to a varint list), then s low bits per value packed back to back */
LP_EXPORT int64_t ws_shift(const uint8_t *hi, int64_t n, const uint8_t *er, int64_t erlen, const uint8_t *low, int64_t lowlen, int s, uint64_t *out) {
    if (s < 0 || s > 20) return -1;
    if (n && ((uint64_t)(n - 1) * s >> 3) + 3 >= (uint64_t)lowlen) return -1;
    int64_t ei = 0; uint32_t mask = (1u << s) - 1;
    for (int64_t k = 0; k < n; k++) {
        uint64_t h = hi[k];
        if (h == 255) {
            uint64_t v = 0; int sh = 0;
            for (;;) { if (ei >= erlen || sh > 63) return -1; uint8_t c = er[ei++]; v |= (uint64_t)(c & 127) << sh; sh += 7; if (c < 128) break; }
            h = v;
        }
        uint64_t pos = (uint64_t)k * s; const uint8_t *p = low + (pos >> 3);
        uint32_t w = (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
        out[k] = (h << s) | ((w >> (pos & 7)) & mask);
    }
    return ei == erlen ? 0 : -1;
}

/* ---- one call for a whole per-order section written with the package's own stream coder (version 1 layout, small tables).
   Same parsing and the same checks as lobpack/frames.py _read_itch + ordc.dec + legacy/kraken.py _unhb, then the replay straight into
   the caller's seven columns. Returns 0 on success, -1 for a damaged section, -2 where a piece is zstd-compressed or of a kind this
   path does not handle (the caller then takes the Python path, which gives the same values). hd is the Huffman decoder of libobf6
   (huf_dec_n: src must have 64 readable bytes after slen). */
typedef int64_t (*hufdec_t)(const uint8_t *, int64_t, uint8_t *, int64_t);
static hufdec_t ZD;      /* zstd pieces: the caller's decoder (Python's zstandard through a callback); returns bytes written or < 0 */
static int64_t sec_unhb(const uint8_t *b, int64_t len, int64_t *o, hufdec_t hd, uint8_t **raw, int64_t *rl) {
    if (*o + 9 > len) return -1;
    uint8_t f = b[*o]; uint32_t st, rw; memcpy(&st, b + *o + 1, 4); memcpy(&rw, b + *o + 5, 4); *o += 9;
    if ((int64_t)st > len - *o || rw > (1u << 31)) return -1;
    const uint8_t *y = b + *o; int64_t L;
    if (f == 0) L = st; else if (f == 3) L = st ? rw : 0; else if (f == 2 || f == 4) L = rw; else return -1;
    if (f == 4 && !ZD) return -2;
    uint8_t *r = malloc((size_t)L + 80); if (!r) return -1; memset(r + L, 0, 80);
    if (f == 0) memcpy(r, y, st);
    else if (f == 3) memset(r, L ? y[0] : 0, (size_t)L);
    else if (f == 4) { if (ZD(y, (int64_t)st, r, (int64_t)rw) != (int64_t)rw) { free(r); return -1; } }
    else { uint8_t *src = malloc((size_t)st + 80); if (!src) { free(r); return -1; } memcpy(src, y, st); memset(src + st, 0, 80);
           int64_t got = hd(src, (int64_t)st, r, (int64_t)rw); free(src); if (got < 0) { free(r); return -1; } }
    *o += st; *raw = r; *rl = L; return 0;
}
static int64_t sec_dec(const uint8_t *b, int64_t len, int64_t *o, hufdec_t hd, uint64_t **out, int64_t *cnt) {
    if (*o + 5 > len) return -1;
    uint32_t n; memcpy(&n, b + *o, 4); uint8_t mode = b[*o + 4]; int64_t q = *o + 5, rc;
    uint64_t *v = NULL; uint8_t *r1 = NULL, *r2 = NULL; int64_t l1, l2;
    if (mode == 0) {
        if ((rc = sec_unhb(b, len, &q, hd, &r1, &l1))) return rc;
        if ((int64_t)n > l1) { free(r1); return -1; }
        v = malloc((size_t)n * 8 + 8); if (!v || ws_unvar(r1, l1, n, v) < 0) { free(r1); free(v); return -1; }
    } else if (mode == 2) {
        if ((rc = sec_unhb(b, len, &q, hd, &r1, &l1))) return rc;
        if (q + 8 > len) { free(r1); return -1; }
        uint64_t tot; memcpy(&tot, b + q, 8); q += 8; uint64_t nbyte = (tot + 7) / 8;
        if (l1 != (int64_t)n || nbyte > (uint64_t)(len - q)) { free(r1); return -1; }
        uint8_t *bits = malloc(nbyte + 16); if (!bits) { free(r1); return -1; } memcpy(bits, b + q, nbyte); memset(bits + nbyte, 0, 16);
        v = malloc((size_t)n * 8 + 8); int64_t bad = !v || ws_bins(r1, n, bits, (int64_t)nbyte, tot, v) < 0; free(bits);
        if (bad) { free(r1); free(v); return -1; }
        q += nbyte;
    } else if (mode == 1) {
        if (q + 5 > len) return -1;
        uint8_t sft = b[q]; uint32_t rn; memcpy(&rn, b + q + 1, 4); q += 5;
        if ((rc = sec_unhb(b, len, &q, hd, &r1, &l1))) return rc;
        if ((rc = sec_unhb(b, len, &q, hd, &r2, &l2))) { free(r1); return rc; }
        int64_t have = len - q < (int64_t)rn ? len - q : (int64_t)rn; if (have < 0) have = 0;      /* as Python's slice: a cut stream gives fewer bytes */
        uint8_t *low = malloc((size_t)have + 8); if (!low) { free(r1); free(r2); return -1; } memcpy(low, b + q, (size_t)have); memset(low + have, 0, 8); q += rn;
        if (l1 != (int64_t)n || sft > 20) { free(r1); free(r2); free(low); return -1; }
        v = malloc((size_t)n * 8 + 8); int64_t bad = !v || ws_shift(r1, n, r2, l2, low, have + 8, sft, v) < 0; free(low); free(r2);
        if (bad) { free(r1); free(v); return -1; }
    } else return -2;
    free(r1); *out = v; *cnt = n; *o = q; return 0;
}
LP_EXPORT int64_t ordc_read_v1(const uint8_t *b, int64_t len, void *hdp, void *zdp, int64_t n_expect,
                     uint64_t *ts, uint64_t *ref, uint64_t *new_ref, uint32_t *shares, uint32_t *price, uint8_t *type, uint8_t *side) {
    hufdec_t hd = (hufdec_t)hdp; ZD = (hufdec_t)zdp;
    if (len < 24) return -1;
    uint64_t n, g, first; memcpy(&n, b, 8); memcpy(&g, b + 8, 8); memcpy(&first, b + 16, 8);
    if ((int64_t)n != n_expect) return -1;
    uint64_t *S[16] = {0}; int64_t cnt[16] = {0}, o = 24, rc = 0;
    for (int k = 0; k < 16 && !rc; k++) rc = sec_dec(b, len, &o, hd, &S[k], &cnt[k]);
    if (!rc && cnt[0] != (int64_t)n) rc = -1;                  /* the event count must match the type stream */
    if (!rc) rc = ordc_inverse_cols((int64_t)n, g, first, (const uint64_t **)S, cnt, ts, ref, new_ref, shares, price, type, side) < 0 ? -1 : 0;
    for (int k = 0; k < 16; k++) free(S[k]);
    return rc;
}

/* ---- checkpoints for a two-thread replay (see seg_core) */
LP_EXPORT int64_t ordc_ck_sizeof(void) { return sizeof(ck_t); }
LP_EXPORT int64_t ordc_ck_make(int64_t n, uint64_t g, uint64_t first, const uint64_t **S, const int64_t *cnt, int64_t i0, ck_t *out,
                     uint64_t *ts, uint64_t *ref, uint64_t *new_ref, uint32_t *shares, uint32_t *price, uint8_t *type, uint8_t *side) {
    cols_t c = {ts, ref, new_ref, shares, price, type, side}; out->ref = NULL; out->shares = NULL; out->price = NULL;
    return seg_core(n, g, first, S, cnt, &c, 0, 0, i0, NULL, out, NULL); }
LP_EXPORT void ordc_ck_free(ck_t *c) { free(c->ref); free(c->shares); free(c->price); c->ref = NULL; c->shares = NULL; c->price = NULL; }
/* first half [0, i0) checked against ck, or second half [i0, n) started from ck */
LP_EXPORT int64_t ordc_seg(int64_t n, uint64_t g, uint64_t first, const uint64_t **S, const int64_t *cnt, int64_t i0, int64_t i1, const ck_t *ck, int64_t second,
                 uint64_t *ts, uint64_t *ref, uint64_t *new_ref, uint32_t *shares, uint32_t *price, uint8_t *type, uint8_t *side) {
    cols_t c = {ts, ref, new_ref, shares, price, type, side};
    return second ? seg_core(n, g, first, S, cnt, &c, 0, i0, i1, ck, NULL, NULL) : seg_core(n, g, first, S, cnt, &c, 0, i0, i1, NULL, NULL, ck); }
/* The general segment replay behind random access: events [i0, i1) replayed from ck (NULL: the empty book at event 0), each event i
   from o0 on written to row i - o0 of the columns (o0 may be below i0: the rows then start at i0 - o0). The streams may be a window of the file's streams, as long as ck's positions
   count from the window's start. ck_out (may be NULL) receives the state after event i1 - 1; ck_expect (may be NULL) must equal it
   exactly, or the call fails as for damaged input. Returns 0, or -1 for damaged streams or a checkpoint that does not match. */
LP_EXPORT int64_t ordc_range(int64_t n, uint64_t g, uint64_t first, const uint64_t **S, const int64_t *cnt, int64_t i0, int64_t i1, int64_t o0,
                   const ck_t *ck, ck_t *ck_out, const ck_t *ck_expect,
                   uint64_t *ts, uint64_t *ref, uint64_t *new_ref, uint32_t *shares, uint32_t *price, uint8_t *type, uint8_t *side) {
    cols_t c = {ts, ref, new_ref, shares, price, type, side};
    if (ck_out) { ck_out->ref = NULL; ck_out->shares = NULL; ck_out->price = NULL; ck_out->L = 0; }
    if (o0 < 0) return -1;
    return seg_core(n, g, first, S, cnt, &c, o0, i0, i1, ck, ck_out, ck_expect); }
