# Carnet: compact, lossless storage for limit order book data (prototype, 18 Dec 2026)

## Tables (pandas and Polars)

```python
import carnet
carnet.write(df, "book.carnet")                  # a pandas or Polars DataFrame; read back and compared before it is written
df = carnet.read_pandas("book.carnet")            # or carnet.read_polars(...), or carnet.read(...) for numpy arrays
lf = carnet.scan_polars("book.carnet")            # lazy: only the columns a query uses are decoded
```

```
carnet convert book.parquet book.carnet --rename time=ts_recv# also CSV, Arrow, and --from lobster
```

| Layout | Columns | Status |
|---|---|---|
| `levels` | ts_recv, ts_exch (ns), msg, side (1 bid, -1 ask), price, size (integers or exact decimals) | stable |
| `snapshots` | the same columns as `levels`, where every message is a whole snapshot of the book (sampled books); `write(df, layout="snapshots")` | new; stable once released (a golden file is added with the release) |
| `columns` | any integer, boolean or float columns (also the automatic fallback, with the reason recorded) | stable |
| `itch` | Nasdaq ITCH order events: ts, ref, new_ref, shares, price, type, side | **experimental**; smallest with `pip install carnet[itch]` (Pcodec as the stream coder) |

**Part of a file.** `carnet.read(path, start=t0, end=t1)` gives the rows whose time (`ts` for `itch`, `ts_recv` for `levels` and `snapshots`)
is in [t0, t1), and `rows=(i, j)` gives rows i to j - 1; both together give the rows of that range whose time is in [t0, t1).
The answer is always the slice of a whole read. On an `itch` table written with `carnet.write(df, path, index=True)`
(experimental, needs Pcodec) only the pages around the range are decoded, replaying from the nearest stored state of the book:
on QQQ a one-minute window read in about 8 ms instead of 158 ms for the whole file (one thread). The index adds under 1% to the
file (QQQ 0.7%, AAPL 0.5%, thin books 0.4-0.6%), because its checkpoints of the book are stored as a chain of deltas. Whole reads
of large index files are within 3% of files without one on one and two threads (QQQ, AAPL); writes take 0-21% longer on large
books and about 25-35% (a few ms) on small ones (bench/results/r93_orders_delta.txt, bench/results/r96_indexed_reads.txt). Other
files are read whole and then cut.

Extra columns next to a layout are kept. Every value and dtype comes back exactly.

If you sample the book (every second, say) and keep whole snapshots, write them with `layout="snapshots"`: each message lists
every level of the top D or of the whole book, bids best first, then asks best first. Each ten-minute block is stored either as
the snapshots or as the changes between them, whichever is smaller, and `read` always gives the snapshots back. Deep books gain
most: on Coinbase ETH-USD at full depth sampled every second the file is 3.1 times smaller than with `levels` (1.9 times every
five seconds) and 3.7 times smaller than Parquet; at the top 10 the changes are not smaller and the file is the `levels` file.
Reading costs about 10% more than `levels` at full depth, writing up to twice as long. A table that is not in book order is
stored as `levels` instead, with a note saying why. Files of this layout need this version of Carnet or later. On a held-out Coinbase ETH-USD hour
(1,393,128 level updates) the `levels` file is 19.6 bits a row; the same table written by pandas `to_parquet` (zstd) is 48.2.

## Raw recordings

## Quick start
    pip install .                                   # in the folder with pyproject.toml; builds the C part for this machine
    carnet pack-dir recordings/ packed/                # every Coinbase, Bybit and Kraken recording, same folder layout
    carnet unpack-dir packed/ restored/                # the recordings again, byte for byte (.jsonl.zst)
One file is `carnet pack FILE`, `carnet unpack FILE.carnet` and `carnet info FILE.carnet`. Packing checks that the file unpacks to the same
text before it writes anything, and nothing is ever overwritten or deleted. Keep your raw files until you trust it.

| your recordings | as recorded (zstd JSON) | packed | what the packed file keeps |
|---|---|---|---|
| Coinbase BTC-USD level2, 22 Nov, all 22 hours | 123.2 MB | 61.7 MB, 50% | every update, the feed's listing order, heartbeats |
| Coinbase BTC-USD 26 Nov, ETH-USD on two days, an hour each | 3.3 to 3.7 MB | 49 to 50% | the same |
| Bybit orderbook.50, ETH and BTC, 5 hours | 5.1 to 9.0 MB an hour | 34 to 36% | every update, u, seq, cts, pongs |
| Kraken level3 SOL/USD, 4 hours | 4.7 to 6.3 MB an hour | 36 to 46% (36% when packed after the hour before) | every order event; checksums recomputed |

