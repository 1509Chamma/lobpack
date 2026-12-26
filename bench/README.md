# Benchmark

The project was called lobpack, and before that obf, until December 2026. Everything under `results/` and `proto/`, `HISTORY.md` and `OOS_PLAN.md` was written
before the change and is kept as it was.

`DESIGN.md` says what is measured and why, and the rules followed. These were fixed before any timing was run. `DATASETS.md` lists the data and the rule used to choose it.

## Public data (Nasdaq ITCH): rerun it yourself

```bash
pip install "carnet[test]" pyarrow pcodec
mkdir -p data/itch/ev && cd data/itch
curl -O "https://emi.nasdaq.com/ITCH/Nasdaq%20ITCH/01302019.NASDAQ_ITCH50.gz"      # about 4.8 GB
gcc -O3 -o itch ../../itch/itch.c
zcat 01302019.NASDAQ_ITCH50.gz | ./itch count > counts.tsv                         # book messages per stock
# choose stocks by the rule in DATASETS.md (most active, then one per activity decile), then:
zcat 01302019.NASDAQ_ITCH50.gz | ./itch extract ev 6449 2 1 10 34 12 3 25 9 8 35  # stock locate codes of 30 Jan 2019
cd ../..
python harness.py itch:6449 itch:2                                                # sizes, exactness (results/correctness.json)
python timing.py itch:6449 ours-ordc-c,pcodec-l12,arrow-lz4                       # hot full reads (results/timing_R1_*.json)
python cold.py itch:6449 ours-ordc-c,pcodec-l12,arrow-lz4 10                      # cold reads from disk
python cold.py itch:6449 ours-ordc-c,pcodec-l12,arrow-lz4 5 100                   # cold reads paced to a simulated 100 MB/s
```

The data folder can live anywhere: set `CARNET_BENCH_DATA=/path/to/data`.

**Caution on stock choice:** the locate codes above are for that day's file only. For another day, take them from `counts.tsv` using the same rule.

## Own recordings

The held-out Coinbase, Bybit and Kraken hours (`data/held/*.zst`) are the maintainer's recordings and are not redistributed. Only the results on them are published. Any recording made with the same recorder works: put the hourly `.jsonl.zst` files in `data/held/` and pass their names without `.zst` (for example `python harness.py cb_ETH_09`).

## Reading the output

- **Size** is bits per row: one level update, or one order event.
- **Times** are ns per row: the median of repeated runs, with a 95% bootstrap confidence interval.
- **Every format must give back exactly the same values** (checked by SHA-256 per column) before it is timed.
- **The results files record the machine** (CPU, cores, library versions, compiler flags).

## Which adapter the paper reports (from round 46)

For price-level tables the paper reports `ours-frames`: the content written as one flat table through
`carnet.write` (as users write it), which stores prices and sizes in their smallest common unit. The older
`ours-level-blocks` adapter calls the codec directly without that step; on Bybit BTC (prices in steps of 10 in the
stored column) it is about 1.9 bits a row larger, elsewhere within 0.003. Rerun with
`ONLY=ours-frames,ours-level-blocks,pcodec-l12 python3 harness.py <hours>`; results/r46_frames.txt has the run.
For ITCH tables the paper reports `ours-itch-frames` (whole files from `carnet.write(layout='itch')`, header included,
about 380 bytes of it fixed). Vortex (`vortex-data`) and DuckDB's own database file run at their defaults if those
packages are installed (`pip install vortex-data duckdb`); results/r49_levels.txt and r49_itch.txt have the run.

## Steadiness and page faults (round 57)

`timing.py` and `cold.py` now also report p5, p95, p99, interquartile range and coefficient of variation of the runs, and
`timing.py` the median page faults per read; `RUNS=30` sets the number of runs. The unstable cold QQQ figure for this format
was traced to page faults, not the disk: about 43,000 fresh 4 KB pages per read when the allocator does not reuse the previous
read's memory (the same swing appears with the file in the page cache). A trial that decoded Pcodec streams into one
huge-page numpy buffer (bench/proto/frames_r57_hugebuf_trial.py) cut faults to ~12,000 but was not faster, so it was not kept.

