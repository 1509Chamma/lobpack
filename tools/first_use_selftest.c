/* Eight threads decode the first block of a price-level file at once, as the first thing the process does with the codec. Built with
   -fsanitize=thread (tools/first_use_selftest.sh), the thread sanitizer reports any table they do not share safely. */
#include <pthread.h>
#include <stdio.h>
#include "../carnet/level_blocks.c"

enum { THREADS = 8, INDEX_AT = 8, INDEX_ENTRY = 32, CHECKSUM = 8, BYTES_IN_ENTRY = 8 };      /* the file header (docs/SPEC.md section 2) */
static u8 *block; static i64 block_bytes, rows;

static void *decode(void *unused) {
    i32 *price = malloc((size_t)(rows + 1) * sizeof *price); i64 *size = malloc((size_t)(rows + 1) * sizeof *size); (void)unused;
    i64 got = carnet_scan(block, block_bytes, 0, 0, 0, price, size, 0, 0, 0, 0);
    free(price); free(size); return got == rows ? 0 : (void *)1; }

int main(int argc, char **argv) {
    FILE *f = argc == 2 ? fopen(argv[1], "rb") : 0; if (!f) { puts("usage: first_use_selftest FILE"); return 2; }
    fseek(f, 0, SEEK_END); long n = ftell(f); rewind(f); u8 *file = malloc((size_t)n + SLACK); if (fread(file, 1, (size_t)n, f) != (size_t)n) return 2; fclose(f);
    u32 blocks; memcpy(&blocks, file + 4, 4); memcpy(&block_bytes, file + INDEX_AT + BYTES_IN_ENTRY, 8);
    block = file + INDEX_AT + INDEX_ENTRY * (size_t)blocks + CHECKSUM; rows = carnet_rows(block);
    pthread_t t[THREADS]; void *wrong; int bad = 0;
    for (int i = 0; i < THREADS; i++) pthread_create(&t[i], 0, decode, 0);
    for (int i = 0; i < THREADS; i++) { pthread_join(t[i], &wrong); bad |= wrong != 0; }
    puts(bad ? "a thread decoded a wrong number of rows" : "eight threads decoded the first block"); free(file); return bad; }