Licence: MIT (see LICENSE).

The C part builds with GCC, Clang and MSVC, on x86-64 and ARM (Linux, macOS on Apple silicon, Windows). On x86-64 a plain
`pip install .` (and every wheel) builds it twice: a baseline copy that runs on any 64-bit machine and an x86-64-v3 copy that uses
AVX2 and BMI2 (any Intel or AMD processor since about 2015). At import Carnet asks the processor and loads the faster copy where
it runs; there the reader is about 35% faster (8.2 against 11.0 ns a row on Bybit, 6.0 against 8.2 on Coinbase).
`carnet.cpu_features()` or `carnet info` (with no file) says which copy is in use, and `CARNET_CPU=baseline` in the
environment forces the baseline one (`docs/decisions/0007-runtime-cpu-dispatch.md`). `CARNET_NATIVE=1 pip install .` builds a
single copy for the processor at hand (`-march=native`) that will not run on an older one; `CARNET_CFLAGS` replaces the flags
of both copies. Every build writes byte-for-byte the same files.

## One interface for any order book feed
Every venue is a small class. A price-level feed (each line says "the size at this price is now q") subclasses `carnet.LevelFeed`; a
per-order feed (each line says "order X was added, changed or deleted") subclasses `carnet.OrderFeed`. The class says how one line of
the recording becomes a message and back, and nothing else: storing it, checking that every line comes back exactly, the starting
book for per-order feeds, loading as arrays and the command line are shared.

    import re, carnet
    @carnet.register
    class MyVenue(carnet.LevelFeed):
        name = 'myvenue'
        @classmethod
        def sniff(cls, head):  return b'"venue":"my"' in head            # does a recording look like this venue?
        @classmethod
        def configure(cls, lines): return dict(symbol='X', price_decimals=2, size_decimals=8)   # what writing it back needs
        def parse(self, line):  ...   # one line -> carnet.LevelMessage(recv_ns, exch_ns, [(is_bid, price, size), ...]) or None
        def render(self, msg):  ...   # the line again, byte for byte

Prices and sizes are whole numbers in units of the feed's last decimal. `parse` may be loose: while packing, every line is
parsed and rendered again, and a line whose rendering differs from the original is kept as plain text, so a mistake in an
adapter costs space, never data. Optional parts: `msg_fields` (extra whole numbers per message, such as sequence numbers),
`records` (other structured lines, such as heartbeats), `refs` (for feeds where orders come and go at the same prices). A per-order
feed also gives `id_size`, `id_to_bytes` and `id_from_bytes`, and may give `depth`, `order_token` and `checksum` so the feed's own
check values are recomputed from the book instead of stored. The three built-in venues are carnet/venues/coinbase.py, bybit.py and
kraken.py, 45 to 75 lines each; tests/test_all.py defines a made-up CSV venue in fifteen lines. `carnet venues` lists what is installed.

## Loading for research
    import carnet
    d = carnet.load(open('10.carnet', 'rb').read())
    prices = d['price'] * d['price_scale']              # in the feed's own units (dollars), the same for every venue