## Reusable-buffer reader (round 58): no measurable gain, not shipped

A `Reader` that kept the file bytes (read into one reused buffer; an mmap version was slower cold) and the Pcodec stream
buffer between reads, and could write columns into caller arrays (`read(out=...)`), was compared with plain `carnet.read` in
interleaved pairs, 30 each (results/r58_reader_paired.jsonl). QQQ hot: saving -0.7 ns/event, 95% CI -2.0 to 1.0; cold: 0.6,
CI -0.8 to 1.7. Coinbase ETH hot: 0.0, CI -0.2 to 0.0; cold: 0.4, CI -0.4 to 1.1. In a loop of reads the memory allocator
already reuses pages (2 faults per read), so there was nothing left to save; the 43,000-fault reads seen in round 57 did not
reproduce in these runs. The trial code is in bench/proto/frames_r58_reader_trial.py and ordc_r58_reader_trial.py.

## Formats built for market data: Aura and itchpress (round 60, 18 Dec 2026, dev data only)

- `itch/subset.c` cuts each chosen stock's directory and book messages out of the ITCH day, byte for byte (`<locate>.itch`) and with the tracking number and F-message MPID blanked (`<locate>.m.itch`, the fields Carnet keeps).
- `itchpress_cmp.py` runs itchpress 0.1.0 (github.com/ArkaKhorchidian/itchpress, commit 008c747, `cargo build --release`) on both, checks the round trip by SHA-256 and times its decode (command-line tool, one thread).
- `aura_cmp.py` runs Aura 1.0 (github.com/curvefit/aura, commit b5756a4, `pip install .` into its own venv) on the eight hours (grouped order-book writer) and the 11 stocks (plain table), checks every value, and times reads paired against Carnet with bootstrap intervals. Run it with the Aura venv's Python.
- Results: `results/r60_itchpress_*.json`, `results/r60_aura_20261218T113016.json`. Summary: Aura is 6-12% smaller on the four Bybit hours and writes 4-7x faster; Carnet is 2-5% smaller on three Coinbase hours (level on the fourth), reads the same tables 30-40% faster, and is 12-92% smaller than Aura on Nasdaq orders. itchpress is within 3% of Carnet on size either way and decodes about 16x slower on QQQ.

## Round 61 (18 Dec 2026, dev data): where the Bybit gap to Aura came from

