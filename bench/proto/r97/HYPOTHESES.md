# r97 hypotheses: static per-block context splits for lobpack's price-level codec (written before measuring)

Data: the eight dev price-level hours (bench/data/held via harness.tables, cached as r94/cache/*.npz; OOS_PLAN.md: all dev).
Real bytes only (huf_enc on the actual sub-streams, every table, part-size and stream header counted), no timings.

## Literature (brief)
- Brotli (RFC 7932, sec. 7): a meta-block carries up to 256 literal prefix codes; the code for each literal is picked by a
  context map indexed by (block type, context id), the id coming from the previous two bytes through a lookup table; the
  map itself is RLE + move-to-front coded. Distances use 4 contexts from the copy length, which is known before the
  distance is read. Google's 2015 study reports brotli decoding at about deflate's speed (342 vs 324 MB/s), i.e. switching
  among static prefix codes costs little in a serial byte-at-a-time decoder.
- zstd (RFC 8878, sec. 4.2): literals use one Huffman table per block but split into 4 interleaved bit streams so that
  decoding is not one serial chain; tables can be repeated from the previous block ("treeless") to save the description.
- lobpack already decodes every stream in bulk (8 interleaved parts, 11-bit table) into a byte array before the row loop.
  So the natural static "context switch" for lobpack is *stream splitting*: one sub-stream per context, each its own
  Huffman table, all bulk-decoded as today; the row loop keeps one cursor per context and takes the next byte from the
  context's cursor. Contexts known before the row loop (positions from the counts) cost a merge pass; contexts that depend
  on the previous decoded symbol (Brotli's literal case) create a loop-carried load chain.

## Hypotheses
H1. A Python reconstruction of today's streams (symbols from the data and the parsed file, re-coded with lobpack's own
    huf_enc) matches the real per-stream bytes within 0.5% (it should be exact for the symbol streams).
H2. Sizes: two size-symbol sub-streams chosen by "level present" (slot holds this price, not removed since) save
    1-2% of the file on Bybit, under 1% on Coinbase (r91 static estimate -4.2% / -1.2% of size bits).
H3. A third slot size and a 'second size before' kind (id 1345) adds 0.2-0.5% of the file on Bybit, less on Coinbase.
H4. Prices: splitting the 'other row' stream by row position (2nd row vs 3rd+) and the previous row's removed flag
    saves 2-3% of price bits on Bybit (~1% of file), ~0.3% on Coinbase; position alone (no serial chain) gets at least
    half of that.
H5. Counts: nb/na split by the previous message's count bucket saves 3-6% of count bits (0.1-0.3% of the file).
H6. Contexts that need no data-dependent chain (positions, side, counts, the row's own price symbol for its size) get
    at least half of the static gain of the chained contexts.
H7. The best package saves 1.5-3% of the file on Bybit and 0.5-1.5% on Coinbase, at +3-10 simple operations per row
    for the reader and no change to the Huffman decoder itself; table descriptions cost under 0.05% of the file
    (6 blocks an hour, ~40-170 B per extra sub-stream).
