# How OBF6 got here (rounds of 17 Dec 2026, oldest first)

This is the working log: earlier profiles (obf3 compact, obf4 fast, obf5 copy), every measurement, and every idea that failed.

# Order book format, prototypes (17 Dec 2026)

A lossless file format for level-2 order book updates. Prototype only: keep your raw files.

## Use
    gcc -O3 -march=native -shared -fPIC -o libobf3.so obf3.c -l:libzstd.so.1
    import obf3
    data, book = obf3.write(recv_ns, exch_us, n_bids, n_asks, price, size)   # bytes
    cols = obf3.read(data, threads=2)                                         # dict of numpy arrays
    part = obf3.read(data, start=t0_ns, end=t1_ns)                            # only the blocks that overlap

`recv_ns`, `exch_us`, `n_bids`, `n_asks` have one entry per message. `price` (integer ticks) and `size` (integer units)
have one entry per update, ordered inside each message as bids best-first, then asks best-first. Size 0 removes a level.
`digits=3` rounds sizes to 3 significant digits (lossy, much smaller).

## Reading less than everything
    obf3.bbo(data, threads=2)        # best bid and ask after every message; sizes are never decoded
    obf3.prices(data)                # side and price of every update
    obf3.book_at(data, t_ns)         # the full book at one instant; reads a single 10-minute block
    args = obf3.coalesce(recv_ns, exch_us, n_bids, n_asks, price, size, start_book, step_ns=10**9)
    small, _ = obf3.write(*args, start_book)   # book exact at the end of every second, fewer updates stored

## Side channels (the "research tier")
    data = obf3.add_aux(small, floats={'flow_1s': x, ...}, ints={'bbo_ms': t, 'bbo_bid': b, 'bbo_ask': a}, bits=4)
    extra = obf3.read_aux(data)
Floats are stored with a few bits each (lossy); ints exactly. In our tests a book every 1 or 5 seconds plus 15 fading totals of
order flow per stored book (return, top-of-book flow, its sign, top and 5 bp imbalance, each faded over 0.2, 1 and 10 s, 4 bits each)
predicted 0.2 to 1 second returns as well as the full 50 ms history did (experiments/p1.py), for about 2% more space.
The totals must be computed by the writer from the full stream; a helper for that is not written yet.

## How it works
The reader rebuilds the book as it reads, and the writer codes each update as a hint against that book.
* Price: "skip g levels from the last update, then k ticks from the nearer neighbour". Existing levels need only g.
* Size: one of several guesses, else the digits.
  1. the size of a level removed in the same message (an order that moved)
  2. the size this price had before its last change
  3. one of the last 256 new sizes, or the old size plus or minus one of them
  4. a whole number of dollars at this price, within 8 units
  5. the same dollar value as a level removed in this message, or as one of the last 256 new sizes, within 8 units
* Time: gap between receive times, receive minus exchange time, and the nanosecond remainder.
* Every stream then goes through Zstandard. Blocks of 10 minutes each start with the full book, so they are independent.

The reader keeps only prices in sorted order. Sizes sit in a small table indexed by price that is allowed to collide,
because it only feeds guesses and the writer keeps the identical table.

## Layout
File: `"OBF3" | u32 blocks | per block: i64 start_ns, i64 bytes, i64 rows | blocks`
Block: `"OBB3" | i64 messages, rows, first_recv_us, min_recv_gap, min_delay, time_scale | u32 streams, u32 shape_base | per stream: u8 compressed, u32 stored, u32 raw | 32 streams`
Stream order is the `NAMES` list in obf3.py.

## Not done yet
Real full-depth snapshots, trades, per-order (L3) feeds, checksums, hostile-file checks, other tick and size units
(the dollar guesses assume ticks of 0.01 and sizes of 1e-8), ARM, a C API without Python, a written spec with test files.

## Files
obf3.c writer and reader; obf3.py wrapper; drv.c timing harness; race3.py comparison with Parquet;
experiments/ the tests behind each design choice (sz1, sz3 sizes; ctx contexts and time; ghost vacated prices;
hot, ladder, bern three ideas that did not work; fovea, tier time-step storage; race4 partial reads; p1 running totals; tier2 research tier sizes).

## FAST profile (obf4.c, obf4.py), 17 Dec 2026
    gcc -O3 -march=native -shared -fPIC -o libobf4.so obf4.c        # no Zstandard, no other library
    import obf4
    data = obf4.write(recv_ns, exch_us, n_bids, n_asks, price, size)   # exact
    cols = obf4.read(data, threads=2)
