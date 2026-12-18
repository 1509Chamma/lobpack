/* Per-stock ITCH 5.0 BinaryFILE subsets, for the itchpress head-to-head (round 60).
   Reads the whole uncompressed day on stdin (2-byte big-endian length before each message).
   itch_subset OUTDIR L1 L2 ...  writes, for each stock locate L:
     OUTDIR/<L>.itch     the stock's directory message (R) and every book message (A F E C X D U), byte for byte
     OUTDIR/<L>.m.itch   the same messages with only the fields that lobpack keeps: tracking number set to 0 and the
                         MPID of F messages set to four spaces ("information-matched")
   Field offsets are from the ITCH 5.0 specification (type 1, locate 2, tracking 2, timestamp 6). */
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char **argv) {
    if (argc < 3) { fprintf(stderr, "usage: itch_subset OUTDIR L1 L2 ...\n"); return 2; }
    static FILE *raw[65536], *mat[65536];
    static uint64_t nbook[65536];
    for (int i = 2; i < argc; i++) {
        int l = atoi(argv[i]); char p[4096];
        snprintf(p, sizeof p, "%s/%d.itch", argv[1], l); raw[l] = fopen(p, "wb");
        snprintf(p, sizeof p, "%s/%d.m.itch", argv[1], l); mat[l] = fopen(p, "wb");
        if (!raw[l] || !mat[l]) { perror(p); return 1; }
        setvbuf(raw[l], NULL, _IOFBF, 1 << 20); setvbuf(mat[l], NULL, _IOFBF, 1 << 20);
    }
    static unsigned char buf[1 << 16]; unsigned char hdr[2]; uint64_t nmsg = 0;
    setvbuf(stdin, NULL, _IOFBF, 1 << 24);
    while (fread(hdr, 1, 2, stdin) == 2) {
        unsigned len = (hdr[0] << 8) | hdr[1];
        if (len == 0) continue;
        if (fread(buf, 1, len, stdin) != len) { fprintf(stderr, "cut short after %llu messages\n", (unsigned long long)nmsg); break; }
        nmsg++;
        unsigned char t = buf[0]; unsigned loc = (buf[1] << 8) | buf[2];
        if (!raw[loc]) continue;
        if (t != 'R' && !strchr("AFECXDU", t)) continue;
        if (t != 'R') nbook[loc]++;
        fwrite(hdr, 1, 2, raw[loc]); fwrite(buf, 1, len, raw[loc]);
        buf[3] = buf[4] = 0;
        if (t == 'F' && len >= 40) memcpy(buf + 36, "    ", 4);
        fwrite(hdr, 1, 2, mat[loc]); fwrite(buf, 1, len, mat[loc]);
    }
    for (int l = 0; l < 65536; l++) if (raw[l]) { fclose(raw[l]); fclose(mat[l]); printf("%d\t%llu\n", l, (unsigned long long)nbook[l]); }
    fprintf(stderr, "%llu messages\n", (unsigned long long)nmsg);
    return 0;
}
