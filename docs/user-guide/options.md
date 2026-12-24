# Choosing options

lobpack's defaults are chosen to be the right answer for most data, so most people never set an option. This page lists the
few there are and when to change them.

## Tables

| Option | Values | When to change it |
|---|---|---|
| `layout` | `"auto"` (default), `"levels"`, `"itch"`, `"columns"` | To force a layout instead of choosing by column names; see [table layouts](layouts.md). |
| `coder` | `None` (default), `"pcodec"`, `"lobpack"` | `itch` layout only. By default Pcodec is used for the event streams when it is installed (5 to 6% smaller and slightly faster to read on large tables), and the package's own coder otherwise. Use `"lobpack"` for files that must read without Pcodec installed. |

```python
lobpack.write(df, "events.lobpack", coder="lobpack")   # an itch-layout file that needs no Pcodec to read
```

## Threads

Writing price levels, reading price-level files of two or more blocks and 500,000 rows or more, and reading per-order files
over 4 MB, use every core by default. Set the environment variable `LOBPACK_THREADS` to change that:

```bash
LOBPACK_THREADS=1 python my_script.py    # one thread, as the benchmark uses
LOBPACK_THREADS=4 python my_script.py    # at most four
```

Files are the same whatever the number of threads.

## Build flags

By default the C part is built for any 64-bit processor (baseline x86-64 or ARMv8), so a copy runs wherever it is copied. On
x86-64 each codec is also built for x86-64-v3 processors (AVX2, BMI1, BMI2, LZCNT, POPCNT), and lobpack loads that copy where
the processor has them; the baseline copy reads about a third slower. `lobpack.cpu_features()` or `lobpack info` says which
copy is in use, and `LOBPACK_CPU=baseline`, set before lobpack is imported, forces the baseline one
([decision 0007](../decisions/0007-runtime-cpu-dispatch.md)). Every copy writes byte-identical files.

`LOBPACK_NATIVE=1` builds a single copy for the processor at hand (`-march=native`, `/arch:AVX2` with MSVC), which may not run
on older processors. `LOBPACK_CFLAGS` replaces the optimisation flags ([usage notes](../USAGE.md)):

```bash
lobpack info                                                 # which copy of the C core is in use
LOBPACK_NATIVE=1 pip install .
LOBPACK_CFLAGS="-O1 -g -fsanitize=address" pip install .      # a debugging build
```

## The block format underneath

The price-level codec, `lobpack.obf6`, has options of its own for people who call it directly: price references (`refs=True`),
size slots, exchange-time steps, keeping the feed's listing order and heartbeats. `lobpack.write` and the venues already choose
these per block, so you only need them when building something new on the codec. One is a size-over-speed setting that nothing
turns on for you: `refs='auto'` keeps price references in each block where they make it more than 3% smaller, which made two
Coinbase BTC hours 5.3 and 5.6% smaller but read 26 to 35% slower. The
[usage notes](../USAGE.md#options-of-write) list each one with its measured effect on size and speed.
