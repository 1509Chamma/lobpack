# The Carnet file format (prototype, 17 Dec 2026)

Everything is little-endian. "Bit stream" means bits appended from the least significant bit of each byte upward; a value of w bits
occupies w consecutive bit positions, low bit first. The reference code is carnet/level_blocks.c (reader `carnet_scan`, writer `enc6`) and carnet/level_blocks.py.
This layout changed often during development (see bench/HISTORY.md). From 0.23.0 on, every file written in a stable layout stays readable by later versions: a change means a new version tag, never a new meaning for an old one (see README, compatibility promise).

## 1. What is stored
A sequence of **messages**. Each message has a receive time (ns), an exchange time (us), and a list of **rows**: side, price (whole
number of ticks, 1 to 2^30-1) and size (whole number of units, 0 to 2^56-1; 0 removes the level). Inside a message the rows are kept
in one fixed order: bids from the highest price down, then asks from the lowest price up, each price at most once per side.
Optionally: the order in which the feed itself listed the rows (section ORD1) and heartbeat lines (section HBT1).

## 2. File
    "OBF6" | u32 blocks | blocks x { i64 first_recv_ns, i64 bytes, i64 rows, u64 xxh64 of the block } | u64 xxh64 of all bytes so far
    | the blocks, back to back | sections
The first four bytes are left over from the project's first name (obf, order book format). They stay, because a reader recognises a
file by them.

A section is `4-byte tag | u64 payload bytes | payload | u64 xxh64 of tag, length and payload`. XXH64 is the standard one, seed 0.
Blocks are independent: any block can be decoded without the others. The writer starts a new block every 600 s of receive time.

## 3. Block
    "OBB6" | i64 M messages | i64 n rows | i64 t0 | i64 min_gap | i64 min_delay | i64 scale | u32 21 | u32 flags
    | 21 x { u8 kind, u32 stored bytes, u32 raw bytes } | the 21 stream bodies, back to back
flags: bits 0-7 `sg`, bits 8-15 `sl` (section 5), bit 16 set if price references are used (section 7), bit 18 set if the exchange
time is coded by its step and bit 19 if that step is in units of 1000 (section 5). Bit 17 is set in a block of changes between
snapshots (section 3b; only in files of the `snapshots` layout): a reader rejects such a block unless it rebuilds snapshots as
section 3b says. Bits 20 to 31 are reserved: a reader must refuse a block that sets any of them, so that a block kind added later
is never misread as an old one. Readers of 0.28.0 and earlier check none of these bits, which is why files with bit 17 also carry
a layout name those readers refuse (section 10e).
Stream kind 0: stored as is. Kind 3: one byte, repeated `raw` times. Kind 2: Huffman (section 4).
Every bit stream ends with 8 zero bytes that are part of it.

| # | name | one entry per | content |
|---|---|---|---|
| 0, 1 | nb, nb bits | message | number of bid rows: count code (below) |
| 2, 3 | na, na bits | message | number of ask rows |
| 4 | gap_high | message | section 5 |
| 5 | delay_high | message | section 5 |
| 6 | time_escapes | escape | u32 each |
| 7 | time_record | message | bit stream, fixed width |
| 8 | pos_first | side present in a message | price symbol of the side's first row |
| 9 | pos | every other row | price symbol |
| 10 | size_sym | kept row | size symbol |
| 11 | dollar_corr | dollar size | 1 byte |
| 12 | samedollar_corr | same-dollar size | 1 byte |
| 13 | escapes | size symbol 255 | u16 size id |
| 14 | dictionary | up to 255 entries | u16 size id each; symbol i means entry i |
| 15 | samedollar_row | same-dollar size | 1 byte |
| 16 | ref_bin | price symbol 248 | bin |
| 17 | bits_first | | raw bits of stream 8 |
| 18 | bits_pos | | raw bits of stream 9 |
| 19 | bits_size | | raw bits of stream 10 |
| 20 | bits_ref | | raw bits of stream 16 |

