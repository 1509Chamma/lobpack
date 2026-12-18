# Benchmarks

<!-- github-only -->
> On GitHub the sections taken from the [README](../README.md) appear empty; the documentation site fills them in.
<!-- /github-only -->

Every number on this page comes from a script under [`bench/`](../bench/) and a result file you can open, and the page shows
where other formats win as well as where lobpack does.

## Method

<!-- include: ../README.md#the-benchmark -->

The full method, fixed before any timing was run, is in [`bench/DESIGN.md`](../bench/DESIGN.md): the rules it follows come from
published work on benchmarking pitfalls, every format must give back exactly the same values before it is timed, and each
competitor runs at its own best settings.

!!! note "Benchmark your own format"
    The same method ships with lobpack as `lobpack.benchmarks`: write a reader and a writer for your format and run it against
    lobpack, Parquet, Arrow and Pcodec on the shipped sample, your own tables or the public Nasdaq ITCH day. The
    [guide](BENCHMARKS.md) shows how, and the [API reference](reference/benchmarks.md) documents every class and function.

## Headline numbers

<!-- include: ../README.md#how-it-compares -->

## The full scoreboard

The tables below follow [`bench/SCOREBOARD.md`](../bench/SCOREBOARD.md), the project's running record, on development data
(the held-out data is opened only once the format is frozen), with one thread unless stated. "Best rival" is the best of Pcodec,
Arrow, Parquet, Vortex, DuckDB, Aura and itchpress on that measure. The lobpack version each number was measured with is in
brackets. Read times come from runs that time every format in rotation; other timings come from separate runs and are only
roughly comparable, because the test machine drifts by up to 30% within an hour.

### Price levels

Coinbase ETH-USD 09h and Bybit BTCUSDT 09h unless noted (Coinbase / Bybit).

| Measure | lobpack | Best rival | Where it stands | Source |
| --- | --- | --- | --- | --- |
| Size, 8 hours (bits a row) | 13.4 to 21.6 (0.26) | Aura 13.0 to 22.5 | split: Aura 1.3 to 3.4% smaller on Bybit, lobpack 4 to 7% smaller on Coinbase | [r61_aura_levels.json](../bench/results/r61_aura_levels.json) |
| Hot read, formats in rotation (ns a row) | 8.17 / 9.89 (0.27.3) | Pcodec 8.68 / 10.64; Arrow 7.28 / 8.37 | ahead of Pcodec, 11 to 15% behind Arrow | [timing_R1_20261218T151610.json](../bench/results/timing_R1_20261218T151610.json) |
| Cold read at 100 MB/s (ns a row) | 36.4 (0.26) | Pcodec 44.4 | **lobpack best** | [cold_cb_ETH_09_100_*.json](../bench/results/cold_cb_ETH_09_100_20261218T123801.json) |
| Cold read from local disk (ns a row) | 14.5 (0.26) | Arrow 13.8 | level | [cold_cb_ETH_09_disk_*.json](../bench/results/cold_cb_ETH_09_disk_20261218T123730.json) |
| Write one hour (s) | 0.48 / 0.55 (0.27.9) | Arrow 0.04 / 0.05; Aura 0.30 / 0.34; Pcodec 0.48 / 0.46 | level with Pcodec on Coinbase, behind on Bybit and behind Arrow | [W_20261218T182149.json](../bench/results/W_20261218T182149.json) |
| Peak memory, write / read (MB) | 43 / 71 Coinbase, 82 / 118 Bybit (0.27.9); two threads write 119 / 152 | Pcodec 17 / 70, 22 / 94 | behind on write | [W_20261218T182149.json](../bench/results/W_20261218T182149.json), [r81_write_memory.txt](../bench/results/r81_write_memory.txt) |
| Read a small file of 100 messages (µs) | 76 / 55 with `lobpack.read` (0.27.4) | Aura 95 / 64 | **lobpack best** | [r75_small_reads.txt](../bench/results/r75_small_reads.txt) |

### Individual orders

Nasdaq ITCH, 30 January 2019, QQQ / AA.

| Measure | lobpack | Best rival | Where it stands | Source |
| --- | --- | --- | --- | --- |
| Size (bits an event) | 31.06 / 32.31 | itchpress 30.51 / 31.89 (same fields) | itchpress 1 to 3% smaller on the busiest stocks | [r60_itchpress_*.json](../bench/results/r60_itchpress_20261218T112052.json) |
| Hot read, formats in rotation (ns an event) | 32.6 / 30.7 (0.27.3) | Arrow 13.3 / 13.5; Pcodec 24.7 / 19.9 | behind | [timing_R1_20261218T151633.json](../bench/results/timing_R1_20261218T151633.json) |
| Cold read at 100 MB/s (ns an event) | 90.7 | Pcodec 91.3 | level | [cold_itch_6449_100_*.json](../bench/results/cold_itch_6449_100_20261218T123845.json) |
| Timestamp gaps (bits an event) | 20.43 / 21.29 | itchpress 20.23 (QQQ); best model tested 20.04 / 20.84 | within 0.45 bits of every model | [r66_timestamp_floor.txt](../bench/results/r66_timestamp_floor.txt) |
| Write (s) | 0.67 / 0.059; two threads 0.53 / 0.058 (0.27.3) | Parquet 0.67 / 0.09; Arrow 0.11 / 0.012 | ahead of Parquet, behind Arrow | lobpack [one thread](../bench/results/W_20261218T150135.json), [two threads](../bench/results/W_20261218T150120.json); rivals [W_20261218T142858.json](../bench/results/W_20261218T142858.json) |

All result files are in [`bench/results/`](../bench/results/), and [`bench/HISTORY.md`](../bench/HISTORY.md) records how the
format got here, including every idea that failed.

## What is measured next

The scoreboard's own list of next targets is kept in [`bench/SCOREBOARD.md`](../bench/SCOREBOARD.md). In short: reading
individual orders is the weakest measure, because the reader replays the order book and about half of its remaining branch
mispredictions come from telling event types apart, which carries real information. Price-level writes still run the two size
encodings on some Coinbase data, and peak write memory is higher than Pcodec's.