- `proto/breakdown.py` splits our price-level files into times, counts, prices and sizes; `proto/size_ctx.py` and `proto/size_state.py` estimate size costs under Aura-style predictors; `proto/r61/` holds the writer-only prototypes and the price estimates.
- The gap was in sizes: on Bybit a level's size often flickers back to the value it had just before (38% of rows on ETH 10h). Version 0.26 adds that as a size kind ("back to the size before"). Result (`results/r61_aura_levels.json`): Aura is now 1.3-3.4% smaller on Bybit (was 6-12%), Carnet 4.0-7.4% smaller on Coinbase, Carnet reads faster on all eight hours. The kind costs 0.5-2 ns a row where used (`results/r61_undo_speed.txt`).
- Remembering up to 8 earlier sizes per price instead of 1 saves only 0.1 bits a row more on Bybit ETH: not shipped.
- Negative results, prices: steps in a per-block table of the prices that occur (Aura's ladder) and steps predicted from the previous message's levels (Aura's mode 3) both gave nothing on these hours. A separate price-symbol table per run length is estimated at -0.15 to -0.24 bits a row on Bybit: next candidate.
- Fuzzing the new reader under UBSan found signed overflow in time and size arithmetic on damaged blocks (also present in 0.25.3); fixed by wrapping arithmetic.

## Round 62 (18 Dec 2026, dev data): run-length price tables, a negative result

- Later-row price symbols split into six Huffman tables by run length (runs of 2-3, 4-7, ... 64+ rows), merged back into row order by the reader before the price pass (`proto/r62/`).
- Every hour smaller and exact: Bybit -1.0% to -1.8%, Coinbase -0.25% to -0.6% (Bybit ETH 21h would have dropped below Aura).
- Reads 0.6 to 3 ns a row slower in paired runs (`results/r62_buckets_speed.txt`); the reader's phase timer put the bucket decode and merge at 2.2 ns a row against about 1 ns for one stream. Not shipped: it fails the rule that a size gain may not slow reads.
- What would make it pay: a Huffman decoder that picks the table per symbol from a precomputed bucket byte, keeping the 8-way interleave, instead of a separate merge pass.

## Round 63 (18 Dec 2026, dev data): the slot reader and a fairer timing method

- The reader of blocks that use the slot / "back to the size before" kinds now runs in two passes (symbols first, values second); the one-pass reader was 0.3 to 1.3 ns a row slower (`results/r63_twopass_speed.txt`). Shipped as 0.26.2.
- `timing.py` now times formats round-robin. Timing each format's runs back to back had put Carnet 20% behind Pcodec on price levels in one session; round-robin and paired runs put it level or ahead on three of four hours (behind on Bybit ETH 10h).

## Round 64 (18 Dec 2026, dev data): small-file reads and write speed (0.26.3)

- `ordc_read_v1` (carnet/experimental/ordc.c) decodes a whole small per-order section in one C call; zstd pieces go through a Python callback. ABR-A (106 events): 68 instead of 163 us in paired runs; faster at every stock size; fuzzed with 9,000 damaged sections under ASan/UBSan.
- Writer: a double-precision first test in the same-dollar search (exact 128-bit test only for survivors) and skipping both sorts for rows already in book order. Byte-identical; Coinbase hours write in 0.8-0.9 s instead of 1.6-2.1 s; peak write memory about halved (`results/W_20261218T132630.json`).

## Round 65 (18 Dec 2026, dev data): faster per-order replay, and a two-thread checkpoint (0.26.4, 0.27.0)

- Profile (cachegrind, `proto/r65`): about 173 instructions and one branch mispredict per event; 29 per event went to copying events through a buffer into the columns. Writing straight into the columns: 1.2-2.7 ns an event faster in paired runs (`results/r65_direct_paired.txt`). A branch-free two-word rank lookup and removing the price division gave nothing measurable.
- Checkpoint (SPEC 10f, section ORCK, tables of 500k+ events): the state half way through; two threads replay the halves. QQQ: 29 KB (0.07 bits an event), 43.6 to 23.7 ns an event on two threads, exact; Pcodec on two threads (columns in parallel): 25.6 to 13.1. Fuzzed: 360 damaged checkpoints under ASan/UBSan; every mismatch is reported.
- Fixed while fuzzing: corrupt zstd pieces and cut streams in per-order sections raised ZstdError / struct.error instead of ValueError.

## Round 66 (18 Dec 2026, dev data): how close are timestamps to their floor?

Timestamps are about two thirds of a per-order file. Round 66 coded the inter-event gaps of QQQ, AA and A under explicit adaptive
models (scripts in proto/r66, results in results/r66_timestamp_floor.txt). The best, an online mix of five context models, needs
20.04 bits an event on QQQ and 20.84 on AA, against 20.43 and 21.29 in Carnet; itchpress spends 20.23 on QQQ. The low bits of each gap
are uniform noise. The gain left (0.39-0.45 bits, about 1.3% of the file) is under the round's 0.5-bit bar and would cost tens of ns
an event to read, so nothing shipped. The public-data converter was not attempted: Tardis refused the download (account transfer
limit) and the IEX history endpoint was refused by this machine's network.

## Round 67 (18 Dec 2026, dev data): one encode per block where the choice is clear, and a branchless lookup (0.27.1)

The price-level writer used to encode every 10-minute block twice, plain and with the slot kinds, and keep the smaller. A 10%
prefix of each group's first block, encoded both ways, now settles the kind where the choice is clear. On a prefix the slot kinds
always look worse than on the whole block (their tables start empty), so choosing them from the prefix is safe. Files are byte for
byte the same on all eight hours; writes are 22-29% faster on Bybit and Coinbase ETH and level on Coinbase BTC (paired runs). The
built-in read-back check costs 4-7% of a write and stays. In the per-order replay, cachegrind put a third of the branch mispredicts
in the search for the k-th newest live order; picking between the two newest bitmap words without a branch makes QQQ 0.25 and AA
0.6 ns an event faster (paired intervals below zero), other stocks level. A four-word version mispredicted less but read slower.
Details: results/r67_write_and_replay.txt.

## Round 68 (18 Dec 2026, dev data): write memory with two threads (negative), and faster ITCH writes (0.27.2)

With two threads the price-level writer peaks 80-100 MB higher than with one. After a warm call the extra is only ~30 MB, so most
of it is freed memory kept in each thread's malloc heap. Giving the C encoder's tables back to the system after every block cut it
by about 40 MB but made writes 8-28% slower, so it was reverted. For Nasdaq orders, Pcodec releases Python's lock, so the writer
now codes the 16 streams on two threads and builds the replay checkpoint beside them: QQQ writes in 0.70-0.72 s instead of 0.86,
with the same bytes. Details: results/r68_write_memory_and_itch.txt.

## Round 69 (18 Dec 2026, dev data): a cache-sized order table for the per-order writer (0.27.3)

The step that turns Nasdaq events into streams kept a hash table from order reference to live order sized for every order in the
file, 96 MB on QQQ, so most lookups missed cache. It now grows with the live orders and peaks at 16,384 slots (192 KB) on QQQ. With a table lookup
for event types and no division when the tick gcd is 1, that step fell from 84 to 50 ns an event on QQQ, and whole writes from 0.92
to 0.67 s on one thread (0.53 s on two), with identical streams on all 11 stocks and unchanged reads.
Details: results/r69_itch_transform.txt.

## Round 70 (18 Dec 2026, dev data): fresh read timings, no code change

On a quieter machine the round-robin read times of every format came out lower than in the 13:00 session, in the same order.
Price levels: this format 8.2 / 9.9 ns a row (Coinbase ETH / Bybit BTC), Pcodec 8.7 / 10.6, Arrow 7.3 / 8.4. Orders: 32.6 / 30.7 ns
an event (QQQ / AA) against Pcodec 24.7 / 19.9 and Arrow 13.3 / 13.5. Timed alone, the price-level read is 5.9 / 7.4 ns a row and the
checksums cost 0.13 / 0.24 of it. The decoder's hot loops are already branchless; no cheap win was found.
Details: results/r70_read_profile.txt.

## Round 71 (18 Dec 2026, dev data): streaming stores for the output, a negative result

Writing the size column through a small L1 ring and out with streaming stores, which skip loading each output line before
overwriting it, kept the output identical but read about 1 ns a row slower on all four hours tried. This machine's last-level cache
(504 MiB reported) holds a whole hour's output, so ordinary stores never wait on memory; streaming stores send every line to DRAM.
Reverted. Details: results/r71_streaming_stores.txt.

## Round 72 (18 Dec 2026, dev data): which context could the price symbols use? (study, no code change)

The price symbols of every row but a side's first cost 3.9 of Bybit's 13.4 bits a row. Splitting them by contexts that the reader
knows from the message counts alone, so each part can still be decoded in bulk, would save 0.16-0.17 bits a row on Bybit BTC (1.2-1.3%
of the file) and 0.10-0.12 on Bybit ETH (0.7-0.8%) with 4 to 8 Huffman tables (run length, and whether the row is a side's last);
Coinbase gains 0.2-0.6%. Conditioning on the previous symbol saves a little more but would make decoding serial.
Details: results/r72_price_contexts.txt.

## Round 73 (18 Dec 2026, dev data): split price symbols, built but not shipped

The price symbols, split into 8 Huffman groups by the side's length and whether the row is its last, made every development hour
smaller (Bybit 0.8-1.3%, Coinbase 0.3-1.0%) with identical decoded output, but putting the symbols back in row order made reads
0.3-1 ns a row slower, so it fails the read rule. The prototype is kept in proto/r73; next, fold the reordering into the reader's
chunks or keep each side's symbols contiguous with a 4-group split. Details: results/r73_split_prices.txt.

## Round 74 (18 Dec 2026, dev data): split price symbols dropped

Cycle counters showed the reordering costs about 14 cycles a side and decoding several small Huffman parts adds about 1.3 cycles
a row. A 4-group split by side length alone, which needs only one copy per side, still read 0.5-1.2 ns a row slower for a 0.1-1.3%
smaller file, so the idea is dropped. Details: results/r73_split_prices.txt.

## Round 75 (18 Dec 2026, dev data): faster reads of small price-level files (0.27.4)

carnet.read parsed and checked the file's sections three times, decompressed the file description on every read and built the per-row
times and sides in Python. Now the sections are read once, the description is cached by its bytes, and the C reader writes the
per-row columns itself. A 100-message file reads in 55-76 us instead of 100-122, and a whole hour 7-11% faster, with identical output.
The two-table read was already 1.5-3.7 times faster than Aura's on small files. Details: results/r75_small_reads.txt.

## Round 76 (18 Dec 2026, dev data): which stream coder for mid-sized Nasdaq tables (0.27.5)

Tables under 100,000 events were written with both stream coders and the smaller kept; the package's own coder took 0.2-0.5 s on
40,000-90,000-event tables and lost to Pcodec by 4-6% every time. Both coders are now tried only up to 15,000 events, and the
package's coder is kept only if it is more than 1% smaller, because Pcodec files read faster at these sizes. Writes of those tables
fall from 0.2-0.5 s to under 15 ms with the same bytes; one 9,583-event file grows 0.1% and reads 11% faster.
Details: results/r76_itch_coder_choice.txt.

## Round 77 (18 Dec 2026, dev data): price-level write, the same-dollar search in AVX2 (0.27.6)

On Coinbase the writer's search for an earlier row with the same dollar value was 37% of the encoder's instructions. Its cheap
floating-point prefilter now tests four rows at once, nearest first as before. Files are byte-for-byte the same; Coinbase ETH
hours write 12-15% faster, Coinbase BTC faster in one of two runs, Bybit (where the search rarely runs) unchanged. UBSan also found
three signed left shifts in the writer's zigzag codes, now done on unsigned values with the same bits.
Details: results/r77_write_profile.txt.

## Round 78 (18 Dec 2026, dev data): clear the writer's hash tables once (0.27.7)

On a Bybit block, clearing the writer's three hash tables was a third of the encoder's instructions, because each of its three
passes cleared about 56 MB. Now they are cleared once per block and later passes offset the row numbers they store, so older
entries count as empty. Files are byte-for-byte the same; Bybit hours write 4-8% faster, Coinbase is level.
Details: results/r78_hash_clear.txt.

## Round 79 (18 Dec 2026, dev data): hash tables that grow (0.27.8)

The writer's three hash tables were sized for every row of a block, yet they only hold distinct sizes, prices and (size, price)
pairs, which filled 1-36% of them. They now start at 4,096 slots and double at half full, so they mostly stay in cache. Files are
byte-for-byte the same; writes are 8-20% faster on seven of eight hours and level on the eighth, and two-thread peak write memory
falls by about 25 MB. Details: results/r79_growing_tables.txt.