## 3b. Blocks of changes between snapshots (flag bit 17, layout `snapshots`)
In a file of the `snapshots` layout every message the user wrote is a whole snapshot of the book: every level of the top D, or
of the whole book, in the usual row order. A block whose bit 17 is clear stores those snapshots as they are, and may list a
level with size 0. A block whose bit 17 is set stores, for each snapshot, its changes from the snapshot before it in the same
block (so none of its snapshots may list a level with size 0, which would read as a removal):
* message 0 of the block holds its first snapshot whole (the block is independent of the ones before it);
* message m > 0 holds, in the usual row order, every level of snapshot m whose size differs from snapshot m-1 or that snapshot
  m-1 did not have, and, with size 0, every level of snapshot m-1 that snapshot m does not have. It may have no rows.
Times, counts and every stream keep their meaning; the rows of a message are its change rows. To rebuild snapshot m, merge
snapshot m-1 with message m side by side, best price first: a row replaces the level at its price, and a row of size 0 removes
it. A reader must check that the rows of each side of a message are strictly best first (the reference reader rejects the block
otherwise) and bound the rows it makes by the file's row count. The writer encodes every block both ways and keeps the smaller;
a block whose snapshots list a level with size 0 is always written whole. Reference: `snap_diff` and `snap_rebuild` in
carnet/level_blocks.c, carnet/snapshots.py.

**Count code** (streams 0-3): a symbol s below 200 is the value s. Otherwise let b = s - 199; read b-1 bits x from the bits stream;
the value is 2^(b-1) + x + 199.

**Bin code** (used for distances and amounts): a value v >= 0 becomes u = v+1, b = floor(log2 u). If b < 2 the bin is 4b + (u - 2^b)
and there are no raw bits. Otherwise the bin is 4b + (bits b-1 and b-2 of u) and the low b-2 bits of u are written raw.
Reading: base = 2^b + sub for b < 2, else (4+sub) * 2^(b-2), with b = bin >> 2 and sub = bin & 3; u = base | raw; v = u - 1.

**Zigzag**: a signed c is stored as (2c) xor (c >> 63); a "correction byte" is the zigzag of a number from -8 to 8.

## 4. Huffman stream
    u8 mx (largest symbol used) | ceil((mx+1)/2) bytes of code lengths, 4 bits per symbol, even symbol in the low half
    | 7 x u32 byte sizes of parts 0-6 | parts 0-7 | 8 zero bytes
Symbol i of the stream lies in part i mod 8. Code lengths are 1 to 11 (0 = unused) and fill the code space exactly. Codes are
canonical: taken in order of (length, symbol), each one more than the last, shifted left when the length grows. A part is a bit
stream written most significant bit first (the first code bit is bit 7 of the first byte), padded with zero bits to a whole byte.

