# Changelog

All notable changes to Carnet are recorded here, newest first, in the style of [Keep a Changelog](https://keepachangelog.com/).
Versions follow [Semantic Versioning](https://semver.org/); before 1.0 the minor version changes with the file format or the API.

## Unreleased

**The project is now called Carnet** (decision 0010). It was called lobpack, and the entries for 0.28.0 and earlier keep that name.
- The package and the command are `carnet`, files end in `.carnet`, and the environment variables start with `CARNET_`.
- `carnet pack` and `pack-dir` give packed recordings the ending `.carnet`, where they wrote `.obf6`. `unpack`, `unpack-dir` and `info` take
  files with either ending, and `unpack-dir` skips tables, which now have the same ending.
- The module `obf6` is now `level_blocks`, and the C functions start with `carnet_`. `OBF_THREADS` is no longer read.
- Files written before open as they did. Tables written now have the same bytes, with one exception: a small `itch` file that uses the
  package's own number coder now says `builtin` in its description, where it said `lobpack`.
- `write(..., coder="builtin")` is the new name of `coder="lobpack"`, which still works.

**Added**
- `level_blocks.write(..., refs='auto')`: a size-over-speed option that chooses price references per block, like the 'size before' kind,
  and keeps them only where they make the block more than 3% smaller. A 10% prefix of each group of six blocks decides whether
  they are worth a full encode. On the eight development hours, two Coinbase BTC hours get 5.6% and 5.3% smaller (all eight
  1.54%) and the other six are byte for byte the same, but the hours that change read 26 to 35% slower and write 60% slower, so
  the default stays `refs=False` and `carnet.write` does not use it. Files are readable by every earlier version (price
  references have always been part of the format).
- `carnet.benchmarks`: a standard benchmark anyone can run against their own format. A format is a class with a writer and a
  reader; the suite measures size, exactness, write and read time (median and worst) and peak memory against carnet, Parquet,
  Arrow and Pcodec, on a sample that ships with the package or on the public Nasdaq ITCH day (downloaded once, never
  redistributed). `python -m carnet.benchmarks`; see `docs/BENCHMARKS.md`.
- Engineering rules (`docs/ENGINEERING.md`): Conventional Commit messages, branch names, pull requests, versions and the
  definition of done, checked in CI by `tools/check_commit_msg.py` and `ruff`.
- Decision records (`docs/decisions/`) for the main design choices.
- A logo, badges, and issue templates for feature requests and research proposals.
- A documentation site built with MkDocs Material from the existing Markdown files: getting started, a user guide, benchmarks,
  the format specification, design decisions, proofs and an API reference generated from the docstrings (`carnet.benchmarks`
  included, beside the guide to benchmarking your own format), plus an `llms.txt` for AI agents. It states two known limits:
  in a `columns` float column of exact decimals `-0.0` reads back as `0.0`, and an `itch` table with an event type other than
  `AFECXDU` raises `ValueError` rather than falling back to `columns`. `pip install ".[docs]"` and `mkdocs serve` to preview
  it; CI builds it on every push.
- Fuller docstrings for the public functions and the venue classes.
- The `snapshots` layout for sampled books: `carnet.write(df, layout="snapshots")` stores whole snapshots as the changes
  between them wherever that is smaller, block by block, and `read` gives the snapshots back. 3.1 times smaller than `levels`
  on Coinbase ETH-USD at full depth every second, never more than a few bytes larger (decision 0006). `carnet info`
  describes these files too, with how many blocks store changes between snapshots.
- Random access for the experimental per-order (`itch`) layout: `write(..., index=True)` stores paged streams, a seek table and
  replay checkpoints, and `read(path, start=, end=, rows=)` returns a time or row range by decoding only the pages it needs
  (QQQ: one minute in about 8 ms instead of 158 ms for the whole file). `start`, `end` and `rows` work on every file; files
  without an index are read whole and cut. Index files are 0.4-0.7% larger than files without one.

**Performance**
- `carnet.read`, `read_pandas`, `read_polars` and `scan_polars` decode the blocks of price-level and snapshots files of 500,000 rows or
  more on every core (or `CARNET_THREADS`), as the writers already did; the table is the same for any number of threads. Files are unchanged.
- The replay checkpoints of a per-order index are stored as a chain of deltas, each against the one before, with a full one
  every 32: the index costs QQQ +0.74% and AAPL +0.45% of the file instead of +10.4% and +20.2% with full checkpoints. Range
  reads take 0.05-0.9 ms longer to rebuild their checkpoint (bench/results/r93_orders_delta.txt, docs/decisions/0009).
- Whole reads of per-order files with an index are as fast as of files without one: on two threads one thread decodes pages while
  the other replays, and the streams' checksum runs beside the decoding (QQQ +3% instead of +28%, AAPL level instead of +26%);
  writes with an index replay the table once for their page marks and check every checkpoint inside their read-back read (QQQ
  +14% instead of +27% on one thread, AAPL level instead of +15%). Files are unchanged (bench/results/r96_indexed_reads.txt).

**Fixed**
- `scan_polars`: a query that limits the rows of the file itself, such as `.head(5)`, now returns that many rows. It returned whole batches
  (every row of a table of up to a million rows) with no error. Queries without a row limit were right.
- `scan_polars` works with Polars 1.25 and newer. It passed `register_io_source` two arguments that only Polars 2 knows, and raised
  `TypeError` on 1.x. Older versions, which get `.slice()` over such a source wrong themselves, are refused with a clear message.
- The price-level block reader now refuses blocks that set a header flag bit it does not know (bits 20-31 are reserved,
  and bit 17 is accepted only where the caller rebuilds snapshots), so a block kind added later can never be misread as an old one.
- The price-level block reader fills its lookup tables under a lock. Two threads that decoded the first blocks of a process at the same
  time could see them half filled, on processors that reorder stores (ARM). A damaged header no longer causes an undefined shift.
- `carnet.write` takes a price-level table in which a message has no exchange time (0) or one more than 71 minutes away from its receive
  time. It refused the whole table with "internal error: column 'ts_exch' does not read back exactly". `level_blocks.write` with blocks longer than
  71 minutes stored a wrong time after a long silence; it now stores the right one. The format and the reader are unchanged.
- `carnet info` no longer crashes on files written by `carnet.write` (every layout: levels, columns, itch). It looked for the
  section that only whole recordings have. It now describes those files (layout, rows, columns with their dtypes, blocks, bytes
  per section and which versions can read them), adds blocks and bytes per section to its description of recordings, and gives a
  one-line error instead of a traceback for files that are not carnet files or are damaged (every block's checksum is
  checked). The same description is available from Python as `carnet.fileinfo.describe(buf)`.

**Format**
- Flag bit 17 of a block marks a block of changes between snapshots (docs/SPEC.md section 3b), written only in the new
  `snapshots` layout. Files in every other layout are unchanged; older versions refuse `snapshots` files with an error.
- Per-order layout version 3 (section `ORDC`) and section `ORSK` version 2 (full and delta checkpoints), written only with
  `index=True` (docs/SPEC.md 10g, 10h, docs/decisions/0008 and 0009); `ORSK` version 1 (full checkpoints only) still reads.
  Readers before this version reject such files as damaged rather than misread them; files of versions 1 and 2 and default
  writes are unchanged, byte for byte.

**Changed**
- The tests run on synthetic market data only. `carnet/tests/make_samples.py` makes seeded Coinbase, Bybit and Kraken
  recordings and an ITCH-style per-order table with the same line formats, awkward lines and event mixes as the recordings they
  replace, and the files that stand for earlier versions (`synth_*.obf6` and the `synth_*` golden files) were written from them by
  those versions. Python and C line and branch coverage of the test suite is unchanged. The per-stock table and live-order curve
  of the full-market study are no longer shipped (they derive from Nasdaq's data, which is not redistributed).
- The C core builds with MSVC and on ARM, so carnet now installs and is tested on macOS (Apple silicon) and Windows as well as
  Linux. A default build targets a baseline 64-bit processor, so wheels run anywhere; `CARNET_NATIVE=1` builds for the
  processor at hand (`-march=native`), as the default did before. Files are byte-for-byte the same on every platform.
- `read` names an unknown layout in its error ("a newer carnet reads it") instead of reporting a damaged file, the codec
  (`level_blocks.read`) refuses blocks with flag bit 17 unless asked for the stored changes, and `write` rejects a layout name it does
  not know instead of storing the table column by column.
- On x86-64 the C core is built twice, for a baseline processor and for x86-64-v3 (AVX2, BMI1, BMI2, LZCNT, POPCNT), and carnet
  loads the second where the processor has those features, so wheels run anywhere and still take the AVX2 and BMI2 paths on
  processors from about 2015 on. `carnet.cpu_features()` and `carnet info` (with no file) say which build is in use;
  `CARNET_CPU=baseline` forces the baseline one. Files are byte-for-byte the same either way. The timing and write-memory
  scripts under `bench/` record the build they ran (`carnet_build` in each result's manifest).
- `write(..., coder='obf')` still works and means the package's own whole-number coder.

## 0.28.0 (18 Dec 2026)

**Changed**
- The project is now called **lobpack** (it was obf, "order book format"): `pip install lobpack`, `import lobpack`, the command
  `lobpack`, and the environment variables `LOBPACK_THREADS` and `LOBPACK_CFLAGS` (`OBF_THREADS` is still read). Files are
  unchanged: their internal markers stay as they were, so every file written by earlier versions still reads, and `.lobpack` is
  the suggested file extension.

## 0.27.9 (18 Dec 2026)

**Changed** (no format change; files are byte-for-byte the same)
- `write` now checks a price-level file one ten-minute block at a time while reading it back, through the same code as `read`, instead
  of decoding the whole table at once; and it no longer checks the book order twice (the DataFrame layer already does). Peak write
  memory on one thread falls from 89 to 43 MB (Coinbase ETH, one hour) and from 148 to 82 MB (Bybit BTC); with two threads from
  155 to 119 MB and 222 to 152 MB. Writes are 11 ms and 31 ms faster in paired runs (95% intervals 3-19 and 14-50 ms).

## 0.27.8 (18 Dec 2026)

**Changed** (no format change; files are byte-for-byte the same)
- Price-level writer: its three hash tables start at 4,096 slots and double at half full, instead of being sized for every row of
  the block. They hold only distinct sizes, prices and (size, price) pairs, which on the development hours filled 1-10% (sizes,
  prices) and at most 36% (pairs) of the old tables. Writes are 8-20% faster on seven of eight hours (level on the eighth), and peak
  write memory with two threads falls from 181 to 155 MB (Coinbase ETH) and 247 to 222 MB (Bybit BTC).
- If memory runs out while encoding a block, `write` raises MemoryError.

## 0.27.7 (18 Dec 2026)

**Changed** (no format change; files are byte-for-byte the same)
- Price-level writer: its three hash tables (by size, by price, by both) are cleared once per block instead of once per pass. Later
  passes add an offset to every row number they store, so entries from an earlier pass count as empty. Clearing was a third of the
  encoder's instructions on a Bybit block. Bybit hours write 4-8% faster (by_ETH_21 0.65 -> 0.60 s); Coinbase is level.

## 0.27.6 (18 Dec 2026)

**Changed** (no format change; files are byte-for-byte the same)
- Price-level writer: the search for an earlier row with the same dollar value tests four candidate rows at once with AVX2 before
  the exact test, nearest row first as before. Coinbase ETH hours write 12-15% faster (0.47 -> 0.40 s for 09h); Bybit hours,
  where the search rarely runs, are unchanged.

**Fixed**
- Undefined behaviour reported by UBSan in the writer: three zigzag encodings shifted negative signed integers left. They now
  shift unsigned values; the bits produced are the same.

## 0.27.5 (18 Dec 2026)

**Changed**
- `itch` layout (experimental): the writer tries both stream coders only on tables of up to 15,000 events (was 100,000); above
  that it uses Pcodec, which was 3.8-5.8% smaller on every development stock from 17,000 events up. Writes of 40,000-90,000-event
  tables take 7-14 ms instead of 0.2-0.5 s, with the same bytes on all 11 development stocks.
- Where both are tried, the package's own whole-number coder is kept only if it is more than 1% smaller, since Pcodec files read
  faster at these sizes. On the development stocks this changes one file (9,583 events: 0.1% larger, read 38.7 -> 34.6 ns an event).
  Files written before read as before.

## 0.27.4 (18 Dec 2026)

**Changed** (no format change; files are byte-for-byte the same)
- `lobpack.read` of price-level files: the sections are parsed and checked once instead of three times, the file description is
  decompressed once per distinct file description and then copied, and the C reader now writes the per-row receive times,
  exchange times and sides itself in the same pass as the per-message columns. Reads of 100-message files take 45 us less
  (122 to 76 us on Coinbase ETH, 100 to 55 us on Bybit BTC), and a whole hour reads 7-11% faster (paired runs).

## 0.27.3 (18 Dec 2026)

**Changed** (no format change; files are byte-for-byte the same)
- `itch` layout (experimental): the writer's table from order reference to live order now grows with the live orders instead
  of being sized for every order in the file (96 MB on QQQ, now at most 192 KB, which stays in cache). Event types are looked
  up in a table instead of with `strchr`, and prices skip the division when the tick gcd is 1. The order-to-stream step on QQQ
  goes from 84 to 50 ns an event; whole writes from 0.92 to 0.67 s on one thread and 0.72 to 0.53 s on two, with peak write
  memory down by 25 to 75 MB. Streams are identical on all 11 development stocks; reads are unchanged.

## 0.27.2 (18 Dec 2026)

**Changed** (no format change; files are byte-for-byte the same)
- `itch` layout (experimental): with two threads the writer codes the Pcodec streams and builds the replay checkpoint at
  the same time. QQQ writes in 0.72 s instead of 0.86, AA in 0.066 instead of 0.079 (paired runs); one thread is unchanged.
  Peak write memory on AA rises from 51 to 74 MB with two threads.
- The price gcd that the per-order codec divides by stops as soon as it reaches 1.

## 0.27.1 (18 Dec 2026)

**Changed** (no format change; files are byte-for-byte the same)
- Price-level writer: instead of encoding every 10-minute block both plain and with the slot kinds, it encodes a 10% prefix
  of each group of six blocks both ways and skips the losing full encode where the prefix makes the choice clear. On the
  eight development hours the files are identical; writes are 22-29% faster on Bybit and Coinbase ETH and level on Coinbase
  BTC, where the choice is close and both encodes still run.
- `itch` layout (experimental): the replay looks up an order among the two newest bitmap words without a branch, which hold
  it in about 84% of lookups. Reads are 0.25 ns an event faster on QQQ and 0.6 on AA (paired 95% intervals below zero); the
  other stocks are level.

## 0.27.0 (18 Dec 2026)

**Added**
- `itch` layout (experimental): files with at least 500,000 events carry a replay checkpoint (section `ORCK`, SPEC 10f): the
  book state half way through. A reader with two threads replays both halves at once and checks that the first half ends in
  exactly the checkpoint's state. QQQ (3.45 million events): 43.6 to 23.7 ns an event on two threads, for 29 KB more
  (0.07 bits an event, 0.2% of the file). Older readers ignore the section and read these files as before.

**Fixed**
- A damaged zstd piece or a cut stream in a per-order section raised `ZstdError` or `struct.error`; both are now reported as
  `ValueError` like every other kind of damage.

## 0.26.4 (18 Dec 2026)

**Changed**
- Per-order replay (`itch` layout): each event is now built in registers and written straight into the seven output
  columns, instead of through a 2,048-event buffer; replayed prices are kept in price units, which removes a division on
  replaces and cancels. Same files, same values; reading QQQ, AA, A and AAN was 1.2 to 2.7 ns an event faster in paired
  runs (7 to 9% on the three largest).

## 0.26.3 (18 Dec 2026)

**Changed**
- Reading small `itch` files (the package's own stream coder): the whole section is now decoded in one C call, with
  zstd-compressed pieces handed to Python's zstandard through a callback. A 106-event file read in 68 instead of 163
  microseconds in paired runs, and every stock size tested was faster. Same files, same values; any piece the C path
  does not handle falls back to the previous Python path.
- Writing price levels: the "same dollar value" search now tests each candidate with a floating-point product first and
  only checks the survivors exactly, and rows that already come in book order skip both sorts (the duplicate check is
  implied by the order). Byte-identical files; single-threaded writes of a Coinbase hour went from about 1.4 to 0.8
  seconds and peak extra memory from about 200 to 100 MB.

## 0.26.2 (18 Dec 2026)

**Changed**
- Price-level blocks that use the "change at this price" or "back to the size before" size kinds are now read in two
  tight passes (all size symbols first, then the values in row order) instead of one combined pass. Same files, same
  values; in paired runs it was faster on all six hours whose blocks use these kinds (by 0.3 to 0.7 ns a row, clearly
  so on Coinbase ETH) and no slower on the others.
- Benchmark: `bench/timing.py` now times formats round-robin (every round reads each format once, in a rotating order),
  so drift in the machine falls on all formats alike.

## 0.26.1 (18 Dec 2026)

**Changed**
- Reading `itch` files written with the package's own stream coder (small tables): the Python glue around the C stream
  decoders now passes plain addresses instead of building ctypes pointer objects. Reading a 106-event file went from
  about 278 to 191 microseconds; same files, same values.

## 0.26.0 (18 Dec 2026)

**Added**
- Price-level files: a new size kind, "back to the size before" (SPEC section 8, id 1344). A level whose size flickers
  between two values costs one symbol instead of a full size. The idea is borrowed from Aura's book coding. Where the writer
  already tried "change at this price" for a block, it now allows the new kind there too, and keeps that version only if
  it is more than 3% smaller than the plain one. Measured on the development hours: Bybit 2.0% to 10.5%
  smaller, Coinbase ETH 4.8% to 5.7% smaller, Coinbase BTC unchanged. Reading such blocks costs about 0.5 to 2 ns a row
  more; blocks that do not use it read as before.

**Compatibility**
- Files that use the new kind need lobpack 0.26 or later; older readers reject those blocks as damaged rather than misread
  them. Files written by earlier versions read as before.

**Fixed**
- Damaged price-level blocks could make the reader's time and size arithmetic overflow a signed integer (undefined
  behaviour, found by UBSan fuzzing; never a memory error). That arithmetic now wraps, and the damage is reported or
  gives wrong values in the damaged block only, as before.

## 0.25.3 (18 Dec 2026)

**Changed**
- Per-order replay: finding the k-th newest live order inside a 64-bit word now takes one `pdep` instruction where the
  CPU has BMI2 (not used on AMD before Zen 3, where it is slow), instead of clearing bits one at a time. Same values, same
  files; single-threaded `lobpack.read` was 5 to 6 ns an event faster on QQQ, AA and A in paired runs (QQQ 54.2 to 48.0).
  Builds without BMI2 keep the old loop.

**Fixed**
- A damaged rank larger than 2^63 was read as negative and passed the bounds check (found by UBSan fuzzing); it is now
  rejected as damaged.

## 0.25.2 (18 Dec 2026)

**Changed**
- Reading the `itch` layout: for files over 4 MB the Pcodec-coded streams are decoded on several threads (Pcodec
  releases the GIL). Nasdaq QQQ (12.8 MB) read 5.0 ns an event faster in a paired run on 2 cores (95% interval 2.1 to
  8.4); smaller files keep the single-threaded path, where threads cost more than they save.
- `LOBPACK_THREADS` environment variable: caps the threads used by the price-level writer and this reader (1 = single-threaded).

## 0.25.1 (18 Dec 2026)

**Changed**
- Reading the `itch` layout: the C replay now writes each column straight into its own array (new C entry point
  `ordc_inverse_cols`, through a small buffer that stays in cache) instead of an array of structs that was then split
  column by column in numpy. Same values, same files; a paired run read Nasdaq QQQ 16 ns an event faster (75.6 to 61.0)
  and AA 10 ns faster. The new entry point was fuzzed under AddressSanitizer and UBSan with 6,000 mutated stream sets.

## 0.25.0 (18 Dec 2026)

**Changed (file format, table files only)**
- The file description of `lobpack.write` files (column names, dtypes, scales) is now compact JSON compressed with zstd, in a
  section tagged `MTZ1` instead of plain JSON in `META` (SPEC section 10e). This saves about 150 bytes a file, which matters
  only for small tables: on a 106-event Nasdaq stock the file shrinks by 11%. Every older file still reads (golden files
  from 0.23.0 and new ones from 0.25.0 are checked), but files written by 0.25.0 need 0.25.0 or later to read.
  Raw recordings (`lobpack pack`) are unchanged.
- This change was made after the benchmark showed plain zstd beating this format on the smallest test file.

**Added**
- `lobpack.frames.meta(file)`: a file's description as a dict.

## 0.24.2 (18 Dec 2026)

**Changed**
- Lower peak memory, same bytes: the price-level writer drops each full-column temporary as soon as it is used and no longer copies integer columns that are already 64-bit; the per-order reader no longer copies the streams Pcodec decodes and frees them before building columns. Peak extra memory writing a Bybit hour fell from about 400 to 295 MB, reading Nasdaq QQQ from 360 to 257 MB.
- `bench/write_mem.py` takes `ONLY=<formats>`.

## 0.24.1 (18 Dec 2026)

**Changed**
- The price-level writer (`lobpack.write` levels layout and `lobpack pack`) encodes its blocks in parallel on all cores. The bytes written are unchanged; writing a Coinbase hour went from about 3.0 to 1.5 seconds on 2 cores, at the cost of more peak memory while writing.
- The check for a message that lists the same side and price twice no longer sorts a two-row array (about 0.6 s saved per Coinbase hour).

**Added**
- `bench/write_mem.py`: write time and peak memory, each writer and reader in a fresh process.

## 0.24.0 (18 Dec 2026)

**Added**

- `itch` layout version 2: the book-aware streams are coded with Pcodec when the optional `pcodec` package is installed (`pip install lobpack[itch]`). It is 5% to 6% smaller and slightly faster to read on large tables. Tables up to 100,000 events keep whichever coder is smaller. `lobpack.write(..., coder="lobpack")` forces version 1, and version 1 files still read.
- A compatibility promise in the README and SPEC, backed by golden files written by 0.23.0 that every release reads and checks.
- `tools/fuzz_files.py --reseal`: recomputes checksums after damaging a file, so the decoders themselves are fuzzed.

**Fixed**

- Damaged files could raise errors other than `ValueError`. They now always raise `ValueError`, and a missing column raises `lobpack.frames.NoSuchColumn`.
- A damaged zstd frame header could request a very large buffer.
- A damaged count could make the reader allocate gigabytes.

## 0.23.0 (18 Dec 2026)

**Added**

- DataFrame layer: `lobpack.write(df)`, `lobpack.read`, `lobpack.read_pandas`, `lobpack.read_polars`, `lobpack.schema`, and a lazy `lobpack.scan_polars` (Polars IO plugin, with projection and predicate pushdown).
- Layouts: `levels` (stable), `columns` (stable, for any numeric table, and the automatic fallback), and `itch` (experimental, book-aware per-order codec).
- `lobpack convert` and `lobpack.convert` for Parquet, CSV, Arrow and LOBSTER message files.
- `lobpack.experimental.ordc`: the per-order codec in C, plus its Python reference in `ordc_spec.py`.
- A benchmark harness and its design (in the development repository: `bench/`).

**Changed**

- Every write is read back and compared before the file is written.

## 0.22.0 (18 Dec 2026)

- One abstract venue interface (`Feed`, `LevelFeed`, `OrderFeed`) with Coinbase, Bybit and Kraken built on it.
- MIT licence.

## Earlier

The early development of the format is described in `bench/HISTORY.md`.
