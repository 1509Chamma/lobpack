<p align="center">
  <img src="docs/assets/logo.svg" alt="Carnet logo" width="120">
</p>

<h1 align="center">Carnet</h1>

<p align="center"><em>Compact, lossless storage for limit order books (LOB).</em></p>

<p align="center">
  <a href="https://github.com/1509Chamma/carnet/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/1509Chamma/carnet/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://github.com/1509Chamma/carnet/actions/workflows/proofs.yml"><img alt="Lean proofs" src="https://github.com/1509Chamma/carnet/actions/workflows/proofs.yml/badge.svg"></a>
  <img alt="Python 3.10 to 3.13" src="https://img.shields.io/badge/python-3.10%20%E2%80%93%203.13-3776ab">
  <img alt="Platforms: Linux, macOS, Windows" src="https://img.shields.io/badge/platform-Linux%20%7C%20macOS%20%7C%20Windows-lightgrey">
  <img alt="Status: experimental" src="https://img.shields.io/badge/status-experimental-orange">
  <a href="LICENSE"><img alt="Licence: MIT" src="https://img.shields.io/badge/licence-MIT-green"></a>
</p>

**Store full-depth limit order book data in about half the space of Parquet, losslessly, and read it straight back into pandas
or Polars.**

Anyone who records market data for research soon finds the recordings outgrowing their disks, and the monthly bill for storage
growing with them. Carnet is an open file format built for one kind of data, the limit order book. It uses the structure of that
data to keep every update exactly, in far fewer bytes than general-purpose formats manage.

The name is said "car-nay". A *carnet* is a notebook, and in French the order book is the *carnet d'ordres*.

```python
import carnet
carnet.write(df, "book.carnet")         # a pandas or Polars DataFrame; read back and checked before it is written
df = carnet.read_pandas("book.carnet")  # or carnet.read_polars(...), or carnet.read(...) for numpy arrays
```

## Why it exists

Columnar formats such as Parquet and Arrow are built to store any table well. Order book data is not any table: it is a stream
of small changes to a structure that stays mostly the same from one moment to the next, and a format that knows this can leave
out most of what a general format has to store. Carnet aims to be:

- **compact:** close to the information-theoretic limit for this data, so the same disk holds about twice as much history as
  it would in Parquet;
- **exact:** every update is kept, nothing is rounded, sampled or dropped, and every file is read back and checked as it is written;
- **fast enough for daily use:** reading back is about as fast as the fastest compressed formats;
- **open:** MIT-licensed, with a written specification, machine-checked proofs of its lower bounds and a benchmark anyone can rerun.

## A short introduction to limit order books

An exchange matches buyers and sellers through a **limit order book**. Each resting order says "I will buy (or sell) this many
units at this price or better". Buy orders are **bids** and sell orders are **asks**; the highest bid and the lowest ask are
the best prices, and the gap between them is the spread. The book changes whenever an order arrives, is cancelled or is filled,
which on a busy market happens millions of times a day.

Exchanges publish this in one of two forms, and Carnet stores both:

- **Price levels** (often called L2). Orders at the same price are added together, and each update says "at this price on the
  bid side, the total size is now this". Most crypto exchanges stream this, Coinbase and Bybit among them.
- **Individual orders** (L3, or market-by-order). Every order is visible as it is added, cancelled, executed or replaced, each
  with its own id. Nasdaq's TotalView-ITCH feed works like this.

In the tables below a **row** is one price-level update and an **event** is one order message. **Bits per row** (or per event)
is the average space each one takes in the file, and lower is better. For scale, the same row kept as plain 64-bit numbers takes
about 380 bits, and an ITCH event about 270.

## What makes order books compressible

Carnet is built around patterns that every order book shows and that a general format cannot see:

- **Activity crowds around the best prices.** The first price on each side is stored as its move from the last best price, and
  every other price as its step from the one before; both are usually a few ticks.
- **Messages are ordered.** Bids come best first and asks best first, so those steps never need a sign.
- **Sizes repeat.** Orders come in round lots and the same sizes come back, so a size is often stored as a copy of a recent one,
  or as "back to what it was before".
- **Orders are short-lived and recent.** Most cancels and fills hit an order placed moments earlier. Instead of a 64-bit order
  id, Carnet stores which of the live orders it was, counted from the newest, which usually takes a few bits.