## 5. Times
us = recv_ns div 1000, ns = recv_ns mod 1000. scale = 1000 if every us and every exchange time is a multiple of 1000, else 1.
gap(m) = (us(m) - us(m-1)) / scale for m >= 1, min_gap its smallest value, g(m) = gap(m) - min_gap and g(0) = 0.
delay(m) = (us(m) - exch_us(m)) / scale, min_delay its smallest value, l(m) = delay(m) - min_delay. t0 = us(0).
Stream 7 holds, at bit m * (10 + sg + sl), a record of 10 bits ns, then the low sg bits of g, then the low sl bits of l.
Streams 4 and 5 hold min(g >> sg, 255) and min(l >> sl, 255); a 255 means the true high part is the next u32 of stream 6
(gap before delay, messages in order). sg and sl are at most 20; the writer picks them per block to minimise the block.
With flag bit 18 the field l means something else (the header's min_delay field then holds min_step): eu = 1000 if bit 19 is set,
else 1; step(m) = (exch_us(m) - exch_us(m-1)) / eu for m >= 1, min_step its smallest value, l(m) = step(m) - min_step, and
l(0) = zigzag(us(0) - exch_us(0)). So exch_us(0) = t0 - unzigzag(l(0)) and exch_us(m) = exch_us(m-1) + (l(m) + min_step) * eu.
The writer uses it where it is smaller (a feed whose exchange clock ticks on a coarse grid, such as Bybit's milliseconds).

## 6. Prices
Rows are numbered in order. For the first row of a side: v = zigzag(price - F), where F is the price of the most recent first row of
that side that was coded this way (0 at the start of a block); symbol = bin(v) * 2 + removed, in stream 8, raw bits in stream 17.
For any other row: v = |price - previous row's price| - 1; symbol = bin(v) * 2 + removed, in stream 9, raw bits in stream 18.
Symbols below 248 are these. "removed" is 1 when the size is 0.

## 7. Price references (flag bit 16)
Kept rows are numbered 0, 1, 2, ... through the block, both sides together.
* Symbol 248 (either price stream): a removed row. Read the next bin of stream 16 and its raw bits from stream 20: u >= 1. The price is
  that of the kept row u before the next kept row to come (the row that created the level being removed). It is on the same side.
* Symbol 254: a kept row whose size is a copy (section 8). Its price is the price of the row the size is copied from.
A first row coded by 248 or 254 leaves F unchanged. Neither symbol has raw bits in streams 17 or 18.
The reference writer uses them only when asked: in every block (`refs=True`), or in the blocks they make more than 3% smaller
(`refs='auto'`); a reader needs nothing new.

## 8. Sizes
Each kept row has one symbol in stream 10: an index into the dictionary, or 255 followed by a u16 id in stream 13. Ids:
* id < 832, **digits**: tz = id >> 6, z = id & 63 (z >= 1). Read z-1 raw bits x. size = (2^(z-1) + x) * 10^tz.
* 832 + bin, **copy**: u from the bin code. size = the size of kept row k - u, where k is this row's number.
* 960 + bin, **dollars**: D = u - 1 from the bin code. size = floor((D * 10^10 + floor(p/2)) / p) + the next correction of stream 11,
  p being this row's price.
* 1088, **same dollar value**: r = next byte of stream 15, source = kept row k - 1 - r.
  size = floor((size_src * price_src + floor(p/2)) / p) + the next correction of stream 12.
* 1216 + bin, **change at this price**: z = u - 1 from the bin code, change = (z >> 1) xor -(z & 1). size = change + the size of
  the last earlier kept row of this block whose price fell in the same slot. A row's slot is (price mod 4096) on its side: 4,096
  slots for bids and 4,096 for asks. Every kept row takes over its slot, whatever its kind; removals do not touch the slots.
  The writer uses this id only where such an earlier row exists. (Feeds where a level's size keeps changing: on a Bybit top-50
  window 88% of rows are such changes.)
* 1344, **back to the size before** (from version 0.26): no raw bits. size = the size of the kept row that held this row's slot
  before the last one did (the slot's previous size). Feeds where a level's size flickers between two values: on Bybit ETH,
  about 38% of rows. The writer uses this id only where both rows exist. Readers before 0.26 reject such blocks as damaged.
All raw bits are in stream 19, in kept-row order. The dollar rules assume prices in cents and sizes in 1e-8 (10^10 = 100 * 10^8);
with other units they still decode, they just stop being chosen by the writer.

## 9. Section HBT1: heartbeats
    u32 count | 4 columns: recv_ns, time_us, sequence, last_trade_id
A column is `u8 kind, u32 stored, u32 raw` and a body (kinds as in section 3). Raw bytes: for each value its difference from the
previous one (the first from 0), zigzag, in 7-bit groups from the low end, the top bit of a byte set when more groups follow.

## 10. Section ORD1: the feed's own listing order
    u8 grouped | u32 kmax | u32 blocks | blocks x u32 byte length | one bit stream per block
A group is one side of one message if grouped = 1 (the feed listed all bids of a message before its asks), else one whole message.
If kmax is not 0, groups of more than kmax rows are not stored here: their feed order is taken to be the stored order.
For a group of k rows, and for t = 0 .. k-2: r(t) is the position, among the stored rows of the group the feed has not listed yet,
of the row the feed listed t-th; 0 <= r(t) < k - t. These numbers are packed in order as mixed-radix integers:
acc = 0, rad = 1; before taking (r, radix), if rad > floor(2^62 / radix), write acc in bitlength(rad - 1) bits and reset;
then acc = acc * radix + r, rad = rad * radix. A final write flushes the last one.

## 10b. Sections XTR1, META and LIN1 (whole recordings)
XTR1, extra whole-number columns: u16 count, then per column u8 name length and the name (UTF-8), then per column the layout of
one HBT1 column (u32 n, then { u8 kind, u32 stored, u32 raw } and the body: zigzag differences in 7-bit groups).
META: a JSON object (UTF-8). bybit.py writes venue, topic, symbol, price_decimals, size_decimals, price_unit, size_unit, lines,
other_lines; a price in the text is price * price_unit with price_decimals decimals, a size likewise.
LIN1, lines kept as text: u32 length of the positions column, the positions column (layout as above: the line number of each kept
line in the recording), then one Zstandard frame holding those lines back to back.
With these three, bybit.unpack() rebuilds a Bybit orderbook recording byte for byte; bybit.pack() checks that before it returns.
coinbase.py does the same for Coinbase level2 recordings: META holds venue, product_id, price_decimals, size_decimals, lines,
other_lines; XTR1 holds one column, heartbeat_line (the line number of each heartbeat); the heartbeats are in HBT1 and the
listing order of every side in ORD1. A line is an update line, a heartbeat line or a kept line, told apart by line number.

## 10c. Sections KL32 and KLB1 (Kraken level3, kraken.py)
A Kraken level3 file has no blocks ("OBF6", u32 0, the index checksum) and the sections KL32 (KL31 in early files, which
lack the qty_ref column and are still read), optionally KLB1, META and LIN1. Quantities are given through a move-to-front list of
the last 4,096 distinct ones: qty_ref is 0 for a new quantity (then the next value of qty) or 1 + its place in the list.
A column is coded in one of three ways, whichever is smallest: 7-bit groups then Huffman; high part Huffman and low bits raw; or
quarter-octave bins (as in section 6) Huffman coded with the bits below the bin packed raw, low bit first.
This section is described by the code (kraken.py, about 250 lines of Python) rather than here: it is new and its
column coders are placeholders (7-bit groups with Huffman or Zstandard, or a Huffman-coded high part with packed low bits).
The rules that matter for another implementation: the event code byte is kind (0 add, 1 delete, 2 modify, 3 snapshot entry)
+ 4 if the id was seen before + 8 if the price equals the known one + 16 if the quantity does + 32 * (0 timestamp equals the
message's, 1 equals the order's known timestamp, 2 stored); a known id is given as the number of events since it was last seen;
the book for the CRC32 keeps each level's orders in arrival order, moves an order to the back of its level when a modify
carries a new timestamp, is cut to the subscribed depth after every message, and the CRC32 is over the digits of price and
quantity (no point, no leading zeros) of every order of the ten best ask levels, then of the ten best bid levels.

## 10d. Whole recordings (schema lob1, carnet/lob.py)
META holds "schema": "lob1", "venue" (a registered Feed's name), "model" ("levels" or "orders"), "lines" (the recording's line
count), "text_lines", and whatever the venue's configure() returned (at least symbol, price_decimals, size_decimals).
Every line of the recording is one of three things, told apart by line number: kept as text (LIN1 holds their numbers and the
lines), a record (XTR1 column rec.KIND.line holds the line numbers of each record kind), or else the next message, in order.
XTR1 column names: msg.FIELD (a price-level feed's per-message whole numbers), rec.KIND.FIELD (record fields), exch_ns_rem (the
nanoseconds below the microsecond of exchange times, present only if any is nonzero). A name ending in "~" holds the running
total of the column, which the reader takes differences of.
levels: the messages are the price-level blocks of the file, with prices divided by META price_unit and sizes by size_unit (the largest
whole numbers that divide them all); ORD1 is present when the feed does not list rows bids best first then asks best first.
orders: section ORD2 is u32 column count (14), u32 id size, 14 u32 lengths, then the columns of section 10c in that order
(times, shape, type, n_bids, n_asks, checksum flag (0 recomputed, 1 stored, 2 the feed has none), stored checksums, event codes,
new ids at id size bytes each, ages, prices, qty_ref, qty, old timestamps). OBK1, if present, is the starting book: u32 count,
the ids, then side, price differences, quantities and timestamps below the latest one, then that latest timestamp (i64).
The book used for checksums applies events as section 10c says, with the venue's modify_keeps_place and depth.

## 11. What a reader must check
Every length and count against the block; every bit position against the end of its stream; Huffman code lengths (they must fill
the code space); a reference, copy or slot must point at an earlier kept row. The reference reader does, and fuzz6.c tests it.

## 10e. DataFrame files (carnet.write, schema frame1)

A file written by `carnet.write` is a container as in section 2 (levels and snapshots layouts: the blocks of the price-level codec,
with blocks of changes (section 3b) only in the snapshots layout; other layouts: no blocks) followed by sections: COLS (columns stored by themselves), ORDC (the experimental per-order codec, itch layout),
XTR1 (extra per-message columns of the levels layout) and the file description.

The file description is a JSON object with "schema": "frame1", "layout", "rows", "order" (column names in the order written),
"dtypes" of the codec's columns, "extra" (for each column in COLS: decimals, kind, dtype) and layout settings
(levels and snapshots: price_decimals, size_decimals, price_unit, size_unit, first_msg, exch_rem, msg_ids; itch: version, coder).
"layout" is "levels", "snapshots" (from 0.29.0), "itch" or "columns". A "note" says why a table was stored in
another layout than the one asked for. Readers before the snapshots layout refuse its files with an error (they find none of
its columns); later readers refuse any layout name they do not know.
- From 0.25.0 it is stored in a section tagged `MTZ1`: the JSON written without spaces (separators `,` and `:`), compressed
  as one zstd frame that states its content size. A reader rejects a frame that declares more than 1 MiB.
- Files from 0.23.0 and 0.24.x store it as plain JSON in a section tagged `META`. Readers accept either; if both are
  present, `MTZ1` wins. Files written by 0.25.0 or later therefore need a 0.25.0 or later reader.

## 10f. Replay checkpoint (section ORCK, from version 0.27, optional)

Files of the `itch` layout with at least 500,000 events carry a section `ORCK` next to `ORDC`. It holds the replay state at event
i0 = n // 2, so that a reader with two threads can replay events [0, i0) and [i0, n) at the same time. Readers that do not know it
ignore it, and a reader may always ignore it. Layout, little endian: u8 version (1); i64 i0; u64 timestamp, running reference
and running match number after event i0 - 1; 16 × i64 positions in the 16 streams; u16 count m, then m × (u8 side, u64 last price
on that side, in price units); i64 L, the number of live orders; then three whole-number streams (section 9's coder) of L values
each: the live orders' references as zigzag gaps from the previous one, their shares, and their prices in price units as zigzag
gaps, all in the order the orders arrived (their age ranks depend only on that order). A reader that uses it must check that
replaying [0, i0) ends in exactly this state (positions, sums, last prices and every live order) and treat any difference as damage.

## 10g. Paged per-order streams with a seek table (ORDC layout version 3, from version 0.29, experimental)

Written by `carnet.write(..., index=True)`; the file description says `"version": 3, "coder": "pcodec"`. Files of versions 1
and 2 are unchanged and still read. Section `ORDC` then holds, little endian:

    u64 n | u64 g | u64 first | u64 0xFFFFFFFFFFFFFFFF | u32 P | u32 C | u8 sorted | u32 h | h bytes: Pcodec wrapped file header
    | u64 t | t bytes: the seek table | the 16 streams' bodies, back to back

The first 24 bytes are as in versions 1 and 2. The all-ones word at byte 24 is there for older readers: a version 2 reader takes it
as the first stream's value count and a version 1 reader as the type stream's count, and both reject the section as damaged
instead of misreading it. From this version on, readers also reject a description version they do not know with a message
that names it. P is the page size in events (2^14) and C the chunk size in events (2^18), the only values allowed for now.
`sorted` is 1 if the event times never decrease read both as unsigned and as signed 64-bit integers, so they all lie on one
side of 2^63 (time ranges are then found by seeking, in the order of the column's type; otherwise they are read whole and cut).

Pages and chunks are cut by event number, not by stream position: page b holds, for every stream, the values that events
[bP, (b+1)P) put in it (section 9's transform), and chunk c holds pages [c C/P, (c+1) C/P). With B = ceil(n / P) pages and
K = ceil(B P / C) chunks, the seek table is one whole-number column (the coder of section 9) of B (1 + 2 x 16) + 16 K values:
the time of each page's first event as zigzag differences from the previous one (the first from 0); for each stream in order,
the number of its values in each page; for each stream, the byte length of each page; for each stream, the byte length of each
chunk's Pcodec metadata. A stream's body is its chunks in order, each chunk its metadata followed by its pages in order. A page
without values has no bytes and its chunk none either if all its pages are empty; a page with values may also take 0 bytes
(Pcodec writes nothing for some constant pages). Values are Pcodec i64 (the uint64 stream values with the same bits), coded at
level 8 with the chunk's pages given as exact page sizes, so every page decodes by itself given its chunk's metadata.
A reader checks that the type and gap streams hold exactly P values per page (n - (B-1)P on the last), that empty pages and
chunks have no bytes, and that the bodies fill the section exactly.

To find the first event at or after a time t: take the last page whose first time is below t, decode that page of the gap
stream (one value per event) and add the gaps to the page's first time.

## 10h. Replay checkpoints for random access (section ORSK, with ORDC version 3, optional)

    u8 version (1 or 2) | u32 K | u32 m | u16 s | s x u8 side | u64 t | t bytes: checkpoint table | m bodies, back to back

Checkpoint j (0 <= j < m) is the replay state after events [0, (j+1) K): (j+1) K < n, and K is a multiple of P. The table is one
whole-number column of m (5 + s) values in version 1 and m (6 + s) in version 2: zigzag differences (from the previous
checkpoint, the first from 0) of the time of event (j+1)K - 1, of the running reference and of the running match number; the
number of live orders; the body's byte length; in version 2 only, the checkpoint's kind (0 full, 1 delta); then for each listed
side the zigzag differences of the last add price on that side (0 if none yet). Every other side's last price is 0. The stream
positions are those of the seek table at page (j+1)K / P. The writer picks K from the book's mean number of live orders at page
boundaries: 2^15 events below 1,000, 2^16 below 16,000, else 2^17 (bench/results/r87_random_access.txt).

A body is made of columns, each a u32 byte length and a Pcodec standalone blob of i64 values (level 8; no bytes if the column has
no values). Columns of orders always come in threes, in arrival order: the references as zigzag gaps from the previous one, the
shares, and the prices in price units as zigzag gaps (the first price from 0).

- **Full** (every checkpoint of version 1; kind 0 in version 2): the live orders as three such columns, the first reference gap
  from 0.
- **Delta** (kind 1, version 2): checkpoint j coded against checkpoint j - 1, its base. The live orders after a stretch of
  events are the base's orders that survived it, in the base's order and at the base's prices, followed by the orders added
  since, in arrival order. The body is a flags byte, then the parts it flags, in this order:
  - bit 0: removed base orders as a bitmap over the base's L orders, ceil(L / 8) bytes, bit i mod 8 of byte i div 8 set if
    base order i is gone; bits from L on are 0;
  - bit 1 (never with bit 0): removed base orders as one column of their positions in the base, each as its gap from the
    previous one minus 1 (the first from -1);
  - bit 2: survivors whose shares changed: one column of their positions among the survivors (gaps minus 1, as above), then
    one column of the zigzag change in shares (new minus old);
  - bit 3: the added orders as three order columns, the first reference gap from the base's last live order (0 if it had none).
  Other bits are 0. Without bit 0 or 1 every base order survives; without bit 3 none was added. The survivors plus the added
  orders must number exactly the table's live count, and shares must stay within a signed 32-bit word.

In version 2, checkpoint 0 is full. The writer stores a delta when the state has the form above (the replay always gives it) and
a full checkpoint at least every 32 checkpoints, so rebuilding one decodes a full body and at most 31 deltas
(bench/results/r93_orders_delta.txt); a reader must not rely on that bound, only on checkpoint 0 being full. Readers know
versions 1 and 2 and must name any other version in their error.

To read events [i, j): take the last checkpoint at or before i (or the empty book at event 0; a delta is rebuilt from the last
full checkpoint before it and every delta after that one), decode pages from its page to
the page of event j - 1 of every stream, replay from the checkpoint and keep events from i on. A reader may read a whole section
in parts that start at checkpoints (to use several threads) and must then check, for every checkpoint a part starts from, that
the replay up to it ends in exactly that checkpoint's state, as for section ORCK; checkpoints no part starts from need not be
read. `write` reads the file back this way before it returns with every checkpoint an edge, each rebuilt from the bytes written,
so every checkpoint, and so every delta, is checked against the replay too. A range read cannot check the
checkpoint it starts from against the events before it; section checksums guard the bytes.
