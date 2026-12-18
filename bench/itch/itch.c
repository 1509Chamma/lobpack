/* Nasdaq TotalView-ITCH 5.0 reader for the benchmark's public dataset (P1).
   Reads the uncompressed message stream on stdin (each message prefixed by a 2-byte big-endian length).
   itch count                      -> one line per stock: locate, symbol, number of book messages (A F E C X D U)
   itch extract OUTDIR L1 L2 ...   -> for each chosen stock locate, OUTDIR/<locate>.ev: packed events
        struct { u64 ts_ns; u64 ref; u64 new_ref; u32 shares; u32 price; u8 type; u8 side; }  (34 bytes, little endian)
   Field offsets are from the ITCH 5.0 specification (header: type 1, locate 2, tracking 2, timestamp 6). */
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

static inline uint64_t be(const unsigned char *p, int n) { uint64_t v = 0; for (int i = 0; i < n; i++) v = (v << 8) | p[i]; return v; }

#pragma pack(push, 1)
typedef struct { uint64_t ts, ref, new_ref; uint32_t shares, price; uint8_t type, side; } ev_t;
#pragma pack(pop)

int main(int argc, char **argv) {
    if (argc < 2) { fprintf(stderr, "usage: itch count | itch extract OUTDIR L1 L2 ...\n"); return 2; }
    int extract = !strcmp(argv[1], "extract");
    static uint64_t cnt[65536]; static char sym[65536][9];
    static FILE *out[65536];
    if (extract) {
        for (int i = 3; i < argc; i++) {
            int l = atoi(argv[i]); char path[4096]; snprintf(path, sizeof path, "%s/%d.ev", argv[2], l);
            out[l] = fopen(path, "wb"); if (!out[l]) { perror(path); return 1; }
            setvbuf(out[l], NULL, _IOFBF, 1 << 20);
        }
    }
    static unsigned char buf[1 << 16]; unsigned char hdr[2]; uint64_t nmsg = 0;
    setvbuf(stdin, NULL, _IOFBF, 1 << 24);
    while (fread(hdr, 1, 2, stdin) == 2) {
        unsigned len = (hdr[0] << 8) | hdr[1];
        if (len == 0) continue;
        if (fread(buf, 1, len, stdin) != len) { fprintf(stderr, "cut short after %llu messages\n", (unsigned long long)nmsg); break; }
        nmsg++;
        unsigned char t = buf[0]; unsigned loc = (unsigned)be(buf + 1, 2);
        if (t == 'R' && len >= 19) { memcpy(sym[loc], buf + 11, 8); sym[loc][8] = 0; continue; }
        if (!strchr("AFECXDU", t)) continue;
        cnt[loc]++;
        if (!extract || !out[loc]) continue;
        ev_t e; memset(&e, 0, sizeof e); e.ts = be(buf + 5, 6); e.type = t; e.ref = be(buf + 11, 8);
        switch (t) {
            case 'A': case 'F': e.side = buf[19]; e.shares = (uint32_t)be(buf + 20, 4); e.price = (uint32_t)be(buf + 32, 4); break;
            case 'E': e.shares = (uint32_t)be(buf + 19, 4); e.new_ref = be(buf + 23, 8); break;                 /* new_ref holds the match number */
            case 'C': e.shares = (uint32_t)be(buf + 19, 4); e.new_ref = be(buf + 23, 8); e.side = buf[31]; e.price = (uint32_t)be(buf + 32, 4); break; /* side holds the printable flag */
            case 'X': e.shares = (uint32_t)be(buf + 19, 4); break;
            case 'D': break;
            case 'U': e.new_ref = be(buf + 19, 8); e.shares = (uint32_t)be(buf + 27, 4); e.price = (uint32_t)be(buf + 31, 4); break;
        }
        fwrite(&e, sizeof e, 1, out[loc]);
    }
    if (!extract) {
        for (int l = 0; l < 65536; l++) if (cnt[l]) printf("%d\t%s\t%llu\n", l, sym[l], (unsigned long long)cnt[l]);
    } else for (int l = 0; l < 65536; l++) if (out[l]) fclose(out[l]);
    fprintf(stderr, "%llu messages\n", (unsigned long long)nmsg);
    return 0;
}