- **Time is steady.** Timestamps are stored as gaps from the previous message, coded against their own distribution.

What is left is entropy coded, and the file is cut into ten-minute blocks, each with its own checksum, that can be read on
several cores at once. `docs/SPEC.md` describes every byte.

## How it compares

One thread, data already in memory, the benchmark's development data. Lower is better throughout.

| Format | Price levels, bits/row | Orders, bits/event | Price levels, read ns/row | Orders, read ns/event |
|---|---|---|---|---|
| **Carnet** | **18.7** | **31.1** | 8.2 | 32.6 |
| Pcodec | 24.8 | 42.9 | 8.7 | 24.7 |
| Parquet (zstd) | 35.4 | 62.0 | 25.9 | 64.2 |
| Arrow IPC (lz4) | 52.9 | 107.9 | 7.3 | 13.3 |

Price levels: Coinbase ETH-USD, one hour. Orders: Nasdaq QQQ, one full trading day of ITCH (30 January 2019).

On these files Carnet is **47% smaller than Parquet** for price levels and **50% smaller** for orders, 65 to 71% smaller than Arrow
and 25 to 28% smaller than Pcodec. In storage terms, recordings that fill 1 TB as Parquet fill about 0.5 TB as Carnet. Price levels
read faster than with Parquet or Pcodec; Arrow reads fastest, with files about three times the size. Two specialised tools come
close on size: Aura is 1 to 3% smaller on Bybit price levels (Carnet is 4 to 7% smaller on Coinbase), and itchpress is 1 to 3%
smaller on the busiest ITCH stocks. Writing is slower than with Arrow or Parquet. `bench/SCOREBOARD.md` keeps the full, current
comparison, including where others win.

## The benchmark

A format is only as good as the test it was measured on, so the benchmark is part of the project:

- **Data.** Public Nasdaq TotalView-ITCH sample days (the busiest stock, then one stock from each tenth of the market by activity)
  and recorded Coinbase, Bybit and Kraken price-level feeds. Data is split into a development set, used while building, and a
  held-out set opened only once the format is frozen, so the results are not tuned to the test.
- **Measures.** Size; read and write time; peak memory; reading a cold file from disk or over a slow link; small files; the
  worst case as well as the median.
- **Method.** Every format runs on the same tables in separate processes, timed in rotation rather than one after another, with
  repeated runs, medians, tails and confidence intervals, so a difference is only reported when it is larger than the noise.

Anyone can run the same benchmark on their own format: write a reader and a writer, and `python -m carnet.benchmarks` measures
it against Carnet, Parquet, Arrow and Pcodec on a shipped sample or on the public Nasdaq ITCH day. `docs/BENCHMARKS.md` explains
how; `bench/README.md` covers the full research benchmark behind the numbers above.

## Status

**Experimental until peer review.** The price-level layout is stable: files written today will keep reading. The per-order layout
is experimental and may change. Linux, macOS (Apple silicon) and Windows on 64-bit machines are supported and tested in CI.

## Install

```
pip install .                    # from this folder; on x86-64 the AVX2/BMI2 build is chosen at import where the processor has it
pip install ".[pandas,itch]"     # with pandas, Polars and Pcodec for the per-order layout
```

`docs/USAGE.md` covers the command line, packing raw recordings, adding a new venue and every option.
The same and more is in the documentation site, built from `docs/` with `pip install ".[docs]"` and `mkdocs serve`.

## Open problems and proofs

The lower bounds behind the format are proved in Lean 4 (`proofs/`), and several patterns we measured are still unexplained.
`PROOFS.md` lists both. Mathematicians and computer scientists are welcome to work on them; please cite this repository if you do.

## How this was built

Carnet was developed mostly by AI. Claude (Anthropic) wrote most of the code, ran the experiments and literature searches and
drafted the proofs; people set the goals and constraints and made and reviewed the design decisions. Every number here comes from
a script in `bench/` that you can rerun, every proof is checked by Lean, and every release is tested and fuzzed. Treat it as you
would any young open-source project: check it on your own data before trusting it with anything you cannot recreate.

## Contributing, citing and licence

Issues and pull requests are welcome; see `CONTRIBUTING.md`. If Carnet helps your work, please cite it (`CITATION.cff`). Released
under the MIT licence (`LICENSE`).