Same idea without the sorted book: a price is its tick distance from the previous update in the message (first on a side:
from the previous message's first), and sizes use the same guesses as the compact profile, driven by a 4096-slot table per side.
Symbols are packed by a hand-written Huffman coder (eight interleaved streams, 11-bit codes); raw low bits sit in plain bit streams
that the reader addresses by position. Blocks are decoded about 2,000 rows at a time: message times and first prices, then all
other prices, then sizes (removed levels of a message first, then kept ones).
Measured on Coinbase BTC, held-out hours, one thread: 24.5 bits per update against Pcodec's 30.2; read 16 to 18 ns per update
against Pcodec's 13 to 14, and against 31 to 33 for the compact profile (duel.py, frontier.py). audit.py lists where every bit goes.

`obf4.read(data, flat=False)` returns exactly what `write()` was given (times and counts per message, price and size per
update), so `write(*read(x))` reproduces the file byte for byte, and it is about 2 ns per update faster because the two time
columns are not expanded to one entry per update.

Honest standing against Pcodec (duel.py, held-out hours, one thread, best of 25 interleaved runs):
one row per update: ours 24.5 bits at 18 ns, Pcodec 30.2 bits at 14 ns. As written: ours 24.5 bits at 16 ns, Pcodec 29.3 bits at 7 ns.
So this profile is 16 to 19% smaller than Pcodec and 1.3 to 2.4 times slower; it is smaller and faster than Parquet, ORC and Arrow with zstd.

## COPY profile (obf5.c, obf5.py), 17 Dec 2026: the current best fast reader
    gcc -O3 -march=native -shared -fPIC -o libobf5.so obf5.c        # no outside library
    import obf5
    data = obf5.write(recv_ns, exch_us, n_bids, n_asks, price, size)   # exact
    cols = obf5.read(data)                 # one row per update
    same = obf5.read(data, flat=False)     # exactly what was written; write(*same) reproduces the file byte for byte
The reader keeps no book and no table. The writer, which does know every size it has written, stores each size as one of:
"same as the size D kept-rows back" (47% of sizes), a whole number of dollars within 8 units (7%), the same dollar value as one
of the last 256 kept rows (12%), or its digits (34%). Prices are tick distances as in the fast profile. The reader fills digits
and dollar sizes first, then copies in row order straight into the output column.
Held-out hours, one thread, best of 25 interleaved runs (duel5.py):
one row per update: 24.8 bits at 12.6 ns against Pcodec's 30.2 bits at 13.7 ns (hours 7/11/19); 21.9 bits at 11.6 ns against 26.8 at 13.2 (hours 5/17/23).
as written: 11.0 and 9.7 ns against Pcodec's 6.5 and 5.8 ns at 29.3 and 26.2 bits.
This replaces the table-based FAST profile (obf4), which was the same size to within 0.5% and 20 to 25% slower.

## COPY profile, second layout (obf6.c, obf6.py), 17 Dec 2026: the current best fast reader
    gcc -O3 -march=native -shared -fPIC -o libobf6.so obf6.c        # no outside library; uses AVX2 and BMI2 when the processor has them
    import obf6
    data = obf6.write(recv_ns, exch_us, n_bids, n_asks, price, size)   # exact
    cols = obf6.read(data)                 # one row per update
    same = obf6.read(data, flat=False)     # exactly what was written; write(*same) reproduces the file byte for byte
Same idea as the first layout, repacked so the reader does less per row:
* One symbol per kept size instead of two or three. Each block carries a small dictionary (up to 255 entries) of the size kinds it
  uses: "digits with tz trailing zeros and z bits", "copy from about 2^b rows back", "about 2^b dollars", "same dollar value as an
  earlier row". Anything rarer goes through an escape code. All raw size bits sit in one bit stream in row order.
* Per message: two Huffman symbols (high parts of the receive gap and of the delay) and one fixed-width record holding 10 bits of
  nanoseconds and the low bits of both, with the two split points chosen per block. Four Huffman symbols per message instead of seven,
  and 0.11 bits per update smaller than the byte-wise split before.
* Bid prices are handled negated inside the reader, so on both sides a price is "previous plus distance". The distances of a chunk
  are decoded into one running total (four per 8-byte fetch when none needs more than 14 raw bits); a side's prices are then a stretch
  of that array plus one number, added eight at a time.
* Kept prices are packed, and kept sizes spread over the rows, with table-driven shuffles (eight and four values per step).
* Huffman codes are written most significant bit first, so the reader fills its 2048-entry table in contiguous runs (0.6 microseconds
  per stream instead of 1.7). Table entries go to a 40-entry buffer; symbols and code lengths are split off eight at a time.
Build with -DNOSIMD for the plain C path (same file format, same result).

Block: `"OBB6" | i64 messages, rows, first_recv_us, min_recv_gap, min_delay, time_scale | u32 streams (19), u32 gap_shift + 256*delay_shift | per stream: u8 kind (0 stored, 2 Huffman, 3 one repeated byte), u32 stored, u32 raw | streams`
in the order of `NAMES` in obf6.py.

Tuning hours, C harness, as written, one thread, same minute: 5.2 and 6.5 ns per update (busy and quiet hour) against 7.1 and 9.1 for the
first layout; the plain C path 6.6 and 7.4. (This machine's speed drifts by 30% over an hour, so only numbers taken back to back compare.)
The reader runs about 75 instructions per update (cachegrind), 0.1 mispredicted branches.
Size on the tuning hours: 22.70 bits per update against 22.69 for the first layout.
Held-out hours, one thread, best of 25 interleaved runs (duel6.py):
one row per update: 24.7 bits at 9.5 ns against Pcodec's 30.2 bits at 11.9 ns (hours 7/11/19); 21.9 bits at 8.5 ns against 26.8 at 12.0 (hours 5/17/23).
as written: 7.7 and 7.1 ns against Pcodec's 5.6 and 5.2 ns at 29.3 and 26.2 bits.

Tried and dropped in this layout: copies split into an early branch-free pass and a late pass (6% of sizes became late copies, the file
grew 0.6% and the read was no faster); a marker bit instead of summed code lengths in the Huffman decoder (0.98 against 0.65 ns per symbol);
two symbols per Huffman lookup (the main streams carry about 6 bits per symbol, so two rarely fit an 11-bit table; not built).

### Damaged files (round 6)
The reader now checks everything it takes from a block before using it: stream offsets and sizes against the block, counts against the
header, every bit-stream position against the end of its stream (in pieces of 1,024 to 2,048 symbols, with 32 KB of readable slack behind
each stream so a piece cannot overshoot into memory it does not own), Huffman tables and fetch positions, copy sources, escape counts.
A failed allocation is an error. obf6.py checks the block index against the file and each block's header against the index.
fuzz6.c damages a block at random (bit flips, byte changes, truncation, 8-byte transplants) and reads it under AddressSanitizer:
120,000 damaged blocks through the AVX2 and plain paths, no invalid read or write. 60% are rejected with an error; the other 40% read to
the end with possibly wrong values, because there is no checksum yet. The checks cost about 0.1 ns per update.
    gcc -O1 -g -fsanitize=address -march=native -o fuzz6 fuzz6.c obf6.c && ASAN_OPTIONS=detect_leaks=0 ./fuzz6 file.obf6 20000 1

### Compression ideas measured on the tuning hours and not built (round 6, est6.py)
Each is the saving in bits per update out of about 22.7:
"same distance as the previous copy" 0.000 to 0.004 (only 4% of copies repeat the distance); "the old size at this price plus or minus
a short number" 0.02 to 0.05; choosing the cheapest of copy, dollars and digits instead of the first that fits 0.009 to 0.013;
"same price as a row within the last 1,024 rows" a loss (the distance costs 9 bits, a price costs 10.5 now); the removed flag given the
previous row's flag 0.000; price cents are nearly uniform (6.52 of 6.64 bits), so no round-number gain.
What the bits are (busy tuning hour): a non-first price 10.5 bits; a digit-coded size 27.9 bits (a third of kept sizes, about 23 of
those bits are raw digits); a copied size 10.9 bits. Without a book in the reader this layout looks close to its floor.
Speed step tried and reverted: one kind byte per kept row instead of the row lists, with copies resolved without a branch
(3% fewer instructions, more mispredicted branches, no faster).

### Prices by reference (round 7): `obf6.write(..., refs=True)`
Asked for patterns the model had missed, I tested four stories about how the book is produced. Three were wrong for this feed:
ladders do not shift together (a size that moves inside one message is 1.9% of updates, and only 0.8% of those moves repeat the previous
shift; the shift is not the market's move either: subtracting the mid or best-price move makes it less predictable, 10.3 to 10.5 bits
against 9.2), sizes do not come back across blocks (30- and 60-minute blocks: 22.695 and 22.720 bits against 22.697), and a level is
rarely a sum of orders (74% of new non-copied sizes are at prices that held nothing; "old size plus or minus a known size" would save
0.14 bits). The feed is full depth in 50 ms batches (about 1,000 levels a side in view), and most levels hold one order.
The fourth held: **orders are short-lived and come back.** Two facts follow, and the reader already has what both need (the prices of
kept rows, packed):
* **A cancel names the order it cancels.** 89% of removals remove a level that an earlier kept row of the same block created, a median of
  70 to 100 kept rows back. Naming that row (bin-coded distance) is cheaper than the tick distance for about a third of removals.
* **An order placed again.** 10% of updates (a fifth of kept rows) re-create an earlier row exactly: same side, price and size. One
  reference then gives both. The price costs nothing beyond the size's copy.
Format: price symbol 248 = "a removal; its price is that of the kept row u back from here" (bins in stream ref_bin, raw bits in
bits_ref, row order); 254 = "a kept row at the price of the row its size is copied from". The writer runs three passes and picks,
per row, whichever coding the previous pass's code lengths make cheaper (whole-number log2, so files are identical on every machine).
A first row coded by reference does not move the "previous first price" of its side. Blocks written this way carry a flag and are read
row by row (price_run); blocks without it keep the eight-at-a-time path, so `refs=False` files read exactly as fast as before.
Tuning hours: 21.53 bits against 22.70 (5.2% smaller). Held-out: 22.95 against 24.69 (7.1%) and 20.80 against 21.89 (4.9%), which is
24% and 22% below Pcodec. Read, held-out, as written: 9.5 and 8.1 ns per update against 7.6 and 6.0 plain (Pcodec 5.0 and 4.4);
one row per update 11.1 and 9.5 against 8.8 and 7.0 plain (Pcodec 10.9 and 11.0). C harness, busy tuning hour: 7.2 ns against 5.1.
Damaged-file test under AddressSanitizer on reference-coded blocks: 22,000 blocks through both paths, no invalid access.
Scripts: est7.py (shifts, sums), est8.py (is the book capped? no), est9.py (pegged quotes), est10.py (re-created rows), est11.py
(cancels by reference), t7.py and held7.py (both modes, exactness and timing).

### Round 8: more hunting in the same vein, nothing kept
The format is unchanged from round 7. Each of these was estimated on the tuning hours, and the first four were also built and measured
(exact in every case) before being dropped; backups obf6_list.c/.py (rank in a list) and obf6_n.c (same-side counting).
* "The order after the last one named" (13% of cancels that follow another cancel in a message name the next kept row) and "a kept row
  at the price of an earlier kept row": chosen for 1.5% and 1.7% of updates, total 21.529 bits against 21.525. No gain.
* A cancel named by its **rank among the orders still alive on its side** (median rank 20 to 30, against 60 to 100 rows back).
  With a perfectly kept list the estimate was 0.8 to 1.0 bits per update against 0.3 to 0.5 for rows back. A list the reader can keep
  without a book (rows leave only when named) gave 21.200 bits, 1.5% below round 7, but the reader has to close the gap in the list
  on every named row: 17.3 ns per update against 9.2 in the same minute. Dropped as a bad trade.
* Rows back **counted on the same side only**: 21.319 bits (1.0% below round 7) but 11.1 ns against 8.7, because the row loop then
  carries a second price array and two counters. Dropped; a hand-tuned loop might change that.
* Naming a cancel by "messages back, place in that message": 10.3 to 10.7 bits against 8.2 to 8.8 for rows back. Worse.
* Rank of a cancel minus the rank of the previous one: no lower entropy (8.0 against 7.7 bits).
* Times: receive gap 12.3 bits, delay 14.3, nanoseconds 10.0 per message, 36.6 in all; the file spends 38.4. Change in delay (14.9)
  and exchange gap (15.0) are no better. Nothing left there.
Facts worth keeping: a third of nameable cancels kill an order placed one or two messages earlier (60 to 120 ms); the median order
lives 400 to 480 ms; a quarter live over 2 to 3 seconds. One mistake caught before it was reported: the first rank estimate promised
2 bits per update because the count of live orders was reset at block boundaries while the tree behind it was not.
Scripts: est12.py, est13.py, est13b.py.

### Round 9: checksums, heartbeats, the feed's listing order, a written spec
* **Checksums.** The file index now carries an XXH64 (seed 0, checked against the xxhash package on 75 lengths) of every block, and
  one of the index itself; sections carry their own. `read(..., verify=True)` is the default. 20,000 damaged files (bit flips, changed
  bytes, truncations, 8-byte transplants): all rejected, where 40% used to read through with possibly wrong values. Hashing runs at
  11 GB/s, about 0.2 ns per update.
* **Heartbeats.** `write(..., heartbeats=dict(recv_ns, time_us, sequence, last_trade_id))` and `read_heartbeats()`: section HBT1,
  55 to 57 bits per heartbeat, 0.15 to 0.27 bits per update. hb.py reads them from a raw hour.
* **The feed's own order.** The raw Coinbase messages list all bids, then all asks, but inside a side the rows come in no price
  order (6% of messages happen to be sorted). The format has always stored them best price first, so until now that listing order was
  dropped. Tested on 30,000 messages it looks like an arbitrary shuffle: neighbours are 5% closer in price than in a random shuffle
  of the same rows, the kept/removed pattern and the up/down pattern match a shuffle, and two prices that meet again keep their
  relative order 50.9% of the time. `write(..., order=...)` now stores it (section ORD1, helper `sort_feed`) and
  `read(..., feed_order=True)` gives the feed's rows back in their own order: 3.41 bits per change on a busy hour, within 2% of
  log2(k!). A whole raw hour (1,409,822 changes, 3,600 heartbeats) now round-trips row for row against the recording (tord.py):
  25.24 bits per change plain, 24.31 with references, against 21.69 without order and heartbeats. Reading in feed order is a slow
  path (33 ns per change).
* **SPEC.md** describes every field, stream and symbol. tests/ holds tiny_plain.obf6 and tiny_refs.obf6 (6 rows by hand) and
  feed_2000.obf6 (2,000 real messages with references, heartbeats and feed order, 30 s blocks) with their expected values as .npz.

### Round 10: what the feed's listing order is, and a cheap way to keep the part that matters
* The listing order is not a plain shuffle. A cancel and the re-placement of the same size, inside one side of one message, are
  listed next to each other 21.9% of the time against 12.2% for a shuffle, and the add comes after its cancel 60% of the time.
  By side length: 2-8 rows 74% adjacent (shuffle 44%) and add-after-cancel 82%; 9-16 rows 33% (17%); 17-32 rows 16.5% (8.7%);
  33-64 rows 7.2% (4.5%); 65 and more 2.9% (2.3%). That is the signature of a hash map with buckets of eight read from a random
  starting point: small sides come out in the order their prices were first touched, rotated. So for small sides the listing is
  information (the order of events inside the 50 ms), not noise. My round 9 statement that only a shuffle is lost was too strong.
* `write(order=..., order_max=8)` keeps the order for sides of at most 8 rows only: 57 to 77% of sides, 16 to 34% of rows,
  +0.21 and +0.41 bits per change on hours 10 and 15, against +3.41 and +2.73 for all sides (+0.63 and +0.92 with order_max=16).
* An order placed again, named by how many cancels ago it was cancelled (est14.py): 9.5 to 10.9 bits counting every cancel, 7.4 to
  8.5 counting only cancels of orders that do come back, against 10.7 to 11.9 by kept rows back. The cancel is found for 64% of such
  rows. At best 0.2 bits per update, and it needs the writer to look ahead. Not built.
* README rewritten around the current format; the earlier log is this file.

### Round 11: nothing left in the Coinbase sizes, and the first hour from another exchange
* No answer yet on how much listing order to keep, so the default stays none.
* Event order used for sizes: a cancel and a same-size re-add inside one small side are about 0.4% of rows, about 0.04 bits. Dead.
* The third of Coinbase sizes coded digit by digit (est15.py, hours 10 and 15): last digit carries 3.170 of 3.170 bits, last two
  6.491 of 6.492, last three 9.81 of 9.814. No ladders (constant step or ratio: 0.0000). Multiples of 10, 25 or 50 cents of
  dollar value are below chance. Near-dollar amounts just outside the plus or minus 8 window are only slightly above chance
  (8 to 16 units 1.27% against 0.97%; 16 to 32 units 2.66% against 1.94%). That third is at its floor for any model of the value.
* Bybit ETHUSDT perpetual, orderbook.50 (top 50 levels a side, a message every 20 ms), hour 04 of 17 Dec: 152,823 messages,
  1,548,867 rows, 10.1 rows a message, 6% removals. The format reads it back exactly with no change to the code, but it is not
  the best on it: 19.54 bits a row plain and 19.02 with price references, against 18.60 for Pcodec on the same columns; read
  9.5 and 12.0 ns a row in the C harness against 6.7 on Coinbase hour 10 (through Python 13.5 and 12.8, Pcodec 6.2).
  By part: prices 3.34 (Pcodec 5.20), counts 0.77 (0.77), times 3.40 (2.36), sizes 11.33 to 11.50 (10.28).
* Why: on Coinbase most levels hold one order, so a size is a copy of another row or a fresh order. On Bybit 88% of rows change
  the size of a level that is already there, and the sizes are small two-decimal amounts, so the digit, dollar and copy kinds
  cost more than the plain value (9.95 bits in the bin code the format already has).
* Estimated, not built (est16.py): a size coded as the signed change from the last size seen at that price, with a table of
  1,024 slots a side that the reader fills as it goes (one load and one store a row, no book): 8.58 bits a row in the bin code,
  7.39 at the entropy bound. The slot holds the right price 99.9% of the time. Exchange time coded by its own step instead of by
  the delay: 1.0 bit a message against about 8 now. Together about 15.5 bits a row, 16 to 17% under Pcodec.
* The Bybit files in Drive are 9 to 12 MB an hour, at the edge of the 10 MB limit of the connector: one of two tried came through.

### Round 12: a size kind for levels whose size keeps changing, and the exchange time by its own step
* New size id 1216 + bin: the signed change from the size of the last kept row in the same slot (4,096 slots a side, slot = price
  mod 4096). The writer lets it compete row by row with the other kinds over three passes of integer costs; the reader fills the
  slots with one load and two stores per kept row and resolves these rows in the loop that already resolves copies.
* Exchange time by its step from the previous message (flag bits 18 and 19), chosen per block where smaller.
* Bybit hour: 19.54 -> 15.40 bits a row (sizes 11.33 -> 8.17, times 3.40 -> 2.42); Pcodec 18.60. Price references no longer help
  there (15.402 with, 15.401 without). Read in C 8.1-8.4 -> 9.7 ns a row back to back; through Python 13.1 ns as written against
  Pcodec's 6.0, and 15.0 against 14.1 with one row per update. Slower than Pcodec on this feed: said so in the README.
* Coinbase, slot forced: plain 1.4 to 2.1% smaller on all nine hours (h10 21.688 -> 21.392), with references 0.2 to 0.5%, but the
  dictionary of 255 size codes overflows (1,811 escapes in hour 10) and the read costs about 2 ns more. So the default takes the
  slot kind per block only where it saves more than 3%: every default Coinbase file is byte for byte what round 11 wrote, checked
  on nine hours in both modes (t12b.py). Round 11 files read back exactly with the new reader, at the same speed (5.4 against 5.5,
  8.0 against 7.9 ns).
* Slot table size hardly matters: 1,024 / 4,096 / 65,536 slots give 21.452 / 21.392 / 21.329 on hour 10 and 15.401 on Bybit.
* Fuzz under AddressSanitizer on slot-coded blocks with and without references: 42,000 damaged blocks through the AVX2 and plain
  paths, no invalid access; with the checksum applied first, 5,996 of 6,000 rejected (the other 4 were changes that change nothing).
* Not done: the reader's per-message work on small messages (stage timing builds with -DABL print nothing on these files: to fix).

### Round 13: where the Bybit read time went, and a single pass for the slot kind
* Instruction counts (cachegrind, cgl.py): the round 12 reader spent 148 instructions a row on Bybit against 71 on Coinbase hour 10.
  56 of them were the slot kind: 14 to note the previous row of each slot and 42 in the loop that resolved the rows.
* Blocks that use the slot kind now take their own two routines: pass 1 leaves one kind byte per kept row instead of two lists,
  pass 2 walks the kept rows of a chunk once with a table of the last size in each slot (sizes, not row numbers; same format).
  148 -> 117 instructions a row. Back to back in C: Bybit 8.8 -> 7.2 ns a row (with references 10.7 -> 8.9), which is what the
  round 11 file without the slot kind cost; Coinbase default 5.0 and 5.1 (unchanged); Coinbase with the slot kind forced 6.1 -> 5.6.
* Through Python against Pcodec on the Bybit hour (bybit_duel.py, interleaved): as written 9.5 ns against 5.6; one row per update
  10.0 against 13.0. Round 12 had 13.1 and 15.0.
* A bug the Bybit file could not show: in slot blocks the old dollar loop still ran and walked off its list once a chunk held a
  dollar-coded size. The Coinbase file with the slot kind forced caught it at once (every block refused); fixed, and that file is
  part of t12b.py.
* Tried and dropped: letting read() fill arrays that already exist (`out=`). 9.5 -> 9.3 ns, so fresh memory is not where the
  2 ns between Python and the C harness go; Pcodec's own "into" call gains nothing either (5.6 and 5.6).
* What is left on Bybit, per row: slot pass 36 instructions, raw bits of sizes 20, Huffman 19, per-message work 20 (200 a message:
  first prices 78, times 54, side sums 45, counts 22), price distances 10, spreading sizes 4.
* Fuzz under AddressSanitizer on four slot-coded blocks (Bybit and Coinbase, with and without references), both reader paths:
  48,000 damaged blocks, no invalid access.

### Round 14: held-out Bybit hours, and a whole recording stored byte for byte
* Five Bybit hours the round 12 options were not designed on (three ETHUSDT, two BTCUSDT, 11 to 14 Dec): exact; 16.99 / 16.78 /
  16.53 bits a row against Pcodec's 20.92 / 20.97 / 20.05 on ETH (18 to 20% smaller) and 16.46 / 14.97 against 18.39 / 16.50 on
  BTC (9 to 10%). Without the round 12 options the same hours cost 21.93 / 21.84 / 21.06 / 19.70 / 17.63. BTC has 23 to 26% removals
  (ETH 4 to 5%): its top-50 window slides more. Read as written 8.9 to 11.3 ns against 5.3 to 8.3; one row per update 9.7 to 12.2
  against 11.0 to 17.2. These hours have 6.3 to 9.6 rows a message.
* bybit.py: pack() and unpack() for whole Bybit order book recordings. Lines are matched against the exact line shape; a line that
  does not fit (the 180 pongs an hour, or anything unexpected) is kept as text with its line number. Per message it keeps the
  snapshot flag, ts - cts, u and seq in a new section XTR1 (named whole-number columns); prices are divided by their common unit
  (10 for BTCUSDT, whose text has two decimals on a 0.1 tick). Three recordings come back byte for byte; the files are 34 to 36%
  of the recorded .zst and about half of zstd -19.
* Not done this round: the reader speed items (merged size pass, per-message work).

### Round 15: Coinbase recordings byte for byte, a command line, and a look at Kraken's per-order feed
* coinbase.py: pack() and unpack() for whole Coinbase level2 recordings. Update lines and heartbeat lines are matched against their
  exact shape (two-decimal prices, eight-decimal sizes, microsecond time strings that must survive a round trip through a number);
  anything else is kept as text. The file holds the listing order of every side (ORD1), the heartbeats (HBT1) and their line
  numbers (XTR1). All 22 hours of 22 Nov come back byte for byte: 123.2 MB recorded -> 61.7 MB (50.0%), 25.07 bits a row.
  Price references are on by default in pack(). The listing order is 3.4 of those bits: it is a hash map's iteration order.
* `python -m obf pack | unpack | info`: picks the venue from the first lines, refuses to overwrite, pack verifies before writing.
* obf6.lines_section / read_lines (LIN1) and extra_section / read_extra (XTR1) are now shared by both converters.
* Kraken level3 (SOL/USD, 12 Dec 04h: 157,721 lines, 172,240 events, 5.47 MB recorded = 254 bits an event). It is per order:
  add / delete / modify with an order id of 15 random characters, a price, a quantity and the order's own timestamp, plus a CRC32
  of the top ten levels per message. 55,466 distinct ids. What a format for it needs: (1) the id once per add, about 78 bits that
  nothing can shrink, and deletes as a reference to a live order (11 or so bits); (2) the checksum recomputed from the book the
  reader keeps instead of stored, which needs Kraken's exact rule; (3) a snapshot message of the whole book mid-file. Rough
  budget: 90,583 adds at about 116 bits, 76,708 deletes at about 25, 154,128 messages at about 25 for times and 32 for the
  checksum: 2.6 MB with stored checksums (48% of the recording), 2.0 MB if they are recomputed (37%). Not built; OBF6's
  price-level model does not fit it.
* Not done: reader speed (third round running).

### Round 16: Kraken level3 byte for byte, with the checksum recomputed instead of stored
* Order ids are uniformly random: every one of the 16 characters carries 5.00 of 5 bits, zstd and lzma leave the 10 raw bytes at
  100.00%, and the id has no correlation with the order's time (-0.002). So 80 bits per new order is a floor.
* Kraken's documented rule for the level3 CRC32 reproduces every checksum after a snapshot once one detail is right: a modify that
  carries a new timestamp moves the order to the back of its level (first attempt without it: 424 misses of 77,752, all starting
  at such a modify; with it 0). Depth 1000; with depth 10 or no truncation the book drifts.
* kraken.py pack()/unpack(): four hours come back byte for byte. Alone 42 to 47% of the recording (2.27 / 2.18 / 2.59 / 2.81 MB
  from 5.47 / 4.66 / 5.55 / 6.26). Without a snapshot in the hour every checksum has to be stored: 645 KB, a quarter of the file.
* pack(text, after=previous file) and `--after`: the book at the end of the hour before is written at the head of the file
  (4,261 orders, 87 KB) and its orders can be named by later events. Hour 05 after hour 04: 2.18 -> 1.72 MB (37%), 0 of 135,582
  checksums stored, and 43,378 new ids instead of more.
* First version cost: message type, counts and flags were coded at one bit a symbol or more (78 KB for what is nearly constant);
  one shape byte per message and Zstandard for flag columns brought the first hour from 2.45 to 2.27 MB.
* Times are 45 bits a message: exchange gap about 21.8 bits and latency about 24 at nanosecond resolution. The exchange stamp's
  last three digits take only 519 of 1,000 values (8.96 of 9.97 bits): about one bit a message is there, not taken.
* Quantities: 42% repeat an earlier quantity exactly, 12% are a whole number of cents divided by the price. Not used yet beyond
  what Zstandard finds in the bytes.
* Not done: reader speed for OBF6 (fourth round running); a proper bit-level coder for the Kraken columns.

### Round 17 (after a pause of about an hour: the usage limit was reached): one merged size pass, tighter Kraken columns, a crash fixed
* Slot blocks without price references now decode and resolve sizes in one pass per chunk (slot_run_m). First version wrong: a size
  coded by its digits was read back from the array the old first pass used to fill, so every such size came back 0 without an
  error; the C harness only checks that a block reads, and the Python check on six Bybit hours caught it. Fixed. Then: 1.6 to 1.7%
  fewer instructions (held-out ETH hour 111.9M -> 110.0M; 17 Dec hour 196.0M -> 192.8M) and 4 to 5% faster back to back (9.4 -> 9.0,
  8.6 -> 8.2 ns a row); Coinbase unchanged (6.0 / 6.1). Under the 3% rule on instructions, so reader speed for Bybit stops here.
  Exact on six Bybit hours in three modes and on t12b.py; 48,000 damaged blocks under AddressSanitizer, no invalid access.
* Kraken: a third column coder (quarter-octave bins) chosen per column where smaller, and quantities through a move-to-front list
  (45% of explicit quantities are a recent one). 2.27 -> 2.21, 2.59 -> 2.53, 2.81 -> 2.74 MB alone; hour 05 after hour 04 1.72 ->
  1.67 MB (36% of the recording). Section KL32; round 16 files (KL31) still unpack. What is left is near its floor: random ids,
  and two nanosecond timestamps a message at about 44 bits.
* A real bug found by fuzzing the Python readers with damaged sections whose checksums were recomputed: the Huffman decoder was
  called from Python with no bound on its input length (huf_dec_pub), and one damaged Bybit section crashed the process. A file
  whose section checksum is intact could not reach it; a file damaged and re-sealed, or read with verify=False, could. Now
  huf_dec_n takes the real length and huf_dec_pub refuses. All three converters also turn any other failure on damaged input into
  ValueError. After the fix: 6,500 damaged recordings through the three converters, only ValueError or a read, no hang.
* obf/tests/test_all.py runs every stored file (arrays, feed order, heartbeats, the three converters, damage).

### Round 18: an installable package and a whole-folder mode
* obf/ is now a package (relative imports, with a fallback so the scripts that put obf/ on the path still work). pyproject.toml and
  setup.py build obf6.c with setuptools as a plain shared library that obf6.py finds and loads with ctypes (OBF_CFLAGS changes the
  compiler flags; the default -O3 -march=native suits a build on the machine that reads). In a fresh virtual environment here:
  `pip install .` builds and installs, `python -m obf.tests.test_all` and `pytest --pyargs obf.tests` pass, and the `obf` command
  packs and unpacks a Bybit hour byte for byte. No licence file: not chosen yet.
* `obf pack-dir IN OUT` packs every recording under a folder into the same layout, Kraken hours of a folder in time order each after
  the one before, writing to a .part file and renaming it, skipping files it does not know and files already packed; `unpack-dir`
  goes back. On copies in /tmp (one Coinbase, one Bybit, two Kraken hours, a trades file and a note): 18.8 MB -> 7.3 MB (39%),
  the second Kraken hour packed after the first; a second run skipped everything; unpack-dir gave four identical recordings.
* Kraken timestamps, both ideas below the 1% bar and dropped: the latency change coded apart for zero and non-zero exchange gaps
  43.89 -> 43.79 bits a message (0.2%); the last three digits of the exchange nanoseconds through a dictionary made it worse (22.37
  against 21.61 bits for the gap), because the digits that occur still carry 8.96 bits. The receive nanoseconds are noise (9.96 of
  10 bits). The timestamps are at their floor for this kind of coding.

### Round 19: pack-dir on messy folders, a full day, and packing speed
* Messy folder of copies (two adjacent Kraken SOL hours, one from another day, the second hour renamed to ETH/USD, an empty file, a
  .zst cut in half, a file that is not JSON, a Coinbase hour cut mid-line): no crash before or after. Two things were wrong and are
  fixed. A cut-short .zst was packed silently from the part that could be read (zstandard's stream reader does not complain at a
  truncated frame); now each frame is checked to end, pack-dir packs the readable part with a CUT SHORT line, and `obf pack` refuses.
  Kraken chaining went by sorted order alone and only avoided a wrong chain by luck; now it keeps the last file per symbol and
  chains only when the earlier hour ends within a minute of the later one's start. A wrong chain could never change the text that
  comes back (pack checks that), only cost space. All six packed files unpack to the text of their source.
* `obf pack` also writes to a .part file and renames it, like pack-dir.
* Full Coinbase day through pack-dir: 22 hours, 123.2 MB -> 61.7 MB (50%), 79 s, peak memory 1,474 MB.
* Packing speed: cProfile made the Coinbase row parser look like 44% of the time; replacing it with one validating regular
  expression made the parser 15% faster and the whole pack no faster (5.2 s either way back to back), with identical output.
  Kept for being simpler; packing speed not pursued further.

### Round 20: a review as a newcomer would do it
* The plan for this round asked for a separate reviewing agent; the owner had not asked for sub-agents, so the review was done here,
  from the shipped zip only: unzip, fresh virtual environment, pip install, pack-dir and unpack-dir on one Coinbase, one Bybit and
  one Kraken hour, SHA-256 of the text compared outside the package. All three identical (2.90 MB, 2.80 MB, 2.53 MB packed).
* The README had stale or wrong statements, now fixed: `import obf6` and a gcc line where an installed user needs `from obf import
  obf6`; a Files list naming scripts that are not in the package; a command line section that said Coinbase and Bybit only and to
  run it from the folder above; Kraken's section given as KL31 (now KL32); the Coinbase day quoted as both 108 s (two processes at
  once in round 15) and 79 s (pack-dir); "Not done" still listing per-order feeds; an instruction count from before round 17; the
  test command for an installed package. SPEC's heading for section 10c said KL31.
* Numbers rechecked against the current code: Bybit 17 Dec 04h 3,242,901 bytes (3.24 MB as stated); held-out arrays 16.99 and 14.97
  bits a row as stated; Kraken 2.21, 1.67 and 2.53 MB and the Coinbase day's 61.7 MB match runs of rounds 19 and 20.

### Round 21: more Coinbase days and symbols, a build for any processor, and Kraken as arrays
* Coinbase beyond 22 Nov BTC: BTC-USD of 26 Nov and ETH-USD of two other days, an hour each (read-only from Drive). All three come
  back byte for byte with no change to the code: 49, 50 and 50% of the recording (zstd -19 alone: 78 to 76%). As arrays with
  price references, 24.08 and 23.39 bits a row against Pcodec's 30.36 and 30.28 (21 and 23% smaller), in line with the held-out
  hours of 22 Nov.
* The C part built only with BMI2 (a bit-extract instruction used in every hot loop) and, on the row-by-row path, one AVX2 store
  loop without a guard. Now a plain C version of each is used when the processor lacks them, and NOSIMD is set on its own when
  AVX2 is absent. A build for generic x86-64 has no AVX2 or BMI2 instruction in it (objdump), passes the tests, reads every file
  exactly and writes byte-identical files; it reads 34 to 37% slower (11.0 / 8.2, 8.2 / 6.0, 9.7 / 7.4 ns, back to back).
  20,000 damaged blocks through it under AddressSanitizer: no invalid access. ARM untried.
* kraken.read(): per-message and per-event arrays from a packed Kraken file without making text, 0.3 s an hour against 1.6 to 1.9 s
  for the text; checked event by event against the text on an old (KL31) and a new (KL32) file, 322,323 events, no mismatch.
  The decoding of the columns is now shared (_columns) by read and unpack; round trips, tests and fuzz rerun after the change.

* 18 Dec: the owner chose the MIT licence; LICENSE added to the project and pyproject.toml.

### Round 22: one interface for any order book feed
* At the owner's request the three venue modules became one abstract interface (obf/lob.py): a venue subclasses LevelFeed or
  OrderFeed and implements sniff, configure, parse and render (plus id_to_bytes and id_from_bytes for per-order feeds, and
  optionally checksum, order_token, depth, modify_keeps_place). Everything else is shared: a price-level codec (OBF6 blocks, ORD1 when
  the feed's listing is not sorted, named extra columns), a per-order codec (the round 17 Kraken codec made generic: ORD2 and OBK1),
  records for structured non-book lines, the per-line check, the starting book, obf.load, the command line. Coinbase, Bybit and
  Kraken are now adapters of 45 to 75 lines in obf/venues/; the round 21 modules live on in obf/legacy/ to read older files.
* New: during pack every line is parsed and rendered again and kept as text if that does not give it back, so an adapter can be
  loose. Costs packing time: Coinbase hour 10 7.6 s against 5.5, Bybit 7.7 against 4.7, Kraken 11.5 against 8.1.
* Same results as before on full hours, all byte for byte: Coinbase 10 4,286,146 bytes (old 4,285,990), ETH 1.656 MB (same), Bybit
  3,242,954 (old 3,242,901) and 1,743,542 (old 1,743,489) once each extra column picks values or running totals, whichever is
  smaller; Kraken 04 2.214 MB (old 2.212), 05 after 04 1.672 (old 1.670), 0 checksums stored.
* obf.load(data) gives arrays for every venue with price_scale and size_scale; checked against the text for Coinbase (feed order)
  and Bybit (u, seq, cts) and against round 21's Kraken reader on every array. A first version gave two arrays the same name.
* A test defines a made-up CSV venue in fifteen lines and round-trips it. Fuzz: 1,500 damaged per-order files through unpack and 800
  through load, only ValueError or a read. Messy folder through pack-dir: as in round 19, six of six identical.
