# Order book storage benchmark: design

Status: draft 1 (round 23, 18 Dec 2026). This document is fixed before any timing is run, so that the choices below cannot be bent to suit the results.

## 1. Purpose

The benchmark answers one question for people who store limit order book data: **for a given order book recording, which storage format gives the smallest files, the fastest writes and the fastest reads of the kinds people actually do, and what does each format guarantee about getting the data back intact?**

Two scopes are measured separately because they are different jobs:

- **Archive scope.** The input is the raw feed recording (for example JSON lines from a websocket) and the output must give back the identical bytes. Competitors: general-purpose compressors on the raw text (zstd, xz, brotli at several levels) and our `lobpack pack`.
- **Table scope.** The input is a normalised table in a fixed schema (price levels or individual orders) and the output must give back identical values. Competitors: Parquet, Arrow IPC (Feather), Databento DBN with zstd, Pcodec per column, plain arrays with zstd, and our format.

## 2. Rules we follow, and where they come from

The rules are taken from two papers on benchmarking pitfalls: Raasveldt, Holanda, Gubner and Mühleisen, *Fair Benchmarking Considered Difficult* (DBTest 2018, doi:10.1145/3209950.3209955), and Hoefler and Belli, *Scientific Benchmarking of Parallel Computing Systems* (SC15).

| Pitfall | What we do about it |
|---|---|
| Not reproducible | One script downloads the public data, builds every format and runs every measurement. Every run writes a manifest: CPU, memory, OS, compiler and flags, library versions, git commit. |
| Baselines not optimised | Each baseline runs at its documented defaults **and** across a small sweep of its own knobs (compression level, row group size, encodings). We report the whole size/speed frontier for each format, not one point we picked. |
| Apples against oranges | Every format must give back exactly the same values. A decode is only timed after its output has been checked against the reference arrays by hash. Formats that cannot hold a field losslessly are reported with that field marked as missing. |
| Tuned to the test data | Our codec was developed on certain hours of Coinbase, Bybit and Kraken data. Those hours are **excluded** from the benchmark. It runs on held-out hours and on public datasets that were never used during development. |
| Cold and hot runs mixed | Cold reads (file not in the OS page cache) and hot reads are reported separately, and the method used to empty the cache is stated. |
| Preprocessing hidden | Write time includes everything needed to produce the file from the input, and read time includes everything needed to produce usable arrays or a DataFrame. |
| Incorrect code | See the hash check above, plus fuzzing and a check on corner cases (empty book, crossed book, a single message, the largest values). |
| Noise taken for a result | Each measurement is repeated (at least 20 times for hot runs), and we report the median with a 95% confidence interval from a nonparametric method. Rates are summarised with harmonic means and costs with arithmetic means, and ratios are never averaged. |
| No sense of scale | Each table shows bounds: an estimate of the data's entropy as a floor on size, and the machine's memory bandwidth as a ceiling on read speed. |

## 3. Datasets

Chosen before any measurement and all reported, whatever they show.

| Id | Data | Book model | Public? |
|---|---|---|---|
| D1 | Coinbase BTC-USD and ETH-USD `level2`, held-out hours | price levels | no (own recording) |
| D2 | Bybit perpetual `orderbook.50`, held-out hours | price levels with snapshots | no |
| D3 | Kraken `level3`, held-out hours | individual orders | no |
| P1 | Nasdaq TotalView-ITCH 5.0 sample day, freely published by Nasdaq | individual orders (equities) | yes |
| P2 | Free daily samples of crypto incremental L2 books from a public data vendor, if its terms allow benchmark use | price levels | yes (check terms) |

For P1, symbols are picked by a fixed rule decided now: the most active symbol, then one symbol from each volume decile, chosen by sorted order within the decile.

The scripts download the public data from its source. Own recordings are not redistributed; only the results on them are published.

## 4. What is measured

Size:

- bits per row (a row is one level change or one order event) and the ratio to the raw input.

Writing:

- ns per row and MB/s, in memory and end to end to disk.

Reading, each cold and hot:

- **R1 full decode** to typed arrays;
- **R2 projection** of one column (timestamps only, or prices only);
- **R3 time range**, a 10-minute slice from the middle of the file;
- **R4 book at time t**, the full book at a given time, including any replay that needs;
- **R5 DataFrame**, a pandas and a Polars frame ready to use.

Also: peak memory during write and read.

## 5. Robustness, reported as a separate table

These are pass or fail for each format, never folded into a speed score:

1. exact round trip on every dataset;
2. a truncated file is detected rather than read as shorter data;
3. a flipped bit is detected (checksums);
4. 10,000 fuzzed files cause an error, never a crash or invalid memory access (run under AddressSanitizer);
5. files written by older versions still read;
6. the same input always gives the same bytes;
7. a second, independent decoder written from the spec alone reads the files (planned).

Every feature of our own format carries a label, **stable** or **experimental**. Results from experimental features are shown but marked as such.

## 6. Reporting

All raw measurements are published as CSV next to the plots. The main plot for each dataset is size against read speed, one curve per format across its settings. Lines join points only along a format's own settings sweep. Threats to validity are stated: a two-core virtual machine, the authors' own format, crypto against equities data and the held-out hours coming from the same recorder.
