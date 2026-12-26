# Tables in pandas and Polars

Most people meet lobpack through two functions: `lobpack.write` stores a DataFrame, and `lobpack.read_pandas` or
`lobpack.read_polars` gives it back.

## Write a table

A price-level table has one row per update, with six columns:

| column | meaning |
|---|---|
| `ts_recv` | when the message was received, in nanoseconds since the epoch |
| `ts_exch` | the exchange's own timestamp for the message, in nanoseconds |
| `msg` | a number shared by the rows of one feed message, never decreasing |
| `side` | `1` for a bid, `-1` for an ask |
| `price` | the price, as an integer or an exact decimal such as `60397.91` |
| `size` | the new total size at that price; `0` removes the level |

```python
import pandas as pd
import lobpack

book = pd.DataFrame({
    "ts_recv": [1_700_000_000_000_000_000] * 3 + [1_700_000_000_050_000_000] * 2,
    "ts_exch": [1_699_999_999_998_000_000] * 3 + [1_700_000_000_049_000_000] * 2,
    "msg":     [0, 0, 0, 1, 1],
    "side":    [1, 1, -1, 1, -1],
    "price":   [100.25, 100.20, 100.30, 100.25, 100.35],
    "size":    [1.5, 3.0, 2.0, 0.0, 0.75],
    "venue_seq": [17, 17, 17, 18, 18],     # any extra column is kept too
})

data = lobpack.write(book, "book.lobpack")   # returns the file's bytes as well
```

`write` returns the bytes of the file, and writes them to the path if you give one. Leave the path out to keep the file in
memory, for example to put it in object storage yourself.

Before it returns, `write` reads the new file back and compares every column with what you gave it. If anything differed it
would raise an error and write nothing, so a file that exists is a file that reads back exactly. The file is first written
under a temporary name and then renamed, so a crash never leaves half a file under the real name.

## Read it back

```python
df = lobpack.read_pandas("book.lobpack")     # a pandas DataFrame
df = lobpack.read_polars("book.lobpack")     # a Polars DataFrame
cols = lobpack.read("book.lobpack")          # {column name: numpy array}, no DataFrame library needed

assert lobpack.read_pandas("book.lobpack").equals(book)
```

Every value and every dtype comes back as written: `100.20` is still the same `float64`, and integer columns keep their width.
Columns come back in the order they were written.

`read`, `read_pandas` and `read_polars` take either a path or the bytes of a file, and a `columns=` list to decode only some
columns (see [reading parts of a file](../user-guide/partial-reads.md)).

## Polars

Polars DataFrames are written the same way:

```python
import polars as pl

pl_book = pl.from_pandas(book)
lobpack.write(pl_book, "book.lobpack")

lf = lobpack.scan_polars("book.lobpack")     # a LazyFrame: only the columns a query uses are decoded
bids = lf.filter(pl.col("side") == 1).select("price", "size").collect()
```

`scan_polars` uses Polars' IO plugin interface, which Polars itself marks as unstable, so it is experimental in lobpack too. It needs Polars 1.25 or newer.

## Tables that are not order books

A table that does not have the price-level or per-order columns is still stored, column by column, as long as every column holds
integers, booleans or floats. It comes back exactly, but without the order-book codec it is only about as small as other
column formats. Text columns are not supported yet.

```python
lobpack.write(pd.DataFrame({"a": [1, 2, 3], "b": [0.5, 1.5, float("nan")]}), "other.lobpack")
```

The same happens to a table that has the price-level columns but breaks one of their rules, for example a `side` of `2`. The
file then records why, and you can see it with `lobpack.frames.meta`:

```python
lobpack.frames.meta("bad.lobpack")["note"]
# 'stored column by column: side must be 1 (bid) or -1 (ask)'
```

[Table layouts](../user-guide/layouts.md) lists every rule.

## From the command line

`lobpack convert` turns a Parquet, CSV or Arrow file into a lobpack file without any code. Rename columns to the names above
with `--rename`:

```bash
lobpack convert book.parquet book.lobpack --rename time=ts_recv
# book.lobpack: 589 bytes, 3 rows, layout levels, 25% of book.parquet; checked: it reads back exactly
```

It never overwrites a file that already exists.
