# Reading parts of a file

A lobpack file does not have to be decoded whole. There are three ways to read less.

## Only some columns

```python
lobpack.read("book.lobpack", columns=["price", "size"])          # {column: numpy array}
lobpack.read_pandas("book.lobpack", columns=["ts_recv", "price"])
lobpack.read_polars("book.lobpack", columns=["venue_seq"])
```

Columns stored by themselves (extra columns, and every column of the `columns` layout) are decoded only when asked for. The
order-book codec's own columns are decoded together, because each one is coded with the help of the others, but only the
columns you ask for are turned into arrays. Asking for a column the file does not have raises `KeyError`.

## Only the description

```python
lobpack.schema("book.lobpack")      # {column: numpy dtype string}, no data decoded
```

## Lazily, with Polars

```python
import polars as pl

lf = lobpack.scan_polars("book.lobpack")
out = (lf.filter(pl.col("side") == -1)
         .group_by("msg")
         .agg(pl.col("price").min().alias("best_ask"))
         .collect())
```

`scan_polars` returns a LazyFrame. Polars tells lobpack which columns the query needs, including the ones used only in a
filter, and only those are read; rows are handed to Polars in batches. This uses Polars' IO plugin interface, which Polars marks
as unstable, so treat it as experimental.

## Only a time range

Price-level data is stored in independent blocks of ten minutes of receive time (see
[decision 0002](../decisions/0002-independent-blocks.md)), and the index at the start of the file says when each block starts.
The low-level reader can use it to decode only the blocks that overlap a time range:

```python
from lobpack import obf6

part = obf6.read(open("book.lobpack", "rb").read(), start=t0_ns, end=t1_ns)
# {'recv_ns', 'exch_us', 'side', 'price', 'size'}: one row per update, in the codec's own units
```

It returns the codec's own numbers: `side` is 1 for a bid and 0 for an ask, the exchange time is in microseconds, and prices and
sizes are whole numbers in units of the table's smallest step, before the table layer turns them back into your columns. A time
range in `lobpack.read` itself, giving your own columns and dtypes, is not there yet.