Price-level venues give per message `recv_ns`, `exch_ns`, `n_bids`, `n_asks` and per row `side`, `price`, `size` (bids best
first then asks best first; `load(data, feed_order=True)` gives the feed's own listing order where the file keeps it), plus the
venue's columns (`d['columns']['seq']` on Bybit) and records (`d['records']['heartbeat']` on Coinbase). Per-order venues give per
message `recv_ns`, `ts_ns`, `is_snapshot`, `first_event` and per event `msg`, `is_bid`, `kind` (0 add, 1 delete, 2 modify,
3 snapshot entry), `order`, `price`, `qty`, `ev_ts_ns`, with the ids in `d['ids']` (0.3 s for a Kraken hour).

## Which files read with which version
**Threads.** Writing price levels, reading price-level files of two or more blocks and 500,000 rows or more, and reading
per-order files over 4 MB, use every core by default. Set the environment variable `CARNET_THREADS=1` for single-threaded
work (the benchmark does), or any other number to cap it.

**Compatibility promise (from 0.23.0).** Every file written by 0.23.0 or later in a stable layout (raw recordings with
`"schema": "lob1"`, and the `levels`, `columns` and, once released, `snapshots` table layouts) will be read by every later version. New layout versions may
appear; older ones keep reading, and the golden files in `carnet/tests/golden/` are read and checked on every release. The `itch`
layout is experimental and has no such promise yet. The project is still at 0.x, so keep your raw recordings as well until 1.0.
The promise runs one way: from 0.25.0 table files store their description compressed, so a file written by 0.25.0 needs
0.25.0 or later to read it, while 0.25.0 reads every older file.

Files packed in the lob1 schema
carry `"schema": "lob1"` in their META section. Files packed by earlier prototypes (before the Feed interface) still unpack
through carnet.legacy; to load them as arrays, unpack and pack them again. Price-level blocks from every earlier version read
with carnet.level_blocks. bench/HISTORY.md says what changed when.

## Messy folders
`pack-dir` skips files it cannot read or does not know (empty, not JSON, trades), saying which. A .zst that ends in the middle of a
frame (a recorder stopped mid-write) is packed from the part that can be read, with a line in capitals saying so; `carnet pack` on its
own refuses such a file. Kraken hours are packed after the hour before only when both are the same symbol and the earlier one ends
within a minute of the later one's start, so a missing hour or a second symbol in the folder never chains the wrong files.
A full Coinbase day (22 hours, 123 MB recorded) packs in 79 s with a peak of 1.5 GB of memory.

# The price-level format underneath

Stores every level-2 update of a feed (price, size, side, receive and exchange time), plus heartbeats and, if asked, the order in
which the feed listed the rows. Read compatibility as in the promise above; keep your raw files until 1.0.

    from carnet import level_blocks                       # after pip install . (the C part is built then; no outside C library)
    nb, na, price, size, order = level_blocks.sort_feed(changes_per_message, is_bid, price_ticks, size_units)   # feed order -> stored order
    data = level_blocks.write(recv_ns, exch_us, nb, na, price, size)       # bytes
    cols = level_blocks.read(data)                     # one row per update: recv_ns, exch_us, side, price, size
    same = level_blocks.read(data, flat=False)         # as written: times and counts per message, price and size per update
    part = level_blocks.read(data, start=t0, end=t1)   # only the 10-minute blocks that overlap

Inside a message rows are stored bids best price first, then asks best price first; `write` refuses anything else.

## Options of write()

| option | what it does | size | read time |
|---|---|---|---|
| (none) | every update, in the stored order | 22.70 bits per update (tuning hours) | fastest: about 5 to 6 ns per update in C |
| `refs=True` / `refs='auto'` | a price may name an earlier row (a cancel names the order it cancels; an order placed again names its first placing); `True` in every block, `'auto'` per block only where it saves more than 3%: a size-over-speed setting, off by default | `'auto'`: 5.3 and 5.6% smaller on two Coinbase BTC hours, unchanged on Coinbase ETH and Bybit (bench/results/r88_block_refs.txt) | about 2.2 ns a row more in blocks that use it (26 to 35% on those hours), and 60% slower writes there |
| `slot=None` (default) | a size may be the change from the last size at the same price; used per block only where it saves more than 3% (`True` always, `False` never) | 21% smaller on a Bybit top-50 window, 1.4 to 2.1% on Coinbase if forced | none on Bybit, about 0.5 ns on Coinbase if forced |
| `step=None` (default) | the exchange time as its step from the previous message, per block where that is smaller | about 1 bit per row on Bybit | none |
| `heartbeats=dict(...)` | keeps the heartbeat lines (receive time, time, sequence, last trade id) | +0.15 to 0.27 bits | none (own section) |
| `order=order` | keeps the feed's own listing order inside each side; `read(feed_order=True)` restores it | +2.7 to 3.4 bits | slow path, about 35 ns |
| `order=order, order_max=8` | the same for sides of at most 8 rows only | +0.2 to 0.4 bits | slow path |
| `digits=3` | rounds sizes to 3 significant digits (the only lossy option) | much smaller | |

`read(..., verify=True)` (the default) checks an XXH64 of the index and of every block read; a damaged file raises ValueError.

## Where it stands (Coinbase BTC-USD, 50 ms batches, 22 Nov 2026; held-out hours, one thread)

| | bits per update | read, one row per update | read, as written |
|---|---|---|---|
| Carnet | 24.70 and 21.89 | 8.8 and 7.0 ns | 7.6 and 6.0 ns |
| Carnet with `refs=True` | 22.95 and 20.80 | 11.1 and 9.5 ns | 9.5 and 8.1 ns |
| Pcodec 1.1.0 (default settings) | 30.20 and 26.81 (as written 29.29 and 26.17) | 10.9 and 11.0 ns | 5.0 and 4.4 ns |
| Parquet with zstd | about 44.8 | about 33 ns | |
| the raw recording (JSON lines) | about 357 | | |

The two numbers are the hour sets 7/11/19 and 5/17/23, which were never used for tuning (held7.py). Timings on the test machine
drift by 30% within an hour, so only numbers measured in the same run compare. Pcodec still reads the as-written layout faster.

## What the feed looks like (and why the format is built this way)
* Full depth, about 1,000 price levels a side in view, batched every 50 ms. Half the updates remove a level.
* Most levels hold one order, so the feed is close to an order feed: orders appear, live a median of 450 ms and are cancelled.
  A third of cancels kill an order placed 60 to 120 ms earlier; 10% of updates put back an order that was there before.
* Sizes: 48% of new sizes repeat an earlier size exactly, 7% are a whole number of dollars at the row's price, 12% have the same
  dollar value as a recent row, and the remaining third carry about 23 bits of digits nobody has explained yet.
* Coinbase lists a batch's bids, then its asks, in the iteration order of a hash map: for sides of up to 8 rows that is the order in
  which prices were first touched, up to a rotation (a cancel and its re-placement sit next to each other 74% of the time, against 44%
  for a shuffle); for larger sides it fades into a shuffle (3% against 2% beyond 64 rows).

## Files
In this package: SPEC.md the format, field by field; bench/HISTORY.md how it got here, step by step, including everything that failed;
carnet/lob.py the Feed interface and the two codecs; carnet/venues/ the three built-in venues; carnet/level_blocks.c and level_blocks.py the price-level block
format in C and its Python side; carnet/columns.py the column coders; carnet/legacy/ readers for files packed before the lob1 schema;
carnet/__main__.py the command line; carnet/tests/ small stored files and test_all.py.
The measuring scripts quoted in this README and in bench/HISTORY.md (timing harness, fuzzing, estimates, the held-out runs) are kept in the
working folder they were run from, not in this package.

## A second exchange (Bybit ETHUSDT perpetual, top 50 levels every 20 ms, one hour of 17 Dec 2026, 1.55 million rows)

| | bits per row | read, one row per update | read, as written |
|---|---|---|---|
| Carnet (before the two options above) | 19.54 | | |
| Carnet | 15.40 | 10.0 ns | 9.5 ns |
| Pcodec 1.1.0 | 18.60 as written, 19.67 one row per update | 13.0 ns | 5.6 ns |
| the recording (zstd JSON lines) | 46.2 | | |

One hour only, and it was used to design the two options, so this is not a held-out number (bybit_test.py, bybit_duel.py).
The format is 17% smaller than Pcodec here. With one row per update it reads 23% faster than Pcodec; in the as-written layout
Pcodec is still 1.7 times faster. 94% of the rows here carry a size (51% on Coinbase), and decoding a size is about half the
reader's work on this feed.

## Bybit hours the options were not designed on (bybit_held.py; orderbook.50, 11 to 14 Dec 2026)

| | rows | Carnet bits per row | Pcodec as written | smaller by | read as written, Carnet / Pcodec | one row per update, Carnet / Pcodec |
|---|---|---|---|---|---|---|
| ETHUSDT 13 Dec 02h | 763,381 | 16.99 | 20.92 | 19% | 9.3 / 5.6 ns | 10.2 / 11.0 ns |
| ETHUSDT 12 Dec 06h | 836,347 | 16.78 | 20.97 | 20% | 10.5 / 6.0 ns | 11.5 / 12.2 ns |
| ETHUSDT 11 Dec 23h | 939,318 | 16.53 | 20.05 | 18% | 8.9 / 5.3 ns | 9.7 / 12.3 ns |
| BTCUSDT 13 Dec 03h | 753,692 | 16.46 | 18.39 | 10% | 11.3 / 8.3 ns | 12.2 / 17.2 ns |
| BTCUSDT 14 Dec 03h | 1,371,515 | 14.97 | 16.50 | 9% | 9.7 / 6.3 ns | 11.3 / 14.0 ns |

## Tests
    python -m pytest --pyargs carnet.tests       # after pip install . (pip install pytest first); or python -m carnet.tests.test_all
Every stored file must read back to its expected content, the converters must rebuild the stored recordings byte for byte and
pack them to the same bytes again, and a damaged Kraken file must raise ValueError.

## Command line
    carnet pack 10.jsonl.zst                    # writes 10.carnet and checks that it unpacks to the same text; never overwrites
    carnet pack 05.jsonl.zst --after 04.carnet  # Kraken level3: start from the book at the end of the hour before
    carnet unpack 10.carnet                     # writes 10.jsonl (or -o NAME.jsonl.zst)
    carnet info 10.carnet                       # venue, symbol, times and counts; blocks and bytes per section
    carnet info table.carnet                    # a file from carnet.write: layout, rows, columns with their dtypes,
                                               # bytes per section and the versions that can read it
    carnet pack-dir IN OUT  /  carnet unpack-dir IN OUT [--plain]
It recognises Coinbase level2, Bybit orderbook and Kraken level3 recordings from their first lines. `python -m carnet` does the same.

## Kraken's per-order feed, byte for byte
Kraken level3 lists single orders (add, delete, modify) with a random 16-character order id and a CRC32 of the book per message.
It does not fit the price-level model, so it goes through the per-order codec (section ORD2) inside the same container. An id is written once
(10 bytes); later events name the order by how many events ago it was last seen; a price, quantity or timestamp equal to what is
known about the order costs a flag; and the CRC32 is recomputed from the book the reader keeps and stored only where that fails.

| recording (SOL/USD) | as recorded | zstd -19 | packed alone | packed with `--after` the hour before |
|---|---|---|---|---|
| 12 Dec 04h, 172,240 events (a snapshot arrives at 04:28) | 5.47 MB | 4.42 MB | 2.21 MB, 40% | |
| 12 Dec 05h, 150,083 events | 4.66 MB | | 2.13 MB, 46% | 1.67 MB, 36% |
| another day, 172,447 events, no snapshot | 5.55 MB | 4.46 MB | 2.53 MB, 46% | |
| another day, 193,504 events | 6.26 MB | 5.02 MB | 2.74 MB, 44% | |

The checksum can only be recomputed once the whole book is known: from a snapshot line, or from the book at the end of the hour
before (`carnet pack 05.jsonl.zst --after 04.carnet`, which writes that book, 4,261 orders = 87 KB, at the head of the new
file so it still unpacks alone). With it all 135,582 checksums of hour 05 were recomputed and none stored. What is left in that
file is mostly the two nanosecond timestamps of each message (about 44 bits a message, near their floor; nearly half the file) and
the random order ids (80 bits each, about a quarter), then quantities, references to earlier orders and the starting book.

## A whole Coinbase day, byte for byte
All 22 recorded hours of 22 Nov 2026 (1,334,679 lines, 19,675,372 rows, 816 MB of text): 123.2 MB as recorded (zstd JSON),
61.7 MB in this format, 50.0% (hour by hour 48.1 to 51.2%), every hour unpacked and compared by SHA-256. That is 25.07 bits a
row all in, of which the feed's listing order is 3.4 and the heartbeats 0.15. Hour 10 alone: 8.39 MB recorded, 6.67 MB with
zstd -19, 4.45 MB here without price references. `carnet pack-dir` packed the day in 79 s (one process, peak memory 1.5 GB).

## A Bybit recording, byte for byte
`carnet.pack(text)` turns a recorded Bybit order book hour (JSON lines) into one file and `carnet.unpack(file)` gives the same
bytes back (pack checks this itself). Besides the updates the file
holds Bybit's `u`, `seq` and `cts`, the snapshot flag, and any line that is not a book update (the pongs) as text.

| recording | as recorded (zstd JSON) | zstd -19 of the text | Carnet | of the recording |
|---|---|---|---|---|
| ETHUSDT 17 Dec 04h, 153,003 lines | 8.95 MB | 6.66 MB | 3.24 MB | 36% |
| ETHUSDT 13 Dec 02h, 120,421 lines | 5.37 MB | 3.95 MB | 1.84 MB | 34% |
| BTCUSDT 13 Dec 03h, 120,149 lines | 5.13 MB | 3.65 MB | 1.74 MB | 34% |

Packing takes 2 to 5 seconds an hour of data in Python and unpacking under a second. `u`, `seq` and `cts` cost 1.3 to 2.3 bits
a row on top of the updates (almost all of it is `seq`, which jumps by an unpredictable amount each message).

## Not done
Trades and other channels (a trades recording is skipped), other venues and symbols with other number formats beyond those tested,
ARM (untried), a C API without Python and a reader that streams.
