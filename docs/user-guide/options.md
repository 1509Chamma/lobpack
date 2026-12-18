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

Writing price levels, and reading per-order files over 4 MB, use every core by default. Set the environment variable
`LOBPACK_THREADS` to change that:

```bash
LOBPACK_THREADS=1 python my_script.py    # one thread, as the benchmark uses
LOBPACK_THREADS=4 python my_script.py    # at most four
```

Files are the same whatever the number of threads.

## Build flags

The C part is built for the machine it is installed on (`-O3 -march=native`). Set `LOBPACK_CFLAGS` when installing to build for
other machines, for example a cluster with older processors; the portable build writes byte-identical files and reads about a
third slower:

```bash
LOBPACK_CFLAGS="-O3 -march=x86-64" pip install .
```

## The block format underneath

The price-level codec, `lobpack.obf6`, has options of its own for people who call it directly: price references (`refs=True`),
size slots, exchange-time steps, keeping the feed's listing order and heartbeats. `lobpack.write` and the venues already choose
these per block, so you only need them when building something new on the codec. The
[usage notes](../USAGE.md#options-of-write) list each one with its measured effect on size and speed.
