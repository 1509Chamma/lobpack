/* Streaming reader for Nasdaq TotalView-ITCH 5.0 (the public sample days), used by lobpack.benchmarks.data.
   The caller feeds the uncompressed stream in chunks of any size; messages split across chunks are carried over.
   Mode 0 counts book messages (A F E C X D U) per stock locate and records symbols from stock directory (R) messages.
   Mode 1 also writes the book events of the selected locates into one growing buffer per locate (34-byte records).
   Field offsets follow the ITCH 5.0 specification: type 1, locate 2, tracking 2, timestamp 6. */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "../portable.h"      /* LP_EXPORT: Windows exports only the functions marked with it */

/* A message frame is a 2-byte length followed by at most 65,535 bytes, so a message split across two feeds needs this much room. */
#define ITCH_MAX_FRAME (2 + 65535)

#pragma pack(push, 1)
typedef struct { uint64_t ts, ref, new_ref; uint32_t shares, price; uint8_t type, side; } itch_ev;
#pragma pack(pop)

typedef struct {
    uint64_t count[65536]; char sym[65536][9]; uint8_t want[65536];
    itch_ev *ev[65536]; uint64_t nev[65536], cap[65536];
    unsigned char carry[ITCH_MAX_FRAME]; uint32_t ncarry; uint64_t nmsg; int mode, failed;
} itch_state;

static inline uint64_t be(const unsigned char *p, int n) { uint64_t v = 0; for (int i = 0; i < n; i++) v = (v << 8) | p[i]; return v; }

LP_EXPORT itch_state *itch_new(int mode) { itch_state *s = calloc(1, sizeof *s); if (s) s->mode = mode; return s; }
LP_EXPORT void itch_want(itch_state *s, int locate) { if (locate >= 0 && locate < 65536) s->want[locate] = 1; }
LP_EXPORT void itch_free(itch_state *s) { if (!s) return; for (int i = 0; i < 65536; i++) free(s->ev[i]); free(s); }
LP_EXPORT uint64_t itch_count(itch_state *s, int l) { return s->count[l]; }
LP_EXPORT const char *itch_symbol(itch_state *s, int l) { return s->sym[l]; }
LP_EXPORT uint64_t itch_nev(itch_state *s, int l) { return s->nev[l]; }
LP_EXPORT const itch_ev *itch_events(itch_state *s, int l) { return s->ev[l]; }
LP_EXPORT uint64_t itch_messages(itch_state *s) { return s->nmsg; }
LP_EXPORT int itch_failed(itch_state *s) { return s->failed; }

static void one(itch_state *s, const unsigned char *m, unsigned len) {
    s->nmsg++; if (len < 11) return;
    unsigned char t = m[0]; unsigned loc = (unsigned)be(m + 1, 2);
    if (t == 'R' && len >= 19) { memcpy(s->sym[loc], m + 11, 8); s->sym[loc][8] = 0; for (int i = 7; i >= 0 && s->sym[loc][i] == ' '; i--) s->sym[loc][i] = 0; return; }
    if (!strchr("AFECXDU", t) || !t) return;
    s->count[loc]++;
    if (s->mode != 1 || !s->want[loc]) return;
    itch_ev e; memset(&e, 0, sizeof e); e.ts = be(m + 5, 6); e.type = t; if (len >= 19) e.ref = be(m + 11, 8);
    switch (t) {
        case 'A': case 'F': if (len < 36) return; e.side = m[19]; e.shares = (uint32_t)be(m + 20, 4); e.price = (uint32_t)be(m + 32, 4); break;
        case 'E': if (len < 31) return; e.shares = (uint32_t)be(m + 19, 4); e.new_ref = be(m + 23, 8); break;
        case 'C': if (len < 36) return; e.shares = (uint32_t)be(m + 19, 4); e.new_ref = be(m + 23, 8); e.side = m[31]; e.price = (uint32_t)be(m + 32, 4); break;
        case 'X': if (len < 23) return; e.shares = (uint32_t)be(m + 19, 4); break;
        case 'D': break;
        case 'U': if (len < 35) return; e.new_ref = be(m + 19, 8); e.shares = (uint32_t)be(m + 27, 4); e.price = (uint32_t)be(m + 31, 4); break;
    }
    if (s->nev[loc] == s->cap[loc]) {
        uint64_t c = s->cap[loc] ? 2 * s->cap[loc] : 4096; itch_ev *p = realloc(s->ev[loc], c * sizeof *p);
        if (!p) { s->failed = 1; return; }
        s->ev[loc] = p; s->cap[loc] = c;
    }
    s->ev[loc][s->nev[loc]++] = e;
}

/* feed n bytes of the uncompressed stream; returns 0, or -1 if out of memory */
LP_EXPORT int itch_feed(itch_state *s, const unsigned char *b, uint64_t n) {
    uint64_t i = 0;
    while (s->ncarry && i < n) {      /* finish a message split across chunks */
        s->carry[s->ncarry++] = b[i++];
        if (s->ncarry >= 2) { unsigned len = (s->carry[0] << 8) | s->carry[1]; if (s->ncarry == 2 + len) { one(s, s->carry + 2, len); s->ncarry = 0; } }
    }
    while (i + 2 <= n) {
        unsigned len = (b[i] << 8) | b[i + 1];
        if (i + 2 + len > n) break;
        if (len) one(s, b + i + 2, len);
        i += 2 + len;
    }
    while (i < n) s->carry[s->ncarry++] = b[i++];
    return s->failed ? -1 : 0;
}
