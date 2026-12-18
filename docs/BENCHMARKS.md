# Benchmarking a storage format

`lobpack.benchmarks` is a small, standard benchmark for storing limit order book data. It ships with lobpack, so anyone can
measure their own format against lobpack, Parquet, Arrow and Pcodec on the same tables, with the same method.

## Run it

```bash
python -m lobpack.benchmarks                      # the shipped sample: runs offline in seconds
python -m lobpack.benchmarks --data itch          # the public Nasdaq ITCH sample day: about 4.8 GB, downloaded once
python -m lobpack.benchmarks --data itch --stocks AAPL,MSFT --json results.json
```

The ITCH day (30 January 2019) is downloaded from Nasdaq's public sample site into `~/.cache/lobpack` (or `$LOBPACK_DATA`);
Nasdaq's terms apply to the data, and lobpack never redistributes it. The extracted stocks are cached next to the download, so
later runs start at once. Without `--stocks`, the suite takes the benchmark's stocks: the most active one, then one from each
tenth of the market by activity, the first by symbol in each.

## Configuration files

Settings can live in a TOML file, so a run can be repeated or shared as one path instead of a long command. Start from
[`lobpack/benchmarks/default.toml`](../lobpack/benchmarks/default.toml), which holds the defaults and documents every key:

```toml
formats = ["lobpack", "parquet-zstd3", "mypackage.formats:MyFormat"]
runs = 10
data = "files"                 # your own tables
profile_dir = "profile"        # every timing, plus a cProfile of each write and read

[[files]]
path = "my_book.parquet"       # .npz, .parquet or .csv, one table per file
kind = "levels"                # or "orders"
rows = 2000000                 # optional: only the first rows
```

```bash
python -m lobpack.benchmarks --config my-benchmark.toml --runs 3     # options on the command line override the file
```

## Profiling

`--profile-dir DIR` (or `profile_dir` in the file, or `run(..., profile_dir=...)`) writes `timings.json` with every single
timing, and for each dataset and format a cProfile of one write and one read: `<dataset>.<format>.write.prof` with a readable
summary in `.prof.txt`. Open the `.prof` files with `python -m pstats` or a viewer such as snakeviz.

## Add your own format

A format is a class with a name, the kinds of table it stores, a writer and a reader:

```python
import lobpack.benchmarks as lb

class MyFormat(lb.Format):
    name = "myformat"
    kinds = ("levels", "orders")
    def write(self, table, kind):        # {column: numpy array} -> bytes
        ...
    def read(self, data, kind):          # bytes -> {column: numpy array}, every value exactly as written
        ...

results = lb.run([MyFormat(), *lb.builtin_formats()], lb.data.sample())
print(lb.scoreboard(results))
```

or from the command line: `python -m lobpack.benchmarks --formats lobpack,mypackage.formats:MyFormat`. Formats built on pyarrow
can subclass `lb.PyArrowFormat`, which already converts between the benchmark's tables and pyarrow tables, and implement only
`_write_arrow` and `_read_arrow`; `lb.Parquet` and `lb.ArrowIPC` are built that way.

## The tables

- **orders**: `ts, ref, new_ref, shares, price, type, side`, the event columns of Nasdaq TotalView-ITCH 5.0 (`type` is the
  ASCII message type: A, F, E, C, X, D or U).
- **levels**: `ts_recv, ts_exch, msg, side, price, size`, a price-level feed. Rows of one message share `msg` and both times;
  bids come best first, then asks best first; `side` is +1 for bids and -1 for asks; size 0 removes the level.

## What is measured

| Measure | How |
|---|---|
| Size | bytes of the file, also as bits per row |
| Exactness | the read must give back every value; a format that changes any value is marked `NO`. Integers are never compared through floats, so a rounded 64-bit timestamp counts as a change |
| Write and read time | every format writes and reads the same table in turn, several runs (`--runs`), median and worst reported |
| Peak memory | extra resident memory of one write and one read, each in a fresh process (Linux only) |

Timing is only as good as the machine is quiet: close other work, run several times, and compare medians. The research
benchmark under `bench/` goes further (cold reads from disk and slow links, held-out data, paired confidence intervals); its
method is in `bench/DESIGN.md`.

## Synthetic data

`lb.data.synthetic_levels(messages, depth, seed)` makes a price-level feed of any size from a simple random book. It is for
smoke tests and examples: real recordings compress differently, so publish numbers from real data only.
